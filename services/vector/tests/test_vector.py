"""
Vector Service — Unit Tests

Tests for embedding logic, Qdrant client, service operations, and search.
"""

import hashlib
import uuid
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.embedder import text_hash, _truncate_text, LocalEmbedder


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

TENANT_ID = uuid.uuid4()
PATIENT_ID = uuid.uuid4()
USER_ID = uuid.uuid4()

SAMPLE_TEXT = "Type 2 Diabetes Mellitus | Code: E11 (ICD-10) | severity: moderate"
SAMPLE_VECTOR = [0.1] * 1536  # Fake 1536-dim vector


@pytest.fixture
def mock_qdrant():
    qdrant = AsyncMock()
    qdrant.upsert_vector = AsyncMock(return_value=True)
    qdrant.upsert_batch = AsyncMock(return_value=5)
    qdrant.search = AsyncMock(return_value=[])
    qdrant.delete_by_patient = AsyncMock(return_value=1)
    qdrant.get_collection_info = AsyncMock(return_value={
        "name": "clinical_vectors",
        "vectors_count": 1000,
        "points_count": 1000,
        "status": "green",
        "dimensions": 1536,
        "distance": "Cosine",
    })
    return qdrant


@pytest.fixture
def mock_db():
    db = AsyncMock()
    db.add = MagicMock()
    db.commit = AsyncMock()
    db.refresh = AsyncMock()
    db.execute = AsyncMock()
    return db


@pytest.fixture
def mock_embedder():
    emb = AsyncMock()
    emb.embed_one = AsyncMock(return_value=SAMPLE_VECTOR)
    emb.embed_batch = AsyncMock(return_value=[SAMPLE_VECTOR, SAMPLE_VECTOR])
    emb.model_name = "text-embedding-3-small"
    emb.provider = "openai"
    return emb


# ---------------------------------------------------------------------------
# Embedder utility tests
# ---------------------------------------------------------------------------

class TestEmbedderUtils:
    def test_text_hash_deterministic(self):
        """Same text always produces the same hash."""
        h1 = text_hash("hello world")
        h2 = text_hash("hello world")
        assert h1 == h2
        assert len(h1) == 64  # SHA-256 hex

    def test_text_hash_different_texts(self):
        """Different texts produce different hashes."""
        assert text_hash("diabetes") != text_hash("hypertension")

    def test_truncate_text_no_change_when_short(self):
        short = "short text"
        assert _truncate_text(short, max_chars=100) == short

    def test_truncate_text_truncates_long(self):
        long_text = "a" * 10000
        result = _truncate_text(long_text, max_chars=500)
        assert len(result) == 500

    def test_local_embedder_provider_name(self):
        """LocalEmbedder should report provider = 'local'."""
        emb = LocalEmbedder()
        assert emb.provider == "local"


# ---------------------------------------------------------------------------
# VectorService tests
# ---------------------------------------------------------------------------

class TestVectorService:
    def _make_service(self, mock_db, mock_qdrant, mock_embedder):
        from app.service import VectorService
        svc = VectorService(
            db=mock_db,
            qdrant=mock_qdrant,
            tenant_id=TENANT_ID,
            user_id=USER_ID,
        )
        svc.embedder = mock_embedder
        return svc

    @pytest.mark.asyncio
    async def test_embed_and_store_new_vector(self, mock_db, mock_qdrant, mock_embedder):
        """embed_and_store should embed and upsert to Qdrant for new content."""
        svc = self._make_service(mock_db, mock_qdrant, mock_embedder)

        # Simulate no existing record
        mock_result = MagicMock()
        mock_result.scalar_one_or_none = MagicMock(return_value=None)
        mock_db.execute = AsyncMock(return_value=mock_result)

        # Fake db refresh sets id
        async def fake_refresh(obj):
            obj.id = uuid.uuid4()
        mock_db.refresh = fake_refresh

        result = await svc.embed_and_store(
            text=SAMPLE_TEXT,
            source_id="entity-001",
            source_service="clinical",
            entity_type="condition",
            patient_id=PATIENT_ID,
        )

        assert "vector_id" in result
        assert "qdrant_point_id" in result
        assert result["reused"] is False
        mock_embedder.embed_one.assert_called_once_with(SAMPLE_TEXT)
        mock_qdrant.upsert_vector.assert_called_once()

    @pytest.mark.asyncio
    async def test_embed_and_store_reuses_existing(self, mock_db, mock_qdrant, mock_embedder):
        """embed_and_store should return existing record without re-embedding."""
        svc = self._make_service(mock_db, mock_qdrant, mock_embedder)

        existing = MagicMock()
        existing.id = uuid.uuid4()
        existing.qdrant_point_id = "existing-point-id"
        mock_result = MagicMock()
        mock_result.scalar_one_or_none = MagicMock(return_value=existing)
        mock_db.execute = AsyncMock(return_value=mock_result)

        result = await svc.embed_and_store(
            text=SAMPLE_TEXT,
            source_id="entity-001",
            source_service="clinical",
            entity_type="condition",
        )

        assert result["reused"] is True
        assert result["qdrant_point_id"] == "existing-point-id"
        mock_embedder.embed_one.assert_not_called()
        mock_qdrant.upsert_vector.assert_not_called()

    @pytest.mark.asyncio
    async def test_embed_batch_texts(self, mock_db, mock_qdrant, mock_embedder):
        """embed_batch_texts should embed all items and upsert to Qdrant."""
        svc = self._make_service(mock_db, mock_qdrant, mock_embedder)
        mock_embedder.embed_batch = AsyncMock(return_value=[SAMPLE_VECTOR, SAMPLE_VECTOR])

        items = [
            {
                "text": "Diabetes Mellitus Type 2",
                "source_id": "cond-001",
                "source_service": "clinical",
                "entity_type": "condition",
                "patient_id": str(PATIENT_ID),
            },
            {
                "text": "Metformin 500mg oral twice daily",
                "source_id": "med-001",
                "source_service": "clinical",
                "entity_type": "medication",
                "patient_id": str(PATIENT_ID),
            },
        ]

        result = await svc.embed_batch_texts(items)

        assert result["total"] == 2
        assert result["processed"] == 2
        assert result["failed"] == 0
        mock_embedder.embed_batch.assert_called_once()
        mock_qdrant.upsert_batch.assert_called_once()

    @pytest.mark.asyncio
    async def test_semantic_search_builds_filters(self, mock_db, mock_qdrant, mock_embedder):
        """semantic_search should embed query and pass filters to Qdrant."""
        svc = self._make_service(mock_db, mock_qdrant, mock_embedder)
        mock_qdrant.search = AsyncMock(return_value=[])
        mock_db.add = MagicMock()

        results = await svc.semantic_search(
            query="insulin resistance and high blood sugar",
            top_k=5,
            score_threshold=0.7,
            entity_type="condition",
            patient_id=PATIENT_ID,
        )

        mock_embedder.embed_one.assert_called_once()
        mock_qdrant.search.assert_called_once()
        call_kwargs = mock_qdrant.search.call_args.kwargs
        assert call_kwargs["top_k"] == 5
        assert call_kwargs["score_threshold"] == 0.7
        # Tenant filter must be injected
        assert call_kwargs["filters"]["tenant_id"] == str(TENANT_ID)
        assert call_kwargs["filters"]["entity_type"] == "condition"
        assert results == []

    @pytest.mark.asyncio
    async def test_semantic_search_returns_results(self, mock_db, mock_qdrant, mock_embedder):
        """semantic_search should return formatted results."""
        svc = self._make_service(mock_db, mock_qdrant, mock_embedder)

        # Mock scored points
        sp = MagicMock()
        sp.score = 0.92
        sp.id = 42
        sp.payload = {
            "entity_type": "condition",
            "source_id": "cond-001",
            "source_service": "clinical",
            "patient_id": str(PATIENT_ID),
            "text_preview": "Type 2 Diabetes",
            "code": "E11",
            "system": "ICD-10",
        }
        mock_qdrant.search = AsyncMock(return_value=[sp])
        mock_db.add = MagicMock()

        results = await svc.semantic_search(query="diabetes", top_k=10)

        assert len(results) == 1
        assert results[0]["score"] == 0.92
        assert results[0]["entity_type"] == "condition"
        assert results[0]["code"] == "E11"

    @pytest.mark.asyncio
    async def test_delete_patient_vectors(self, mock_db, mock_qdrant, mock_embedder):
        """delete_patient_vectors should soft-delete from both Qdrant and PostgreSQL."""
        svc = self._make_service(mock_db, mock_qdrant, mock_embedder)

        # Simulate 3 vector records for the patient
        recs = [MagicMock(is_active=True) for _ in range(3)]
        mock_result = MagicMock()
        mock_result.scalars = MagicMock(return_value=MagicMock(all=MagicMock(return_value=recs)))
        mock_db.execute = AsyncMock(return_value=mock_result)

        result = await svc.delete_patient_vectors(PATIENT_ID)

        mock_qdrant.delete_by_patient.assert_called_once_with(
            str(PATIENT_ID), str(TENANT_ID)
        )
        assert result["deleted_count"] == 3
        # All records should be soft-deleted
        for rec in recs:
            assert rec.is_active is False

    @pytest.mark.asyncio
    async def test_entity_to_text_all_fields(self):
        """_entity_to_text should produce a rich text representation."""
        from app.service import VectorService
        svc = VectorService(
            db=AsyncMock(), qdrant=AsyncMock(),
            tenant_id=TENANT_ID, user_id=USER_ID,
        )

        entity = {
            "display_name": "Type 2 Diabetes Mellitus",
            "standard_code": "E11",
            "standard_system": "ICD-10",
            "normalized_data": {"severity": "moderate", "category": "chronic"},
        }
        text = svc._entity_to_text(entity)
        assert "Type 2 Diabetes Mellitus" in text
        assert "E11" in text
        assert "severity: moderate" in text

    @pytest.mark.asyncio
    async def test_entity_to_text_minimal(self):
        """_entity_to_text should handle minimal entity gracefully."""
        from app.service import VectorService
        svc = VectorService(
            db=AsyncMock(), qdrant=AsyncMock(),
            tenant_id=TENANT_ID, user_id=USER_ID,
        )
        entity = {"display_name": "Hypertension"}
        text = svc._entity_to_text(entity)
        assert "Hypertension" in text


# ---------------------------------------------------------------------------
# Schema tests
# ---------------------------------------------------------------------------

class TestSchemas:
    def test_embed_request_validation(self):
        from app.schemas import EmbedRequest
        req = EmbedRequest(
            text="hello",
            source_id="src-001",
            source_service="clinical",
            entity_type="condition",
        )
        assert req.patient_id is None
        assert req.extra_payload == {}

    def test_semantic_search_request_defaults(self):
        from app.schemas import SemanticSearchRequest
        req = SemanticSearchRequest(query="diabetes")
        assert req.top_k == 10
        assert req.score_threshold == 0.6
        assert req.entity_type is None

    def test_batch_embed_max_items(self):
        from app.schemas import BatchEmbedRequest, BatchEmbedItem
        # 500 items should be allowed
        items = [
            BatchEmbedItem(text="text", source_id=f"s-{i}", source_service="clinical", entity_type="condition")
            for i in range(500)
        ]
        req = BatchEmbedRequest(items=items)
        assert len(req.items) == 500

    def test_router_importable(self):
        from app.router import router
        assert router is not None
        route_paths = [r.path for r in router.routes]
        assert "/api/v1/vector/embed" in route_paths
        assert "/api/v1/vector/search/semantic" in route_paths
        assert "/api/v1/vector/search/hybrid" in route_paths

    def test_to_uint64_deterministic_and_distinct(self):
        """VEC-01: _to_uint64 produces deterministic positive 63-bit ints."""
        from app.qdrant_client import _to_uint64

        id1 = str(uuid.uuid4())
        id2 = str(uuid.uuid4())
        u1 = _to_uint64(id1)
        u2 = _to_uint64(id2)
        assert u1 == _to_uint64(id1)
        assert 0 <= u1 < 2**63
        assert u1 != u2

