"""
Audit Service — Business Logic

Immutable append-only audit logging, multi-parameter filtering,
HIPAA/GDPR compliance reporting, and CSV export.
"""

import io
import csv
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple
from uuid import UUID

from sqlalchemy import select, func, desc, and_
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AuditLog, ComplianceReport
from app.schemas import (
    LogEventRequest,
    AuditQueryFilter,
    ComplianceReportRequest,
    PatientAccessSummary,
)
from ccip_shared.logging import get_logger

logger = get_logger(__name__)


class AuditService:
    def __init__(
        self,
        db: AsyncSession,
        tenant_id: UUID,
        user_id: Optional[UUID] = None,
        user_role: Optional[str] = None,
    ):
        self.db = db
        self.tenant_id = tenant_id
        self.user_id = user_id
        self.user_role = user_role

    # =========================================================================
    # Append-Only Event Ingestion
    # =========================================================================

    async def log_event(
        self,
        req: LogEventRequest,
        ip_address: Optional[str] = None,
        user_agent: Optional[str] = None,
    ) -> AuditLog:
        """
        Appends an immutable audit log entry.
        """
        entry = AuditLog(
            tenant_id=self.tenant_id,
            patient_id=req.patient_id,
            user_id=self.user_id,
            user_role=self.user_role or "system",
            action=req.action.upper(),
            resource_type=req.resource_type,
            resource_id=req.resource_id,
            purpose=req.purpose.upper(),
            ip_address=ip_address,
            user_agent=user_agent,
            details=req.details or {},
            created_at=datetime.now(timezone.utc),
        )
        self.db.add(entry)
        await self.db.commit()
        await self.db.refresh(entry)
        return entry

    # =========================================================================
    # Multi-Filter Query Engine
    # =========================================================================

    async def query_logs(self, filters: AuditQueryFilter) -> Tuple[List[AuditLog], int]:
        """
        Queries audit logs with multi-field filtering and pagination.
        """
        conditions = [AuditLog.tenant_id == self.tenant_id]

        if filters.patient_id:
            conditions.append(AuditLog.patient_id == filters.patient_id)
        if filters.user_id:
            conditions.append(AuditLog.user_id == filters.user_id)
        if filters.action:
            conditions.append(AuditLog.action == filters.action.upper())
        if filters.resource_type:
            conditions.append(AuditLog.resource_type == filters.resource_type)
        if filters.date_from:
            conditions.append(AuditLog.created_at >= filters.date_from)
        if filters.date_to:
            conditions.append(AuditLog.created_at <= filters.date_to)

        where_clause = and_(*conditions)

        # Count total matching
        count_stmt = select(func.count(AuditLog.id)).where(where_clause)
        total_res = await self.db.execute(count_stmt)
        total = total_res.scalar() or 0

        # Query page
        stmt = (
            select(AuditLog)
            .where(where_clause)
            .order_by(desc(AuditLog.created_at))
            .limit(filters.limit)
            .offset(filters.offset)
        )
        result = await self.db.execute(stmt)
        items = list(result.scalars().all())

        return items, total

    # =========================================================================
    # Patient Access Summary (GDPR / HIPAA disclosures)
    # =========================================================================

    async def get_patient_access_summary(self, patient_id: UUID) -> PatientAccessSummary:
        """
        Summarizes all access events for a patient record:
        - Total access count
        - Number of distinct clinicians/users
        - Breakdown by role
        - Last access timestamp
        """
        base_cond = and_(
            AuditLog.tenant_id == self.tenant_id,
            AuditLog.patient_id == patient_id,
        )

        # Total accesses
        total_stmt = select(func.count(AuditLog.id)).where(base_cond)
        total_res = await self.db.execute(total_stmt)
        total_count = total_res.scalar() or 0

        # Distinct users
        dist_stmt = select(func.count(func.distinct(AuditLog.user_id))).where(base_cond)
        dist_res = await self.db.execute(dist_stmt)
        distinct_users = dist_res.scalar() or 0

        # Breakdown by user_role
        role_stmt = (
            select(AuditLog.user_role, func.count(AuditLog.id))
            .where(base_cond)
            .group_by(AuditLog.user_role)
        )
        role_res = await self.db.execute(role_stmt)
        access_by_role = {r[0] or "unknown": r[1] for r in role_res.all()}

        # Last accessed timestamp
        last_stmt = select(func.max(AuditLog.created_at)).where(base_cond)
        last_res = await self.db.execute(last_stmt)
        last_accessed_at = last_res.scalar()

        return PatientAccessSummary(
            patient_id=patient_id,
            total_access_count=total_count,
            distinct_users_count=distinct_users,
            access_by_role=access_by_role,
            last_accessed_at=last_accessed_at,
        )

    # =========================================================================
    # Compliance Reporting & Export
    # =========================================================================

    async def generate_compliance_report(self, req: ComplianceReportRequest) -> ComplianceReport:
        """
        Compiles audit records over a date range into a formal compliance report.
        """
        where_cond = and_(
            AuditLog.tenant_id == self.tenant_id,
            AuditLog.created_at >= req.date_from,
            AuditLog.created_at <= req.date_to,
        )

        # Total events
        count_stmt = select(func.count(AuditLog.id)).where(where_cond)
        count_res = await self.db.execute(count_stmt)
        total_events = count_res.scalar() or 0

        # Actions breakdown
        action_stmt = (
            select(AuditLog.action, func.count(AuditLog.id))
            .where(where_cond)
            .group_by(AuditLog.action)
        )
        action_res = await self.db.execute(action_stmt)
        action_breakdown = {r[0]: r[1] for r in action_res.all()}

        # Purpose breakdown
        purpose_stmt = (
            select(AuditLog.purpose, func.count(AuditLog.id))
            .where(where_cond)
            .group_by(AuditLog.purpose)
        )
        purpose_res = await self.db.execute(purpose_stmt)
        purpose_breakdown = {r[0]: r[1] for r in purpose_res.all()}

        summary_data = {
            "action_breakdown": action_breakdown,
            "purpose_breakdown": purpose_breakdown,
            "audit_period": {
                "from": req.date_from.isoformat(),
                "to": req.date_to.isoformat(),
            },
        }

        report = ComplianceReport(
            tenant_id=self.tenant_id,
            report_type=req.report_type,
            generated_by=self.user_id,
            date_from=req.date_from,
            date_to=req.date_to,
            total_events=total_events,
            summary_data=summary_data,
            created_at=datetime.now(timezone.utc),
        )
        self.db.add(report)
        await self.db.commit()
        await self.db.refresh(report)
        return report

    async def export_logs_csv(self, filters: AuditQueryFilter) -> str:
        """
        Exports audit records as an RFC-4180 compliant CSV string.
        """
        items, _ = await self.query_logs(filters)

        output = io.StringIO()
        writer = csv.writer(output)
        writer.writerow([
            "Event ID", "Timestamp (UTC)", "User ID", "User Role",
            "Action", "Resource Type", "Resource ID", "Patient ID",
            "Purpose", "IP Address"
        ])

        for item in items:
            writer.writerow([
                str(item.id),
                item.created_at.isoformat(),
                str(item.user_id),
                item.user_role or "",
                item.action,
                item.resource_type,
                item.resource_id or "",
                str(item.patient_id) if item.patient_id else "",
                item.purpose,
                item.ip_address or "",
            ])

        return output.getvalue()

