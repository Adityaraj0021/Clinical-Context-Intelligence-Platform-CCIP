"""
Audit Service — SQLAlchemy Models (Immutable Append-Only Audit Trail)
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import (
    Boolean, Column, DateTime, Index,
    Integer, String, Text, event,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID

from app.database import Base


def utcnow():
    return datetime.now(timezone.utc)


class AuditLog(Base):
    """
    Append-only immutable record of every healthcare data access or mutation.
    Meets HIPAA § 164.312(b), GDPR Article 30, and ABDM security guidelines.
    """

    __tablename__ = "audit_logs"
    __table_args__ = (
        Index("idx_al_tenant", "tenant_id"),
        Index("idx_al_patient", "patient_id"),
        Index("idx_al_user", "user_id"),
        Index("idx_al_action", "action"),
        Index("idx_al_resource", "resource_type"),
        Index("idx_al_created", "created_at"),
        {"schema": "audit_schema"},
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id = Column(UUID(as_uuid=True), nullable=False)
    patient_id = Column(UUID(as_uuid=True), nullable=True)  # Nullable for system/admin events

    # Actor information
    user_id = Column(UUID(as_uuid=True), nullable=False)
    user_role = Column(String(50), nullable=True)  # physician, patient, admin, system

    # Action performed
    action = Column(String(50), nullable=False)  # READ, WRITE, DELETE, EXPORT, CONSENT_GRANT, ABDM_SYNC
    resource_type = Column(String(50), nullable=False)  # Patient, FHIRResource, ClinicalEntity, GraphQuery
    resource_id = Column(String(255), nullable=True)
    purpose = Column(String(50), default="TREATMENT")  # TREATMENT, RESEARCH, PAYMENT, OPERATIONS

    # Client context
    ip_address = Column(String(45), nullable=True)  # IPv4 / IPv6
    user_agent = Column(Text, nullable=True)

    # Event details & diffs
    details = Column(JSONB, default=dict)

    created_at = Column(DateTime(timezone=True), default=utcnow)


class ComplianceReport(Base):
    """
    Stores historical compliance audit reports (HIPAA/GDPR periodic audits).
    """

    __tablename__ = "compliance_reports"
    __table_args__ = (
        Index("idx_cr_tenant", "tenant_id"),
        Index("idx_cr_type", "report_type"),
        Index("idx_cr_created", "created_at"),
        {"schema": "audit_schema"},
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id = Column(UUID(as_uuid=True), nullable=False)

    report_type = Column(String(50), nullable=False)  # "HIPAA_ACCESS", "GDPR_DISCLOSURE", "ABDM_CONSENT"
    generated_by = Column(UUID(as_uuid=True), nullable=False)
    date_from = Column(DateTime(timezone=True), nullable=False)
    date_to = Column(DateTime(timezone=True), nullable=False)

    total_events = Column(Integer, default=0)
    summary_data = Column(JSONB, default=dict)

    created_at = Column(DateTime(timezone=True), default=utcnow)


@event.listens_for(AuditLog, "before_update")
def _prevent_audit_log_update(mapper, connection, target):
    raise ValueError("AuditLog records are immutable and cannot be updated")


@event.listens_for(AuditLog, "before_delete")
def _prevent_audit_log_delete(mapper, connection, target):
    raise ValueError("AuditLog records are immutable and cannot be deleted")

