import ipaddress
import threading
import time
from collections import OrderedDict, deque
from math import ceil

from starlette.datastructures import Headers
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse

from app.config import (
    RATE_LIMIT_ENABLED,
    RATE_LIMIT_GET_REQUESTS,
    RATE_LIMIT_REQUESTS,
    RATE_LIMIT_WINDOW_SECONDS,
    TRUST_PROXY_HEADERS,
    UPLOAD_BYTES_PER_MINUTE,
)

EXEMPT_PATHS = {"/api/health"}
UPLOAD_PATHS = (
    "/api/upload",
    "/api/merge",
    "/api/compress",
    "/api/extract",
    "/api/watermark",
    "/api/protect",
    "/api/unlock",
    "/api/organize/upload",
    "/api/jobs",
)
MAX_TRACKED_CLIENTS = 10_000


class SlidingWindowLimiter:
    """In-process per-key rate limiter (single uvicorn worker).

    Keys are hard-capped: the oldest key is evicted when max_clients is
    reached, so a burst of distinct clients can never grow memory or make the
    hot path O(n).
    """

    def __init__(
        self,
        limit: int,
        window_seconds: int,
        *,
        max_clients: int = MAX_TRACKED_CLIENTS,
        clock=time.monotonic,
    ):
        self.limit = limit
        self.window_seconds = window_seconds
        self.max_clients = max_clients
        self._clock = clock
        self._hits: OrderedDict[str, deque[float]] = OrderedDict()
        self._lock = threading.Lock()

    def check(self, key: str) -> tuple[bool, int, float]:
        """Return (allowed, remaining, retry_after_seconds)."""
        now = self._clock()
        with self._lock:
            hits = self._hits.get(key)
            if hits is None:
                hits = deque()
                self._hits[key] = hits
                while len(self._hits) > self.max_clients:
                    self._hits.popitem(last=False)
            else:
                self._hits.move_to_end(key)

            cutoff = now - self.window_seconds
            while hits and hits[0] <= cutoff:
                hits.popleft()

            if len(hits) >= self.limit:
                retry_after = hits[0] + self.window_seconds - now
                return False, 0, max(retry_after, 0.0)

            hits.append(now)
            return True, self.limit - len(hits), 0.0

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


write_limiter = SlidingWindowLimiter(RATE_LIMIT_REQUESTS, RATE_LIMIT_WINDOW_SECONDS)
read_limiter = SlidingWindowLimiter(
    RATE_LIMIT_GET_REQUESTS, RATE_LIMIT_WINDOW_SECONDS
)


class ByteWindowLimiter:
    """Per-key sliding window over uploaded bytes (single worker)."""

    def __init__(
        self,
        limit_bytes: int,
        window_seconds: int,
        *,
        max_clients: int = MAX_TRACKED_CLIENTS,
        clock=time.monotonic,
    ):
        self.limit_bytes = limit_bytes
        self.window_seconds = window_seconds
        self.max_clients = max_clients
        self._clock = clock
        self._hits: OrderedDict[str, deque[tuple[float, int]]] = OrderedDict()
        self._lock = threading.Lock()

    def check(self, key: str, amount: int) -> tuple[bool, int, float]:
        """Return (allowed, remaining_bytes, retry_after_seconds)."""
        now = self._clock()
        with self._lock:
            hits = self._hits.get(key)
            if hits is None:
                hits = deque()
                self._hits[key] = hits
                while len(self._hits) > self.max_clients:
                    self._hits.popitem(last=False)
            else:
                self._hits.move_to_end(key)

            cutoff = now - self.window_seconds
            while hits and hits[0][0] <= cutoff:
                hits.popleft()

            used = sum(size for _, size in hits)
            if used + amount > self.limit_bytes:
                # Wait until enough of the oldest bytes leave the window.
                needed = used + amount - self.limit_bytes
                freed = 0
                retry_at = now + self.window_seconds
                for timestamp, size in hits:
                    freed += size
                    retry_at = timestamp + self.window_seconds
                    if freed >= needed:
                        break
                return (
                    False,
                    max(self.limit_bytes - used, 0),
                    max(retry_at - now, 0.0),
                )

            hits.append((now, amount))
            return True, max(self.limit_bytes - used - amount, 0), 0.0

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


upload_limiter = ByteWindowLimiter(UPLOAD_BYTES_PER_MINUTE, RATE_LIMIT_WINDOW_SECONDS)


def _is_upload_path(path: str) -> bool:
    return any(path == prefix or path.startswith(prefix + "/") for prefix in UPLOAD_PATHS)


def _valid_ip(value: str) -> str | None:
    try:
        return str(ipaddress.ip_address(value.strip()))
    except ValueError:
        return None


def client_ip_from_scope(scope) -> str:
    """Real client IP.

    On Render, X-Forwarded-For is client-controlled (the edge appends to what
    the client sent), so only Cloudflare headers are trusted. They are
    overwritten at the edge and cannot be forged.
    """
    if TRUST_PROXY_HEADERS:
        headers = Headers(scope=scope)
        for name in ("cf-connecting-ip", "true-client-ip"):
            ip = _valid_ip(headers.get(name, ""))
            if ip:
                return ip

    client = scope.get("client")
    return client[0] if client else "unknown"


class RateLimitMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request, call_next):
        path = request.url.path.rstrip("/") or "/"
        if not RATE_LIMIT_ENABLED or not path.startswith("/api/") or path in EXEMPT_PATHS:
            return await call_next(request)

        limiter = read_limiter if request.method in {"GET", "HEAD"} else write_limiter
        ip = client_ip_from_scope(request.scope)
        allowed, remaining, retry_after = limiter.check(ip)

        if not allowed:
            return JSONResponse(
                status_code=429,
                content={
                    "detail": "Demasiadas solicitudes. Inténtalo de nuevo en unos segundos."
                },
                headers={
                    "Retry-After": str(max(1, ceil(retry_after))),
                    "X-RateLimit-Limit": str(limiter.limit),
                    "X-RateLimit-Remaining": "0",
                },
            )

        # Byte quota for uploads: request-count limits alone do not bound CPU.
        byte_remaining: int | None = None
        if request.method in {"POST", "PUT", "PATCH"} and _is_upload_path(path):
            declared = request.headers.get("content-length")
            transfer_encoding = request.headers.get("transfer-encoding")

            # A chunked upload cannot be measured up front and would bypass
            # the quota silently.
            if not declared and transfer_encoding:
                return JSONResponse(
                    status_code=411,
                    content={
                        "detail": "Las subidas requieren la cabecera Content-Length."
                    },
                )

            try:
                amount = int(declared) if declared else 0
            except ValueError:
                amount = 0

            if amount > 0:
                allowed_bytes, remaining_bytes, retry_bytes = upload_limiter.check(
                    ip, amount
                )
                if not allowed_bytes:
                    return JSONResponse(
                        status_code=429,
                        content={
                            "detail": "Has superado la cuota de subida. Inténtalo de nuevo en unos segundos."
                        },
                        headers={
                            "Retry-After": str(max(1, ceil(retry_bytes))),
                            "X-RateLimit-Limit": str(limiter.limit),
                            "X-RateLimit-Remaining": "0",
                            "X-Upload-Quota-Remaining": str(remaining_bytes),
                        },
                    )
                byte_remaining = remaining_bytes

        response = await call_next(request)
        response.headers["X-RateLimit-Limit"] = str(limiter.limit)
        response.headers["X-RateLimit-Remaining"] = str(remaining)
        if byte_remaining is not None:
            response.headers["X-Upload-Quota-Remaining"] = str(byte_remaining)
        return response
