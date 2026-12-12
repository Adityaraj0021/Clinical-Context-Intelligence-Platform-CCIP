"""
Knowledge Graph Service — Business Logic

Syncs resolved entities from Clinical Service to Neo4j graph.
Builds temporal clinical knowledge graph.
"""

import asyncio
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple
from uuid import UUID
import time
import hashlib

import httpx
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.neo4j_client import Neo4jClient
from app.models import GraphSyncJob, GraphNode
from app.graph_schema import NodeType, RelationshipType, get_cypher_for_constraints
from shared.ccip_shared.logging import get_logger

logger = get_logger(__name__)


class GraphService:
    """
    Knowledge graph management service.
    
    Syncs clinical entities to Neo4j and manages graph operations.
    """
    
    def __init__(
        self,
        db: AsyncSession,
        neo4j: Neo4jClient,
        tenant_id: UUID,
        user_id: UUID,
        user_role: str = "physician",
    ):
        self.db = db
        self.neo4j = neo4j
        self.tenant_id = tenant_id
        self.user_id = user_id
        self.user_role = user_role
        self.http_client = httpx.AsyncClient(timeout=30.0, trust_env=False)
    
    async def close(self):
        """Close HTTP client."""
        await self.http_client.aclose()
    
    # =========================================================================
    # Schema Initialization
    # =========================================================================
    
    async def initialize_schema(self) -> Dict[str, int]:
        """
        Initialize Neo4j schema (constraints and indexes).
        
        Should be run once on service startup.
        """
        queries = get_cypher_for_constraints()
        
        created_count = 0
        for query in queries:
            try:
                await self.neo4j.execute_write(query)
                created_count += 1
            except Exception as e:
                logger.warning(f"Schema creation warning: {e}")
        
        logger.info(f"Initialized schema: {created_count} constraints/indexes created")
        return {"constraints_created": created_count}
    
    # =========================================================================
    # Patient Graph Sync
    # =========================================================================
    
    async def sync_patient_graph(self, patient_id: UUID) -> Dict[str, Any]:
        """
        Sync patient's clinical entities to graph.
        
        Steps:
        1. Create sync job
        2. Fetch resolved entities from Clinical Service
        3. Create/update patient node
        4. Create/update entity nodes (conditions, medications, etc.)
        5. Create relationships
        6. Update sync job status
        
        Returns:
            Sync statistics
        """
        # Create sync job
        sync_job = GraphSyncJob(
            tenant_id=self.tenant_id,
            patient_id=patient_id,
            job_type="patient_sync",
            status="running",
            started_at=datetime.now(timezone.utc)
        )
        self.db.add(sync_job)
        await self.db.commit()
        
        start_time = time.time()
        stats = {
            "entities_processed": 0,
            "nodes_created": 0,
            "nodes_updated": 0,
            "relationships_created": 0
        }
        
        try:
            # 1. Create/update patient node
            patient_node_id = await self._create_patient_node(patient_id)
            stats["nodes_created"] += 1
            
            # 2. Fetch resolved entities from Clinical Service
            entities = await self._fetch_resolved_entities(patient_id)
            logger.info(f"Fetched {len(entities)} resolved entities for patient {patient_id}")
            
            # 3. Process each entity
            for entity in entities:
                stats["entities_processed"] += 1
                
                # Create entity node
                entity_node_id = await self._create_entity_node(entity)
                if entity_node_id:
                    stats["nodes_created"] += 1
                    
                    # Create relationship from patient to entity
                    rel_created = await self._create_patient_entity_relationship(
                        patient_node_id,
                        entity_node_id,
                        entity
                    )
                    if rel_created:
                        stats["relationships_created"] += 1
            
            # 4. Create inter-entity relationships (condition -> medication, etc.)
            inter_rels = await self._create_inter_entity_relationships(entities)
            stats["relationships_created"] += inter_rels

            # 5. Sync directly from fhir_schema.fhir_resources (documents, labs, conditions, medications)
            await self._sync_fhir_resources_to_neo4j(patient_id, stats)
            
            # Update sync job - success
            sync_job.status = "completed"
            sync_job.entities_processed = stats["entities_processed"]
            sync_job.nodes_created = stats["nodes_created"]
            sync_job.nodes_updated = stats["nodes_updated"]
            sync_job.relationships_created = stats["relationships_created"]
            sync_job.completed_at = datetime.now(timezone.utc)
            sync_job.duration_seconds = int(time.time() - start_time)
            
        except Exception as e:
            logger.error(f"Patient graph sync failed: {e}")
            sync_job.status = "failed"
            sync_job.error_message = str(e)
            raise
        finally:
            await self.db.commit()
        
        return stats
    
    async def _fetch_resolved_entities(self, patient_id: UUID) -> List[Dict[str, Any]]:
        """Fetch resolved entities from Clinical Service."""
        url = f"{settings.CLINICAL_SERVICE_URL}/api/v1/clinical/entities"
        params = {"patient_id": str(patient_id), "limit": 1000}
        
        headers = {
            "X-User-Id": str(self.user_id),
            "X-Tenant-Id": str(self.tenant_id),
            "X-User-Role": self.user_role,
        }
        try:
            response = await self.http_client.get(url, params=params, headers=headers)
            response.raise_for_status()
            data = response.json()
            return data.get("data", [])
        except httpx.HTTPError as e:
            logger.error(f"Failed to fetch entities: {e}")
            return []
    
    async def _create_patient_node(self, patient_id: UUID) -> str:
        """Create or update patient node in Neo4j."""
        properties = {
            "patient_id": str(patient_id),
            "tenant_id": str(self.tenant_id),
            "updated_at": datetime.now(timezone.utc).isoformat()
        }
        
        node_id = await self.neo4j.create_node(
            labels=[NodeType.PATIENT.value],
            properties=properties,
            merge_on=["patient_id", "tenant_id"]
        )
        
        return node_id
    
    async def _create_entity_node(self, entity: Dict[str, Any]) -> Optional[str]:
        """Create or update entity node (condition, medication, etc.)."""
        entity_type = entity.get("entity_type")
        
        # Map entity_type to NodeType
        node_type_map = {
            "condition": NodeType.CONDITION,
            "medication": NodeType.MEDICATION,
            "procedure": NodeType.PROCEDURE,
            "observation": NodeType.OBSERVATION,
        }
        
        node_type = node_type_map.get(entity_type)
        if not node_type:
            logger.warning(f"Unsupported entity type: {entity_type}")
            return None
        
        # Build properties
        properties = {
            f"{entity_type}_id": str(entity["id"]),
            "tenant_id": str(self.tenant_id),
            "name": entity.get("display_name", "Unknown"),
            "code": entity.get("standard_code"),
            "system": entity.get("standard_system"),
            "confidence_score": entity.get("confidence_score", 1.0),
            "source_count": entity.get("source_count", 1),
            "status": entity.get("status", "active"),
            "onset_date": entity.get("onset_date"),
            "updated_at": datetime.now(timezone.utc).isoformat()
        }
        
        # Add entity-specific properties
        normalized_data = entity.get("normalized_data", {})
        if entity_type == "medication":
            properties.update({
                "dosage": normalized_data.get("dosage"),
                "frequency": normalized_data.get("frequency"),
                "route": normalized_data.get("route")
            })
        elif entity_type == "condition":
            properties.update({
                "severity": entity.get("severity"),
                "category": normalized_data.get("category")
            })
        elif entity_type == "observation":
            properties.update({
                "value": normalized_data.get("value"),
                "unit": normalized_data.get("unit")
            })
        
        # Remove None values
        properties = {k: v for k, v in properties.items() if v is not None}
        
        node_id = await self.neo4j.create_node(
            labels=[node_type.value],
            properties=properties,
            merge_on=[f"{entity_type}_id", "tenant_id"]
        )
        
        # Track in PostgreSQL metadata
        await self._track_graph_node(node_id, node_type.value, entity["id"])
        
        return node_id
    
    async def _create_patient_entity_relationship(
        self,
        patient_node_id: str,
        entity_node_id: str,
        entity: Dict[str, Any]
    ) -> bool:
        """Create relationship from patient to entity."""
        entity_type = entity.get("entity_type")
        
        # Map entity_type to relationship type
        rel_type_map = {
            "condition": RelationshipType.HAS_CONDITION,
            "medication": RelationshipType.TAKES_MEDICATION,
            "procedure": RelationshipType.UNDERWENT_PROCEDURE,
            "observation": RelationshipType.HAS_OBSERVATION,
        }
        
        rel_type = rel_type_map.get(entity_type)
        if not rel_type:
            return False
        
        # Build relationship properties
        rel_props = {
            "created_at": datetime.now(timezone.utc).isoformat(),
            "confidence": entity.get("confidence_score", 1.0),
            "status": entity.get("status", "active")
        }
        
        # Add date property based on entity type
        if entity_type == "condition":
            rel_props["onset_date"] = entity.get("onset_date")
        elif entity_type == "medication":
            rel_props["start_date"] = entity.get("onset_date")
        elif entity_type == "procedure":
            rel_props["procedure_date"] = entity.get("onset_date")
        elif entity_type == "observation":
            rel_props["observation_date"] = entity.get("onset_date")
        
        # Remove None values
        rel_props = {k: v for k, v in rel_props.items() if v is not None}
        
        rel_id = await self.neo4j.create_relationship(
            patient_node_id,
            entity_node_id,
            rel_type.value,
            rel_props
        )
        
        return rel_id is not None
    
    async def _create_inter_entity_relationships(self, entities: List[Dict[str, Any]]) -> int:
        """
        Create relationships between entities.
        
        E.g., condition -> medication (TREATED_WITH)
        """
        # TODO: Implement based on entity metadata and normalized data
        # For now, return 0
        return 0

    async def _sync_fhir_resources_to_neo4j(self, patient_id: UUID, stats: Dict[str, int]) -> None:
        """Idempotently MERGE DocumentReference, Observation, Condition, and MedicationRequest nodes from fhir_schema."""
        rows = (
            await self.db.execute(
                text(
                    "SELECT bundle_id, resource_type, fhir_id, resource_data, source_organization_name, ingested_at "
                    "FROM fhir_schema.fhir_resources "
                    "WHERE tenant_id = :tid AND patient_id = :pid AND is_deleted = false "
                    "ORDER BY ingested_at ASC"
                ),
                {"tid": str(self.tenant_id), "pid": str(patient_id)},
            )
        ).mappings().all()

        pid_str = str(patient_id)
        tid_str = str(self.tenant_id)

        for row in rows:
            rtype = row["resource_type"]
            rdata = row["resource_data"] or {}
            bid_str = str(row["bundle_id"]) if row["bundle_id"] else None
            fid_str = row["fhir_id"]

            if rtype == "DocumentReference":
                filename = (
                    (rdata.get("content") or [{}])[0].get("attachment", {}).get("title")
                    or "Clinical Document"
                )
                facility = rdata.get("facility") or row["source_organization_name"]
                doctor = rdata.get("doctorName")
                report_date = rdata.get("reportDate") or (
                    row["ingested_at"].strftime("%Y-%m-%d") if row["ingested_at"] else None
                )
                doc_key = bid_str or fid_str
                await self.neo4j.execute_write(
                    """
                    MATCH (p:Patient {patient_id: $pid, tenant_id: $tid})
                    MERGE (d:Document {bundle_id: $doc_key, tenant_id: $tid})
                    SET d.name = $filename,
                        d.doc_type = $doc_type,
                        d.report_date = $report_date,
                        d.summary = $summary
                    MERGE (p)-[:HAS_DOCUMENT]->(d)
                    """,
                    {
                        "pid": pid_str,
                        "tid": tid_str,
                        "doc_key": doc_key,
                        "filename": filename,
                        "doc_type": (rdata.get("type") or {}).get("text", "DiagnosticReport"),
                        "report_date": report_date,
                        "summary": rdata.get("description", ""),
                    },
                )
                stats["entities_processed"] += 1
                stats["nodes_created"] += 1
                stats["relationships_created"] += 1

                if facility:
                    await self.neo4j.execute_write(
                        """
                        MATCH (d:Document {bundle_id: $doc_key, tenant_id: $tid})
                        MERGE (f:Facility {canonical_name: $canon, tenant_id: $tid})
                        SET f.name = $facility
                        MERGE (d)-[:PERFORMED_AT]->(f)
                        """,
                        {
                            "doc_key": doc_key,
                            "tid": tid_str,
                            "canon": facility.strip().lower(),
                            "facility": facility.strip(),
                        },
                    )
                    stats["nodes_created"] += 1
                    stats["relationships_created"] += 1

                if doctor:
                    await self.neo4j.execute_write(
                        """
                        MATCH (d:Document {bundle_id: $doc_key, tenant_id: $tid})
                        MERGE (dr:Practitioner {canonical_name: $canon, tenant_id: $tid})
                        SET dr.name = $doctor
                        MERGE (d)-[:ORDERED_BY]->(dr)
                        """,
                        {
                            "doc_key": doc_key,
                            "tid": tid_str,
                            "canon": doctor.strip().lower(),
                            "doctor": doctor.strip(),
                        },
                    )
                    stats["nodes_created"] += 1
                    stats["relationships_created"] += 1

            elif rtype == "Observation":
                test_name = (rdata.get("code") or {}).get("text") or "Observation"
                val_str = rdata.get("valueString") or ""
                ref_range = ((rdata.get("referenceRange") or [{}])[0]).get("text", "")
                status_str = ((rdata.get("interpretation") or [{}])[0]).get("text", "Verified")
                report_meta = rdata.get("reportMeta") or {}
                report_date = report_meta.get("reportDate") or (
                    row["ingested_at"].strftime("%Y-%m-%d") if row["ingested_at"] else None
                )
                await self.neo4j.execute_write(
                    """
                    MATCH (p:Patient {patient_id: $pid, tenant_id: $tid})
                    MERGE (o:Observation {fhir_id: $fid, tenant_id: $tid})
                    SET o.name = $label,
                        o.test_name = $test_name,
                        o.value = $val_str,
                        o.status = $status_str,
                        o.reference_range = $ref_range,
                        o.report_date = $report_date
                    MERGE (lt:LabTest {canonical_name: $canon, tenant_id: $tid})
                    SET lt.name = $test_name
                    MERGE (o)-[:MEASURES]->(lt)
                    WITH p, o
                    OPTIONAL MATCH (d:Document {bundle_id: $bid, tenant_id: $tid})
                    FOREACH (_ IN CASE WHEN d IS NOT NULL THEN [1] ELSE [] END |
                        MERGE (d)-[:RECORDED]->(o)
                    )
                    FOREACH (_ IN CASE WHEN d IS NULL THEN [1] ELSE [] END |
                        MERGE (p)-[:HAS_OBSERVATION]->(o)
                    )
                    """,
                    {
                        "pid": pid_str,
                        "tid": tid_str,
                        "fid": fid_str,
                        "bid": bid_str or "",
                        "label": f"{test_name}: {val_str}".strip(),
                        "test_name": test_name,
                        "canon": test_name.strip().lower(),
                        "val_str": val_str,
                        "status_str": status_str,
                        "ref_range": ref_range,
                        "report_date": report_date,
                    },
                )
                stats["entities_processed"] += 1
                stats["nodes_created"] += 2
                stats["relationships_created"] += 2

            elif rtype == "Condition":
                cond_name = (rdata.get("code") or {}).get("text") or "Condition"
                await self.neo4j.execute_write(
                    """
                    MATCH (p:Patient {patient_id: $pid, tenant_id: $tid})
                    MERGE (c:Condition {canonical_name: $canon, tenant_id: $tid})
                    SET c.name = $cond_name
                    MERGE (p)-[:HAS_CONDITION]->(c)
                    """,
                    {
                        "pid": pid_str,
                        "tid": tid_str,
                        "canon": cond_name.strip().lower(),
                        "cond_name": cond_name,
                    },
                )
                stats["entities_processed"] += 1
                stats["nodes_created"] += 1
                stats["relationships_created"] += 1

            elif rtype == "MedicationRequest":
                med_name = (rdata.get("medicationCodeableConcept") or {}).get("text") or "Medication"
                await self.neo4j.execute_write(
                    """
                    MATCH (p:Patient {patient_id: $pid, tenant_id: $tid})
                    MERGE (pe:PrescriptionEvent {fhir_id: $fid, tenant_id: $tid})
                    SET pe.name = $med_name
                    MERGE (m:Medication {canonical_name: $canon, tenant_id: $tid})
                    SET m.name = $med_name
                    MERGE (p)-[:PRESCRIBED]->(pe)
                    MERGE (pe)-[:FOR_MEDICATION]->(m)
                    """,
                    {
                        "pid": pid_str,
                        "tid": tid_str,
                        "fid": fid_str,
                        "canon": med_name.strip().lower(),
                        "med_name": med_name,
                    },
                )
                stats["entities_processed"] += 1
                stats["nodes_created"] += 2
                stats["relationships_created"] += 2
    
    async def _track_graph_node(self, neo4j_element_id: str, node_type: str, source_entity_id: UUID):
        """Track node in PostgreSQL metadata."""
        graph_node = GraphNode(
            tenant_id=self.tenant_id,
            neo4j_element_id=neo4j_element_id,
            node_type=node_type,
            source_entity_id=source_entity_id,
            source_service="clinical",
            last_synced_at=datetime.now(timezone.utc)
        )
        self.db.add(graph_node)
    
    # =========================================================================
    # Graph Queries
    # =========================================================================
    
    async def get_patient_graph(
        self,
        patient_id: UUID,
        max_depth: int = 2,
        entity_types: Optional[List[str]] = None
    ) -> Dict[str, Any]:
        """
        Get patient's clinical knowledge graph.
        
        Returns:
            Graph with nodes and relationships
        """
        # Find patient node elementId
        patient_rows = await self.neo4j.execute_query(
            """
            MATCH (p:Patient {patient_id: $patient_id, tenant_id: $tenant_id})
            RETURN elementId(p) AS id
            LIMIT 1
            """,
            {"patient_id": str(patient_id), "tenant_id": str(self.tenant_id)},
        )

        if not patient_rows:
            return {"nodes": [], "relationships": []}

        patient_node_id = patient_rows[0]["id"]
        
        # Traverse graph
        graph = await self.neo4j.traverse_graph(
            start_node_id=patient_node_id,
            max_depth=max_depth
        )
        
        return graph
    
    async def get_condition_timeline(self, patient_id: UUID) -> List[Dict[str, Any]]:
        """
        Get chronological timeline of conditions for a patient.
        
        Returns:
            List of conditions ordered by onset date
        """
        cypher = """
        MATCH (p:Patient {patient_id: $patient_id, tenant_id: $tenant_id})-[r:HAS_CONDITION]->(c:Condition)
        WHERE r.onset_date IS NOT NULL
        RETURN c.name as condition, c.code as code, r.onset_date as onset_date, r.status as status
        ORDER BY r.onset_date DESC
        """
        
        params = {
            "patient_id": str(patient_id),
            "tenant_id": str(self.tenant_id)
        }
        
        results = await self.neo4j.execute_cypher(cypher, params)
        return results
    
    async def get_medication_history(self, patient_id: UUID) -> List[Dict[str, Any]]:
        """
        Get medication history for a patient.
        
        Returns:
            List of medications with dates
        """
        cypher = """
        MATCH (p:Patient {patient_id: $patient_id, tenant_id: $tenant_id})-[r:TAKES_MEDICATION]->(m:Medication)
        WHERE r.start_date IS NOT NULL
        RETURN m.name as medication, m.code as code, r.start_date as start_date, 
               r.status as status, m.dosage as dosage
        ORDER BY r.start_date DESC
        """
        
        params = {
            "patient_id": str(patient_id),
            "tenant_id": str(self.tenant_id)
        }
        
        results = await self.neo4j.execute_cypher(cypher, params)
        return results
    
    async def find_related_patients(
        self,
        patient_id: UUID,
        similarity_criteria: str = "conditions"
    ) -> List[Dict[str, Any]]:
        """
        Find patients with similar clinical profiles.
        
        Args:
            patient_id: Reference patient
            similarity_criteria: "conditions", "medications", or "procedures"
        
        Returns:
            List of similar patients with similarity score
        """
        if similarity_criteria == "conditions":
            cypher = """
            MATCH (p1:Patient {patient_id: $patient_id, tenant_id: $tenant_id})-[:HAS_CONDITION]->(c:Condition)
            MATCH (p2:Patient {tenant_id: $tenant_id})-[:HAS_CONDITION]->(c)
            WHERE p1 <> p2
            WITH p2, count(DISTINCT c) as common_conditions
            RETURN p2.patient_id as patient_id, common_conditions
            ORDER BY common_conditions DESC
            LIMIT 10
            """
        else:
            return []
        
        params = {
            "patient_id": str(patient_id),
            "tenant_id": str(self.tenant_id)
        }
        
        results = await self.neo4j.execute_cypher(cypher, params)
        return results
    
    async def get_graph_statistics(self) -> Dict[str, Any]:
        """
        Get statistics about the knowledge graph.
        
        Returns:
            Node counts, relationship counts, etc.
        """
        stats = {}
        
        # Count nodes by type
        for node_type in ["Patient", "Condition", "Medication", "Procedure", "Observation"]:
            cypher = f"""
            MATCH (n:{node_type} {{tenant_id: $tenant_id}})
            RETURN count(n) as count
            """
            result = await self.neo4j.execute_cypher(cypher, {"tenant_id": str(self.tenant_id)})
            stats[f"{node_type.lower()}_count"] = result[0]["count"] if result else 0
        
        # Count relationships
        cypher = """
        MATCH ()-[r]->()
        RETURN count(r) as count
        """
        result = await self.neo4j.execute_cypher(cypher)
        stats["total_relationships"] = result[0]["count"] if result else 0
        
        return stats
