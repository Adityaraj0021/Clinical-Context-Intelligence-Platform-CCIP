"""
Clinical Service — FastAPI Application

Entity resolution, duplicate detection, and clinical data enrichment.
"""

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from shared.ccip_shared.errors import register_error_handlers
from shared.ccip_shared.health import create_health_router
from shared.ccip_shared.logging import configure_logging, get_logger
from shared.ccip_shared.middleware import CorrelationIdMiddleware
from shared.ccip_shared.audit_client import AuditMiddleware
from shared.ccip_shared.tracing import instrument_fastapi, setup_tracing
from app.config import settings
from app.database import engine
from app.router import router

# Configure logging
configure_logging(service_name=settings.SERVICE_NAME, log_level=settings.LOG_LEVEL)
logger = get_logger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application lifespan events."""
    logger.info(f"Starting {settings.SERVICE_NAME} on port {settings.SERVICE_PORT}")
    yield
    logger.info(f"Shutting down {settings.SERVICE_NAME}")
    await engine.dispose()


# Create FastAPI app
app = FastAPI(
    title="Clinical Service",
    description="Entity resolution and clinical data enrichment for CCIP",
    version="1.0.0",
    lifespan=lifespan,
)

# Middleware
app.add_middleware(CorrelationIdMiddleware)
app.add_middleware(AuditMiddleware, service_name=settings.SERVICE_NAME, resource_type="ClinicalEntity")
setup_tracing(service_name=settings.SERVICE_NAME, enabled=False)
instrument_fastapi(app)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # Configure appropriately for production
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Error handlers
register_error_handlers(app)

# Health check
async def custom_health_check() -> dict:
    """Custom health check logic."""
    # Check database connectivity
    try:
        from sqlalchemy import text
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
        return {"database": "healthy"}
    except Exception as e:
        logger.error(f"Database health check failed: {e}")
        return {"database": "unhealthy"}


health_router = create_health_router(
    service_name=settings.SERVICE_NAME,
    version="1.0.0",
    custom_checks=custom_health_check
)
app.include_router(health_router)

# API routes
app.include_router(router)


@app.get("/")
async def root():
    """Root endpoint."""
    return {
        "service": settings.SERVICE_NAME,
        "version": "1.0.0",
        "status": "operational",
        "endpoints": {
            "health": "/health",
            "api": "/api/v1/clinical",
            "docs": "/docs"
        }
    }
