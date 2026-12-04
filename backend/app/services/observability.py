import logging
import os
import re
import time
import uuid
from contextvars import ContextVar

from starlette.middleware.base import BaseHTTPMiddleware

REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
request_id_var: ContextVar[str] = ContextVar("request_id", default="-")

logger = logging.getLogger("pdfeate")
access_logger = logging.getLogger("pdfeate.access")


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

    level = os.getenv("LOG_LEVEL", "INFO").upper()
    root.setLevel(level)


def init_sentry() -> None:
    """Enable Sentry only when SENTRY_DSN is configured."""
    dsn = os.getenv("SENTRY_DSN")
    if not dsn:
        return
    try:
        import sentry_sdk

        sentry_sdk.init(
            dsn=dsn,
            environment=os.getenv("ENV", "development"),
            traces_sample_rate=float(os.getenv("SENTRY_TRACES_SAMPLE_RATE", "0")),
        )
        logger.info("Sentry inicializado")
    except Exception:
        logger.exception("No se pudo inicializar Sentry")


class RequestContextMiddleware(BaseHTTPMiddleware):
    """Attach a request id to logs and responses, and log one access line."""

    async def dispatch(self, request, call_next):
        incoming = request.headers.get("x-request-id", "")
        request_id = incoming if REQUEST_ID_RE.fullmatch(incoming) else uuid.uuid4().hex
        token = request_id_var.set(request_id)
        start = time.perf_counter()

        try:
            response = await call_next(request)
        except Exception:
            logger.exception(
                "Error no controlado en %s %s", request.method, request.url.path
            )
            request_id_var.reset(token)
            raise

        elapsed_ms = (time.perf_counter() - start) * 1000
        access_logger.info(
            "%s %s -> %s %.1fms",
            request.method,
            request.url.path,
            response.status_code,
            elapsed_ms,
        )
        response.headers["X-Request-ID"] = request_id
        request_id_var.reset(token)
        return response
