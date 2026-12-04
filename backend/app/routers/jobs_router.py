import asyncio
import logging
import re
from typing import Any

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from pydantic import BaseModel

from app.config import (
    ALLOWED_EXTENSIONS,
    MAX_FILES_PER_REQUEST,
    MAX_PAGES,
    SPLIT_MAX_PAGES,
)
from app.routers.common import (
    FileResult,
    UploadBudget,
    error_message,
    pdf_service,
    read_file,
    read_merge_file,
    run_background,
)
from app.services.jobs import JobCapacityError, jobs
from app.services.observability import capture_exception

logger = logging.getLogger("pdfeate.jobs")

router = APIRouter(prefix="/api", tags=["jobs"])

JOB_ID_RE = re.compile(r"^[0-9a-f]{32}$")
OPERATIONS = {"convert", "merge", "split", "compress"}

_tasks: set[asyncio.Task] = set()


class JobCreated(BaseModel):
    job_id: str
    status: str


class JobSnapshot(BaseModel):
    id: str
    status: str
    stage: str
    progress: int
    result: dict[str, Any] | None = None
    error: str | None = None


def _require_files(files: list[UploadFile]) -> None:
    if not files:
        raise HTTPException(status_code=422, detail="No se recibieron archivos.")
    if len(files) > MAX_FILES_PER_REQUEST:
        raise HTTPException(
            status_code=400,
            detail=f"Máximo {MAX_FILES_PER_REQUEST} archivos por petición.",
        )


def _require_file(file: UploadFile | None) -> UploadFile:
    if file is None:
        raise HTTPException(status_code=422, detail="No se recibió ningún archivo.")
    return file


async def _prepare_payload(
    operation: str,
    files: list[UploadFile],
    file: UploadFile | None,
    mode: str,
    every_n: int | None,
    ranges: str | None,
    quality: int,
    reduce_dpi: bool,
):
    if operation == "convert":
        _require_files(files)
        budget = UploadBudget()
        items: list[tuple[bytes, str]] = []
        for upload in files:
            contents, _ = await read_file(
                upload,
                budget,
                allowed=ALLOWED_EXTENSIONS,
                max_pages=MAX_PAGES,
            )
            items.append((contents, upload.filename or "untitled"))
        return items

    if operation == "merge":
        _require_files(files)
        budget = UploadBudget()
        items = []
        total_pages = 0
        for upload in files:
            contents, pages = await read_merge_file(upload, budget)
            total_pages += pages
            items.append((contents, upload.filename or "untitled"))
        if total_pages > MAX_PAGES:
            raise HTTPException(
                status_code=400,
                detail=(
                    f"Los archivos suman {total_pages} páginas. "
                    f"El máximo para esta operación es {MAX_PAGES}."
                ),
            )
        return items

    if operation == "split":
        upload = _require_file(file)
        contents, _ = await read_file(
            upload,
            UploadBudget(),
            allowed=ALLOWED_EXTENSIONS,
            max_pages=SPLIT_MAX_PAGES,
        )
        return (contents, upload.filename or "untitled", mode, every_n, ranges)

    if operation == "compress":
        upload = _require_file(file)
        contents, _ = await read_file(
            upload,
            UploadBudget(),
            allowed=ALLOWED_EXTENSIONS,
            max_pages=MAX_PAGES,
        )
        return (contents, upload.filename or "untitled", quality, reduce_dpi)

    raise HTTPException(status_code=400, detail="Operación no soportada.")


async def _execute(job_id: str, operation: str, payload) -> None:
    label = "job"
    if operation == "convert" and payload:
        label = payload[0][1]
    elif operation in {"split", "compress"}:
        label = payload[1]

    try:
        if operation == "convert":
            items: list[tuple[bytes, str]] = payload
            results: list[FileResult] = []
            total = len(items)
            for index, (contents, filename) in enumerate(items, start=1):
                progress = 15 + int(75 * (index - 1) / max(total, 1))
                _, pages, zip_id = await run_background(
                    pdf_service.process_pdf,
                    contents,
                    filename,
                    on_start=lambda p=progress, n=filename: jobs.set_stage(
                        job_id, f"convirtiendo {n}", p
                    ),
                )
                results.append(
                    FileResult(
                        id=zip_id,
                        filename=filename,
                        page_count=pages,
                        status="completed",
                    )
                )
            jobs.finish(job_id, {"results": [result.model_dump() for result in results]})
            return

        if operation == "merge":
            file_id, pages = await run_background(
                pdf_service.merge_files,
                payload,
                on_start=lambda: jobs.set_stage(job_id, "uniendo archivos", 50),
            )
            jobs.finish(
                job_id,
                {
                    "result": FileResult(
                        id=file_id,
                        filename="merged_output.pdf",
                        page_count=pages,
                        status="completed",
                    ).model_dump()
                },
            )
            return

        if operation == "split":
            contents, filename, mode, every_n, ranges = payload
            _, pages, zip_id = await run_background(
                pdf_service.split_pdf,
                contents,
                filename,
                mode,
                every_n,
                ranges,
                on_start=lambda: jobs.set_stage(job_id, "dividiendo el PDF", 50),
            )
            jobs.finish(
                job_id,
                {
                    "result": FileResult(
                        id=zip_id,
                        filename=filename,
                        page_count=pages,
                        status="completed",
                    ).model_dump()
                },
            )
            return

        if operation == "compress":
            contents, filename, quality, reduce_dpi = payload
            _, pages, file_id = await run_background(
                pdf_service.compress_pdf,
                contents,
                filename,
                quality,
                reduce_dpi,
                on_start=lambda: jobs.set_stage(job_id, "comprimiendo el PDF", 50),
            )
            jobs.finish(
                job_id,
                {
                    "result": FileResult(
                        id=file_id,
                        filename=filename,
                        page_count=pages,
                        status="completed",
                    ).model_dump()
                },
            )
            return

        raise ValueError(f"Operación no soportada: {operation}")
    except asyncio.CancelledError:
        jobs.fail(job_id, "El trabajo se interrumpió (el servicio se reinició).")
        raise
    except HTTPException as exc:
        jobs.fail(job_id, str(exc.detail))
    except Exception as exc:
        capture_exception(exc, job_id)
        jobs.fail(job_id, error_message(exc, label))


async def shutdown_jobs() -> None:
    """Cancel in-flight jobs so a redeploy does not leave half-written files."""
    tasks = list(_tasks)
    for task in tasks:
        task.cancel()
    if tasks:
        await asyncio.gather(*tasks, return_exceptions=True)


@router.post("/jobs", response_model=JobCreated, status_code=202)
async def create_job(
    operation: str = Form(...),
    files: list[UploadFile] = File(default=[]),
    file: UploadFile | None = File(default=None),
    mode: str = Form("all"),
    every_n: int | None = Form(None),
    ranges: str | None = Form(None),
    quality: int = Form(60),
    reduce_dpi: bool = Form(True),
):
    if operation not in OPERATIONS:
        raise HTTPException(status_code=400, detail="Operación no soportada.")

    payload = await _prepare_payload(
        operation, files, file, mode, every_n, ranges, quality, reduce_dpi
    )

    try:
        job = jobs.create(operation)
    except JobCapacityError as exc:
        raise HTTPException(status_code=503, detail=str(exc))

    task = asyncio.create_task(_execute(job.id, operation, payload))
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)

    return JobCreated(job_id=job.id, status=job.status)


@router.get("/jobs/{job_id}", response_model=JobSnapshot)
async def get_job(job_id: str):
    if not JOB_ID_RE.fullmatch(job_id or ""):
        raise HTTPException(status_code=404, detail="Trabajo no encontrado.")
    snapshot = jobs.get_snapshot(job_id)
    if snapshot is None:
        raise HTTPException(status_code=404, detail="Trabajo no encontrado.")
    return JobSnapshot(**snapshot)
