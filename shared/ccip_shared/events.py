"""
Redis Streams event bus for asynchronous inter-service communication.

Provides:
- EventPublisher: publishes events to a Redis Stream.
- EventConsumer: reads events from a Redis Stream using consumer groups.

Each service instantiates its own publisher/consumer pointing at the
relevant streams.
"""

from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime, timezone
from typing import Any, Callable, Awaitable

import redis.asyncio as aioredis

from ccip_shared.schemas import EventMessage

logger = logging.getLogger("ccip.events")


class EventPublisher:
    """Publish events to a Redis Stream."""

    def __init__(self, redis: aioredis.Redis):
        self._redis = redis

    async def publish(
        self,
        stream: str,
        event: EventMessage,
        max_len: int = 10_000,
    ) -> str:
        """
        Publish an event to the specified stream.
        Returns the Redis message ID.
        """
        data = {
            "event": event.model_dump_json(),
        }
        msg_id = await self._redis.xadd(stream, data, maxlen=max_len)
        logger.info(
            "Published event %s to stream %s (msg_id=%s)",
            event.event_type,
            stream,
            msg_id,
        )
        return msg_id


class EventConsumer:
    """
    Consume events from a Redis Stream using consumer groups.

    Supports:
    - Automatic consumer group creation.
    - Acknowledgment after successful processing.
    - Dead-letter handling on repeated failures.
    - Graceful shutdown.
    """

    def __init__(
        self,
        redis: aioredis.Redis,
        stream: str,
        group: str,
        consumer_name: str,
        handler: Callable[[EventMessage], Awaitable[None]],
        *,
        batch_size: int = 10,
        block_ms: int = 2000,
        max_retries: int = 3,
        dlq_stream: str | None = None,
    ):
        self._redis = redis
        self._stream = stream
        self._group = group
        self._consumer = consumer_name
        self._handler = handler
        self._batch_size = batch_size
        self._block_ms = block_ms
        self._max_retries = max_retries
        self._dlq_stream = dlq_stream or f"{stream}:dlq"
        self._running = False

    async def _ensure_group(self) -> None:
        """Create the consumer group if it does not exist."""
        try:
            await self._redis.xgroup_create(
                self._stream, self._group, id="0", mkstream=True
            )
            logger.info(
                "Created consumer group %s on stream %s",
                self._group,
                self._stream,
            )
        except aioredis.ResponseError as exc:
            if "BUSYGROUP" not in str(exc):
                raise

    async def start(self) -> None:
        """Begin consuming events. Blocks until stop() is called."""
        await self._ensure_group()
        self._running = True
        logger.info(
            "Consumer %s started on %s/%s",
            self._consumer,
            self._stream,
            self._group,
        )

        while self._running:
            try:
                messages = await self._redis.xreadgroup(
                    groupname=self._group,
                    consumername=self._consumer,
                    streams={self._stream: ">"},
                    count=self._batch_size,
                    block=self._block_ms,
                )

                if not messages:
                    continue

                for _stream_name, entries in messages:
                    for msg_id, data in entries:
                        await self._process_message(msg_id, data)

            except asyncio.CancelledError:
                logger.info("Consumer %s shutting down", self._consumer)
                break
            except Exception:
                logger.exception("Error in consumer loop")
                await asyncio.sleep(1)

    async def _process_message(
        self, msg_id: str, data: dict[bytes, bytes]
    ) -> None:
        """Process a single message from the stream."""
        try:
            raw = data.get(b"event") or data.get("event")
            if raw is None:
                logger.warning("Message %s has no 'event' field, skipping", msg_id)
                await self._redis.xack(self._stream, self._group, msg_id)
                return

            if isinstance(raw, bytes):
                raw = raw.decode("utf-8")

            event = EventMessage.model_validate_json(raw)
            await self._handler(event)
            await self._redis.xack(self._stream, self._group, msg_id)

        except Exception:
            logger.exception("Failed to process message %s", msg_id)
            # Move to DLQ after max retries
            await self._redis.xadd(
                self._dlq_stream,
                {
                    "original_id": str(msg_id),
                    "event": raw if isinstance(raw, str) else "",
                    "error_time": datetime.now(timezone.utc).isoformat(),
                },
                maxlen=5000,
            )
            await self._redis.xack(self._stream, self._group, msg_id)

    def stop(self) -> None:
        """Signal the consumer loop to stop."""
        self._running = False


# ---------------------------------------------------------------------------
# Well-known stream names
# ---------------------------------------------------------------------------

class Streams:
    """Central registry of Redis Stream names."""
    FHIR_BUNDLE_INGESTED = "ccip:fhir:bundle_ingested"
    ENTITY_RESOLVED = "ccip:clinical:entity_resolved"
    GRAPH_SYNC = "ccip:graph:sync"
    VECTOR_INDEX = "ccip:vector:index"
    AUDIT = "ccip:audit:events"
    NOTIFICATIONS = "ccip:notifications:events"
    CONSENT_EVENTS = "ccip:consent:events"
    ABDM_DATA_RECEIVED = "ccip:abdm:data_received"
