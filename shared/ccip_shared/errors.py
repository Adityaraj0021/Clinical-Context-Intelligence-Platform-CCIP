"""
Standard error types and FastAPI exception handlers for CCIP services.

All services register these handlers to return consistent error JSON
matching the StandardResponse schema.
"""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from ccip_shared.schemas import StandardResponse, ErrorDetail


# ---------------------------------------------------------------------------
# Base exception hierarchy
# ---------------------------------------------------------------------------

class CCIPException(Exception):
    """Base exception for all CCIP business errors."""

    status_code: int = status.HTTP_500_INTERNAL_SERVER_ERROR
    error_code: str = "INTERNAL_ERROR"
    message: str = "An unexpected error occurred"

    def __init__(
        self,
        message: str | None = None,
        *,
        error_code: str | None = None,
        status_code: int | None = None,
        details: dict[str, Any] | None = None,
    ):
        self.message = message or self.__class__.message
        if error_code:
            self.error_code = error_code
        if status_code:
            self.status_code = status_code
        self.details = details
        super().__init__(self.message)


class NotFoundError(CCIPException):
    status_code = status.HTTP_404_NOT_FOUND
    error_code = "NOT_FOUND"
    message = "Resource not found"


class UnauthorizedError(CCIPException):
    status_code = status.HTTP_401_UNAUTHORIZED
    error_code = "UNAUTHORIZED"
    message = "Authentication required"


class ForbiddenError(CCIPException):
    status_code = status.HTTP_403_FORBIDDEN
    error_code = "FORBIDDEN"
    message = "Insufficient permissions"


class ConflictError(CCIPException):
    status_code = status.HTTP_409_CONFLICT
    error_code = "CONFLICT"
    message = "Resource conflict"


class ValidationError(CCIPException):
    status_code = getattr(status, "HTTP_422_UNPROCESSABLE_CONTENT", status.HTTP_422_UNPROCESSABLE_ENTITY)
    error_code = "VALIDATION_ERROR"
    message = "Validation failed"


class RateLimitError(CCIPException):
    status_code = status.HTTP_429_TOO_MANY_REQUESTS
    error_code = "RATE_LIMIT_EXCEEDED"
    message = "Too many requests"


class ServiceUnavailableError(CCIPException):
    status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    error_code = "SERVICE_UNAVAILABLE"
    message = "Service temporarily unavailable"


# ---------------------------------------------------------------------------
# FastAPI exception handlers
# ---------------------------------------------------------------------------

def _build_error_response(
    status_code: int,
    errors: list[ErrorDetail],
    message: str = "Error",
) -> JSONResponse:
    body = StandardResponse(
        success=False,
        message=message,
        errors=errors,
    )
    return JSONResponse(
        status_code=status_code,
        content=body.model_dump(mode="json"),
    )


async def ccip_exception_handler(request: Request, exc: CCIPException) -> JSONResponse:
    return _build_error_response(
        status_code=exc.status_code,
        message=exc.message,
        errors=[
            ErrorDetail(
                code=exc.error_code,
                message=exc.message,
                details=exc.details,
            )
        ],
    )


async def validation_exception_handler(
    request: Request, exc: RequestValidationError
) -> JSONResponse:
    errors = [
        ErrorDetail(
            code="VALIDATION_ERROR",
            message=err.get("msg", "Invalid value"),
            field=".".join(str(loc) for loc in err.get("loc", [])),
        )
        for err in exc.errors()
    ]
    return _build_error_response(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        message="Validation failed",
        errors=errors,
    )


async def generic_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    return _build_error_response(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        message="Internal server error",
        errors=[
            ErrorDetail(
                code="INTERNAL_ERROR",
                message="An unexpected error occurred. Please try again later.",
            )
        ],
    )


def register_exception_handlers(app: FastAPI) -> None:
    """Register all CCIP exception handlers on a FastAPI app instance."""
    app.add_exception_handler(CCIPException, ccip_exception_handler)
    app.add_exception_handler(RequestValidationError, validation_exception_handler)
    app.add_exception_handler(Exception, generic_exception_handler)


# Alias for backward/cross-service compatibility
register_error_handlers = register_exception_handlers

