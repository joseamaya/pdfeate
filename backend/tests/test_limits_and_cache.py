import tempfile
import threading
from pathlib import Path

import pytest
from httpx import AsyncClient
from starlette.applications import Starlette
from starlette.testclient import TestClient

from app.main import CacheControlledStaticFiles
from app.routers import pdf_router


@pytest.mark.asyncio
async def test_limits_endpoint_exposes_backend_limits(client: AsyncClient):
    from app import config

    response = await client.get("/api/limits")

    assert response.status_code == 200
    assert response.json() == {
        "max_file_size": config.MAX_FILE_SIZE,
        "max_total_upload": config.MAX_TOTAL_UPLOAD,
        "max_files": config.MAX_FILES_PER_REQUEST,
        "max_pages": config.MAX_PAGES,
        "split_max_pages": config.SPLIT_MAX_PAGES,
        "organize_max_pages": config.ORGANIZE_MAX_PAGES,
    }


def test_static_assets_are_cached_immutably():
    with tempfile.TemporaryDirectory() as tmp:
        Path(tmp, "app.js").write_text("console.log(1)")
        app = Starlette()
        app.mount(
            "/assets",
            CacheControlledStaticFiles(
                directory=tmp,
                cache_control="public, max-age=31536000, immutable",
            ),
        )
        response = TestClient(app).get("/assets/app.js")

    assert response.status_code == 200
    assert "immutable" in response.headers["cache-control"]


@pytest.mark.asyncio
async def test_thumbnail_generation_runs_off_the_event_loop(client: AsyncClient, monkeypatch):
    seen = {}

    def fake_thumbnail(file_id: str, page: int):
        seen["thread"] = threading.current_thread()
        raise FileNotFoundError("nope")

    monkeypatch.setattr(
        pdf_router.pdf_service, "get_thumbnail_path", fake_thumbnail
    )

    response = await client.get("/api/organize/thumbnail/abc/1")

    assert response.status_code == 404
    assert seen["thread"] is not threading.main_thread()
