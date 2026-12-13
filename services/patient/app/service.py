"""
Patient Service — Business Logic
"""

from __future__ import annotations

import uuid
import logging
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import String, cast, or_, select, func
from sqlalchemy.ext.asyncio import AsyncSession

from shared.ccip_shared.errors import NotFoundError, ConflictError, ForbiddenError

from app.models import PatientProfile, Consent
from app.schemas import (
    CaregiverDelegationRequest,
    PatientProfileCreate,
    PatientProfileUpdate,
    PatientProfileResponse,
    ABHALinkRequest,
    ConsentCreateRequest,
    ConsentResponse,
)

logger = logging.getLogger("ccip.patient.service")


class PatientService:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def create_profile(
        self, user_id: uuid.UUID, tenant_id: uuid.UUID, data: PatientProfileCreate
    ) -> PatientProfileResponse:
        # Check if profile already exists
        existing = await self.db.execute(
            select(PatientProfile).where(PatientProfile.user_id == user_id)
        )
        if existing.scalar_one_or_none():
            raise ConflictError("Patient profile already exists for this user")

        init_meta: dict[str, Any] = {
            "identity_verification": {"status": "self_reported"},
        }
        if data.insurance:
            ins = dict(data.insurance)
            ins["verification_status"] = "self_reported"
            init_meta["insurance"] = ins

        profile = PatientProfile(
            user_id=user_id,
            tenant_id=tenant_id,
            first_name=data.first_name,
            last_name=data.last_name,
            date_of_birth=data.date_of_birth,
            gender=data.gender,
            blood_group=data.blood_group,
            contact_phone=data.contact_phone,
            contact_email=data.contact_email,
            abha_number=data.abha_number,
            abha_address=data.abha_address,
            address=data.address,
            emergency_contacts=data.emergency_contacts,
            metadata_=init_meta,
        )
        self.db.add(profile)
        await self.db.commit()
        await self.db.refresh(profile)
        logger.info("Patient profile created for user %s", user_id)
        return self._to_response(profile)

    async def get_profile(
        self, user_id: uuid.UUID, tenant_id: uuid.UUID | None = None
    ) -> PatientProfileResponse:
        stmt = select(PatientProfile).where(PatientProfile.user_id == user_id)
        if tenant_id is not None:
            stmt = stmt.where(PatientProfile.tenant_id == tenant_id)
        result = await self.db.execute(stmt)
        profile = result.scalar_one_or_none()
        if not profile:
            raise NotFoundError("Patient profile not found")
        return self._to_response(profile)

    async def get_profile_by_id(
        self, patient_id: uuid.UUID, tenant_id: uuid.UUID | None = None
    ) -> PatientProfileResponse:
        stmt = select(PatientProfile).where(PatientProfile.id == patient_id)
        if tenant_id is not None:
            stmt = stmt.where(PatientProfile.tenant_id == tenant_id)
        result = await self.db.execute(stmt)
        profile = result.scalar_one_or_none()
        if not profile:
            raise NotFoundError("Patient profile not found")
        return self._to_response(profile)

    async def update_profile(
        self,
        user_id: uuid.UUID,
        data: PatientProfileUpdate,
        tenant_id: uuid.UUID | None = None,
    ) -> PatientProfileResponse:
        stmt = select(PatientProfile).where(PatientProfile.user_id == user_id)
        if tenant_id is not None:
            stmt = stmt.where(PatientProfile.tenant_id == tenant_id)
        result = await self.db.execute(stmt)
        profile = result.scalar_one_or_none()
        if not profile:
            raise NotFoundError("Patient profile not found")

        meta = dict(profile.metadata_ or {})
        id_status = (meta.get("identity_verification") or {}).get("status", "self_reported")
        locked_fields = {"first_name", "last_name", "date_of_birth", "gender"}

        for field, value in data.model_dump(exclude_none=True).items():
            if field in locked_fields and id_status in ("staff_verified", "abdm_verified"):
                raise ForbiddenError(
                    "Verified identity fields are locked; contact hospital staff to request a correction."
                )
            if field == "insurance":
                ins = dict(value)
                ins["verification_status"] = "self_reported"
                meta["insurance"] = ins
                profile.metadata_ = meta
            else:
                setattr(profile, field, value)

        await self.db.commit()
        await self.db.refresh(profile)
        return self._to_response(profile)

    async def link_abha(
        self,
        user_id: uuid.UUID,
        data: ABHALinkRequest,
        tenant_id: uuid.UUID | None = None,
    ) -> PatientProfileResponse:
        stmt = select(PatientProfile).where(PatientProfile.user_id == user_id)
        if tenant_id is not None:
            stmt = stmt.where(PatientProfile.tenant_id == tenant_id)
        result = await self.db.execute(stmt)
        profile = result.scalar_one_or_none()
        if not profile:
            raise NotFoundError("Patient profile not found")

        profile.abha_number = data.abha_number
        profile.abha_address = data.abha_address
        await self.db.commit()
        await self.db.refresh(profile)
        logger.info("ABHA linked for user %s: %s", user_id, data.abha_number)
        return self._to_response(profile)

    # --- Consent Management ---

    async def create_consent(
        self, user_id: uuid.UUID, tenant_id: uuid.UUID, data: ConsentCreateRequest
    ) -> ConsentResponse:
        # Get patient profile
        result = await self.db.execute(
            select(PatientProfile).where(PatientProfile.user_id == user_id)
        )
        profile = result.scalar_one_or_none()
        if not profile:
            raise NotFoundError("Patient profile not found")

        consent = Consent(
            tenant_id=tenant_id,
            patient_id=profile.id,
            granted_to_user_id=data.granted_to_user_id,
            granted_to_org_id=data.granted_to_org_id,
            consent_type=data.consent_type,
            purpose=data.purpose,
            hi_types=data.hi_types,
            excluded_categories=data.excluded_categories,
            caregiver_permissions=data.caregiver_permissions,
            date_range_from=data.date_range_from,
            date_range_to=data.date_range_to,
            expiry_at=data.expiry_at,
            status="requested",
        )
        self.db.add(consent)
        await self.db.commit()
        await self.db.refresh(consent)
        logger.info("Consent created: %s for patient %s", consent.id, profile.id)
        return self._consent_to_response(consent)

    async def list_consents(
        self, user_id: uuid.UUID
    ) -> list[ConsentResponse]:
        result = await self.db.execute(
            select(PatientProfile).where(PatientProfile.user_id == user_id)
        )
        profile = result.scalar_one_or_none()
        if not profile:
            raise NotFoundError("Patient profile not found")

        result = await self.db.execute(
            select(Consent)
            .where(Consent.patient_id == profile.id)
            .order_by(Consent.created_at.desc())
        )
        return [self._consent_to_response(c) for c in result.scalars().all()]

    async def update_consent_status(
        self, consent_id: uuid.UUID, user_id: uuid.UUID, new_status: str
    ) -> ConsentResponse:
        result = await self.db.execute(
            select(Consent).where(Consent.id == consent_id)
        )
        consent = result.scalar_one_or_none()
        if not consent:
            raise NotFoundError("Consent not found")

        # Verify the consent belongs to this patient
        result = await self.db.execute(
            select(PatientProfile).where(
                PatientProfile.id == consent.patient_id,
                PatientProfile.user_id == user_id,
            )
        )
        if not result.scalar_one_or_none():
            raise ForbiddenError("Not authorized to modify this consent")

        consent.status = new_status
        if new_status == "granted":
            consent.granted_at = datetime.now(timezone.utc)
        elif new_status == "revoked":
            consent.revoked_at = datetime.now(timezone.utc)
        await self.db.commit()
        await self.db.refresh(consent)
        return self._consent_to_response(consent)

    async def create_caregiver_delegation(
        self,
        user_id: uuid.UUID,
        tenant_id: uuid.UUID,
        data: CaregiverDelegationRequest,
    ) -> ConsentResponse:
        """Grant expiring proxy caregiver access to an authorized family member/caregiver user."""
        profile = (
            await self.db.execute(
                select(PatientProfile).where(
                    PatientProfile.user_id == user_id,
                    PatientProfile.tenant_id == tenant_id,
                )
            )
        ).scalar_one_or_none()
        if not profile:
            raise NotFoundError("Patient profile not found")

        now = datetime.now(timezone.utc)
        consent = Consent(
            tenant_id=tenant_id,
            patient_id=profile.id,
            granted_to_user_id=data.caregiver_user_id,
            consent_type="caregiver",
            purpose="CAREGIVER_PROXY",
            hi_types=["Prescription", "DiagnosticReport", "DischargeSummary"],
            excluded_categories=data.excluded_categories,
            caregiver_permissions={
                "relationship": data.relationship,
                "can_view_schedules": data.can_view_schedules,
                "can_receive_reminders": data.can_receive_reminders,
                "can_view_consents": data.can_view_consents,
            },
            expiry_at=now + timedelta(days=data.expires_in_days),
            status="granted",
            granted_at=now,
        )
        self.db.add(consent)
        await self.db.commit()
        await self.db.refresh(consent)
        return self._consent_to_response(consent)

    async def list_caregiver_delegations(self, user_id: uuid.UUID, tenant_id: uuid.UUID) -> list[ConsentResponse]:
        profile = (
            await self.db.execute(
                select(PatientProfile).where(
                    PatientProfile.user_id == user_id,
                    PatientProfile.tenant_id == tenant_id,
                )
            )
        ).scalar_one_or_none()
        if not profile:
            raise NotFoundError("Patient profile not found")
        rows = (
            await self.db.execute(
                select(Consent)
                .where(
                    Consent.patient_id == profile.id,
                    Consent.consent_type == "caregiver",
                )
                .order_by(Consent.created_at.desc())
            )
        ).scalars().all()
        return [self._consent_to_response(c) for c in rows]

    async def list_delegated_dependents(self, caregiver_user_id: uuid.UUID, tenant_id: uuid.UUID) -> list[dict[str, Any]]:
        """List patient profiles that have actively delegated caregiver access to caregiver_user_id."""
        now = datetime.now(timezone.utc)
        rows = (
            await self.db.execute(
                select(Consent, PatientProfile)
                .join(PatientProfile, PatientProfile.id == Consent.patient_id)
                .where(
                    Consent.tenant_id == tenant_id,
                    Consent.consent_type == "caregiver",
                    Consent.granted_to_user_id == caregiver_user_id,
                    Consent.status == "granted",
                    or_(Consent.expiry_at.is_(None), Consent.expiry_at > now),
                )
            )
        ).all()
        return [
            {
                "patient_id": str(prof.id),
                "patient_name": f"{prof.first_name} {prof.last_name or ''}".strip(),
                "consent_id": str(c.id),
                "expiry_at": c.expiry_at.isoformat() if c.expiry_at else None,
                "permissions": c.caregiver_permissions or {},
                "excluded_categories": c.excluded_categories or [],
            }
            for c, prof in rows
        ]

    async def list_patients(
        self,
        tenant_id: uuid.UUID,
        query: str | None = None,
        limit: int = 20,
        consented_to_user_id: uuid.UUID | None = None,
    ) -> list[PatientProfileResponse]:
        """List or search patient profiles within the tenant."""
        stmt = select(PatientProfile).where(PatientProfile.tenant_id == tenant_id)
        if consented_to_user_id is not None:
            now = datetime.now(timezone.utc)
            consent_exists = (
                select(Consent.id)
                .where(
                    Consent.patient_id == PatientProfile.id,
                    Consent.tenant_id == tenant_id,
                    Consent.status == "granted",
                    or_(Consent.granted_to_user_id.is_(None), Consent.granted_to_user_id == consented_to_user_id),
                    or_(Consent.expiry_at.is_(None), Consent.expiry_at > now),
                )
                .exists()
            )
            stmt = stmt.where(consent_exists)
        if query and query.strip():
            term = f"%{query.strip()}%"
            stmt = stmt.where(
                or_(
                    PatientProfile.abha_number.ilike(term),
                    PatientProfile.abha_address.ilike(term),
                    PatientProfile.contact_phone.ilike(term),
                    cast(PatientProfile.id, String).ilike(term),
                )
            )
        stmt = stmt.order_by(PatientProfile.updated_at.desc()).limit(limit)
        rows = (await self.db.execute(stmt)).scalars().all()
        return [self._to_response(r) for r in rows]

    async def verify_patient_identity(
        self,
        patient_id: uuid.UUID,
        tenant_id: uuid.UUID,
        verifier_id: uuid.UUID,
        method: str = "staff_verified",
    ) -> PatientProfileResponse:
        """Mark a patient's identity as staff_verified or abdm_verified and lock core identity fields."""
        stmt = select(PatientProfile).where(
            PatientProfile.id == patient_id,
            PatientProfile.tenant_id == tenant_id,
        )
        profile = (await self.db.execute(stmt)).scalar_one_or_none()
        if not profile:
            raise NotFoundError("Patient profile not found")

        meta = dict(profile.metadata_ or {})
        meta["identity_verification"] = {
            "status": method,
            "verified_by": str(verifier_id),
            "verified_at": datetime.now(timezone.utc).isoformat(),
        }
        profile.metadata_ = meta
        await self.db.commit()
        await self.db.refresh(profile)
        return self._to_response(profile)

    async def verify_patient_insurance(
        self,
        patient_id: uuid.UUID,
        tenant_id: uuid.UUID,
        verifier_id: uuid.UUID,
    ) -> PatientProfileResponse:
        """Mark a patient's self-reported insurance coverage as staff_verified."""
        stmt = select(PatientProfile).where(
            PatientProfile.id == patient_id,
            PatientProfile.tenant_id == tenant_id,
        )
        profile = (await self.db.execute(stmt)).scalar_one_or_none()
        if not profile:
            raise NotFoundError("Patient profile not found")

        meta = dict(profile.metadata_ or {})
        ins = dict(meta.get("insurance") or {})
        if not (ins.get("company_name") or ins.get("provider") or ins.get("policy_number")):
            raise NotFoundError("No insurance policy on file for this patient")
        ins["verification_status"] = "staff_verified"
        ins["verified_by"] = str(verifier_id)
        ins["verified_at"] = datetime.now(timezone.utc).isoformat()
        meta["insurance"] = ins
        profile.metadata_ = meta
        await self.db.commit()
        await self.db.refresh(profile)
        return self._to_response(profile)

    # --- Helpers ---

    def _to_response(self, profile: PatientProfile) -> PatientProfileResponse:
        return PatientProfileResponse(
            id=profile.id,
            user_id=profile.user_id,
            tenant_id=profile.tenant_id,
            abha_number=profile.abha_number,
            abha_address=profile.abha_address,
            first_name=profile.first_name,
            last_name=profile.last_name,
            date_of_birth=profile.date_of_birth.date() if profile.date_of_birth else None,
            gender=profile.gender,
            blood_group=profile.blood_group,
            contact_phone=profile.contact_phone,
            contact_email=profile.contact_email,
            address=profile.address,
            emergency_contacts=profile.emergency_contacts or [],
            insurance=(profile.metadata_ or {}).get("insurance"),
            identity_status=((profile.metadata_ or {}).get("identity_verification") or {}).get(
                "status", "self_reported"
            ),
            created_at=profile.created_at,
            updated_at=profile.updated_at,
        )

    def _consent_to_response(self, consent: Consent) -> ConsentResponse:
        return ConsentResponse(
            id=consent.id,
            patient_id=consent.patient_id,
            granted_to_user_id=consent.granted_to_user_id,
            granted_to_org_id=consent.granted_to_org_id,
            consent_type=consent.consent_type,
            purpose=consent.purpose,
            hi_types=list(consent.hi_types or []),
            excluded_categories=list(consent.excluded_categories or []),
            caregiver_permissions=dict(consent.caregiver_permissions or {}),
            date_range_from=consent.date_range_from,
            date_range_to=consent.date_range_to,
            status=consent.status,
            expiry_at=consent.expiry_at,
            granted_at=consent.granted_at,
            created_at=consent.created_at,
        )
