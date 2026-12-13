"""
Centralized Policy Decision Point (PDP) for PHI access control.

Evaluates whether a UserContext is authorized to access a patient's records
based on:
1. Self-access (PATIENT accessing their own patient_profile)
2. Caregiver proxy delegation (PATIENT with active non-expired consent_type='caregiver')
3. Active patient consent (patient_schema.consents or abdm_schema.consent_artifacts)
   with stigma-safe excluded_categories, hi_types, and date_range_from/to scoping
4. Break-glass emergency access (mandatory justification, bypasses category filters with audit)
5. Tenant-scoped clinical/admin staff access
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import text

from ccip_shared.schemas import UserContext, UserRole


SENSITIVITY_CATEGORY_TAXONOMY: dict[str, dict[str, tuple[str, ...]]] = {
    "mental_health": {
        "icd10_prefixes": ("F0", "F1", "F2", "F3", "F4", "F5", "F6", "F7", "F8", "F9"),
        "keywords": (
            "depression", "anxiety", "bipolar", "schizophrenia", "psychiatr",
            "psychosis", "ptsd", "ocd", "substance use", "sertraline", "escitalopram",
            "fluoxetine", "olanzapine", "risperidone", "lithium",
        ),
    },
    "hiv_sti": {
        "icd10_prefixes": (
            "B20", "B21", "B22", "B23", "B24",
            "A50", "A51", "A52", "A53", "A54", "A55", "A56", "A57", "A58", "A59", "A60", "A63", "A64",
        ),
        "keywords": (
            "hiv", "aids", "antiretroviral", "tenofovir", "efavirenz", "dolutegravir",
            "syphilis", "gonorrhea", "chlamydia", "cd4", "viral load",
        ),
    },
    "tuberculosis": {
        "icd10_prefixes": ("A15", "A16", "A17", "A18", "A19"),
        "keywords": (
            "tuberculosis", "mycobacterium", "sputum afb", "rifampicin",
            "isoniazid", "ethambutol", "pyrazinamide", "dots", "mtb",
        ),
    },
    "reproductive_obgyn": {
        "icd10_prefixes": (
            "O0", "O1", "O2", "O3", "O4", "O6", "O7", "O8", "O9",
            "Z30", "Z31", "Z32", "Z33", "Z34", "Z35", "Z36", "Z37",
        ),
        "keywords": (
            "pregnancy", "obstetric", "abortion", "miscarriage", "contracept",
            "gestational", "antenatal", "postpartum", "gynecolog",
        ),
    },
}


def classify_sensitivity_category(code: str | None = None, text_blob: str | None = None) -> str | None:
    """Classify a clinical resource/entity into a stigma-sensitive category if applicable."""
    norm_code = (code or "").strip().upper()
    norm_text = (text_blob or "").strip().lower()
    for category, rules in SENSITIVITY_CATEGORY_TAXONOMY.items():
        if norm_code and any(norm_code.startswith(pfx) for pfx in rules["icd10_prefixes"]):
            return category
        if norm_text and any(kw in norm_text for kw in rules["keywords"]):
            return category
    return None


@dataclass
class ConsentScope:
    """Granular stigma-safe & time-bounded filtering scope from active consent."""

    date_from: str | None = None
    date_to: str | None = None
    allowed_hi_types: list[str] = field(default_factory=list)
    excluded_categories: list[str] = field(default_factory=list)
    is_caregiver: bool = False

    def is_item_allowed(
        self,
        *,
        code: str | None = None,
        text_blob: str | None = None,
        sensitivity_category: str | None = None,
        hi_type: str | None = None,
        recorded_at: str | datetime | None = None,
    ) -> bool:
        cat = sensitivity_category or classify_sensitivity_category(code, text_blob)
        if cat and cat in set(self.excluded_categories):
            return False
        if self.allowed_hi_types and hi_type and hi_type not in self.allowed_hi_types:
            return False
        if recorded_at and (self.date_from or self.date_to):
            rec_iso = recorded_at.isoformat() if isinstance(recorded_at, datetime) else str(recorded_at)
            rec_day = rec_iso[:10]
            if self.date_from and rec_day < str(self.date_from)[:10]:
                return False
            if self.date_to and rec_day > str(self.date_to)[:10]:
                return False
        return True


@dataclass
class AccessDecision:
    allowed: bool
    reason: str
    via: str  # "self" | "caregiver_delegation" | "consent" | "break_glass" | "staff_treatment" | "denied"
    break_glass: bool = False
    scope: ConsentScope | None = None


def _parse_json_list(val: Any) -> list[str]:
    if not val:
        return []
    if isinstance(val, list):
        return [str(x) for x in val if x]
    if isinstance(val, str):
        try:
            loaded = json.loads(val)
            if isinstance(loaded, list):
                return [str(x) for x in loaded if x]
        except Exception:
            return []
    return []


def _to_iso_or_none(val: Any) -> str | None:
    if val is None:
        return None
    return val.isoformat() if isinstance(val, datetime) else str(val)


async def _find_matching_consent_scope(
    db: Any,
    patient_id: UUID,
    tenant_id: UUID,
    *,
    granted_to_user_id: UUID | None = None,
    consent_type_filter: str | None = None,
) -> ConsentScope | None:
    """Return ConsentScope for the most recent active non-expired consent, or None."""
    params: dict[str, Any] = {"pid": str(patient_id), "tid": str(tenant_id)}
    sqlite_params: dict[str, Any] = {"pid_hex": patient_id.hex, "tid_hex": tenant_id.hex}

    user_clause = ""
    sqlite_user_clause = ""
    if granted_to_user_id is not None:
        params["uid"] = str(granted_to_user_id)
        sqlite_params["uid_hex"] = granted_to_user_id.hex
        if consent_type_filter == "caregiver":
            user_clause = "AND granted_to_user_id = :uid "
            sqlite_user_clause = "AND REPLACE(granted_to_user_id, '-', '') = :uid_hex "
        else:
            user_clause = "AND (granted_to_user_id IS NULL OR granted_to_user_id = :uid) "
            sqlite_user_clause = (
                "AND (granted_to_user_id IS NULL OR REPLACE(granted_to_user_id, '-', '') = :uid_hex) "
            )

    type_clause = ""
    if consent_type_filter:
        params["ctype"] = consent_type_filter
        sqlite_params["ctype"] = consent_type_filter
        type_clause = "AND consent_type = :ctype "

    queries = [
        (
            "SELECT date_range_from, date_range_to, hi_types, excluded_categories, consent_type "
            "FROM patient_schema.consents "
            "WHERE patient_id = :pid AND tenant_id = :tid "
            f"{user_clause}{type_clause}"
            "AND status = 'granted' "
            "AND (expiry_at IS NULL OR expiry_at > NOW()) "
            "ORDER BY created_at DESC LIMIT 1",
            params,
            "patient_pg",
        ),
        (
            "SELECT date_range_from, date_range_to, hi_types, excluded_categories, consent_type "
            "FROM consents "
            "WHERE REPLACE(patient_id, '-', '') = :pid_hex "
            "AND REPLACE(tenant_id, '-', '') = :tid_hex "
            f"{sqlite_user_clause}{type_clause}"
            "AND status = 'granted' "
            "AND (expiry_at IS NULL OR expiry_at > CURRENT_TIMESTAMP) "
            "ORDER BY created_at DESC LIMIT 1",
            sqlite_params,
            "patient_sqlite",
        ),
        (
            "SELECT date_range_from, date_range_to, hi_types, excluded_categories, 'abdm' as consent_type "
            "FROM abdm_schema.consent_artifacts "
            "WHERE patient_id = :pid AND tenant_id = :tid "
            "AND status = 'GRANTED' "
            "AND (expires_at IS NULL OR expires_at > NOW()) "
            "LIMIT 1",
            {"pid": str(patient_id), "tid": str(tenant_id)},
            "abdm",
        ),
    ]

    for sql, qparams, kind in queries:
        if consent_type_filter == "caregiver" and kind == "abdm":
            continue
        try:
            res = await db.execute(text(sql), qparams)
        except Exception:
            # Fallback query without excluded_categories column if running against un-migrated schema
            if kind in ("patient_pg", "patient_sqlite"):
                table = "patient_schema.consents" if kind == "patient_pg" else "consents"
                pid_expr = "patient_id = :pid AND tenant_id = :tid" if kind == "patient_pg" else "REPLACE(patient_id, '-', '') = :pid_hex AND REPLACE(tenant_id, '-', '') = :tid_hex"
                u_expr = user_clause if kind == "patient_pg" else sqlite_user_clause
                now_expr = "NOW()" if kind == "patient_pg" else "CURRENT_TIMESTAMP"
                try:
                    fallback_sql = (
                        f"SELECT 1 FROM {table} WHERE {pid_expr} {u_expr}{type_clause}"
                        f"AND status = 'granted' AND (expiry_at IS NULL OR expiry_at > {now_expr}) LIMIT 1"
                    )
                    res2 = await db.execute(text(fallback_sql), qparams)
                    if res2.first():
                        return ConsentScope(is_caregiver=(consent_type_filter == "caregiver"))
                except Exception:
                    continue
            continue

        row = res.first()
        if not row:
            continue
        if len(row) < 5:
            if consent_type_filter == "caregiver":
                continue
            return ConsentScope()
        return ConsentScope(
            date_from=_to_iso_or_none(row[0]),
            date_to=_to_iso_or_none(row[1]),
            allowed_hi_types=_parse_json_list(row[2]),
            excluded_categories=_parse_json_list(row[3]),
            is_caregiver=(str(row[4]) == "caregiver"),
        )
    return None


async def has_active_consent(
    db: Any,
    patient_id: UUID,
    tenant_id: UUID,
    *,
    granted_to_user_id: UUID | None = None,
    consent_type: str | None = None,
) -> bool:
    """Check whether at least one non-expired granted consent exists for the patient."""
    scope = await _find_matching_consent_scope(
        db,
        patient_id,
        tenant_id,
        granted_to_user_id=granted_to_user_id,
        consent_type_filter=consent_type,
    )
    return scope is not None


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
        row = None
        for tbl in ("patient_schema.patient_profiles", "patient_profiles"):
            try:
                res = await db.execute(
                    text(
                        f"SELECT id FROM {tbl} "
                        "WHERE user_id = :uid AND tenant_id = :tid LIMIT 1"
                    ),
                    {"uid": str(user.user_id), "tid": str(user.tenant_id)},
                )
                row = res.first()
                break
            except Exception:
                continue
        if row and str(row[0]) == str(patient_id):
            return AccessDecision(allowed=True, reason="Patient self-access", via="self")

        # Check expiring caregiver delegation consent granted to this user
        caregiver_scope = await _find_matching_consent_scope(
            db,
            patient_id,
            user.tenant_id,
            granted_to_user_id=user.user_id,
            consent_type_filter="caregiver",
        )
        if caregiver_scope is not None:
            return AccessDecision(
                allowed=True,
                reason="Authorized caregiver proxy delegation",
                via="caregiver_delegation",
                scope=caregiver_scope,
            )

        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Patients can only access their own clinical records or actively delegated dependents",
        )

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
            scope=None,  # Emergency break-glass overrides stigma category exclusions with audit logging
        )

    scope = await _find_matching_consent_scope(
        db,
        patient_id,
        user.tenant_id,
        granted_to_user_id=user.user_id if role_val == UserRole.PHYSICIAN.value else None,
    )
    if scope is not None:
        return AccessDecision(
            allowed=True,
            reason=f"Active consent verified for purpose={purpose}",
            via="consent",
            scope=scope,
        )

    if require_explicit_consent and role_val == UserRole.PHYSICIAN.value:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="No active patient consent found; provide break_glass_reason for emergency access",
        )

    return AccessDecision(
        allowed=True,
        reason=f"Tenant-scoped {role_val} access (purpose={purpose})",
        via="staff_treatment",
    )
