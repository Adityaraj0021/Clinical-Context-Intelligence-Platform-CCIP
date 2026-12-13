"""
Clinical Service — Business Logic

Entity resolution, duplicate detection, conflict management, and missing data identification.
"""

import asyncio
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple
from uuid import UUID
import time

import httpx
from sqlalchemy import and_, delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.fuzzy_matcher import FuzzyMatcher, MatchResult
from app.models import (
    Conflict, Duplicate, EntityLink, MissingDataAlert, ResolvedEntity
)
from app.open_loops import extract_orders_from_fhir_resources, match_result_to_loop
from app.terminology import normalize_term as normalize_local_term
from app.unit_normalizer import (
    compute_ckd_epi_egfr,
    deduplicate_same_sample_observations,
    detect_velocity_alerts,
    normalize_lab_value,
)
from ccip_shared.errors import NotFoundError, ValidationError
from ccip_shared.logging import get_logger
from ccip_shared.policy import ConsentScope, classify_sensitivity_category
from ccip_shared.terminology import TerminologySettings, UnifiedTerminologyClient

logger = get_logger(__name__)


def _build_clinical_terminology_client() -> UnifiedTerminologyClient:
    """Construct a UnifiedTerminologyClient from clinical service settings."""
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
            REDIS_URL=settings.redis_url,
        )
    )


class ClinicalService:
    """
    Clinical data processing and entity resolution.
    
    Main responsibilities:
    1. Entity Resolution: Match entities across organizations
    2. Duplicate Detection: Find duplicate records
    3. Conflict Detection: Identify conflicting data
    4. Missing Data: Flag gaps in clinical history
    """
    
    def __init__(
        self,
        db: AsyncSession,
        tenant_id: UUID,
        user_id: UUID,
        user_role: str = "physician",
        terminology_client: UnifiedTerminologyClient | None = None,
    ):
        self.db = db
        self.tenant_id = tenant_id
        self.user_id = user_id
        self.user_role = user_role
        self.fuzzy_matcher = FuzzyMatcher(threshold=settings.FUZZY_MATCH_THRESHOLD)
        self.http_client = httpx.AsyncClient(timeout=30.0, trust_env=False)
        self._owns_terminology_client = terminology_client is None
        self.terminology_client = terminology_client or _build_clinical_terminology_client()
    
    async def close(self):
        """Close HTTP and terminology clients."""
        await self.http_client.aclose()
        if self._owns_terminology_client and self.terminology_client is not None:
            await self.terminology_client.close()
    
    # =========================================================================
    # FHIR Data Retrieval
    # =========================================================================
    
    async def get_fhir_resources_for_patient(
        self,
        patient_id: UUID,
        resource_type: Optional[str] = None
    ) -> List[Dict[str, Any]]:
        """
        Fetch FHIR resources for a patient from FHIR Service.
        
        Args:
            patient_id: Patient UUID
            resource_type: Optional filter by resource type
        
        Returns:
            List of FHIR resource dictionaries
        """
        url = f"{settings.FHIR_SERVICE_URL}/api/v1/fhir/patients/{patient_id}/resources"
        params = {}
        if resource_type:
            params["resource_type"] = resource_type
        
        headers = {
            "X-User-Id": str(self.user_id),
            "X-Tenant-Id": str(self.tenant_id),
            "X-User-Role": self.user_role,
        }
        try:
            response = await self.http_client.get(url, params=params, headers=headers)
            response.raise_for_status()
            data = response.json()
            return data.get("data", {}).get("resources", [])
        except httpx.HTTPError as e:
            logger.error(f"Failed to fetch FHIR resources: {e}")
            return []
    
    # =========================================================================
    # Entity Resolution
    # =========================================================================
    
    async def resolve_entities_for_patient(
        self,
        patient_id: UUID,
        entity_types: Optional[List[str]] = None,
        reprocess: bool = False
    ) -> Dict[str, int]:
        """
        Resolve entities for a patient across all source systems.
        
        Steps:
        1. Fetch FHIR resources from FHIR Service
        2. Extract entities from resources
        3. Match entities using fuzzy matching
        4. Create/update resolved entities
        5. Detect duplicates and conflicts
        
        Args:
            patient_id: Patient UUID
            entity_types: Optional list of entity types to process
            reprocess: Force reprocessing even if already resolved
        
        Returns:
            Statistics dictionary
        """
        start_time = time.time()
        stats = {
            "entities_processed": 0,
            "entities_resolved": 0,
            "entities_linked": 0,
            "duplicates_detected": 0,
            "conflicts_detected": 0,
            "missing_data_alerts": 0,
        }
        
        # Define supported entity types
        supported_types = entity_types or [
            "condition", "medication", "procedure", "observation"
        ]
        
        for entity_type in supported_types:
            # Map entity type to FHIR resource type
            resource_type = self._entity_type_to_fhir_type(entity_type)
            
            # Fetch FHIR resources
            resources = await self.get_fhir_resources_for_patient(
                patient_id, resource_type
            )
            logger.info(f"Processing {len(resources)} {resource_type} resources for patient {patient_id}")
            
            for resource in resources:
                stats["entities_processed"] += 1
                
                # Extract entity data from FHIR resource
                entity_data = self._extract_entity_from_fhir(resource, entity_type)
                if not entity_data:
                    continue

                # Normalize via unified terminology service (CLNtk v3.0 / BHTS)
                entity_data = await self._normalize_entity_terminology(entity_data)
                
                # Find or create resolved entity
                resolved_entity = await self._find_or_create_resolved_entity(
                    patient_id, entity_data, resource, reprocess
                )
                
                if resolved_entity:
                    stats["entities_resolved"] += 1
                    stats["entities_linked"] += 1
        
        # Detect duplicates
        duplicates = await self.detect_duplicates_for_patient(patient_id)
        stats["duplicates_detected"] = len(duplicates)
        
        # Detect conflicts
        conflicts = await self.detect_conflicts_for_patient(patient_id)
        stats["conflicts_detected"] = len(conflicts)
        
        # Check for missing data
        missing_alerts = await self.detect_missing_data_for_patient(patient_id)
        stats["missing_data_alerts"] = len(missing_alerts)
        
        stats["processing_time_seconds"] = time.time() - start_time
        
        await self.db.commit()
        return stats
    
    def _entity_type_to_fhir_type(self, entity_type: str) -> str:
        """Map entity type to FHIR resource type."""
        mapping = {
            "condition": "Condition",
            "medication": "MedicationStatement",
            "procedure": "Procedure",
            "observation": "Observation",
        }
        return mapping.get(entity_type, entity_type.capitalize())
    
    def _extract_entity_from_fhir(
        self,
        fhir_resource: Dict[str, Any],
        entity_type: str
    ) -> Optional[Dict[str, Any]]:
        """
        Extract entity data from FHIR resource.
        
        Returns standardized entity dictionary.
        """
        resource_data = fhir_resource.get("resource_data", {})
        resource_type = resource_data.get("resourceType")
        
        if not resource_type:
            return None
        
        entity = {
            "entity_type": entity_type,
            "resource_id": fhir_resource["id"],
            "resource_type": resource_type,
            "organization_id": fhir_resource.get("organization_id"),
            "normalized_data": {},
        }
        
        # Extract based on resource type
        if resource_type == "Condition":
            entity.update(self._extract_condition_data(resource_data))
        elif resource_type in ("MedicationStatement", "MedicationRequest"):
            entity.update(self._extract_medication_data(resource_data))
        elif resource_type == "Procedure":
            entity.update(self._extract_procedure_data(resource_data))
        elif resource_type == "Observation":
            entity.update(self._extract_observation_data(resource_data))
        else:
            return None

        if not entity.get("display_name"):
            return None

        return entity
    
    def _extract_condition_data(self, resource: Dict[str, Any]) -> Dict[str, Any]:
        """Extract condition data from FHIR Condition resource."""
        code = resource.get("code", {})
        coding = code.get("coding", [{}])[0] if code.get("coding") else {}
        
        return {
            "standard_code": coding.get("code"),
            "standard_system": coding.get("system"),
            "display_name": code.get("text") or coding.get("display", "Unknown condition"),
            "onset_date": self._parse_fhir_datetime(resource.get("onsetDateTime")),
            "status": resource.get("clinicalStatus", {}).get("coding", [{}])[0].get("code", "active"),
            "severity": resource.get("severity", {}).get("coding", [{}])[0].get("code"),
            "normalized_data": {
                "category": resource.get("category", [{}])[0].get("coding", [{}])[0].get("code"),
                "verification_status": resource.get("verificationStatus", {}).get("coding", [{}])[0].get("code"),
                "body_site": resource.get("bodySite", [{}])[0].get("coding", [{}])[0].get("display"),
            }
        }
    
    def _extract_medication_data(self, resource: Dict[str, Any]) -> Dict[str, Any]:
        """Extract medication data from FHIR MedicationStatement/MedicationRequest resource."""
        medication = (resource.get("medication") or {}).get("concept") or resource.get("medicationCodeableConcept", {})
        coding = medication.get("coding", [{}])[0] if medication.get("coding") else {}
        
        dosage = resource.get("dosage", [{}])[0] if resource.get("dosage") else {}
        dose = dosage.get("doseAndRate", [{}])[0].get("doseQuantity", {}) if dosage else {}
        
        return {
            "standard_code": coding.get("code"),
            "standard_system": coding.get("system"),
            "display_name": medication.get("text") or coding.get("display", "Unknown medication"),
            "onset_date": self._parse_fhir_datetime(resource.get("effectiveDateTime")),
            "status": resource.get("status", "active"),
            "normalized_data": {
                "dosage": dose.get("value"),
                "dosage_unit": dose.get("unit"),
                "frequency": dosage.get("timing", {}).get("code", {}).get("text"),
                "route": dosage.get("route", {}).get("coding", [{}])[0].get("display"),
                "reason": resource.get("reasonCode", [{}])[0].get("text"),
            }
        }
    
    def _extract_procedure_data(self, resource: Dict[str, Any]) -> Dict[str, Any]:
        """Extract procedure data from FHIR Procedure resource."""
        code = resource.get("code", {})
        coding = code.get("coding", [{}])[0] if code.get("coding") else {}
        
        return {
            "standard_code": coding.get("code"),
            "standard_system": coding.get("system"),
            "display_name": code.get("text") or coding.get("display", "Unknown procedure"),
            "onset_date": self._parse_fhir_datetime(resource.get("performedDateTime")),
            "status": resource.get("status", "completed"),
            "normalized_data": {
                "category": resource.get("category", {}).get("coding", [{}])[0].get("code"),
                "body_site": resource.get("bodySite", [{}])[0].get("coding", [{}])[0].get("display"),
                "outcome": resource.get("outcome", {}).get("text"),
            }
        }
    
    def _extract_observation_data(self, resource: Dict[str, Any]) -> Dict[str, Any]:
        """Extract observation data from FHIR Observation resource with canonical unit normalization."""
        code = resource.get("code", {})
        coding = code.get("coding", [{}])[0] if code.get("coding") else {}
        display_name = code.get("text") or coding.get("display", "Unknown observation")

        value = resource.get("valueQuantity") or resource.get("valueString") or resource.get("valueCodeableConcept")
        value_str = ""
        explicit_unit = None
        if isinstance(value, dict):
            if "value" in value:
                explicit_unit = value.get("unit")
                value_str = f"{value.get('value')} {explicit_unit or ''}".strip()
            elif "text" in value:
                value_str = value.get("text") or ""
        elif isinstance(value, str):
            value_str = value

        norm_lab = normalize_lab_value(coding.get("code") or display_name, value_str, explicit_unit)
        canonical_str = (
            f"{norm_lab.canonical_value} {norm_lab.canonical_unit}".strip()
            if norm_lab.canonical_value is not None
            else value_str
        )

        return {
            "standard_code": norm_lab.loinc_code or coding.get("code"),
            "standard_system": "http://loinc.org" if norm_lab.loinc_code else coding.get("system"),
            "display_name": norm_lab.canonical_name or display_name,
            "onset_date": self._parse_fhir_datetime(resource.get("effectiveDateTime")),
            "status": resource.get("status", "final"),
            "normalized_data": {
                "value": canonical_str,
                "canonical_value": norm_lab.canonical_value,
                "canonical_unit": norm_lab.canonical_unit,
                "original_value": norm_lab.original_value,
                "original_unit": norm_lab.original_unit,
                "unit_converted": norm_lab.converted,
                "category": resource.get("category", [{}])[0].get("coding", [{}])[0].get("code"),
                "interpretation": resource.get("interpretation", [{}])[0].get("coding", [{}])[0].get("code"),
            }
        }

    async def _normalize_entity_terminology(self, entity_data: Dict[str, Any]) -> Dict[str, Any]:
        """
        Enrich extracted entity_data with canonical codes using UnifiedTerminologyClient:
        - observation -> CLNtk v3.0 -> BHTS fallback (LOINC / CLCI)
        - condition   -> BHTS (SNOMED CT / ICD-10)
        - medication  -> BHTS (CDCI) + local Indian FDC/AYUSH ingredient metadata
        - procedure   -> BHTS (SNOMED CT)

        Never crashes or fabricates codes when providers are disabled or unreachable.
        """
        entity_type = entity_data.get("entity_type", "")
        display_name = (entity_data.get("display_name") or "").strip()
        existing_code = entity_data.get("standard_code")
        existing_system = (entity_data.get("standard_system") or "").lower()
        normalized_data = dict(entity_data.get("normalized_data") or {})

        # Preserve local FDC / AYUSH ingredient awareness for medications
        if entity_type == "medication" and display_name:
            local_med = normalize_local_term(display_name, category="medication")
            if local_med.is_fdc or local_med.is_ayush:
                normalized_data["is_fdc"] = local_med.is_fdc
                normalized_data["is_ayush"] = local_med.is_ayush
                normalized_data["ingredients"] = [
                    ing.canonical_name for ing in local_med.ingredients
                ]
            category = "cdci"
        elif entity_type == "observation":
            category = "clci" if "clci" in existing_system else "loinc"
        elif entity_type == "condition":
            category = "icd10" if "icd-10" in existing_system else "snomed"
        else:
            category = "snomed"

        query_term = display_name or (str(existing_code) if existing_code else "")
        if not query_term:
            entity_data["normalized_data"] = normalized_data
            return entity_data

        res = await self.terminology_client.normalize_term(query_term, category=category)
        normalized_data["terminology_status"] = res.status
        if res.status == "ok" and res.best_match is not None:
            if existing_code and existing_code != res.best_match.code:
                normalized_data.setdefault("raw_code", existing_code)
                if entity_data.get("standard_system"):
                    normalized_data.setdefault("raw_system", entity_data.get("standard_system"))
            entity_data["standard_code"] = res.best_match.code
            entity_data["standard_system"] = res.best_match.system
            normalized_data["canonical_terminology"] = {
                "system": res.best_match.system,
                "code": res.best_match.code,
                "display": res.best_match.display,
                "provider": res.provider,
                "cached": res.cached,
            }
        elif res.status in ("unavailable", "blocked"):
            logger.warning(
                "clinical_terminology_normalization_fallback",
                entity_type=entity_type,
                status=res.status,
            )

        entity_data["normalized_data"] = normalized_data
        return entity_data
    
    def _parse_fhir_datetime(self, dt_str: Optional[str]) -> Optional[datetime]:
        """Parse FHIR datetime string."""
        if not dt_str:
            return None
        try:
            return datetime.fromisoformat(dt_str.replace("Z", "+00:00"))
        except Exception:
            return None
    
    async def _find_or_create_resolved_entity(
        self,
        patient_id: UUID,
        entity_data: Dict[str, Any],
        fhir_resource: Dict[str, Any],
        reprocess: bool
    ) -> Optional[ResolvedEntity]:
        """
        Find existing resolved entity or create new one.
        
        Uses fuzzy matching to link entities.
        """
        # Check if this resource is already linked (unless reprocessing)
        if not reprocess:
            stmt = select(EntityLink).where(
                EntityLink.source_resource_id == UUID(entity_data["resource_id"])
            )
            result = await self.db.execute(stmt)
            existing_link = result.scalar_one_or_none()
            if existing_link:
                # Already linked, return the resolved entity
                stmt = select(ResolvedEntity).where(
                    ResolvedEntity.id == existing_link.resolved_entity_id
                )
                result = await self.db.execute(stmt)
                return result.scalar_one_or_none()
        
        # Find candidate resolved entities for this patient and type
        stmt = select(ResolvedEntity).where(
            and_(
                ResolvedEntity.tenant_id == self.tenant_id,
                ResolvedEntity.patient_id == patient_id,
                ResolvedEntity.entity_type == entity_data["entity_type"],
                ResolvedEntity.status == "active"
            )
        )
        result = await self.db.execute(stmt)
        candidates = result.scalars().all()
        
        # Convert candidates to dict format for matching
        candidate_dicts = [
            {
                "standard_code": c.standard_code,
                "standard_system": c.standard_system,
                "display_name": c.display_name,
                "normalized_data": c.normalized_data,
            }
            for c in candidates
        ]
        
        # Find best match
        match_result = self.fuzzy_matcher.find_best_match(entity_data, candidate_dicts)
        
        if match_result:
            # Link to existing resolved entity
            candidate_idx, match = match_result
            resolved_entity = candidates[candidate_idx]
            
            # Create entity link
            await self._create_entity_link(
                resolved_entity.id,
                entity_data,
                fhir_resource,
                match
            )
            
            # Update resolved entity
            resolved_entity.source_count += 1
            resolved_entity.last_resolved_at = datetime.now(timezone.utc)
            
            return resolved_entity
        else:
            # Create new resolved entity
            sens_cat = classify_sensitivity_category(
                entity_data.get("standard_code"),
                entity_data.get("display_name"),
            )
            resolved_entity = ResolvedEntity(
                tenant_id=self.tenant_id,
                patient_id=patient_id,
                entity_type=entity_data["entity_type"],
                standard_code=entity_data.get("standard_code"),
                standard_system=entity_data.get("standard_system"),
                display_name=entity_data["display_name"],
                normalized_data=entity_data.get("normalized_data", {}),
                onset_date=entity_data.get("onset_date"),
                status=entity_data.get("status", "active"),
                severity=entity_data.get("severity"),
                source_trust=fhir_resource.get("source_trust")
                or (fhir_resource.get("resource_data") or {}).get("sourceTrust")
                or "hospital_verified",
                review_state=fhir_resource.get("review_state")
                or (fhir_resource.get("resource_data") or {}).get("reviewState")
                or "verified",
                sensitivity_category=sens_cat,
                confidence_score=settings.MIN_CONFIDENCE_SCORE,
                source_count=1,
                last_resolved_at=datetime.now(timezone.utc),
                resolved_by="fuzzy_matcher_v1"
            )
            self.db.add(resolved_entity)
            await self.db.flush()
            
            # Create entity link
            await self._create_entity_link(
                resolved_entity.id,
                entity_data,
                fhir_resource,
                MatchResult(
                    similarity_score=1.0,
                    match_method="new_entity",
                    match_reason="first_occurrence",
                    matched_fields=[]
                )
            )
            
            return resolved_entity
    
    async def _create_entity_link(
        self,
        resolved_entity_id: UUID,
        entity_data: Dict[str, Any],
        fhir_resource: Dict[str, Any],
        match: MatchResult
    ):
        """Create entity link between source resource and resolved entity."""
        src_id = UUID(entity_data["resource_id"])
        existing = (
            await self.db.execute(
                select(EntityLink).where(
                    EntityLink.resolved_entity_id == resolved_entity_id,
                    EntityLink.source_resource_id == src_id,
                )
            )
        ).scalar_one_or_none()
        link_meta = {
            "onset_date": entity_data["onset_date"].isoformat() if entity_data.get("onset_date") else None,
            "status": entity_data.get("status"),
            "dosage": (entity_data.get("normalized_data") or {}).get("dosage"),
        }
        if existing:
            existing.metadata_ = link_meta
            return

        link = EntityLink(
            resolved_entity_id=resolved_entity_id,
            source_resource_id=src_id,
            source_resource_type=entity_data["resource_type"],
            source_organization_id=entity_data.get("organization_id"),
            source_organization_name=fhir_resource.get("source_organization_name"),
            confidence_score=match.similarity_score,
            match_method=match.match_method,
            match_reason=match.match_reason,
            is_primary=match.similarity_score == 1.0,  # Perfect match is primary
            status="active",
            linked_by="fuzzy_matcher_v1",
            metadata_=link_meta,
        )
        self.db.add(link)
    
    # =========================================================================
    # Duplicate Detection
    # =========================================================================
    
    async def detect_duplicates_for_patient(self, patient_id: UUID) -> List[Duplicate]:
        """
        Detect duplicate FHIR resources for a patient.
        
        Returns list of detected duplicates.
        """
        await self.db.flush()
        # Get all resolved entities for patient (populate_existing ensures fresh entity_links)
        stmt = (
            select(ResolvedEntity)
            .where(
                and_(
                    ResolvedEntity.tenant_id == self.tenant_id,
                    ResolvedEntity.patient_id == patient_id,
                    ResolvedEntity.status == "active"
                )
            )
            .execution_options(populate_existing=True)
        )
        result = await self.db.execute(stmt)
        entities = result.scalars().all()
        
        # Convert to dict format
        entity_dicts = [
            {
                "id": str(e.id),
                "standard_code": e.standard_code,
                "standard_system": e.standard_system,
                "display_name": e.display_name,
                "normalized_data": e.normalized_data,
            }
            for e in entities
        ]
        
        # Detect duplicates
        duplicate_pairs = self.fuzzy_matcher.detect_duplicates(
            entity_dicts,
            duplicate_threshold=settings.DUPLICATE_THRESHOLD
        )
        
        # Create Duplicate records
        duplicates = []
        for idx1, idx2, match in duplicate_pairs:
            entity1 = entities[idx1]
            entity2 = entities[idx2]
            
            # Get first link for each entity to find source resources
            links1 = entity1.entity_links
            links2 = entity2.entity_links
            
            if not links1 or not links2:
                continue
            
            duplicate = Duplicate(
                tenant_id=self.tenant_id,
                patient_id=patient_id,
                resource_1_id=links1[0].source_resource_id,
                resource_2_id=links2[0].source_resource_id,
                resource_type=links1[0].source_resource_type,
                org_1_id=links1[0].source_organization_id,
                org_2_id=links2[0].source_organization_id,
                is_cross_hospital=(links1[0].source_organization_id != links2[0].source_organization_id),
                similarity_score=match.similarity_score,
                similarity_method=match.match_method,
                matching_fields=match.matched_fields,
                differing_fields=[],  # TODO: Implement field diff
                comparison_data={},
                status="pending",
                detection_algorithm="fuzzy_matcher_v1"
            )
            self.db.add(duplicate)
            duplicates.append(duplicate)
        
        # Also detect duplicate source links grouped under the same ResolvedEntity
        for entity in entities:
            links = list(entity.entity_links or [])
            if len(links) >= 2:
                for i in range(len(links) - 1):
                    l1, l2 = links[i], links[i + 1]
                    if l1.source_resource_id == l2.source_resource_id:
                        continue
                    existing_dup = (
                        await self.db.execute(
                            select(Duplicate).where(
                                Duplicate.tenant_id == self.tenant_id,
                                Duplicate.patient_id == patient_id,
                                Duplicate.resource_1_id == l1.source_resource_id,
                                Duplicate.resource_2_id == l2.source_resource_id,
                            )
                        )
                    ).scalar_one_or_none()
                    if existing_dup:
                        continue
                    dup = Duplicate(
                        tenant_id=self.tenant_id,
                        patient_id=patient_id,
                        resource_1_id=l1.source_resource_id,
                        resource_2_id=l2.source_resource_id,
                        resource_type=l1.source_resource_type,
                        org_1_id=l1.source_organization_id,
                        org_2_id=l2.source_organization_id,
                        is_cross_hospital=(l1.source_organization_id != l2.source_organization_id),
                        similarity_score=l2.confidence_score or 1.0,
                        similarity_method=l2.match_method or "entity_link",
                        matching_fields=["display_name", "standard_code"],
                        differing_fields=[],
                        comparison_data={},
                        status="pending",
                        detection_algorithm="fuzzy_matcher_v1",
                    )
                    self.db.add(dup)
                    duplicates.append(dup)

        return duplicates
    
    # =========================================================================
    # Conflict Detection
    # =========================================================================
    
    async def detect_conflicts_for_patient(self, patient_id: UUID) -> List[Conflict]:
        """
        Detect conflicting data across sources for a patient.
        
        Returns list of detected conflicts.
        """
        await self.db.flush()
        # Get resolved entities with multiple links (multiple sources)
        stmt = (
            select(ResolvedEntity)
            .where(
                and_(
                    ResolvedEntity.tenant_id == self.tenant_id,
                    ResolvedEntity.patient_id == patient_id,
                    ResolvedEntity.source_count > 1,
                    ResolvedEntity.status == "active"
                )
            )
            .execution_options(populate_existing=True)
        )
        result = await self.db.execute(stmt)
        entities = result.scalars().all()
        
        conflicts = []
        for entity in entities:
            # Check for conflicts in entity links
            entity_conflicts = self._detect_entity_conflicts(entity)
            conflicts.extend(entity_conflicts)
        
        return conflicts
    
    def _detect_entity_conflicts(self, entity: ResolvedEntity) -> List[Conflict]:
        """Detect conflicts within a single resolved entity."""
        conflicts = []
        links = entity.entity_links
        
        if len(links) < 2:
            return conflicts
        
        # Compare dates
        dates = [ (link.metadata_ or {}).get("onset_date") for link in links if (link.metadata_ or {}).get("onset_date") ]
        if len(set(dates)) > 1:
            conflict = Conflict(
                tenant_id=entity.tenant_id,
                patient_id=entity.patient_id,
                resolved_entity_id=entity.id,
                conflict_type="date",
                field_name="onset_date",
                conflicting_values={"dates": dates},
                severity="medium",
                clinical_impact="moderate",
                description=f"Multiple onset dates reported for {entity.display_name}",
                status="open",
                detection_algorithm="rule_based_v1"
            )
            self.db.add(conflict)
            conflicts.append(conflict)

        # Compare clinical statuses
        statuses = [ (link.metadata_ or {}).get("status") for link in links if (link.metadata_ or {}).get("status") ]
        if len(set(statuses)) > 1:
            conflict = Conflict(
                tenant_id=entity.tenant_id,
                patient_id=entity.patient_id,
                resolved_entity_id=entity.id,
                conflict_type="status",
                field_name="status",
                conflicting_values={"statuses": statuses},
                severity="high",
                clinical_impact="high",
                description=f"Conflicting status values reported for {entity.display_name}: {statuses}",
                status="open",
                detection_algorithm="rule_based_v1",
            )
            self.db.add(conflict)
            conflicts.append(conflict)

        # Compare dosages
        dosages = [ str((link.metadata_ or {}).get("dosage")) for link in links if (link.metadata_ or {}).get("dosage") is not None ]
        if len(set(dosages)) > 1:
            conflict = Conflict(
                tenant_id=entity.tenant_id,
                patient_id=entity.patient_id,
                resolved_entity_id=entity.id,
                conflict_type="dosage",
                field_name="dosage",
                conflicting_values={"dosages": dosages},
                severity="high",
                clinical_impact="high",
                description=f"Conflicting dosages reported for {entity.display_name}: {dosages}",
                status="open",
                detection_algorithm="rule_based_v1",
            )
            self.db.add(conflict)
            conflicts.append(conflict)

        if conflicts:
            entity.has_conflicts = True
        
        return conflicts
    
    # =========================================================================
    # Missing Data & Open-Loop Closure Engine
    # =========================================================================

    async def detect_missing_data_for_patient(self, patient_id: UUID) -> List[MissingDataAlert]:
        """
        Detect open diagnostic/referral follow-up loops from ServiceRequest/CarePlan/notes,
        automatically close loops fulfilled by subsequent Observation/DiagnosticReport results,
        and flag overdue high-risk orders for notification nudging.
        """
        all_resources = await self.get_fhir_resources_for_patient(patient_id)
        extracted_orders = extract_orders_from_fhir_resources(all_resources)
        result_resources = [
            r for r in all_resources
            if (r.get("resource_data") or {}).get("resourceType") in ("Observation", "DiagnosticReport")
            or r.get("resource_type") in ("Observation", "DiagnosticReport")
        ]

        existing_stmt = select(MissingDataAlert).where(
            and_(
                MissingDataAlert.tenant_id == self.tenant_id,
                MissingDataAlert.patient_id == patient_id,
            )
        )
        existing_alerts = list((await self.db.execute(existing_stmt)).scalars().all())
        open_by_code: dict[str, MissingDataAlert] = {
            (a.normalized_code or a.expected_field or "").lower(): a
            for a in existing_alerts
            if a.status == "open"
        }

        now = datetime.now(timezone.utc)
        touched_alerts: List[MissingDataAlert] = []

        for order in extracted_orders:
            key = (order.normalized_code or order.expected_field).lower()
            alert = open_by_code.get(key)
            if alert is None:
                due_at = now + timedelta(days=order.due_days)
                order_uuid = None
                if order.order_resource_id:
                    try:
                        order_uuid = UUID(str(order.order_resource_id))
                    except ValueError:
                        order_uuid = None
                alert = MissingDataAlert(
                    tenant_id=self.tenant_id,
                    patient_id=patient_id,
                    data_type="advised_investigation",
                    expected_field=order.expected_field,
                    normalized_code=order.normalized_code,
                    code_system=order.code_system,
                    risk_tier=order.risk_tier,
                    priority=order.priority,
                    context=order.context,
                    clinical_impact=f"{order.risk_tier.title()} follow-up investigation ordered",
                    detected_reason=order.context,
                    detection_method="open_loop_engine_v1",
                    expected_date_range_start=now,
                    expected_date_range_end=due_at,
                    due_at=due_at,
                    order_resource_id=order_uuid,
                    status="open",
                    metadata_={"risk_tier": order.risk_tier},
                )
                self.db.add(alert)
                open_by_code[key] = alert
                touched_alerts.append(alert)

        # Evaluate automatic cross-center loop closure & overdue nudges across all open alerts
        for alert in list(open_by_code.values()):
            match = match_result_to_loop(
                alert.normalized_code,
                alert.expected_field,
                result_resources,
                after_dt=alert.detected_at or alert.created_at,
            )
            if match:
                try:
                    alert.found_resource_id = UUID(str(match["id"]))
                except Exception:
                    pass
                alert.status = "found"
                alert.resolved_at = now
                alert.resolution_notes = (
                    f"Auto-closed via incoming {match.get('resource_type', 'Observation')} "
                    f"from {match.get('source_organization_name') or 'external/patient upload'}"
                )
                if alert not in touched_alerts:
                    touched_alerts.append(alert)
            elif alert.due_at and alert.due_at.replace(tzinfo=timezone.utc) <= now and alert.risk_tier in ("critical", "urgent"):
                await self._send_overdue_nudge(patient_id, alert, now)

        # Baseline clinical check: active Diabetes (E11) without recent HbA1c
        has_diabetes = any(
            (r.get("resource_data") or {}).get("resourceType") == "Condition"
            and "diabet" in str((r.get("resource_data") or {}).get("code", {})).lower()
            for r in all_resources
        )
        has_hba1c = any("hba1c" in str((r.get("resource_data") or {}).get("code", {})).lower() for r in result_resources)
        if has_diabetes and not has_hba1c and "4548-4" not in open_by_code:
            hba1c_alert = MissingDataAlert(
                tenant_id=self.tenant_id,
                patient_id=patient_id,
                data_type="lab_result",
                expected_field="Hemoglobin A1c",
                normalized_code="4548-4",
                code_system="LOINC",
                risk_tier="urgent",
                priority="high",
                context="Documented Diabetes Mellitus without HbA1c record",
                clinical_impact="Glycemic control monitoring gap",
                detected_reason="Clinical pathway rule: Diabetes requires periodic HbA1c",
                detection_method="clinical_pathway",
                due_at=now + timedelta(days=14),
                status="open",
            )
            self.db.add(hba1c_alert)
            touched_alerts.append(hba1c_alert)

        return touched_alerts

    async def close_open_loops_for_result(
        self,
        patient_id: UUID,
        result_resource: Dict[str, Any],
    ) -> List[MissingDataAlert]:
        """Close matching open diagnostic loops immediately when a new Observation/DiagnosticReport arrives."""
        stmt = select(MissingDataAlert).where(
            and_(
                MissingDataAlert.tenant_id == self.tenant_id,
                MissingDataAlert.patient_id == patient_id,
                MissingDataAlert.status == "open",
            )
        )
        open_alerts = list((await self.db.execute(stmt)).scalars().all())
        closed: List[MissingDataAlert] = []
        now = datetime.now(timezone.utc)
        for alert in open_alerts:
            match = match_result_to_loop(alert.normalized_code, alert.expected_field, [result_resource])
            if match:
                try:
                    alert.found_resource_id = UUID(str(match["id"]))
                except Exception:
                    pass
                alert.status = "found"
                alert.resolved_at = now
                alert.resolution_notes = (
                    f"Auto-closed via incoming {match.get('resource_type', 'Observation')} "
                    f"({match.get('source_organization_name') or 'cross-center upload'})"
                )
                closed.append(alert)
        if closed:
            await self.db.commit()
        return closed

    async def _send_overdue_nudge(
        self,
        patient_id: UUID,
        alert: MissingDataAlert,
        now: datetime,
    ) -> None:
        if alert.last_nudged_at and (now - alert.last_nudged_at.replace(tzinfo=timezone.utc)).total_seconds() < 86400:
            return
        headers = {
            "X-User-Id": str(self.user_id),
            "X-Tenant-Id": str(self.tenant_id),
            "X-User-Role": self.user_role,
        }
        try:
            await self.http_client.post(
                f"{settings.NOTIFICATION_SERVICE_URL}/api/v1/notifications/send",
                headers=headers,
                json={
                    "recipient_id": str(patient_id),
                    "channel": "email",
                    "recipient_address": f"patient-{patient_id}@ccip.local",
                    "priority": "high",
                    "template_code": "OVERDUE_CRITICAL_FOLLOWUP",
                    "template_data": {
                        "patient_name": str(patient_id)[:8],
                        "investigation_name": alert.expected_field or "Follow-up",
                        "code": alert.normalized_code or "N/A",
                        "risk_tier": alert.risk_tier or "urgent",
                        "due_at": alert.due_at.isoformat() if alert.due_at else "Overdue",
                        "reason": alert.detected_reason or alert.context or "Ordered investigation pending",
                    },
                },
            )
            alert.nudge_count = (alert.nudge_count or 0) + 1
            alert.last_nudged_at = now
        except Exception as exc:
            logger.debug("Overdue follow-up notification skipped: %s", exc)

    # =========================================================================
    # Lab Intelligence: Unit Normalization, Same-Sample Dedup, eGFR & Velocity
    # =========================================================================

    async def get_lab_intelligence(self, patient_id: UUID) -> Dict[str, Any]:
        """Compute canonical lab series, sourceTrust-deduplicated points, CKD-EPI eGFR, and velocity alerts."""
        from dataclasses import asdict

        obs_resources = await self.get_fhir_resources_for_patient(patient_id, "Observation")
        normalized_points: List[Dict[str, Any]] = []
        for r in obs_resources:
            rdata = r.get("resource_data") or {}
            code_obj = rdata.get("code") or {}
            coding = (code_obj.get("coding") or [{}])[0]
            test_name = code_obj.get("text") or coding.get("display") or "Observation"
            val_raw = (rdata.get("valueQuantity") or {}).get("value") or rdata.get("valueString") or ""
            unit_raw = (rdata.get("valueQuantity") or {}).get("unit") or ""
            norm_lab = normalize_lab_value(coding.get("code") or test_name, val_raw, unit_raw)
            trust = rdata.get("sourceTrust") or (r.get("metadata_") or {}).get("source_trust") or "hospital_verified"
            eff_date = rdata.get("effectiveDateTime") or (rdata.get("reportMeta") or {}).get("reportDate") or r.get("ingested_at")
            normalized_points.append(
                {
                    "resource_id": str(r.get("id")),
                    "test": norm_lab.canonical_name or test_name,
                    "canonical_name": norm_lab.canonical_name or test_name,
                    "loinc_code": norm_lab.loinc_code or coding.get("code") or "",
                    "original_value": norm_lab.original_value,
                    "original_unit": norm_lab.original_unit,
                    "canonical_value": norm_lab.canonical_value,
                    "canonical_unit": norm_lab.canonical_unit,
                    "unit_converted": norm_lab.converted,
                    "source_trust": trust,
                    "facility": r.get("source_organization_name") or (rdata.get("reportMeta") or {}).get("facility") or "Lab",
                    "date": str(eff_date or ""),
                }
            )

        deduped = deduplicate_same_sample_observations(normalized_points)
        velocity_alerts = [asdict(v) for v in detect_velocity_alerts(deduped)]

        # Optional patient demographics for CKD-EPI eGFR
        egfr_result = None
        latest_creat = next((o for o in reversed(deduped) if o.get("loinc_code") == "2160-0" and o.get("canonical_value")), None)
        if latest_creat:
            age_years, sex = await self._fetch_patient_age_sex(patient_id)
            if age_years and age_years > 0:
                egfr_result = compute_ckd_epi_egfr(float(latest_creat["canonical_value"]), age_years, sex)

        return {
            "patient_id": str(patient_id),
            "normalized_observations": deduped,
            "derived_egfr": egfr_result,
            "velocity_alerts": velocity_alerts,
            "raw_count": len(normalized_points),
            "deduplicated_count": len(deduped),
        }

    async def _fetch_patient_age_sex(self, patient_id: UUID) -> Tuple[Optional[float], Optional[str]]:
        headers = {
            "X-User-Id": str(self.user_id),
            "X-Tenant-Id": str(self.tenant_id),
            "X-User-Role": self.user_role,
        }
        try:
            resp = await self.http_client.get(
                f"{settings.PATIENT_SERVICE_URL}/api/v1/patients/{patient_id}",
                headers=headers,
            )
            if resp.status_code == 200:
                pdata = resp.json().get("data") or {}
                dob_str = pdata.get("date_of_birth")
                sex = pdata.get("gender")
                if dob_str:
                    dob = datetime.fromisoformat(str(dob_str).replace("Z", "+00:00"))
                    if dob.tzinfo is None:
                        dob = dob.replace(tzinfo=timezone.utc)
                    age = (datetime.now(timezone.utc) - dob).days / 365.25
                    return age, sex
        except Exception as exc:
            logger.debug("Could not fetch patient demographics for eGFR: %s", exc)
        return None, None
    
    # =========================================================================
    # Query Methods
    # =========================================================================
    
    async def get_resolved_entities(
        self,
        patient_id: UUID,
        entity_type: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
        consent_scope: Optional[ConsentScope] = None,
    ) -> Tuple[List[ResolvedEntity], int]:
        """Get resolved entities for a patient, enforcing stigma-safe consent scope."""
        query = select(ResolvedEntity).where(
            and_(
                ResolvedEntity.tenant_id == self.tenant_id,
                ResolvedEntity.patient_id == patient_id,
                ResolvedEntity.status == "active",
                or_(ResolvedEntity.review_state.is_(None), ResolvedEntity.review_state != "unverified_draft"),
            )
        )

        if entity_type:
            query = query.where(ResolvedEntity.entity_type == entity_type)
        if consent_scope and consent_scope.excluded_categories:
            query = query.where(
                or_(
                    ResolvedEntity.sensitivity_category.is_(None),
                    ~ResolvedEntity.sensitivity_category.in_(consent_scope.excluded_categories),
                )
            )

        query = query.order_by(ResolvedEntity.created_at.desc())
        result = await self.db.execute(query)
        entities = list(result.scalars().all())

        if consent_scope is not None:
            entities = [
                e for e in entities
                if consent_scope.is_item_allowed(
                    code=e.standard_code,
                    text_blob=e.display_name,
                    sensitivity_category=e.sensitivity_category,
                    recorded_at=e.onset_date or e.created_at,
                )
            ]

        total = len(entities)
        return entities[offset : offset + limit], total
    
    async def get_duplicates(
        self,
        patient_id: UUID,
        status: Optional[str] = None,
        limit: int = 50,
        offset: int = 0
    ) -> Tuple[List[Duplicate], int]:
        """Get duplicates for a patient."""
        query = select(Duplicate).where(
            and_(
                Duplicate.tenant_id == self.tenant_id,
                Duplicate.patient_id == patient_id
            )
        )
        
        if status:
            query = query.where(Duplicate.status == status)
        
        # Get total count
        count_query = select(func.count()).select_from(query.alias())
        total = await self.db.scalar(count_query)
        
        # Get paginated results
        query = query.limit(limit).offset(offset).order_by(Duplicate.detected_at.desc())
        result = await self.db.execute(query)
        duplicates = result.scalars().all()

        return duplicates, total or 0
    
    async def get_conflicts(
        self,
        patient_id: UUID,
        status: Optional[str] = None,
        limit: int = 50,
        offset: int = 0
    ) -> Tuple[List[Conflict], int]:
        """Get conflicts for a patient."""
        query = select(Conflict).where(
            and_(
                Conflict.tenant_id == self.tenant_id,
                Conflict.patient_id == patient_id
            )
        )
        
        if status:
            query = query.where(Conflict.status == status)
        
        # Get total count
        count_query = select(func.count()).select_from(query.alias())
        total = await self.db.scalar(count_query)
        
        # Get paginated results
        query = query.limit(limit).offset(offset).order_by(Conflict.detected_at.desc())
        result = await self.db.execute(query)
        conflicts = result.scalars().all()
        
        return conflicts, total or 0
    
    async def get_missing_data_alerts(
        self,
        patient_id: UUID,
        status: Optional[str] = None,
        limit: int = 50,
        offset: int = 0
    ) -> Tuple[List[MissingDataAlert], int]:
        """Get missing data alerts for a patient."""
        query = select(MissingDataAlert).where(
            and_(
                MissingDataAlert.tenant_id == self.tenant_id,
                MissingDataAlert.patient_id == patient_id
            )
        )
        
        if status:
            query = query.where(MissingDataAlert.status == status)
        
        # Get total count
        count_query = select(func.count()).select_from(query.alias())
        total = await self.db.scalar(count_query)
        
        # Get paginated results
        query = query.limit(limit).offset(offset).order_by(MissingDataAlert.detected_at.desc())
        result = await self.db.execute(query)
        alerts = result.scalars().all()
        
        return alerts, total or 0
