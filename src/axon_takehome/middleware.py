import logging
import re
from collections.abc import Awaitable, Callable
from contextvars import ContextVar
from urllib.parse import quote
from uuid import uuid4

from fastapi import Request, Response

request_id_var: ContextVar[str] = ContextVar("request_id", default="-")
access_logger = logging.getLogger("axon_takehome.access")

_SAFE_REQUEST_ID = re.compile(r"[A-Za-z0-9._-]{1,128}")


async def request_id_middleware(
    request: Request, call_next: Callable[[Request], Awaitable[Response]]
) -> Response:
    incoming = request.headers.get("X-Request-ID", "")
    request_id = (
        incoming if _SAFE_REQUEST_ID.fullmatch(incoming) else uuid4().hex
    )
    request_id_var.set(request_id)
    timer = request.app.state.timer
    start = timer()
    status = 500
    try:
        response = await call_next(request)
        status = response.status_code
    finally:
        access_logger.info(
            "method=%s path=%s status=%d duration_ms=%.1f",
            request.method,
            quote(request.url.path),
            status,
            (timer() - start) * 1000,
            extra={"request_id": request_id},
        )
    response.headers["X-Request-ID"] = request_id
    return response


class RequestIdFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        record.request_id = request_id_var.get()
        return True
