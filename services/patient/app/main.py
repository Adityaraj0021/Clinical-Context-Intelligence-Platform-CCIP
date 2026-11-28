"""
Patient Service — FastAPI Application

Manages patient profiles, consent management, and ABHA linking.
"""

from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from shared.ccip_shared.health import create_health_router
from shared.ccip_shared.logging import setup_logging
from shared.ccip_shared.middleware import CorrelationIdMiddleware
from shared.ccip_shared.errors import register_exception_handlers

from app.config import settings
from app.database import engine, Base, check_db_health
from app.router import router as patient_router


@asynccontextmanager
async def lifespan(app: FastAPI):
    setup_logging(service_name=settings.SERVICE_NAME, log_level=settings.LOG_LEVEL)
    if settings.ENVIRONMENT == "development":
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
    yield
    await engine.dispose()


app = FastAPI(
    title="CCIP Patient Service",
    description="Patient management, consent, and ABHA linking",
    version="0.1.0",
    lifespan=lifespan,
    docs_url="/docs" if settings.DEBUG else None,
)

app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])
app.add_middleware(CorrelationIdMiddleware)

register_exception_handlers(app)

app.include_router(create_health_router(service_name=settings.SERVICE_NAME, checks={"postgres": check_db_health}))
app.include_router(patient_router)
