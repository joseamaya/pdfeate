import pytest
from httpx import AsyncClient

from app.services import rate_limit
from app.services.rate_limit import upload_limiter


def test_byte_limiter_sliding_window():
    clock = [0.0]
    limiter = rate_limit.ByteWindowLimiter(100, 10, clock=lambda: clock[0])

    assert limiter.check("ip", 60)[0] is True
    allowed, remaining, retry_after = limiter.check("ip", 60)
    assert allowed is False
    assert remaining == 40
    assert retry_after == pytest.approx(10.0)

    # Exactly the remaining budget is allowed.
    assert limiter.check("ip", 40)[0] is True

    clock[0] = 10.1
    assert limiter.check("ip", 100)[0] is True
    assert limiter.check("other", 100)[0] is True


def test_byte_limiter_caps_tracked_clients():
    limiter = rate_limit.ByteWindowLimiter(10, 60, max_clients=2)
    limiter.check("a", 1)
    limiter.check("b", 1)
    limiter.check("c", 1)

    assert len(limiter._hits) == 2
    assert "a" not in limiter._hits


@pytest.mark.asyncio
async def test_upload_quota_rejects_oversized_requests(
    client: AsyncClient, monkeypatch
):
    monkeypatch.setattr(upload_limiter, "limit_bytes", 10)

    response = await client.post(
        "/api/upload",
        files=[("files", ("sample.pdf", b"%PDF-1.4 fake body", "application/pdf"))],
    )

    assert response.status_code == 429
    assert "cuota de subida" in response.json()["detail"]
    assert "retry-after" in response.headers
    assert response.headers["x-upload-quota-remaining"] == "10"


@pytest.mark.asyncio
async def test_non_upload_paths_ignore_the_byte_quota(
    client: AsyncClient, monkeypatch
):
    monkeypatch.setattr(upload_limiter, "limit_bytes", 1)

    # Downloads are GET and must not consume the upload budget.
    response = await client.get("/api/download/nonexistent")
    assert response.status_code == 404

    # JSON-only endpoints are not uploads either.
    response = await client.post(
        "/api/organize/apply", json={"file_id": "x", "pages": []}
    )
    assert response.status_code == 400


@pytest.mark.asyncio
async def test_upload_without_content_length_is_rejected(
    client: AsyncClient, monkeypatch
):
    monkeypatch.setattr(upload_limiter, "limit_bytes", 1024 * 1024)

    async def body():
        yield b"%PDF-1.4 chunked"

    response = await client.post("/api/upload", content=body())

    assert response.status_code == 411
    assert "Content-Length" in response.json()["detail"]
