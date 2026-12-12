"""
GraphRAG Service — FastAPI Application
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
from app.database import Base, engine
from app.router import router
import app.models  # noqa: F401

configure_logging(service_name=settings.SERVICE_NAME, log_level=settings.LOG_LEVEL)
logger = get_logger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info(f"Starting {settings.SERVICE_NAME} on port {settings.SERVICE_PORT}")
    try:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        logger.info("graphrag_schema tables verified")
    except Exception as e:
        logger.error(f"Failed to initialize graphrag_schema tables: {e}")
    yield
    logger.info(f"Shutting down {settings.SERVICE_NAME}")
    await engine.dispose()


app = FastAPI(
    title="GraphRAG Service",
    description="Multi-hop Graph-Vector Retrieval Augmented Generation for Clinical Context Synthesis",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(CorrelationIdMiddleware)
app.add_middleware(AuditMiddleware, service_name=settings.SERVICE_NAME, resource_type="ClinicalSummary")
setup_tracing(service_name=settings.SERVICE_NAME, enabled=False)
instrument_fastapi(app)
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

    checks["llm_provider"] = settings.LLM_PROVIDER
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
            "api": "/api/v1/graphrag",
            "docs": "/docs",
        },
    }

