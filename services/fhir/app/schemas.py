"""
FHIR Service — Pydantic Schemas

Request and response models for FHIR operations.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, Field


# ============================================================================
# FHIR Bundle Schemas
# ============================================================================

class FHIRBundleUploadRequest(BaseModel):
    """Request to upload a FHIR bundle."""
    bundle: dict[str, Any] = Field(..., description="FHIR Bundle (R4) JSON")
    organization_id: UUID | None = Field(None, description="Source organization ID")
    source_system: str | None = Field(None, description="Source system identifier")


class FHIRBundleResponse(BaseModel):
    """FHIR bundle metadata response."""
    id: UUID
    tenant_id: UUID
    organization_id: UUID | None
    bundle_type: str | None
    bundle_identifier: str | None
    resource_count: int
    status: str
    error_message: str | None
    source_system: str | None
    ingested_at: datetime
    processed_at: datetime | None
    created_at: datetime
    
    class Config:
        from_attributes = True


class BundleListResponse(BaseModel):
    """List of FHIR bundles with pagination."""
    bundles: list[FHIRBundleResponse]
    total: int
    page: int
    page_size: int


# ============================================================================
# FHIR Resource Schemas
# ============================================================================

class FHIRResourceResponse(BaseModel):
    """Individual FHIR resource response."""
    id: UUID
    tenant_id: UUID
    bundle_id: UUID | None
    resource_type: str
    fhir_id: str
    fhir_version: str
    resource_data: dict[str, Any]
    patient_id: UUID | None
    organization_id: UUID | None
    source_system: str | None
    source_organization_name: str | None
    status: str
    ingested_at: datetime
    created_at: datetime
    
    class Config:
        from_attributes = True


class ResourceListResponse(BaseModel):
    """List of FHIR resources with pagination."""
    resources: list[FHIRResourceResponse]
    total: int
    page: int
    page_size: int


class ResourceByTypeResponse(BaseModel):
    """Resources grouped by type."""
    resource_type: str
    count: int
    resources: list[FHIRResourceResponse]


# ============================================================================
# Query Schemas
# ============================================================================

class ResourceQueryRequest(BaseModel):
    """Query parameters for FHIR resources."""
    resource_type: str | None = None
    patient_id: UUID | None = None
    organization_id: UUID | None = None
    date_from: datetime | None = None
    date_to: datetime | None = None
    limit: int = Field(50, ge=1, le=1000)


# ============================================================================
# Validation Schemas
# ============================================================================

class FHIRValidationRequest(BaseModel):
    """Request to validate a FHIR resource."""
    resource: dict[str, Any] = Field(..., description="FHIR resource JSON")


class FHIRValidationResponse(BaseModel):
    """Validation result."""
    valid: bool
    resource_type: str | None
    errors: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


# ============================================================================
# Statistics Schemas
# ============================================================================

class FHIRStatisticsResponse(BaseModel):
    """Statistics about ingested FHIR data."""
    total_bundles: int
    total_resources: int
    resources_by_type: dict[str, int]
    patients_count: int
    organizations_count: int
    date_range: dict[str, datetime | None]
