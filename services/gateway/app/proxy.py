"""
API Gateway — Reverse Proxy

Routes incoming requests to the appropriate downstream microservice,
forwarding auth context as X-User-* headers after JWT verification.
"""

from __future__ import annotations

import logging
from typing import Any

import httpx
from fastapi import Request, Response
from tenacity import retry, stop_after_attempt, wait_exponential

logger = logging.getLogger("ccip.gateway.proxy")

# Persistent async client (connection pooling)
_client: httpx.AsyncClient | None = None


def get_client() -> httpx.AsyncClient:
    global _client
    if _client is None:
        _client = httpx.AsyncClient(
            timeout=httpx.Timeout(30.0, connect=5.0),
            limits=httpx.Limits(max_connections=200, max_keepalive_connections=50),
            follow_redirects=False,
        )
    return _client


async def close_client() -> None:
    global _client
    if _client:
        await _client.aclose()
        _client = None


@retry(
    stop=stop_after_attempt(2),
    wait=wait_exponential(multiplier=0.5, min=0.25, max=2),
    reraise=True,
)
async def proxy_request(
    request: Request,
    target_url: str,
    *,
    extra_headers: dict[str, str] | None = None,
) -> Response:
    """
    Forward the incoming request to a downstream service.

    Parameters
    ----------
    request:
        The incoming FastAPI/Starlette request.
    target_url:
        Full URL of the downstream service endpoint.
    extra_headers:
        Additional headers to forward (e.g., X-User-Id, X-Tenant-Id).
    """
    client = get_client()

    # Build headers using case-insensitive httpx.Headers to prevent duplicate
    # case-variant identity headers (e.g., x-user-role vs X-User-Role).
    forwarded_headers = httpx.Headers()
    hop_by_hop = {"host", "connection", "transfer-encoding", "content-length"}
    for key, value in request.headers.items():
        lower_key = key.lower()
        if lower_key in hop_by_hop:
            continue
        # Strip any client-supplied identity/tenant headers to prevent spoofing
        if lower_key.startswith("x-user-") or lower_key.startswith("x-tenant-"):
            continue
        forwarded_headers[key] = value

    if extra_headers:
        for key, value in extra_headers.items():
            forwarded_headers[key] = value

    # Read body
    body = await request.body()

    try:
        upstream_response = await client.request(
            method=request.method,
            url=target_url,
            headers=forwarded_headers,
            content=body if body else None,
            params=dict(request.query_params),
        )
    except httpx.ConnectError as exc:
        logger.error("Cannot connect to %s: %s", target_url, exc)
        return Response(
            content='{"success":false,"message":"Service unavailable"}',
            status_code=503,
            media_type="application/json",
        )
    except httpx.TimeoutException as exc:
        logger.error("Timeout calling %s: %s", target_url, exc)
        return Response(
            content='{"success":false,"message":"Service timeout"}',
            status_code=504,
            media_type="application/json",
        )

    # Build response — pass through status, headers, body
    response_headers = dict(upstream_response.headers)
    for hop in ("transfer-encoding", "content-encoding", "content-length"):
        response_headers.pop(hop, None)

    return Response(
        content=upstream_response.content,
        status_code=upstream_response.status_code,
        headers=response_headers,
        media_type=upstream_response.headers.get("content-type", "application/json"),
    )
