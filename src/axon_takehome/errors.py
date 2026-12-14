import logging
from collections.abc import Mapping
from http import HTTPStatus
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

from axon_takehome.middleware import request_id_var

error_logger = logging.getLogger("axon_takehome.errors")


class ApiError(Exception):
    def __init__(
        self,
        status_code: int,
        code: str,
        message: str,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.details = details or {}


def error_response(
    status_code: int,
    code: str,
    message: str,
    details: dict[str, Any] | None = None,
    headers: Mapping[str, str] | None = None,
) -> JSONResponse:
    error = {
        "code": code,
        "message": message,
        "details": details or {},
        "request_id": request_id_var.get(),
    }
    return JSONResponse({"error": error}, status_code, headers)


async def handle_api_error(_: Request, exc: ApiError) -> JSONResponse:
    if exc.status_code >= 500:
        error_logger.warning(
            'code=%s status=%d message="%s"',
            exc.code,
            exc.status_code,
            exc.message,
            extra={"request_id": request_id_var.get()},
        )
    return error_response(exc.status_code, exc.code, exc.message, exc.details)


async def handle_validation_error(
    _: Request, exc: RequestValidationError
) -> JSONResponse:
    errors = [
        {"loc": list(e["loc"]), "msg": e["msg"], "type": e["type"]}
        for e in exc.errors()
    ]
    return error_response(
        422,
        "invalid_query_parameter",
        "One or more query parameters are invalid.",
        {"errors": errors},
    )


async def handle_http_exception(_: Request, exc: HTTPException) -> JSONResponse:
    code = HTTPStatus(exc.status_code).phrase.lower().replace(" ", "_")
    return error_response(
        exc.status_code, code, exc.detail, headers=exc.headers
    )


async def handle_unexpected_error(_: Request, __: Exception) -> JSONResponse:
    return error_response(
        500,
        "internal_error",
        "Internal server error.",
        headers={"X-Request-ID": request_id_var.get()},
    )


def add_exception_handlers(app: FastAPI) -> None:
    app.exception_handler(ApiError)(handle_api_error)
    app.exception_handler(RequestValidationError)(handle_validation_error)
    app.exception_handler(HTTPException)(handle_http_exception)
    app.exception_handler(Exception)(handle_unexpected_error)
