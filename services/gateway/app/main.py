"""
Clinical Context Intelligence Platform — API Gateway

Entry point for all client requests. Handles:
- JWT verification on protected routes.
- Request routing to downstream microservices.
- Rate limiting.
- CORS.
- Request ID propagation.
"""

from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from shared.ccip_shared.health import create_health_router
from shared.ccip_shared.logging import setup_logging
from shared.ccip_shared.middleware import CorrelationIdMiddleware
from shared.ccip_shared.errors import register_exception_handlers
from shared.ccip_shared.tracing import instrument_fastapi, setup_tracing

from app.config import settings
from app.routes import router as proxy_router
from app.proxy import close_client
from app.middleware.rate_limit import RateLimitMiddleware


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application startup and shutdown lifecycle."""
    setup_logging(service_name=settings.SERVICE_NAME, log_level=settings.LOG_LEVEL)
    setup_tracing(
        service_name=settings.SERVICE_NAME,
        otlp_endpoint=settings.OTEL_EXPORTER_OTLP_ENDPOINT or None,
        enabled=bool(settings.OTEL_EXPORTER_OTLP_ENDPOINT),
    )
    if settings.ENVIRONMENT.lower() != "development" and "CHANGE_ME" in settings.JWT_SECRET_KEY:
        raise RuntimeError("Insecure default JWT_SECRET_KEY configured outside development environment")
    yield
    await close_client()


app = FastAPI(
    title="CCIP API Gateway",
    description="Clinical Context Intelligence Platform — API Gateway",
    version="0.1.0",
    lifespan=lifespan,
    docs_url="/docs" if settings.DEBUG else None,
    redoc_url="/redoc" if settings.DEBUG else None,
)

# --- Middleware (order matters: outermost first) ---
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000", "http://localhost:8000"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.add_middleware(CorrelationIdMiddleware)
app.add_middleware(
    RateLimitMiddleware,
    redis_url=settings.redis_url,
    requests_per_minute=settings.RATE_LIMIT_PER_MINUTE,
    burst=settings.RATE_LIMIT_BURST,
)

# --- Exception handlers ---
register_exception_handlers(app)

# --- Routes ---
app.include_router(create_health_router(service_name=settings.SERVICE_NAME))
app.include_router(proxy_router)
instrument_fastapi(app)


@app.get("/", include_in_schema=False)
async def root():
    return {
        "service": "CCIP API Gateway",
        "version": "0.1.0",
        "docs": "/docs" if settings.DEBUG else None,
    }
