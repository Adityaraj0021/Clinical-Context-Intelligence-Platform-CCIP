"""
Knowledge Graph Service — Pydantic Schemas

Request/response models for the Knowledge Graph API.
"""

from datetime import datetime
from typing import Any, Dict, List, Optional
from uuid import UUID

from pydantic import BaseModel, Field


# ---------------------------------------------------------------------------
# Graph Sync
# ---------------------------------------------------------------------------

class SyncPatientRequest(BaseModel):
    patient_id: UUID = Field(..., description="Patient UUID to sync to graph")


class SyncPatientResponse(BaseModel):
    patient_id: UUID
    entities_processed: int
    nodes_created: int
    nodes_updated: int
    relationships_created: int
    sync_job_id: Optional[UUID] = None
    message: str = "Patient graph synced successfully"


class SyncJobStatus(BaseModel):
    id: UUID
    patient_id: Optional[UUID]
    job_type: str
    status: str
    entities_processed: int = 0
    nodes_created: int = 0
    nodes_updated: int = 0
    relationships_created: int = 0
    error_message: Optional[str] = None
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    duration_seconds: Optional[int] = None
    created_at: datetime

    class Config:
        from_attributes = True


# ---------------------------------------------------------------------------
# Graph Nodes
# ---------------------------------------------------------------------------

class NodeBase(BaseModel):
    id: str = Field(..., description="Neo4j element ID")
    labels: List[str] = Field(default_factory=list)
    properties: Dict[str, Any] = Field(default_factory=dict)


class RelationshipBase(BaseModel):
    id: str
    type: str
    start_node_id: str
    end_node_id: str
    properties: Dict[str, Any] = Field(default_factory=dict)


class PatientGraphResponse(BaseModel):
    patient_id: UUID
    nodes: List[Dict[str, Any]]
    relationships: List[Dict[str, Any]]
    node_count: int
    relationship_count: int


# ---------------------------------------------------------------------------
# Clinical Timelines
# ---------------------------------------------------------------------------

class ConditionTimelineItem(BaseModel):
    condition: str
    code: Optional[str] = None
    onset_date: Optional[str] = None
    status: Optional[str] = None


class MedicationHistoryItem(BaseModel):
    medication: str
    code: Optional[str] = None
    start_date: Optional[str] = None
    status: Optional[str] = None
    dosage: Optional[str] = None


class SimilarPatient(BaseModel):
    patient_id: UUID
    common_conditions: int


# ---------------------------------------------------------------------------
# Cypher Query (raw)
# ---------------------------------------------------------------------------

class CypherQueryRequest(BaseModel):
    query: str = Field(..., description="Cypher query string")
    parameters: Optional[Dict[str, Any]] = Field(default_factory=dict)


class CypherQueryResponse(BaseModel):
    results: List[Dict[str, Any]]
    result_count: int


# ---------------------------------------------------------------------------
# Graph Statistics
# ---------------------------------------------------------------------------

class GraphStatisticsResponse(BaseModel):
    patient_count: int = 0
    condition_count: int = 0
    medication_count: int = 0
    procedure_count: int = 0
    observation_count: int = 0
    total_relationships: int = 0


# ---------------------------------------------------------------------------
# Schema Initialization
# ---------------------------------------------------------------------------

class SchemaInitResponse(BaseModel):
    constraints_created: int
    message: str = "Schema initialized successfully"


# ---------------------------------------------------------------------------
# Standard responses
# ---------------------------------------------------------------------------

class PaginatedResponse(BaseModel):
    data: List[Any]
    total: int
    page: int
    page_size: int


class ErrorResponse(BaseModel):
    error: str
    detail: Optional[str] = None
    request_id: Optional[str] = None

