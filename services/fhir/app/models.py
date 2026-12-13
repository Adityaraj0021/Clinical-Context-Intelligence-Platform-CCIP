"""
FHIR Service — SQLAlchemy Models

Tables in fhir_schema:
- fhir_resources: Core FHIR resource storage (JSONB)
- fhir_bundles: Bundle metadata and ingestion tracking
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import (
    Boolean, Column, DateTime, Float, ForeignKey, Index, Integer,
    String, Text, UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import relationship

from app.database import Base


def utcnow():
    return datetime.now(timezone.utc)


class FHIRBundle(Base):
    """Metadata for ingested FHIR bundles."""
    
    __tablename__ = "fhir_bundles"
    __table_args__ = (
        Index("idx_bundle_tenant", "tenant_id"),
        Index("idx_bundle_org", "organization_id"),
        Index("idx_bundle_status", "status"),
        Index("idx_bundle_ingested", "ingested_at"),
        {"schema": "fhir_schema"},
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id = Column(UUID(as_uuid=True), nullable=False)
    organization_id = Column(UUID(as_uuid=True))  # Source organization
    
    # Bundle identification
    bundle_type = Column(String(50))  # transaction, batch, collection, document
    bundle_identifier = Column(String(255))  # Original bundle ID
    
    # Storage
    minio_path = Column(String(500))  # Path in MinIO
    resource_count = Column(Integer, default=0)
    
    # Processing
    status = Column(String(50), default="processing")  # processing, completed, failed
    error_message = Column(Text)
    
    # Metadata
    source_system = Column(String(255))
    ingested_by = Column(UUID(as_uuid=True))  # User who uploaded
    ingested_at = Column(DateTime(timezone=True), default=utcnow)
    processed_at = Column(DateTime(timezone=True))
    
    metadata_ = Column("metadata", JSONB, default=dict)
    created_at = Column(DateTime(timezone=True), default=utcnow)
    updated_at = Column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)
    
    # Relationships
    resources = relationship("FHIRResource", back_populates="bundle", lazy="selectin")


class FHIRResource(Base):
    """Individual FHIR resources extracted from bundles."""
    
    __tablename__ = "fhir_resources"
    __table_args__ = (
        Index("idx_resource_tenant", "tenant_id"),
        Index("idx_resource_type", "resource_type"),
        Index("idx_resource_patient", "patient_id"),
        Index("idx_resource_org", "organization_id"),
        Index("idx_resource_fhir_id", "fhir_id"),
        Index("idx_resource_status", "status"),
        UniqueConstraint("tenant_id", "resource_type", "fhir_id", name="uq_tenant_type_fhir_id"),
        {"schema": "fhir_schema"},
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id = Column(UUID(as_uuid=True), nullable=False)
    bundle_id = Column(
        UUID(as_uuid=True),
        ForeignKey("fhir_schema.fhir_bundles.id"),
        nullable=True
    )
    
    # FHIR resource identification
    resource_type = Column(String(50), nullable=False)  # Patient, Encounter, Condition, etc.
    fhir_id = Column(String(255), nullable=False)  # FHIR resource.id
    fhir_version = Column(String(20), default="4.0.1")  # FHIR version
    
    # Resource content (full FHIR JSON)
    resource_data = Column(JSONB, nullable=False)
    
    # References to platform entities
    patient_id = Column(UUID(as_uuid=True))  # Link to patient_schema.patient_profiles
    organization_id = Column(UUID(as_uuid=True))  # Link to organization_schema.organizations
    encounter_id = Column(UUID(as_uuid=True))  # Link to other FHIR encounter
    
    # Provenance
    source_system = Column(String(255))
    source_organization_name = Column(String(255))
    source_url = Column(String(500))
    
    # Status & Provenance / Quarantine
    status = Column(String(50), default="active")  # active, superseded, deleted
    is_deleted = Column(Boolean, default=False)
    source_trust = Column(String(50), default="hospital_verified")  # hospital_verified | patient_self_uploaded
    review_state = Column(String(50), default="verified")  # verified | unverified_draft
    extraction_tier = Column(String(30))  # tier1_native_pdf | tier2_rapidocr | tier3_vlm
    extraction_confidence = Column(Float)
    sensitivity_category = Column(String(50))  # mental_health | hiv_sti | tuberculosis | reproductive_obgyn
    clinical_recorded_at = Column(DateTime(timezone=True))
    
    # Timestamps
    resource_created_at = Column(DateTime(timezone=True))  # From FHIR meta.lastUpdated
    resource_updated_at = Column(DateTime(timezone=True))
    ingested_at = Column(DateTime(timezone=True), default=utcnow)
    
    # Metadata
    metadata_ = Column("metadata", JSONB, default=dict)
    created_at = Column(DateTime(timezone=True), default=utcnow)
    updated_at = Column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)
    
    # Relationships
    bundle = relationship("FHIRBundle", back_populates="resources")
