"""
Clinical Service — SQLAlchemy Models

Tables in clinical_schema:
- resolved_entities: Master entities after cross-hospital resolution
- entity_links: Links between source entities and resolved entities
- duplicates: Detected duplicate records
- conflicts: Conflicting clinical data
- missing_data_alerts: Identified gaps in clinical data
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import (
    Boolean, Column, DateTime, Float, ForeignKey, Index, Integer,
    JSON, String, Text, UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID
from sqlalchemy.orm import relationship

from app.database import Base


def utcnow():
    return datetime.now(timezone.utc)


class ResolvedEntity(Base):
    """
    Master entity after cross-hospital entity resolution.
    
    Represents a single clinical entity (condition, medication, procedure)
    that has been resolved across multiple source systems.
    """
    
    __tablename__ = "resolved_entities"
    __table_args__ = (
        Index("idx_resolved_tenant", "tenant_id"),
        Index("idx_resolved_patient", "patient_id"),
        Index("idx_resolved_type", "entity_type"),
        Index("idx_resolved_code", "standard_code"),
        Index("idx_resolved_status", "status"),
        {"schema": "clinical_schema"},
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id = Column(UUID(as_uuid=True), nullable=False)
    patient_id = Column(UUID(as_uuid=True), nullable=False)  # Link to patient_schema
    
    # Entity identification
    entity_type = Column(String(50), nullable=False)  # condition, medication, procedure, observation
    standard_code = Column(String(100))  # ICD-10, SNOMED, LOINC, RxNorm
    standard_system = Column(String(100))  # http://snomed.info/sct, etc.
    display_name = Column(String(500), nullable=False)
    
    # Normalized clinical data
    normalized_data = Column(JSONB, nullable=False)  # Standardized representation
    
    # Confidence and provenance
    confidence_score = Column(Float, default=1.0)  # 0.0 - 1.0
    source_count = Column(Integer, default=1)  # Number of source entities merged
    source_trust = Column(String(50), default="hospital_verified")  # hospital_verified | patient_self_uploaded
    review_state = Column(String(50), default="verified")  # verified | unverified_draft
    sensitivity_category = Column(String(50))  # mental_health | hiv_sti | tuberculosis | reproductive_obgyn
    
    # Clinical context
    onset_date = Column(DateTime(timezone=True))
    resolved_date = Column(DateTime(timezone=True))
    status = Column(String(50), default="active")  # active, inactive, resolved, error
    severity = Column(String(50))  # mild, moderate, severe
    
    # Uncertainty flags
    has_conflicts = Column(Boolean, default=False)
    has_missing_data = Column(Boolean, default=False)
    uncertainty_score = Column(Float)  # 0.0 (certain) to 1.0 (highly uncertain)
    
    # Processing
    last_resolved_at = Column(DateTime(timezone=True), default=utcnow)
    resolved_by = Column(String(100))  # Algorithm version
    
    # Metadata
    metadata_ = Column("metadata", JSONB, default=dict)
    created_at = Column(DateTime(timezone=True), default=utcnow)
    updated_at = Column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)
    
    # Relationships
    entity_links = relationship("EntityLink", back_populates="resolved_entity", lazy="selectin")
    conflicts = relationship("Conflict", back_populates="resolved_entity")


class EntityLink(Base):
    """
    Links source FHIR resources to resolved entities.
    
    Many-to-one: Multiple source resources → One resolved entity
    """
    
    __tablename__ = "entity_links"
    __table_args__ = (
        Index("idx_link_resolved", "resolved_entity_id"),
        Index("idx_link_source", "source_resource_id"),
        Index("idx_link_confidence", "confidence_score"),
        UniqueConstraint("resolved_entity_id", "source_resource_id", name="uq_resolved_source"),
        {"schema": "clinical_schema"},
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    resolved_entity_id = Column(
        UUID(as_uuid=True),
        ForeignKey("clinical_schema.resolved_entities.id"),
        nullable=False
    )
    
    # Source FHIR resource
    source_resource_id = Column(UUID(as_uuid=True), nullable=False)  # Link to fhir_schema.fhir_resources
    source_resource_type = Column(String(50), nullable=False)
    source_organization_id = Column(UUID(as_uuid=True))
    source_organization_name = Column(String(255))
    
    # Linking confidence
    confidence_score = Column(Float, nullable=False)  # How confident is this link?
    match_method = Column(String(50))  # exact, fuzzy, ml_model, manual
    match_reason = Column(Text)  # Why was this linked?
    
    # Status
    is_primary = Column(Boolean, default=False)  # Is this the primary/authoritative source?
    status = Column(String(50), default="active")  # active, superseded, rejected
    
    # Metadata
    linked_at = Column(DateTime(timezone=True), default=utcnow)
    linked_by = Column(String(100))  # user_id or algorithm
    metadata_ = Column("metadata", JSONB, default=dict)
    created_at = Column(DateTime(timezone=True), default=utcnow)
    
    # Relationships
    resolved_entity = relationship("ResolvedEntity", back_populates="entity_links")


class Duplicate(Base):
    """
    Detected duplicate records within or across organizations.
    """
    
    __tablename__ = "duplicates"
    __table_args__ = (
        Index("idx_dup_tenant", "tenant_id"),
        Index("idx_dup_patient", "patient_id"),
        Index("idx_dup_status", "status"),
        Index("idx_dup_similarity", "similarity_score"),
        {"schema": "clinical_schema"},
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id = Column(UUID(as_uuid=True), nullable=False)
    patient_id = Column(UUID(as_uuid=True), nullable=False)
    
    # Duplicate pair
    resource_1_id = Column(UUID(as_uuid=True), nullable=False)  # FHIR resource ID
    resource_2_id = Column(UUID(as_uuid=True), nullable=False)
    resource_type = Column(String(50), nullable=False)
    
    # Organizations
    org_1_id = Column(UUID(as_uuid=True))
    org_2_id = Column(UUID(as_uuid=True))
    is_cross_hospital = Column(Boolean, default=False)
    
    # Similarity analysis
    similarity_score = Column(Float, nullable=False)  # 0.0 to 1.0
    similarity_method = Column(String(50))  # fuzzy_matching, ml_model, exact
    matching_fields = Column(JSON().with_variant(ARRAY(String), "postgresql"), default=list)  # Which fields matched?
    differing_fields = Column(JSON().with_variant(ARRAY(String), "postgresql"), default=list)  # Which fields differ?
    
    # Comparison details
    comparison_data = Column(JSONB)  # Detailed field-by-field comparison
    
    # Resolution
    status = Column(String(50), default="pending")  # pending, confirmed, rejected, merged
    resolution_action = Column(String(50))  # merge, keep_both, delete_one
    resolved_by = Column(UUID(as_uuid=True))  # User who resolved
    resolved_at = Column(DateTime(timezone=True))
    resolution_notes = Column(Text)
    
    # Metadata
    detected_at = Column(DateTime(timezone=True), default=utcnow)
    detection_algorithm = Column(String(100))
    metadata_ = Column("metadata", JSONB, default=dict)
    created_at = Column(DateTime(timezone=True), default=utcnow)
    updated_at = Column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class Conflict(Base):
    """
    Conflicting clinical data across sources.
    
    E.g., Different diagnoses for same condition, conflicting medication dosages.
    """
    
    __tablename__ = "conflicts"
    __table_args__ = (
        Index("idx_conflict_tenant", "tenant_id"),
        Index("idx_conflict_patient", "patient_id"),
        Index("idx_conflict_entity", "resolved_entity_id"),
        Index("idx_conflict_status", "status"),
        Index("idx_conflict_severity", "severity"),
        {"schema": "clinical_schema"},
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id = Column(UUID(as_uuid=True), nullable=False)
    patient_id = Column(UUID(as_uuid=True), nullable=False)
    resolved_entity_id = Column(
        UUID(as_uuid=True),
        ForeignKey("clinical_schema.resolved_entities.id")
    )
    
    # Conflict description
    conflict_type = Column(String(50), nullable=False)  # date, value, code, status, dosage
    field_name = Column(String(100), nullable=False)  # Which field has conflict?
    conflicting_values = Column(JSONB, nullable=False)  # Array of conflicting values with sources
    
    # Severity assessment
    severity = Column(String(50), default="medium")  # low, medium, high, critical
    clinical_impact = Column(String(50))  # minimal, moderate, significant, critical
    
    # Context
    description = Column(Text)
    recommendation = Column(Text)  # Suggested resolution
    
    # Resolution
    status = Column(String(50), default="open")  # open, investigating, resolved, dismissed
    resolved_value = Column(JSONB)  # Accepted value after resolution
    resolved_by = Column(UUID(as_uuid=True))
    resolved_at = Column(DateTime(timezone=True))
    resolution_notes = Column(Text)
    
    # Metadata
    detected_at = Column(DateTime(timezone=True), default=utcnow)
    detection_algorithm = Column(String(100))
    requires_human_review = Column(Boolean, default=True)
    metadata_ = Column("metadata", JSONB, default=dict)
    created_at = Column(DateTime(timezone=True), default=utcnow)
    updated_at = Column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)
    
    # Relationships
    resolved_entity = relationship("ResolvedEntity", back_populates="conflicts")


class MissingDataAlert(Base):
    """
    Identified gaps or missing data in patient's clinical records.
    """
    
    __tablename__ = "missing_data_alerts"
    __table_args__ = (
        Index("idx_missing_tenant", "tenant_id"),
        Index("idx_missing_patient", "patient_id"),
        Index("idx_missing_type", "data_type"),
        Index("idx_missing_priority", "priority"),
        Index("idx_missing_status", "status"),
        {"schema": "clinical_schema"},
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id = Column(UUID(as_uuid=True), nullable=False)
    patient_id = Column(UUID(as_uuid=True), nullable=False)
    
    # Missing data identification
    data_type = Column(String(50), nullable=False)  # lab_result, medication, vital_sign, diagnosis
    expected_field = Column(String(100))  # Specific field that's missing
    context = Column(String(500))  # Why this data is expected
    
    # Impact assessment
    priority = Column(String(50), default="medium")  # low, medium, high, critical
    clinical_impact = Column(Text)  # How does this gap affect care?
    
    # Detection
    detected_reason = Column(Text)  # Why was this flagged as missing?
    detection_method = Column(String(100))  # rule_based, ml_model, clinical_pathway
    
    # Expected timeline & open-loop follow-up tracking
    normalized_code = Column(String(100))
    code_system = Column(String(50))
    risk_tier = Column(String(30), default="routine")  # routine | urgent | critical
    due_at = Column(DateTime(timezone=True))
    order_resource_id = Column(UUID(as_uuid=True))
    nudge_count = Column(Integer, default=0)
    last_nudged_at = Column(DateTime(timezone=True))
    expected_date_range_start = Column(DateTime(timezone=True))
    expected_date_range_end = Column(DateTime(timezone=True))
    last_known_date = Column(DateTime(timezone=True))  # When was this data last available?
    
    # Resolution
    status = Column(String(50), default="open")  # open, investigating, found, not_applicable
    resolved_by = Column(UUID(as_uuid=True))
    resolved_at = Column(DateTime(timezone=True))
    resolution_notes = Column(Text)
    found_resource_id = Column(UUID(as_uuid=True))  # If data was found
    
    # Metadata
    detected_at = Column(DateTime(timezone=True), default=utcnow)
    metadata_ = Column("metadata", JSONB, default=dict)
    created_at = Column(DateTime(timezone=True), default=utcnow)
    updated_at = Column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)
