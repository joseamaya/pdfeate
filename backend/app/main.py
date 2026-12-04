import asyncio
import logging
import os
from contextlib import asynccontextmanager, suppress
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.config import (
    ALLOWED_ORIGINS,
    CLEANUP_INTERVAL_SECONDS,
    UPLOAD_DIR,
    UPLOAD_TTL_SECONDS,
)
from app.routers.pdf_router import router as pdf_router
from app.routers.jobs_router import router as jobs_router, shutdown_jobs
from app.services.cleanup import sweep_uploads
from app.services.observability import (
    RequestContextMiddleware,
    init_sentry,
    setup_logging,
)
from app.services.rate_limit import RateLimitMiddleware

setup_logging()
init_sentry()

logger = logging.getLogger("pdfeate")

# Built frontend (see Dockerfile). Overridable for local runs.
FRONTEND_DIR = Path(
    os.getenv("FRONTEND_DIR", Path(__file__).resolve().parent.parent / "static")
)

IS_PRODUCTION = os.getenv("ENV", "").lower() in {"production", "prod"}


async def _cleanup_loop() -> None:
    while True:
        await asyncio.sleep(CLEANUP_INTERVAL_SECONDS)
        try:
            removed = await asyncio.to_thread(
                sweep_uploads, UPLOAD_DIR, UPLOAD_TTL_SECONDS
            )
            if removed:
                logger.info("Limpieza de uploads: %d archivos eliminados", removed)
        except Exception:
            logger.exception("Error en la limpieza de uploads")


@asynccontextmanager
async def lifespan(app: FastAPI):
    UPLOAD_DIR.mkdir(exist_ok=True)
    removed = await asyncio.to_thread(sweep_uploads, UPLOAD_DIR, UPLOAD_TTL_SECONDS)
    if removed:
        logger.info("Limpieza inicial: %d archivos eliminados", removed)

    cleanup_task = asyncio.create_task(_cleanup_loop())
    try:
        yield
    finally:
        await shutdown_jobs()
        cleanup_task.cancel()
        with suppress(asyncio.CancelledError):
            await cleanup_task


app = FastAPI(
    title="PDFeate",
    lifespan=lifespan,
    docs_url=None if IS_PRODUCTION else "/docs",
    redoc_url=None if IS_PRODUCTION else "/redoc",
    openapi_url=None if IS_PRODUCTION else "/openapi.json",
)

# Innermost first: the last middleware added is the outermost one.
app.add_middleware(RateLimitMiddleware)

if ALLOWED_ORIGINS:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=ALLOWED_ORIGINS,
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=[
            "X-Request-ID",
            "Retry-After",
            "X-RateLimit-Limit",
            "X-RateLimit-Remaining",
            "X-Upload-Quota-Remaining",
        ],
    )

app.add_middleware(RequestContextMiddleware)

app.include_router(pdf_router)
app.include_router(jobs_router)


class CacheControlledStaticFiles(StaticFiles):
    """Static files with an explicit Cache-Control header."""

    def __init__(self, *args, cache_control: str, **kwargs):
        super().__init__(*args, **kwargs)
        self.cache_control = cache_control

    def file_response(self, *args, **kwargs):
        response = super().file_response(*args, **kwargs)
        response.headers["Cache-Control"] = self.cache_control
        return response


if FRONTEND_DIR.is_dir():
    assets_dir = FRONTEND_DIR / "assets"
    if assets_dir.is_dir():
        app.mount(
            "/assets",
            CacheControlledStaticFiles(
                directory=assets_dir,
                cache_control="public, max-age=31536000, immutable",
            ),
            name="assets",
        )

    root = FRONTEND_DIR.resolve()

    @app.get("/{full_path:path}", include_in_schema=False)
    async def serve_frontend(full_path: str):
        # Unknown API routes should 404 as JSON, not fall back to the SPA.
        if full_path.startswith("api/") or full_path.split("/")[0] in {
            "docs",
            "redoc",
            "openapi.json",
        }:
            raise HTTPException(status_code=404, detail="Not found")

        # index.html must be revalidated so new asset hashes are picked up.
        no_cache = {"Cache-Control": "no-cache"}

        if full_path:
            candidate = (root / full_path).resolve()
            if candidate.is_file() and candidate.is_relative_to(root):
                return FileResponse(candidate, headers=no_cache)

        return FileResponse(root / "index.html", headers=no_cache)
