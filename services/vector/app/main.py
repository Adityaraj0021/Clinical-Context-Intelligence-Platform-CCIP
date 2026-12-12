"""
Vector Service — FastAPI Application
"""

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from shared.ccip_shared.errors import register_error_handlers
from shared.ccip_shared.health import create_health_router
from shared.ccip_shared.logging import configure_logging, get_logger
from shared.ccip_shared.middleware import CorrelationIdMiddleware
from app.config import settings
from app.database import engine
from app.qdrant_client import get_qdrant
from app.router import router

configure_logging(service_name=settings.SERVICE_NAME, log_level=settings.LOG_LEVEL)
logger = get_logger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info(f"Starting {settings.SERVICE_NAME} on port {settings.SERVICE_PORT}")

    # Connect to Qdrant and ensure collection exists
    qdrant = get_qdrant()
    try:
        await qdrant.connect()
        logger.info("Qdrant connected and collection ready")
    except Exception as e:
        logger.error(f"Qdrant connection failed on startup: {e}")

    yield

    logger.info(f"Shutting down {settings.SERVICE_NAME}")
    await qdrant.close()
    await engine.dispose()


app = FastAPI(
    title="Vector Service",
    description="Clinical text embedding and semantic search — CCIP",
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
        async with engine.connect() as conn:
            from sqlalchemy import text as _sa_text
            await conn.execute(_sa_text("SELECT 1"))
        checks["postgresql"] = "healthy"
    except Exception as e:
        logger.error(f"PostgreSQL health check failed: {e}")
        checks["postgresql"] = "unhealthy"

    try:
        qdrant = get_qdrant()
        if qdrant.client:
            info = await qdrant.client.get_collection(settings.QDRANT_COLLECTION_NAME)
            checks["qdrant"] = "healthy"
            vcount = getattr(info, "vectors_count", None)
            checks["qdrant_vectors"] = vcount if vcount is not None else getattr(info, "points_count", 0)
        else:
            checks["qdrant"] = "not_connected"
    except Exception as e:
        logger.error(f"Qdrant health check failed: {e}")
        checks["qdrant"] = "unhealthy"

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
            "api": "/api/v1/vector",
            "docs": "/docs",
        },
    }

