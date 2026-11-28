"""
Audit Service — API Router
"""

from typing import List, Optional
from uuid import UUID
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.service import AuditService
from app.schemas import (
    LogEventRequest,
    LogEventResponse,
    AuditQueryFilter,
    AuditQueryResponse,
    AuditLogItem,
    ComplianceReportRequest,
    ComplianceReportResponse,
    PatientAccessSummary,
)
from ccip_shared.auth import authorize_patient_access, get_current_user, require_role, CurrentUser, UserRole
from ccip_shared.logging import get_logger

logger = get_logger(__name__)

router = APIRouter(prefix="/api/v1/audit", tags=["Audit & Compliance"])


def _svc(
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_user),
) -> AuditService:
    role = getattr(current_user, "role", "physician")
    return AuditService(
        db=db,
        tenant_id=current_user.tenant_id,
        user_id=current_user.user_id,
        user_role=role,
    )


# ---------------------------------------------------------------------------
# Event Ingestion
# ---------------------------------------------------------------------------

@router.post(
    "/events",
    response_model=LogEventResponse,
    summary="Append an immutable audit log entry",
)
async def log_event(
    req: LogEventRequest,
    request: Request,
    svc: AuditService = Depends(_svc),
):
    ip_addr = request.client.host if request.client else None
    user_agent = request.headers.get("User-Agent")

    entry = await svc.log_event(req, ip_address=ip_addr, user_agent=user_agent)
    return LogEventResponse(
        event_id=entry.id,
        status="LOGGED",
        timestamp=entry.created_at,
    )


# ---------------------------------------------------------------------------
# Query Audit Trail
# ---------------------------------------------------------------------------

@router.get(
    "/events",
    response_model=AuditQueryResponse,
    summary="Query audit logs with multi-parameter filtering",
    dependencies=[Depends(require_role(UserRole.ADMIN, UserRole.HOSPITAL_ADMIN))],
)
async def query_audit_logs(
    patient_id: Optional[UUID] = Query(None),
    user_id: Optional[UUID] = Query(None),
    action: Optional[str] = Query(None),
    resource_type: Optional[str] = Query(None),
    date_from: Optional[datetime] = Query(None),
    date_to: Optional[datetime] = Query(None),
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
    svc: AuditService = Depends(_svc),
):
    filters = AuditQueryFilter(
        patient_id=patient_id,
        user_id=user_id,
        action=action,
        resource_type=resource_type,
        date_from=date_from,
        date_to=date_to,
        limit=limit,
        offset=offset,
    )
    items, total = await svc.query_logs(filters)
    return AuditQueryResponse(
        items=[AuditLogItem.from_orm(i) for i in items],
        total=total,
        limit=limit,
        offset=offset,
    )


# ---------------------------------------------------------------------------
# Patient Access Summary (GDPR / Right to Disclosure)
# ---------------------------------------------------------------------------

@router.get(
    "/patients/{patient_id}/access-summary",
    response_model=PatientAccessSummary,
    summary="Get patient data access breakdown for disclosures",
)
async def get_patient_access_summary(
    patient_id: UUID,
    current_user: CurrentUser = Depends(
        require_role(UserRole.ADMIN, UserRole.HOSPITAL_ADMIN, UserRole.PHYSICIAN, UserRole.PATIENT)
    ),
    db: AsyncSession = Depends(get_db),
    svc: AuditService = Depends(_svc),
):
    await authorize_patient_access(db, current_user, patient_id)
    return await svc.get_patient_access_summary(patient_id)


# ---------------------------------------------------------------------------
# Compliance Reports & CSV Export
# ---------------------------------------------------------------------------

@router.post(
    "/compliance/reports",
    response_model=ComplianceReportResponse,
    summary="Generate HIPAA / GDPR / ABDM compliance report",
    dependencies=[Depends(require_role(UserRole.ADMIN, UserRole.HOSPITAL_ADMIN))],
)
async def generate_compliance_report(
    req: ComplianceReportRequest,
    svc: AuditService = Depends(_svc),
):
    report = await svc.generate_compliance_report(req)
    return ComplianceReportResponse(
        report_id=report.id,
        report_type=report.report_type,
        date_from=report.date_from,
        date_to=report.date_to,
        total_events=report.total_events,
        summary_data=report.summary_data,
        generated_at=report.created_at,
    )


@router.get(
    "/compliance/export",
    summary="Export filtered audit logs as CSV",
    dependencies=[Depends(require_role(UserRole.ADMIN, UserRole.HOSPITAL_ADMIN))],
)
async def export_audit_csv(
    patient_id: Optional[UUID] = Query(None),
    user_id: Optional[UUID] = Query(None),
    action: Optional[str] = Query(None),
    resource_type: Optional[str] = Query(None),
    date_from: Optional[datetime] = Query(None),
    date_to: Optional[datetime] = Query(None),
    limit: int = Query(500, ge=1, le=5000),
    svc: AuditService = Depends(_svc),
):
    filters = AuditQueryFilter(
        patient_id=patient_id,
        user_id=user_id,
        action=action,
        resource_type=resource_type,
        date_from=date_from,
        date_to=date_to,
        limit=limit,
        offset=0,
    )
    csv_content = await svc.export_logs_csv(filters)
    return Response(
        content=csv_content,
        media_type="text/csv",
        headers={"Content-Disposition": f"attachment; filename=audit_export_{datetime.utcnow().strftime('%Y%m%d%H%M%S')}.csv"},
    )

