import io
import re
from pathlib import Path

from pypdf import PdfReader


def looks_like_pdf(contents: bytes) -> bool:
    """Cheap content sniffing: a real PDF starts with the %PDF- header."""
    return contents.lstrip()[:5] == b"%PDF-"


def count_pdf_pages(contents: bytes, *, allow_encrypted: bool = False) -> int:
    """Return the page count without rasterizing anything.

    Raises ValueError for unreadable or unexpectedly encrypted files so the
    router can answer 400 before spending memory on a conversion.
    """
    try:
        reader = PdfReader(io.BytesIO(contents), strict=False)
    except Exception as exc:
        raise ValueError("El archivo no es un PDF válido.") from exc

    if reader.is_encrypted:
        if not allow_encrypted:
            raise ValueError("El PDF está protegido con contraseña.")
        try:
            reader.decrypt("")
        except Exception:
            # Cannot count without the password; the operation itself will
            # validate it and report a proper error.
            return 0

    try:
        return len(reader.pages)
    except Exception as exc:
        if allow_encrypted:
            # Wrong/empty password: let the operation report the real error.
            return 0
        raise ValueError("No se pudo leer el PDF.") from exc


def safe_stem(filename: str) -> str:
    """Basename-safe stem used for zip entries and downloads.

    Prevents path traversal and control characters in generated file names.
    """
    name = Path((filename or "").replace("\\", "/")).name
    stem = re.sub(r"[^\w\-. ]+", "_", Path(name).stem).strip(" .")
    return stem[:80] or "documento"
