"""
ABDM Integration Service — Pydantic Schemas
"""

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from uuid import UUID

from pydantic import BaseModel, Field


# ---------------------------------------------------------------------------
# ABHA Management
# ---------------------------------------------------------------------------

class GenerateAadhaarOtpRequest(BaseModel):
    aadhaar_number: str = Field(..., min_length=12, max_length=12, pattern=r"^\d{12}$", description="12-digit Aadhaar number")


class GenerateMobileOtpRequest(BaseModel):
    mobile_number: str = Field(..., min_length=10, max_length=10, pattern=r"^\d{10}$", description="10-digit Mobile number")


class OtpResponse(BaseModel):
    transaction_id: str
    message: str
    expires_in_seconds: int = 600


class VerifyOtpRequest(BaseModel):
    transaction_id: str
    otp: str = Field(..., min_length=6, max_length=6)


class ABHAProfile(BaseModel):
    abha_number: str
    abha_address: str
    name: str
    gender: str
    date_of_birth: str
    mobile: str
    address: Optional[str] = None
    token: Optional[str] = None


class LinkABHARequest(BaseModel):
    patient_id: UUID
    abha_number: str
    abha_address: str


class LinkABHAResponse(BaseModel):
    patient_id: UUID
    abha_number: str
    abha_address: str
    linked_at: datetime
    status: str = "linked"


# ---------------------------------------------------------------------------
# Consent Artifacts (M3)
# ---------------------------------------------------------------------------

class PurposeInfo(BaseModel):
    code: str = "CAREMGT"
    text: str = "Care Management"


class DateRange(BaseModel):
    from_date: datetime = Field(..., alias="from")
    to_date: datetime = Field(..., alias="to")

    class Config:
        populate_by_name = True


class ConsentRequestCreate(BaseModel):
    patient_id: UUID
    abha_address: str
    purpose: PurposeInfo = Field(default_factory=PurposeInfo)
    hi_types: List[str] = Field(
        default=["DiagnosticReport", "Prescription", "DischargeSummary", "OPConsultation"],
        description="Health Information Types requested"
    )
    date_range: DateRange
    data_erase_at: datetime


class ConsentRequestResponse(BaseModel):
    consent_request_id: UUID
    status: str = "REQUESTED"
    abha_address: str
    created_at: datetime
    message: str = "Consent request dispatched to ABDM Gateway"


class ConsentArtifactView(BaseModel):
    id: UUID
    consent_request_id: UUID
    consent_artifact_id: str
    status: str
    patient_id: UUID
    abha_address: str
    hi_types: List[str]
    created_at: datetime
    expires_at: datetime

    class Config:
        from_attributes = True


# ---------------------------------------------------------------------------
# Health Information User (HIU) Data Flow
# ---------------------------------------------------------------------------

class HIUDataRequest(BaseModel):
    consent_artifact_id: str
    date_range: Optional[DateRange] = None


class HIUDataResponse(BaseModel):
    transaction_id: str
    status: str = "INITIATED"
    message: str = "Data transfer request sent to HIP via ABDM Gateway"


class EncryptedDataPayload(BaseModel):
    encrypted_data: str
    key_material: Dict[str, Any]
    signature: Optional[str] = None


# ---------------------------------------------------------------------------
# Gateway Callbacks / Webhooks
# ---------------------------------------------------------------------------

class GatewaySessionResponse(BaseModel):
    access_token: str
    expires_in: int
    token_type: str = "Bearer"


class GatewayCallbackAcknowledgement(BaseModel):
    status: str = "ACK"
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

