"""
Centralized Policy Decision Point (PDP) for PHI access control.

Evaluates whether a UserContext is authorized to access a patient's records
based on:
1. Self-access (PATIENT accessing their own patient_profile)
2. Active patient consent (patient_schema.consents or abdm_schema.consent_artifacts)
3. Break-glass emergency access (mandatory justification)
4. Tenant-scoped clinical/admin staff access
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import text

from ccip_shared.schemas import UserContext, UserRole


@dataclass
class AccessDecision:
    allowed: bool
    reason: str
    via: str  # "self" | "consent" | "break_glass" | "staff_treatment" | "denied"
    break_glass: bool = False


async def has_active_consent(db: Any, patient_id: UUID, tenant_id: UUID) -> bool:
    """Check whether at least one non-expired granted consent exists for the patient."""
    try:
        res = await db.execute(
            text(
                "SELECT 1 FROM patient_schema.consents "
                "WHERE patient_id = :pid AND tenant_id = :tid "
                "AND status = 'granted' "
                "AND (expires_at IS NULL OR expires_at > NOW()) "
                "LIMIT 1"
            ),
            {"pid": str(patient_id), "tid": str(tenant_id)},
        )
        if res.first():
            return True
    except Exception:
        pass

    try:
        res = await db.execute(
            text(
                "SELECT 1 FROM abdm_schema.consent_artifacts "
                "WHERE patient_id = :pid AND tenant_id = :tid "
                "AND status = 'GRANTED' "
                "AND (date_to IS NULL OR date_to > NOW()) "
                "LIMIT 1"
            ),
            {"pid": str(patient_id), "tid": str(tenant_id)},
        )
        if res.first():
            return True
    except Exception:
        pass

    return False


async def evaluate_patient_access(
    db: Any,
    user: UserContext,
    patient_id: UUID,
    *,
    purpose: str = "TREATMENT",
    break_glass_reason: str | None = None,
    require_explicit_consent: bool = False,
) -> AccessDecision:
    """
    Evaluate PHI access for `user` targeting `patient_id`.
    Raises HTTP 403 on denial.
    """
    if user.role == UserRole.PATIENT:
        res = await db.execute(
            text(
                "SELECT id FROM patient_schema.patient_profiles "
                "WHERE user_id = :uid AND tenant_id = :tid LIMIT 1"
            ),
            {"uid": str(user.user_id), "tid": str(user.tenant_id)},
        )
        row = res.first()
        if not row or str(row[0]) != str(patient_id):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Patients can only access their own clinical records",
            )
        return AccessDecision(allowed=True, reason="Patient self-access", via="self")

    if user.role not in (UserRole.PHYSICIAN, UserRole.HOSPITAL_ADMIN, UserRole.ADMIN):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Role '{user.role}' is not authorized to access patient records",
        )

    if break_glass_reason and break_glass_reason.strip():
        return AccessDecision(
            allowed=True,
            reason=f"Break-glass emergency access: {break_glass_reason.strip()[:200]}",
            via="break_glass",
            break_glass=True,
        )

    if await has_active_consent(db, patient_id, user.tenant_id):
        return AccessDecision(
            allowed=True,
            reason=f"Active consent verified for purpose={purpose}",
            via="consent",
        )

    if require_explicit_consent and user.role == UserRole.PHYSICIAN:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="No active patient consent found; provide break_glass_reason for emergency access",
        )

    return AccessDecision(
        allowed=True,
        reason=f"Tenant-scoped {user.role.value} access (purpose={purpose})",
        via="staff_treatment",
    )
