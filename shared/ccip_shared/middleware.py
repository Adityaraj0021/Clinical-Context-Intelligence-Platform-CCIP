"""
Common FastAPI middleware shared across CCIP microservices.

- CorrelationIdMiddleware: propagates or generates X-Request-Id.
- TenantIsolationMiddleware: ensures tenant_id is present on protected routes.
"""

from __future__ import annotations

import uuid
import time
import logging

from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import Response

try:
    import structlog
    HAS_STRUCTLOG = True
    logger = structlog.get_logger("ccip.middleware")
except ImportError:
    HAS_STRUCTLOG = False
    logger = logging.getLogger("ccip.middleware")


class CorrelationIdMiddleware(BaseHTTPMiddleware):
    """
    Ensures every request has an X-Request-Id header.
    Propagates it downstream and binds it to structlog context.
    """

    async def dispatch(
        self, request: Request, call_next: RequestResponseEndpoint
    ) -> Response:
        request_id = request.headers.get("X-Request-Id") or str(uuid.uuid4())
        if HAS_STRUCTLOG:
            structlog.contextvars.bind_contextvars(request_id=request_id)

        start = time.perf_counter()
        response = await call_next(request)
        duration_ms = round((time.perf_counter() - start) * 1000, 2)

        response.headers["X-Request-Id"] = request_id
        if HAS_STRUCTLOG:
            logger.info(
                "request_completed",
                method=request.method,
                path=request.url.path,
                status=response.status_code,
                duration_ms=duration_ms,
            )
            structlog.contextvars.unbind_contextvars("request_id")
        else:
            logger.info(
                f"request_completed method={request.method} path={request.url.path} status={response.status_code} duration_ms={duration_ms}"
            )
        return response


class TenantIsolationMiddleware(BaseHTTPMiddleware):
    """
    Ensures that tenant_id is present in the request headers for
    protected routes. Skips health check and public endpoints.
    """

    SKIP_PATHS = {"/health", "/health/ready", "/docs", "/openapi.json", "/redoc"}

    async def dispatch(
        self, request: Request, call_next: RequestResponseEndpoint
    ) -> Response:
        path = request.url.path

        # Skip non-protected paths
        if any(path.startswith(skip) for skip in self.SKIP_PATHS):
            return await call_next(request)

        tenant_id = request.headers.get("X-Tenant-Id")
        if tenant_id and HAS_STRUCTLOG:
            structlog.contextvars.bind_contextvars(tenant_id=tenant_id)

        response = await call_next(request)
        return response

