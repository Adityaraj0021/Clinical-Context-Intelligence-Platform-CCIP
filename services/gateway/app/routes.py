"""
API Gateway — Route Definitions

Maps URL prefixes to downstream microservice URLs and forwards
requests through the reverse proxy with JWT-verified user context.
"""

from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, Depends, Request, Response

from app.config import settings
from app.proxy import proxy_request
from app.middleware.auth import get_verified_user_headers

logger = logging.getLogger("ccip.gateway.routes")

router = APIRouter()

# ---------------------------------------------------------------------------
# Route map: URL prefix → (downstream_base_url, requires_auth)
# ---------------------------------------------------------------------------
PUBLIC_AUTH_PATHS = {
    "/api/v1/auth/login",
    "/api/v1/auth/register",
    "/api/v1/auth/refresh",
}

ROUTE_MAP: dict[str, tuple[str, bool]] = {
    "/api/v1/auth": (settings.AUTH_SERVICE_URL, True),
    "/api/v1/patients": (settings.PATIENT_SERVICE_URL, True),
    "/api/v1/organizations": (settings.ORG_SERVICE_URL, True),
    "/api/v1/fhir": (settings.FHIR_SERVICE_URL, True),
    "/api/v1/clinical": (settings.CLINICAL_SERVICE_URL, True),
    "/api/v1/kg": (settings.KG_SERVICE_URL, True),
    "/api/v1/vector": (settings.VECTOR_SERVICE_URL, True),
    "/api/v1/graphrag": (settings.GRAPHRAG_SERVICE_URL, True),
    "/api/v1/abdm": (settings.ABDM_SERVICE_URL, True),
    "/api/v1/notifications": (settings.NOTIFICATION_SERVICE_URL, True),
    "/api/v1/audit": (settings.AUDIT_SERVICE_URL, True),
    "/api/v1/admin": (settings.AUTH_SERVICE_URL, True),  # Admin routes handled by auth
}


def _resolve_route(path: str) -> tuple[str, bool] | None:
    """Find the downstream service URL for a given request path on segment boundaries."""
    for prefix, (url, auth_required) in ROUTE_MAP.items():
        if path == prefix or path.startswith(f"{prefix}/"):
            if path in PUBLIC_AUTH_PATHS:
                return url, False
            return url, auth_required
    return None


@router.api_route(
    "/api/v1/{path:path}",
    methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "HEAD"],
    include_in_schema=False,
)
async def gateway_proxy(request: Request, path: str) -> Response:
    """
    Catch-all route that proxies requests to the correct microservice.

    1. Resolves the downstream service from the URL prefix.
    2. Verifies JWT if the route requires authentication.
    3. Forwards the request with user context headers.
    """
    full_path = f"/api/v1/{path}"
    route_info = _resolve_route(full_path)

    if route_info is None:
        return Response(
            content='{"success":false,"message":"Route not found"}',
            status_code=404,
            media_type="application/json",
        )

    target_base, auth_required = route_info
    extra_headers: dict[str, str] = {}

    if auth_required:
        user_headers = await get_verified_user_headers(request)
        if isinstance(user_headers, Response):
            return user_headers  # Auth failure response
        extra_headers.update(user_headers)

    # Build the downstream URL preserving the original path
    # e.g., /api/v1/patients/profile → http://patient-service:8002/api/v1/patients/profile
    target_url = f"{target_base}{full_path}"

    return await proxy_request(request, target_url, extra_headers=extra_headers)
