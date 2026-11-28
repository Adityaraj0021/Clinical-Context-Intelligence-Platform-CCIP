"""
GraphRAG Service — SQLAlchemy Models
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import (
    Boolean, Column, DateTime, Float, Index,
    Integer, String, Text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID

from app.database import Base


def utcnow():
    return datetime.now(timezone.utc)


class QueryHistory(Base):
    """
    Audit log of clinical questions, graph+vector context, and generated answers.
    """

    __tablename__ = "query_history"
    __table_args__ = (
        Index("idx_qh_tenant", "tenant_id"),
        Index("idx_qh_patient", "patient_id"),
        Index("idx_qh_user", "user_id"),
        Index("idx_qh_created", "created_at"),
        {"schema": "graphrag_schema"},
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id = Column(UUID(as_uuid=True), nullable=False)
    patient_id = Column(UUID(as_uuid=True), nullable=False)
    user_id = Column(UUID(as_uuid=True), nullable=True)

    query_text = Column(Text, nullable=False)
    query_type = Column(String(50), default="qa")  # "qa", "summary", "timeline"
    specialty = Column(String(50), nullable=True)  # "cardiology", "oncology", etc.

    # Generated answer
    answer = Column(Text, nullable=False)
    confidence_score = Column(Float, nullable=True)

    # Retrieval Context details
    graph_context = Column(JSONB, default=dict)
    vector_context = Column(JSONB, default=list)
    citations = Column(JSONB, default=list)
    uncertainties = Column(JSONB, default=list)
    conflicts_detected = Column(JSONB, default=list)

    # Performance
    llm_model = Column(String(100), nullable=False)
    latency_ms = Column(Integer, nullable=True)
    tokens_used = Column(Integer, nullable=True)

    created_at = Column(DateTime(timezone=True), default=utcnow)


class ClinicalSummary(Base):
    """
    Persistent patient clinical synthesis records.
    """

    __tablename__ = "clinical_summaries"
    __table_args__ = (
        Index("idx_cs_tenant", "tenant_id"),
        Index("idx_cs_patient", "patient_id"),
        Index("idx_cs_specialty", "specialty"),
        Index("idx_cs_created", "created_at"),
        {"schema": "graphrag_schema"},
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id = Column(UUID(as_uuid=True), nullable=False)
    patient_id = Column(UUID(as_uuid=True), nullable=False)

    specialty = Column(String(50), default="general")
    summary_text = Column(Text, nullable=False)
    key_findings = Column(JSONB, default=list)
    active_conditions = Column(JSONB, default=list)
    current_medications = Column(JSONB, default=list)
    risk_factors = Column(JSONB, default=list)
    missing_data_alerts = Column(JSONB, default=list)

    citations = Column(JSONB, default=list)
    llm_model = Column(String(100), nullable=False)

    created_at = Column(DateTime(timezone=True), default=utcnow)
    updated_at = Column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

