"""
Organization Service — Pydantic Schemas

Request and response models for API endpoints.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, EmailStr, Field


# ============================================================================
# Organization Schemas
# ============================================================================

class OrganizationIdentifierBase(BaseModel):
    system: str = Field(..., examples=["abdm_hfr"])
    value: str = Field(..., examples=["IN3810000001"])
    display: str | None = None


class OrganizationIdentifierCreate(OrganizationIdentifierBase):
    pass


class OrganizationIdentifierResponse(OrganizationIdentifierBase):
    id: UUID
    organization_id: UUID
    is_active: bool
    verified_at: datetime | None
    created_at: datetime
    
    class Config:
        from_attributes = True


class OrganizationBase(BaseModel):
    name: str = Field(..., min_length=1, max_length=255)
    organization_type: str = Field(..., examples=["hospital", "clinic", "diagnostic_center"])
    display_name: str | None = None
    description: str | None = None
    email: EmailStr | None = None
    phone: str | None = None
    website: str | None = None
    address_line1: str | None = None
    address_line2: str | None = None
    city: str | None = None
    state: str | None = None
    postal_code: str | None = None
    country: str = "India"
    coordinates: dict[str, float] | None = None
    operational_hours: dict[str, Any] | None = None
    services_offered: list[str] = Field(default_factory=list)
    specialties: list[str] = Field(default_factory=list)
    bed_capacity: int | None = None
    icu_beds: int | None = None
    emergency_beds: int | None = None
    abdm_facility_id: str | None = None
    is_hip: bool = False
    is_hiu: bool = False


class OrganizationCreate(OrganizationBase):
    tenant_id: UUID | None = None


class OrganizationUpdate(BaseModel):
    name: str | None = None
    display_name: str | None = None
    description: str | None = None
    email: EmailStr | None = None
    phone: str | None = None
    website: str | None = None
    address_line1: str | None = None
    address_line2: str | None = None
    city: str | None = None
    state: str | None = None
    postal_code: str | None = None
    country: str | None = None
    coordinates: dict[str, float] | None = None
    operational_hours: dict[str, Any] | None = None
    services_offered: list[str] | None = None
    specialties: list[str] | None = None
    bed_capacity: int | None = None
    icu_beds: int | None = None
    emergency_beds: int | None = None
    abdm_facility_id: str | None = None
    is_hip: bool | None = None
    is_hiu: bool | None = None
    is_active: bool | None = None


class OrganizationResponse(OrganizationBase):
    id: UUID
    tenant_id: UUID
    is_active: bool
    created_at: datetime
    updated_at: datetime
    identifiers: list[OrganizationIdentifierResponse] = []
    
    class Config:
        from_attributes = True


# ============================================================================
# Department Schemas
# ============================================================================

class DepartmentBase(BaseModel):
    name: str = Field(..., min_length=1, max_length=255)
    department_type: str | None = Field(None, examples=["ward", "outpatient", "icu"])
    code: str | None = None
    description: str | None = None
    head_of_department: str | None = None
    phone: str | None = None
    email: EmailStr | None = None
    location: str | None = None


class DepartmentCreate(DepartmentBase):
    organization_id: UUID


class DepartmentUpdate(BaseModel):
    name: str | None = None
    department_type: str | None = None
    code: str | None = None
    description: str | None = None
    head_of_department: str | None = None
    phone: str | None = None
    email: EmailStr | None = None
    location: str | None = None
    is_active: bool | None = None


class DepartmentResponse(DepartmentBase):
    id: UUID
    organization_id: UUID
    is_active: bool
    created_at: datetime
    updated_at: datetime
    
    class Config:
        from_attributes = True


# ============================================================================
# Staff Member Schemas
# ============================================================================

class StaffMemberBase(BaseModel):
    role: str = Field(..., examples=["physician", "nurse", "admin"])
    specialization: str | None = None
    designation: str | None = None
    license_number: str | None = None
    joined_at: datetime | None = None


class StaffMemberCreate(StaffMemberBase):
    organization_id: UUID
    department_id: UUID | None = None
    user_id: UUID


class StaffMemberUpdate(BaseModel):
    department_id: UUID | None = None
    role: str | None = None
    specialization: str | None = None
    designation: str | None = None
    license_number: str | None = None
    is_active: bool | None = None
    left_at: datetime | None = None


class StaffMemberResponse(StaffMemberBase):
    id: UUID
    organization_id: UUID
    department_id: UUID | None
    user_id: UUID
    is_active: bool
    left_at: datetime | None
    created_at: datetime
    updated_at: datetime
    
    class Config:
        from_attributes = True


# ============================================================================
# List Responses
# ============================================================================

class OrganizationListResponse(BaseModel):
    organizations: list[OrganizationResponse]
    total: int
    page: int
    page_size: int


class DepartmentListResponse(BaseModel):
    departments: list[DepartmentResponse]
    total: int


class StaffMemberListResponse(BaseModel):
    staff_members: list[StaffMemberResponse]
    total: int
