import asyncio
import io
import os
import shutil
import time
import zipfile
from pathlib import Path

import pytest
from httpx import AsyncClient
from pdf2image import convert_from_bytes
from PIL import Image
from pypdf import PdfReader, PdfWriter
from pypdf.generic import RectangleObject

from app.config import UPLOAD_DIR
from app.routers import pdf_router
from app.services.cleanup import sweep_uploads
from app.services.pdf_service import _page_sort_key
from app.services.pdf_validation import safe_stem

FIXTURE = Path(__file__).parent / "fixtures" / "sample.pdf"
PAGE_COUNT = 3


def _pdf() -> bytes:
    return FIXTURE.read_bytes()


def _upload(name: str = "sample.pdf") -> tuple[str, tuple[str, bytes, str]]:
    return ("file", (name, _pdf(), "application/pdf"))


def _text_of(contents: bytes) -> str:
    reader = PdfReader(io.BytesIO(contents))
    return "\n".join(page.extract_text() or "" for page in reader.pages)


@pytest.fixture(autouse=True)
def clean_uploads():
    before = set(UPLOAD_DIR.iterdir())
    yield
    for path in set(UPLOAD_DIR.iterdir()) - before:
        path.unlink(missing_ok=True)


@pytest.mark.asyncio
async def test_upload_converts_each_page_to_jpg(client: AsyncClient):
    response = await client.post(
        "/api/upload", files=[("files", ("sample.pdf", _pdf(), "application/pdf"))]
    )
    assert response.status_code == 200
    result = response.json()[0]
    assert result["status"] == "completed"
    assert result["page_count"] == PAGE_COUNT

    download = await client.get(f"/api/download/{result['id']}")
    assert download.status_code == 200
    with zipfile.ZipFile(io.BytesIO(download.content)) as zf:
        names = zf.namelist()
    assert len(names) == PAGE_COUNT
    assert names[0].endswith("_page_1.jpg")


@pytest.mark.asyncio
async def test_merge_preserves_text_and_size(client: AsyncClient):
    response = await client.post(
        "/api/merge",
        files=[
            ("files", ("a.pdf", _pdf(), "application/pdf")),
            ("files", ("b.pdf", _pdf(), "application/pdf")),
        ],
    )
    assert response.status_code == 200
    result = response.json()
    assert result["status"] == "completed"
    assert result["page_count"] == PAGE_COUNT * 2

    download = await client.get(f"/api/download-pdf/{result['id']}")
    assert download.status_code == 200
    assert "PDFeate" in _text_of(download.content)
    # Native merge keeps the document small instead of rasterizing every page.
    assert len(download.content) < len(_pdf()) * 3


@pytest.mark.asyncio
async def test_split_by_ranges(client: AsyncClient):
    response = await client.post(
        "/api/split",
        files=[_upload()],
        data={"mode": "ranges", "ranges": "1-2,3"},
    )
    assert response.status_code == 200
    result = response.json()
    assert result["status"] == "completed"

    download = await client.get(f"/api/download/{result['id']}")
    with zipfile.ZipFile(io.BytesIO(download.content)) as zf:
        assert len(zf.namelist()) == 2


@pytest.mark.asyncio
async def test_extract_pages_as_single_pdf(client: AsyncClient):
    response = await client.post(
        "/api/extract",
        files=[_upload()],
        data={"pages": "1,3", "output": "pdf"},
    )
    assert response.status_code == 200
    result = response.json()
    assert result["page_count"] == 2

    download = await client.get(f"/api/download-pdf/{result['id']}")
    assert "Page 3" in _text_of(download.content)


@pytest.mark.asyncio
async def test_watermark_keeps_page_count(client: AsyncClient):
    response = await client.post(
        "/api/watermark",
        files=[_upload()],
        data={"text": "CONFIDENCIAL", "opacity": "0.3", "position": "center"},
    )
    assert response.status_code == 200
    result = response.json()
    assert result["status"] == "completed"
    assert result["page_count"] == PAGE_COUNT

    download = await client.get(f"/api/download-pdf/{result['id']}")
    assert download.status_code == 200
    assert len(PdfReader(io.BytesIO(download.content)).pages) == PAGE_COUNT



def _blank_pdf(*, rotation: int = 0, cropbox=None) -> bytes:
    writer = PdfWriter()
    page = writer.add_blank_page(width=595, height=842)
    if cropbox is not None:
        page.cropbox = RectangleObject(cropbox)
    if rotation:
        page.rotate(rotation)
    buffer = io.BytesIO()
    writer.write(buffer)
    return buffer.getvalue()


def _is_dark(content: bytes) -> bool:
    image = convert_from_bytes(content, dpi=50)[0].convert("L")
    return image.getextrema()[0] < 200


@pytest.mark.asyncio
async def test_watermark_preserves_original_text(client: AsyncClient):
    response = await client.post(
        "/api/watermark",
        files=[_upload()],
        data={"text": "CONFIDENCIAL", "opacity": "0.4", "position": "center"},
    )
    assert response.status_code == 200
    result = response.json()
    assert result["status"] == "completed"

    download = await client.get(f"/api/download-pdf/{result['id']}")
    text = _text_of(download.content)

    # A vector overlay keeps the original text selectable and stays small.
    assert "PDFeate" in text
    assert "CONFIDENCIAL" in text
    assert len(download.content) < len(_pdf()) * 3
    # Latin text uses base-14 Helvetica, so no font is embedded.
    assert b"/FontFile" not in download.content
    assert b"/ca 0.4" in download.content


@pytest.mark.asyncio
@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
async def test_watermark_is_visible_on_rotated_pages(
    client: AsyncClient, rotation: int
):
    response = await client.post(
        "/api/watermark",
        files=[("file", ("rot.pdf", _blank_pdf(rotation=rotation), "application/pdf"))],
        data={"text": "WM", "opacity": "0.8", "position": "center"},
    )
    assert response.status_code == 200
    result = response.json()
    assert result["status"] == "completed"

    download = await client.get(f"/api/download-pdf/{result['id']}")
    page = PdfReader(io.BytesIO(download.content)).pages[0]

    assert page.rotation == 0
    assert _is_dark(download.content)


@pytest.mark.asyncio
async def test_watermark_lands_inside_the_cropbox(client: AsyncClient):
    source = _blank_pdf(cropbox=[0, 0, 300, 400])
    response = await client.post(
        "/api/watermark",
        files=[("file", ("crop.pdf", source, "application/pdf"))],
        data={"text": "WM", "opacity": "0.8", "position": "center"},
    )
    assert response.status_code == 200
    result = response.json()

    download = await client.get(f"/api/download-pdf/{result['id']}")
    image = convert_from_bytes(download.content, dpi=50, use_cropbox=True)[0]

    assert image.convert("L").getextrema()[0] < 200


@pytest.mark.asyncio
async def test_watermark_rejects_long_or_control_text(client: AsyncClient):
    too_long = await client.post(
        "/api/watermark",
        files=[_upload()],
        data={"text": "x" * 201},
    )
    assert too_long.status_code == 400
    assert "200" in too_long.json()["detail"]

    control = await client.post(
        "/api/watermark",
        files=[_upload()],
        data={"text": "linea1\nlinea2"},
    )
    assert control.status_code == 400


@pytest.mark.asyncio
async def test_watermark_accepts_owner_locked_pdfs(client: AsyncClient):
    writer = PdfWriter()
    writer.add_blank_page(width=595, height=842)
    writer.encrypt(user_password="", owner_password="owner")
    buffer = io.BytesIO()
    writer.write(buffer)

    response = await client.post(
        "/api/watermark",
        files=[("file", ("locked.pdf", buffer.getvalue(), "application/pdf"))],
        data={"text": "WM", "opacity": "0.5"},
    )
    assert response.status_code == 200
    assert response.json()["status"] == "completed"


@pytest.mark.skipif(
    not Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf").exists(),
    reason="DejaVu font not installed",
)
@pytest.mark.asyncio
async def test_watermark_supports_unicode_with_embedded_font(client: AsyncClient):
    response = await client.post(
        "/api/watermark",
        files=[_upload()],
        data={"text": "ПРИВЕТ", "opacity": "0.6"},
    )
    assert response.status_code == 200
    result = response.json()

    download = await client.get(f"/api/download-pdf/{result['id']}")
    assert "ПРИВЕТ" in _text_of(download.content)
    assert b"/FontFile" in download.content


@pytest.mark.asyncio
async def test_protect_then_unlock_roundtrip(client: AsyncClient):
    protected = await client.post(
        "/api/protect", files=[_upload()], data={"password": "1234"}
    )
    assert protected.status_code == 200
    protected_id = protected.json()["id"]

    protected_pdf = await client.get(f"/api/download-pdf/{protected_id}")
    assert PdfReader(io.BytesIO(protected_pdf.content)).is_encrypted

    unlocked = await client.post(
        "/api/unlock",
        files=[("file", ("protected.pdf", protected_pdf.content, "application/pdf"))],
        data={"password": "1234"},
    )
    assert unlocked.status_code == 200
    result = unlocked.json()
    assert result["page_count"] == PAGE_COUNT

    unlocked_pdf = await client.get(f"/api/download-pdf/{result['id']}")
    assert not PdfReader(io.BytesIO(unlocked_pdf.content)).is_encrypted


@pytest.mark.asyncio
async def test_unlock_wrong_password_reports_error(client: AsyncClient):
    protected = await client.post(
        "/api/protect", files=[_upload()], data={"password": "1234"}
    )
    protected_pdf = await client.get(f"/api/download-pdf/{protected.json()['id']}")

    unlocked = await client.post(
        "/api/unlock",
        files=[("file", ("protected.pdf", protected_pdf.content, "application/pdf"))],
        data={"password": "9999"},
    )
    assert unlocked.status_code == 200
    assert unlocked.json()["status"] == "error"
    assert "Contraseña" in unlocked.json()["error_detail"]


@pytest.mark.asyncio
@pytest.mark.skipif(shutil.which("gs") is None, reason="ghostscript not installed")
async def test_compress_returns_valid_pdf(client: AsyncClient):
    response = await client.post(
        "/api/compress", files=[_upload()], data={"quality": "60", "reduce_dpi": "true"}
    )
    assert response.status_code == 200
    result = response.json()
    assert result["status"] == "completed"

    download = await client.get(f"/api/download-pdf/{result['id']}")
    assert len(PdfReader(io.BytesIO(download.content)).pages) == PAGE_COUNT


@pytest.mark.asyncio
async def test_page_limit_is_enforced_before_processing(client: AsyncClient, monkeypatch):
    monkeypatch.setattr(pdf_router, "MAX_PAGES", 2)
    response = await client.post(
        "/api/upload", files=[("files", ("sample.pdf", _pdf(), "application/pdf"))]
    )
    assert response.status_code == 400
    assert "máximo" in response.json()["detail"]


@pytest.mark.asyncio
async def test_invalid_pdf_content_is_rejected(client: AsyncClient):
    response = await client.post(
        "/api/upload", files=[("files", ("fake.pdf", b"not a pdf", "application/pdf"))]
    )
    assert response.status_code == 400
    assert "válido" in response.json()["detail"]


@pytest.mark.asyncio
async def test_total_upload_budget_is_enforced(client: AsyncClient, monkeypatch):
    from app.routers import common
    monkeypatch.setattr(common, "MAX_TOTAL_UPLOAD", 100)
    response = await client.post(
        "/api/merge",
        files=[
            ("files", ("a.pdf", _pdf(), "application/pdf")),
            ("files", ("b.pdf", _pdf(), "application/pdf")),
        ],
    )
    assert response.status_code == 413


@pytest.mark.asyncio
async def test_oversized_file_is_rejected_before_read(client: AsyncClient, monkeypatch):
    from app.routers import common
    monkeypatch.setattr(common, "MAX_FILE_SIZE", 10)
    response = await client.post(
        "/api/upload", files=[("files", ("big.pdf", _pdf(), "application/pdf"))]
    )
    assert response.status_code == 413


def test_sweep_uploads_removes_old_files(tmp_path: Path):
    now = time.time()
    old = tmp_path / "old.zip"
    fresh = tmp_path / "fresh.zip"
    old.write_bytes(b"x")
    fresh.write_bytes(b"y")
    os.utime(old, (now - 7200, now - 7200))
    os.utime(fresh, (now, now))

    removed = sweep_uploads(tmp_path, 3600, now=now)

    assert removed == 1
    assert not old.exists()
    assert fresh.exists()


def test_page_sort_key_orders_pages_numerically():
    paths = ["x-1.jpg", "x-10.jpg", "x-2.jpg", "x-11.jpg"]
    assert sorted(paths, key=_page_sort_key) == ["x-1.jpg", "x-2.jpg", "x-10.jpg", "x-11.jpg"]


def test_safe_stem_strips_path_traversal():
    assert safe_stem("../../evil name.pdf") == "evil name"
    assert safe_stem("..\\..\\evil.pdf") == "evil"
    assert safe_stem("") == "documento"


@pytest.mark.asyncio
async def test_merge_accepts_images(client: AsyncClient):
    buf = io.BytesIO()
    Image.new("RGB", (600, 400), (200, 30, 30)).save(buf, format="PNG")
    image_bytes = buf.getvalue()

    response = await client.post(
        "/api/merge",
        files=[
            ("files", ("a.pdf", _pdf(), "application/pdf")),
            ("files", ("photo.png", image_bytes, "image/png")),
        ],
    )
    assert response.status_code == 200
    result = response.json()
    assert result["status"] == "completed"
    assert result["page_count"] == PAGE_COUNT + 1

    download = await client.get(f"/api/download-pdf/{result['id']}")
    assert len(PdfReader(io.BytesIO(download.content)).pages) == PAGE_COUNT + 1


@pytest.mark.asyncio
async def test_owner_password_only_pdf_is_accepted(client: AsyncClient):
    writer = PdfWriter()
    for _ in range(2):
        writer.add_blank_page(width=595, height=842)
    writer.encrypt(user_password="", owner_password="owner-secret")
    buf = io.BytesIO()
    writer.write(buf)

    response = await client.post(
        "/api/upload",
        files=[("files", ("owner.pdf", buf.getvalue(), "application/pdf"))],
    )
    assert response.status_code == 200
    result = response.json()[0]
    assert result["status"] == "completed"
    assert result["page_count"] == 2


@pytest.mark.asyncio
async def test_organize_apply_rejects_path_traversal_id(client: AsyncClient):
    response = await client.post(
        "/api/organize/apply",
        json={
            "file_id": "../tests/fixtures/sample",
            "pages": [{"page": 1, "rotate": 0}],
        },
    )
    assert response.status_code == 200
    assert response.json()["status"] == "error"
    assert "Identificador" in response.json()["error_detail"]


@pytest.mark.asyncio
async def test_concurrent_thumbnail_requests_return_complete_jpegs(client: AsyncClient):
    uploaded = await client.post("/api/organize/upload", files=[_upload()])
    file_id = uploaded.json()["id"]

    cached = UPLOAD_DIR / f"{file_id}_thumb_1.jpg"
    cached.unlink(missing_ok=True)

    first, second = await asyncio.gather(
        client.get(f"/api/organize/thumbnail/{file_id}/1"),
        client.get(f"/api/organize/thumbnail/{file_id}/1"),
    )

    assert first.status_code == second.status_code == 200
    # Both must be a complete JPEG (atomic replace, never a truncated file).
    assert first.content.startswith(b"\xff\xd8")
    assert second.content.startswith(b"\xff\xd8")


@pytest.mark.asyncio
async def test_run_heavy_releases_permit_on_error():
    from app.routers import common

    before = common.job_semaphore._value

    def boom():
        raise RuntimeError("boom")

    with pytest.raises(RuntimeError):
        await common.run_heavy(boom)

    assert common.job_semaphore._value == before
    assert await common.run_heavy(lambda: 42) == 42

