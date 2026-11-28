"""
Shared Pydantic schemas used across all CCIP microservices.
Defines JWT token payloads, user context, and standard API responses.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Generic, TypeVar

from pydantic import BaseModel, Field


# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------

class UserRole(str, Enum):
    PATIENT = "patient"
    PHYSICIAN = "physician"
    HOSPITAL_ADMIN = "hospital_admin"
    ADMIN = "admin"


# ---------------------------------------------------------------------------
# JWT / Auth
# ---------------------------------------------------------------------------

class TokenPayload(BaseModel):
    """Decoded JWT token payload."""
    sub: str = Field(..., description="User ID")
    tenant_id: str = Field(..., description="Tenant ID")
    role: UserRole
    email: str | None = None
    exp: int | None = None
    iat: int | None = None
    jti: str | None = None  # JWT ID for revocation


class UserContext(BaseModel):
    """
    Resolved user context attached to every authenticated request.
    Populated by the gateway or service-level auth middleware.
    """
    user_id: uuid.UUID
    tenant_id: uuid.UUID
    role: UserRole
    email: str | None = None
    full_name: str | None = None
    organization_id: uuid.UUID | None = None
    permissions: list[str] = Field(default_factory=list)


class TimestampMixin(BaseModel):
    """Mixin for models that track created_at and updated_at timestamps."""
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class PaginationParams(BaseModel):
    """Standard query parameters for pagination."""
    page: int = Field(default=1, ge=1)
    page_size: int = Field(default=20, ge=1, le=100)


# ---------------------------------------------------------------------------
# Standard API Responses
# ---------------------------------------------------------------------------


class ErrorDetail(BaseModel):
    """Single error entry in an error response."""
    code: str
    message: str
    field: str | None = None
    details: dict[str, Any] | None = None


DataT = TypeVar("DataT")


class StandardResponse(BaseModel, Generic[DataT]):
    """Uniform envelope for all API responses."""
    success: bool = True
    message: str = "OK"
    data: DataT | None = None
    errors: list[ErrorDetail] | None = None
    request_id: str | None = None
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))




# Alias for backward/cross-service compatibility
APIResponse = StandardResponse


class PaginatedResponse(BaseModel, Generic[DataT]):
    """Paginated list response."""
    success: bool = True
    data: list[DataT] = Field(default_factory=list)
    total: int = 0
    page: int = 1
    page_size: int = 20
    total_pages: int = 0
    has_next: bool = False
    has_prev: bool = False
    request_id: str | None = None
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


# ---------------------------------------------------------------------------
# Inter-Service Event Schemas
# ---------------------------------------------------------------------------

class EventMessage(BaseModel):
    """Base schema for async events published to Redis Streams."""
    event_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    event_type: str
    source_service: str
    tenant_id: str | None = None
    user_id: str | None = None
    payload: dict[str, Any] = Field(default_factory=dict)
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    correlation_id: str | None = None


class AuditEvent(EventMessage):
    """Audit-specific event."""
    event_type: str = "audit.log"
    action: str = ""
    resource_type: str | None = None
    resource_id: str | None = None
    patient_id: str | None = None
    ip_address: str | None = None
    user_agent: str | None = None
    response_status: int | None = None
    details: dict[str, Any] = Field(default_factory=dict)


class NotificationEvent(EventMessage):
    """Notification event."""
    event_type: str = "notification.send"
    recipient_user_id: str = ""
    notification_type: str = ""
    title: str = ""
    message: str = ""
    data: dict[str, Any] = Field(default_factory=dict)
    channel: str = "in_app"
