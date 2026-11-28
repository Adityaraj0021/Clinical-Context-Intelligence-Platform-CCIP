"""
Audit Service — Pydantic Schemas
"""

from datetime import datetime
from typing import Any, Dict, List, Optional
from uuid import UUID

from pydantic import BaseModel, Field


class LogEventRequest(BaseModel):
    patient_id: Optional[UUID] = Field(None, description="Patient whose data was accessed")
    action: str = Field(..., description="READ | WRITE | DELETE | EXPORT | CONSENT_GRANT | ABDM_SYNC")
    resource_type: str = Field(..., description="Patient | FHIRResource | ClinicalEntity | GraphQuery")
    resource_id: Optional[str] = Field(None, description="Identifier of the accessed resource")
    purpose: str = Field("TREATMENT", description="TREATMENT | RESEARCH | PAYMENT | OPERATIONS")
    details: Dict[str, Any] = Field(default_factory=dict, description="Metadata or query params")


class LogEventResponse(BaseModel):
    event_id: UUID
    status: str = "LOGGED"
    timestamp: datetime


class AuditLogItem(BaseModel):
    id: UUID
    patient_id: Optional[UUID]
    user_id: UUID
    user_role: Optional[str]
    action: str
    resource_type: str
    resource_id: Optional[str]
    purpose: str
    ip_address: Optional[str]
    user_agent: Optional[str]
    details: Dict[str, Any]
    created_at: datetime

    class Config:
        from_attributes = True


class AuditQueryFilter(BaseModel):
    patient_id: Optional[UUID] = None
    user_id: Optional[UUID] = None
    action: Optional[str] = None
    resource_type: Optional[str] = None
    date_from: Optional[datetime] = None
    date_to: Optional[datetime] = None
    limit: int = Field(50, ge=1, le=500)
    offset: int = Field(0, ge=0)


class AuditQueryResponse(BaseModel):
    items: List[AuditLogItem]
    total: int
    limit: int
    offset: int


class ComplianceReportRequest(BaseModel):
    report_type: str = Field("HIPAA_ACCESS", description="HIPAA_ACCESS | GDPR_DISCLOSURE | ABDM_CONSENT")
    date_from: datetime
    date_to: datetime


class ComplianceReportResponse(BaseModel):
    report_id: UUID
    report_type: str
    date_from: datetime
    date_to: datetime
    total_events: int
    summary_data: Dict[str, Any]
    generated_at: datetime


class PatientAccessSummary(BaseModel):
    patient_id: UUID
    total_access_count: int
    distinct_users_count: int
    access_by_role: Dict[str, int]
    last_accessed_at: Optional[datetime]

