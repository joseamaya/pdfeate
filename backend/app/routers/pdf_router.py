import asyncio
import logging
from pathlib import Path

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel

from app.config import (
    ALLOWED_EXTENSIONS,
    ALLOWED_MERGE_EXTENSIONS,
    IMAGE_EXTENSIONS,
    MAX_FILE_SIZE,
    MAX_FILES_PER_REQUEST,
    MAX_JOB_CONCURRENCY,
    MAX_PAGES,
    MAX_TOTAL_UPLOAD,
    ORGANIZE_MAX_PAGES,
    SPLIT_MAX_PAGES,
)
from app.services.pdf_service import PdfService
from app.services.pdf_validation import count_pdf_pages, looks_like_pdf

logger = logging.getLogger("pdfeate.api")

router = APIRouter(prefix="/api", tags=["pdf"])
pdf_service = PdfService()

_job_semaphore = asyncio.Semaphore(MAX_JOB_CONCURRENCY)


class FileResult(BaseModel):
    id: str | None = None
    filename: str
    page_count: int = 0
    status: str
    error_detail: str | None = None


class LimitsResponse(BaseModel):
    max_file_size: int
    max_total_upload: int
    max_files: int
    max_pages: int
    split_max_pages: int
    organize_max_pages: int


class _UploadBudget:
    """Tracks the total size of every file in a single request."""

    __slots__ = ("total",)

    def __init__(self) -> None:
        self.total = 0

    def add(self, size: int) -> None:
        self.total += size
        if self.total > MAX_TOTAL_UPLOAD:
            limit_mb = MAX_TOTAL_UPLOAD // (1024 * 1024)
            raise HTTPException(
                status_code=413,
                detail=f"El tamaño total de los archivos supera el máximo de {limit_mb} MB.",
            )


def _error_message(exc: Exception, filename: str) -> str:
    if isinstance(exc, ValueError):
        return str(exc)
    logger.exception("Error procesando %s", filename)
    return "Error procesando el archivo."


async def _run_heavy(fn, *args):
    """Run a CPU-bound operation with backpressure instead of unlimited threads."""
    acquired = False
    try:
        async with asyncio.timeout(5):
            await _job_semaphore.acquire()
            acquired = True
    except TimeoutError:
        if acquired:
            _job_semaphore.release()
        raise HTTPException(
            status_code=503,
            detail="El servidor está ocupado. Inténtalo de nuevo en unos segundos.",
        )
    except BaseException:
        # Client disconnect or task cancellation: never strand a permit.
        if acquired:
            _job_semaphore.release()
        raise
    try:
        return await asyncio.to_thread(fn, *args)
    finally:
        _job_semaphore.release()


async def _read_upload_bytes(
    file: UploadFile, filename: str, budget: "_UploadBudget"
) -> bytes:
    limit_mb = MAX_FILE_SIZE // (1024 * 1024)
    declared = file.size
    if declared is not None:
        if declared > MAX_FILE_SIZE:
            raise HTTPException(
                status_code=413,
                detail=f"{filename} supera el máximo de {limit_mb} MB.",
            )
        budget.add(declared)

    contents = await file.read()

    if declared is None:
        if len(contents) > MAX_FILE_SIZE:
            raise HTTPException(
                status_code=413,
                detail=f"{filename} supera el máximo de {limit_mb} MB.",
            )
        budget.add(len(contents))
    return contents


async def _read_file(
    file: UploadFile,
    budget: _UploadBudget,
    *,
    allowed: set[str],
    max_pages: int,
    allow_encrypted: bool = False,
) -> tuple[bytes, int]:
    filename = file.filename or "untitled"
    suffix = Path(filename).suffix.lower()
    if suffix not in allowed:
        raise HTTPException(
            status_code=400,
            detail=f"Tipo de archivo no permitido: {suffix or 'sin extensión'}.",
        )

    contents = await _read_upload_bytes(file, filename, budget)

    if not looks_like_pdf(contents):
        raise HTTPException(
            status_code=400,
            detail=f"{filename} no es un PDF válido.",
        )

    try:
        pages = await asyncio.to_thread(
            count_pdf_pages, contents, allow_encrypted=allow_encrypted
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    if max_pages and pages > max_pages:
        raise HTTPException(
            status_code=400,
            detail=f"{filename} tiene {pages} páginas. El máximo para esta operación es {max_pages}.",
        )
    return contents, pages


async def _read_merge_file(file: UploadFile, budget: _UploadBudget) -> tuple[bytes, int]:
    filename = file.filename or "untitled"
    suffix = Path(filename).suffix.lower()
    if suffix not in ALLOWED_MERGE_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail=f"Tipo de archivo no permitido: {suffix or 'sin extensión'}.",
        )

    contents = await _read_upload_bytes(file, filename, budget)

    if suffix not in IMAGE_EXTENSIONS:
        if not looks_like_pdf(contents):
            raise HTTPException(
                status_code=400,
                detail=f"{filename} no es un PDF válido.",
            )
        try:
            return contents, await asyncio.to_thread(count_pdf_pages, contents)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))

    return contents, 1


@router.get("/health", include_in_schema=False)
async def health():
    return {"status": "ok"}


@router.get("/limits", response_model=LimitsResponse, include_in_schema=False)
async def limits():
    """Limits exposed so the client can validate before uploading."""
    return LimitsResponse(
        max_file_size=MAX_FILE_SIZE,
        max_total_upload=MAX_TOTAL_UPLOAD,
        max_files=MAX_FILES_PER_REQUEST,
        max_pages=MAX_PAGES,
        split_max_pages=SPLIT_MAX_PAGES,
        organize_max_pages=ORGANIZE_MAX_PAGES,
    )


@router.post("/upload", response_model=list[FileResult])
async def upload_pdfs(files: list[UploadFile] = File(...)):
    if len(files) > MAX_FILES_PER_REQUEST:
        raise HTTPException(
            status_code=400,
            detail=f"Máximo {MAX_FILES_PER_REQUEST} archivos por petición.",
        )
    budget = _UploadBudget()
    results: list[FileResult] = []
    for file in files:
        filename = file.filename or "untitled"
        try:
            contents, _ = await _read_file(
                file,
                budget,
                allowed=ALLOWED_EXTENSIONS,
                max_pages=MAX_PAGES,
            )
            _, page_count, zip_id = await _run_heavy(
                pdf_service.process_pdf, contents, filename
            )
            results.append(
                FileResult(
                    id=zip_id,
                    filename=filename,
                    page_count=page_count,
                    status="completed",
                )
            )
        except HTTPException:
            raise
        except Exception as exc:
            results.append(
                FileResult(
                    filename=filename,
                    status="error",
                    error_detail=_error_message(exc, filename),
                )
            )
    return results


@router.get("/download/{zip_id}")
async def download_zip(zip_id: str):
    try:
        zip_path = pdf_service.get_zip_path(zip_id)
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="ZIP not found")
    if not zip_path.exists():
        raise HTTPException(status_code=404, detail="ZIP not found")
    return FileResponse(
        path=zip_path,
        media_type="application/zip",
        filename=f"{zip_id}.zip",
    )


@router.post("/merge", response_model=FileResult)
async def merge_files(files: list[UploadFile] = File(...)):
    if len(files) > MAX_FILES_PER_REQUEST:
        raise HTTPException(
            status_code=400,
            detail=f"Máximo {MAX_FILES_PER_REQUEST} archivos por petición.",
        )
    budget = _UploadBudget()
    file_data: list[tuple[bytes, str]] = []
    total_pages = 0

    for file in files:
        filename = file.filename or "untitled"
        try:
            contents, pages = await _read_merge_file(file, budget)
        except HTTPException:
            raise
        except Exception as exc:
            return FileResult(
                filename=filename,
                status="error",
                error_detail=_error_message(exc, filename),
            )

        total_pages += pages
        file_data.append((contents, filename))

    if total_pages > MAX_PAGES:
        raise HTTPException(
            status_code=400,
            detail=f"Los archivos suman {total_pages} páginas. El máximo para esta operación es {MAX_PAGES}.",
        )

    try:
        file_id, merged_pages = await _run_heavy(pdf_service.merge_files, file_data)
        return FileResult(
            id=file_id,
            filename="merged_output.pdf",
            page_count=merged_pages,
            status="completed",
        )
    except HTTPException:
        raise
    except Exception as exc:
        return FileResult(
            filename="merged_output.pdf",
            status="error",
            error_detail=_error_message(exc, "merged_output.pdf"),
        )


@router.post("/extract", response_model=FileResult)
async def extract_pages(
    file: UploadFile = File(...),
    pages: str = Form(...),
    output: str = Form("zip"),
):
    filename = file.filename or "untitled"
    try:
        contents, _ = await _read_file(
            file,
            _UploadBudget(),
            allowed=ALLOWED_EXTENSIONS,
            max_pages=SPLIT_MAX_PAGES,
        )
        if output not in ("zip", "pdf"):
            raise HTTPException(status_code=400, detail="output debe ser 'zip' o 'pdf'.")

        _, count, out_id = await _run_heavy(
            pdf_service.extract_pages, contents, filename, pages, output
        )
        return FileResult(
            id=out_id,
            filename=filename,
            page_count=count,
            status="completed",
        )
    except HTTPException:
        raise
    except Exception as exc:
        return FileResult(
            filename=filename,
            status="error",
            error_detail=_error_message(exc, filename),
        )


@router.post("/watermark", response_model=FileResult)
async def add_watermark(
    file: UploadFile = File(...),
    text: str = Form(...),
    opacity: float = Form(0.3),
    position: str = Form("center"),
):
    filename = file.filename or "untitled"
    try:
        contents, _ = await _read_file(
            file,
            _UploadBudget(),
            allowed=ALLOWED_EXTENSIONS,
            max_pages=MAX_PAGES,
        )
        if position not in ("center", "top-left", "bottom-right"):
            raise HTTPException(status_code=400, detail="Posición inválida.")
        if not text.strip():
            raise HTTPException(status_code=400, detail="El texto no puede estar vacío.")

        _, total_pages, file_id = await _run_heavy(
            pdf_service.add_watermark, contents, filename, text, opacity, position
        )
        return FileResult(
            id=file_id,
            filename=filename,
            page_count=total_pages,
            status="completed",
        )
    except HTTPException:
        raise
    except Exception as exc:
        return FileResult(
            filename=filename,
            status="error",
            error_detail=_error_message(exc, filename),
        )


@router.post("/protect", response_model=FileResult)
async def protect_pdf(
    file: UploadFile = File(...),
    password: str = Form(...),
):
    filename = file.filename or "untitled"
    try:
        contents, _ = await _read_file(
            file,
            _UploadBudget(),
            allowed=ALLOWED_EXTENSIONS,
            max_pages=SPLIT_MAX_PAGES,
        )
        if len(password) < 4:
            raise HTTPException(
                status_code=400,
                detail="La contraseña debe tener al menos 4 caracteres.",
            )

        _, total_pages, file_id = await _run_heavy(
            pdf_service.protect_pdf, contents, filename, password
        )
        return FileResult(
            id=file_id,
            filename=filename,
            page_count=total_pages,
            status="completed",
        )
    except HTTPException:
        raise
    except Exception as exc:
        return FileResult(
            filename=filename,
            status="error",
            error_detail=_error_message(exc, filename),
        )


@router.post("/unlock", response_model=FileResult)
async def unlock_pdf(
    file: UploadFile = File(...),
    password: str = Form(...),
):
    filename = file.filename or "untitled"
    try:
        contents, _ = await _read_file(
            file,
            _UploadBudget(),
            allowed=ALLOWED_EXTENSIONS,
            max_pages=SPLIT_MAX_PAGES,
            allow_encrypted=True,
        )

        _, total_pages, file_id = await _run_heavy(
            pdf_service.unlock_pdf, contents, filename, password
        )
        return FileResult(
            id=file_id,
            filename=filename,
            page_count=total_pages,
            status="completed",
        )
    except HTTPException:
        raise
    except Exception as exc:
        return FileResult(
            filename=filename,
            status="error",
            error_detail=_error_message(exc, filename),
        )


class PageOp(BaseModel):
    page: int
    rotate: int = 0


class OrganizeApplyRequest(BaseModel):
    file_id: str
    pages: list[PageOp]


@router.post("/organize/upload", response_model=FileResult)
async def organize_upload(file: UploadFile = File(...)):
    filename = file.filename or "untitled"
    try:
        contents, _ = await _read_file(
            file,
            _UploadBudget(),
            allowed=ALLOWED_EXTENSIONS,
            max_pages=ORGANIZE_MAX_PAGES,
        )

        file_id, total_pages = await _run_heavy(
            pdf_service.organize_upload, contents, filename
        )
        return FileResult(
            id=file_id,
            filename=filename,
            page_count=total_pages,
            status="completed",
        )
    except HTTPException:
        raise
    except Exception as exc:
        return FileResult(
            filename=filename,
            status="error",
            error_detail=_error_message(exc, filename),
        )


@router.get("/organize/thumbnail/{file_id}/{page}")
async def organize_thumbnail(file_id: str, page: int):
    try:
        thumb_path = await asyncio.to_thread(
            pdf_service.get_thumbnail_path, file_id, page
        )
        return FileResponse(
            path=thumb_path,
            media_type="image/jpeg",
        )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except Exception:
        logger.exception("Error generando miniatura %s/%s", file_id, page)
        raise HTTPException(status_code=500, detail="No se pudo generar la miniatura.")


@router.post("/organize/apply", response_model=FileResult)
async def organize_apply(req: OrganizeApplyRequest):
    try:
        if not req.pages:
            raise HTTPException(status_code=400, detail="No se especificaron páginas.")
        file_id, total_pages = await _run_heavy(
            pdf_service.apply_organization, req.file_id, [p.model_dump() for p in req.pages]
        )
        return FileResult(
            id=file_id,
            filename="organizado.pdf",
            page_count=total_pages,
            status="completed",
        )
    except HTTPException:
        raise
    except Exception as exc:
        return FileResult(
            filename="organizado.pdf",
            status="error",
            error_detail=_error_message(exc, "organizado.pdf"),
        )


@router.delete("/organize/cleanup/{file_id}", status_code=204)
async def organize_cleanup(file_id: str):
    await asyncio.to_thread(pdf_service.cleanup_organize, file_id)
    return Response(status_code=204)


@router.get("/download-pdf/{file_id}")
async def download_pdf(file_id: str, name: str = "documento.pdf"):
    try:
        pdf_path = pdf_service.get_pdf_path(file_id)
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="PDF not found")
    if not pdf_path.exists():
        raise HTTPException(status_code=404, detail="PDF not found")
    return FileResponse(
        path=pdf_path,
        media_type="application/pdf",
        filename=name,
    )


@router.post("/compress", response_model=FileResult)
async def compress_pdf(
    file: UploadFile = File(...),
    quality: int = Form(60),
    reduce_dpi: bool = Form(True),
):
    filename = file.filename or "untitled"
    try:
        contents, _ = await _read_file(
            file,
            _UploadBudget(),
            allowed=ALLOWED_EXTENSIONS,
            max_pages=MAX_PAGES,
        )

        _, total_pages, file_id = await _run_heavy(
            pdf_service.compress_pdf, contents, filename, quality, reduce_dpi
        )
        return FileResult(
            id=file_id,
            filename=filename,
            page_count=total_pages,
            status="completed",
        )
    except HTTPException:
        raise
    except Exception as exc:
        return FileResult(
            filename=filename,
            status="error",
            error_detail=_error_message(exc, filename),
        )


@router.post("/split", response_model=FileResult)
async def split_pdf(
    file: UploadFile = File(...),
    mode: str = Form("all"),
    every_n: int | None = Form(None),
    ranges: str | None = Form(None),
):
    filename = file.filename or "untitled"
    try:
        contents, _ = await _read_file(
            file,
            _UploadBudget(),
            allowed=ALLOWED_EXTENSIONS,
            max_pages=SPLIT_MAX_PAGES,
        )

        _, total_pages, zip_id = await _run_heavy(
            pdf_service.split_pdf, contents, filename, mode, every_n, ranges
        )
        return FileResult(
            id=zip_id,
            filename=filename,
            page_count=total_pages,
            status="completed",
        )
    except HTTPException:
        raise
    except Exception as exc:
        return FileResult(
            filename=filename,
            status="error",
            error_detail=_error_message(exc, filename),
        )
