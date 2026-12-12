"""
FHIR Service — FastAPI Router

API endpoints for FHIR bundle ingestion and resource retrieval.
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from sqlalchemy.ext.asyncio import AsyncSession

from shared.ccip_shared.auth import authorize_patient_access, get_current_user, require_role
from shared.ccip_shared.schemas import StandardResponse, UserContext, UserRole

from app.database import get_db
from app.schemas import (
    FHIRBundleUploadRequest,
    BundleListResponse,
    ResourceListResponse,
    FHIRValidationRequest,
)
from app.service import FHIRService

router = APIRouter(prefix="/api/v1/fhir", tags=["FHIR"])


# ============================================================================
# Bundle Endpoints
# ============================================================================

@router.post("/bundles", response_model=StandardResponse)
async def upload_bundle(
    data: FHIRBundleUploadRequest,
    user: UserContext = Depends(require_role(UserRole.HOSPITAL_ADMIN, UserRole.PHYSICIAN)),
    db: AsyncSession = Depends(get_db),
):
    """Upload and ingest a FHIR R4 bundle."""
    service = FHIRService(db)
    result = await service.ingest_bundle(
        tenant_id=user.tenant_id,
        bundle_data=data.bundle,
        organization_id=data.organization_id,
        source_system=data.source_system,
        user_id=user.user_id,
    )
    return StandardResponse(
        message="Bundle ingested successfully",
        data=result.model_dump(mode="json")
    )


@router.post("/documents/upload", response_model=StandardResponse)
async def upload_document(
    file: UploadFile = File(...),
    patient_id: uuid.UUID | None = Form(None),
    confirm_unverified: bool = Form(False),
    source_system: str | None = Form(None),
    user: UserContext = Depends(require_role(UserRole.PATIENT, UserRole.PHYSICIAN, UserRole.HOSPITAL_ADMIN)),
    db: AsyncSession = Depends(get_db),
):
    """Upload and verify any supported healthcare document (PDF, image, HL7, XML, FHIR JSON, CSV, DOCX, TXT, DICOM)."""
    max_upload_bytes = 20 * 1024 * 1024  # 20 MB
    file_bytes = await file.read(max_upload_bytes + 1)
    if len(file_bytes) > max_upload_bytes:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail="Uploaded file exceeds the 20 MB size limit",
        )
    service = FHIRService(db)
    result = await service.ingest_document(
        user=user,
        filename=file.filename or "document",
        content_type=file.content_type,
        file_bytes=file_bytes,
        patient_id=patient_id,
        confirm_unverified=confirm_unverified,
        source_system=source_system,
    )
    return StandardResponse(
        message="Document verified and ingested successfully",
        data=result,
    )


@router.post("/documents/{bundle_id}/verify", response_model=StandardResponse)
async def verify_uploaded_document(
    bundle_id: uuid.UUID,
    user: UserContext = Depends(require_role(UserRole.PHYSICIAN, UserRole.HOSPITAL_ADMIN)),
    db: AsyncSession = Depends(get_db),
):
    """Mark a patient-uploaded clinical document as clinician-verified."""
    service = FHIRService(db)
    result = await service.mark_document_clinician_verified(
        tenant_id=user.tenant_id,
        bundle_id=bundle_id,
        verifier_id=user.user_id,
    )
    return StandardResponse(message="Document marked clinician-verified", data=result)


@router.get("/bundles", response_model=StandardResponse)
async def list_bundles(
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=100),
    user: UserContext = Depends(require_role(UserRole.PHYSICIAN, UserRole.HOSPITAL_ADMIN, UserRole.ADMIN)),
    db: AsyncSession = Depends(get_db),
):
    """List all ingested bundles."""
    service = FHIRService(db)
    bundles, total = await service.list_bundles(user.tenant_id, skip, limit)
    response = BundleListResponse(
        bundles=bundles,
        total=total,
        page=skip // limit + 1,
        page_size=limit,
    )
    return StandardResponse(data=response.model_dump(mode="json"))


@router.get("/bundles/{bundle_id}", response_model=StandardResponse)
async def get_bundle(
    bundle_id: uuid.UUID,
    user: UserContext = Depends(require_role(UserRole.PHYSICIAN, UserRole.HOSPITAL_ADMIN, UserRole.ADMIN)),
    db: AsyncSession = Depends(get_db),
):
    """Get bundle metadata by ID."""
    service = FHIRService(db)
    result = await service.get_bundle(bundle_id, tenant_id=user.tenant_id)
    return StandardResponse(data=result.model_dump(mode="json"))


# ============================================================================
# Resource Endpoints
# ============================================================================

@router.get("/resources/{resource_type}", response_model=StandardResponse)
async def list_resources_by_type(
    resource_type: str,
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=100),
    user: UserContext = Depends(require_role(UserRole.PHYSICIAN, UserRole.HOSPITAL_ADMIN, UserRole.ADMIN)),
    db: AsyncSession = Depends(get_db),
):
    """List resources of a specific type (e.g., Condition, Observation)."""
    service = FHIRService(db)
    resources, total = await service.list_resources_by_type(
        user.tenant_id, resource_type, skip, limit
    )
    response = ResourceListResponse(
        resources=resources,
        total=total,
        page=skip // limit + 1,
        page_size=limit,
    )
    return StandardResponse(data=response.model_dump(mode="json"))


@router.get("/resources/{resource_type}/{fhir_id}", response_model=StandardResponse)
async def get_resource_by_fhir_id(
    resource_type: str,
    fhir_id: str,
    user: UserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Get a specific FHIR resource by its FHIR ID."""
    # TODO: Implement lookup by (resource_type, fhir_id)
    return StandardResponse(
        message="Resource retrieval by FHIR ID not yet implemented",
        data=None
    )


@router.get("/patients/{patient_id}/resources", response_model=StandardResponse)
async def list_patient_resources(
    patient_id: uuid.UUID,
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=500),
    resource_type: str | None = Query(None, description="Optional filter by FHIR resource type"),
    user: UserContext = Depends(require_role(UserRole.PHYSICIAN, UserRole.HOSPITAL_ADMIN, UserRole.ADMIN, UserRole.PATIENT)),
    db: AsyncSession = Depends(get_db),
):
    """List all FHIR resources for a specific patient."""
    await authorize_patient_access(db, user, patient_id)
    service = FHIRService(db)
    resources, total = await service.list_resources_by_patient(
        user.tenant_id, patient_id, skip, limit, resource_type=resource_type
    )
    response = ResourceListResponse(
        resources=resources,
        total=total,
        page=skip // limit + 1,
        page_size=limit,
    )
    return StandardResponse(data=response.model_dump(mode="json"))


# ============================================================================
# Validation Endpoint
# ============================================================================

@router.post("/validate", response_model=StandardResponse)
async def validate_resource(
    data: FHIRValidationRequest,
    user: UserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Validate a FHIR resource without storing it."""
    service = FHIRService(db)
    result = await service.validate_resource(data.resource)
    return StandardResponse(data=result.model_dump(mode="json"))


# ============================================================================
# Statistics Endpoint
# ============================================================================

@router.get("/statistics", response_model=StandardResponse)
async def get_statistics(
    user: UserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Get statistics about ingested FHIR data."""
    service = FHIRService(db)
    result = await service.get_statistics(user.tenant_id)
    return StandardResponse(data=result.model_dump(mode="json"))
