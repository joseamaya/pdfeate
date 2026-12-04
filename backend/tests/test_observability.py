import logging

import pytest
from httpx import AsyncClient
from starlette.applications import Starlette
from starlette.routing import Route
from starlette.testclient import TestClient

from app.services import observability, rate_limit
from app.services.observability import REQUEST_ID_RE, RequestContextMiddleware
from app.services.rate_limit import read_limiter, write_limiter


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


@pytest.mark.asyncio
async def test_unhandled_errors_return_json_500_with_request_id(client: AsyncClient):
    app = Starlette()

    async def boom(request):
        raise RuntimeError("boom")

    app.router.routes.append(Route("/boom", boom))
    app.add_middleware(RequestContextMiddleware)

    with TestClient(app) as test_client:
        response = test_client.get("/boom")

    assert response.status_code == 500
    assert response.json()["detail"] == "Error interno del servidor."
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


def test_limiter_hard_caps_tracked_clients():
    limiter = rate_limit.SlidingWindowLimiter(5, 60, max_clients=2)

    limiter.check("a")
    limiter.check("b")
    limiter.check("c")

    assert len(limiter._hits) == 2
    assert "a" not in limiter._hits


@pytest.mark.asyncio
async def test_write_rate_limit_returns_429(client: AsyncClient, monkeypatch):
    monkeypatch.setattr(write_limiter, "limit", 2)

    first = await client.post("/api/does-not-exist")
    second = await client.post("/api/does-not-exist")
    third = await client.post("/api/does-not-exist")

    assert first.status_code == 404
    assert second.status_code == 404
    assert second.headers["x-ratelimit-remaining"] == "0"
    assert third.status_code == 429
    assert third.headers["retry-after"] == "60"
    assert third.headers["x-ratelimit-limit"] == "2"
    assert third.headers["x-request-id"]

    # Health checks are exempt so Render never marks the service unhealthy.
    health = await client.get("/api/health")
    assert health.status_code == 200


@pytest.mark.asyncio
async def test_reads_use_a_separate_higher_bucket(client: AsyncClient, monkeypatch):
    monkeypatch.setattr(read_limiter, "limit", 1)
    monkeypatch.setattr(write_limiter, "limit", 1)

    assert (await client.get("/api/does-not-exist")).status_code == 404
    assert (await client.get("/api/does-not-exist")).status_code == 429
    # A GET does not consume the write bucket.
    assert (await client.post("/api/does-not-exist")).status_code == 404


@pytest.mark.asyncio
async def test_forwarded_for_is_not_trusted(client: AsyncClient, monkeypatch):
    monkeypatch.setattr(rate_limit, "TRUST_PROXY_HEADERS", True)
    monkeypatch.setattr(write_limiter, "limit", 2)

    # Rotating the forgeable X-Forwarded-For must not create new buckets.
    for _ in range(2):
        response = await client.post(
            "/api/does-not-exist",
            headers={
                "CF-Connecting-IP": "198.51.100.7",
                "X-Forwarded-For": "203.0.113.99",
            },
        )
        assert response.status_code == 404

    blocked = await client.post(
        "/api/does-not-exist",
        headers={
            "CF-Connecting-IP": "198.51.100.7",
            "X-Forwarded-For": "203.0.113.98",
        },
    )
    assert blocked.status_code == 429

    # A different Cloudflare client IP gets its own bucket.
    other = await client.post(
        "/api/does-not-exist",
        headers={"CF-Connecting-IP": "198.51.100.8"},
    )
    assert other.status_code == 404


@pytest.mark.asyncio
async def test_rate_limit_can_be_disabled(client: AsyncClient, monkeypatch):
    monkeypatch.setattr(rate_limit, "RATE_LIMIT_ENABLED", False)
    monkeypatch.setattr(write_limiter, "limit", 1)

    for _ in range(3):
        assert (await client.post("/api/does-not-exist")).status_code == 404


@pytest.mark.asyncio
async def test_access_log_has_request_id_and_client(
    client: AsyncClient, caplog
):
    with caplog.at_level(logging.INFO, logger="pdfeate.access"):
        await client.get("/api/health?probe=1")

    line = next(
        record.getMessage()
        for record in caplog.records
        if record.name == "pdfeate.access" and "GET /api/health" in record.getMessage()
    )
    assert "?probe=1" in line
    assert "-> 200" in line
    assert "ip=" in line
    record = next(r for r in caplog.records if r.name == "pdfeate.access")
    assert REQUEST_ID_RE.fullmatch(record.request_id)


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


def test_sentry_is_noop_without_dsn(monkeypatch):
    import sentry_sdk

    called = []
    monkeypatch.setattr(sentry_sdk, "init", lambda **kwargs: called.append(kwargs))
    monkeypatch.delenv("SENTRY_DSN", raising=False)
    monkeypatch.setattr(observability, "_sentry_initialized", False)

    observability.init_sentry()

    assert called == []
    assert observability._sentry_initialized is False


def test_sentry_initializes_with_dsn(monkeypatch):
    import sentry_sdk

    called = {}
    monkeypatch.setattr(sentry_sdk, "init", lambda **kwargs: called.update(kwargs))
    monkeypatch.setenv("SENTRY_DSN", "https://public@example.com/1")
    monkeypatch.setattr(observability, "_sentry_initialized", False)

    observability.init_sentry()

    assert called["dsn"] == "https://public@example.com/1"
    assert called["max_request_body_size"] == "never"
    assert observability._sentry_initialized is True
