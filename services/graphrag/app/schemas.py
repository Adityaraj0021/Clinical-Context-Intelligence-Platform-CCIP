"""
GraphRAG Service — Pydantic Schemas
"""

from datetime import datetime
from typing import Any, Dict, List, Literal, Optional
from uuid import UUID

from pydantic import BaseModel, Field


class Citation(BaseModel):
    source_type: str = Field(..., description="graph | vector | clinical")
    source_id: str
    display_name: str
    evidence: str
    confidence: Optional[float] = None


class ClinicalQueryRequest(BaseModel):
    patient_id: UUID = Field(..., description="Target patient UUID")
    question: str = Field(..., min_length=2, description="Clinical question to answer")
    specialty: Optional[str] = Field("general", description="Clinical specialty context (e.g. cardiology, general)")
    max_depth: Optional[int] = Field(2, ge=1, le=4, description="Graph traversal depth")
    include_raw_context: bool = Field(False, description="Whether to include graph & vector context in response")
    break_glass_reason: Optional[str] = Field(None, description="Mandatory emergency justification for break-glass access")


class ClinicalQueryResponse(BaseModel):
    patient_id: UUID
    question: str
    answer: str
    specialty: str
    citations: List[Citation] = Field(default_factory=list)
    uncertainties: List[str] = Field(default_factory=list)
    conflicts_detected: List[Dict[str, Any]] = Field(default_factory=list)
    latency_ms: int
    llm_model: str
    is_mock: bool = False
    degraded: bool = False
    evidence_counts: Dict[str, int] = Field(default_factory=dict)
    retrieval_errors: List[str] = Field(default_factory=list)
    graph_context: Optional[Dict[str, Any]] = None
    vector_context: Optional[List[Dict[str, Any]]] = None


class SummarizeRequest(BaseModel):
    patient_id: UUID = Field(..., description="Target patient UUID")
    specialty: Optional[str] = Field("general", description="Perspective: general, cardiology, oncology, nephrology, diabetes")
    time_window_days: Optional[int] = Field(None, description="Optional time window limit")
    profile: Literal["standard", "opd_30sec", "er_5sec"] = Field(
        "standard",
        description="Output format profile: standard | opd_30sec | er_5sec",
    )
    break_glass_reason: Optional[str] = Field(
        None,
        description="Mandatory emergency justification when invoking Break-Glass ER access",
    )


class OPDBriefSection(BaseModel):
    title: str
    items: List[str] = Field(default_factory=list)


class ERGoldenHourCard(BaseModel):
    patient_id: UUID
    blood_group: Optional[str] = None
    active_anticoagulants_and_insulin: List[str] = Field(default_factory=list)
    drug_allergies: List[str] = Field(default_factory=list)
    latest_renal_function: Optional[str] = None
    implanted_devices: List[str] = Field(default_factory=list)
    critical_alerts: List[str] = Field(default_factory=list)
    emergency_contacts: List[Dict[str, Any]] = Field(default_factory=list)
    source_trust_notes: List[str] = Field(default_factory=list)


class SummarizeResponse(BaseModel):
    patient_id: UUID
    specialty: str
    profile: str = "standard"
    summary_text: str
    key_findings: List[str] = Field(default_factory=list)
    active_conditions: List[str] = Field(default_factory=list)
    current_medications: List[str] = Field(default_factory=list)
    risk_factors: List[str] = Field(default_factory=list)
    missing_data_alerts: List[str] = Field(default_factory=list)
    opd_sections: List[OPDBriefSection] = Field(default_factory=list)
    er_card: Optional[ERGoldenHourCard] = None
    break_glass_invoked: bool = False
    citations: List[Citation] = Field(default_factory=list)
    llm_model: str
    is_mock: bool = False
    degraded: bool = False
    evidence_counts: Dict[str, int] = Field(default_factory=dict)
    retrieval_errors: List[str] = Field(default_factory=list)
    generated_at: datetime


class QueryHistoryItem(BaseModel):
    id: UUID
    patient_id: UUID
    query_text: str
    query_type: str
    specialty: Optional[str]
    answer: str
    latency_ms: Optional[int]
    created_at: datetime

    class Config:
        from_attributes = True


class QueryHistoryResponse(BaseModel):
    items: List[QueryHistoryItem]
    total: int

