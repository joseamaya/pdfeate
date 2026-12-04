import logging
import os
import re
import time
import uuid
from contextvars import ContextVar

from starlette.datastructures import MutableHeaders
from starlette.responses import JSONResponse

from app.config import LOG_LEVEL
from app.services.rate_limit import client_ip_from_scope

REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
request_id_var: ContextVar[str] = ContextVar("request_id", default="-")

logger = logging.getLogger("pdfeate")
access_logger = logging.getLogger("pdfeate.access")

_sentry_initialized = False


class RequestIdFilter(logging.Filter):
    """Add the current request id to every log record."""

    def filter(self, record: logging.LogRecord) -> bool:
        record.request_id = request_id_var.get()
        return True


def setup_logging() -> None:
    root = logging.getLogger()
    if not any(getattr(handler, "_pdfeate_handler", False) for handler in root.handlers):
        handler = logging.StreamHandler()
        handler.setFormatter(
            logging.Formatter(
                "%(asctime)s %(levelname)-7s [%(request_id)s] %(name)s: %(message)s"
            )
        )
        handler.addFilter(RequestIdFilter())
        handler._pdfeate_handler = True  # type: ignore[attr-defined]
        root.addHandler(handler)

    root.setLevel(LOG_LEVEL)
    # Access lines stay on even when LOG_LEVEL is raised to reduce noise.
    access_logger.setLevel(logging.INFO)


def _sample_rate() -> float:
    try:
        return float(os.getenv("SENTRY_TRACES_SAMPLE_RATE", "0"))
    except ValueError:
        return 0.0


def init_sentry() -> None:
    """Enable Sentry only when SENTRY_DSN is configured."""
    global _sentry_initialized
    dsn = os.getenv("SENTRY_DSN")
    if not dsn:
        return
    try:
        import sentry_sdk

        sentry_sdk.init(
            dsn=dsn,
            environment=os.getenv("ENV", "development"),
            traces_sample_rate=_sample_rate(),
            # /api/protect and /api/unlock carry passwords in form fields.
            max_request_body_size="never",
            send_default_pii=False,
        )
        _sentry_initialized = True
        logger.info("Sentry inicializado")
    except Exception:
        logger.exception("No se pudo inicializar Sentry")


def capture_exception(exc: BaseException, request_id: str) -> None:
    if not _sentry_initialized:
        return
    try:
        import sentry_sdk

        with sentry_sdk.isolation_scope() as scope:
            scope.set_tag("request_id", request_id)
            sentry_sdk.capture_exception(exc)
    except Exception:
        logger.exception("No se pudo enviar el error a Sentry")


def _query_suffix(scope) -> str:
    raw = scope.get("query_string", b"")
    if not raw:
        return ""
    return "?" + raw.decode("latin-1")


class RequestContextMiddleware:
    """Pure ASGI middleware: request id in logs/headers + one access line.

    Implemented in ASGI so it can:
    - add X-Request-ID to every response, including 429/500/preflight;
    - turn unhandled exceptions into a JSON 500 that still carries the id;
    - measure total response time and bytes (not just time to first byte).
    """

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        incoming = ""
        for key, value in scope.get("headers", []):
            if key == b"x-request-id":
                incoming = value.decode("latin-1")
                break
        request_id = incoming if REQUEST_ID_RE.fullmatch(incoming) else uuid.uuid4().hex

        token = request_id_var.set(request_id)
        scope.setdefault("state", {})["request_id"] = request_id

        started = time.perf_counter()
        status_code = 0
        bytes_sent = 0
        response_started = False

        async def send_with_id(message):
            nonlocal status_code, bytes_sent, response_started
            if message["type"] == "http.response.start":
                response_started = True
                status_code = message["status"]
                MutableHeaders(scope=message)["X-Request-ID"] = request_id
            elif message["type"] == "http.response.body":
                bytes_sent += len(message.get("body", b""))
            await send(message)

        try:
            await self.app(scope, receive, send_with_id)
        except Exception as exc:
            logger.exception(
                "Error no controlado en %s %s",
                scope.get("method", "-"),
                scope.get("path", "-"),
            )
            capture_exception(exc, request_id)
            if response_started:
                # Headers are already on the wire; just drop the connection.
                raise
            response = JSONResponse(
                {"detail": "Error interno del servidor."},
                status_code=500,
                headers={"X-Request-ID": request_id},
            )
            await response(scope, receive, send)
            access_logger.info(
                "%s %s%s -> 500 %.1fms ip=%s",
                scope.get("method", "-"),
                scope.get("path", "-"),
                _query_suffix(scope),
                (time.perf_counter() - started) * 1000,
                client_ip_from_scope(scope),
            )
        else:
            elapsed_ms = (time.perf_counter() - started) * 1000
            access_logger.info(
                "%s %s%s -> %s %.1fms %dB ip=%s",
                scope.get("method", "-"),
                scope.get("path", "-"),
                _query_suffix(scope),
                status_code or "-",
                elapsed_ms,
                bytes_sent,
                client_ip_from_scope(scope),
            )
        finally:
            request_id_var.reset(token)
