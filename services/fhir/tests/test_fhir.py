"""
FHIR Service — Tests

Comprehensive tests for FHIR bundle ingestion, resource retrieval, and validation.
Uses an in-memory async SQLite database for isolation.
"""

import uuid
from datetime import datetime, timezone
import json

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from ccip_shared.schemas import UserContext, UserRole
from app.database import Base, get_db
from app.models import FHIRBundle, FHIRResource
from app.main import app
from ccip_shared.auth import get_current_user, require_role

# ---------------------------------------------------------------------------
# Test constants
# ---------------------------------------------------------------------------

_TEST_USER_ID = uuid.uuid4()
_TEST_TENANT_ID = uuid.uuid4()
_TEST_PATIENT_ID = uuid.uuid4()
_TEST_ORG_ID = uuid.uuid4()
_TEST_PHYSICIAN_ID = uuid.uuid4()

# Sample FHIR Bundle (minimal valid R4 bundle)
_SAMPLE_BUNDLE = {
    "resourceType": "Bundle",
    "id": "test-bundle-001",
    "type": "transaction",
    "timestamp": "2026-11-01T10:00:00Z",
    "entry": [
        {
            "resource": {
                "resourceType": "Patient",
                "id": "patient-001",
                "name": [{"family": "Kumar", "given": ["Raj"]}],
                "gender": "male",
                "birthDate": "1990-05-15"
            }
        },
        {
            "resource": {
                "resourceType": "Observation",
                "id": "obs-001",
                "status": "final",
                "code": {
                    "coding": [{
                        "system": "http://loinc.org",
                        "code": "8867-4",
                        "display": "Heart rate"
                    }]
                },
                "subject": {"reference": "Patient/patient-001"},
                "valueQuantity": {
                    "value": 75,
                    "unit": "beats/minute",
                    "system": "http://unitsofmeasure.org",
                    "code": "/min"
                }
            }
        }
    ]
}

_INVALID_BUNDLE = {
    "resourceType": "InvalidType",
    "type": "transaction",
    "entry": []
}

# ---------------------------------------------------------------------------
# Async SQLite engine (aiosqlite)
# ---------------------------------------------------------------------------

_test_engine = create_async_engine(
    "sqlite+aiosqlite://",
    connect_args={"check_same_thread": False},
)
_TestSessionLocal = async_sessionmaker(_test_engine, class_=AsyncSession, expire_on_commit=False)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_user_context(
    user_id: uuid.UUID = _TEST_USER_ID,
    tenant_id: uuid.UUID = _TEST_TENANT_ID,
    role: UserRole = UserRole.PHYSICIAN,
) -> UserContext:
    return UserContext(user_id=user_id, tenant_id=tenant_id, role=role, email="test@example.com")


async def _override_get_db():
    async with _TestSessionLocal() as session:
        try:
            yield session
        finally:
            await session.close()


def _override_physician_user():
    return _make_user_context()


def _override_admin_user():
    return _make_user_context(user_id=uuid.uuid4(), role=UserRole.ADMIN)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest_asyncio.fixture(autouse=True)
async def setup_db():
    """Create tables before each test, drop after."""
    # SQLite doesn't support schemas — remove schema from all tables
    for table in Base.metadata.tables.values():
        table.schema = None

    async with _test_engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield
    async with _test_engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)


@pytest_asyncio.fixture()
async def physician_client():
    """AsyncClient authenticated as a physician."""
    app.dependency_overrides[get_db] = _override_get_db
    app.dependency_overrides[get_current_user] = _override_physician_user
    app.dependency_overrides[require_role(UserRole.PHYSICIAN, UserRole.ADMIN)] = _override_physician_user
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac
    app.dependency_overrides.clear()


@pytest_asyncio.fixture()
async def admin_client():
    """AsyncClient authenticated as an admin."""
    app.dependency_overrides[get_db] = _override_get_db
    app.dependency_overrides[get_current_user] = _override_admin_user
    app.dependency_overrides[require_role(UserRole.PHYSICIAN, UserRole.ADMIN)] = _override_admin_user
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac
    app.dependency_overrides.clear()


@pytest_asyncio.fixture()
async def ingested_bundle(physician_client: AsyncClient):
    """Ingest a sample bundle and return the response data."""
    # Mock MinIO by skipping actual storage
    from unittest.mock import AsyncMock
    from app import service
    original_store = service.FHIRService.store_bundle_to_minio
    service.FHIRService.store_bundle_to_minio = AsyncMock(return_value="mocked/path/bundle.json")
    
    resp = await physician_client.post("/api/v1/fhir/bundles", json={
        "bundle": _SAMPLE_BUNDLE,
        "patient_id": str(_TEST_PATIENT_ID),
        "organization_id": str(_TEST_ORG_ID),
    })
    
    # Restore original method
    service.FHIRService.store_bundle_to_minio = original_store
    
    assert resp.status_code == 200
    return resp.json()["data"]


# ============================================================================
# Health Check
# ============================================================================

@pytest.mark.asyncio
async def test_health_liveness(physician_client: AsyncClient):
    response = await physician_client.get("/health")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "ok"
    assert data["service"] == "fhir-service"


# ============================================================================
# FHIR Bundle — Ingestion
# ============================================================================

@pytest.mark.asyncio
async def test_ingest_bundle_success(physician_client: AsyncClient):
    """Successfully ingest a valid FHIR bundle."""
    # Mock MinIO storage
    from unittest.mock import AsyncMock
    from app import service
    original_store = service.FHIRService.store_bundle_to_minio
    service.FHIRService.store_bundle_to_minio = AsyncMock(return_value="mocked/path/bundle.json")
    
    response = await physician_client.post("/api/v1/fhir/bundles", json={
        "bundle": _SAMPLE_BUNDLE,
        "patient_id": str(_TEST_PATIENT_ID),
        "organization_id": str(_TEST_ORG_ID),
    })
    
    # Restore
    service.FHIRService.store_bundle_to_minio = original_store
    
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["bundle_id"] == "test-bundle-001"
    assert data["bundle_type"] == "transaction"
    assert data["resource_count"] == 2
    assert data["patient_id"] == str(_TEST_PATIENT_ID)
    assert data["organization_id"] == str(_TEST_ORG_ID)
    assert data["status"] == "ingested"


@pytest.mark.asyncio
async def test_ingest_bundle_minimal(physician_client: AsyncClient):
    """Ingest bundle without patient_id/organization_id."""
    from unittest.mock import AsyncMock
    from app import service
    original_store = service.FHIRService.store_bundle_to_minio
    service.FHIRService.store_bundle_to_minio = AsyncMock(return_value="mocked/path/bundle.json")
    
    response = await physician_client.post("/api/v1/fhir/bundles", json={
        "bundle": _SAMPLE_BUNDLE,
    })
    
    service.FHIRService.store_bundle_to_minio = original_store
    
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["patient_id"] is None
    assert data["organization_id"] is None


@pytest.mark.asyncio
async def test_ingest_bundle_invalid_fhir(physician_client: AsyncClient):
    """Invalid FHIR bundle should fail validation → 400."""
    response = await physician_client.post("/api/v1/fhir/bundles", json={
        "bundle": _INVALID_BUNDLE,
    })
    assert response.status_code == 400
    assert "validation failed" in response.json()["error"]["message"].lower()


@pytest.mark.asyncio
async def test_ingest_bundle_missing_bundle(physician_client: AsyncClient):
    """Missing 'bundle' field → 422."""
    response = await physician_client.post("/api/v1/fhir/bundles", json={
        "patient_id": str(_TEST_PATIENT_ID),
    })
    assert response.status_code == 422


# ============================================================================
# FHIR Bundle — List
# ============================================================================

@pytest.mark.asyncio
async def test_list_bundles_empty(physician_client: AsyncClient):
    response = await physician_client.get("/api/v1/fhir/bundles")
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["bundles"] == []
    assert data["total"] == 0


@pytest.mark.asyncio
async def test_list_bundles_with_data(physician_client: AsyncClient, ingested_bundle):
    response = await physician_client.get("/api/v1/fhir/bundles")
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["total"] == 1
    assert len(data["bundles"]) == 1
    assert data["bundles"][0]["bundle_id"] == "test-bundle-001"


@pytest.mark.asyncio
async def test_list_bundles_pagination(physician_client: AsyncClient, ingested_bundle):
    response = await physician_client.get("/api/v1/fhir/bundles?limit=10&offset=0")
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["limit"] == 10
    assert data["offset"] == 0


@pytest.mark.asyncio
async def test_list_bundles_filter_by_patient(physician_client: AsyncClient, ingested_bundle):
    response = await physician_client.get(f"/api/v1/fhir/bundles?patient_id={_TEST_PATIENT_ID}")
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["total"] == 1


@pytest.mark.asyncio
async def test_list_bundles_filter_by_org(physician_client: AsyncClient, ingested_bundle):
    response = await physician_client.get(f"/api/v1/fhir/bundles?organization_id={_TEST_ORG_ID}")
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["total"] == 1


@pytest.mark.asyncio
async def test_list_bundles_filter_no_match(physician_client: AsyncClient, ingested_bundle):
    fake_patient = uuid.uuid4()
    response = await physician_client.get(f"/api/v1/fhir/bundles?patient_id={fake_patient}")
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["total"] == 0


# ============================================================================
# FHIR Bundle — Get by ID
# ============================================================================

@pytest.mark.asyncio
async def test_get_bundle_by_id_success(physician_client: AsyncClient, ingested_bundle):
    bundle_id = ingested_bundle["id"]
    response = await physician_client.get(f"/api/v1/fhir/bundles/{bundle_id}")
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["id"] == bundle_id
    assert data["bundle_type"] == "transaction"


@pytest.mark.asyncio
async def test_get_bundle_by_id_not_found(physician_client: AsyncClient):
    fake_id = str(uuid.uuid4())
    response = await physician_client.get(f"/api/v1/fhir/bundles/{fake_id}")
    assert response.status_code == 404


# ============================================================================
# FHIR Resources — List by Type
# ============================================================================

@pytest.mark.asyncio
async def test_list_resources_by_type_observation(physician_client: AsyncClient, ingested_bundle):
    response = await physician_client.get("/api/v1/fhir/resources/Observation")
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["total"] == 1
    assert len(data["resources"]) == 1
    assert data["resources"][0]["resource_type"] == "Observation"


@pytest.mark.asyncio
async def test_list_resources_by_type_patient(physician_client: AsyncClient, ingested_bundle):
    response = await physician_client.get("/api/v1/fhir/resources/Patient")
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["total"] == 1
    assert data["resources"][0]["resource_type"] == "Patient"


@pytest.mark.asyncio
async def test_list_resources_by_type_empty(physician_client: AsyncClient, ingested_bundle):
    response = await physician_client.get("/api/v1/fhir/resources/Condition")
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["total"] == 0


@pytest.mark.asyncio
async def test_list_resources_pagination(physician_client: AsyncClient, ingested_bundle):
    response = await physician_client.get("/api/v1/fhir/resources/Observation?limit=5&offset=0")
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["limit"] == 5
    assert data["offset"] == 0


# ============================================================================
# FHIR Resources — Get Patient Resources
# ============================================================================

@pytest.mark.asyncio
async def test_get_patient_resources(physician_client: AsyncClient, ingested_bundle):
    response = await physician_client.get(f"/api/v1/fhir/patients/{_TEST_PATIENT_ID}/resources")
    assert response.status_code == 200
    data = response.json()["data"]
    # All resources in the bundle are linked to this patient
    assert data["total"] >= 1


@pytest.mark.asyncio
async def test_get_patient_resources_not_found(physician_client: AsyncClient, ingested_bundle):
    fake_patient = uuid.uuid4()
    response = await physician_client.get(f"/api/v1/fhir/patients/{fake_patient}/resources")
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["total"] == 0


@pytest.mark.asyncio
async def test_get_patient_resources_filter_by_type(physician_client: AsyncClient, ingested_bundle):
    response = await physician_client.get(
        f"/api/v1/fhir/patients/{_TEST_PATIENT_ID}/resources?resource_type=Observation"
    )
    assert response.status_code == 200
    data = response.json()["data"]
    assert all(r["resource_type"] == "Observation" for r in data["resources"])


# ============================================================================
# FHIR Resource — Get by ID
# ============================================================================

@pytest.mark.asyncio
async def test_get_resource_by_id_success(physician_client: AsyncClient, ingested_bundle):
    # Get the first resource from the ingested bundle
    list_resp = await physician_client.get("/api/v1/fhir/resources/Patient")
    resources = list_resp.json()["data"]["resources"]
    assert len(resources) > 0
    
    resource_id = resources[0]["id"]
    response = await physician_client.get(f"/api/v1/fhir/resources/{resource_id}")
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["id"] == resource_id


@pytest.mark.asyncio
async def test_get_resource_by_id_not_found(physician_client: AsyncClient):
    fake_id = str(uuid.uuid4())
    response = await physician_client.get(f"/api/v1/fhir/resources/{fake_id}")
    assert response.status_code == 404


# ============================================================================
# FHIR Validation
# ============================================================================

@pytest.mark.asyncio
async def test_validate_bundle_valid(physician_client: AsyncClient):
    response = await physician_client.post("/api/v1/fhir/validate", json={
        "bundle": _SAMPLE_BUNDLE,
    })
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["is_valid"] is True
    assert data["resource_count"] == 2


@pytest.mark.asyncio
async def test_validate_bundle_invalid(physician_client: AsyncClient):
    response = await physician_client.post("/api/v1/fhir/validate", json={
        "bundle": _INVALID_BUNDLE,
    })
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["is_valid"] is False
    assert "errors" in data
    assert len(data["errors"]) > 0


@pytest.mark.asyncio
async def test_validate_bundle_missing_field(physician_client: AsyncClient):
    """Missing 'bundle' field → 422."""
    response = await physician_client.post("/api/v1/fhir/validate", json={})
    assert response.status_code == 422


# ============================================================================
# FHIR Statistics
# ============================================================================

@pytest.mark.asyncio
async def test_get_statistics_empty(admin_client: AsyncClient):
    response = await admin_client.get("/api/v1/fhir/statistics")
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["total_bundles"] == 0
    assert data["total_resources"] == 0
    assert data["resource_types"] == {}


@pytest.mark.asyncio
async def test_get_statistics_with_data(admin_client: AsyncClient, ingested_bundle):
    response = await admin_client.get("/api/v1/fhir/statistics")
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["total_bundles"] == 1
    assert data["total_resources"] == 2
    assert "Patient" in data["resource_types"]
    assert "Observation" in data["resource_types"]
    assert data["resource_types"]["Patient"] == 1
    assert data["resource_types"]["Observation"] == 1


# ============================================================================
# Schema Validation (unit tests)
# ============================================================================

class TestSchemaValidation:
    def test_bundle_ingest_request(self):
        from app.schemas import BundleIngestRequest
        req = BundleIngestRequest(bundle=_SAMPLE_BUNDLE)
        assert req.bundle["resourceType"] == "Bundle"

    def test_validation_request(self):
        from app.schemas import ValidationRequest
        req = ValidationRequest(bundle=_SAMPLE_BUNDLE)
        assert req.bundle["type"] == "transaction"

    def test_bundle_list_response(self):
        from app.schemas import BundleListResponse
        resp = BundleListResponse(bundles=[], total=0, limit=50, offset=0)
        assert resp.total == 0

    def test_resource_list_response(self):
        from app.schemas import ResourceListResponse
        resp = ResourceListResponse(resources=[], total=0, limit=50, offset=0)
        assert resp.total == 0


# ============================================================================
# FHIR Parser Unit Tests
# ============================================================================

class TestFHIRParser:
    def test_validate_valid_bundle(self):
        from app.fhir_parser import FHIRParser
        parser = FHIRParser()
        is_valid, errors, resource_count = parser.validate_bundle(_SAMPLE_BUNDLE)
        assert is_valid is True
        assert len(errors) == 0
        assert resource_count == 2

    def test_validate_invalid_bundle(self):
        from app.fhir_parser import FHIRParser
        parser = FHIRParser()
        is_valid, errors, resource_count = parser.validate_bundle(_INVALID_BUNDLE)
        assert is_valid is False
        assert len(errors) > 0

    def test_extract_metadata(self):
        from app.fhir_parser import FHIRParser
        parser = FHIRParser()
        metadata = parser.extract_bundle_metadata(_SAMPLE_BUNDLE)
        assert metadata["bundle_type"] == "transaction"
        assert metadata["bundle_id"] == "test-bundle-001"
        assert metadata["resource_count"] == 2

    def test_extract_patient_reference(self):
        from app.fhir_parser import FHIRParser
        parser = FHIRParser()
        resource = _SAMPLE_BUNDLE["entry"][1]["resource"]  # Observation
        patient_ref = parser.extract_patient_reference(resource)
        assert patient_ref == "Patient/patient-001"

    def test_extract_organization_reference(self):
        from app.fhir_parser import FHIRParser
        parser = FHIRParser()
        # Add organization reference to test
        resource_with_org = {
            "resourceType": "Observation",
            "managingOrganization": {"reference": "Organization/org-001"}
        }
        org_ref = parser.extract_organization_reference(resource_with_org)
        assert org_ref == "Organization/org-001"
