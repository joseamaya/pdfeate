import asyncio
import logging
from pathlib import Path

from fastapi import HTTPException, UploadFile
from pydantic import BaseModel

from app.config import (
    ALLOWED_MERGE_EXTENSIONS,
    IMAGE_EXTENSIONS,
    MAX_BACKGROUND_CONCURRENCY,
    MAX_FILE_SIZE,
    MAX_JOB_CONCURRENCY,
    MAX_TOTAL_UPLOAD,
)
from app.services.pdf_service import PdfService
from app.services.pdf_validation import count_pdf_pages, looks_like_pdf

logger = logging.getLogger("pdfeate.api")

pdf_service = PdfService()
job_semaphore = asyncio.Semaphore(MAX_JOB_CONCURRENCY)
# Background jobs get their own capacity: they must never consume the permits
# that keep synchronous endpoints responsive (and vice versa).
background_semaphore = asyncio.Semaphore(MAX_BACKGROUND_CONCURRENCY)


class FileResult(BaseModel):
    id: str | None = None
    filename: str
    page_count: int = 0
    status: str
    error_detail: str | None = None


class UploadBudget:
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


def error_message(exc: Exception, label: str) -> str:
    if isinstance(exc, ValueError):
        return str(exc)
    logger.exception("Error procesando %s", label)
    return "Error procesando el archivo."


async def run_heavy(fn, *args):
    """Run a CPU-bound operation with backpressure instead of unlimited threads."""
    acquired = False
    try:
        async with asyncio.timeout(5):
            await job_semaphore.acquire()
            acquired = True
    except TimeoutError:
        if acquired:
            job_semaphore.release()
        raise HTTPException(
            status_code=503,
            detail="El servidor está ocupado. Inténtalo de nuevo en unos segundos.",
        )
    except BaseException:
        # Client disconnect or task cancellation: never strand a permit.
        if acquired:
            job_semaphore.release()
        raise
    try:
        return await asyncio.to_thread(fn, *args)
    finally:
        job_semaphore.release()


async def run_background(fn, *args, on_start=None):
    """Run a background job without ever rejecting it.

    Background jobs wait for their own permit instead of returning 503, and
    ``on_start`` fires once the permit is acquired so the job can report
    "queued" while it waits.
    """
    async with background_semaphore:
        if on_start is not None:
            on_start()
        return await asyncio.to_thread(fn, *args)


async def read_upload_bytes(
    file: UploadFile, filename: str, budget: UploadBudget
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


async def read_file(
    file: UploadFile,
    budget: UploadBudget,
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

    contents = await read_upload_bytes(file, filename, budget)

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


async def read_merge_file(
    file: UploadFile, budget: UploadBudget
) -> tuple[bytes, int]:
    filename = file.filename or "untitled"
    suffix = Path(filename).suffix.lower()
    if suffix not in ALLOWED_MERGE_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail=f"Tipo de archivo no permitido: {suffix or 'sin extensión'}.",
        )

    contents = await read_upload_bytes(file, filename, budget)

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
