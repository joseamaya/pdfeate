import os
from pathlib import Path


def _env_int(name: str, default: int, *, minimum: int = 1) -> int:
    value = os.getenv(name)
    if value is None:
        return default
    try:
        parsed = int(value)
    except ValueError:
        return default
    return parsed if parsed >= minimum else default


UPLOAD_DIR = Path(__file__).resolve().parent.parent / "uploads"
UPLOAD_DIR.mkdir(exist_ok=True)

MAX_FILE_SIZE = _env_int("MAX_FILE_SIZE", 50 * 1024 * 1024)
MAX_TOTAL_UPLOAD = _env_int("MAX_TOTAL_UPLOAD", 100 * 1024 * 1024)
MAX_FILES_PER_REQUEST = _env_int("MAX_FILES_PER_REQUEST", 20)
MAX_PAGES = _env_int("MAX_PAGES", 100)
MAX_JOB_CONCURRENCY = _env_int("MAX_JOB_CONCURRENCY", 2)
MAX_IMAGE_PIXELS = _env_int("MAX_IMAGE_PIXELS", 25_000_000)
UPLOAD_TTL_SECONDS = _env_int("UPLOAD_TTL_SECONDS", 3600)
CLEANUP_INTERVAL_SECONDS = _env_int("CLEANUP_INTERVAL_SECONDS", 600)

ALLOWED_EXTENSIONS = {".pdf"}
IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".tiff"}
ALLOWED_MERGE_EXTENSIONS = {".pdf"} | IMAGE_EXTENSIONS
JPG_QUALITY = 90
PDF_DPI = 200
SPLIT_MAX_PAGES = _env_int("SPLIT_MAX_PAGES", 200)
COMPRESS_QUALITY = 60
COMPRESS_DPI = 150
THUMBNAIL_SIZE = 200
THUMBNAIL_QUALITY = 70
ORGANIZE_MAX_PAGES = _env_int("ORGANIZE_MAX_PAGES", 200)
