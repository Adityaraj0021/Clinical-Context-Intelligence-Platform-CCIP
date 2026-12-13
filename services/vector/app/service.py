"""
Vector Service — Business Logic

Orchestrates embedding generation, Qdrant upsert, and semantic search.
"""

import hashlib
import time
import uuid as _uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple
from uuid import UUID

import httpx
from sqlalchemy import select, delete
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.embedder import embedder as get_embedder
from app.qdrant_client import QdrantService
from app.models import VectorRecord, EmbeddingJob, SearchLog
from shared.ccip_shared.logging import get_logger
from shared.ccip_shared.policy import classify_sensitivity_category

logger = get_logger(__name__)


class VectorService:
    """
    Core vector service.

    - Embeds clinical text using the configured embedder
    - Stores vectors + metadata in Qdrant
    - Tracks metadata in PostgreSQL
    - Provides semantic search API
    """

    def __init__(
        self,
        db: AsyncSession,
        qdrant: QdrantService,
        tenant_id: UUID,
        user_id: UUID,
        user_role: str = "physician",
    ):
        self.db = db
        self.qdrant = qdrant
        self.tenant_id = tenant_id
        self.user_id = user_id
        self.user_role = user_role
        self.embedder = get_embedder()
        self.http = httpx.AsyncClient(timeout=30.0, trust_env=False)

    async def close(self):
        await self.http.aclose()

    # =========================================================================
    # Embed + Store
    # =========================================================================

    async def embed_and_store(
        self,
        text: str,
        source_id: str,
        source_service: str,
        entity_type: str,
        patient_id: Optional[UUID] = None,
        extra_payload: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """
        Embed a single text and store the vector in Qdrant.

        Returns metadata about the created vector record.
        """
        t_hash = hashlib.sha256(text.encode()).hexdigest()

        # Check for existing vector with same content (avoid re-embedding)
        existing = await self._find_by_hash(t_hash, source_id)
        if existing:
            logger.info(f"Vector already exists for source_id={source_id}, skipping embed")
            return {
                "vector_id": str(existing.id),
                "qdrant_point_id": existing.qdrant_point_id,
                "reused": True,
            }

        # Generate embedding
        vector = await self.embedder.embed_one(text)
        point_id = str(_uuid.uuid4())

        # Build Qdrant payload (including sensitivity_category for stigma-safe pre-filtering)
        sensitivity_cat = (extra_payload or {}).get("sensitivity_category") or classify_sensitivity_category(
            (extra_payload or {}).get("code"),
            text,
        )
        payload = {
            "tenant_id": str(self.tenant_id),
            "patient_id": str(patient_id) if patient_id else None,
            "source_id": source_id,
            "source_service": source_service,
            "entity_type": entity_type,
            "text_preview": text[:200],
            "sensitivity_category": sensitivity_cat,
            **(extra_payload or {}),
        }

        # Upsert to Qdrant
        ok = await self.qdrant.upsert_vector(point_id, vector, payload)
        if not ok:
            raise RuntimeError("Qdrant upsert failed")

        # Save metadata to PostgreSQL
        record = VectorRecord(
            tenant_id=self.tenant_id,
            patient_id=patient_id,
            source_id=source_id,
            source_service=source_service,
            entity_type=entity_type,
            qdrant_point_id=point_id,
            collection_name=settings.QDRANT_COLLECTION_NAME,
            text_content=text,
            text_hash=t_hash,
            text_length=len(text),
            embedding_model=self.embedder.model_name,
            embedding_dimensions=len(vector),
            embedding_provider=self.embedder.provider,
            payload=payload,
            last_embedded_at=datetime.now(timezone.utc),
        )
        self.db.add(record)
        await self.db.commit()
        await self.db.refresh(record)

        return {
            "vector_id": str(record.id),
            "qdrant_point_id": point_id,
            "reused": False,
            "dimensions": len(vector),
            "model": self.embedder.model_name,
        }

    async def embed_batch_texts(
        self,
        items: List[Dict[str, Any]],  # [{text, source_id, source_service, entity_type, patient_id?}]
        job_id: Optional[UUID] = None,
    ) -> Dict[str, Any]:
        """
        Embed and store a batch of texts efficiently.

        Uses one API call for the full batch (up to EMBEDDING_BATCH_SIZE at a time).
        """
        start = time.time()
        texts = [i["text"] for i in items]
        vectors = await self.embedder.embed_batch(texts)

        points = []
        records = []
        processed = 0
        failed = 0

        for item, vector in zip(items, vectors):
            try:
                t_hash = hashlib.sha256(item["text"].encode()).hexdigest()
                point_id = str(_uuid.uuid4())
                patient_id = item.get("patient_id")

                payload = {
                    "tenant_id": str(self.tenant_id),
                    "patient_id": str(patient_id) if patient_id else None,
                    "source_id": item["source_id"],
                    "source_service": item["source_service"],
                    "entity_type": item["entity_type"],
                    "text_preview": item["text"][:200],
                    **(item.get("extra_payload") or {}),
                }

                points.append({"id": point_id, "vector": vector, "payload": payload})

                records.append(
                    VectorRecord(
                        tenant_id=self.tenant_id,
                        patient_id=UUID(str(patient_id)) if patient_id else None,
                        source_id=item["source_id"],
                        source_service=item["source_service"],
                        entity_type=item["entity_type"],
                        qdrant_point_id=point_id,
                        collection_name=settings.QDRANT_COLLECTION_NAME,
                        text_content=item["text"],
                        text_hash=t_hash,
                        text_length=len(item["text"]),
                        embedding_model=self.embedder.model_name,
                        embedding_dimensions=len(vector),
                        embedding_provider=self.embedder.provider,
                        payload=payload,
                        last_embedded_at=datetime.now(timezone.utc),
                    )
                )
                processed += 1
            except Exception as e:
                logger.error(f"Failed to process item {item.get('source_id')}: {e}")
                failed += 1

        # Batch upsert to Qdrant
        upserted = await self.qdrant.upsert_batch(points)

        # Batch save to PostgreSQL; roll back Qdrant points if PG commit fails
        try:
            for rec in records:
                self.db.add(rec)
            await self.db.commit()
        except Exception:
            await self.db.rollback()
            for p in points:
                try:
                    await self.qdrant.delete_vector(p["id"])
                except Exception as cleanup_err:
                    logger.warning(f"Failed to roll back Qdrant point {p['id']}: {cleanup_err}")
            raise

        duration = int(time.time() - start)
        return {
            "total": len(items),
            "processed": processed,
            "vectors_created": upserted,
            "failed": failed,
            "duration_seconds": duration,
        }

    # =========================================================================
    # Patient-level operations
    # =========================================================================

    async def embed_patient_entities(self, patient_id: UUID) -> Dict[str, Any]:
        """
        Fetch resolved entities from Clinical Service and embed all of them.

        This is the main trigger after entity resolution completes.
        """
        # Create job record
        job = EmbeddingJob(
            tenant_id=self.tenant_id,
            patient_id=patient_id,
            job_type="patient_embed",
            status="running",
            started_at=datetime.now(timezone.utc),
        )
        self.db.add(job)
        await self.db.commit()

        try:
            entities = await self._fetch_clinical_entities(patient_id)
            items = []
            for e in entities:
                text = self._entity_to_text(e)
                if text.strip():
                    items.append({
                        "text": text,
                        "source_id": e["id"],
                        "source_service": "clinical",
                        "entity_type": e.get("entity_type", "unknown"),
                        "patient_id": str(patient_id),
                        "extra_payload": {
                            "code": e.get("standard_code"),
                            "system": e.get("standard_system"),
                            "confidence": e.get("confidence_score"),
                            "sensitivity_category": e.get("sensitivity_category")
                            or classify_sensitivity_category(e.get("standard_code"), text),
                            "clinical_date": e.get("onset_date"),
                        },
                    })

            job.total_items = len(items)
            stats = {}
            if items:
                stats = await self.embed_batch_texts(items, job_id=job.id)
                job.items_processed = stats["processed"]
                job.items_failed = stats["failed"]
                job.vectors_created = stats["vectors_created"]
            else:
                job.items_processed = 0

            job.status = "completed"
            job.completed_at = datetime.now(timezone.utc)
            stats["job_id"] = str(job.id)
            return stats

        except Exception as e:
            logger.error(f"Patient embed failed: {e}")
            job.status = "failed"
            job.error_message = str(e)
            raise
        finally:
            await self.db.commit()

    def _entity_to_text(self, entity: Dict[str, Any]) -> str:
        """Convert a resolved clinical entity to embeddable text."""
        parts = [entity.get("display_name", "")]
        if entity.get("standard_code"):
            parts.append(f"Code: {entity['standard_code']} ({entity.get('standard_system', '')})")
        normalized = entity.get("normalized_data", {})
        if isinstance(normalized, dict):
            for k, v in normalized.items():
                if v:
                    parts.append(f"{k}: {v}")
        return " | ".join(p for p in parts if p)

    async def _fetch_clinical_entities(self, patient_id: UUID) -> List[Dict[str, Any]]:
        """Call Clinical Service to fetch resolved entities."""
        url = f"{settings.CLINICAL_SERVICE_URL}/api/v1/clinical/entities"
        headers = {
            "X-User-Id": str(self.user_id),
            "X-Tenant-Id": str(self.tenant_id),
            "X-User-Role": self.user_role,
        }
        try:
            resp = await self.http.get(
                url,
                params={"patient_id": str(patient_id), "limit": 100},
                headers=headers,
            )
            resp.raise_for_status()
            return resp.json().get("data", [])
        except Exception as e:
            logger.error(f"Failed to fetch clinical entities: {e}")
            return []

    # =========================================================================
    # Semantic Search
    # =========================================================================

    async def semantic_search(
        self,
        query: str,
        top_k: int = 10,
        score_threshold: float = 0.6,
        entity_type: Optional[str] = None,
        patient_id: Optional[UUID] = None,
        excluded_categories: Optional[List[str]] = None,
        date_from: Optional[str] = None,
        date_to: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """
        Embed the query text and find the nearest clinical vectors.

        Filters by tenant (always), patient, entity_type, and stigma-safe consent exclusions.
        """
        t0 = time.time()
        query_vector = await self.embedder.embed_one(query)

        # Build filters (must_not sensitivity_category pushed down to Qdrant Filter)
        filters: Dict[str, Any] = {"tenant_id": str(self.tenant_id)}
        if patient_id:
            filters["patient_id"] = str(patient_id)
        if entity_type:
            filters["entity_type"] = entity_type
        if excluded_categories:
            filters["excluded_categories"] = list(excluded_categories)

        scored_points = await self.qdrant.search(
            query_vector=query_vector,
            top_k=top_k,
            score_threshold=score_threshold,
            filters=filters,
        )

        excluded_set = set(excluded_categories or [])
        results: List[Dict[str, Any]] = []
        for sp in scored_points:
            payload = sp.payload or {}
            cat = payload.get("sensitivity_category") or classify_sensitivity_category(
                payload.get("code"), payload.get("text_preview")
            )
            if cat and cat in excluded_set:
                continue
            cdate = payload.get("clinical_date")
            if cdate and (date_from or date_to):
                cday = str(cdate)[:10]
                if date_from and cday < str(date_from)[:10]:
                    continue
                if date_to and cday > str(date_to)[:10]:
                    continue
            results.append(
                {
                    "score": sp.score,
                    "entity_type": payload.get("entity_type"),
                    "source_id": payload.get("source_id"),
                    "source_service": payload.get("source_service"),
                    "patient_id": payload.get("patient_id"),
                    "text_preview": payload.get("text_preview"),
                    "code": payload.get("code"),
                    "system": payload.get("system"),
                    "point_id": str(sp.id),
                }
            )

        # Log the search
        exec_ms = int((time.time() - t0) * 1000)
        await self._log_search(
            query_text=query,
            entity_type_filter=entity_type,
            patient_id=patient_id,
            top_k=top_k,
            score_threshold=score_threshold,
            result_count=len(results),
            top_score=results[0]["score"] if results else None,
            execution_time_ms=exec_ms,
        )

        return results

    async def hybrid_search(
        self,
        query: str,
        metadata_filters: Dict[str, Any],
        top_k: int = 10,
        score_threshold: float = 0.5,
    ) -> List[Dict[str, Any]]:
        """
        Hybrid search: vector similarity + arbitrary payload field filters.

        metadata_filters can include any payload keys:
            {"entity_type": "condition", "patient_id": "...", "code": "E11"}
        """
        query_vector = await self.embedder.embed_one(query)

        # Always enforce tenant isolation
        filters = {"tenant_id": str(self.tenant_id), **metadata_filters}

        scored_points = await self.qdrant.search(
            query_vector=query_vector,
            top_k=top_k,
            score_threshold=score_threshold,
            filters=filters,
        )

        return [
            {
                "score": sp.score,
                **sp.payload,
                "point_id": str(sp.id),
            }
            for sp in scored_points
        ]

    # =========================================================================
    # Patient vector listing / deletion
    # =========================================================================

    async def list_patient_vectors(
        self, patient_id: UUID, entity_type: Optional[str] = None, limit: int = 100
    ) -> List[Dict[str, Any]]:
        """List vector metadata records for a patient from PostgreSQL."""
        stmt = (
            select(VectorRecord)
            .where(
                VectorRecord.tenant_id == self.tenant_id,
                VectorRecord.patient_id == patient_id,
                VectorRecord.is_active == True,
            )
            .limit(limit)
        )
        if entity_type:
            stmt = stmt.where(VectorRecord.entity_type == entity_type)

        result = await self.db.execute(stmt)
        records = result.scalars().all()

        return [
            {
                "id": str(r.id),
                "source_id": r.source_id,
                "entity_type": r.entity_type,
                "source_service": r.source_service,
                "text_length": r.text_length,
                "embedding_model": r.embedding_model,
                "embedding_provider": r.embedding_provider,
                "last_embedded_at": r.last_embedded_at.isoformat() if r.last_embedded_at else None,
                "qdrant_point_id": r.qdrant_point_id,
            }
            for r in records
        ]

    async def delete_patient_vectors(self, patient_id: UUID) -> Dict[str, int]:
        """
        Delete all vectors for a patient (GDPR erasure / patient deactivation).

        Removes from both Qdrant and PostgreSQL.
        """
        # Soft-delete in Qdrant
        await self.qdrant.delete_by_patient(str(patient_id), str(self.tenant_id))

        # Soft-delete in PostgreSQL
        stmt = (
            select(VectorRecord)
            .where(
                VectorRecord.tenant_id == self.tenant_id,
                VectorRecord.patient_id == patient_id,
            )
        )
        result = await self.db.execute(stmt)
        records = result.scalars().all()
        count = len(records)

        for rec in records:
            rec.is_active = False
        await self.db.commit()

        return {"deleted_count": count}

    # =========================================================================
    # Statistics
    # =========================================================================

    async def get_statistics(self) -> Dict[str, Any]:
        """Return vector store statistics."""
        collection_info = await self.qdrant.get_collection_info()

        # Count records by entity_type (from PostgreSQL)
        from sqlalchemy import func, text as sa_text
        result = await self.db.execute(
            sa_text(
                "SELECT entity_type, COUNT(*) as cnt FROM vector_schema.vector_records "
                "WHERE tenant_id = :tid AND is_active = true GROUP BY entity_type"
            ),
            {"tid": str(self.tenant_id)},
        )
        entity_counts = {row[0]: row[1] for row in result}

        return {
            "collection": collection_info,
            "entity_type_counts": entity_counts,
        }

    # =========================================================================
    # Helpers
    # =========================================================================

    async def _find_by_hash(self, text_hash: str, source_id: str) -> Optional[VectorRecord]:
        result = await self.db.execute(
            select(VectorRecord).where(
                VectorRecord.tenant_id == self.tenant_id,
                VectorRecord.text_hash == text_hash,
                VectorRecord.source_id == source_id,
                VectorRecord.is_active == True,
            )
        )
        return result.scalar_one_or_none()

    async def _log_search(self, **kwargs):
        """Persist a search log entry."""
        try:
            log = SearchLog(
                tenant_id=self.tenant_id,
                user_id=self.user_id,
                **kwargs,
            )
            self.db.add(log)
            await self.db.commit()
        except Exception as e:
            logger.warning(f"Failed to log search: {e}")

