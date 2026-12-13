"""
Clinical Service — API Router

Entity resolution, duplicate detection, conflict management endpoints.
"""

from datetime import datetime, timezone
from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession

from shared.ccip_shared import errors
from shared.ccip_shared.auth import authorize_patient_access, extract_break_glass_reason, get_current_user, require_role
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
    IngredientSpecSchema,
    MedicationSafetyRequest,
    MedicationSafetyResponse,
    MissingDataListResponse,
    MissingDataAlertResponse,
    ResolveConflictRequest,
    ResolveDuplicateRequest,
    ResolveEntitiesRequest,
    ResolveEntitiesResponse,
    ResolveMissingDataRequest,
    ResolvedEntityDetailResponse,
    ResolvedEntityResponse,
    SafetyAlertSchema,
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
    request: Request,
    patient_id: UUID = Query(..., description="Patient UUID"),
    entity_type: Optional[str] = Query(None, description="Filter by entity type"),
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    db: AsyncSession = Depends(get_db),
    current_user: UserContext = Depends(get_current_user),
):
    """List resolved entities for a patient (enforces stigma-safe consent scope)."""
    decision = await authorize_patient_access(
        db,
        current_user,
        patient_id,
        break_glass_reason=extract_break_glass_reason(request),
    )
    service = ClinicalService(db, current_user.tenant_id, current_user.user_id, current_user.role.value)
    try:
        entities, total = await service.get_resolved_entities(
            patient_id,
            entity_type,
            limit,
            offset,
            consent_scope=getattr(decision, "scope", None),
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

    await authorize_patient_access(db, current_user, entity.patient_id)
    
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
    await authorize_patient_access(db, current_user, patient_id)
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

    await authorize_patient_access(db, current_user, duplicate.patient_id)
    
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
    await authorize_patient_access(db, current_user, patient_id)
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

    await authorize_patient_access(db, current_user, conflict.patient_id)
    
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
    await authorize_patient_access(db, current_user, patient_id)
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

    await authorize_patient_access(db, current_user, alert.patient_id)
    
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


@router.get(
    "/patients/{patient_id}/lab-intelligence",
    dependencies=[Depends(require_role(UserRole.PHYSICIAN, UserRole.HOSPITAL_ADMIN, UserRole.ADMIN, UserRole.PATIENT))],
)
async def get_patient_lab_intelligence(
    patient_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: UserContext = Depends(get_current_user),
):
    """Return unit-normalized lab trends, same-sample deduplicated values, CKD-EPI eGFR, and velocity alerts."""
    await authorize_patient_access(db, current_user, patient_id)
    service = ClinicalService(db, current_user.tenant_id, current_user.user_id, current_user.role.value)
    try:
        data = await service.get_lab_intelligence(patient_id)
        return APIResponse(success=True, data=data)
    finally:
        await service.close()


@router.post(
    "/patients/{patient_id}/open-loops/close",
    dependencies=[Depends(require_role(UserRole.PHYSICIAN, UserRole.HOSPITAL_ADMIN, UserRole.ADMIN, UserRole.PATIENT))],
)
async def close_patient_open_loops(
    patient_id: UUID,
    result_resource: dict,
    db: AsyncSession = Depends(get_db),
    current_user: UserContext = Depends(get_current_user),
):
    """Automatically close open diagnostic follow-up loops matching an incoming Observation/DiagnosticReport."""
    await authorize_patient_access(db, current_user, patient_id)
    service = ClinicalService(db, current_user.tenant_id, current_user.user_id, current_user.role.value)
    try:
        closed = await service.close_open_loops_for_result(patient_id, result_resource)
        return APIResponse(
            success=True,
            data={
                "closed_count": len(closed),
                "closed_alerts": [MissingDataAlertResponse.model_validate(a) for a in closed],
            },
        )
    finally:
        await service.close()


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
    category: str = Query("medication", description="medication | observation | condition | loinc | clci | snomed | icd10 | cdci"),
    use_remote: bool = Query(False, description="Query unified BHTS / CLNtk v3.0 terminology services"),
):
    """
    Normalize a medication brand, FDC, AYUSH herb, lab test, or condition
    using local Indian rules plus optional unified BHTS / CLNtk v3.0 lookup.
    """
    from dataclasses import asdict
    from app.service import _build_clinical_terminology_client
    from app.terminology import normalize_term

    local_category = {
        "loinc": "observation",
        "clci": "observation",
        "lab": "observation",
        "snomed": "condition",
        "icd10": "condition",
        "diagnosis": "condition",
        "cdci": "medication",
    }.get(category.lower(), category)
    res = normalize_term(term, category=local_category)

    remote_data: dict[str, Any] | None = None
    if use_remote:
        remote_category = {
            "observation": "loinc",
            "condition": "snomed",
            "medication": "cdci",
        }.get(category.lower(), category)
        client = _build_clinical_terminology_client()
        try:
            remote_res = await client.normalize_term(term, category=remote_category)
        finally:
            await client.close()

        remote_data = {
            "status": remote_res.status,
            "provider": remote_res.provider,
            "cached": remote_res.cached,
            "error": remote_res.error,
        }
        if remote_res.status == "ok" and remote_res.best_match is not None:
            remote_data["best_match"] = remote_res.best_match.model_dump()

    canonical_system = (
        remote_data["best_match"]["system"]
        if remote_data and remote_data.get("best_match") and res.code == "UNMAPPED"
        else res.system
    )
    canonical_code = (
        remote_data["best_match"]["code"]
        if remote_data and remote_data.get("best_match") and res.code == "UNMAPPED"
        else res.code
    )
    canonical_display = (
        remote_data["best_match"]["display"]
        if remote_data and remote_data.get("best_match") and res.code == "UNMAPPED"
        else res.canonical_name
    )

    payload: dict[str, Any] = {
        "original": res.original,
        "canonical_name": canonical_display,
        "system": canonical_system,
        "code": canonical_code,
        "drug_class": res.drug_class,
        "is_fdc": res.is_fdc,
        "is_ayush": res.is_ayush,
        "ingredients": [asdict(ing) for ing in res.ingredients],
    }
    if remote_data is not None:
        payload["remote_terminology"] = remote_data

    return APIResponse(success=True, data=payload)


async def _execute_medication_safety(
    payload: MedicationSafetyRequest,
    db: AsyncSession,
    current_user: UserContext,
) -> APIResponse[MedicationSafetyResponse]:
    from dataclasses import asdict
    from sqlalchemy import select
    from app.models import ResolvedEntity
    from app.medication_safety import check_medication_safety
    from app.terminology import decompose_medication

    all_meds = list(payload.medications)
    if payload.patient_id is not None:
        await authorize_patient_access(db, current_user, payload.patient_id)
        stmt = select(ResolvedEntity).where(
            ResolvedEntity.tenant_id == current_user.tenant_id,
            ResolvedEntity.patient_id == payload.patient_id,
            ResolvedEntity.entity_type == "medication",
            ResolvedEntity.status == "active",
            ResolvedEntity.review_state != "unverified_draft",
        )
        res = await db.execute(stmt)
        for ent in res.scalars().all():
            if ent.display_name and ent.display_name not in all_meds:
                all_meds.append(ent.display_name)

    decomposed_map: dict[str, list[IngredientSpecSchema]] = {}
    for med in all_meds:
        if not med or not med.strip():
            continue
        terms = decompose_medication(med)
        specs: list[IngredientSpecSchema] = []
        for t in terms:
            if t.ingredients:
                for ing in t.ingredients:
                    specs.append(
                        IngredientSpecSchema(
                            canonical_name=ing.canonical_name,
                            rxnorm_code=ing.rxnorm_code,
                            drug_class=ing.drug_class,
                            strength=ing.strength,
                            is_ayush=ing.is_ayush,
                        )
                    )
            else:
                specs.append(
                    IngredientSpecSchema(
                        canonical_name=t.canonical_name,
                        rxnorm_code=t.code,
                        drug_class=t.drug_class or "unmapped",
                    )
                )
        decomposed_map[med] = specs

    alerts = check_medication_safety(all_meds, payload.allergies)
    return APIResponse(
        success=True,
        data=MedicationSafetyResponse(
            alert_count=len(alerts),
            decomposed_medications=decomposed_map,
            alerts=[SafetyAlertSchema(**asdict(a)) for a in alerts],
        ),
    )


@router.post(
    "/medications/safety-check",
    response_model=APIResponse[MedicationSafetyResponse],
    dependencies=[Depends(require_role(UserRole.PHYSICIAN, UserRole.HOSPITAL_ADMIN, UserRole.ADMIN, UserRole.PATIENT))],
)
async def run_medication_safety_check(
    request: MedicationSafetyRequest,
    db: AsyncSession = Depends(get_db),
    current_user: UserContext = Depends(get_current_user),
):
    """Check a medication list for FDC duplicates, drug-drug & AYUSH interactions, and allergies."""
    return await _execute_medication_safety(request, db, current_user)


@router.post(
    "/medication-safety",
    response_model=APIResponse[MedicationSafetyResponse],
    dependencies=[Depends(require_role(UserRole.PHYSICIAN, UserRole.HOSPITAL_ADMIN, UserRole.ADMIN, UserRole.PATIENT))],
)
async def run_medication_safety_alias(
    request: MedicationSafetyRequest,
    db: AsyncSession = Depends(get_db),
    current_user: UserContext = Depends(get_current_user),
):
    """Alias for medication safety check endpoint."""
    return await _execute_medication_safety(request, db, current_user)
