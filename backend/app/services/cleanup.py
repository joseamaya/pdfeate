import time
from pathlib import Path


def sweep_uploads(upload_dir: Path, max_age_seconds: int, *, now: float | None = None) -> int:
    """Delete generated files older than max_age_seconds. Returns how many were removed."""
    if not upload_dir.is_dir():
        return 0

    cutoff = (now if now is not None else time.time()) - max_age_seconds
    removed = 0
    for path in upload_dir.iterdir():
        if not path.is_file():
            continue
        try:
            if path.stat().st_mtime < cutoff:
                path.unlink()
                removed += 1
        except FileNotFoundError:
            continue
    return removed
