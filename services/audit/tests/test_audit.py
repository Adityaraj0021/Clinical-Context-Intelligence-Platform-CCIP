"""
Audit Service — Unit Tests

Tests for immutable append-only event ingestion, multi-field filtering,
patient disclosure summaries, and compliance report compilation.
"""

import uuid
from datetime import datetime, timezone, timedelta
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.schemas import LogEventRequest, AuditQueryFilter, ComplianceReportRequest
from app.service import AuditService

TENANT_ID = uuid.uuid4()
PATIENT_ID = uuid.uuid4()
USER_ID = uuid.uuid4()


class TestAuditService:
    @pytest.fixture
    def mock_db(self):
        db = AsyncMock()
        db.add = MagicMock()
        db.commit = AsyncMock()
        db.refresh = AsyncMock()
        db.execute = AsyncMock()
        return db

    @pytest.mark.asyncio
    async def test_log_event_append_only(self, mock_db):
        svc = AuditService(
            db=mock_db,
            tenant_id=TENANT_ID,
            user_id=USER_ID,
            user_role="physician",
        )
        req = LogEventRequest(
            patient_id=PATIENT_ID,
            action="READ",
            resource_type="FHIRResource",
            resource_id="diagnostic-report-01",
            purpose="TREATMENT",
            details={"notes": "reviewed prior to consultation"},
        )

        entry = await svc.log_event(
            req, ip_address="192.168.1.100", user_agent="Mozilla/5.0"
        )

        assert entry.tenant_id == TENANT_ID
        assert entry.user_id == USER_ID
        assert entry.patient_id == PATIENT_ID
        assert entry.action == "READ"
        assert entry.ip_address == "192.168.1.100"
        mock_db.add.assert_called_once()
        mock_db.commit.assert_called_once()

    @pytest.mark.asyncio
    async def test_query_logs_filtered(self, mock_db):
        svc = AuditService(db=mock_db, tenant_id=TENANT_ID, user_id=USER_ID)

        # Mock count result
        mock_count_res = MagicMock()
        mock_count_res.scalar = MagicMock(return_value=1)

        # Mock query results
        mock_item = MagicMock()
        mock_item.id = uuid.uuid4()
        mock_item.action = "READ"
        mock_query_res = MagicMock()
        mock_query_res.scalars = MagicMock(return_value=MagicMock(all=MagicMock(return_value=[mock_item])))

        mock_db.execute = AsyncMock(side_effect=[mock_count_res, mock_query_res])

        filters = AuditQueryFilter(
            patient_id=PATIENT_ID,
            action="READ",
            limit=20,
            offset=0,
        )
        items, total = await svc.query_logs(filters)

        assert total == 1
        assert len(items) == 1
        assert items[0].action == "READ"

    @pytest.mark.asyncio
    async def test_export_csv(self, mock_db):
        svc = AuditService(db=mock_db, tenant_id=TENANT_ID, user_id=USER_ID)

        # Mock item
        mock_item = MagicMock()
        mock_item.id = uuid.uuid4()
        mock_item.created_at = datetime.now(timezone.utc)
        mock_item.user_id = USER_ID
        mock_item.user_role = "physician"
        mock_item.action = "READ"
        mock_item.resource_type = "Patient"
        mock_item.resource_id = "p-123"
        mock_item.patient_id = PATIENT_ID
        mock_item.purpose = "TREATMENT"
        mock_item.ip_address = "127.0.0.1"

        with patch.object(svc, "query_logs", AsyncMock(return_value=([mock_item], 1))):
            csv_str = await svc.export_logs_csv(AuditQueryFilter())

            assert "Event ID" in csv_str
            assert "Timestamp" in csv_str
            assert "READ" in csv_str
            assert str(USER_ID) in csv_str

    def test_audit_log_immutability_listeners(self):
        """AUD-01: AuditLog raises ValueError on update/delete ORM events."""
        from app.models import AuditLog, _prevent_audit_log_update, _prevent_audit_log_delete

        dummy = AuditLog(tenant_id=TENANT_ID, user_id=USER_ID, action="READ", resource_type="Patient")
        with pytest.raises(ValueError, match="immutable"):
            _prevent_audit_log_update(None, None, dummy)
        with pytest.raises(ValueError, match="immutable"):
            _prevent_audit_log_delete(None, None, dummy)

