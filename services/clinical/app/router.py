"""
Clinical Service — API Router

Entity resolution, duplicate detection, conflict management endpoints.
"""

from datetime import datetime, timezone
from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from shared.ccip_shared import errors
from shared.ccip_shared.auth import authorize_patient_access, get_current_user, require_role
from shared.ccip_shared.schemas import APIResponse, UserContext, UserRole
from app.database import get_db
from app.schemas import (
    BatchResolveRequest,
    BatchResolveResponse,
    ClinicalSummaryRequest,
    ClinicalSummaryResponse,
    ConflictListResponse,
    ConflictResponse,
    DuplicateListResponse,
    DuplicateResponse,
    FuzzyMatchRequest,
    FuzzyMatchResponse,
    MissingDataListResponse,
    MissingDataAlertResponse,
    ResolveConflictRequest,
    ResolveDuplicateRequest,
    ResolveEntitiesRequest,
    ResolveEntitiesResponse,
    ResolveMissingDataRequest,
    ResolvedEntityDetailResponse,
    ResolvedEntityResponse,
)
from app.service import ClinicalService

router = APIRouter(prefix="/api/v1/clinical", tags=["clinical"])


# =============================================================================
# Entity Resolution Endpoints
# =============================================================================

@router.post(
    "/entities/resolve",
    response_model=APIResponse[ResolveEntitiesResponse],
    dependencies=[Depends(require_role(UserRole.PHYSICIAN, UserRole.ADMIN))]
)
async def resolve_entities(
    request: ResolveEntitiesRequest,
    db: AsyncSession = Depends(get_db),
    current_user: UserContext = Depends(get_current_user),
):
    """
    Resolve entities for a patient across all source systems.
    
    Performs:
    - Entity matching and linking
    - Duplicate detection
    - Conflict detection
    - Missing data identification
    """
    service = ClinicalService(db, current_user.tenant_id, current_user.user_id, current_user.role.value)
    try:
        stats = await service.resolve_entities_for_patient(
            request.patient_id,
            request.entity_types,
            request.reprocess
        )
        return APIResponse(
            success=True,
            data=ResolveEntitiesResponse(
                patient_id=request.patient_id,
                **stats
            )
        )
    finally:
        await service.close()


@router.get(
    "/entities",
    response_model=APIResponse[list[ResolvedEntityResponse]],
    dependencies=[Depends(require_role(UserRole.PHYSICIAN, UserRole.ADMIN, UserRole.PATIENT))]
)
async def list_resolved_entities(
    patient_id: UUID = Query(..., description="Patient UUID"),
    entity_type: Optional[str] = Query(None, description="Filter by entity type"),
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    db: AsyncSession = Depends(get_db),
    current_user: UserContext = Depends(get_current_user),
):
    """List resolved entities for a patient."""
    await authorize_patient_access(db, current_user, patient_id)
    service = ClinicalService(db, current_user.tenant_id, current_user.user_id, current_user.role.value)
    try:
        entities, total = await service.get_resolved_entities(
            patient_id, entity_type, limit, offset
        )
        return APIResponse(
            success=True,
            data=[ResolvedEntityResponse.model_validate(e) for e in entities]
        )
    finally:
        await service.close()


@router.get(
    "/entities/{entity_id}",
    response_model=APIResponse[ResolvedEntityDetailResponse],
    dependencies=[Depends(require_role(UserRole.PHYSICIAN, UserRole.ADMIN, UserRole.PATIENT))]
)
async def get_resolved_entity(
    entity_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: UserContext = Depends(get_current_user),
):
    """Get a specific resolved entity with links."""
    from sqlalchemy import select
    from app.models import ResolvedEntity
    
    stmt = select(ResolvedEntity).where(
        ResolvedEntity.id == entity_id,
        ResolvedEntity.tenant_id == current_user.tenant_id
    )
    result = await db.execute(stmt)
    entity = result.scalar_one_or_none()
    
    if not entity:
        raise errors.NotFoundError("Resolved entity not found")
    
    return APIResponse(
        success=True,
        data=ResolvedEntityDetailResponse.model_validate(entity)
    )


# =============================================================================
# Duplicate Detection Endpoints
# =============================================================================

@router.get(
    "/duplicates",
    response_model=APIResponse[DuplicateListResponse],
    dependencies=[Depends(require_role(UserRole.PHYSICIAN, UserRole.ADMIN))]
)
async def list_duplicates(
    patient_id: UUID = Query(..., description="Patient UUID"),
    status: Optional[str] = Query(None, description="Filter by status"),
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    db: AsyncSession = Depends(get_db),
    current_user: UserContext = Depends(get_current_user),
):
    """List detected duplicates for a patient."""
    service = ClinicalService(db, current_user.tenant_id, current_user.user_id, current_user.role.value)
    try:
        duplicates, total = await service.get_duplicates(
            patient_id, status, limit, offset
        )
        return APIResponse(
            success=True,
            data=DuplicateListResponse(
                duplicates=[DuplicateResponse.model_validate(d) for d in duplicates],
                total=total,
                limit=limit,
                offset=offset
            )
        )
    finally:
        await service.close()


@router.post(
    "/duplicates/{duplicate_id}/resolve",
    response_model=APIResponse[DuplicateResponse],
    dependencies=[Depends(require_role(UserRole.PHYSICIAN, UserRole.ADMIN))]
)
async def resolve_duplicate(
    duplicate_id: UUID,
    request: ResolveDuplicateRequest,
    db: AsyncSession = Depends(get_db),
    current_user: UserContext = Depends(get_current_user),
):
    """Resolve a detected duplicate."""
    from sqlalchemy import select, update
    from app.models import Duplicate
    
    # Get duplicate
    stmt = select(Duplicate).where(
        Duplicate.id == duplicate_id,
        Duplicate.tenant_id == current_user.tenant_id
    )
    result = await db.execute(stmt)
    duplicate = result.scalar_one_or_none()
    
    if not duplicate:
        raise errors.NotFoundError("Duplicate not found")
    
    # Update duplicate
    duplicate.status = "resolved"
    duplicate.resolution_action = request.resolution_action
    duplicate.resolution_notes = request.resolution_notes
    duplicate.resolved_by = current_user.user_id
    duplicate.resolved_at = datetime.now(timezone.utc)
    
    await db.commit()
    await db.refresh(duplicate)
    
    return APIResponse(
        success=True,
        data=DuplicateResponse.model_validate(duplicate)
    )


# =============================================================================
# Conflict Management Endpoints
# =============================================================================

@router.get(
    "/conflicts",
    response_model=APIResponse[ConflictListResponse],
    dependencies=[Depends(require_role(UserRole.PHYSICIAN, UserRole.ADMIN))]
)
async def list_conflicts(
    patient_id: UUID = Query(..., description="Patient UUID"),
    status: Optional[str] = Query(None, description="Filter by status"),
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    db: AsyncSession = Depends(get_db),
    current_user: UserContext = Depends(get_current_user),
):
    """List detected conflicts for a patient."""
    service = ClinicalService(db, current_user.tenant_id, current_user.user_id, current_user.role.value)
    try:
        conflicts, total = await service.get_conflicts(
            patient_id, status, limit, offset
        )
        return APIResponse(
            success=True,
            data=ConflictListResponse(
                conflicts=[ConflictResponse.model_validate(c) for c in conflicts],
                total=total,
                limit=limit,
                offset=offset
            )
        )
    finally:
        await service.close()


@router.post(
    "/conflicts/{conflict_id}/resolve",
    response_model=APIResponse[ConflictResponse],
    dependencies=[Depends(require_role(UserRole.PHYSICIAN, UserRole.ADMIN))]
)
async def resolve_conflict(
    conflict_id: UUID,
    request: ResolveConflictRequest,
    db: AsyncSession = Depends(get_db),
    current_user: UserContext = Depends(get_current_user),
):
    """Resolve a detected conflict."""
    from sqlalchemy import select
    from app.models import Conflict
    
    # Get conflict
    stmt = select(Conflict).where(
        Conflict.id == conflict_id,
        Conflict.tenant_id == current_user.tenant_id
    )
    result = await db.execute(stmt)
    conflict = result.scalar_one_or_none()
    
    if not conflict:
        raise errors.NotFoundError("Conflict not found")
    
    # Update conflict
    conflict.status = "resolved"
    conflict.resolved_value = request.resolved_value
    conflict.resolution_notes = request.resolution_notes
    conflict.resolved_by = current_user.user_id
    conflict.resolved_at = datetime.now(timezone.utc)
    
    await db.commit()
    await db.refresh(conflict)
    
    return APIResponse(
        success=True,
        data=ConflictResponse.model_validate(conflict)
    )


# =============================================================================
# Missing Data Endpoints
# =============================================================================

@router.get(
    "/missing-data",
    response_model=APIResponse[MissingDataListResponse],
    dependencies=[Depends(require_role(UserRole.PHYSICIAN, UserRole.ADMIN))]
)
async def list_missing_data_alerts(
    patient_id: UUID = Query(..., description="Patient UUID"),
    status: Optional[str] = Query(None, description="Filter by status"),
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    db: AsyncSession = Depends(get_db),
    current_user: UserContext = Depends(get_current_user),
):
    """List missing data alerts for a patient."""
    service = ClinicalService(db, current_user.tenant_id, current_user.user_id, current_user.role.value)
    try:
        alerts, total = await service.get_missing_data_alerts(
            patient_id, status, limit, offset
        )
        return APIResponse(
            success=True,
            data=MissingDataListResponse(
                alerts=[MissingDataAlertResponse.model_validate(a) for a in alerts],
                total=total,
                limit=limit,
                offset=offset
            )
        )
    finally:
        await service.close()


@router.post(
    "/missing-data/{alert_id}/resolve",
    response_model=APIResponse[MissingDataAlertResponse],
    dependencies=[Depends(require_role(UserRole.PHYSICIAN, UserRole.ADMIN))]
)
async def resolve_missing_data_alert(
    alert_id: UUID,
    request: ResolveMissingDataRequest,
    db: AsyncSession = Depends(get_db),
    current_user: UserContext = Depends(get_current_user),
):
    """Resolve a missing data alert."""
    from sqlalchemy import select
    from app.models import MissingDataAlert
    
    # Get alert
    stmt = select(MissingDataAlert).where(
        MissingDataAlert.id == alert_id,
        MissingDataAlert.tenant_id == current_user.tenant_id
    )
    result = await db.execute(stmt)
    alert = result.scalar_one_or_none()
    
    if not alert:
        raise errors.NotFoundError("Missing data alert not found")
    
    # Update alert
    alert.status = "found" if request.found_resource_id else "not_applicable"
    alert.found_resource_id = request.found_resource_id
    alert.resolution_notes = request.resolution_notes
    alert.resolved_by = current_user.user_id
    alert.resolved_at = datetime.now(timezone.utc)
    
    await db.commit()
    await db.refresh(alert)
    
    return APIResponse(
        success=True,
        data=MissingDataAlertResponse.model_validate(alert)
    )


# =============================================================================
# Clinical Summary Endpoints
# =============================================================================

@router.post(
    "/summary",
    response_model=APIResponse[ClinicalSummaryResponse],
    dependencies=[Depends(require_role(UserRole.PHYSICIAN, UserRole.ADMIN, UserRole.PATIENT))]
)
async def get_clinical_summary(
    request: ClinicalSummaryRequest,
    db: AsyncSession = Depends(get_db),
    current_user: UserContext = Depends(get_current_user),
):
    """
    Get clinical summary for a patient.
    
    Includes:
    - Entity counts by type
    - Quality metrics (conflicts, missing data)
    - Confidence scores
    """
    from sqlalchemy import func, select
    from app.models import Conflict, MissingDataAlert, ResolvedEntity
    from datetime import timedelta

    await authorize_patient_access(db, current_user, request.patient_id)

    # Get entity counts
    entity_stmt = select(
        ResolvedEntity.entity_type,
        func.count().label("count"),
        func.avg(ResolvedEntity.confidence_score).label("avg_confidence")
    ).where(
        ResolvedEntity.tenant_id == current_user.tenant_id,
        ResolvedEntity.patient_id == request.patient_id,
        ResolvedEntity.status == "active"
    ).group_by(ResolvedEntity.entity_type)
    
    entity_result = await db.execute(entity_stmt)
    entity_stats = entity_result.all()
    
    # Get conflict counts
    conflict_stmt = select(func.count()).select_from(Conflict).where(
        Conflict.tenant_id == current_user.tenant_id,
        Conflict.patient_id == request.patient_id,
        Conflict.status == "open"
    )
    total_conflicts = await db.scalar(conflict_stmt) or 0
    
    # Get missing data counts
    missing_stmt = select(func.count()).select_from(MissingDataAlert).where(
        MissingDataAlert.tenant_id == current_user.tenant_id,
        MissingDataAlert.patient_id == request.patient_id,
        MissingDataAlert.status == "open"
    )
    total_missing = await db.scalar(missing_stmt) or 0
    
    # Build response
    from app.schemas import EntitySummary
    entities_by_type = [
        EntitySummary(
            entity_type=row.entity_type,
            count=row.count,
            active_count=row.count,  # Simplified
            with_conflicts=0,  # TODO: Calculate
            with_missing_data=0,  # TODO: Calculate
            average_confidence=float(row.avg_confidence or 0.0)
        )
        for row in entity_stats
    ]
    
    total_entities = sum(e.count for e in entities_by_type)
    avg_confidence = sum(e.average_confidence * e.count for e in entities_by_type) / total_entities if total_entities > 0 else 0.0
    
    return APIResponse(
        success=True,
        data=ClinicalSummaryResponse(
            patient_id=request.patient_id,
            summary_generated_at=datetime.now(timezone.utc),
            total_entities=total_entities,
            entities_by_type=entities_by_type,
            total_conflicts=total_conflicts,
            critical_conflicts=0,  # TODO: Filter by severity
            total_missing_data_alerts=total_missing,
            critical_missing_data=0,  # TODO: Filter by priority
            total_duplicates=0,  # TODO: Query duplicates
            average_confidence_score=avg_confidence,
            low_confidence_entities=0,  # TODO: Count < 0.7
            entities_added_last_30_days=0,  # TODO: Filter by date
            conflicts_resolved_last_30_days=0  # TODO: Filter by date
        )
    )


# =============================================================================
# Fuzzy Matching Utilities
# =============================================================================

@router.post(
    "/match/fuzzy",
    response_model=APIResponse[FuzzyMatchResponse],
    dependencies=[Depends(require_role(UserRole.PHYSICIAN, UserRole.ADMIN))]
)
async def fuzzy_match_entity(
    request: FuzzyMatchRequest,
    db: AsyncSession = Depends(get_db),
    current_user: UserContext = Depends(get_current_user),
):
    """
    Fuzzy match an entity against existing resolved entities.
    
    Useful for testing matching algorithms or manual entity linking.
    """
    from app.fuzzy_matcher import FuzzyMatcher
    from app.models import ResolvedEntity
    from sqlalchemy import select
    from app.schemas import FuzzyMatchCandidate
    
    # Get candidates
    stmt = select(ResolvedEntity).where(
        ResolvedEntity.tenant_id == current_user.tenant_id,
        ResolvedEntity.entity_type == request.entity_type,
        ResolvedEntity.status == "active"
    ).limit(50)
    
    result = await db.execute(stmt)
    candidates = result.scalars().all()
    
    # Convert to dict format
    candidate_dicts = [
        {
            "id": c.id,
            "standard_code": c.standard_code,
            "standard_system": c.standard_system,
            "display_name": c.display_name,
            "normalized_data": c.normalized_data,
        }
        for c in candidates
    ]
    
    # Query entity
    query_entity = {
        "entity_type": request.entity_type,
        "display_name": request.display_name,
        "standard_code": request.code,
        "standard_system": request.system,
        "normalized_data": request.additional_fields or {}
    }
    
    # Perform fuzzy matching
    matcher = FuzzyMatcher(threshold=0.7)  # Lower threshold for utility
    match_candidates = []
    
    for cand_dict in candidate_dicts:
        match_result = matcher.match_entities(query_entity, cand_dict)
        if match_result.similarity_score >= 0.5:  # Even lower threshold for candidates
            match_candidates.append(
                FuzzyMatchCandidate(
                    entity_id=cand_dict["id"],
                    display_name=cand_dict["display_name"],
                    standard_code=cand_dict.get("standard_code"),
                    similarity_score=match_result.similarity_score,
                    match_reason=match_result.match_reason
                )
            )
    
    # Sort by score
    match_candidates.sort(key=lambda x: x.similarity_score, reverse=True)
    
    return APIResponse(
        success=True,
        data=FuzzyMatchResponse(
            query=request,
            candidates=match_candidates[:10],  # Top 10
            best_match=match_candidates[0] if match_candidates else None,
            threshold_used=matcher.threshold
        )
    )


# =============================================================================
# Terminology Normalization & Medication Safety (Phase 4)
# =============================================================================

@router.post(
    "/terminology/normalize",
    dependencies=[Depends(require_role(UserRole.PHYSICIAN, UserRole.HOSPITAL_ADMIN, UserRole.ADMIN, UserRole.PATIENT))],
)
async def normalize_clinical_term(
    term: str = Query(..., description="Raw clinical term or Indian drug brand"),
    category: str = Query("medication", description="medication | observation | condition"),
):
    """Normalize a medication brand, lab test, or condition to RxNorm / LOINC / ICD-10."""
    from app.terminology import normalize_term

    res = normalize_term(term, category=category)
    return APIResponse(
        success=True,
        data={
            "original": res.original,
            "canonical_name": res.canonical_name,
            "system": res.system,
            "code": res.code,
            "drug_class": res.drug_class,
        },
    )


@router.post(
    "/medications/safety-check",
    dependencies=[Depends(require_role(UserRole.PHYSICIAN, UserRole.HOSPITAL_ADMIN, UserRole.ADMIN))],
)
async def run_medication_safety_check(
    medications: list[str],
    allergies: list[str] | None = None,
):
    """Check a medication list for drug-drug interactions, duplicate therapy, and allergies."""
    from dataclasses import asdict
    from app.medication_safety import check_medication_safety

    alerts = check_medication_safety(medications, allergies)
    return APIResponse(
        success=True,
        data={
            "alert_count": len(alerts),
            "alerts": [asdict(a) for a in alerts],
        },
    )
