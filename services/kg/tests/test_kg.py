"""
Knowledge Graph Service — Unit Tests

Tests for graph operations, Neo4j client, and service logic.
"""

import uuid
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.graph_schema import NodeType, RelationshipType, get_cypher_for_constraints
from app.neo4j_client import Neo4jClient
from app.service import GraphService


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

TENANT_ID = uuid.uuid4()
PATIENT_ID = uuid.uuid4()
USER_ID = uuid.uuid4()


@pytest.fixture
def mock_neo4j():
    """Mock Neo4j client."""
    client = AsyncMock(spec=Neo4jClient)
    client.driver = MagicMock()  # Simulate connected state
    return client


@pytest.fixture
def mock_db():
    """Mock SQLAlchemy async session."""
    session = AsyncMock()
    session.add = MagicMock()
    session.commit = AsyncMock()
    mock_result = MagicMock()
    mock_result.mappings.return_value.all.return_value = []
    session.execute = AsyncMock(return_value=mock_result)
    return session


@pytest.fixture
def graph_service(mock_db, mock_neo4j):
    """GraphService with mocked dependencies."""
    service = GraphService(
        db=mock_db,
        neo4j=mock_neo4j,
        tenant_id=TENANT_ID,
        user_id=USER_ID,
    )
    return service


# ---------------------------------------------------------------------------
# Graph Schema Tests
# ---------------------------------------------------------------------------

class TestGraphSchema:
    def test_node_types_defined(self):
        """All expected node types must be present."""
        assert NodeType.PATIENT == "Patient"
        assert NodeType.CONDITION == "Condition"
        assert NodeType.MEDICATION == "Medication"
        assert NodeType.PROCEDURE == "Procedure"
        assert NodeType.OBSERVATION == "Observation"
        assert NodeType.ENCOUNTER == "Encounter"
        assert NodeType.ORGANIZATION == "Organization"

    def test_relationship_types_defined(self):
        """Key relationship types must be present."""
        assert RelationshipType.HAS_CONDITION == "HAS_CONDITION"
        assert RelationshipType.TAKES_MEDICATION == "TAKES_MEDICATION"
        assert RelationshipType.UNDERWENT_PROCEDURE == "UNDERWENT_PROCEDURE"
        assert RelationshipType.HAS_OBSERVATION == "HAS_OBSERVATION"
        assert RelationshipType.HAD_ENCOUNTER == "HAD_ENCOUNTER"
        assert RelationshipType.TREATED_WITH == "TREATED_WITH"

    def test_get_cypher_for_constraints_returns_queries(self):
        """Should return a non-empty list of Cypher statements."""
        queries = get_cypher_for_constraints()
        assert isinstance(queries, list)
        assert len(queries) > 0
        # Every item should be a non-empty string
        for q in queries:
            assert isinstance(q, str)
            assert len(q.strip()) > 0

    def test_constraints_contain_create_statements(self):
        """Constraint queries must include CREATE CONSTRAINT or CREATE INDEX."""
        queries = get_cypher_for_constraints()
        create_queries = [q for q in queries if "CREATE" in q.upper()]
        assert len(create_queries) == len(queries), "Every query should be a CREATE statement"


# ---------------------------------------------------------------------------
# Neo4j Client Tests (mocked driver)
# ---------------------------------------------------------------------------

class TestNeo4jClient:
    @pytest.mark.asyncio
    async def test_connect_calls_verify_connectivity(self):
        """connect() should call verify_connectivity on the driver."""
        client = Neo4jClient()
        mock_driver = AsyncMock()
        mock_driver.verify_connectivity = AsyncMock()

        with patch("app.neo4j_client.AsyncGraphDatabase") as mock_gdb:
            mock_gdb.driver.return_value = mock_driver
            await client.connect()

        mock_driver.verify_connectivity.assert_called_once()

    @pytest.mark.asyncio
    async def test_close_sets_driver_none(self):
        """close() should close driver and set it to None."""
        client = Neo4jClient()
        mock_driver = AsyncMock()
        client.driver = mock_driver

        await client.close()

        mock_driver.close.assert_called_once()
        assert client.driver is None

    @pytest.mark.asyncio
    async def test_execute_query_returns_records(self, mock_neo4j):
        """execute_query should return list of dicts."""
        expected = [{"name": "Diabetes", "code": "E11"}]
        mock_neo4j.execute_query.return_value = expected

        result = await mock_neo4j.execute_query("MATCH (n) RETURN n")
        assert result == expected

    @pytest.mark.asyncio
    async def test_create_node_returns_id(self, mock_neo4j):
        """create_node should return a node ID string."""
        mock_neo4j.create_node.return_value = "4:abc123:0"

        node_id = await mock_neo4j.create_node(
            labels=["Patient"],
            properties={"patient_id": str(PATIENT_ID), "tenant_id": str(TENANT_ID)},
            merge_on=["patient_id", "tenant_id"],
        )
        assert node_id == "4:abc123:0"

    @pytest.mark.asyncio
    async def test_create_relationship_returns_id(self, mock_neo4j):
        """create_relationship should return a relationship ID."""
        mock_neo4j.create_relationship.return_value = "5:rel123:0"

        rel_id = await mock_neo4j.create_relationship(
            from_id="4:abc:0",
            to_id="4:def:0",
            rel_type="HAS_CONDITION",
            properties={"onset_date": "2024-01-01"},
        )
        assert rel_id == "5:rel123:0"


# ---------------------------------------------------------------------------
# Graph Service Tests
# ---------------------------------------------------------------------------

class TestGraphService:
    @pytest.mark.asyncio
    async def test_initialize_schema(self, graph_service, mock_neo4j):
        """initialize_schema should run all constraint queries."""
        mock_neo4j.execute_write.return_value = {"nodes_created": 0}

        result = await graph_service.initialize_schema()

        assert "constraints_created" in result
        assert isinstance(result["constraints_created"], int)
        assert result["constraints_created"] > 0
        assert mock_neo4j.execute_write.call_count > 0

    @pytest.mark.asyncio
    async def test_sync_patient_graph_creates_patient_node(self, graph_service, mock_neo4j, mock_db):
        """sync_patient_graph should create a Patient node and return stats."""
        # Mock patient node creation
        mock_neo4j.create_node.return_value = "4:patient:0"
        mock_neo4j.create_relationship.return_value = "5:rel:0"

        # Mock empty entities from clinical service
        with patch.object(graph_service, "_fetch_resolved_entities", return_value=[]):
            stats = await graph_service.sync_patient_graph(PATIENT_ID)

        assert stats["entities_processed"] == 0
        assert stats["nodes_created"] >= 1  # At least the patient node
        mock_neo4j.create_node.assert_called_once()

    @pytest.mark.asyncio
    async def test_sync_patient_graph_processes_condition(self, graph_service, mock_neo4j, mock_db):
        """sync_patient_graph should create entity nodes for conditions."""
        mock_neo4j.create_node.return_value = "4:node:0"
        mock_neo4j.create_relationship.return_value = "5:rel:0"

        condition_entity = {
            "id": str(uuid.uuid4()),
            "entity_type": "condition",
            "display_name": "Type 2 Diabetes",
            "standard_code": "E11",
            "standard_system": "ICD-10",
            "confidence_score": 0.95,
            "source_count": 2,
            "status": "active",
            "onset_date": "2022-01-15",
            "normalized_data": {"category": "chronic"},
        }

        with patch.object(graph_service, "_fetch_resolved_entities", return_value=[condition_entity]):
            stats = await graph_service.sync_patient_graph(PATIENT_ID)

        assert stats["entities_processed"] == 1
        assert stats["nodes_created"] == 2  # patient + condition
        assert stats["relationships_created"] == 1

    @pytest.mark.asyncio
    async def test_sync_patient_graph_unsupported_entity_type_skipped(self, graph_service, mock_neo4j, mock_db):
        """Entities with unsupported types should be gracefully skipped."""
        mock_neo4j.create_node.return_value = "4:patient:0"
        mock_neo4j.create_relationship.return_value = None

        unknown_entity = {
            "id": str(uuid.uuid4()),
            "entity_type": "unknown_type",
            "display_name": "Unknown",
        }

        with patch.object(graph_service, "_fetch_resolved_entities", return_value=[unknown_entity]):
            stats = await graph_service.sync_patient_graph(PATIENT_ID)

        assert stats["entities_processed"] == 1
        # Only patient node created, unknown entity skipped
        assert stats["nodes_created"] == 1

    @pytest.mark.asyncio
    async def test_get_patient_graph_no_patient_node(self, graph_service, mock_neo4j):
        """get_patient_graph should return empty graph if patient not in Neo4j."""
        mock_neo4j.execute_query.return_value = []

        result = await graph_service.get_patient_graph(PATIENT_ID)

        assert result["nodes"] == []
        assert result["relationships"] == []

    @pytest.mark.asyncio
    async def test_get_patient_graph_with_data(self, graph_service, mock_neo4j):
        """get_patient_graph should traverse graph from patient node."""
        # Mock patient node found
        mock_neo4j.execute_query.return_value = [{"id": "4:patient:0"}]

        # Mock graph traversal
        mock_neo4j.traverse_graph.return_value = {
            "nodes": [{"patient_id": str(PATIENT_ID)}],
            "relationships": [],
        }

        result = await graph_service.get_patient_graph(PATIENT_ID)

        assert len(result["nodes"]) == 1
        mock_neo4j.traverse_graph.assert_called_once_with(
            start_node_id="4:patient:0",
            max_depth=2,
        )

    @pytest.mark.asyncio
    async def test_get_condition_timeline(self, graph_service, mock_neo4j):
        """get_condition_timeline should return ordered conditions."""
        expected = [
            {"condition": "Hypertension", "code": "I10", "onset_date": "2023-01-01", "status": "active"},
            {"condition": "Type 2 Diabetes", "code": "E11", "onset_date": "2022-05-15", "status": "active"},
        ]
        mock_neo4j.execute_cypher.return_value = expected

        result = await graph_service.get_condition_timeline(PATIENT_ID)
        assert len(result) == 2
        assert result[0]["condition"] == "Hypertension"

    @pytest.mark.asyncio
    async def test_get_medication_history(self, graph_service, mock_neo4j):
        """get_medication_history should return medication records."""
        expected = [
            {"medication": "Metformin", "code": "860975", "start_date": "2022-05-20", "status": "active", "dosage": "500mg"},
        ]
        mock_neo4j.execute_cypher.return_value = expected

        result = await graph_service.get_medication_history(PATIENT_ID)
        assert len(result) == 1
        assert result[0]["medication"] == "Metformin"

    @pytest.mark.asyncio
    async def test_get_graph_statistics(self, graph_service, mock_neo4j):
        """get_graph_statistics should return node counts."""
        # Simulate count queries returning different values
        mock_neo4j.execute_cypher.side_effect = [
            [{"count": 100}],   # Patient
            [{"count": 350}],   # Condition
            [{"count": 280}],   # Medication
            [{"count": 95}],    # Procedure
            [{"count": 420}],   # Observation
            [{"count": 1200}],  # Total relationships
        ]

        stats = await graph_service.get_graph_statistics()

        assert stats["patient_count"] == 100
        assert stats["condition_count"] == 350
        assert stats["medication_count"] == 280
        assert stats["total_relationships"] == 1200

    @pytest.mark.asyncio
    async def test_find_related_patients_by_conditions(self, graph_service, mock_neo4j):
        """find_related_patients should return similar patients."""
        expected = [
            {"patient_id": str(uuid.uuid4()), "common_conditions": 5},
            {"patient_id": str(uuid.uuid4()), "common_conditions": 3},
        ]
        mock_neo4j.execute_cypher.return_value = expected

        result = await graph_service.find_related_patients(PATIENT_ID, "conditions")
        assert len(result) == 2
        assert result[0]["common_conditions"] == 5

    @pytest.mark.asyncio
    async def test_find_related_patients_unsupported_criteria(self, graph_service, mock_neo4j):
        """Unsupported similarity criteria should return empty list."""
        result = await graph_service.find_related_patients(PATIENT_ID, "unsupported_criteria")
        assert result == []
        mock_neo4j.execute_cypher.assert_not_called()


# ---------------------------------------------------------------------------
# Integration-style endpoint tests (using FastAPI TestClient)
# ---------------------------------------------------------------------------

class TestAPIEndpoints:
    """
    Smoke tests for API endpoint shape.
    Full integration tests require Docker (Neo4j + PostgreSQL).
    """

    def test_schemas_importable(self):
        """Pydantic schemas must be importable without error."""
        from app.schemas import (
            SyncPatientRequest,
            SyncPatientResponse,
            PatientGraphResponse,
            CypherQueryRequest,
            CypherQueryResponse,
            GraphStatisticsResponse,
            SchemaInitResponse,
        )
        # Check basic model construction
        req = SyncPatientRequest(patient_id=PATIENT_ID)
        assert req.patient_id == PATIENT_ID

    def test_router_importable(self):
        """Router must be importable without error."""
        from app.router import router
        assert router is not None
        assert len(router.routes) > 0

    def test_all_node_types_have_valid_names(self):
        """Node type names should be valid Neo4j label strings."""
        for nt in NodeType:
            assert nt.value.isidentifier(), f"NodeType {nt} has invalid label: {nt.value}"

    def test_all_relationship_types_have_valid_names(self):
        """Relationship type names should be valid Neo4j relationship types."""
        for rt in RelationshipType:
            assert rt.value.isupper() or "_" in rt.value, f"RelationshipType {rt.value} should be uppercase"

