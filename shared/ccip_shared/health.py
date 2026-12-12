"""
Health check endpoint mixin for CCIP microservices.

Provides:
- /health        — Liveness probe (always returns 200 if the process is running).
- /health/ready  — Readiness probe (checks DB, Redis, etc.).

Usage:
    from ccip_shared.health import create_health_router

    app.include_router(create_health_router(
        service_name="auth-service",
        checks={"postgres": check_pg, "redis": check_redis},
    ))
"""

from __future__ import annotations

import time
from typing import Any, Awaitable, Callable

from fastapi import APIRouter
from pydantic import BaseModel, Field


class HealthStatus(BaseModel):
    status: str = "ok"
    service: str = ""
    version: str = "0.1.0"
    uptime_seconds: float = 0
    checks: dict[str, Any] = Field(default_factory=dict)


_start_time = time.monotonic()


def create_health_router(
    service_name: str,
    version: str = "0.1.0",
    checks: dict[str, Callable[[], Awaitable[bool]]] | None = None,
    custom_checks: dict[str, Any] | None = None,
    **kwargs: Any,
) -> APIRouter:
    """
    Create a health check router with liveness and readiness probes.

    Parameters
    ----------
    service_name:
        Human-readable service identifier (e.g., "auth-service").
    version:
        Current service version string.
    checks:
        Dict of dependency-name → async callable returning True if healthy.
    custom_checks:
        Alias for checks dictionary.
    """
    router = APIRouter(tags=["Health"])
    _checks = checks or custom_checks or {}


    @router.get("/health", response_model=HealthStatus)
    async def liveness():
        return HealthStatus(
            status="ok",
            service=service_name,
            version=version,
            uptime_seconds=round(time.monotonic() - _start_time, 2),
        )

    @router.get("/health/ready", response_model=HealthStatus)
    async def readiness():
        results: dict[str, Any] = {}
        overall = "ok"

        if callable(_checks):
            try:
                res = await _checks()
                if isinstance(res, dict):
                    results.update(res)
                    for val in res.values():
                        if isinstance(val, str) and val.lower() in ("unhealthy", "degraded", "error"):
                            overall = "degraded"
                else:
                    results["check"] = "ok" if res else "degraded"
                    if not res:
                        overall = "degraded"
            except Exception as exc:
                results["custom"] = f"error: {exc}"
                overall = "unhealthy"
        else:
            for name, check_fn in _checks.items():
                try:
                    healthy = await check_fn()
                    results[name] = "ok" if healthy else "degraded"
                    if not healthy:
                        overall = "degraded"
                except Exception as exc:
                    results[name] = f"error: {exc}"
                    overall = "unhealthy"

        return HealthStatus(
            status=overall,
            service=service_name,
            version=version,
            uptime_seconds=round(time.monotonic() - _start_time, 2),
            checks=results,
        )

    return router
