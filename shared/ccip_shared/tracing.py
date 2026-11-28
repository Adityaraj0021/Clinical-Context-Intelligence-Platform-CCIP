"""
OpenTelemetry tracing configuration for CCIP microservices.

Sets up distributed tracing with OTLP exporter. Each service
calls `setup_tracing()` on startup to register its tracer provider.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from fastapi import FastAPI

logger = logging.getLogger("ccip.tracing")


def setup_tracing(
    service_name: str,
    otlp_endpoint: str | None = None,
    enabled: bool = True,
) -> None:
    """
    Initialize OpenTelemetry tracing for a service.

    Parameters
    ----------
    service_name:
        Logical name of the service (e.g., "auth-service").
    otlp_endpoint:
        OTLP collector endpoint. If None, tracing is configured
        but no exporter is attached (useful for local dev).
    enabled:
        Set False to disable tracing entirely.
    """
    if not enabled:
        logger.info("Tracing disabled for %s", service_name)
        return

    try:
        from opentelemetry import trace
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.resources import Resource
        from opentelemetry.sdk.trace.export import BatchSpanProcessor

        resource = Resource.create({"service.name": service_name})
        provider = TracerProvider(resource=resource)

        if otlp_endpoint:
            from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import (
                OTLPSpanExporter,
            )

            exporter = OTLPSpanExporter(endpoint=otlp_endpoint)
            provider.add_span_processor(BatchSpanProcessor(exporter))
            logger.info(
                "OTLP tracing enabled for %s → %s", service_name, otlp_endpoint
            )
        else:
            logger.info(
                "Tracing provider configured for %s (no exporter)", service_name
            )

        trace.set_tracer_provider(provider)

    except ImportError:
        logger.warning(
            "OpenTelemetry packages not installed; tracing disabled for %s",
            service_name,
        )


def instrument_fastapi(app: "FastAPI") -> None:
    """Instrument a FastAPI application with OpenTelemetry."""
    try:
        from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor

        FastAPIInstrumentor.instrument_app(app)
    except ImportError:
        logger.warning("opentelemetry-instrumentation-fastapi not installed; skipping")
