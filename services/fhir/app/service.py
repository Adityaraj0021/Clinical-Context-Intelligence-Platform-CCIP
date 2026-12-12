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
from shared.ccip_shared.schemas import UserContext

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


class FHIRService:
    def __init__(self, db: AsyncSession):
        self.db = db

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

        facility = parsed.metadata.get("facility")
        doctor_name = parsed.metadata.get("doctor_name")
        report_date = parsed.metadata.get("report_date")
        summary = await self._maybe_generate_ai_summary(
            parsed.extracted_text, parsed.metadata.get("summary", "")
        )
        is_provider_upload = user.role.value in ("hospital_admin", "physician")
        source_trust = "hospital_verified" if is_provider_upload else "patient_self_uploaded"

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
                "clinicianVerified": is_provider_upload,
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
            },
        )
        self.db.add(doc_resource)
        resource_count = 1

        for idx, obs in enumerate(parsed.observations):
            obs_id = f"obs-{bundle.id}-{idx}"
            obs_status = obs.get("status", "Verified")
            self.db.add(
                FHIRResource(
                    tenant_id=user.tenant_id,
                    bundle_id=bundle.id,
                    resource_type="Observation",
                    fhir_id=obs_id,
                    patient_id=verification.patient_id,
                    organization_id=org_id,
                    source_system=source_system or f"upload:{user.role.value}",
                    source_organization_name=facility,
                    status="active",
                    resource_data={
                        "resourceType": "Observation",
                        "id": obs_id,
                        "status": "final",
                        "code": {"text": obs["test"]},
                        "subject": {"reference": f"Patient/{verification.patient_id}"},
                        "valueString": f"{obs['value']} {obs.get('unit', '')}".strip(),
                        "referenceRange": [{"text": obs["reference_range"]}] if obs.get("reference_range") else [],
                        "interpretation": [{"text": obs_status}],
                        "reportMeta": {
                            "bundleId": str(bundle.id),
                            "filename": filename,
                            "facility": facility,
                            "reportDate": report_date,
                        },
                    },
                    metadata_={
                        "bundle_id": str(bundle.id),
                        "filename": filename,
                        "facility": facility,
                        "report_date": report_date,
                        "status": obs_status,
                    },
                )
            )
            resource_count += 1

        bundle.resource_count = resource_count
        bundle.status = "completed"
        bundle.processed_at = datetime.utcnow()
        await self.db.commit()

        kg_synced = await self._trigger_downstream_sync(
            user=user,
            patient_id=verification.patient_id,
            bundle_id=bundle.id,
            extracted_text=parsed.extracted_text,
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
        
        # Extract metadata
        metadata = fhir_parser.extract_metadata(resource_data)
        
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
    ) -> tuple[list[FHIRResourceResponse], int]:
        """List all resources for a specific patient."""
        conditions = [
            FHIRResource.tenant_id == tenant_id,
            FHIRResource.patient_id == patient_id,
            FHIRResource.status == "active",
        ]
        if resource_type:
            conditions.append(FHIRResource.resource_type == resource_type)

        # Count
        count_result = await self.db.execute(
            select(func.count()).select_from(FHIRResource).where(*conditions)
        )
        total = count_result.scalar()
        
        # Query
        result = await self.db.execute(
            select(FHIRResource)
            .where(*conditions)
            .order_by(FHIRResource.resource_type, FHIRResource.ingested_at.desc())
            .offset(skip)
            .limit(limit)
        )
        resources = result.scalars().all()
        return [self._resource_to_response(r) for r in resources], total
    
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
