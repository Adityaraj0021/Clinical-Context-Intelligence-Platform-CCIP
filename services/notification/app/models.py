"""
Notification Service — SQLAlchemy Models
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import (
    Boolean, Column, DateTime, Index,
    Integer, String, Text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID

from app.database import Base


def utcnow():
    return datetime.now(timezone.utc)


class Notification(Base):
    """
    Tracks all dispatched and pending notifications.
    """

    __tablename__ = "notifications"
    __table_args__ = (
        Index("idx_notif_tenant", "tenant_id"),
        Index("idx_notif_recipient", "recipient_id"),
        Index("idx_notif_channel", "channel"),
        Index("idx_notif_status", "status"),
        Index("idx_notif_created", "created_at"),
        {"schema": "notif_schema"},
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id = Column(UUID(as_uuid=True), nullable=False)
    recipient_id = Column(UUID(as_uuid=True), nullable=True)  # User or Patient UUID

    channel = Column(String(50), nullable=False)  # email, sms, push
    recipient_address = Column(String(255), nullable=False)  # email address, phone number, token
    priority = Column(String(20), default="normal")  # low, normal, high, critical
    status = Column(String(50), default="PENDING")  # PENDING, DELIVERED, FAILED, SUPPRESSED

    template_code = Column(String(100), nullable=True)
    subject = Column(String(255), nullable=True)
    body = Column(Text, nullable=False)
    template_data = Column(JSONB, default=dict)

    sent_at = Column(DateTime(timezone=True), nullable=True)
    error_message = Column(Text, nullable=True)

    created_at = Column(DateTime(timezone=True), default=utcnow)
    updated_at = Column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class NotificationTemplate(Base):
    """
    Custom templates stored in the database.
    """

    __tablename__ = "notification_templates"
    __table_args__ = (
        Index("idx_tmpl_tenant", "tenant_id"),
        Index("idx_tmpl_code", "template_code"),
        {"schema": "notif_schema"},
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id = Column(UUID(as_uuid=True), nullable=False)

    template_code = Column(String(100), nullable=False, unique=True)
    channel = Column(String(50), nullable=False)
    subject_template = Column(String(255), nullable=True)
    body_template = Column(Text, nullable=False)
    description = Column(Text, nullable=True)

    created_at = Column(DateTime(timezone=True), default=utcnow)
    updated_at = Column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class UserPreference(Base):
    """
    Patient and Provider notification delivery preferences.
    """

    __tablename__ = "user_preferences"
    __table_args__ = (
        Index("idx_pref_tenant", "tenant_id"),
        Index("idx_pref_user", "user_id"),
        {"schema": "notif_schema"},
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id = Column(UUID(as_uuid=True), nullable=False)
    user_id = Column(UUID(as_uuid=True), nullable=False, unique=True)

    email_enabled = Column(Boolean, default=True)
    sms_enabled = Column(Boolean, default=True)
    push_enabled = Column(Boolean, default=True)
    clinical_alerts_enabled = Column(Boolean, default=True)
    consent_notices_enabled = Column(Boolean, default=True)
    digest_frequency = Column(String(20), default="immediate")

    created_at = Column(DateTime(timezone=True), default=utcnow)
    updated_at = Column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class DeliveryLog(Base):
    """
    Low-level provider delivery acknowledgements and errors.
    """

    __tablename__ = "delivery_logs"
    __table_args__ = (
        Index("idx_log_tenant", "tenant_id"),
        Index("idx_log_notif", "notification_id"),
        Index("idx_log_status", "status"),
        {"schema": "notif_schema"},
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id = Column(UUID(as_uuid=True), nullable=False)
    notification_id = Column(UUID(as_uuid=True), nullable=False)

    channel = Column(String(50), nullable=False)
    recipient = Column(String(255), nullable=False)
    status = Column(String(50), nullable=False)  # DELIVERED, FAILED
    provider_response = Column(JSONB, default=dict)

    created_at = Column(DateTime(timezone=True), default=utcnow)

