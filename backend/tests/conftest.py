import os

# Keep the suite hermetic: these are read at import time by app.config.
for _name in (
    "ALLOWED_ORIGINS",
    "RATE_LIMIT_ENABLED",
    "TRUST_PROXY_HEADERS",
    "TRUST_FORWARDED_FOR",
    "SENTRY_DSN",
):
    os.environ.pop(_name, None)

import pytest
import pytest_asyncio

from app.services.rate_limit import read_limiter, upload_limiter, write_limiter


@pytest.fixture(autouse=True)
def _reset_rate_limiters():
    read_limiter.reset()
    write_limiter.reset()
    upload_limiter.reset()
    yield
    read_limiter.reset()
    write_limiter.reset()
    upload_limiter.reset()


@pytest_asyncio.fixture
async def client():
    from httpx import AsyncClient, ASGITransport
    from app.main import app

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac
