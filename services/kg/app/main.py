"""
Knowledge Graph Service — FastAPI Application

Temporal clinical knowledge graph powered by Neo4j.
Syncs resolved clinical entities and exposes graph query APIs.
"""

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from shared.ccip_shared.errors import register_error_handlers
from shared.ccip_shared.health import create_health_router
from shared.ccip_shared.logging import configure_logging, get_logger
from shared.ccip_shared.middleware import CorrelationIdMiddleware
from app.config import settings
from app.database import Base, engine
from app.neo4j_client import neo4j_client
from app.router import router
import app.models  # noqa: F401

# Configure logging
configure_logging(service_name=settings.SERVICE_NAME, log_level=settings.LOG_LEVEL)
logger = get_logger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application lifespan events."""
    logger.info(f"Starting {settings.SERVICE_NAME} on port {settings.SERVICE_PORT}")

    # Ensure kg_schema tables exist
    try:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        logger.info("kg_schema tables verified")
    except Exception as e:
        logger.error(f"Failed to initialize kg_schema tables: {e}")

    # Connect to Neo4j on startup
    try:
        await neo4j_client.connect()
        logger.info("Neo4j connection established")
    except Exception as e:
        logger.error(f"Neo4j connection failed on startup: {e}")
        # Allow service to start even if Neo4j is temporarily unavailable

    yield

    # Shutdown
    logger.info(f"Shutting down {settings.SERVICE_NAME}")
    await neo4j_client.close()
    await engine.dispose()


# Create FastAPI app
app = FastAPI(
    title="Knowledge Graph Service",
    description="Temporal clinical knowledge graph for CCIP — powered by Neo4j",
    version="1.0.0",
    lifespan=lifespan,
)

# Middleware
app.add_middleware(CorrelationIdMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # Restrict in production
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Error handlers
register_error_handlers(app)

# Health check
async def custom_health_check() -> dict:
    """Check Neo4j and PostgreSQL connectivity."""
    checks = {}

    # PostgreSQL
    try:
        from sqlalchemy import text
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
        checks["postgresql"] = "healthy"
    except Exception as e:
        logger.error(f"PostgreSQL health check failed: {e}")
        checks["postgresql"] = "unhealthy"

    # Neo4j
    try:
        if neo4j_client.driver:
            await neo4j_client.driver.verify_connectivity()
            checks["neo4j"] = "healthy"
        else:
            checks["neo4j"] = "not_connected"
    except Exception as e:
        logger.error(f"Neo4j health check failed: {e}")
        checks["neo4j"] = "unhealthy"

    return checks


health_router = create_health_router(
    service_name=settings.SERVICE_NAME,
    version="1.0.0",
    custom_checks=custom_health_check,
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
            "api": "/api/v1/kg",
            "docs": "/docs",
        },
    }

