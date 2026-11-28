"""
Notification Service — API Router
"""

from typing import List, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.service import NotificationService
from app.schemas import (
    SendNotificationRequest,
    NotificationResponse,
    TemplateCreate,
    TemplateResponse,
    UserPreferenceUpdate,
    UserPreferenceResponse,
)
from shared.ccip_shared.auth import get_current_user, CurrentUser
from shared.ccip_shared.logging import get_logger

logger = get_logger(__name__)

router = APIRouter(prefix="/api/v1/notifications", tags=["Notification Service"])


def _svc(
    db: AsyncSession = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_user),
) -> NotificationService:
    return NotificationService(
        db=db,
        tenant_id=current_user.tenant_id,
        user_id=current_user.user_id,
    )


# ---------------------------------------------------------------------------
# Notification Dispatch
# ---------------------------------------------------------------------------

@router.post(
    "/send",
    response_model=NotificationResponse,
    summary="Dispatch email, SMS, or push notification",
)
async def send_notification(
    req: SendNotificationRequest,
    svc: NotificationService = Depends(_svc),
):
    try:
        notif = await svc.send_notification(req)
        return NotificationResponse(
            notification_id=notif.id,
            status=notif.status,
            channel=notif.channel,
            recipient=notif.recipient_address,
            sent_at=notif.sent_at,
            message="Notification processed successfully",
        )
    except Exception as e:
        logger.error(f"Failed to send notification: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Notification dispatch failed: {str(e)}",
        )


# ---------------------------------------------------------------------------
# Templates Management
# ---------------------------------------------------------------------------

@router.post(
    "/templates",
    response_model=TemplateResponse,
    summary="Create a custom notification template",
)
async def create_template(
    req: TemplateCreate,
    svc: NotificationService = Depends(_svc),
):
    try:
        tmpl = await svc.create_template(req)
        return tmpl
    except Exception as e:
        logger.error(f"Failed to create template: {e}")
        raise HTTPException(status_code=400, detail=str(e))


@router.get(
    "/templates",
    response_model=List[TemplateResponse],
    summary="List notification templates",
)
async def list_templates(
    svc: NotificationService = Depends(_svc),
):
    return await svc.list_templates()


# ---------------------------------------------------------------------------
# User Preferences
# ---------------------------------------------------------------------------

@router.get(
    "/preferences/{user_id}",
    response_model=UserPreferenceResponse,
    summary="Get user notification channel preferences",
)
async def get_preferences(
    user_id: UUID,
    svc: NotificationService = Depends(_svc),
):
    return await svc.get_user_preferences(user_id)


@router.put(
    "/preferences/{user_id}",
    response_model=UserPreferenceResponse,
    summary="Update user notification channel preferences",
)
async def update_preferences(
    user_id: UUID,
    req: UserPreferenceUpdate,
    svc: NotificationService = Depends(_svc),
):
    return await svc.update_user_preferences(user_id, req)


# ---------------------------------------------------------------------------
# Audit History
# ---------------------------------------------------------------------------

@router.get(
    "/history",
    summary="Audit log of sent notifications",
)
async def get_notification_history(
    recipient_id: Optional[UUID] = Query(None),
    limit: int = Query(50, ge=1, le=200),
    svc: NotificationService = Depends(_svc),
):
    notifs = await svc.get_history(recipient_id=recipient_id, limit=limit)
    return {
        "items": [
            {
                "id": str(n.id),
                "channel": n.channel,
                "recipient": n.recipient_address,
                "priority": n.priority,
                "status": n.status,
                "subject": n.subject,
                "sent_at": n.sent_at.isoformat() if n.sent_at else None,
                "created_at": n.created_at.isoformat(),
            }
            for n in notifs
        ],
        "total": len(notifs),
    }

