import pytest
from httpx import AsyncClient

from app.services import rate_limit
from app.services.observability import REQUEST_ID_RE, init_sentry


@pytest.mark.asyncio
async def test_request_id_header_is_present_and_valid(client: AsyncClient):
    response = await client.get("/api/health")

    request_id = response.headers.get("x-request-id")
    assert request_id
    assert REQUEST_ID_RE.fullmatch(request_id)


@pytest.mark.asyncio
async def test_incoming_request_id_is_echoed(client: AsyncClient):
    response = await client.get("/api/health", headers={"X-Request-ID": "abc-123"})

    assert response.headers["x-request-id"] == "abc-123"


@pytest.mark.asyncio
async def test_invalid_request_id_is_replaced(client: AsyncClient):
    response = await client.get(
        "/api/health", headers={"X-Request-ID": "bad id with spaces"}
    )

    assert response.headers["x-request-id"] != "bad id with spaces"
    assert REQUEST_ID_RE.fullmatch(response.headers["x-request-id"])


def test_limiter_blocks_after_limit_and_expires():
    clock = [0.0]
    limiter = rate_limit.SlidingWindowLimiter(2, 10, clock=lambda: clock[0])

    assert limiter.check("ip")[:2] == (True, 1)
    assert limiter.check("ip")[:2] == (True, 0)

    allowed, remaining, retry_after = limiter.check("ip")
    assert allowed is False
    assert remaining == 0
    assert retry_after == pytest.approx(10.0)

    clock[0] = 10.1
    assert limiter.check("ip")[0] is True
    assert limiter.check("other-ip")[0] is True


@pytest.mark.asyncio
async def test_rate_limit_middleware_returns_429(client: AsyncClient, monkeypatch):
    monkeypatch.setattr(rate_limit.limiter, "limit", 2)

    first = await client.get("/api/does-not-exist")
    second = await client.get("/api/does-not-exist")
    third = await client.get("/api/does-not-exist")

    assert first.status_code == 404
    assert second.status_code == 404
    assert second.headers["x-ratelimit-remaining"] == "0"
    assert third.status_code == 429
    assert "retry-after" in third.headers
    assert third.headers["x-ratelimit-limit"] == "2"
    assert third.headers["x-request-id"]

    # Health checks are exempt so Render never marks the service unhealthy.
    health = await client.get("/api/health")
    assert health.status_code == 200


@pytest.mark.asyncio
async def test_foreign_origin_gets_no_cors_headers(client: AsyncClient):
    response = await client.options(
        "/api/upload",
        headers={
            "Origin": "https://evil.example",
            "Access-Control-Request-Method": "POST",
        },
    )

    assert "access-control-allow-origin" not in response.headers


def test_sentry_is_a_noop_without_dsn(monkeypatch):
    monkeypatch.delenv("SENTRY_DSN", raising=False)
    assert init_sentry() is None
