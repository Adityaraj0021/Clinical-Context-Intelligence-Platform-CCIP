"""
Audit Event Emitter & FastAPI Middleware.

Publishes immutable audit events to Redis Streams ("ccip:audit:events") via
EventPublisher and provides an AuditMiddleware for automatic PHI access logging.
"""

from __future__ import annotations

import logging
import os
from typing import Any
from uuid import UUID

import redis.asyncio as aioredis
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import Response

from ccip_shared.events import EventPublisher
from ccip_shared.schemas import EventMessage

logger = logging.getLogger("ccip.audit_client")

AUDIT_STREAM = "ccip:audit:events"


async def emit_audit_event(
    *,
    service_name: str,
    action: str,
    resource_type: str,
    tenant_id: str | UUID | None = None,
    user_id: str | UUID | None = None,
    user_role: str | None = None,
    patient_id: str | UUID | None = None,
    resource_id: str | None = None,
    purpose: str = "TREATMENT",
    outcome: str = "ALLOW",
    ip_address: str | None = None,
    request_id: str | None = None,
    details: dict[str, Any] | None = None,
    redis_url: str | None = None,
) -> bool:
    """
    Publish an audit event to the Redis audit stream.
    Fails softly (logs warning) if Redis is unavailable so clinical flows are not blocked.
    """
    url = redis_url or os.getenv("REDIS_URL") or (
        f"redis://{os.getenv('REDIS_HOST', 'redis')}:{os.getenv('REDIS_PORT', '6379')}/{os.getenv('REDIS_DB', '0')}"
    )
    payload: dict[str, Any] = {
        "action": action,
        "resource_type": resource_type,
        "resource_id": resource_id,
        "patient_id": str(patient_id) if patient_id else None,
        "user_role": user_role,
        "purpose": purpose,
        "outcome": outcome,
        "ip_address": ip_address,
        "details": details or {},
    }
    try:
        event = EventMessage(
            event_type=f"audit.{action.lower()}",
            source_service=service_name,
            tenant_id=str(tenant_id) if tenant_id else None,
            user_id=str(user_id) if user_id else None,
            correlation_id=request_id,
            payload=payload,
        )
        redis = aioredis.from_url(url, decode_responses=True)
        try:
            publisher = EventPublisher(redis)
            await publisher.publish(AUDIT_STREAM, event)
            return True
        finally:
            await redis.aclose()
    except Exception as exc:
        logger.debug("Audit event publish skipped (%s): %s", service_name, exc)
        return False


class AuditMiddleware(BaseHTTPMiddleware):
    """Automatically emit audit events for authenticated API requests."""

    SKIP_PATHS = ("/health", "/docs", "/openapi.json", "/redoc")

    def __init__(self, app, *, service_name: str, resource_type: str = "ClinicalResource"):
        super().__init__(app)
        self.service_name = service_name
        self.resource_type = resource_type

    async def dispatch(
        self, request: Request, call_next: RequestResponseEndpoint
    ) -> Response:
        path = request.url.path
        if any(path.startswith(p) for p in self.SKIP_PATHS):
            return await call_next(request)

        response = await call_next(request)

        user_id = request.headers.get("X-User-Id")
        tenant_id = request.headers.get("X-Tenant-Id")
        user_role = request.headers.get("X-User-Role")
        if user_id and tenant_id:
            method = request.method.upper()
            action = "READ" if method in ("GET", "HEAD") else "DELETE" if method == "DELETE" else "WRITE"
            outcome = "ALLOW" if response.status_code < 400 else "DENY"
            patient_id: str | None = request.query_params.get("patient_id")
            if not patient_id and "/patients/" in path:
                seg = path.split("/patients/", 1)[1].split("/", 1)[0]
                try:
                    patient_id = str(UUID(seg))
                except ValueError:
                    patient_id = None
            await emit_audit_event(
                service_name=self.service_name,
                action=action,
                resource_type=self.resource_type,
                tenant_id=tenant_id,
                user_id=user_id,
                user_role=user_role,
                patient_id=patient_id,
                outcome=outcome,
                ip_address=request.client.host if request.client else None,
                request_id=request.headers.get("X-Request-ID"),
                details={"path": path, "method": method, "status_code": response.status_code},
            )
        return response
