"""
Patient Identity Verification Gate

Ensures uploaded healthcare records belong to the target patient before
ingesting into PostgreSQL, MinIO, Neo4j, or Qdrant.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from shared.ccip_shared.errors import ConflictError, ForbiddenError, NotFoundError, ValidationError
from shared.ccip_shared.schemas import UserContext, UserRole

from app.document_parser import PatientIdentifiers


@dataclass
class VerificationResult:
    patient_id: uuid.UUID
    patient_name: str
    verification_status: str  # "verified" | "unverified"
    matched_fields: list[str]


async def resolve_target_patient(
    db: AsyncSession,
    user: UserContext,
    requested_patient_id: uuid.UUID | None,
) -> dict[str, Any]:
    """
    Resolve and authorize the target patient profile.
    - PATIENT role: always scoped to their own patient_profile (blocks targeting another patient).
    - PHYSICIAN / HOSPITAL_ADMIN: must specify patient_id within the same tenant.
    """
    if user.role == UserRole.PATIENT:
        row = (
            await db.execute(
                text(
                    "SELECT id, user_id, tenant_id, abha_number, first_name, last_name, date_of_birth "
                    "FROM patient_schema.patient_profiles WHERE user_id = :uid LIMIT 1"
                ),
                {"uid": str(user.user_id)},
            )
        ).mappings().first()
        if not row:
            raise NotFoundError("Patient profile not found for the logged-in user")
        if requested_patient_id and str(requested_patient_id) != str(row["id"]):
            raise ForbiddenError("Patients can only upload records to their own profile")
        return dict(row)

    if user.role not in (UserRole.PHYSICIAN, UserRole.HOSPITAL_ADMIN):
        raise ForbiddenError("Only patients, physicians, or hospital admins can upload clinical records")

    if not requested_patient_id:
        raise ValidationError("patient_id is required when uploading as a physician or hospital admin")

    row = (
        await db.execute(
            text(
                "SELECT id, user_id, tenant_id, abha_number, first_name, last_name, date_of_birth "
                "FROM patient_schema.patient_profiles WHERE id = :pid AND tenant_id = :tid LIMIT 1"
            ),
            {"pid": str(requested_patient_id), "tid": str(user.tenant_id)},
        )
    ).mappings().first()
    if not row:
        raise NotFoundError("Target patient profile not found in your organization/tenant")
    return dict(row)


async def check_cross_patient_duplicate(
    db: AsyncSession,
    sha256_hash: str,
    target_patient_id: uuid.UUID,
) -> None:
    """Block uploading the exact same file if it was already ingested for a different patient."""
    existing = (
        await db.execute(
            text(
                "SELECT metadata->>'patient_id' AS patient_id "
                "FROM fhir_schema.fhir_bundles "
                "WHERE metadata->>'sha256' = :sha LIMIT 1"
            ),
            {"sha": sha256_hash},
        )
    ).mappings().first()

    if existing and existing["patient_id"] and existing["patient_id"] != str(target_patient_id):
        raise ConflictError(
            "This exact document was already uploaded for a different patient record and cannot be attached here."
        )


def verify_document_belongs_to_patient(
    patient: dict[str, Any],
    doc_ident: PatientIdentifiers,
    confirm_unverified: bool = False,
) -> VerificationResult:
    """
    Compare identifiers extracted from the document against the target patient profile.
    Rejects clear mismatches and guards unlabelled documents unless explicitly confirmed.
    """
    full_name = f"{patient['first_name']} {patient.get('last_name') or ''}".strip()
    patient_dob = patient["date_of_birth"].strftime("%Y-%m-%d") if patient.get("date_of_birth") else None
    patient_abha = (patient.get("abha_number") or "").strip()

    matched: list[str] = []
    mismatches: list[str] = []

    if doc_ident.abha_or_mrn and patient_abha:
        if doc_ident.abha_or_mrn.lower() == patient_abha.lower():
            matched.append("abha_number")
        else:
            mismatches.append(f"ABHA/ID mismatch (document='{doc_ident.abha_or_mrn}', patient='{patient_abha}')")

    if doc_ident.dob and patient_dob:
        if doc_ident.dob == patient_dob:
            matched.append("date_of_birth")
        else:
            mismatches.append(f"DOB mismatch (document='{doc_ident.dob}', patient='{patient_dob}')")

    if doc_ident.name and full_name:
        doc_tokens = set(doc_ident.name.lower().split())
        pat_tokens = set(full_name.lower().split())
        if doc_tokens & pat_tokens:
            matched.append("name")
        else:
            mismatches.append(f"Name mismatch (document='{doc_ident.name}', patient='{full_name}')")

    if mismatches:
        raise ValidationError(
            f"Document identity verification failed — this record appears to belong to another patient: {'; '.join(mismatches)}"
        )

    if not matched:
        if not confirm_unverified:
            raise ValidationError(
                "Could not find patient identifiers (Name, DOB, or ABHA ID) in the uploaded document. "
                "Please verify the file or pass confirm_unverified=true to ingest as unverified."
            )
        return VerificationResult(
            patient_id=patient["id"],
            patient_name=full_name,
            verification_status="unverified",
            matched_fields=[],
        )

    return VerificationResult(
        patient_id=patient["id"],
        patient_name=full_name,
        verification_status="verified",
        matched_fields=matched,
    )
