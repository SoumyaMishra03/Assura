"""Request ID middleware and access logging without sensitive payloads."""

from __future__ import annotations

import logging
import re
import time
import uuid
from collections.abc import Awaitable, Callable

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from app.shared.core.context import reset_request_id, set_request_id
from app.shared.core.errors import error_envelope

logger = logging.getLogger("assura.access")
_REQUEST_ID_PATTERN = re.compile(r"^[A-Za-z0-9._:-]{1,64}$")


class RequestContextMiddleware(BaseHTTPMiddleware):
    async def dispatch(
        self,
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        candidate_request_id = request.headers.get("x-request-id", "")
        request_id = (
            candidate_request_id
            if _REQUEST_ID_PATTERN.fullmatch(candidate_request_id)
            else str(uuid.uuid4())
        )
        set_request_id(request_id)
        started = time.perf_counter()
        status_code = 500
        try:
            response = await call_next(request)
            status_code = response.status_code
        except Exception as exc:
            status_code = 500
            logger.error(
                "unhandled_exception",
                extra={"error_type": type(exc).__name__},
            )
            response = JSONResponse(
                status_code=500,
                content=error_envelope(
                    code="internal_error",
                    message="An unexpected error occurred.",
                ),
            )
        finally:
            duration_ms = round((time.perf_counter() - started) * 1000, 2)
            logger.info(
                "request_completed",
                extra={
                    "method": request.method,
                    "path": request.url.path,
                    "duration_ms": duration_ms,
                    "status_code": status_code,
                },
            )
            reset_request_id()
        response.headers["x-request-id"] = request_id
        return response
