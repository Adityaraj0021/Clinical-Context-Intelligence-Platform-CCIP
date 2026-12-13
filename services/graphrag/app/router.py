"""
GraphRAG Service — API Router
"""

from typing import List, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.service import GraphRAGService
from app.schemas import (
    ClinicalQueryRequest,
    ClinicalQueryResponse,
    SummarizeRequest,
    SummarizeResponse,
    QueryHistoryItem,
    QueryHistoryResponse,
)
from app.vernacular_explainer import (
    VernacularExplainRequest,
    VernacularExplainResponse,
    build_vernacular_explanation,
)
from shared.ccip_shared.auth import (
    authorize_patient_access,
    extract_break_glass_reason,
    get_current_user,
    require_role,
    CurrentUser,
    UserRole,
)
from shared.ccip_shared.logging import get_logger

logger = get_logger(__name__)

router = APIRouter(prefix="/api/v1/graphrag", tags=["GraphRAG / Clinical Synthesis"])


def _extract_token(request: Request) -> str:
    auth_header = request.headers.get("Authorization", "")
    if auth_header.startswith("Bearer "):
        return auth_header[7:]
    return ""


def _identity_headers(user: CurrentUser, break_glass_reason: Optional[str] = None) -> dict[str, str]:
    hdrs = {
        "X-User-Id": str(user.user_id),
        "X-Tenant-Id": str(user.tenant_id),
        "X-User-Role": user.role.value,
        "X-User-Email": user.email or "",
    }
    if break_glass_reason and break_glass_reason.strip():
        hdrs["X-Break-Glass-Reason"] = break_glass_reason.strip()[:200]
    return hdrs


def _svc(
    db: AsyncSession = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_user),
) -> GraphRAGService:
    return GraphRAGService(
        db=db,
        tenant_id=current_user.tenant_id,
        user_id=current_user.user_id,
    )


# ---------------------------------------------------------------------------
# Clinical Question Answering
# ---------------------------------------------------------------------------

@router.post(
    "/query",
    response_model=ClinicalQueryResponse,
    summary="Ask a clinical question about a patient using GraphRAG",
)
async def query_patient(
    query_req: ClinicalQueryRequest,
    request: Request,
    current_user: CurrentUser = Depends(
        require_role(UserRole.PHYSICIAN, UserRole.HOSPITAL_ADMIN, UserRole.ADMIN, UserRole.PATIENT)
    ),
    db: AsyncSession = Depends(get_db),
    svc: GraphRAGService = Depends(_svc),
):
    """
    Executes a multi-hop GraphRAG query:
    1. Fetches patient subgraph & timelines from Knowledge Graph Service
    2. Runs semantic similarity search on patient vectors from Vector Service
    3. Retrieves clinical data quality issues and conflicts from Clinical Service
    4. Generates an evidence-backed synthesis with citations and uncertainty reporting
    """
    bg_reason = query_req.break_glass_reason or extract_break_glass_reason(request)
    await authorize_patient_access(db, current_user, query_req.patient_id, break_glass_reason=bg_reason)
    auth_token = _extract_token(request)
    try:
        response = await svc.answer_query(
            query_req,
            auth_token=auth_token,
            identity_headers=_identity_headers(current_user, bg_reason),
        )
        return response
    except Exception as e:
        logger.error(f"GraphRAG query failed: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Clinical synthesis failed: {str(e)}",
        )
    finally:
        await svc.close()


# ---------------------------------------------------------------------------
# Zero-Hallucination Vernacular Prescription & Discharge Explainer
# ---------------------------------------------------------------------------

@router.post(
    "/explain/vernacular",
    response_model=VernacularExplainResponse,
    summary="Generate verified plain-language medication schedule in Indian languages",
)
async def explain_vernacular(
    req: VernacularExplainRequest,
    request: Request,
    current_user: CurrentUser = Depends(
        require_role(UserRole.PHYSICIAN, UserRole.HOSPITAL_ADMIN, UserRole.ADMIN, UserRole.PATIENT)
    ),
    db: AsyncSession = Depends(get_db),
    svc: GraphRAGService = Depends(_svc),
):
    """
    Generate a zero-hallucination vernacular schedule strictly from verified clinical entities.
    Unverified drafts are explicitly withheld rather than guessed.
    """
    await authorize_patient_access(db, current_user, req.patient_id)
    auth_token = _extract_token(request)
    headers = _identity_headers(current_user)
    if auth_token:
        headers["Authorization"] = f"Bearer {auth_token}"

    verified_entities: list[dict] = []
    unverified_drafts: list[dict] = []
    try:
        from app.config import settings as gr_settings
        c_resp = await svc.http_client.get(
            f"{gr_settings.CLINICAL_SERVICE_URL}/api/v1/clinical/entities",
            headers=headers,
            params={"patient_id": str(req.patient_id), "limit": 100},
        )
        if c_resp.status_code == 200:
            verified_entities = c_resp.json().get("data") or []
    except Exception as exc:
        logger.debug("Clinical entity fetch for vernacular explainer skipped: %s", exc)

    try:
        from app.config import settings as gr_settings
        f_resp = await svc.http_client.get(
            f"{gr_settings.FHIR_SERVICE_URL}/api/v1/fhir/documents/review-queue",
            headers=headers,
            params={"patient_id": str(req.patient_id)},
        )
        if f_resp.status_code == 200:
            unverified_drafts = (f_resp.json().get("data") or {}).get("items", [])
    except Exception as exc:
        logger.debug("FHIR review queue check for vernacular explainer skipped: %s", exc)
    finally:
        await svc.close()

    return build_vernacular_explanation(
        patient_id=req.patient_id,
        language=req.language,
        verified_entities=verified_entities,
        unverified_drafts=unverified_drafts,
    )


# ---------------------------------------------------------------------------
# Patient Clinical Summarization
# ---------------------------------------------------------------------------

@router.post(
    "/summarize",
    response_model=SummarizeResponse,
    summary="Generate specialty-specific patient clinical summary",
)
async def summarize_patient(
    sum_req: SummarizeRequest,
    request: Request,
    current_user: CurrentUser = Depends(
        require_role(UserRole.PHYSICIAN, UserRole.HOSPITAL_ADMIN, UserRole.ADMIN, UserRole.PATIENT)
    ),
    db: AsyncSession = Depends(get_db),
    svc: GraphRAGService = Depends(_svc),
):
    """
    Synthesizes longitudinal patient records across multiple hospitals,
    tailored to the requested clinical specialty (e.g. cardiology, oncology, general).
    """
    bg_reason = sum_req.break_glass_reason or extract_break_glass_reason(request)
    decision = await authorize_patient_access(
        db,
        current_user,
        sum_req.patient_id,
        break_glass_reason=bg_reason,
    )
    auth_token = _extract_token(request)
    try:
        response = await svc.summarize_patient(
            sum_req,
            auth_token=auth_token,
            identity_headers=_identity_headers(current_user, bg_reason),
            break_glass_invoked=bool(getattr(decision, "break_glass", False)),
            break_glass_reason=bg_reason,
        )
        return response
    except Exception as e:
        logger.error(f"Patient summarization failed: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Summarization failed: {str(e)}",
        )
    finally:
        await svc.close()


# ---------------------------------------------------------------------------
# Zero-Hallucination Vernacular Prescription & Discharge Explainer
# ---------------------------------------------------------------------------

@router.post(
    "/explain/vernacular",
    response_model=VernacularExplainResponse,
    summary="Generate verified plain-language medication schedule in Indian languages",
)
async def explain_vernacular(
    req: VernacularExplainRequest,
    request: Request,
    current_user: CurrentUser = Depends(
        require_role(UserRole.PHYSICIAN, UserRole.HOSPITAL_ADMIN, UserRole.ADMIN, UserRole.PATIENT)
    ),
    db: AsyncSession = Depends(get_db),
    svc: GraphRAGService = Depends(_svc),
):
    """
    Generate a zero-hallucination vernacular schedule strictly from verified clinical entities.
    Unverified drafts are explicitly withheld rather than guessed.
    """
    await authorize_patient_access(db, current_user, req.patient_id)
    auth_token = _extract_token(request)
    headers = _identity_headers(current_user)
    if auth_token:
        headers["Authorization"] = f"Bearer {auth_token}"

    verified_entities: list[dict] = []
    unverified_drafts: list[dict] = []
    try:
        from app.config import settings as gr_settings
        c_resp = await svc.http_client.get(
            f"{gr_settings.CLINICAL_SERVICE_URL}/api/v1/clinical/entities",
            headers=headers,
            params={"patient_id": str(req.patient_id), "limit": 100},
        )
        if c_resp.status_code == 200:
            verified_entities = c_resp.json().get("data") or []
    except Exception as exc:
        logger.debug("Clinical entity fetch for vernacular explainer skipped: %s", exc)

    try:
        from app.config import settings as gr_settings
        f_resp = await svc.http_client.get(
            f"{gr_settings.FHIR_SERVICE_URL}/api/v1/fhir/documents/review-queue",
            headers=headers,
            params={"patient_id": str(req.patient_id)},
        )
        if f_resp.status_code == 200:
            unverified_drafts = (f_resp.json().get("data") or {}).get("items", [])
    except Exception as exc:
        logger.debug("FHIR review queue check for vernacular explainer skipped: %s", exc)
    finally:
        await svc.close()

    return build_vernacular_explanation(
        patient_id=req.patient_id,
        language=req.language,
        verified_entities=verified_entities,
        unverified_drafts=unverified_drafts,
    )


# ---------------------------------------------------------------------------
# Query History
# ---------------------------------------------------------------------------

@router.get(
    "/patients/{patient_id}/history",
    response_model=QueryHistoryResponse,
    summary="Get patient GraphRAG query history",
)
async def get_patient_query_history(
    patient_id: UUID,
    limit: int = Query(20, ge=1, le=100),
    current_user: CurrentUser = Depends(
        require_role(UserRole.PHYSICIAN, UserRole.HOSPITAL_ADMIN, UserRole.ADMIN, UserRole.PATIENT)
    ),
    db: AsyncSession = Depends(get_db),
    svc: GraphRAGService = Depends(_svc),
):
    """
    Returns audit trail of past GraphRAG queries, synthesized answers, and latencies.
    """
    await authorize_patient_access(db, current_user, patient_id)
    try:
        records = await svc.get_history(patient_id=patient_id, limit=limit)
        items = [QueryHistoryItem.from_orm(r) for r in records]
        return QueryHistoryResponse(items=items, total=len(items))
    finally:
        await svc.close()


# ---------------------------------------------------------------------------
# Zero-Hallucination Vernacular Prescription & Discharge Explainer
# ---------------------------------------------------------------------------

@router.post(
    "/explain/vernacular",
    response_model=VernacularExplainResponse,
    summary="Generate verified plain-language medication schedule in Indian languages",
)
async def explain_vernacular(
    req: VernacularExplainRequest,
    request: Request,
    current_user: CurrentUser = Depends(
        require_role(UserRole.PHYSICIAN, UserRole.HOSPITAL_ADMIN, UserRole.ADMIN, UserRole.PATIENT)
    ),
    db: AsyncSession = Depends(get_db),
    svc: GraphRAGService = Depends(_svc),
):
    """
    Generate a zero-hallucination vernacular schedule strictly from verified clinical entities.
    Unverified drafts are explicitly withheld rather than guessed.
    """
    await authorize_patient_access(db, current_user, req.patient_id)
    auth_token = _extract_token(request)
    headers = _identity_headers(current_user)
    if auth_token:
        headers["Authorization"] = f"Bearer {auth_token}"

    verified_entities: list[dict] = []
    unverified_drafts: list[dict] = []
    try:
        from app.config import settings as gr_settings
        c_resp = await svc.http_client.get(
            f"{gr_settings.CLINICAL_SERVICE_URL}/api/v1/clinical/entities",
            headers=headers,
            params={"patient_id": str(req.patient_id), "limit": 100},
        )
        if c_resp.status_code == 200:
            verified_entities = c_resp.json().get("data") or []
    except Exception as exc:
        logger.debug("Clinical entity fetch for vernacular explainer skipped: %s", exc)

    try:
        from app.config import settings as gr_settings
        f_resp = await svc.http_client.get(
            f"{gr_settings.FHIR_SERVICE_URL}/api/v1/fhir/documents/review-queue",
            headers=headers,
            params={"patient_id": str(req.patient_id)},
        )
        if f_resp.status_code == 200:
            unverified_drafts = (f_resp.json().get("data") or {}).get("items", [])
    except Exception as exc:
        logger.debug("FHIR review queue check for vernacular explainer skipped: %s", exc)
    finally:
        await svc.close()

    return build_vernacular_explanation(
        patient_id=req.patient_id,
        language=req.language,
        verified_entities=verified_entities,
        unverified_drafts=unverified_drafts,
    )

