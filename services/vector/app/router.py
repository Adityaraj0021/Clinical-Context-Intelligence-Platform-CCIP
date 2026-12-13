"""
Vector Service — API Router

Endpoints for embedding generation, semantic search, and vector management.
"""

from typing import List, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.qdrant_client import get_qdrant, QdrantService
from app.service import VectorService
from app.schemas import (
    EmbedRequest, EmbedResponse,
    BatchEmbedRequest, BatchEmbedResponse,
    PatientEmbedRequest, PatientEmbedResponse,
    SemanticSearchRequest, HybridSearchRequest,
    SearchResultItem, SearchResponse,
    PatientVectorsResponse, VectorRecordSummary,
    DeleteVectorsResponse, StatisticsResponse,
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

router = APIRouter(prefix="/api/v1/vector", tags=["Vector / Embeddings"])


def _svc(
    db: AsyncSession = Depends(get_db),
    qdrant: QdrantService = Depends(get_qdrant),
    current_user: CurrentUser = Depends(get_current_user),
) -> VectorService:
    role_val = current_user.role.value if hasattr(current_user.role, "value") else str(current_user.role)
    return VectorService(
        db=db,
        qdrant=qdrant,
        tenant_id=current_user.tenant_id,
        user_id=current_user.user_id,
        user_role=role_val,
    )


# ---------------------------------------------------------------------------
# Embed — single
# ---------------------------------------------------------------------------

@router.post(
    "/embed",
    response_model=EmbedResponse,
    summary="Embed a single clinical text and store in Qdrant",
)
async def embed_text(
    request: EmbedRequest,
    current_user: CurrentUser = Depends(
        require_role(UserRole.PHYSICIAN, UserRole.HOSPITAL_ADMIN, UserRole.ADMIN, UserRole.PATIENT)
    ),
    db: AsyncSession = Depends(get_db),
    svc: VectorService = Depends(_svc),
):
    """
    Generate an embedding for the provided text and store the vector.

    Deduplicates by content hash — if the same text has already been embedded
    for the same `source_id`, the existing vector is returned immediately.
    """
    if current_user.role == UserRole.PATIENT:
        if not request.patient_id:
            raise HTTPException(status_code=403, detail="patient_id is required for patient role")
        await authorize_patient_access(db, current_user, request.patient_id)
    try:
        result = await svc.embed_and_store(
            text=request.text,
            source_id=request.source_id,
            source_service=request.source_service,
            entity_type=request.entity_type,
            patient_id=request.patient_id,
            extra_payload=request.extra_payload,
        )
        return EmbedResponse(**result)
    except Exception as e:
        logger.error(f"Embed failed: {e}")
        raise HTTPException(status_code=500, detail=str(e))


# ---------------------------------------------------------------------------
# Embed — batch
# ---------------------------------------------------------------------------

@router.post(
    "/embed/batch",
    response_model=BatchEmbedResponse,
    summary="Embed a batch of clinical texts (up to 500)",
    dependencies=[Depends(require_role(UserRole.PHYSICIAN, UserRole.HOSPITAL_ADMIN, UserRole.ADMIN))],
)
async def embed_batch(
    request: BatchEmbedRequest,
    svc: VectorService = Depends(_svc),
):
    """
    Embed and store multiple texts in a single API call.
    Uses batch embedding for efficiency (fewer API round-trips).
    """
    try:
        items = [i.model_dump() for i in request.items]
        result = await svc.embed_batch_texts(items)
        return BatchEmbedResponse(**result)
    except Exception as e:
        logger.error(f"Batch embed failed: {e}")
        raise HTTPException(status_code=500, detail=str(e))


# ---------------------------------------------------------------------------
# Patient — embed all entities
# ---------------------------------------------------------------------------

@router.post(
    "/patients/{patient_id}/embed",
    response_model=PatientEmbedResponse,
    summary="Embed all resolved entities for a patient",
)
async def embed_patient_entities(
    patient_id: UUID,
    current_user: CurrentUser = Depends(
        require_role(UserRole.PHYSICIAN, UserRole.HOSPITAL_ADMIN, UserRole.ADMIN, UserRole.PATIENT)
    ),
    db: AsyncSession = Depends(get_db),
    svc: VectorService = Depends(_svc),
):
    """
    Fetch all resolved clinical entities from the Clinical Service
    and embed them in one batch. Trigger this after entity resolution completes.
    """
    await authorize_patient_access(db, current_user, patient_id)
    try:
        result = await svc.embed_patient_entities(patient_id)
        return PatientEmbedResponse(patient_id=patient_id, **result)
    except Exception as e:
        logger.error(f"Patient embed failed: {e}")
        raise HTTPException(status_code=500, detail=str(e))


# ---------------------------------------------------------------------------
# Patient — list vectors
# ---------------------------------------------------------------------------

@router.get(
    "/patients/{patient_id}/vectors",
    response_model=PatientVectorsResponse,
    summary="List stored vectors for a patient",
)
async def list_patient_vectors(
    patient_id: UUID,
    entity_type: Optional[str] = Query(None, description="Filter by entity type"),
    limit: int = Query(100, ge=1, le=1000),
    current_user: CurrentUser = Depends(
        require_role(UserRole.PHYSICIAN, UserRole.HOSPITAL_ADMIN, UserRole.ADMIN, UserRole.PATIENT)
    ),
    db: AsyncSession = Depends(get_db),
    svc: VectorService = Depends(_svc),
):
    """Return metadata for all vectors stored for a patient (from PostgreSQL)."""
    await authorize_patient_access(db, current_user, patient_id)
    records = await svc.list_patient_vectors(patient_id, entity_type, limit)
    return PatientVectorsResponse(
        patient_id=patient_id,
        vectors=[VectorRecordSummary(**r) for r in records],
        total=len(records),
    )


# ---------------------------------------------------------------------------
# Patient — delete vectors
# ---------------------------------------------------------------------------

@router.delete(
    "/patients/{patient_id}/vectors",
    response_model=DeleteVectorsResponse,
    summary="Delete all vectors for a patient (GDPR erasure)",
)
async def delete_patient_vectors(
    patient_id: UUID,
    current_user: CurrentUser = Depends(
        require_role(UserRole.HOSPITAL_ADMIN, UserRole.ADMIN, UserRole.PATIENT)
    ),
    db: AsyncSession = Depends(get_db),
    svc: VectorService = Depends(_svc),
):
    """
    Soft-delete all vectors for a patient from both Qdrant and PostgreSQL.
    Used for GDPR right-to-erasure or patient account deactivation.
    """
    await authorize_patient_access(db, current_user, patient_id)
    try:
        result = await svc.delete_patient_vectors(patient_id)
        return DeleteVectorsResponse(patient_id=patient_id, **result)
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


# ---------------------------------------------------------------------------
# Search — semantic
# ---------------------------------------------------------------------------

@router.post(
    "/search/semantic",
    response_model=SearchResponse,
    summary="Semantic similarity search across clinical vectors",
)
async def semantic_search(
    request: SemanticSearchRequest,
    http_request: Request,
    current_user: CurrentUser = Depends(
        require_role(UserRole.PHYSICIAN, UserRole.HOSPITAL_ADMIN, UserRole.ADMIN, UserRole.PATIENT)
    ),
    db: AsyncSession = Depends(get_db),
    svc: VectorService = Depends(_svc),
):
    """
    Embed the query text and return the nearest clinical vectors.

    Automatically scoped to the calling tenant and active consent stigma/date exclusions.
    """
    consent_scope = None
    if request.patient_id:
        decision = await authorize_patient_access(
            db,
            current_user,
            request.patient_id,
            break_glass_reason=extract_break_glass_reason(http_request),
        )
        consent_scope = getattr(decision, "scope", None)
    elif current_user.role == UserRole.PATIENT:
        raise HTTPException(status_code=403, detail="patient_id is required for patient role")
    try:
        results = await svc.semantic_search(
            query=request.query,
            top_k=request.top_k,
            score_threshold=request.score_threshold,
            entity_type=request.entity_type,
            patient_id=request.patient_id,
            excluded_categories=consent_scope.excluded_categories if consent_scope else None,
            date_from=consent_scope.date_from if consent_scope else None,
            date_to=consent_scope.date_to if consent_scope else None,
        )
        return SearchResponse(
            results=[SearchResultItem(**r) for r in results],
            result_count=len(results),
            query=request.query,
        )
    except Exception as e:
        logger.error(f"Semantic search failed: {e}")
        raise HTTPException(status_code=500, detail=str(e))


# ---------------------------------------------------------------------------
# Search — hybrid
# ---------------------------------------------------------------------------

@router.post(
    "/search/hybrid",
    response_model=SearchResponse,
    summary="Hybrid search: vector similarity + metadata filters",
)
async def hybrid_search(
    request: HybridSearchRequest,
    current_user: CurrentUser = Depends(
        require_role(UserRole.PHYSICIAN, UserRole.HOSPITAL_ADMIN, UserRole.ADMIN, UserRole.PATIENT)
    ),
    db: AsyncSession = Depends(get_db),
    svc: VectorService = Depends(_svc),
):
    """
    Combine vector similarity with structured payload filters.

    Example — find conditions similar to "insulin resistance" only for a
    specific patient:
    ```json
    {
      "query": "insulin resistance",
      "metadata_filters": {"patient_id": "...", "entity_type": "condition"},
      "top_k": 5
    }
    ```
    """
    if current_user.role == UserRole.PATIENT:
        pid = (request.metadata_filters or {}).get("patient_id")
        if not pid:
            raise HTTPException(status_code=403, detail="metadata_filters.patient_id is required for patient role")
        await authorize_patient_access(db, current_user, UUID(str(pid)))
    try:
        results = await svc.hybrid_search(
            query=request.query,
            metadata_filters=request.metadata_filters,
            top_k=request.top_k,
            score_threshold=request.score_threshold,
        )
        return SearchResponse(
            results=[SearchResultItem(**{k: r.get(k) for k in SearchResultItem.model_fields}) for r in results],
            result_count=len(results),
            query=request.query,
        )
    except Exception as e:
        logger.error(f"Hybrid search failed: {e}")
        raise HTTPException(status_code=500, detail=str(e))


# ---------------------------------------------------------------------------
# Statistics
# ---------------------------------------------------------------------------

@router.get(
    "/statistics",
    response_model=StatisticsResponse,
    summary="Vector store statistics for the current tenant",
    dependencies=[Depends(require_role(UserRole.PHYSICIAN, UserRole.HOSPITAL_ADMIN, UserRole.ADMIN))],
)
async def get_statistics(svc: VectorService = Depends(_svc)):
    """Return Qdrant collection info and entity-type breakdown from PostgreSQL."""
    try:
        stats = await svc.get_statistics()
        return StatisticsResponse(**stats)
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

