"""
FHIR Service — FastAPI Application

FHIR R4 resource ingestion, validation, and storage.
"""

from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from shared.ccip_shared.health import create_health_router
from shared.ccip_shared.logging import setup_logging
from shared.ccip_shared.middleware import CorrelationIdMiddleware
from shared.ccip_shared.errors import register_exception_handlers
from shared.ccip_shared.audit_client import AuditMiddleware
from shared.ccip_shared.tracing import instrument_fastapi, setup_tracing

from app.config import settings
from app.database import engine, Base, check_db_health
from app.router import router as fhir_router


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application startup and shutdown lifecycle."""
    setup_logging(service_name=settings.SERVICE_NAME, log_level=settings.LOG_LEVEL)
    setup_tracing(service_name=settings.SERVICE_NAME, enabled=False)

    # Create tables if they don't exist (development only)
    # In production, use Alembic migrations
    if settings.ENVIRONMENT == "development":
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)

    yield

    await engine.dispose()


app = FastAPI(
    title="CCIP FHIR Service",
    description="FHIR R4 resource ingestion, validation, and storage",
    version="0.1.0",
    lifespan=lifespan,
    docs_url="/docs" if settings.DEBUG else None,
    redoc_url="/redoc" if settings.DEBUG else None,
)

# --- Middleware ---
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # Restricted at gateway level
    allow_methods=["*"],
    allow_headers=["*"],
)
app.add_middleware(CorrelationIdMiddleware)
app.add_middleware(AuditMiddleware, service_name=settings.SERVICE_NAME, resource_type="FHIRResource")
instrument_fastapi(app)

# --- Exception handlers ---
register_exception_handlers(app)

# --- Routers ---
app.include_router(
    create_health_router(
        service_name=settings.SERVICE_NAME,
        checks={"postgres": check_db_health},
    )
)
app.include_router(fhir_router)
