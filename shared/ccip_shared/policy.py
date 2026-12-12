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


async def has_active_consent(
    db: Any,
    patient_id: UUID,
    tenant_id: UUID,
    *,
    granted_to_user_id: UUID | None = None,
) -> bool:
    """Check whether at least one non-expired granted consent exists for the patient."""
    params: dict[str, Any] = {"pid": str(patient_id), "tid": str(tenant_id)}
    sqlite_params: dict[str, Any] = {"pid_hex": patient_id.hex, "tid_hex": tenant_id.hex}
    user_clause = ""
    sqlite_user_clause = ""
    if granted_to_user_id is not None:
        params["uid"] = str(granted_to_user_id)
        sqlite_params["uid_hex"] = granted_to_user_id.hex
        user_clause = "AND (granted_to_user_id IS NULL OR granted_to_user_id = :uid) "
        sqlite_user_clause = (
            "AND (granted_to_user_id IS NULL OR REPLACE(granted_to_user_id, '-', '') = :uid_hex) "
        )

    queries = [
        (
            "SELECT 1 FROM patient_schema.consents "
            "WHERE patient_id = :pid AND tenant_id = :tid "
            f"{user_clause}"
            "AND status = 'granted' "
            "AND (expiry_at IS NULL OR expiry_at > NOW()) "
            "LIMIT 1",
            params,
        ),
        (
            "SELECT 1 FROM consents "
            "WHERE REPLACE(patient_id, '-', '') = :pid_hex "
            "AND REPLACE(tenant_id, '-', '') = :tid_hex "
            f"{sqlite_user_clause}"
            "AND status = 'granted' "
            "AND (expiry_at IS NULL OR expiry_at > CURRENT_TIMESTAMP) "
            "LIMIT 1",
            sqlite_params,
        ),
        (
            "SELECT 1 FROM abdm_schema.consent_artifacts "
            "WHERE patient_id = :pid AND tenant_id = :tid "
            "AND status = 'GRANTED' "
            "AND (date_to IS NULL OR date_to > NOW()) "
            "LIMIT 1",
            {"pid": str(patient_id), "tid": str(tenant_id)},
        ),
    ]
    for sql, qparams in queries:
        try:
            res = await db.execute(text(sql), qparams)
            if res.first():
                return True
        except Exception:
            continue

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
    role_val = user.role.value if hasattr(user.role, "value") else str(user.role)
    if role_val == UserRole.PATIENT.value:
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

    if role_val not in (UserRole.PHYSICIAN.value, UserRole.HOSPITAL_ADMIN.value, UserRole.ADMIN.value):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Role '{role_val}' is not authorized to access patient records",
        )

    if break_glass_reason and break_glass_reason.strip():
        return AccessDecision(
            allowed=True,
            reason=f"Break-glass emergency access: {break_glass_reason.strip()[:200]}",
            via="break_glass",
            break_glass=True,
        )

    if await has_active_consent(
        db, patient_id, user.tenant_id, granted_to_user_id=user.user_id if role_val == UserRole.PHYSICIAN.value else None
    ):
        return AccessDecision(
            allowed=True,
            reason=f"Active consent verified for purpose={purpose}",
            via="consent",
        )

    if require_explicit_consent and role_val == UserRole.PHYSICIAN.value:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="No active patient consent found; provide break_glass_reason for emergency access",
        )

    return AccessDecision(
        allowed=True,
        reason=f"Tenant-scoped {user.role.value} access (purpose={purpose})",
        via="staff_treatment",
    )
