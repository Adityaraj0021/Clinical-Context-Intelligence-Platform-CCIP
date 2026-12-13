"""
Vector Service — Qdrant Client

Async wrapper around qdrant-client for collection management,
upsert, and search operations.
"""

from typing import Any, Dict, List, Optional
from uuid import UUID

from qdrant_client import AsyncQdrantClient
from qdrant_client.models import (
    Distance,
    VectorParams,
    PointStruct,
    Filter,
    FieldCondition,
    MatchValue,
    ScoredPoint,
    UpdateStatus,
)

from app.config import settings
from shared.ccip_shared.logging import get_logger

logger = get_logger(__name__)

# Map config string → Qdrant Distance enum
_DISTANCE_MAP = {
    "Cosine": Distance.COSINE,
    "Dot": Distance.DOT,
    "Euclid": Distance.EUCLID,
}


class QdrantService:
    """
    Async Qdrant client wrapper.

    Handles collection lifecycle, point upsert, and nearest-neighbor search.
    """

    def __init__(self):
        self.client: Optional[AsyncQdrantClient] = None
        self.collection = settings.QDRANT_COLLECTION_NAME
        self.dimensions = settings.EMBEDDING_DIMENSIONS
        self.distance = _DISTANCE_MAP.get(settings.QDRANT_DISTANCE, Distance.COSINE)

    async def connect(self):
        """Create the async Qdrant client and ensure collection exists."""
        self.client = AsyncQdrantClient(
            host=settings.QDRANT_HOST,
            port=settings.QDRANT_PORT,
            api_key=settings.QDRANT_API_KEY or None,
            prefer_grpc=settings.QDRANT_USE_GRPC,
            grpc_port=settings.QDRANT_GRPC_PORT,
        )
        await self._ensure_collection()
        logger.info(f"Connected to Qdrant at {settings.qdrant_url}, collection={self.collection}")

    async def close(self):
        """Close the Qdrant client."""
        if self.client:
            await self.client.close()
            self.client = None

    async def _ensure_collection(self):
        """Create the collection if it doesn't exist."""
        collections = await self.client.get_collections()
        exists = any(c.name == self.collection for c in collections.collections)
        if not exists:
            await self.client.create_collection(
                collection_name=self.collection,
                vectors_config=VectorParams(
                    size=self.dimensions,
                    distance=self.distance,
                ),
            )
            logger.info(f"Created Qdrant collection: {self.collection}")
        else:
            logger.debug(f"Qdrant collection already exists: {self.collection}")

    # -------------------------------------------------------------------------
    # Point operations
    # -------------------------------------------------------------------------

    async def upsert_vector(
        self,
        point_id: str,
        vector: List[float],
        payload: Dict[str, Any],
    ) -> bool:
        """
        Upsert a single vector point.

        Args:
            point_id: Unique string ID for the point
            vector: Float embedding vector
            payload: Metadata stored alongside the vector

        Returns:
            True if successful
        """
        result = await self.client.upsert(
            collection_name=self.collection,
            points=[
                PointStruct(
                    id=_to_uint64(point_id),
                    vector=vector,
                    payload=payload,
                )
            ],
        )
        return result.status == UpdateStatus.COMPLETED

    async def upsert_batch(
        self,
        points: List[Dict[str, Any]],  # [{id, vector, payload}]
    ) -> int:
        """
        Upsert multiple points in one call.

        Returns:
            Number of points successfully upserted
        """
        qdrant_points = [
            PointStruct(
                id=_to_uint64(p["id"]),
                vector=p["vector"],
                payload=p["payload"],
            )
            for p in points
        ]

        result = await self.client.upsert(
            collection_name=self.collection,
            points=qdrant_points,
        )
        ok = result.status == UpdateStatus.COMPLETED
        return len(qdrant_points) if ok else 0

    async def delete_vector(self, point_id: str) -> bool:
        """Delete a single vector point."""
        from qdrant_client.models import PointIdsList
        result = await self.client.delete(
            collection_name=self.collection,
            points_selector=PointIdsList(points=[_to_uint64(point_id)]),
        )
        return result.status == UpdateStatus.COMPLETED

    async def delete_by_patient(self, patient_id: str, tenant_id: str) -> int:
        """Delete all vectors for a patient (used for GDPR erasure)."""
        from qdrant_client.models import FilterSelector
        result = await self.client.delete(
            collection_name=self.collection,
            points_selector=FilterSelector(
                filter=Filter(
                    must=[
                        FieldCondition(key="patient_id", match=MatchValue(value=patient_id)),
                        FieldCondition(key="tenant_id", match=MatchValue(value=tenant_id)),
                    ]
                )
            ),
        )
        return 1 if result.status == UpdateStatus.COMPLETED else 0

    # -------------------------------------------------------------------------
    # Search
    # -------------------------------------------------------------------------

    async def search(
        self,
        query_vector: List[float],
        top_k: int = 10,
        score_threshold: Optional[float] = None,
        filters: Optional[Dict[str, Any]] = None,
    ) -> List[ScoredPoint]:
        """
        Nearest-neighbour vector search.

        Args:
            query_vector: Embedded query
            top_k: Number of results
            score_threshold: Minimum similarity score (0–1 for cosine)
            filters: Payload field filters e.g. {"tenant_id": "...", "entity_type": "condition"}

        Returns:
            List of scored Qdrant points
        """
        qdrant_filter = _build_filter(filters) if filters else None

        if hasattr(self.client, "query_points"):
            try:
                response = await self.client.query_points(
                    collection_name=self.collection,
                    query=query_vector,
                    limit=top_k,
                    score_threshold=score_threshold,
                    query_filter=qdrant_filter,
                    with_payload=True,
                )
                return list(response.points)
            except Exception as exc:
                if "404" not in str(exc):
                    raise
                # Qdrant v1.7.4 does not support /points/query; use /points/search REST endpoint
                import httpx
                body: Dict[str, Any] = {
                    "vector": query_vector,
                    "limit": top_k,
                    "with_payload": True,
                }
                if score_threshold is not None:
                    body["score_threshold"] = score_threshold
                if qdrant_filter is not None:
                    body["filter"] = qdrant_filter.model_dump(exclude_none=True)
                headers = {"api-key": settings.QDRANT_API_KEY} if settings.QDRANT_API_KEY else {}
                async with httpx.AsyncClient(timeout=15.0) as client:
                    resp = await client.post(
                        f"{settings.qdrant_url}/collections/{self.collection}/points/search",
                        json=body,
                        headers=headers,
                    )
                    resp.raise_for_status()
                    items = resp.json().get("result", [])
                return [
                    ScoredPoint(
                        id=item["id"],
                        version=item.get("version", 0),
                        score=item.get("score", 0.0),
                        payload=item.get("payload"),
                    )
                    for item in items
                ]

        results = await self.client.search(
            collection_name=self.collection,
            query_vector=query_vector,
            limit=top_k,
            score_threshold=score_threshold,
            query_filter=qdrant_filter,
            with_payload=True,
        )
        return results

    async def get_collection_info(self) -> Dict[str, Any]:
        """Return collection statistics."""
        info = await self.client.get_collection(self.collection)
        return {
            "name": self.collection,
            "vectors_count": info.vectors_count,
            "indexed_vectors_count": info.indexed_vectors_count,
            "points_count": info.points_count,
            "status": str(info.status),
            "dimensions": self.dimensions,
            "distance": settings.QDRANT_DISTANCE,
        }


# -------------------------------------------------------------------------
# Helpers
# -------------------------------------------------------------------------

def _to_uint64(id_str: str) -> int:
    """Convert a UUID/string point ID to a deterministic uint64 for Qdrant.

    Uses MD5 (non-cryptographic, stable across runs) truncated to 63 bits
    to avoid Python's randomized hash() and reduce collision probability.
    """
    import hashlib as _hl
    digest = _hl.md5(id_str.encode("utf-8")).digest()
    return int.from_bytes(digest[:8], "big") >> 1  # 63-bit positive integer


def _build_filter(filters: Dict[str, Any]) -> Optional[Filter]:
    """Build a Qdrant Filter supporting exact matches and stigma-safe `must_not` category exclusions."""
    must_conditions: list[FieldCondition] = []
    must_not_conditions: list[FieldCondition] = []

    for k, v in filters.items():
        if v is None:
            continue
        if k == "excluded_categories" and isinstance(v, (list, tuple, set)):
            for cat in v:
                if cat:
                    must_not_conditions.append(
                        FieldCondition(key="sensitivity_category", match=MatchValue(value=str(cat)))
                    )
        elif k in ("date_from", "date_to"):
            # Handled alongside post-payload check when ISO date strings are used
            continue
        else:
            must_conditions.append(FieldCondition(key=k, match=MatchValue(value=v)))

    if not must_conditions and not must_not_conditions:
        return None
    return Filter(
        must=must_conditions or None,
        must_not=must_not_conditions or None,
    )


# Module-level singleton
_qdrant: Optional[QdrantService] = None


def get_qdrant() -> QdrantService:
    """Return (or lazily create) the global Qdrant service instance."""
    global _qdrant
    if _qdrant is None:
        _qdrant = QdrantService()
    return _qdrant

