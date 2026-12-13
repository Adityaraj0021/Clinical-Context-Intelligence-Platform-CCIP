"""
FHIR Service — Business Logic

Handles FHIR bundle ingestion, resource storage, and retrieval.
"""

from __future__ import annotations

import hashlib
import logging
import os
import uuid
from datetime import datetime
from typing import Any

import httpx

from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession

from shared.ccip_shared.errors import NotFoundError, ValidationError as CustomValidationError
from shared.ccip_shared.policy import ConsentScope, classify_sensitivity_category
from shared.ccip_shared.schemas import UserContext
from shared.ccip_shared.terminology import TerminologySettings, UnifiedTerminologyClient

from app.config import settings
from app.models import FHIRBundle, FHIRResource
from app.schemas import (
    FHIRBundleResponse,
    FHIRResourceResponse,
    FHIRValidationResponse,
    FHIRStatisticsResponse,
)
from app.document_parser import parse_document
from app.fhir_parser import fhir_parser
from app.minio_client import minio_client
from app.patient_verifier import (
    check_cross_patient_duplicate,
    resolve_target_patient,
    verify_document_belongs_to_patient,
)

logger = logging.getLogger("ccip.fhir.service")


def _build_fhir_terminology_client() -> UnifiedTerminologyClient:
    """Build UnifiedTerminologyClient configured from FHIR service settings."""
    return UnifiedTerminologyClient(
        TerminologySettings(
            ENABLE_BHTS=settings.ENABLE_BHTS,
            BHTS_BASE_URL=settings.BHTS_BASE_URL,
            BHTS_API_KEY=settings.BHTS_API_KEY,
            ENABLE_CLNTK=settings.ENABLE_CLNTK,
            CLNTK_BASE_URL=settings.CLNTK_BASE_URL,
            CLNTK_SEARCH_PATH=settings.CLNTK_SEARCH_PATH,
            TERMINOLOGY_TIMEOUT_SECONDS=settings.TERMINOLOGY_TIMEOUT_SECONDS,
            TERMINOLOGY_CACHE_TTL_SECONDS=settings.TERMINOLOGY_CACHE_TTL_SECONDS,
            TERMINOLOGY_MAX_RETRIES=settings.TERMINOLOGY_MAX_RETRIES,
            TERMINOLOGY_VALIDATE_ON_INGEST=settings.TERMINOLOGY_VALIDATE_ON_INGEST,
            REDIS_URL=settings.redis_url,
        )
    )


class FHIRService:
    def __init__(
        self,
        db: AsyncSession,
        terminology_client: UnifiedTerminologyClient | None = None,
    ):
        self.db = db
        self._terminology_client = terminology_client
        self._owns_terminology_client = False

    def _get_terminology_client(self) -> UnifiedTerminologyClient:
        if self._terminology_client is None:
            self._terminology_client = _build_fhir_terminology_client()
            self._owns_terminology_client = True
        return self._terminology_client

    async def close(self) -> None:
        """Close owned terminology client resources."""
        if self._owns_terminology_client and self._terminology_client is not None:
            await self._terminology_client.close()
            self._terminology_client = None
            self._owns_terminology_client = False

    async def _validate_resource_terminology(
        self,
        coding: dict[str, Any],
        resource_type: str,
        fhir_id: str,
    ) -> dict[str, Any] | None:
        """
        Optionally validate a FHIR R4 resource's coded field via BHTS $validate-code.

        Non-blocking: logs warnings when terminology services are offline,
        validation fails, or input is rejected by PHI checks, without halting
        bundle ingestion or mutating sourceTrust metadata.
        """
        if not settings.TERMINOLOGY_VALIDATE_ON_INGEST and self._terminology_client is None:
            return None

        system = coding.get("system")
        code = coding.get("code")
        if not system or not code:
            return None

        client = self._get_terminology_client()
        display = coding.get("display")
        result = await client.validate_code(str(system), str(code), str(display) if display else None)
        if result.status != "ok" or result.valid is False:
            logger.warning(
                "Terminology $validate-code warning for %s/%s (%s|%s): status=%s valid=%s error=%s",
                resource_type,
                fhir_id,
                result.system,
                result.code,
                result.status,
                result.valid,
                result.error,
            )

        return {
            "status": result.status,
            "provider": result.provider,
            "valid": result.valid,
            "system": result.system,
            "code": result.code,
            "display": result.display,
            "message": result.message,
            "cached": result.cached,
            "error": result.error,
        }

    async def ingest_document(
        self,
        user: UserContext,
        filename: str,
        content_type: str | None,
        file_bytes: bytes,
        patient_id: uuid.UUID | None = None,
        confirm_unverified: bool = False,
        source_system: str | None = None,
    ) -> dict[str, Any]:
        """
        Ingest any supported healthcare record (PDF, image, HL7 v2, CDA/FHIR XML,
        FHIR JSON, CSV, DOCX, TXT, DICOM) after verifying patient identity.
        """
        if not file_bytes:
            raise CustomValidationError("Uploaded file is empty")

        patient = await resolve_target_patient(self.db, user, patient_id)
        sha256_hash = hashlib.sha256(file_bytes).hexdigest()
        await check_cross_patient_duplicate(self.db, sha256_hash, patient["id"])

        try:
            parsed = parse_document(filename, content_type, file_bytes)
        except ValueError as exc:
            raise CustomValidationError(str(exc))

        verification = verify_document_belongs_to_patient(
            patient=patient,
            doc_ident=parsed.patient_identifiers,
            confirm_unverified=confirm_unverified,
        )

        org_id = getattr(user, "organization_id", None)
        bundle = FHIRBundle(
            tenant_id=user.tenant_id,
            organization_id=org_id,
            bundle_type=parsed.detected_format,
            bundle_identifier=sha256_hash[:16],
            source_system=source_system or f"upload:{user.role.value}",
            ingested_by=user.user_id,
            status="processing",
            metadata_={
                "patient_id": str(verification.patient_id),
                "sha256": sha256_hash,
                "filename": filename,
                "verification_status": verification.verification_status,
                "matched_fields": verification.matched_fields,
                "uploader_role": user.role.value,
            },
        )
        self.db.add(bundle)
        await self.db.flush()

        minio_path = minio_client.upload_document(
            document_id=str(bundle.id),
            filename=filename,
            file_bytes=file_bytes,
            content_type=content_type or "application/octet-stream",
            metadata={
                "tenant_id": str(user.tenant_id),
                "patient_id": str(verification.patient_id),
                "verification_status": verification.verification_status,
            },
        )
        bundle.minio_path = minio_path

        from app.config import settings as fhir_settings

        facility = parsed.metadata.get("facility")
        doctor_name = parsed.metadata.get("doctor_name")
        report_date = parsed.metadata.get("report_date")
        summary = await self._maybe_generate_ai_summary(
            parsed.extracted_text, parsed.metadata.get("summary", "")
        )
        is_provider_upload = user.role.value in ("hospital_admin", "physician")
        source_trust = "hospital_verified" if is_provider_upload else "patient_self_uploaded"

        extraction_tier = parsed.metadata.get("extraction_tier") or "tier1_native_pdf"
        avg_conf = float(parsed.metadata.get("average_confidence", 0.95))
        is_handwritten = bool(parsed.metadata.get("is_handwritten", False))
        extracted_meds = parsed.metadata.get("medications") or []
        is_quarantined = (
            avg_conf < fhir_settings.PRESCRIPTION_VERIFIED_MIN_CONFIDENCE
            or is_handwritten
            or (source_trust == "patient_self_uploaded" and bool(extracted_meds))
        )
        review_state = "unverified_draft" if is_quarantined else "verified"

        doc_fhir_id = f"doc-{bundle.id}"
        doc_resource = FHIRResource(
            tenant_id=user.tenant_id,
            bundle_id=bundle.id,
            resource_type="DocumentReference",
            fhir_id=doc_fhir_id,
            patient_id=verification.patient_id,
            organization_id=org_id,
            source_system=source_system or f"upload:{user.role.value}",
            source_organization_name=facility,
            status="active",
            source_trust=source_trust,
            review_state=review_state,
            extraction_tier=extraction_tier,
            extraction_confidence=avg_conf,
            resource_data={
                "resourceType": "DocumentReference",
                "id": doc_fhir_id,
                "status": "current",
                "type": {"text": parsed.document_type},
                "subject": {"reference": f"Patient/{verification.patient_id}"},
                "content": [{"attachment": {"contentType": content_type, "url": minio_path, "title": filename}}],
                "description": summary,
                "facility": facility,
                "doctorName": doctor_name,
                "reportDate": report_date,
                "sourceTrust": source_trust,
                "reviewState": review_state,
                "extractionTier": extraction_tier,
                "extractionConfidence": avg_conf,
                "clinicianVerified": is_provider_upload and not is_quarantined,
                "extractedText": parsed.extracted_text[:10000],
            },
            metadata_={
                "detected_format": parsed.detected_format,
                "verification_status": verification.verification_status,
                "matched_fields": verification.matched_fields,
                "sha256": sha256_hash,
                "filename": filename,
                "facility": facility,
                "doctor_name": doctor_name,
                "report_date": report_date,
                "summary": summary,
                "source_trust": source_trust,
                "review_state": review_state,
                "extraction_tier": extraction_tier,
                "average_confidence": avg_conf,
                "is_handwritten": is_handwritten,
                "escalations": parsed.metadata.get("escalations", []),
                "ambiguous_tokens": parsed.metadata.get("ambiguous_tokens", []),
            },
        )
        self.db.add(doc_resource)
        resource_count = 1

        for idx, med in enumerate(extracted_meds):
            med_id = f"med-rx-{bundle.id}-{idx}"
            med_conf = float(med.get("confidence", avg_conf))
            med_state = "unverified_draft" if (is_quarantined or med_conf < fhir_settings.PRESCRIPTION_VERIFIED_MIN_CONFIDENCE) else "verified"
            med_label = f"{med.get('brand_or_name', '')} {med.get('strength') or ''}".strip()
            self.db.add(
                FHIRResource(
                    tenant_id=user.tenant_id,
                    bundle_id=bundle.id,
                    resource_type="MedicationRequest",
                    fhir_id=med_id,
                    patient_id=verification.patient_id,
                    organization_id=org_id,
                    source_system=source_system or f"upload:{user.role.value}",
                    source_organization_name=facility,
                    status="active",
                    source_trust=source_trust,
                    review_state=med_state,
                    extraction_tier=extraction_tier,
                    extraction_confidence=med_conf,
                    resource_data={
                        "resourceType": "MedicationRequest",
                        "id": med_id,
                        "status": "draft" if med_state == "unverified_draft" else "active",
                        "intent": "order",
                        "medicationCodeableConcept": {"text": med_label},
                        "dosageInstruction": [
                            {
                                "text": f"{med.get('frequency_raw') or ''} {med.get('timing') or ''}".strip(),
                                "timing": {"code": {"text": med.get("frequency_normalized") or med.get("frequency_raw") or ""}},
                            }
                        ],
                        "subject": {"reference": f"Patient/{verification.patient_id}"},
                        "sourceTrust": source_trust,
                        "reviewState": med_state,
                    },
                    metadata_={
                        "review_state": med_state,
                        "source_trust": source_trust,
                        "extraction_tier": extraction_tier,
                        "confidence": med_conf,
                        "medication_item": med,
                    },
                )
            )
            resource_count += 1

        created_obs_payloads: list[dict[str, Any]] = []
        for idx, obs in enumerate(parsed.observations):
            obs_id = f"obs-{bundle.id}-{idx}"
            obs_status = obs.get("status", "Verified")
            obs_rdata = {
                "resourceType": "Observation",
                "id": obs_id,
                "status": "final",
                "code": {"text": obs["test"]},
                "subject": {"reference": f"Patient/{verification.patient_id}"},
                "valueString": f"{obs['value']} {obs.get('unit', '')}".strip(),
                "referenceRange": [{"text": obs["reference_range"]}] if obs.get("reference_range") else [],
                "interpretation": [{"text": obs_status}],
                "sourceTrust": source_trust,
                "reportMeta": {
                    "bundleId": str(bundle.id),
                    "filename": filename,
                    "facility": facility,
                    "reportDate": report_date,
                },
            }
            obs_row = FHIRResource(
                tenant_id=user.tenant_id,
                bundle_id=bundle.id,
                resource_type="Observation",
                fhir_id=obs_id,
                patient_id=verification.patient_id,
                organization_id=org_id,
                source_system=source_system or f"upload:{user.role.value}",
                source_organization_name=facility,
                status="active",
                source_trust=source_trust,
                review_state=review_state,
                extraction_tier=extraction_tier,
                extraction_confidence=avg_conf,
                resource_data=obs_rdata,
                metadata_={
                    "bundle_id": str(bundle.id),
                    "filename": filename,
                    "facility": facility,
                    "report_date": report_date,
                    "status": obs_status,
                    "source_trust": source_trust,
                    "review_state": review_state,
                },
            )
            self.db.add(obs_row)
            created_obs_payloads.append({"id": str(obs_row.id or uuid.uuid4()), "resource_type": "Observation", "resource_data": obs_rdata, "source_organization_name": facility})
            resource_count += 1

        bundle.resource_count = resource_count
        bundle.status = "completed"
        bundle.processed_at = datetime.utcnow()
        await self.db.commit()

        kg_synced = False
        if not is_quarantined:
            kg_synced = await self._trigger_downstream_sync(
                user=user,
                patient_id=verification.patient_id,
                bundle_id=bundle.id,
                extracted_text=parsed.extracted_text,
                result_resources=created_obs_payloads,
            )

        return {
            "document_id": str(bundle.id),
            "filename": filename,
            "detected_format": parsed.detected_format,
            "document_type": parsed.document_type,
            "patient_id": str(verification.patient_id),
            "patient_name": verification.patient_name,
            "verification_status": verification.verification_status,
            "matched_fields": verification.matched_fields,
            "minio_path": minio_path,
            "facility": facility,
            "doctor_name": doctor_name,
            "report_date": report_date,
            "summary": summary,
            "source_trust": source_trust,
            "review_state": review_state,
            "quarantined": is_quarantined,
            "extraction_tier": extraction_tier,
            "average_confidence": avg_conf,
            "medications_extracted": extracted_meds,
            "ambiguous_tokens": parsed.metadata.get("ambiguous_tokens", []),
            "kg_synced": kg_synced,
            "observations_extracted": parsed.observations,
            "resource_count": resource_count,
            "text_preview": parsed.extracted_text[:400],
        }

    async def _trigger_downstream_sync(
        self,
        user: UserContext,
        patient_id: uuid.UUID,
        bundle_id: uuid.UUID,
        extracted_text: str,
        result_resources: list[dict[str, Any]] | None = None,
    ) -> bool:
        """Notify kg-service (Neo4j) and vector-service (Qdrant) after ingestion commits."""
        from app.config import settings as fhir_settings
        from shared.ccip_shared.audit_client import emit_audit_event

        headers = {
            "X-User-Id": str(user.user_id),
            "X-Tenant-Id": str(user.tenant_id),
            "X-User-Role": user.role.value,
        }
        kg_ok = False
        vector_ok = False
        async with httpx.AsyncClient(timeout=15.0) as client:
            try:
                kg_resp = await client.post(
                    f"{fhir_settings.KG_SERVICE_URL}/api/v1/kg/sync/patient",
                    headers=headers,
                    json={"patient_id": str(patient_id)},
                )
                kg_ok = kg_resp.status_code == 200
            except Exception as exc:
                logger.warning(f"KG sync skipped/failed for patient {patient_id}: {exc}")

            if extracted_text and extracted_text.strip():
                chunks = [extracted_text[i : i + 8000] for i in range(0, len(extracted_text), 8000)]
                vector_ok = True
                for idx, chunk in enumerate(chunks[:10]):
                    try:
                        v_resp = await client.post(
                            f"{fhir_settings.VECTOR_SERVICE_URL}/api/v1/vector/embed",
                            headers=headers,
                            json={
                                "text": chunk,
                                "source_id": f"{bundle_id}:{idx}" if idx > 0 else str(bundle_id),
                                "source_service": "fhir",
                                "entity_type": "note",
                                "patient_id": str(patient_id),
                            },
                        )
                        if v_resp.status_code >= 400:
                            vector_ok = False
                    except Exception as exc:
                        vector_ok = False
                        logger.warning(f"Vector embed skipped/failed for bundle {bundle_id} chunk {idx}: {exc}")

            for res_payload in result_resources or []:
                try:
                    await client.post(
                        f"{fhir_settings.CLINICAL_SERVICE_URL}/api/v1/clinical/patients/{patient_id}/open-loops/close",
                        headers=headers,
                        json=res_payload,
                    )
                except Exception as exc:
                    logger.debug(f"Open-loop auto-closure call skipped: {exc}")

        await emit_audit_event(
            service_name="fhir-service",
            action="WRITE",
            resource_type="FHIRDocumentSync",
            tenant_id=user.tenant_id,
            user_id=user.user_id,
            user_role=user.role.value,
            patient_id=patient_id,
            resource_id=str(bundle_id),
            outcome="ALLOW" if (kg_ok and (vector_ok or not extracted_text.strip())) else "PARTIAL",
            details={"kg_synced": kg_ok, "vector_synced": vector_ok},
        )
        return kg_ok

    async def _maybe_generate_ai_summary(self, extracted_text: str, fallback: str) -> str:
        """Use OpenAI for a concise 2-sentence clinical summary if permitted by LLM policy; otherwise return deterministic summary."""
        from shared.ccip_shared.llm_policy import is_external_llm_allowed, redact_phi

        api_key = os.getenv("OPENAI_API_KEY", "").strip()
        if not api_key or not extracted_text or not is_external_llm_allowed("openai"):
            return fallback
        safe_text = redact_phi(extracted_text[:4000])
        try:
            async with httpx.AsyncClient(timeout=8.0) as client:
                resp = await client.post(
                    "https://api.openai.com/v1/chat/completions",
                    headers={"Authorization": f"Bearer {api_key}"},
                    json={
                        "model": os.getenv("OPENAI_MODEL", "gpt-4o-mini"),
                        "temperature": 0.2,
                        "max_tokens": 140,
                        "messages": [
                            {
                                "role": "system",
                                "content": "Summarize this clinical/lab report in 2 factual sentences. Highlight any out-of-range results.",
                            },
                            {"role": "user", "content": safe_text},
                        ],
                    },
                )
                if resp.status_code == 200:
                    content = resp.json()["choices"][0]["message"]["content"].strip()
                    if content:
                        return content
        except Exception as exc:
            logger.warning(f"AI summary fallback used: {exc}")
        return fallback

    async def mark_document_clinician_verified(
        self,
        tenant_id: uuid.UUID,
        bundle_id: uuid.UUID,
        verifier_id: uuid.UUID,
    ) -> dict[str, Any]:
        """Mark a patient-uploaded DocumentReference as clinician-verified."""
        stmt = select(FHIRResource).where(
            FHIRResource.tenant_id == tenant_id,
            FHIRResource.bundle_id == bundle_id,
            FHIRResource.resource_type == "DocumentReference",
        )
        doc = (await self.db.execute(stmt)).scalar_one_or_none()
        if not doc:
            raise NotFoundError(f"DocumentReference for bundle {bundle_id} not found")

        res_data = dict(doc.resource_data or {})
        res_data["clinicianVerified"] = True
        res_data["verifiedBy"] = str(verifier_id)
        doc.resource_data = res_data

        meta = dict(doc.metadata_ or {})
        meta["clinician_verified"] = True
        meta["verified_by"] = str(verifier_id)
        doc.metadata_ = meta

        await self.db.commit()
        return {"bundle_id": str(bundle_id), "clinician_verified": True, "verified_by": str(verifier_id)}

    async def list_review_queue(
        self,
        tenant_id: uuid.UUID,
        patient_id: uuid.UUID | None = None,
    ) -> list[dict[str, Any]]:
        """List quarantined unverified_draft documents awaiting side-by-side clinician review."""
        conditions = [
            FHIRResource.tenant_id == tenant_id,
            FHIRResource.resource_type == "DocumentReference",
            FHIRResource.review_state == "unverified_draft",
            FHIRResource.status == "active",
        ]
        if patient_id is not None:
            conditions.append(FHIRResource.patient_id == patient_id)
        docs = (
            await self.db.execute(
                select(FHIRResource).where(*conditions).order_by(FHIRResource.ingested_at.desc())
            )
        ).scalars().all()

        items: list[dict[str, Any]] = []
        for doc in docs:
            meds_res = (
                await self.db.execute(
                    select(FHIRResource).where(
                        FHIRResource.tenant_id == tenant_id,
                        FHIRResource.bundle_id == doc.bundle_id,
                        FHIRResource.resource_type == "MedicationRequest",
                    )
                )
            ).scalars().all()
            meta = doc.metadata_ or {}
            rdata = doc.resource_data or {}
            items.append(
                {
                    "bundle_id": str(doc.bundle_id),
                    "patient_id": str(doc.patient_id) if doc.patient_id else None,
                    "filename": meta.get("filename") or ((rdata.get("content") or [{}])[0].get("attachment") or {}).get("title"),
                    "source_trust": doc.source_trust or rdata.get("sourceTrust") or "patient_self_uploaded",
                    "review_state": doc.review_state or "unverified_draft",
                    "extraction_tier": doc.extraction_tier,
                    "extraction_confidence": doc.extraction_confidence,
                    "ambiguous_tokens": meta.get("ambiguous_tokens", []),
                    "extracted_text": rdata.get("extractedText", ""),
                    "medications": [
                        {
                            "resource_id": str(m.id),
                            "fhir_id": m.fhir_id,
                            "medication": ((m.resource_data or {}).get("medicationCodeableConcept") or {}).get("text"),
                            "dosage_text": (((m.resource_data or {}).get("dosageInstruction") or [{}])[0]).get("text", ""),
                            "confidence": m.extraction_confidence,
                            "review_state": m.review_state,
                        }
                        for m in meds_res
                    ],
                    "ingested_at": doc.ingested_at.isoformat() if doc.ingested_at else None,
                }
            )
        return items

    async def get_bundle_attachment(
        self,
        tenant_id: uuid.UUID,
        bundle_id: uuid.UUID,
    ) -> tuple[bytes, str, str]:
        """Fetch raw MinIO bytes, content-type, and filename for side-by-side verification preview."""
        bundle = (
            await self.db.execute(
                select(FHIRBundle).where(FHIRBundle.id == bundle_id, FHIRBundle.tenant_id == tenant_id)
            )
        ).scalar_one_or_none()
        if not bundle or not bundle.minio_path:
            raise NotFoundError(f"Attachment for bundle {bundle_id} not found")

        doc = (
            await self.db.execute(
                select(FHIRResource).where(
                    FHIRResource.tenant_id == tenant_id,
                    FHIRResource.bundle_id == bundle_id,
                    FHIRResource.resource_type == "DocumentReference",
                )
            )
        ).scalar_one_or_none()
        filename = ((doc.metadata_ or {}).get("filename") if doc else None) or "attachment"
        content_type = (
            (((doc.resource_data or {}).get("content") or [{}])[0].get("attachment") or {}).get("contentType")
            if doc
            else None
        ) or "application/octet-stream"
        data = minio_client.get_object_bytes(bundle.minio_path)
        return data, content_type, filename

    async def review_prescription_bundle(
        self,
        user: UserContext,
        bundle_id: uuid.UUID,
        *,
        approve: bool = True,
        medications: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """Clinician confirms/corrects quarantined draft extraction, promoting to verified while preserving sourceTrust."""
        resources = (
            await self.db.execute(
                select(FHIRResource).where(
                    FHIRResource.tenant_id == user.tenant_id,
                    FHIRResource.bundle_id == bundle_id,
                )
            )
        ).scalars().all()
        if not resources:
            raise NotFoundError(f"Bundle {bundle_id} resources not found")

        new_state = "verified" if approve else "rejected"
        target_patient_id = None
        extracted_text = ""

        med_idx = 0
        for res in resources:
            if res.patient_id:
                target_patient_id = res.patient_id
            res.review_state = new_state
            if not approve:
                res.status = "superseded"
            rdata = dict(res.resource_data or {})
            meta = dict(res.metadata_ or {})
            meta["review_state"] = new_state
            meta["reviewed_by"] = str(user.user_id)
            if res.resource_type == "DocumentReference":
                rdata["reviewState"] = new_state
                rdata["clinicianVerified"] = approve
                rdata["verifiedBy"] = str(user.user_id)
                extracted_text = rdata.get("extractedText", "")
            elif res.resource_type == "MedicationRequest":
                rdata["reviewState"] = new_state
                rdata["status"] = "active" if approve else "entered-in-error"
                if medications and med_idx < len(medications):
                    corr = medications[med_idx]
                    if corr.get("medication"):
                        rdata["medicationCodeableConcept"] = {"text": corr["medication"]}
                    if corr.get("dosage_text") is not None:
                        rdata["dosageInstruction"] = [{"text": corr["dosage_text"]}]
                    med_idx += 1
            res.resource_data = rdata
            res.metadata_ = meta

        await self.db.commit()

        kg_synced = False
        if approve and target_patient_id is not None:
            kg_synced = await self._trigger_downstream_sync(
                user=user,
                patient_id=target_patient_id,
                bundle_id=bundle_id,
                extracted_text=extracted_text,
            )

        return {
            "bundle_id": str(bundle_id),
            "review_state": new_state,
            "clinician_verified": approve,
            "kg_synced": kg_synced,
        }
    
    # ========================================================================
    # Bundle Operations
    # ========================================================================
    
    async def ingest_bundle(
        self,
        tenant_id: uuid.UUID,
        bundle_data: dict[str, Any],
        organization_id: uuid.UUID | None = None,
        source_system: str | None = None,
        user_id: uuid.UUID | None = None,
    ) -> FHIRBundleResponse:
        """
        Ingest a FHIR bundle: validate, store in MinIO, parse resources, store in DB.
        
        Args:
            tenant_id: Tenant ID
            bundle_data: FHIR Bundle JSON
            organization_id: Source organization ID
            source_system: Source system identifier
            user_id: User who uploaded
        
        Returns:
            FHIRBundleResponse: Bundle metadata
        """
        # Step 1: Validate bundle
        is_valid, errors = fhir_parser.validate_bundle(bundle_data)
        if not is_valid:
            raise CustomValidationError(f"Invalid FHIR bundle: {', '.join(errors)}")
        
        # Step 2: Create bundle record
        bundle_type = bundle_data.get("type")
        bundle_identifier = bundle_data.get("identifier", {}).get("value")
        
        bundle = FHIRBundle(
            tenant_id=tenant_id,
            organization_id=organization_id,
            bundle_type=bundle_type,
            bundle_identifier=bundle_identifier,
            source_system=source_system,
            ingested_by=user_id,
            status="processing",
        )
        self.db.add(bundle)
        await self.db.flush()  # Get bundle.id
        
        try:
            # Step 3: Upload to MinIO
            minio_path = minio_client.upload_bundle(
                bundle_id=str(bundle.id),
                bundle_data=bundle_data,
                metadata={
                    "tenant_id": str(tenant_id),
                    "organization_id": str(organization_id) if organization_id else "",
                    "source_system": source_system or "",
                },
            )
            bundle.minio_path = minio_path
            
            # Step 4: Extract and store resources
            resources = fhir_parser.extract_bundle_resources(bundle_data)
            resource_count = 0
            
            for resource_data in resources:
                try:
                    await self._store_resource(
                        tenant_id=tenant_id,
                        bundle_id=bundle.id,
                        resource_data=resource_data,
                        organization_id=organization_id,
                        source_system=source_system,
                    )
                    resource_count += 1
                except Exception as e:
                    logger.error(f"Failed to store resource: {e}")
                    # Continue with other resources
            
            # Step 5: Update bundle status
            bundle.resource_count = resource_count
            bundle.status = "completed"
            bundle.processed_at = datetime.utcnow()
            
            await self.db.commit()
            await self.db.refresh(bundle)
            
            logger.info(f"Successfully ingested bundle {bundle.id} with {resource_count} resources")
            return self._bundle_to_response(bundle)
        
        except Exception as e:
            bundle.status = "failed"
            bundle.error_message = str(e)
            await self.db.commit()
            logger.error(f"Bundle ingestion failed: {e}")
            raise
    
    async def _store_resource(
        self,
        tenant_id: uuid.UUID,
        bundle_id: uuid.UUID,
        resource_data: dict[str, Any],
        organization_id: uuid.UUID | None = None,
        source_system: str | None = None,
    ):
        """Store an individual FHIR resource."""
        resource_type = resource_data.get("resourceType")
        fhir_id = resource_data.get("id")
        
        if not fhir_id:
            fhir_id = str(uuid.uuid4())
            resource_data["id"] = fhir_id
        
        # Extract references
        patient_ref = fhir_parser.extract_patient_reference(resource_data)
        org_ref = fhir_parser.extract_organization_reference(resource_data)
        parsed_patient_id: uuid.UUID | None = None
        if patient_ref:
            try:
                parsed_patient_id = uuid.UUID(str(patient_ref))
            except ValueError:
                parsed_patient_id = None
        
        # Extract metadata & sensitivity classification
        metadata = fhir_parser.extract_metadata(resource_data)
        if "sourceTrust" in resource_data and "sourceTrust" not in metadata:
            metadata["sourceTrust"] = resource_data["sourceTrust"]
        code_obj = resource_data.get("code") or resource_data.get("medicationCodeableConcept") or {}
        coding = (code_obj.get("coding") or [{}])[0]
        sens_cat = classify_sensitivity_category(
            coding.get("code"),
            f"{code_obj.get('text') or ''} {coding.get('display') or ''} {resource_data.get('conclusion') or ''}",
        )

        # Optional BHTS $validate-code verification (never blocks fallback ingestion)
        term_validation = await self._validate_resource_terminology(
            coding, str(resource_type or "Unknown"), str(fhir_id)
        )
        if term_validation is not None:
            metadata["terminology_validation"] = term_validation
        
        # Check if resource already exists (upsert logic)
        existing = await self.db.execute(
            select(FHIRResource).where(
                FHIRResource.tenant_id == tenant_id,
                FHIRResource.resource_type == resource_type,
                FHIRResource.fhir_id == fhir_id,
            )
        )
        existing_resource = existing.scalar_one_or_none()
        
        if existing_resource:
            # Update existing resource
            existing_resource.resource_data = resource_data
            existing_resource.bundle_id = bundle_id
            existing_resource.metadata_ = metadata
            existing_resource.status = "active"
            existing_resource.sensitivity_category = sens_cat
            if parsed_patient_id is not None:
                existing_resource.patient_id = parsed_patient_id
            logger.info(f"Updated existing resource: {resource_type}/{fhir_id}")
        else:
            # Create new resource
            resource = FHIRResource(
                tenant_id=tenant_id,
                bundle_id=bundle_id,
                resource_type=resource_type,
                fhir_id=fhir_id,
                patient_id=parsed_patient_id,
                resource_data=resource_data,
                organization_id=organization_id,
                source_system=source_system,
                sensitivity_category=sens_cat,
                metadata_=metadata,
            )
            self.db.add(resource)
            logger.info(f"Created new resource: {resource_type}/{fhir_id}")
    
    async def get_bundle(
        self, bundle_id: uuid.UUID, tenant_id: uuid.UUID | None = None
    ) -> FHIRBundleResponse:
        """Get bundle metadata by ID (scoped to tenant when provided)."""
        stmt = select(FHIRBundle).where(FHIRBundle.id == bundle_id)
        if tenant_id is not None:
            stmt = stmt.where(FHIRBundle.tenant_id == tenant_id)
        result = await self.db.execute(stmt)
        bundle = result.scalar_one_or_none()
        if not bundle:
            raise NotFoundError(f"Bundle {bundle_id} not found")
        return self._bundle_to_response(bundle)
    
    async def list_bundles(
        self,
        tenant_id: uuid.UUID,
        skip: int = 0,
        limit: int = 50,
    ) -> tuple[list[FHIRBundleResponse], int]:
        """List bundles with pagination."""
        # Count
        count_result = await self.db.execute(
            select(func.count()).select_from(FHIRBundle).where(
                FHIRBundle.tenant_id == tenant_id
            )
        )
        total = count_result.scalar()
        
        # Query
        result = await self.db.execute(
            select(FHIRBundle)
            .where(FHIRBundle.tenant_id == tenant_id)
            .order_by(FHIRBundle.ingested_at.desc())
            .offset(skip)
            .limit(limit)
        )
        bundles = result.scalars().all()
        return [self._bundle_to_response(b) for b in bundles], total
    
    # ========================================================================
    # Resource Operations
    # ========================================================================
    
    async def get_resource(self, resource_id: uuid.UUID) -> FHIRResourceResponse:
        """Get FHIR resource by ID."""
        result = await self.db.execute(
            select(FHIRResource).where(FHIRResource.id == resource_id)
        )
        resource = result.scalar_one_or_none()
        if not resource:
            raise NotFoundError(f"Resource {resource_id} not found")
        return self._resource_to_response(resource)
    
    async def list_resources_by_type(
        self,
        tenant_id: uuid.UUID,
        resource_type: str,
        skip: int = 0,
        limit: int = 50,
    ) -> tuple[list[FHIRResourceResponse], int]:
        """List resources of a specific type."""
        # Count
        count_result = await self.db.execute(
            select(func.count()).select_from(FHIRResource).where(
                FHIRResource.tenant_id == tenant_id,
                FHIRResource.resource_type == resource_type,
                FHIRResource.status == "active",
            )
        )
        total = count_result.scalar()
        
        # Query
        result = await self.db.execute(
            select(FHIRResource)
            .where(
                FHIRResource.tenant_id == tenant_id,
                FHIRResource.resource_type == resource_type,
                FHIRResource.status == "active",
            )
            .order_by(FHIRResource.ingested_at.desc())
            .offset(skip)
            .limit(limit)
        )
        resources = result.scalars().all()
        return [self._resource_to_response(r) for r in resources], total
    
    async def list_resources_by_patient(
        self,
        tenant_id: uuid.UUID,
        patient_id: uuid.UUID,
        skip: int = 0,
        limit: int = 100,
        resource_type: str | None = None,
        consent_scope: ConsentScope | None = None,
    ) -> tuple[list[FHIRResourceResponse], int]:
        """List resources for a patient, enforcing stigma-safe consent exclusions & date bounds."""
        from sqlalchemy import or_

        conditions = [
            FHIRResource.tenant_id == tenant_id,
            FHIRResource.patient_id == patient_id,
            FHIRResource.status == "active",
        ]
        if resource_type:
            conditions.append(FHIRResource.resource_type == resource_type)
        if consent_scope and consent_scope.excluded_categories:
            conditions.append(
                or_(
                    FHIRResource.sensitivity_category.is_(None),
                    ~FHIRResource.sensitivity_category.in_(consent_scope.excluded_categories),
                )
            )

        result = await self.db.execute(
            select(FHIRResource)
            .where(*conditions)
            .order_by(FHIRResource.resource_type, FHIRResource.ingested_at.desc())
        )
        all_rows = result.scalars().all()
        if consent_scope is not None:
            filtered = []
            for r in all_rows:
                rdata = r.resource_data or {}
                code_obj = rdata.get("code") or rdata.get("medicationCodeableConcept") or {}
                coding = (code_obj.get("coding") or [{}])[0]
                text_blob = f"{code_obj.get('text') or ''} {coding.get('display') or ''} {rdata.get('description') or ''} {rdata.get('extractedText') or ''}"
                rec_dt = r.clinical_recorded_at or rdata.get("effectiveDateTime") or rdata.get("onsetDateTime") or r.ingested_at
                if consent_scope.is_item_allowed(
                    code=coding.get("code"),
                    text_blob=text_blob,
                    sensitivity_category=r.sensitivity_category,
                    hi_type=(rdata.get("type") or {}).get("text"),
                    recorded_at=rec_dt,
                ):
                    filtered.append(r)
            all_rows = filtered

        total = len(all_rows)
        paged = all_rows[skip : skip + limit]
        return [self._resource_to_response(r) for r in paged], total

    async def check_or_export_preauth(
        self,
        user: UserContext,
        *,
        patient_id: uuid.UUID,
        icd10_code: str,
        organization_id: uuid.UUID | None = None,
        export_audit: bool = False,
    ) -> dict[str, Any]:
        """Assemble PM-JAY / TPA cashless pre-authorization evidence checklist & manifest."""
        from app.config import settings as fhir_settings
        from app.preauth_assembler import assemble_preauth_package
        from shared.ccip_shared.audit_client import emit_audit_event

        rows = (
            await self.db.execute(
                select(FHIRResource).where(
                    FHIRResource.tenant_id == user.tenant_id,
                    FHIRResource.patient_id == patient_id,
                    FHIRResource.status == "active",
                )
            )
        ).scalars().all()
        res_dicts = [
            {
                "id": r.id,
                "bundle_id": r.bundle_id,
                "resource_type": r.resource_type,
                "resource_data": r.resource_data,
                "metadata_": r.metadata_,
                "source_trust": r.source_trust,
                "review_state": r.review_state,
                "source_organization_name": r.source_organization_name,
            }
            for r in rows
        ]

        headers = {
            "X-User-Id": str(user.user_id),
            "X-Tenant-Id": str(user.tenant_id),
            "X-User-Role": user.role.value,
        }
        patient_profile: dict[str, Any] = {}
        org_info: dict[str, Any] = {}
        async with httpx.AsyncClient(timeout=8.0, trust_env=False) as client:
            try:
                p_resp = await client.get(f"{fhir_settings.PATIENT_SERVICE_URL}/api/v1/patients/{patient_id}", headers=headers)
                if p_resp.status_code == 200:
                    patient_profile = p_resp.json().get("data") or {}
            except Exception:
                pass
            if organization_id:
                try:
                    o_resp = await client.get(f"{fhir_settings.ORG_SERVICE_URL}/api/v1/organizations/{organization_id}", headers=headers)
                    if o_resp.status_code == 200:
                        org_info = o_resp.json().get("data") or {}
                except Exception:
                    pass

        dossier = assemble_preauth_package(
            patient_id=str(patient_id),
            icd10_code=icd10_code,
            resources=res_dicts,
            patient_profile=patient_profile,
            organization_info=org_info,
        )
        if export_audit:
            await emit_audit_event(
                service_name="fhir-service",
                action="PREAUTH_DOSSIER_EXPORT",
                resource_type="PreAuthDossier",
                tenant_id=user.tenant_id,
                user_id=user.user_id,
                user_role=user.role.value,
                patient_id=patient_id,
                resource_id=dossier["provenance_manifest"]["manifest_sha256"],
                details={"icd10_code": icd10_code, "readiness_score_pct": dossier["readiness_score_pct"]},
            )
        return dossier
    
    # ========================================================================
    # Validation
    # ========================================================================
    
    async def validate_resource(self, resource_data: dict) -> FHIRValidationResponse:
        """Validate a FHIR resource without storing it."""
        is_valid, errors, resource_type = fhir_parser.validate_resource(resource_data)
        return FHIRValidationResponse(
            valid=is_valid,
            resource_type=resource_type,
            errors=errors,
        )
    
    # ========================================================================
    # Statistics
    # ========================================================================
    
    async def get_statistics(self, tenant_id: uuid.UUID) -> FHIRStatisticsResponse:
        """Get statistics about ingested FHIR data."""
        # Total bundles
        bundle_count = await self.db.scalar(
            select(func.count()).select_from(FHIRBundle).where(
                FHIRBundle.tenant_id == tenant_id
            )
        )
        
        # Total resources
        resource_count = await self.db.scalar(
            select(func.count()).select_from(FHIRResource).where(
                FHIRResource.tenant_id == tenant_id,
                FHIRResource.status == "active",
            )
        )
        
        # Resources by type
        type_result = await self.db.execute(
            select(
                FHIRResource.resource_type,
                func.count(FHIRResource.id).label("count")
            )
            .where(
                FHIRResource.tenant_id == tenant_id,
                FHIRResource.status == "active",
            )
            .group_by(FHIRResource.resource_type)
        )
        resources_by_type = {row[0]: row[1] for row in type_result.all()}
        
        # Unique patients
        patient_count = await self.db.scalar(
            select(func.count(func.distinct(FHIRResource.patient_id)))
            .select_from(FHIRResource)
            .where(
                FHIRResource.tenant_id == tenant_id,
                FHIRResource.patient_id.isnot(None),
                FHIRResource.status == "active",
            )
        )
        
        # Unique organizations
        org_count = await self.db.scalar(
            select(func.count(func.distinct(FHIRResource.organization_id)))
            .select_from(FHIRResource)
            .where(
                FHIRResource.tenant_id == tenant_id,
                FHIRResource.organization_id.isnot(None),
                FHIRResource.status == "active",
            )
        )
        
        return FHIRStatisticsResponse(
            total_bundles=bundle_count or 0,
            total_resources=resource_count or 0,
            resources_by_type=resources_by_type,
            patients_count=patient_count or 0,
            organizations_count=org_count or 0,
            date_range={"min": None, "max": None},  # TODO: Calculate from data
        )
    
    # ========================================================================
    # Helpers
    # ========================================================================
    
    def _bundle_to_response(self, bundle: FHIRBundle) -> FHIRBundleResponse:
        return FHIRBundleResponse(
            id=bundle.id,
            tenant_id=bundle.tenant_id,
            organization_id=bundle.organization_id,
            bundle_type=bundle.bundle_type,
            bundle_identifier=bundle.bundle_identifier,
            resource_count=bundle.resource_count,
            status=bundle.status,
            error_message=bundle.error_message,
            source_system=bundle.source_system,
            ingested_at=bundle.ingested_at,
            processed_at=bundle.processed_at,
            created_at=bundle.created_at,
        )
    
    def _resource_to_response(self, resource: FHIRResource) -> FHIRResourceResponse:
        return FHIRResourceResponse(
            id=resource.id,
            tenant_id=resource.tenant_id,
            bundle_id=resource.bundle_id,
            resource_type=resource.resource_type,
            fhir_id=resource.fhir_id,
            fhir_version=resource.fhir_version,
            resource_data=resource.resource_data,
            patient_id=resource.patient_id,
            organization_id=resource.organization_id,
            source_system=resource.source_system,
            source_organization_name=resource.source_organization_name,
            status=resource.status,
            ingested_at=resource.ingested_at,
            created_at=resource.created_at,
        )
