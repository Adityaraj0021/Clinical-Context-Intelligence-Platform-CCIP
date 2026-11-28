"""
Notification Service — Pydantic Schemas
"""

from datetime import datetime
from typing import Any, Dict, List, Optional
from uuid import UUID

from pydantic import BaseModel, Field, EmailStr


class NotificationChannel(str):
    EMAIL = "email"
    SMS = "sms"
    PUSH = "push"


class NotificationPriority(str):
    LOW = "low"
    NORMAL = "normal"
    HIGH = "high"
    CRITICAL = "critical"


class SendNotificationRequest(BaseModel):
    recipient_id: Optional[UUID] = Field(None, description="User or Patient ID")
    channel: str = Field(..., description="email | sms | push")
    recipient_address: str = Field(..., description="Email address, phone number, or push token")
    template_code: Optional[str] = Field(None, description="Pre-defined template code")
    subject: Optional[str] = Field(None, description="Subject line for email / title for push")
    message: Optional[str] = Field(None, description="Raw message text if template not used")
    template_data: Dict[str, Any] = Field(default_factory=dict, description="Variables for template substitution")
    priority: str = Field("normal", description="low | normal | high | critical")


class NotificationResponse(BaseModel):
    notification_id: UUID
    status: str
    channel: str
    recipient: str
    sent_at: Optional[datetime] = None
    message: str = "Notification queued/dispatched"


class TemplateCreate(BaseModel):
    template_code: str = Field(..., description="Unique alphanumeric identifier (e.g. CLINICAL_ALERT)")
    channel: str = Field(..., description="email | sms | push")
    subject_template: Optional[str] = Field(None, description="Jinja2 template for subject/title")
    body_template: str = Field(..., description="Jinja2 template for notification body")
    description: Optional[str] = None


class TemplateResponse(BaseModel):
    id: UUID
    template_code: str
    channel: str
    subject_template: Optional[str]
    body_template: str
    description: Optional[str]
    created_at: datetime

    class Config:
        from_attributes = True


class UserPreferenceUpdate(BaseModel):
    email_enabled: bool = True
    sms_enabled: bool = True
    push_enabled: bool = True
    clinical_alerts_enabled: bool = True
    consent_notices_enabled: bool = True
    digest_frequency: str = "immediate"  # immediate | daily | weekly


class UserPreferenceResponse(BaseModel):
    user_id: UUID
    email_enabled: bool
    sms_enabled: bool
    push_enabled: bool
    clinical_alerts_enabled: bool
    consent_notices_enabled: bool
    digest_frequency: str
    updated_at: datetime

    class Config:
        from_attributes = True


class DeliveryLogView(BaseModel):
    id: UUID
    notification_id: UUID
    channel: str
    recipient: str
    status: str
    provider_response: Optional[Dict[str, Any]]
    created_at: datetime

    class Config:
        from_attributes = True

