"""
Vector Service — SQLAlchemy Models

PostgreSQL stores lightweight metadata about embedded vectors.
The actual float vectors live in Qdrant.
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


class VectorRecord(Base):
    """
    Metadata for a single vector stored in Qdrant.

    One record per embedded clinical text chunk.
    """

    __tablename__ = "vector_records"
    __table_args__ = (
        Index("idx_vec_tenant", "tenant_id"),
        Index("idx_vec_patient", "patient_id"),
        Index("idx_vec_entity_type", "entity_type"),
        Index("idx_vec_source", "source_id"),
        Index("idx_vec_qdrant", "qdrant_point_id"),
        Index("idx_vec_active", "is_active"),
        {"schema": "vector_schema"},
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id = Column(UUID(as_uuid=True), nullable=False)
    patient_id = Column(UUID(as_uuid=True), nullable=True)   # Optional; org-level vectors omit this

    # Source entity
    source_id = Column(String(255), nullable=False)           # FK to source service entity
    source_service = Column(String(50), nullable=False)       # "clinical", "fhir", "manual"
    entity_type = Column(String(50), nullable=False)          # "condition", "medication", "note", etc.

    # Qdrant reference
    qdrant_point_id = Column(String(255), nullable=False, unique=True)
    collection_name = Column(String(100), nullable=False)

    # Text that was embedded
    text_content = Column(Text, nullable=False)
    text_hash = Column(String(64), nullable=False)            # SHA-256 for dedup
    text_length = Column(Integer)

    # Embedding metadata
    embedding_model = Column(String(100), nullable=False)     # e.g. "text-embedding-3-small"
    embedding_dimensions = Column(Integer, nullable=False)
    embedding_provider = Column(String(50), nullable=False)   # "openai" | "local"

    # Additional metadata stored alongside vector in Qdrant
    payload = Column(JSONB, default=dict)

    # Status
    is_active = Column(Boolean, default=True)
    last_embedded_at = Column(DateTime(timezone=True), default=utcnow)

    created_at = Column(DateTime(timezone=True), default=utcnow)
    updated_at = Column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class EmbeddingJob(Base):
    """
    Tracks batch embedding jobs.

    Used for async bulk embedding of FHIR bundles or patient histories.
    """

    __tablename__ = "embedding_jobs"
    __table_args__ = (
        Index("idx_job_tenant", "tenant_id"),
        Index("idx_job_status", "status"),
        Index("idx_job_type", "job_type"),
        Index("idx_job_created", "created_at"),
        {"schema": "vector_schema"},
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id = Column(UUID(as_uuid=True), nullable=False)
    patient_id = Column(UUID(as_uuid=True), nullable=True)

    job_type = Column(String(50), nullable=False)             # "patient_embed", "bulk_fhir", "single"
    status = Column(String(50), default="pending")            # pending, running, completed, failed

    # Progress
    total_items = Column(Integer, default=0)
    items_processed = Column(Integer, default=0)
    items_failed = Column(Integer, default=0)
    vectors_created = Column(Integer, default=0)

    # Errors
    error_message = Column(Text, nullable=True)
    error_details = Column(JSONB, nullable=True)

    # Timing
    started_at = Column(DateTime(timezone=True), nullable=True)
    completed_at = Column(DateTime(timezone=True), nullable=True)
    duration_seconds = Column(Integer, nullable=True)

    metadata_ = Column("metadata", JSONB, default=dict)
    created_at = Column(DateTime(timezone=True), default=utcnow)
    updated_at = Column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class SearchLog(Base):
    """
    Audit log of semantic search queries.

    Useful for relevance tuning and usage analytics.
    """

    __tablename__ = "search_logs"
    __table_args__ = (
        Index("idx_search_tenant", "tenant_id"),
        Index("idx_search_patient", "patient_id"),
        Index("idx_search_created", "created_at"),
        {"schema": "vector_schema"},
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id = Column(UUID(as_uuid=True), nullable=False)
    patient_id = Column(UUID(as_uuid=True), nullable=True)
    user_id = Column(UUID(as_uuid=True), nullable=True)

    # Query
    query_text = Column(Text, nullable=False)
    entity_type_filter = Column(String(50), nullable=True)
    top_k = Column(Integer, default=10)
    score_threshold = Column(Float, nullable=True)

    # Results
    result_count = Column(Integer, default=0)
    top_score = Column(Float, nullable=True)
    execution_time_ms = Column(Integer, nullable=True)

    created_at = Column(DateTime(timezone=True), default=utcnow)

