"""
Vector Service — Pydantic Schemas
"""

from datetime import datetime
from typing import Any, Dict, List, Optional
from uuid import UUID

from pydantic import BaseModel, Field


# ---------------------------------------------------------------------------
# Embed requests
# ---------------------------------------------------------------------------

class EmbedRequest(BaseModel):
    text: str = Field(..., min_length=1, description="Clinical text to embed")
    source_id: str = Field(..., description="ID of the source entity")
    source_service: str = Field(..., description="Service that owns the entity (clinical, fhir, manual)")
    entity_type: str = Field(..., description="Entity type: condition, medication, procedure, observation, note")
    patient_id: Optional[UUID] = Field(None, description="Patient UUID (omit for org-level vectors)")
    extra_payload: Optional[Dict[str, Any]] = Field(default_factory=dict)


class EmbedResponse(BaseModel):
    vector_id: str
    qdrant_point_id: str
    reused: bool = False
    dimensions: Optional[int] = None
    model: Optional[str] = None
    message: str = "Vector stored successfully"


class BatchEmbedItem(BaseModel):
    text: str
    source_id: str
    source_service: str
    entity_type: str
    patient_id: Optional[UUID] = None
    extra_payload: Optional[Dict[str, Any]] = Field(default_factory=dict)


class BatchEmbedRequest(BaseModel):
    items: List[BatchEmbedItem] = Field(..., min_length=1, max_length=500)


class BatchEmbedResponse(BaseModel):
    total: int
    processed: int
    vectors_created: int
    failed: int
    duration_seconds: int


# ---------------------------------------------------------------------------
# Patient embed
# ---------------------------------------------------------------------------

class PatientEmbedRequest(BaseModel):
    patient_id: UUID


class PatientEmbedResponse(BaseModel):
    patient_id: UUID
    job_id: Optional[str] = None
    total: int = 0
    processed: int = 0
    vectors_created: int = 0
    failed: int = 0
    duration_seconds: int = 0


# ---------------------------------------------------------------------------
# Search
# ---------------------------------------------------------------------------

class SemanticSearchRequest(BaseModel):
    query: str = Field(..., min_length=1, description="Natural-language query")
    top_k: int = Field(default=10, ge=1, le=100)
    score_threshold: float = Field(default=0.6, ge=0.0, le=1.0)
    entity_type: Optional[str] = Field(None, description="Filter by entity type")
    patient_id: Optional[UUID] = Field(None, description="Scope to a specific patient")


class HybridSearchRequest(BaseModel):
    query: str = Field(..., min_length=1)
    metadata_filters: Dict[str, Any] = Field(
        default_factory=dict,
        description="Payload field filters e.g. {entity_type: condition, code: E11}",
    )
    top_k: int = Field(default=10, ge=1, le=100)
    score_threshold: float = Field(default=0.5, ge=0.0, le=1.0)


class SearchResultItem(BaseModel):
    score: float
    entity_type: Optional[str]
    source_id: Optional[str]
    source_service: Optional[str]
    patient_id: Optional[str]
    text_preview: Optional[str]
    code: Optional[str]
    system: Optional[str]
    point_id: str


class SearchResponse(BaseModel):
    results: List[SearchResultItem]
    result_count: int
    query: str


# ---------------------------------------------------------------------------
# Patient vector listing
# ---------------------------------------------------------------------------

class VectorRecordSummary(BaseModel):
    id: str
    source_id: str
    entity_type: str
    source_service: str
    text_length: Optional[int]
    embedding_model: str
    embedding_provider: str
    last_embedded_at: Optional[str]
    qdrant_point_id: str


class PatientVectorsResponse(BaseModel):
    patient_id: UUID
    vectors: List[VectorRecordSummary]
    total: int


class DeleteVectorsResponse(BaseModel):
    patient_id: UUID
    deleted_count: int
    message: str = "Patient vectors deleted"


# ---------------------------------------------------------------------------
# Statistics / Health
# ---------------------------------------------------------------------------

class CollectionInfo(BaseModel):
    name: str
    vectors_count: Optional[int]
    points_count: Optional[int]
    status: Optional[str]
    dimensions: int
    distance: str


class StatisticsResponse(BaseModel):
    collection: Dict[str, Any]
    entity_type_counts: Dict[str, int]

