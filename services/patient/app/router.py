"""
Patient Service — FastAPI Router
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from shared.ccip_shared.audit_client import emit_audit_event
from shared.ccip_shared.auth import authorize_patient_access, get_current_user, require_role
from shared.ccip_shared.schemas import StandardResponse, UserContext, UserRole

from app.database import get_db
from app.schemas import (
    CaregiverDelegationRequest,
    PatientProfileCreate,
    PatientProfileUpdate,
    ABHALinkRequest,
    ConsentCreateRequest,
    ConsentUpdateRequest,
)
from app.service import PatientService

router = APIRouter(prefix="/api/v1/patients", tags=["Patients"])


@router.post("/profile", response_model=StandardResponse)
async def create_profile(
    data: PatientProfileCreate,
    user: UserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Create patient profile for the current user."""
    service = PatientService(db)
    result = await service.create_profile(user.user_id, user.tenant_id, data)
    return StandardResponse(message="Profile created", data=result.model_dump(mode="json"))


@router.get("/profile", response_model=StandardResponse)
async def get_profile(
    user: UserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Get current user's patient profile."""
    service = PatientService(db)
    result = await service.get_profile(user.user_id, tenant_id=user.tenant_id)
    return StandardResponse(data=result.model_dump(mode="json"))


@router.put("/profile", response_model=StandardResponse)
async def update_profile(
    data: PatientProfileUpdate,
    user: UserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Update current user's patient profile."""
    service = PatientService(db)
    result = await service.update_profile(user.user_id, data, tenant_id=user.tenant_id)
    return StandardResponse(message="Profile updated", data=result.model_dump(mode="json"))


@router.post("/abha/link", response_model=StandardResponse)
async def link_abha(
    data: ABHALinkRequest,
    user: UserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Link an ABHA number to the patient profile."""
    service = PatientService(db)
    result = await service.link_abha(user.user_id, data, tenant_id=user.tenant_id)
    return StandardResponse(message="ABHA linked", data=result.model_dump(mode="json"))


@router.get("/consents", response_model=StandardResponse)
async def list_consents(
    user: UserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """List all consents for the current patient."""
    service = PatientService(db)
    result = await service.list_consents(user.user_id)
    return StandardResponse(data=[c.model_dump(mode="json") for c in result])


@router.post("/consents", response_model=StandardResponse)
async def create_consent(
    data: ConsentCreateRequest,
    user: UserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Create a new data-sharing consent."""
    service = PatientService(db)
    result = await service.create_consent(user.user_id, user.tenant_id, data)
    return StandardResponse(message="Consent created", data=result.model_dump(mode="json"))


@router.put("/consents/{consent_id}", response_model=StandardResponse)
async def update_consent(
    consent_id: uuid.UUID,
    data: ConsentUpdateRequest,
    user: UserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Grant, deny, or revoke a consent."""
    service = PatientService(db)
    result = await service.update_consent_status(consent_id, user.user_id, data.status)
    return StandardResponse(message=f"Consent {data.status}", data=result.model_dump(mode="json"))


@router.post("/caregivers", response_model=StandardResponse)
async def create_caregiver_delegation(
    data: CaregiverDelegationRequest,
    user: UserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Grant expiring caregiver proxy access to an authorized family member."""
    service = PatientService(db)
    result = await service.create_caregiver_delegation(user.user_id, user.tenant_id, data)
    await emit_audit_event(
        service_name="patient-service",
        action="GRANT_CAREGIVER_DELEGATION",
        resource_type="Consent",
        tenant_id=user.tenant_id,
        user_id=user.user_id,
        user_role=user.role.value,
        patient_id=result.patient_id,
        resource_id=str(result.id),
        details={"caregiver_user_id": str(data.caregiver_user_id), "relationship": data.relationship},
    )
    return StandardResponse(message="Caregiver delegation granted", data=result.model_dump(mode="json"))


@router.get("/caregivers", response_model=StandardResponse)
async def list_caregiver_delegations(
    user: UserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """List caregiver proxy delegations granted by the current patient."""
    service = PatientService(db)
    results = await service.list_caregiver_delegations(user.user_id, user.tenant_id)
    return StandardResponse(data=[c.model_dump(mode="json") for c in results])


@router.get("/caregivers/delegated-to-me", response_model=StandardResponse)
async def list_delegated_dependents(
    user: UserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """List dependent patients who have actively delegated caregiver access to the current user."""
    service = PatientService(db)
    dependents = await service.list_delegated_dependents(user.user_id, user.tenant_id)
    return StandardResponse(data=dependents)


@router.delete("/caregivers/{consent_id}", response_model=StandardResponse)
async def revoke_caregiver_delegation(
    consent_id: uuid.UUID,
    user: UserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Revoke a caregiver proxy delegation."""
    service = PatientService(db)
    result = await service.update_consent_status(consent_id, user.user_id, "revoked")
    await emit_audit_event(
        service_name="patient-service",
        action="REVOKE_CAREGIVER_DELEGATION",
        resource_type="Consent",
        tenant_id=user.tenant_id,
        user_id=user.user_id,
        user_role=user.role.value,
        patient_id=result.patient_id,
        resource_id=str(result.id),
    )
    return StandardResponse(message="Caregiver delegation revoked", data=result.model_dump(mode="json"))


@router.get("", response_model=StandardResponse)
async def list_patients(
    q: str | None = Query(None),
    limit: int = Query(20, ge=1, le=100),
    user: UserContext = Depends(require_role(UserRole.PHYSICIAN, UserRole.HOSPITAL_ADMIN, UserRole.ADMIN)),
    db: AsyncSession = Depends(get_db),
):
    """Search or list patient profiles within the tenant (physicians see consented patients)."""
    service = PatientService(db)
    consented_user = user.user_id if user.role == UserRole.PHYSICIAN else None
    results = await service.list_patients(
        tenant_id=user.tenant_id,
        query=q,
        limit=limit,
        consented_to_user_id=consented_user,
    )
    return StandardResponse(data=[p.model_dump(mode="json") for p in results])


@router.post("/{patient_id}/verify-identity", response_model=StandardResponse)
async def verify_patient_identity(
    patient_id: uuid.UUID,
    user: UserContext = Depends(require_role(UserRole.HOSPITAL_ADMIN, UserRole.PHYSICIAN, UserRole.ADMIN)),
    db: AsyncSession = Depends(get_db),
):
    """Verify and lock a patient's identity (staff-verified)."""
    service = PatientService(db)
    result = await service.verify_patient_identity(patient_id, user.tenant_id, user.user_id)
    return StandardResponse(message="Patient identity verified", data=result.model_dump(mode="json"))


@router.post("/{patient_id}/verify-insurance", response_model=StandardResponse)
async def verify_patient_insurance(
    patient_id: uuid.UUID,
    user: UserContext = Depends(require_role(UserRole.HOSPITAL_ADMIN, UserRole.ADMIN)),
    db: AsyncSession = Depends(get_db),
):
    """Mark a patient's insurance coverage as staff-verified."""
    service = PatientService(db)
    result = await service.verify_patient_insurance(patient_id, user.tenant_id, user.user_id)
    return StandardResponse(message="Patient insurance verified", data=result.model_dump(mode="json"))


@router.get("/{patient_id}", response_model=StandardResponse)
async def get_patient_by_id(
    patient_id: uuid.UUID,
    user: UserContext = Depends(require_role(UserRole.PHYSICIAN, UserRole.ADMIN, UserRole.PATIENT)),
    db: AsyncSession = Depends(get_db),
):
    """Get a patient profile by ID (physician/admin or authorized caregiver proxy)."""
    await authorize_patient_access(db, user, patient_id)
    service = PatientService(db)
    result = await service.get_profile_by_id(patient_id, tenant_id=user.tenant_id)
    return StandardResponse(data=result.model_dump(mode="json"))
