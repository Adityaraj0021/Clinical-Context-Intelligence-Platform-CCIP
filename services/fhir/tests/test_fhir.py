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
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.dialects.postgresql import JSONB, ARRAY, UUID as PG_UUID


@compiles(JSONB, "sqlite")
def compile_jsonb_sqlite(type_, compiler, **kw):
    return "JSON"


@compiles(ARRAY, "sqlite")
def compile_array_sqlite(type_, compiler, **kw):
    return "JSON"


@compiles(PG_UUID, "sqlite")
def compile_uuid_sqlite(type_, compiler, **kw):
    return "CHAR(36)"

from shared.ccip_shared.schemas import UserContext, UserRole
from app.database import Base, get_db
from app.models import FHIRBundle, FHIRResource
from app.main import app
from shared.ccip_shared.auth import get_current_user, require_role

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
async def ingested_bundle(physician_client: AsyncClient, monkeypatch):
    """Ingest a sample bundle and return the response data."""
    from app import service
    monkeypatch.setattr(service.minio_client, "upload_bundle", lambda *a, **kw: "mocked/path/bundle.json")

    resp = await physician_client.post("/api/v1/fhir/bundles", json={
        "bundle": _SAMPLE_BUNDLE,
        "organization_id": str(_TEST_ORG_ID),
        "source_system": "test-ehr",
    })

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
async def test_ingest_bundle_success(physician_client: AsyncClient, monkeypatch):
    """Successfully ingest a valid FHIR bundle."""
    from app import service
    monkeypatch.setattr(service.minio_client, "upload_bundle", lambda *a, **kw: "mocked/path/bundle.json")

    response = await physician_client.post("/api/v1/fhir/bundles", json={
        "bundle": _SAMPLE_BUNDLE,
        "organization_id": str(_TEST_ORG_ID),
        "source_system": "test-ehr",
    })

    assert response.status_code == 200
    data = response.json()["data"]
    assert data["bundle_type"] == "transaction"
    assert data["resource_count"] == 2
    assert data["organization_id"] == str(_TEST_ORG_ID)
    assert data["status"] == "completed"


@pytest.mark.asyncio
async def test_ingest_bundle_minimal(physician_client: AsyncClient, monkeypatch):
    """Ingest bundle without organization_id."""
    from app import service
    monkeypatch.setattr(service.minio_client, "upload_bundle", lambda *a, **kw: "mocked/path/bundle.json")

    response = await physician_client.post("/api/v1/fhir/bundles", json={
        "bundle": _SAMPLE_BUNDLE,
    })

    assert response.status_code == 200
    data = response.json()["data"]
    assert data["organization_id"] is None
    assert data["resource_count"] == 2


@pytest.mark.asyncio
async def test_ingest_bundle_invalid_fhir(physician_client: AsyncClient):
    """Invalid FHIR bundle should fail validation → 422."""
    response = await physician_client.post("/api/v1/fhir/bundles", json={
        "bundle": _INVALID_BUNDLE,
    })
    assert response.status_code == 422


@pytest.mark.asyncio
async def test_ingest_bundle_missing_bundle(physician_client: AsyncClient):
    """Missing 'bundle' field → 422."""
    response = await physician_client.post("/api/v1/fhir/bundles", json={
        "organization_id": str(_TEST_ORG_ID),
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
    assert data["bundles"][0]["id"] == ingested_bundle["id"]


@pytest.mark.asyncio
async def test_list_bundles_pagination(physician_client: AsyncClient, ingested_bundle):
    response = await physician_client.get("/api/v1/fhir/bundles?skip=0&limit=10")
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["page"] == 1
    assert data["page_size"] == 10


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
# FHIR Resources — List by Type & Patient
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
    response = await physician_client.get("/api/v1/fhir/resources/Observation?skip=0&limit=5")
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["page"] == 1
    assert data["page_size"] == 5


@pytest.mark.asyncio
async def test_get_patient_resources_empty(physician_client: AsyncClient):
    fake_patient = uuid.uuid4()
    response = await physician_client.get(f"/api/v1/fhir/patients/{fake_patient}/resources")
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["total"] == 0


# ============================================================================
# FHIR Validation
# ============================================================================

@pytest.mark.asyncio
async def test_validate_resource_valid(physician_client: AsyncClient):
    response = await physician_client.post("/api/v1/fhir/validate", json={
        "resource": _SAMPLE_BUNDLE["entry"][0]["resource"],
    })
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["valid"] is True
    assert data["resource_type"] == "Patient"


@pytest.mark.asyncio
async def test_validate_resource_invalid(physician_client: AsyncClient):
    response = await physician_client.post("/api/v1/fhir/validate", json={
        "resource": _INVALID_BUNDLE,
    })
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["valid"] is False
    assert len(data["errors"]) > 0


@pytest.mark.asyncio
async def test_validate_resource_missing_field(physician_client: AsyncClient):
    """Missing 'resource' field → 422."""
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
    assert data["resources_by_type"] == {}


@pytest.mark.asyncio
async def test_get_statistics_with_data(admin_client: AsyncClient, ingested_bundle):
    response = await admin_client.get("/api/v1/fhir/statistics")
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["total_bundles"] == 1
    assert data["total_resources"] == 2
    assert data["resources_by_type"]["Patient"] == 1
    assert data["resources_by_type"]["Observation"] == 1


# ============================================================================
# Schema Validation & FHIR Parser Unit Tests
# ============================================================================

class TestSchemaValidation:
    def test_bundle_upload_request(self):
        from app.schemas import FHIRBundleUploadRequest
        req = FHIRBundleUploadRequest(bundle=_SAMPLE_BUNDLE)
        assert req.bundle["resourceType"] == "Bundle"

    def test_validation_request(self):
        from app.schemas import FHIRValidationRequest
        req = FHIRValidationRequest(resource=_SAMPLE_BUNDLE["entry"][0]["resource"])
        assert req.resource["resourceType"] == "Patient"

    def test_bundle_list_response(self):
        from app.schemas import BundleListResponse
        resp = BundleListResponse(bundles=[], total=0, page=1, page_size=50)
        assert resp.total == 0

    def test_resource_list_response(self):
        from app.schemas import ResourceListResponse
        resp = ResourceListResponse(resources=[], total=0, page=1, page_size=50)
        assert resp.total == 0


class TestFHIRParser:
    def test_validate_valid_bundle(self):
        from app.fhir_parser import FHIRParser
        is_valid, errors = FHIRParser.validate_bundle(_SAMPLE_BUNDLE)
        assert is_valid is True
        assert len(errors) == 0

    def test_validate_invalid_bundle(self):
        from app.fhir_parser import FHIRParser
        is_valid, errors = FHIRParser.validate_bundle(_INVALID_BUNDLE)
        assert is_valid is False
        assert len(errors) > 0

    def test_extract_bundle_resources(self):
        from app.fhir_parser import FHIRParser
        resources = FHIRParser.extract_bundle_resources(_SAMPLE_BUNDLE)
        assert len(resources) == 2

    def test_extract_patient_reference(self):
        from app.fhir_parser import FHIRParser
        resource = _SAMPLE_BUNDLE["entry"][1]["resource"]  # Observation
        patient_ref = FHIRParser.extract_patient_reference(resource)
        assert patient_ref == "patient-001"

    def test_extract_organization_reference(self):
        from app.fhir_parser import FHIRParser
        resource_with_org = {
            "resourceType": "Observation",
            "managingOrganization": {"reference": "Organization/org-001"}
        }
        org_ref = FHIRParser.extract_organization_reference(resource_with_org)
        assert org_ref == "org-001"


@pytest.mark.asyncio
async def test_quarantined_prescription_review_queue_and_preauth_endpoints(physician_client: AsyncClient, monkeypatch):
    """P3/P4: Test quarantined unverified_draft listing, clinician promotion, and PM-JAY pre-auth check."""
    from unittest.mock import AsyncMock
    from app.models import FHIRBundle, FHIRResource
    from app.service import FHIRService

    bundle_id = uuid.uuid4()
    patient_id = uuid.uuid4()

    async with _TestSessionLocal() as session:
        session.add(
            FHIRBundle(
                id=bundle_id,
                tenant_id=_TEST_TENANT_ID,
                bundle_type="image",
                minio_path="documents/test/rx.png",
                status="completed",
            )
        )
        session.add(
            FHIRResource(
                tenant_id=_TEST_TENANT_ID,
                bundle_id=bundle_id,
                resource_type="DocumentReference",
                fhir_id=f"doc-{bundle_id}",
                patient_id=patient_id,
                source_trust="patient_self_uploaded",
                review_state="unverified_draft",
                extraction_tier="tier3_vlm",
                extraction_confidence=0.62,
                resource_data={
                    "resourceType": "DocumentReference",
                    "sourceTrust": "patient_self_uploaded",
                    "reviewState": "unverified_draft",
                    "extractedText": "Rx Telma-H 40mg 1-0-1",
                },
                metadata_={"filename": "rx_whatsapp.png", "ambiguous_tokens": ["Telma-H?"]},
            )
        )
        session.add(
            FHIRResource(
                tenant_id=_TEST_TENANT_ID,
                bundle_id=bundle_id,
                resource_type="MedicationRequest",
                fhir_id=f"med-{bundle_id}-0",
                patient_id=patient_id,
                source_trust="patient_self_uploaded",
                review_state="unverified_draft",
                extraction_tier="tier3_vlm",
                extraction_confidence=0.62,
                resource_data={
                    "resourceType": "MedicationRequest",
                    "medicationCodeableConcept": {"text": "Telma-H 40mg"},
                    "dosageInstruction": [{"text": "1-0-1"}],
                    "sourceTrust": "patient_self_uploaded",
                    "reviewState": "unverified_draft",
                },
            )
        )
        session.add(
            FHIRResource(
                tenant_id=_TEST_TENANT_ID,
                resource_type="Observation",
                fhir_id="obs-trop-1",
                patient_id=patient_id,
                source_trust="hospital_verified",
                review_state="verified",
                resource_data={"code": {"text": "Cardiac Troponin I"}, "valueString": "1.8 ng/mL", "sourceTrust": "hospital_verified"},
            )
        )
        await session.commit()

    q_res = await physician_client.get("/api/v1/fhir/documents/review-queue")
    assert q_res.status_code == 200
    assert q_res.json()["data"]["total"] == 1

    monkeypatch.setattr(FHIRService, "_trigger_downstream_sync", AsyncMock(return_value=True))
    rev_res = await physician_client.post(
        f"/api/v1/fhir/documents/{bundle_id}/review",
        json={"approve": True, "medications": [{"medication": "Telma-H 40mg", "dosage_text": "1-0-0 after breakfast"}]},
    )
    assert rev_res.status_code == 200
    assert rev_res.json()["data"]["review_state"] == "verified"

    q_after = await physician_client.get("/api/v1/fhir/documents/review-queue")
    assert q_after.json()["data"]["total"] == 0

    preauth_res = await physician_client.post(
        "/api/v1/fhir/preauth/check",
        json={"patient_id": str(patient_id), "icd10_code": "I21"},
    )
    assert preauth_res.status_code == 200
    pdata = preauth_res.json()["data"]
    assert pdata["readiness_score_pct"] == 25
    assert pdata["provenance_manifest"]["manifest_sha256"]


@pytest.mark.asyncio
async def test_fhir_ingest_validate_code_nonblocking_and_preserves_source_trust():
    """Optional $validate-code records validation status, preserves sourceTrust, and never blocks offline ingestion."""
    import httpx
    from sqlalchemy import select
    from shared.ccip_shared.terminology import (
        BHTSClient,
        TerminologySettings,
        UnifiedTerminologyClient,
    )
    from app.models import FHIRResource
    from app.service import FHIRService

    def bhts_handler(request: httpx.Request) -> httpx.Response:
        code = request.url.params.get("code", "")
        if code == "TIMEOUT_ME":
            raise httpx.ReadTimeout("BHTS offline", request=request)
        return httpx.Response(
            200,
            json={
                "resourceType": "Parameters",
                "parameter": [
                    {"name": "result", "valueBoolean": True},
                    {"name": "display", "valueString": "Essential hypertension"},
                ],
            },
        )

    term_client = UnifiedTerminologyClient(
        settings=TerminologySettings(
            ENABLE_BHTS=True,
            ENABLE_CLNTK=False,
            TERMINOLOGY_MAX_RETRIES=0,
            TERMINOLOGY_RETRY_BASE_SECONDS=0.0,
            TERMINOLOGY_VALIDATE_ON_INGEST=True,
        ),
        bhts_client=BHTSClient(
            base_url="https://bhts.mock/fhir",
            max_retries=0,
            retry_base_seconds=0.0,
            http_client=httpx.AsyncClient(transport=httpx.MockTransport(bhts_handler)),
        ),
    )

    patient_id = uuid.uuid4()
    bundle_id = uuid.uuid4()
    async with _TestSessionLocal() as session:
        svc = FHIRService(session, terminology_client=term_client)
        try:
            await svc._store_resource(
                tenant_id=_TEST_TENANT_ID,
                bundle_id=bundle_id,
                resource_data={
                    "resourceType": "Condition",
                    "id": "cond-valid-1",
                    "subject": {"reference": f"Patient/{patient_id}"},
                    "sourceTrust": "hospital_verified",
                    "code": {
                        "coding": [
                            {"system": "http://hl7.org/fhir/sid/icd-10", "code": "I10", "display": "Hypertension"}
                        ]
                    },
                },
            )
            await svc._store_resource(
                tenant_id=_TEST_TENANT_ID,
                bundle_id=bundle_id,
                resource_data={
                    "resourceType": "Condition",
                    "id": "cond-offline-1",
                    "subject": {"reference": f"Patient/{patient_id}"},
                    "sourceTrust": "patient_self_uploaded",
                    "code": {
                        "coding": [
                            {"system": "http://snomed.info/sct", "code": "TIMEOUT_ME", "display": "Offline case"}
                        ]
                    },
                },
            )
            await session.commit()

            res_ok = (
                await session.execute(select(FHIRResource).where(FHIRResource.fhir_id == "cond-valid-1"))
            ).scalar_one()
            assert res_ok.resource_data["sourceTrust"] == "hospital_verified"
            assert res_ok.metadata_["sourceTrust"] == "hospital_verified"
            assert res_ok.metadata_["terminology_validation"]["status"] == "ok"
            assert res_ok.metadata_["terminology_validation"]["valid"] is True

            res_off = (
                await session.execute(select(FHIRResource).where(FHIRResource.fhir_id == "cond-offline-1"))
            ).scalar_one()
            assert res_off.resource_data["sourceTrust"] == "patient_self_uploaded"
            assert res_off.metadata_["sourceTrust"] == "patient_self_uploaded"
            assert res_off.metadata_["terminology_validation"]["status"] == "unavailable"
        finally:
            await svc.close()
