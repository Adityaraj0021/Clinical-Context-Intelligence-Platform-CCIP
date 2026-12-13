"""
Patient Service — Pydantic Schemas
"""

from __future__ import annotations

import uuid
from datetime import datetime, date
from typing import Any

from pydantic import BaseModel, Field


class PatientProfileCreate(BaseModel):
    first_name: str = Field(..., min_length=1, max_length=100)
    last_name: str | None = Field(None, max_length=100)
    date_of_birth: date | None = None
    gender: str | None = Field(None, max_length=20)
    blood_group: str | None = Field(None, max_length=10)
    contact_phone: str | None = Field(None, max_length=20)
    contact_email: str | None = None
    abha_number: str | None = Field(None, max_length=50)
    abha_address: str | None = Field(None, max_length=255)
    address: dict[str, Any] | None = None
    emergency_contacts: list[dict[str, Any]] = Field(default_factory=list)
    insurance: dict[str, Any] | None = None


class PatientProfileUpdate(BaseModel):
    first_name: str | None = None
    last_name: str | None = None
    date_of_birth: date | None = None
    gender: str | None = None
    blood_group: str | None = None
    contact_phone: str | None = None
    contact_email: str | None = None
    address: dict[str, Any] | None = None
    emergency_contacts: list[dict[str, Any]] | None = None
    insurance: dict[str, Any] | None = None


class PatientProfileResponse(BaseModel):
    id: uuid.UUID
    user_id: uuid.UUID
    tenant_id: uuid.UUID
    abha_number: str | None
    abha_address: str | None
    first_name: str
    last_name: str | None
    date_of_birth: date | None
    gender: str | None
    blood_group: str | None
    contact_phone: str | None
    contact_email: str | None
    address: dict[str, Any] | None
    emergency_contacts: list[dict[str, Any]]
    insurance: dict[str, Any] | None = None
    identity_status: str = "self_reported"
    created_at: datetime
    updated_at: datetime


class ABHALinkRequest(BaseModel):
    abha_number: str = Field(..., min_length=14, max_length=50)
    abha_address: str | None = None


class ConsentCreateRequest(BaseModel):
    granted_to_user_id: uuid.UUID | None = None
    granted_to_org_id: uuid.UUID | None = None
    consent_type: str = Field(..., pattern="^(data_access|data_share|abdm_hip|abdm_hiu|caregiver)$")
    purpose: str | None = None
    hi_types: list[str] = Field(default_factory=list)
    excluded_categories: list[str] = Field(default_factory=list)
    caregiver_permissions: dict[str, Any] = Field(default_factory=dict)
    date_range_from: datetime | None = None
    date_range_to: datetime | None = None
    expiry_at: datetime | None = None


class ConsentResponse(BaseModel):
    id: uuid.UUID
    patient_id: uuid.UUID
    granted_to_user_id: uuid.UUID | None
    granted_to_org_id: uuid.UUID | None
    consent_type: str
    purpose: str | None
    hi_types: list[str] = Field(default_factory=list)
    excluded_categories: list[str] = Field(default_factory=list)
    caregiver_permissions: dict[str, Any] = Field(default_factory=dict)
    date_range_from: datetime | None = None
    date_range_to: datetime | None = None
    status: str
    expiry_at: datetime | None
    granted_at: datetime | None
    created_at: datetime


class ConsentUpdateRequest(BaseModel):
    status: str = Field(..., pattern="^(granted|denied|revoked)$")


class CaregiverDelegationRequest(BaseModel):
    caregiver_user_id: uuid.UUID
    relationship: str = Field("family_caregiver", max_length=50)
    expires_in_days: int = Field(30, ge=1, le=365)
    excluded_categories: list[str] = Field(default_factory=list)
    can_view_schedules: bool = True
    can_receive_reminders: bool = True
    can_view_consents: bool = True
