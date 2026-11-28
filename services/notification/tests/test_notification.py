"""
Notification Service — Unit Tests

Tests for template rendering, multi-channel dispatch, user preferences suppression,
and history tracking.
"""

import uuid
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.schemas import SendNotificationRequest, TemplateCreate, UserPreferenceUpdate
from app.templates import TemplateEngine
from app.service import NotificationService

TENANT_ID = uuid.uuid4()
USER_ID = uuid.uuid4()


# ---------------------------------------------------------------------------
# Template Engine Tests
# ---------------------------------------------------------------------------

class TestTemplateEngine:
    def test_render_clinical_alert_template(self):
        data = {
            "physician_name": "Sharma",
            "patient_name": "Rohan Verma",
            "patient_id": "P-101",
            "alert_type": "Critical Medication Conflict",
            "description": "Metformin contraindication with acute renal failure",
            "recommended_action": "Discontinue Metformin immediately",
        }
        subj, body = TemplateEngine.render("CLINICAL_ALERT", data)
        assert "CRITICAL ALERT" in subj
        assert "Rohan Verma" in subj
        assert "Metformin contraindication" in body
        assert "Discontinue Metformin immediately" in body

    def test_render_custom_template(self):
        subj, body = TemplateEngine.render(
            template_code=None,
            template_data={"name": "Alice", "date": "tomorrow"},
            custom_subject="Appointment reminder for {{ name }}",
            custom_body="Your visit is scheduled for {{ date }}.",
        )
        assert subj == "Appointment reminder for Alice"
        assert body == "Your visit is scheduled for tomorrow."


# ---------------------------------------------------------------------------
# Service Logic Tests
# ---------------------------------------------------------------------------

class TestNotificationService:
    @pytest.fixture
    def mock_db(self):
        db = AsyncMock()
        db.add = MagicMock()
        db.commit = AsyncMock()
        db.refresh = AsyncMock()
        db.execute = AsyncMock()
        return db

    @pytest.mark.asyncio
    async def test_send_email_notification_delivered(self, mock_db):
        svc = NotificationService(db=mock_db, tenant_id=TENANT_ID, user_id=USER_ID)
        svc.email_provider.send = AsyncMock(return_value={"status": "DELIVERED", "provider": "mock"})

        # Mock user preferences (allowed)
        mock_res = MagicMock()
        mock_pref = MagicMock()
        mock_pref.email_enabled = True
        mock_res.scalar_one_or_none = MagicMock(return_value=mock_pref)
        mock_db.execute = AsyncMock(return_value=mock_res)

        req = SendNotificationRequest(
            recipient_id=USER_ID,
            channel="email",
            recipient_address="doctor@hospital.org",
            subject="Patient Alert",
            message="Lab results abnormal",
        )

        notif = await svc.send_notification(req)

        assert notif.status == "DELIVERED"
        assert notif.channel == "email"
        svc.email_provider.send.assert_called_once()
        assert mock_db.add.call_count >= 2  # Notification + DeliveryLog
        assert mock_db.commit.call_count >= 2

    @pytest.mark.asyncio
    async def test_send_sms_notification_suppressed_by_preference(self, mock_db):
        svc = NotificationService(db=mock_db, tenant_id=TENANT_ID, user_id=USER_ID)
        svc.sms_provider.send = AsyncMock()

        # Mock user preferences: SMS disabled
        mock_res = MagicMock()
        mock_pref = MagicMock()
        mock_pref.sms_enabled = False
        mock_res.scalar_one_or_none = MagicMock(return_value=mock_pref)
        mock_db.execute = AsyncMock(return_value=mock_res)

        req = SendNotificationRequest(
            recipient_id=USER_ID,
            channel="sms",
            recipient_address="+919876543210",
            message="Your appointment is confirmed",
        )

        notif = await svc.send_notification(req)

        assert notif.status == "SUPPRESSED"
        svc.sms_provider.send.assert_not_called()

    @pytest.mark.asyncio
    async def test_create_template(self, mock_db):
        svc = NotificationService(db=mock_db, tenant_id=TENANT_ID)
        req = TemplateCreate(
            template_code="TEST_TMPL",
            channel="email",
            subject_template="Hello {{ name }}",
            body_template="Content: {{ content }}",
            description="Test template",
        )

        tmpl = await svc.create_template(req)

        assert tmpl.template_code == "TEST_TMPL"
        assert tmpl.channel == "email"
        mock_db.add.assert_called_once()
        mock_db.commit.assert_called_once()

