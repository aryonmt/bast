"""API error model and FastAPI exception handlers."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict

from bast_agent.kernel.errors import BastError
from bast_agent.kernel.redaction import redact

if TYPE_CHECKING:
    from fastapi import FastAPI, Request

logger = logging.getLogger(__name__)


class ErrorResponse(BaseModel):
    """Machine-readable error payload returned by all REST endpoints."""

    model_config = ConfigDict(extra="forbid")

    code: str
    message: str


class ApiError(Exception):
    """Controlled HTTP error raised by API routes, auth, validation, or RunManager."""

    def __init__(self, status_code: int, code: str, message: str) -> None:
        """Initialize an API error.

        Args:
            status_code: HTTP status code (for example 401, 403, 404, 409, 422).
            code: Stable machine-readable error code.
            message: Short human-readable error description without secrets.
        """
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message


def _json_error(status_code: int, code: str, message: str) -> JSONResponse:
    safe_message = str(redact(message))
    body = ErrorResponse(code=code, message=safe_message).model_dump()
    return JSONResponse(status_code=status_code, content=body)


def register_exception_handlers(app: FastAPI) -> None:
    """Attach structured JSON exception handlers to ``app``."""

    @app.exception_handler(ApiError)
    async def _handle_api_error(_request: Request, exc: ApiError) -> JSONResponse:
        return _json_error(exc.status_code, exc.code, exc.message)

    @app.exception_handler(RequestValidationError)
    async def _handle_validation_error(
        _request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        first_err: dict[str, Any] = exc.errors()[0] if exc.errors() else {}
        loc = ".".join(str(part) for part in first_err.get("loc", ()))
        msg = str(first_err.get("msg", "Invalid request body"))
        detail = f"{loc}: {msg}" if loc else msg
        return _json_error(422, "VALIDATION_ERROR", detail)

    @app.exception_handler(BastError)
    async def _handle_bast_error(_request: Request, exc: BastError) -> JSONResponse:
        status = 404 if exc.code == "RUN_NOT_FOUND" else 422
        return _json_error(status, exc.code, str(exc))

    @app.exception_handler(Exception)
    async def _handle_unexpected_error(request: Request, _exc: Exception) -> JSONResponse:
        run_id = request.path_params.get("run_id", "none")
        logger.error("Unhandled API error (run_id=%s)", run_id, exc_info=_exc)
        return _json_error(500, "INTERNAL_ERROR", "An unexpected internal error occurred.")
