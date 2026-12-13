"""
ABDM Integration Service — SQLAlchemy Models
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


class ABHALink(Base):
    """
    Links an internal patient UUID to an official ABDM ABHA Number & Address.
    """

    __tablename__ = "abha_links"
    __table_args__ = (
        Index("idx_abha_tenant", "tenant_id"),
        Index("idx_abha_patient", "patient_id"),
        Index("idx_abha_number", "abha_number"),
        Index("idx_abha_address", "abha_address"),
        {"schema": "abdm_schema"},
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id = Column(UUID(as_uuid=True), nullable=False)
    patient_id = Column(UUID(as_uuid=True), nullable=False)

    abha_number = Column(String(50), nullable=False)
    abha_address = Column(String(100), nullable=False)
    status = Column(String(50), default="linked")  # "linked", "unlinked", "pending"

    profile_data = Column(JSONB, default=dict)
    linked_at = Column(DateTime(timezone=True), default=utcnow)
    updated_at = Column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class ConsentArtifact(Base):
    """
    ABDM M3 Consent Request & Granted Consent Artifacts.
    """

    __tablename__ = "consent_artifacts"
    __table_args__ = (
        Index("idx_ca_tenant", "tenant_id"),
        Index("idx_ca_patient", "patient_id"),
        Index("idx_ca_status", "status"),
        Index("idx_ca_artifact_id", "consent_artifact_id"),
        {"schema": "abdm_schema"},
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id = Column(UUID(as_uuid=True), nullable=False)
    patient_id = Column(UUID(as_uuid=True), nullable=False)
    abha_address = Column(String(100), nullable=False)

    consent_request_id = Column(UUID(as_uuid=True), default=uuid.uuid4)
    consent_artifact_id = Column(String(255), nullable=True)

    status = Column(String(50), default="REQUESTED")  # REQUESTED, GRANTED, DENIED, REVOKED, EXPIRED
    purpose_code = Column(String(50), default="CAREMGT")
    hi_types = Column(JSONB, default=list)  # DiagnosticReport, Prescription, etc.
    excluded_categories = Column(JSONB, default=list)  # mental_health, hiv_sti, tuberculosis, reproductive_obgyn

    date_range_from = Column(DateTime(timezone=True), nullable=True)
    date_range_to = Column(DateTime(timezone=True), nullable=True)
    data_erase_at = Column(DateTime(timezone=True), nullable=True)
    expires_at = Column(DateTime(timezone=True), nullable=True)

    raw_artifact = Column(JSONB, default=dict)
    created_at = Column(DateTime(timezone=True), default=utcnow)
    updated_at = Column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class ABDMTransaction(Base):
    """
    Audit log of all ABDM Gateway requests, callbacks, and webhooks.
    """

    __tablename__ = "abdm_transactions"
    __table_args__ = (
        Index("idx_txn_tenant", "tenant_id"),
        Index("idx_txn_id", "transaction_id"),
        Index("idx_txn_type", "txn_type"),
        Index("idx_txn_created", "created_at"),
        {"schema": "abdm_schema"},
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id = Column(UUID(as_uuid=True), nullable=False)
    transaction_id = Column(String(255), nullable=False)
    txn_type = Column(String(100), nullable=False)  # "OTP_GENERATE", "CONSENT_REQUEST", "DATA_TRANSFER"
    status = Column(String(50), default="INITIATED")  # INITIATED, SUCCESS, FAILED, TIMEOUT

    request_payload = Column(JSONB, default=dict)
    response_payload = Column(JSONB, default=dict)
    error_message = Column(Text, nullable=True)

    created_at = Column(DateTime(timezone=True), default=utcnow)


class DataTransferJob(Base):
    """
    HIU / HIP Health Data Transfer Sessions and encryption keys.
    """

    __tablename__ = "data_transfer_jobs"
    __table_args__ = (
        Index("idx_dt_tenant", "tenant_id"),
        Index("idx_dt_consent", "consent_artifact_id"),
        Index("idx_dt_status", "status"),
        {"schema": "abdm_schema"},
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id = Column(UUID(as_uuid=True), nullable=False)
    consent_artifact_id = Column(String(255), nullable=False)

    role = Column(String(20), nullable=False)  # "HIU" (requesting data) | "HIP" (providing data)
    status = Column(String(50), default="INITIATED")  # INITIATED, ENCRYPTED, TRANSFERRED, DECRYPTED, FAILED

    # Ephemeral Key Material (stored securely for transaction duration)
    our_public_key = Column(Text, nullable=False)
    our_private_key = Column(Text, nullable=False)
    their_public_key = Column(Text, nullable=True)
    nonce = Column(Text, nullable=True)

    data_count = Column(Integer, default=0)
    created_at = Column(DateTime(timezone=True), default=utcnow)
    completed_at = Column(DateTime(timezone=True), nullable=True)

