"""
API Gateway — Auth Middleware

Verifies JWT tokens on protected routes and extracts user context
headers to forward to downstream services.
"""

from __future__ import annotations

import logging
from typing import Any

import redis.asyncio as aioredis
from fastapi import Request, Response

from ccip_shared.auth import decode_token
from app.config import settings

logger = logging.getLogger("ccip.gateway.auth")

_redis_client: aioredis.Redis | None = None


def _get_redis() -> aioredis.Redis:
    global _redis_client
    if _redis_client is None:
        _redis_client = aioredis.from_url(settings.redis_url, decode_responses=True)
    return _redis_client


async def _is_token_revoked(sub: str, jti: str | None, iat: int | None) -> bool:
    """Check Redis deny-list for revoked JTI or user-wide logout timestamp."""
    try:
        redis = _get_redis()
        if jti and await redis.exists(f"revoked_jti:{jti}"):
            return True
        revoked_before = await redis.get(f"revoked_user_before:{sub}")
        if revoked_before is not None and iat is not None:
            if int(iat) <= int(revoked_before):
                return True
    except Exception as exc:
        logger.warning("Redis revocation check unavailable: %s", exc)
    return False


async def get_verified_user_headers(request: Request) -> dict[str, str] | Response:
    """
    Verify the JWT from the Authorization header and return user context
    headers to forward to downstream services.

    Returns a dict of headers on success, or an error Response on failure.
    """
    auth_header = request.headers.get("Authorization")

    if not auth_header or not auth_header.startswith("Bearer "):
        return Response(
            content='{"success":false,"message":"Missing or invalid Authorization header","errors":[{"code":"UNAUTHORIZED","message":"Bearer token required"}]}',
            status_code=401,
            media_type="application/json",
        )

    token = auth_header.split(" ", 1)[1]

    try:
        payload = decode_token(
            token=token,
            secret_key=settings.JWT_SECRET_KEY,
            algorithm=settings.JWT_ALGORITHM,
            expected_type="access",
        )
    except Exception as exc:
        logger.warning("JWT verification failed: %s", exc)
        return Response(
            content='{"success":false,"message":"Invalid or expired token","errors":[{"code":"UNAUTHORIZED","message":"Token verification failed"}]}',
            status_code=401,
            media_type="application/json",
        )

    if await _is_token_revoked(payload.sub, payload.jti, payload.iat):
        return Response(
            content='{"success":false,"message":"Token has been revoked","errors":[{"code":"UNAUTHORIZED","message":"Token revoked"}]}',
            status_code=401,
            media_type="application/json",
        )

    return {
        "X-User-Id": payload.sub,
        "X-Tenant-Id": payload.tenant_id,
        "X-User-Role": payload.role.value if hasattr(payload.role, 'value') else str(payload.role),
        "X-User-Email": payload.email or "",
    }
