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
from ccip_shared.errors import NotFoundError, ValidationError
from ccip_shared.logging import get_logger

logger = get_logger(__name__)


class ClinicalService:
    """
    Clinical data processing and entity resolution.
    
    Main responsibilities:
    1. Entity Resolution: Match entities across organizations
    2. Duplicate Detection: Find duplicate records
    3. Conflict Detection: Identify conflicting data
    4. Missing Data: Flag gaps in clinical history
    """
    
    def __init__(self, db: AsyncSession, tenant_id: UUID, user_id: UUID, user_role: str = "physician"):
        self.db = db
        self.tenant_id = tenant_id
        self.user_id = user_id
        self.user_role = user_role
        self.fuzzy_matcher = FuzzyMatcher(threshold=settings.FUZZY_MATCH_THRESHOLD)
        self.http_client = httpx.AsyncClient(timeout=30.0, trust_env=False)
    
    async def close(self):
        """Close HTTP client."""
        await self.http_client.aclose()
    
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
        """Extract observation data from FHIR Observation resource."""
        code = resource.get("code", {})
        coding = code.get("coding", [{}])[0] if code.get("coding") else {}
        
        value = resource.get("valueQuantity") or resource.get("valueString") or resource.get("valueCodeableConcept")
        value_str = ""
        if isinstance(value, dict):
            if "value" in value:
                value_str = f"{value.get('value')} {value.get('unit', '')}"
            elif "text" in value:
                value_str = value.get("text")
        elif isinstance(value, str):
            value_str = value
        
        return {
            "standard_code": coding.get("code"),
            "standard_system": coding.get("system"),
            "display_name": code.get("text") or coding.get("display", "Unknown observation"),
            "onset_date": self._parse_fhir_datetime(resource.get("effectiveDateTime")),
            "status": resource.get("status", "final"),
            "normalized_data": {
                "value": value_str,
                "category": resource.get("category", [{}])[0].get("coding", [{}])[0].get("code"),
                "interpretation": resource.get("interpretation", [{}])[0].get("coding", [{}])[0].get("code"),
            }
        }
    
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
    # Missing Data Detection
    # =========================================================================
    
    async def detect_missing_data_for_patient(self, patient_id: UUID) -> List[MissingDataAlert]:
        """
        Detect missing or incomplete data for a patient.
        
        Returns list of missing data alerts.
        """
        alerts = []
        
        # Example: Check for missing vital signs in the last 6 months
        # This is a simplified example - real implementation would be more sophisticated
        
        # TODO: Implement more sophisticated missing data detection
        
        return alerts
    
    # =========================================================================
    # Query Methods
    # =========================================================================
    
    async def get_resolved_entities(
        self,
        patient_id: UUID,
        entity_type: Optional[str] = None,
        limit: int = 50,
        offset: int = 0
    ) -> Tuple[List[ResolvedEntity], int]:
        """Get resolved entities for a patient."""
        query = select(ResolvedEntity).where(
            and_(
                ResolvedEntity.tenant_id == self.tenant_id,
                ResolvedEntity.patient_id == patient_id,
                ResolvedEntity.status == "active"
            )
        )
        
        if entity_type:
            query = query.where(ResolvedEntity.entity_type == entity_type)
        
        # Get total count
        count_query = select(func.count()).select_from(query.alias())
        total = await self.db.scalar(count_query)
        
        # Get paginated results
        query = query.limit(limit).offset(offset).order_by(ResolvedEntity.created_at.desc())
        result = await self.db.execute(query)
        entities = result.scalars().all()
        
        return entities, total or 0
    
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
