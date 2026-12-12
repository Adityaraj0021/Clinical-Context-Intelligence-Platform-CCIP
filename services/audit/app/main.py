"""
Audit Service — FastAPI Application
"""

import asyncio
import os
from contextlib import asynccontextmanager
from uuid import UUID

import redis.asyncio as aioredis
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from ccip_shared.errors import register_error_handlers
from ccip_shared.events import EventConsumer
from ccip_shared.health import create_health_router
from ccip_shared.logging import configure_logging, get_logger
from ccip_shared.middleware import CorrelationIdMiddleware
from ccip_shared.schemas import EventMessage
from app.config import settings
from app.database import AsyncSessionLocal, engine
from app.router import router
from app.schemas import LogEventRequest
from app.service import AuditService

configure_logging(service_name=settings.SERVICE_NAME, log_level=settings.LOG_LEVEL)
logger = get_logger(__name__)


async def _handle_audit_stream_event(event: EventMessage) -> None:
    """Persist an EventMessage from ccip:audit:events into audit_schema.audit_logs."""
    if not event.tenant_id or not event.user_id:
        return
    p = event.payload or {}
    raw_pid = p.get("patient_id")
    patient_uuid = UUID(str(raw_pid)) if raw_pid else None
    req = LogEventRequest(
        patient_id=patient_uuid,
        action=str(p.get("action") or "READ"),
        resource_type=str(p.get("resource_type") or event.source_service),
        resource_id=p.get("resource_id"),
        purpose=str(p.get("purpose") or "TREATMENT"),
        details={
            **(p.get("details") or {}),
            "source_service": event.source_service,
            "outcome": p.get("outcome"),
            "correlation_id": event.correlation_id,
        },
    )
    async with AsyncSessionLocal() as db:
        svc = AuditService(
            db=db,
            tenant_id=UUID(str(event.tenant_id)),
            user_id=UUID(str(event.user_id)),
            user_role=p.get("user_role") or "system",
        )
        await svc.log_event(req, ip_address=p.get("ip_address"))


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info(f"Starting {settings.SERVICE_NAME} on port {settings.SERVICE_PORT}")
    redis_url = os.getenv("REDIS_URL") or (
        f"redis://{os.getenv('REDIS_HOST', settings.REDIS_HOST)}:"
        f"{os.getenv('REDIS_PORT', str(settings.REDIS_PORT))}/0"
    )
    redis_client = aioredis.from_url(redis_url, decode_responses=True)
    consumer = EventConsumer(
        redis_client,
        stream="ccip:audit:events",
        group="audit-service",
        consumer_name="audit-worker-1",
        handler=_handle_audit_stream_event,
    )
    consumer_task = asyncio.create_task(consumer.start())
    try:
        yield
    finally:
        logger.info(f"Shutting down {settings.SERVICE_NAME}")
        consumer.stop()
        consumer_task.cancel()
        try:
            await consumer_task
        except asyncio.CancelledError:
            pass
        await redis_client.aclose()
        await engine.dispose()


app = FastAPI(
    title="Audit & Compliance Service",
    description="HIPAA, GDPR, and ABDM Compliant Immutable Audit Trail for CCIP",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(CorrelationIdMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

register_error_handlers(app)


async def custom_health_check() -> dict:
    checks = {}
    try:
        from sqlalchemy import text
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
        checks["database"] = "healthy"
    except Exception as e:
        logger.error(f"PostgreSQL health check failed: {e}")
        checks["database"] = "unhealthy"

    return checks


health_router = create_health_router(
    service_name=settings.SERVICE_NAME,
    version="1.0.0",
    custom_checks=custom_health_check,
)
app.include_router(health_router)
app.include_router(router)


@app.get("/")
async def root():
    return {
        "service": settings.SERVICE_NAME,
        "version": "1.0.0",
        "status": "operational",
        "endpoints": {
            "health": "/health",
            "api": "/api/v1/audit",
            "docs": "/docs",
        },
    }

