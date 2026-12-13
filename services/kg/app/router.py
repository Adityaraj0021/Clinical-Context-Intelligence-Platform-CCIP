"""
Knowledge Graph Service — API Router

Endpoints for graph operations, patient syncing, and Cypher queries.
"""

from typing import List, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.neo4j_client import get_neo4j, Neo4jClient
from app.service import GraphService
from app.schemas import (
    SyncPatientRequest,
    SyncPatientResponse,
    PatientGraphResponse,
    ConditionTimelineItem,
    MedicationHistoryItem,
    SimilarPatient,
    CypherQueryRequest,
    CypherQueryResponse,
    GraphStatisticsResponse,
    SchemaInitResponse,
    SyncJobStatus,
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

router = APIRouter(prefix="/api/v1/kg", tags=["Knowledge Graph"])


def _get_graph_service(
    db: AsyncSession = Depends(get_db),
    neo4j: Neo4jClient = Depends(get_neo4j),
    current_user: CurrentUser = Depends(get_current_user),
) -> GraphService:
    """Create GraphService with current user context."""
    role_val = current_user.role.value if hasattr(current_user.role, "value") else str(current_user.role)
    return GraphService(
        db=db,
        neo4j=neo4j,
        tenant_id=current_user.tenant_id,
        user_id=current_user.user_id,
        user_role=role_val,
    )


# ---------------------------------------------------------------------------
# Schema Management
# ---------------------------------------------------------------------------

@router.post(
    "/schema/initialize",
    response_model=SchemaInitResponse,
    summary="Initialize Neo4j schema constraints and indexes",
    dependencies=[Depends(require_role(UserRole.ADMIN, UserRole.HOSPITAL_ADMIN))],
)
async def initialize_schema(
    service: GraphService = Depends(_get_graph_service),
):
    """
    Create Neo4j constraints and indexes for the clinical knowledge graph.

    Should be run once after service startup or when the schema changes.
    Requires admin role.
    """
    try:
        result = await service.initialize_schema()
        return SchemaInitResponse(
            constraints_created=result.get("constraints_created", 0),
        )
    except Exception as e:
        logger.error(f"Schema initialization failed: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Schema initialization failed: {str(e)}",
        )


# ---------------------------------------------------------------------------
# Graph Synchronization
# ---------------------------------------------------------------------------

@router.post(
    "/sync/patient",
    response_model=SyncPatientResponse,
    summary="Sync patient entities to knowledge graph",
)
async def sync_patient_graph(
    request: SyncPatientRequest,
    current_user: CurrentUser = Depends(
        require_role(UserRole.PHYSICIAN, UserRole.HOSPITAL_ADMIN, UserRole.ADMIN, UserRole.PATIENT)
    ),
    db: AsyncSession = Depends(get_db),
    service: GraphService = Depends(_get_graph_service),
):
    """
    Fetch resolved clinical entities from the Clinical Service and
    upsert them as nodes/relationships in Neo4j.

    This is the primary ingestion endpoint. Trigger after:
    - New FHIR bundle ingestion
    - Clinical entity resolution completes
    """
    await authorize_patient_access(db, current_user, request.patient_id)
    try:
        stats = await service.sync_patient_graph(request.patient_id)
        return SyncPatientResponse(
            patient_id=request.patient_id,
            entities_processed=stats["entities_processed"],
            nodes_created=stats["nodes_created"],
            nodes_updated=stats["nodes_updated"],
            relationships_created=stats["relationships_created"],
        )
    except Exception as e:
        logger.error(f"Patient graph sync failed: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Graph sync failed: {str(e)}",
        )


# ---------------------------------------------------------------------------
# Patient Graph Queries
# ---------------------------------------------------------------------------

@router.get(
    "/patients/{patient_id}/graph",
    response_model=PatientGraphResponse,
    summary="Get patient's full clinical knowledge graph",
)
async def get_patient_graph(
    patient_id: UUID,
    request: Request,
    max_depth: int = Query(default=2, ge=1, le=5, description="Maximum traversal depth"),
    entity_types: Optional[str] = Query(
        default=None,
        description="Comma-separated entity types to include (e.g. Condition,Medication)",
    ),
    current_user: CurrentUser = Depends(
        require_role(UserRole.PHYSICIAN, UserRole.HOSPITAL_ADMIN, UserRole.ADMIN, UserRole.PATIENT)
    ),
    db: AsyncSession = Depends(get_db),
    service: GraphService = Depends(_get_graph_service),
):
    """
    Return the patient's clinical knowledge graph as nodes + relationships.

    Traverses up to `max_depth` hops from the Patient node. The response
    can be fed directly into a force-directed graph visualization.
    """
    decision = await authorize_patient_access(
        db,
        current_user,
        patient_id,
        break_glass_reason=extract_break_glass_reason(request),
    )
    types_filter = entity_types.split(",") if entity_types else None

    try:
        graph = await service.get_patient_graph(
            patient_id=patient_id,
            max_depth=max_depth,
            entity_types=types_filter,
            consent_scope=getattr(decision, "scope", None),
        )
        return PatientGraphResponse(
            patient_id=patient_id,
            nodes=graph.get("nodes", []),
            relationships=graph.get("relationships", []),
            node_count=len(graph.get("nodes", [])),
            relationship_count=len(graph.get("relationships", [])),
        )
    except Exception as e:
        logger.error(f"Get patient graph failed: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=str(e),
        )


@router.get(
    "/patients/{patient_id}/conditions/timeline",
    response_model=List[ConditionTimelineItem],
    summary="Get chronological condition timeline",
)
async def get_condition_timeline(
    patient_id: UUID,
    request: Request,
    current_user: CurrentUser = Depends(
        require_role(UserRole.PHYSICIAN, UserRole.HOSPITAL_ADMIN, UserRole.ADMIN, UserRole.PATIENT)
    ),
    db: AsyncSession = Depends(get_db),
    service: GraphService = Depends(_get_graph_service),
):
    """
    Return conditions ordered by onset date (most recent first).
    """
    decision = await authorize_patient_access(
        db,
        current_user,
        patient_id,
        break_glass_reason=extract_break_glass_reason(request),
    )
    try:
        results = await service.get_condition_timeline(
            patient_id,
            consent_scope=getattr(decision, "scope", None),
        )
        return [ConditionTimelineItem(**r) for r in results]
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get(
    "/patients/{patient_id}/medications/history",
    response_model=List[MedicationHistoryItem],
    summary="Get medication history",
)
async def get_medication_history(
    patient_id: UUID,
    request: Request,
    current_user: CurrentUser = Depends(
        require_role(UserRole.PHYSICIAN, UserRole.HOSPITAL_ADMIN, UserRole.ADMIN, UserRole.PATIENT)
    ),
    db: AsyncSession = Depends(get_db),
    service: GraphService = Depends(_get_graph_service),
):
    """
    Return medications ordered by start date (most recent first).
    """
    decision = await authorize_patient_access(
        db,
        current_user,
        patient_id,
        break_glass_reason=extract_break_glass_reason(request),
    )
    try:
        results = await service.get_medication_history(
            patient_id,
            consent_scope=getattr(decision, "scope", None),
        )
        return [MedicationHistoryItem(**r) for r in results]
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get(
    "/patients/{patient_id}/similar",
    response_model=List[SimilarPatient],
    summary="Find patients with similar clinical profiles",
    dependencies=[Depends(require_role(UserRole.PHYSICIAN, UserRole.HOSPITAL_ADMIN, UserRole.ADMIN))],
)
async def find_similar_patients(
    patient_id: UUID,
    similarity_criteria: str = Query(
        default="conditions",
        description="Similarity basis: conditions | medications | procedures",
    ),
    service: GraphService = Depends(_get_graph_service),
):
    """
    Identify other patients sharing clinical features (conditions, medications, etc.)
    with the reference patient. Useful for cohort analysis.
    """
    try:
        results = await service.find_related_patients(patient_id, similarity_criteria)
        return [SimilarPatient(**r) for r in results]
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


# ---------------------------------------------------------------------------
# Cypher Query (Advanced)
# ---------------------------------------------------------------------------

_FORBIDDEN_CYPHER_PATTERN = (
    r"\b(CREATE|MERGE|DELETE|DETACH|SET|REMOVE|DROP|FOREACH|CALL\s+dbms|LOAD\s+CSV)\b"
)


@router.post(
    "/query/cypher",
    response_model=CypherQueryResponse,
    summary="Execute a read-only Cypher query (Admin only)",
)
async def execute_cypher(
    request: CypherQueryRequest,
    current_user: CurrentUser = Depends(require_role(UserRole.ADMIN)),
    service: GraphService = Depends(_get_graph_service),
):
    """
    Execute a read-only Cypher query against Neo4j (restricted to ADMIN role).
    Write/mutation clauses and cross-tenant queries without tenant_id are rejected.
    """
    import re

    if re.search(_FORBIDDEN_CYPHER_PATTERN, request.query, re.IGNORECASE):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Write or administrative Cypher clauses are not permitted",
        )
    params = dict(request.parameters or {})
    params["tenant_id"] = str(current_user.tenant_id)
    try:
        results = await service.neo4j.execute_cypher(request.query, params)
        return CypherQueryResponse(results=results, result_count=len(results))
    except Exception as e:
        logger.error(f"Cypher query failed: {e}")
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Cypher query failed: {str(e)}",
        )


# ---------------------------------------------------------------------------
# Statistics
# ---------------------------------------------------------------------------

@router.get(
    "/statistics",
    response_model=GraphStatisticsResponse,
    summary="Graph statistics for the current tenant",
    dependencies=[Depends(require_role(UserRole.PHYSICIAN, UserRole.HOSPITAL_ADMIN, UserRole.ADMIN))],
)
async def get_graph_statistics(
    service: GraphService = Depends(_get_graph_service),
):
    """
    Return node and relationship counts scoped to the calling tenant.
    """
    try:
        stats = await service.get_graph_statistics()
        return GraphStatisticsResponse(**stats)
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


# ---------------------------------------------------------------------------
# Sync Job History
# ---------------------------------------------------------------------------

@router.get(
    "/sync/jobs",
    summary="List recent graph sync jobs",
    dependencies=[Depends(require_role(UserRole.PHYSICIAN, UserRole.HOSPITAL_ADMIN, UserRole.ADMIN))],
)
async def list_sync_jobs(
    patient_id: Optional[UUID] = Query(default=None),
    limit: int = Query(default=20, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_user),
):
    """
    Return recent graph synchronisation jobs (most recent first).
    Filter by patient_id to see jobs for a specific patient.
    """
    from sqlalchemy import select, desc
    from app.models import GraphSyncJob

    stmt = (
        select(GraphSyncJob)
        .where(GraphSyncJob.tenant_id == current_user.tenant_id)
        .order_by(desc(GraphSyncJob.created_at))
        .limit(limit)
    )
    if patient_id:
        stmt = stmt.where(GraphSyncJob.patient_id == patient_id)

    result = await db.execute(stmt)
    jobs = result.scalars().all()

    return {
        "data": [
            {
                "id": str(j.id),
                "patient_id": str(j.patient_id) if j.patient_id else None,
                "job_type": j.job_type,
                "status": j.status,
                "entities_processed": j.entities_processed,
                "nodes_created": j.nodes_created,
                "relationships_created": j.relationships_created,
                "duration_seconds": j.duration_seconds,
                "error_message": j.error_message,
                "created_at": j.created_at.isoformat() if j.created_at else None,
            }
            for j in jobs
        ],
        "total": len(jobs),
    }

