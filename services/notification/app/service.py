"""
Notification Service — Business Logic

Handles channel routing, template rendering, preference enforcement,
provider dispatching, and audit logging.
"""

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from uuid import UUID

from sqlalchemy import select, update, desc
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Notification, NotificationTemplate, UserPreference, DeliveryLog
from app.providers import get_email_provider, get_sms_provider, get_push_provider
from app.templates import TemplateEngine
from app.schemas import (
    SendNotificationRequest,
    TemplateCreate,
    UserPreferenceUpdate,
)
from shared.ccip_shared.logging import get_logger

logger = get_logger(__name__)


class NotificationService:
    def __init__(self, db: AsyncSession, tenant_id: UUID, user_id: Optional[UUID] = None):
        self.db = db
        self.tenant_id = tenant_id
        self.user_id = user_id
        self.email_provider = get_email_provider()
        self.sms_provider = get_sms_provider()
        self.push_provider = get_push_provider()

    # =========================================================================
    # Dispatch Notifications
    # =========================================================================

    async def send_notification(self, req: SendNotificationRequest) -> Notification:
        """
        Processes and dispatches a notification:
        1. Checks user preferences (if recipient_id is provided)
        2. Renders template
        3. Dispatches via selected provider
        4. Logs delivery status
        """
        # 1. User Preference Check
        if req.recipient_id:
            allowed = await self._is_channel_allowed(req.recipient_id, req.channel)
            if not allowed:
                logger.info(f"Notification suppressed due to recipient preferences: {req.recipient_id} on {req.channel}")
                notif = Notification(
                    tenant_id=self.tenant_id,
                    recipient_id=req.recipient_id,
                    channel=req.channel,
                    recipient_address=req.recipient_address,
                    priority=req.priority,
                    status="SUPPRESSED",
                    subject=req.subject or "Suppressed",
                    body="Suppressed per user preferences",
                    template_code=req.template_code,
                    template_data=req.template_data,
                )
                self.db.add(notif)
                await self.db.commit()
                await self.db.refresh(notif)
                return notif

        # 2. Template Rendering
        custom_subj = req.subject
        custom_body = req.message

        # Check for DB template if available
        if req.template_code:
            db_template = await self._get_template_by_code(req.template_code)
            if db_template:
                custom_subj = custom_subj or db_template.subject_template
                custom_body = custom_body or db_template.body_template

        rendered_subj, rendered_body = TemplateEngine.render(
            template_code=req.template_code,
            template_data=req.template_data or {"message": req.message},
            custom_subject=custom_subj,
            custom_body=custom_body,
        )

        # 3. Create Notification Record
        notif = Notification(
            tenant_id=self.tenant_id,
            recipient_id=req.recipient_id,
            channel=req.channel,
            recipient_address=req.recipient_address,
            priority=req.priority,
            status="PENDING",
            template_code=req.template_code,
            subject=rendered_subj,
            body=rendered_body,
            template_data=req.template_data,
        )
        self.db.add(notif)
        await self.db.commit()
        await self.db.refresh(notif)

        # 4. Dispatch Provider
        provider_resp = {}
        delivery_status = "DELIVERED"
        error_msg = None

        try:
            if req.channel == "email":
                provider_resp = await self.email_provider.send(
                    req.recipient_address, rendered_subj, rendered_body
                )
            elif req.channel == "sms":
                provider_resp = await self.sms_provider.send(
                    req.recipient_address, rendered_body
                )
            elif req.channel == "push":
                provider_resp = await self.push_provider.send(
                    req.recipient_address, rendered_subj, rendered_body
                )
            else:
                delivery_status = "FAILED"
                error_msg = f"Unsupported channel: {req.channel}"

            if provider_resp.get("status") == "FAILED":
                delivery_status = "FAILED"
                error_msg = provider_resp.get("error", "Unknown provider delivery error")

        except Exception as e:
            logger.error(f"Notification dispatch exception: {e}")
            delivery_status = "FAILED"
            error_msg = str(e)

        # 5. Update Status & Log Delivery
        notif.status = delivery_status
        notif.sent_at = datetime.now(timezone.utc) if delivery_status == "DELIVERED" else None
        notif.error_message = error_msg

        delivery_log = DeliveryLog(
            tenant_id=self.tenant_id,
            notification_id=notif.id,
            channel=req.channel,
            recipient=req.recipient_address,
            status=delivery_status,
            provider_response=provider_resp,
        )
        self.db.add(delivery_log)
        await self.db.commit()
        await self.db.refresh(notif)

        return notif

    # =========================================================================
    # Preferences Management
    # =========================================================================

    async def get_user_preferences(self, user_id: UUID) -> UserPreference:
        stmt = select(UserPreference).where(
            UserPreference.tenant_id == self.tenant_id,
            UserPreference.user_id == user_id,
        )
        result = await self.db.execute(stmt)
        pref = result.scalar_one_or_none()
        if not pref:
            # Default preferences
            pref = UserPreference(
                tenant_id=self.tenant_id,
                user_id=user_id,
            )
            self.db.add(pref)
            await self.db.commit()
            await self.db.refresh(pref)
        return pref

    async def update_user_preferences(self, user_id: UUID, update_req: UserPreferenceUpdate) -> UserPreference:
        pref = await self.get_user_preferences(user_id)
        for key, val in update_req.dict().items():
            setattr(pref, key, val)
        await self.db.commit()
        await self.db.refresh(pref)
        return pref

    async def _is_channel_allowed(self, user_id: UUID, channel: str) -> bool:
        pref = await self.get_user_preferences(user_id)
        if channel == "email":
            return pref.email_enabled
        elif channel == "sms":
            return pref.sms_enabled
        elif channel == "push":
            return pref.push_enabled
        return True

    # =========================================================================
    # Templates Management
    # =========================================================================

    async def create_template(self, req: TemplateCreate) -> NotificationTemplate:
        tmpl = NotificationTemplate(
            tenant_id=self.tenant_id,
            template_code=req.template_code,
            channel=req.channel,
            subject_template=req.subject_template,
            body_template=req.body_template,
            description=req.description,
        )
        self.db.add(tmpl)
        await self.db.commit()
        await self.db.refresh(tmpl)
        return tmpl

    async def list_templates(self) -> List[NotificationTemplate]:
        stmt = select(NotificationTemplate).where(NotificationTemplate.tenant_id == self.tenant_id)
        result = await self.db.execute(stmt)
        return list(result.scalars().all())

    async def _get_template_by_code(self, template_code: str) -> Optional[NotificationTemplate]:
        stmt = select(NotificationTemplate).where(
            NotificationTemplate.tenant_id == self.tenant_id,
            NotificationTemplate.template_code == template_code,
        )
        result = await self.db.execute(stmt)
        return result.scalar_one_or_none()

    # =========================================================================
    # History
    # =========================================================================

    async def get_history(self, recipient_id: Optional[UUID] = None, limit: int = 50) -> List[Notification]:
        stmt = select(Notification).where(Notification.tenant_id == self.tenant_id)
        if recipient_id:
            stmt = stmt.where(Notification.recipient_id == recipient_id)
        stmt = stmt.order_by(desc(Notification.created_at)).limit(limit)
        result = await self.db.execute(stmt)
        return list(result.scalars().all())

