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


def _env_bool(name: str, default: bool) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _env_list(name: str) -> list[str]:
    return [item.strip() for item in os.getenv(name, "").split(",") if item.strip()]


_LOG_LEVELS = {"CRITICAL", "ERROR", "WARNING", "INFO", "DEBUG", "NOTSET"}


def _env_level(name: str, default: str = "INFO") -> str:
    value = os.getenv(name, default).strip().upper()
    return value if value in _LOG_LEVELS else default


UPLOAD_DIR = Path(__file__).resolve().parent.parent / "uploads"
UPLOAD_DIR.mkdir(exist_ok=True)

MAX_FILE_SIZE = _env_int("MAX_FILE_SIZE", 50 * 1024 * 1024)
MAX_TOTAL_UPLOAD = _env_int("MAX_TOTAL_UPLOAD", 100 * 1024 * 1024)
MAX_FILES_PER_REQUEST = _env_int("MAX_FILES_PER_REQUEST", 20)
MAX_PAGES = _env_int("MAX_PAGES", 100)
MAX_JOB_CONCURRENCY = _env_int("MAX_JOB_CONCURRENCY", 2)
MAX_BACKGROUND_CONCURRENCY = _env_int("MAX_BACKGROUND_CONCURRENCY", 1)
JOB_TTL_SECONDS = _env_int("JOB_TTL_SECONDS", 1800)
MAX_JOBS = _env_int("MAX_JOBS", 1000)
MAX_IMAGE_PIXELS = _env_int("MAX_IMAGE_PIXELS", 25_000_000)
UPLOAD_TTL_SECONDS = _env_int("UPLOAD_TTL_SECONDS", 3600)
CLEANUP_INTERVAL_SECONDS = _env_int("CLEANUP_INTERVAL_SECONDS", 600)

# CORS: empty means same-origin only (the docker image serves the SPA itself).
ALLOWED_ORIGINS = _env_list("ALLOWED_ORIGINS")
RATE_LIMIT_ENABLED = _env_bool("RATE_LIMIT_ENABLED", True)
RATE_LIMIT_REQUESTS = _env_int("RATE_LIMIT_REQUESTS", 120)
RATE_LIMIT_GET_REQUESTS = _env_int("RATE_LIMIT_GET_REQUESTS", 600)
RATE_LIMIT_WINDOW_SECONDS = _env_int("RATE_LIMIT_WINDOW_SECONDS", 60)
UPLOAD_MB_PER_MINUTE = _env_int("UPLOAD_MB_PER_MINUTE", 200)
UPLOAD_BYTES_PER_MINUTE = UPLOAD_MB_PER_MINUTE * 1024 * 1024
# Render terminates on Cloudflare, which sets CF-Connecting-IP (clients cannot
# forge it). X-Forwarded-For is client-supplied on Render, so it is not trusted.
TRUST_PROXY_HEADERS = _env_bool(
    "TRUST_PROXY_HEADERS", _env_bool("TRUST_FORWARDED_FOR", False)
)
LOG_LEVEL = _env_level("LOG_LEVEL", "INFO")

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
