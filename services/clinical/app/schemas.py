"""
Clinical Service — Pydantic Schemas

Request/response models for entity resolution, duplicate detection, and conflict management.
"""

from datetime import datetime
from typing import Any, Dict, List, Optional
from uuid import UUID

from pydantic import BaseModel, Field
from shared.ccip_shared.schemas import TimestampMixin, PaginationParams


# ============================================================================
# Entity Resolution Schemas
# ============================================================================

class ResolvedEntityBase(BaseModel):
    """Base schema for resolved entities."""
    entity_type: str = Field(..., description="condition, medication, procedure, observation")
    standard_code: Optional[str] = Field(None, description="ICD-10, SNOMED, LOINC, RxNorm code")
    standard_system: Optional[str] = Field(None, description="Coding system URI")
    display_name: str = Field(..., description="Human-readable entity name")
    normalized_data: Dict[str, Any] = Field(default_factory=dict)
    
    onset_date: Optional[datetime] = None
    resolved_date: Optional[datetime] = None
    status: str = "active"
    severity: Optional[str] = None
    confidence_score: float = Field(1.0, ge=0.0, le=1.0)


class ResolvedEntityCreate(ResolvedEntityBase):
    """Create resolved entity (used internally)."""
    patient_id: UUID


class ResolvedEntityResponse(ResolvedEntityBase, TimestampMixin):
    """Resolved entity response."""
    id: UUID
    tenant_id: UUID
    patient_id: UUID
    source_count: int = 0
    has_conflicts: bool = False
    has_missing_data: bool = False
    uncertainty_score: Optional[float] = None
    last_resolved_at: datetime
    
    class Config:
        from_attributes = True


class EntityLinkResponse(BaseModel):
    """Entity link response."""
    id: UUID
    source_resource_id: UUID
    source_resource_type: str
    source_organization_id: Optional[UUID] = None
    source_organization_name: Optional[str] = None
    confidence_score: float
    match_method: Optional[str] = None
    match_reason: Optional[str] = None
    is_primary: bool = False
    status: str
    linked_at: datetime
    
    class Config:
        from_attributes = True


class ResolvedEntityDetailResponse(ResolvedEntityResponse):
    """Resolved entity with links."""
    entity_links: List[EntityLinkResponse] = []


class ResolveEntitiesRequest(BaseModel):
    """Request to resolve entities for a patient."""
    patient_id: UUID
    entity_types: Optional[List[str]] = Field(
        None,
        description="Filter by entity types. If None, resolve all types."
    )
    reprocess: bool = Field(False, description="Force reprocessing even if already resolved")


class ResolveEntitiesResponse(BaseModel):
    """Response after entity resolution."""
    patient_id: UUID
    entities_processed: int
    entities_resolved: int
    entities_linked: int
    duplicates_detected: int
    conflicts_detected: int
    missing_data_alerts: int
    processing_time_seconds: float


# ============================================================================
# Duplicate Detection Schemas
# ============================================================================

class DuplicateResponse(BaseModel):
    """Duplicate detection response."""
    id: UUID
    patient_id: UUID
    resource_1_id: UUID
    resource_2_id: UUID
    resource_type: str
    org_1_id: Optional[UUID] = None
    org_2_id: Optional[UUID] = None
    is_cross_hospital: bool
    similarity_score: float
    similarity_method: Optional[str] = None
    matching_fields: List[str] = []
    differing_fields: List[str] = []
    comparison_data: Optional[Dict[str, Any]] = None
    status: str
    resolution_action: Optional[str] = None
    resolution_notes: Optional[str] = None
    detected_at: datetime
    
    class Config:
        from_attributes = True


class DuplicateListResponse(BaseModel):
    """Paginated duplicate list."""
    duplicates: List[DuplicateResponse]
    total: int
    limit: int
    offset: int


class ResolveDuplicateRequest(BaseModel):
    """Resolve a duplicate."""
    resolution_action: str = Field(..., description="merge, keep_both, delete_one")
    resolution_notes: Optional[str] = None
    keep_resource_id: Optional[UUID] = Field(None, description="Which resource to keep (for delete_one)")


# ============================================================================
# Conflict Management Schemas
# ============================================================================

class ConflictResponse(BaseModel):
    """Conflict response."""
    id: UUID
    patient_id: UUID
    resolved_entity_id: Optional[UUID] = None
    conflict_type: str
    field_name: str
    conflicting_values: Dict[str, Any]
    severity: str
    clinical_impact: Optional[str] = None
    description: Optional[str] = None
    recommendation: Optional[str] = None
    status: str
    resolution_action: Optional[str] = None
    resolution_notes: Optional[str] = None
    detected_at: datetime
    requires_human_review: bool
    
    class Config:
        from_attributes = True


class ConflictListResponse(BaseModel):
    """Paginated conflict list."""
    conflicts: List[ConflictResponse]
    total: int
    limit: int
    offset: int


class ResolveConflictRequest(BaseModel):
    """Resolve a conflict."""
    resolved_value: Dict[str, Any] = Field(..., description="Accepted value after review")
    resolution_notes: Optional[str] = None


# ============================================================================
# Missing Data Schemas
# ============================================================================

class MissingDataAlertResponse(BaseModel):
    """Missing data alert response."""
    id: UUID
    patient_id: UUID
    data_type: str
    expected_field: Optional[str] = None
    normalized_code: Optional[str] = None
    code_system: Optional[str] = None
    risk_tier: Optional[str] = "routine"
    due_at: Optional[datetime] = None
    found_resource_id: Optional[UUID] = None
    nudge_count: Optional[int] = 0
    context: Optional[str] = None
    priority: str
    clinical_impact: Optional[str] = None
    detected_reason: Optional[str] = None
    status: str
    resolution_action: Optional[str] = None
    resolution_notes: Optional[str] = None
    detected_at: datetime
    expected_date_range_start: Optional[datetime] = None
    expected_date_range_end: Optional[datetime] = None
    last_known_date: Optional[datetime] = None
    
    class Config:
        from_attributes = True


class MissingDataListResponse(BaseModel):
    """Paginated missing data alerts."""
    alerts: List[MissingDataAlertResponse]
    total: int
    limit: int
    offset: int


class ResolveMissingDataRequest(BaseModel):
    """Resolve missing data alert."""
    found_resource_id: Optional[UUID] = Field(None, description="Resource ID if data was found")
    resolution_notes: Optional[str] = None


# ============================================================================
# Clinical Summary Schemas
# ============================================================================

class ClinicalSummaryRequest(BaseModel):
    """Request clinical summary for a patient."""
    patient_id: UUID
    include_conflicts: bool = Field(True, description="Include conflict information")
    include_missing_data: bool = Field(True, description="Include missing data alerts")
    include_duplicates: bool = Field(False, description="Include duplicate detection results")


class EntitySummary(BaseModel):
    """Summary of entities by type."""
    entity_type: str
    count: int
    active_count: int
    with_conflicts: int
    with_missing_data: int
    average_confidence: float


class ClinicalSummaryResponse(BaseModel):
    """Clinical summary for a patient."""
    patient_id: UUID
    summary_generated_at: datetime
    
    # Entity counts
    total_entities: int
    entities_by_type: List[EntitySummary]
    
    # Quality metrics
    total_conflicts: int
    critical_conflicts: int
    total_missing_data_alerts: int
    critical_missing_data: int
    total_duplicates: int
    
    # Uncertainty
    average_confidence_score: float
    low_confidence_entities: int  # confidence < 0.7
    
    # Recent activity
    entities_added_last_30_days: int
    conflicts_resolved_last_30_days: int


# ============================================================================
# Fuzzy Matching Schemas
# ============================================================================

class FuzzyMatchRequest(BaseModel):
    """Request fuzzy matching for an entity."""
    entity_type: str
    display_name: str
    code: Optional[str] = None
    system: Optional[str] = None
    additional_fields: Optional[Dict[str, Any]] = None


class FuzzyMatchCandidate(BaseModel):
    """A candidate match from fuzzy matching."""
    entity_id: UUID
    display_name: str
    standard_code: Optional[str] = None
    similarity_score: float
    match_reason: str


class FuzzyMatchResponse(BaseModel):
    """Fuzzy match results."""
    query: FuzzyMatchRequest
    candidates: List[FuzzyMatchCandidate]
    best_match: Optional[FuzzyMatchCandidate] = None
    threshold_used: float


# ============================================================================
# Batch Processing Schemas
# ============================================================================

class BatchResolveRequest(BaseModel):
    """Batch resolve entities for multiple patients."""
    patient_ids: List[UUID] = Field(..., max_length=100)
    entity_types: Optional[List[str]] = None
    reprocess: bool = False


class BatchResolveResponse(BaseModel):
    """Batch resolve results."""
    total_patients: int
    patients_processed: int
    patients_failed: int
    total_entities_resolved: int
    total_duplicates_detected: int
    total_conflicts_detected: int
    processing_time_seconds: float
    failed_patient_ids: List[UUID] = []


# ============================================================================
# Terminology & Medication Safety Schemas
# ============================================================================

class IngredientSpecSchema(BaseModel):
    canonical_name: str
    rxnorm_code: str
    drug_class: str
    strength: Optional[str] = None
    is_ayush: bool = False


class MedicationSafetyRequest(BaseModel):
    """Request medication safety check across brands, FDCs, AYUSH herbs, and allergies."""
    medications: List[str]
    allergies: Optional[List[str]] = None
    patient_id: Optional[UUID] = None


class SafetyAlertSchema(BaseModel):
    alert_type: str
    severity: str
    medications: List[str]
    message: str
    shared_ingredient: Optional[str] = None
    uncertainty_note: Optional[str] = None
    source_reference: Optional[str] = None
    decomposed_ingredients: List[str] = Field(default_factory=list)


class MedicationSafetyResponse(BaseModel):
    alert_count: int
    decomposed_medications: Dict[str, List[IngredientSpecSchema]] = Field(default_factory=dict)
    alerts: List[SafetyAlertSchema]

