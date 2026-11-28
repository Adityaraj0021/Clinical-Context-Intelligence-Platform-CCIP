"""
Structured logging configuration for CCIP microservices.

Uses structlog to produce JSON-formatted log entries with:
- Correlation ID propagation.
- Service name tagging.
- Timestamp in ISO-8601 format.
- Log level normalization.

Usage:
    from ccip_shared.logging import setup_logging

    setup_logging(service_name="auth-service", log_level="INFO")
"""

from __future__ import annotations

import logging
import sys

try:
    import structlog
    HAS_STRUCTLOG = True
except ImportError:
    HAS_STRUCTLOG = False


def setup_logging(
    service_name: str = "ccip",
    log_level: str = "INFO",
    json_format: bool = True,
) -> None:
    """
    Configure structured logging for a microservice.
    """
    log_level_num = getattr(logging, log_level.upper(), logging.INFO)

    if not HAS_STRUCTLOG:
        logging.basicConfig(
            level=log_level_num,
            format=f"%(asctime)s [%(levelname)s] [{service_name}] %(name)s: %(message)s",
            stream=sys.stdout,
            force=True,
        )
        return

    # Shared processors applied to every log entry
    shared_processors: list[structlog.types.Processor] = [
        structlog.contextvars.merge_contextvars,
        structlog.stdlib.add_log_level,
        structlog.stdlib.add_logger_name,
        structlog.processors.TimeStamper(fmt="iso"),
        structlog.processors.StackInfoRenderer(),
        structlog.processors.UnicodeDecoder(),
    ]

    if json_format:
        renderer = structlog.processors.JSONRenderer()
    else:
        renderer = structlog.dev.ConsoleRenderer(colors=True)

    structlog.configure(
        processors=[
            *shared_processors,
            structlog.stdlib.ProcessorFormatter.wrap_for_formatter,
        ],
        logger_factory=structlog.stdlib.LoggerFactory(),
        wrapper_class=structlog.stdlib.BoundLogger,
        cache_logger_on_first_use=True,
    )

    formatter = structlog.stdlib.ProcessorFormatter(
        processors=[
            structlog.stdlib.ProcessorFormatter.remove_processors_meta,
            renderer,
        ],
        foreign_pre_chain=shared_processors,
    )

    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(formatter)

    root_logger = logging.getLogger()
    root_logger.handlers.clear()
    root_logger.addHandler(handler)
    root_logger.setLevel(log_level_num)

    # Quieten noisy libraries
    for noisy in ("uvicorn.access", "httpx", "httpcore"):
        logging.getLogger(noisy).setLevel(logging.WARNING)

    # Bind the service name globally
    structlog.contextvars.clear_contextvars()
    structlog.contextvars.bind_contextvars(service=service_name)


# Alias for backward compatibility across services
configure_logging = setup_logging


def get_logger(name: str | None = None) -> Any:
    """Get a logger instance (structlog or standard logging fallback)."""
    if HAS_STRUCTLOG:
        return structlog.get_logger(name)
    return logging.getLogger(name or "ccip")

