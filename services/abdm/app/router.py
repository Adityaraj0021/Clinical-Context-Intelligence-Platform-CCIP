"""
ABDM Integration Service — API Router
"""

from typing import Any, Dict, List, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.service import ABDMService
from app.schemas import (
    GenerateAadhaarOtpRequest,
    GenerateMobileOtpRequest,
    VerifyOtpRequest,
    OtpResponse,
    ABHAProfile,
    LinkABHARequest,
    LinkABHAResponse,
    ConsentRequestCreate,
    ConsentRequestResponse,
    ConsentArtifactView,
    HIUDataRequest,
    HIUDataResponse,
    GatewayCallbackAcknowledgement,
)
from shared.ccip_shared.auth import get_current_user, CurrentUser
from shared.ccip_shared.logging import get_logger

logger = get_logger(__name__)

router = APIRouter(prefix="/api/v1/abdm", tags=["ABDM Integration"])


def _svc(
    db: AsyncSession = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_user),
) -> ABDMService:
    return ABDMService(
        db=db,
        tenant_id=current_user.tenant_id,
        user_id=current_user.user_id,
    )


# ---------------------------------------------------------------------------
# ABHA Management & Verification
# ---------------------------------------------------------------------------

@router.post(
    "/abha/generate-aadhaar-otp",
    response_model=OtpResponse,
    summary="Generate OTP for Aadhaar-based ABHA creation/verification",
)
async def generate_aadhaar_otp(
    req: GenerateAadhaarOtpRequest,
    svc: ABDMService = Depends(_svc),
):
    try:
        res = await svc.generate_aadhaar_otp(req)
        return OtpResponse(**res)
    except Exception as e:
        logger.error(f"Generate Aadhaar OTP failed: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.post(
    "/abha/verify-aadhaar-otp",
    response_model=ABHAProfile,
    summary="Verify Aadhaar OTP to create or retrieve ABHA Profile",
)
async def verify_aadhaar_otp(
    req: VerifyOtpRequest,
    svc: ABDMService = Depends(_svc),
):
    try:
        profile = await svc.verify_aadhaar_otp(req)
        return profile
    except Exception as e:
        logger.error(f"Verify Aadhaar OTP failed: {e}")
        raise HTTPException(status_code=400, detail=f"OTP verification failed: {str(e)}")


@router.post(
    "/abha/link",
    response_model=LinkABHAResponse,
    summary="Link verified ABHA number and address to internal patient record",
)
async def link_abha(
    req: LinkABHARequest,
    svc: ABDMService = Depends(_svc),
):
    try:
        link = await svc.link_abha_to_patient(req)
        return LinkABHAResponse(
            patient_id=link.patient_id,
            abha_number=link.abha_number,
            abha_address=link.abha_address,
            linked_at=link.linked_at,
            status=link.status,
        )
    except Exception as e:
        logger.error(f"Link ABHA failed: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.get(
    "/patients/{patient_id}/abha",
    summary="Get linked ABHA details for a patient",
)
async def get_patient_abha(
    patient_id: UUID,
    svc: ABDMService = Depends(_svc),
):
    link = await svc.get_patient_abha_link(patient_id)
    if not link:
        raise HTTPException(status_code=404, detail="No ABHA linked for this patient")
    return {
        "patient_id": str(link.patient_id),
        "abha_number": link.abha_number,
        "abha_address": link.abha_address,
        "status": link.status,
        "linked_at": link.linked_at.isoformat() if link.linked_at else None,
    }


# ---------------------------------------------------------------------------
# M3 Consent Management
# ---------------------------------------------------------------------------

@router.post(
    "/consent/requests",
    response_model=ConsentRequestResponse,
    summary="Create an M3 consent request to access patient health data",
)
async def create_consent_request(
    req: ConsentRequestCreate,
    svc: ABDMService = Depends(_svc),
):
    try:
        artifact = await svc.create_consent_request(req)
        return ConsentRequestResponse(
            consent_request_id=artifact.consent_request_id,
            status=artifact.status,
            abha_address=artifact.abha_address,
            created_at=artifact.created_at,
        )
    except Exception as e:
        logger.error(f"Consent request creation failed: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.get(
    "/consents",
    response_model=List[ConsentArtifactView],
    summary="List consent artifacts",
)
async def list_consents(
    patient_id: Optional[UUID] = Query(None),
    svc: ABDMService = Depends(_svc),
):
    artifacts = await svc.list_consents(patient_id=patient_id)
    return [
        ConsentArtifactView(
            id=a.id,
            consent_request_id=a.consent_request_id,
            consent_artifact_id=a.consent_artifact_id or "PENDING",
            status=a.status,
            patient_id=a.patient_id,
            abha_address=a.abha_address,
            hi_types=a.hi_types or [],
            created_at=a.created_at,
            expires_at=a.expires_at,
        )
        for a in artifacts
    ]


# ---------------------------------------------------------------------------
# Health Information User (HIU) Data Flow
# ---------------------------------------------------------------------------

@router.post(
    "/hiu/data-request",
    response_model=HIUDataResponse,
    summary="Initiate health data fetch from HIP using granted consent",
)
async def request_hiu_data(
    req: HIUDataRequest,
    svc: ABDMService = Depends(_svc),
):
    try:
        res = await svc.initiate_hiu_data_request(req)
        return HIUDataResponse(
            transaction_id=res["transfer_job_id"],
            status="INITIATED",
            message=res["message"],
        )
    except Exception as e:
        logger.error(f"HIU data request failed: {e}")
        raise HTTPException(status_code=500, detail=str(e))


# ---------------------------------------------------------------------------
# ABDM Gateway Webhook Callbacks (Publicly accessible by Gateway)
# ---------------------------------------------------------------------------

@router.post(
    "/v0.5/consent-requests/on-init",
    response_model=GatewayCallbackAcknowledgement,
    summary="ABDM Gateway callback for consent-request acknowledgment",
    include_in_schema=False,
)
async def gateway_on_init_consent(callback_data: Dict[str, Any]):
    logger.info(f"Received ABDM Gateway on-init callback: {callback_data.get('consentRequest', {})}")
    return GatewayCallbackAcknowledgement()


@router.post(
    "/v0.5/consents/on-fetch",
    response_model=GatewayCallbackAcknowledgement,
    summary="ABDM Gateway callback when patient grants consent",
    include_in_schema=False,
)
async def gateway_on_fetch_consent(
    callback_data: Dict[str, Any],
    db: AsyncSession = Depends(get_db),
):
    logger.info("Received ABDM Gateway on-fetch consent callback")
    return GatewayCallbackAcknowledgement()

