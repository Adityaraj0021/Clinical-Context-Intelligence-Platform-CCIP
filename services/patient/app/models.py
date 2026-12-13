"""
Patient Service — SQLAlchemy Models

Tables in patient_schema: patient_profiles, consents.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import (
    Boolean, Column, DateTime, ForeignKey, Index, Integer,
    JSON, String, Text, UniqueConstraint, ARRAY,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import relationship

from app.database import Base


def utcnow():
    return datetime.now(timezone.utc)


class PatientProfile(Base):
    __tablename__ = "patient_profiles"
    __table_args__ = (
        Index("idx_patient_abha", "abha_number"),
        Index("idx_patient_tenant", "tenant_id"),
        Index("idx_patient_user", "user_id"),
        {"schema": "patient_schema"},
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id = Column(UUID(as_uuid=True), nullable=False, unique=True)
    tenant_id = Column(UUID(as_uuid=True), nullable=False)
    abha_number = Column(String(50))
    abha_address = Column(String(255))
    first_name = Column(String(100), nullable=False)
    last_name = Column(String(100))
    date_of_birth = Column(DateTime)
    gender = Column(String(20))
    blood_group = Column(String(10))
    contact_phone = Column(String(20))
    contact_email = Column(String(255))
    address = Column(JSON().with_variant(JSONB(), "postgresql"))
    emergency_contacts = Column(JSON().with_variant(JSONB(), "postgresql"), default=list)
    metadata_ = Column("metadata", JSON().with_variant(JSONB(), "postgresql"), default=dict)
    created_at = Column(DateTime(timezone=True), default=utcnow)
    updated_at = Column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    consents = relationship("Consent", back_populates="patient", lazy="selectin")


class Consent(Base):
    __tablename__ = "consents"
    __table_args__ = (
        Index("idx_consent_patient", "patient_id"),
        Index("idx_consent_status", "status"),
        {"schema": "patient_schema"},
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id = Column(UUID(as_uuid=True), nullable=False)
    patient_id = Column(UUID(as_uuid=True), ForeignKey("patient_schema.patient_profiles.id"), nullable=False)
    granted_to_user_id = Column(UUID(as_uuid=True))
    granted_to_org_id = Column(UUID(as_uuid=True))
    consent_type = Column(String(50), nullable=False)
    purpose = Column(String(100))
    hi_types = Column(JSON().with_variant(ARRAY(String), "postgresql"))
    date_range_from = Column(DateTime(timezone=True))
    date_range_to = Column(DateTime(timezone=True))
    expiry_at = Column(DateTime(timezone=True))
    status = Column(String(30), default="requested")
    abdm_consent_id = Column(String(255))
    abdm_consent_artifact = Column(JSON().with_variant(JSONB(), "postgresql"))
    excluded_categories = Column(JSON().with_variant(JSONB(), "postgresql"), default=list)
    caregiver_permissions = Column(JSON().with_variant(JSONB(), "postgresql"), default=dict)
    metadata_ = Column("metadata", JSON().with_variant(JSONB(), "postgresql"), default=dict)
    granted_at = Column(DateTime(timezone=True))
    revoked_at = Column(DateTime(timezone=True))
    created_at = Column(DateTime(timezone=True), default=utcnow)
    updated_at = Column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    patient = relationship("PatientProfile", back_populates="consents")
