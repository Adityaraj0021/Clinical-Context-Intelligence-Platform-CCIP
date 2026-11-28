"""
API Gateway — Rate Limiting Middleware

Implements a Redis-backed sliding window rate limiter.
Limits are applied per-user (from JWT) or per-IP for unauthenticated requests.
"""

from __future__ import annotations

import time
import logging

import redis.asyncio as aioredis
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import Response, JSONResponse

logger = logging.getLogger("ccip.gateway.ratelimit")


class RateLimitMiddleware(BaseHTTPMiddleware):
    """
    Sliding window rate limiter backed by Redis.
    """

    SKIP_PATHS = {"/health", "/health/ready", "/docs", "/openapi.json", "/redoc"}

    def __init__(
        self,
        app,
        redis_url: str,
        requests_per_minute: int = 60,
        burst: int = 10,
    ):
        super().__init__(app)
        self._redis_url = redis_url
        self._rpm = requests_per_minute
        self._burst = burst
        self._redis: aioredis.Redis | None = None

    async def _get_redis(self) -> aioredis.Redis:
        if self._redis is None:
            self._redis = aioredis.from_url(self._redis_url, decode_responses=True)
        return self._redis

    def _get_client_key(self, request: Request) -> str:
        """Determine rate-limit key from client IP (never trust inbound X-User-Id)."""
        client_ip = request.client.host if request.client else "unknown"
        return f"ratelimit:ip:{client_ip}"

    async def dispatch(
        self, request: Request, call_next: RequestResponseEndpoint
    ) -> Response:
        path = request.url.path
        if any(path.startswith(skip) for skip in self.SKIP_PATHS):
            return await call_next(request)

        try:
            redis = await self._get_redis()
            key = self._get_client_key(request)
            now = time.time()
            window_start = now - 60  # 1-minute window

            pipe = redis.pipeline()
            pipe.zremrangebyscore(key, 0, window_start)
            pipe.zcard(key)
            pipe.zadd(key, {str(now): now})
            pipe.expire(key, 120)
            results = await pipe.execute()

            request_count = results[1]

            if request_count >= self._rpm + self._burst:
                return JSONResponse(
                    status_code=429,
                    content={
                        "success": False,
                        "message": "Rate limit exceeded",
                        "errors": [{"code": "RATE_LIMIT_EXCEEDED", "message": f"Maximum {self._rpm} requests per minute"}],
                    },
                    headers={
                        "Retry-After": "60",
                        "X-RateLimit-Limit": str(self._rpm),
                        "X-RateLimit-Remaining": "0",
                    },
                )

            response = await call_next(request)
            remaining = max(0, self._rpm - request_count - 1)
            response.headers["X-RateLimit-Limit"] = str(self._rpm)
            response.headers["X-RateLimit-Remaining"] = str(remaining)
            return response

        except Exception:
            # If Redis is down, let the request through (fail-open)
            logger.exception("Rate limiting error — failing open")
            return await call_next(request)
