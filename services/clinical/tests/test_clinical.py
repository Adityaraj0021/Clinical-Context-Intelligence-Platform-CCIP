"""
Clinical Service — Tests

Comprehensive tests for entity resolution, duplicate detection, and conflict management.
"""

import uuid
from datetime import datetime, timezone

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
from app.models import ResolvedEntity, EntityLink, Duplicate, Conflict
from app.main import app
from shared.ccip_shared.auth import get_current_user, require_role

# Test constants
_TEST_USER_ID = uuid.uuid4()
_TEST_TENANT_ID = uuid.uuid4()
_TEST_PATIENT_ID = uuid.uuid4()
_TEST_ORG_ID = uuid.uuid4()

# Async SQLite engine
_test_engine = create_async_engine(
    "sqlite+aiosqlite://",
    connect_args={"check_same_thread": False},
)
_TestSessionLocal = async_sessionmaker(_test_engine, class_=AsyncSession, expire_on_commit=False)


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


@pytest_asyncio.fixture(autouse=True)
async def setup_db():
    """Create tables before each test, drop after."""
    # SQLite doesn't support schemas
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


# ============================================================================
# Health Check
# ============================================================================

@pytest.mark.asyncio
async def test_health_liveness(physician_client: AsyncClient):
    response = await physician_client.get("/health")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "ok"
    assert data["service"] == "clinical-service"


# ============================================================================
# Entity Resolution Tests
# ============================================================================

@pytest.mark.asyncio
async def test_list_resolved_entities_empty(physician_client: AsyncClient):
    response = await physician_client.get(f"/api/v1/clinical/entities?patient_id={_TEST_PATIENT_ID}")
    assert response.status_code == 200
    assert response.json()["data"] == []


@pytest.mark.asyncio
async def test_create_resolved_entity_via_db(physician_client: AsyncClient):
    """Test creating a resolved entity directly in DB."""
    async with _TestSessionLocal() as session:
        entity = ResolvedEntity(
            tenant_id=_TEST_TENANT_ID,
            patient_id=_TEST_PATIENT_ID,
            entity_type="condition",
            standard_code="E11.9",
            standard_system="http://hl7.org/fhir/sid/icd-10",
            display_name="Type 2 diabetes mellitus without complications",
            normalized_data={"category": "encounter-diagnosis"},
            confidence_score=0.95,
            source_count=1,
            status="active",
            last_resolved_at=datetime.now(timezone.utc),
            resolved_by="test"
        )
        session.add(entity)
        await session.commit()
    
    response = await physician_client.get(f"/api/v1/clinical/entities?patient_id={_TEST_PATIENT_ID}")
    assert response.status_code == 200
    entities = response.json()["data"]
    assert len(entities) == 1
    assert entities[0]["display_name"] == "Type 2 diabetes mellitus without complications"
    assert entities[0]["entity_type"] == "condition"


@pytest.mark.asyncio
async def test_get_resolved_entity_by_id(physician_client: AsyncClient):
    """Test getting a specific resolved entity."""
    async with _TestSessionLocal() as session:
        entity = ResolvedEntity(
            tenant_id=_TEST_TENANT_ID,
            patient_id=_TEST_PATIENT_ID,
            entity_type="medication",
            display_name="Metformin 500mg",
            normalized_data={},
            confidence_score=1.0,
            source_count=1,
            status="active",
            last_resolved_at=datetime.now(timezone.utc)
        )
        session.add(entity)
        await session.commit()
        await session.refresh(entity)
        entity_id = entity.id
    
    response = await physician_client.get(f"/api/v1/clinical/entities/{entity_id}")
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["display_name"] == "Metformin 500mg"
    assert data["entity_type"] == "medication"


@pytest.mark.asyncio
async def test_get_nonexistent_entity(physician_client: AsyncClient):
    fake_id = str(uuid.uuid4())
    response = await physician_client.get(f"/api/v1/clinical/entities/{fake_id}")
    assert response.status_code == 404


# ============================================================================
# Duplicate Detection Tests
# ============================================================================

@pytest.mark.asyncio
async def test_list_duplicates_empty(physician_client: AsyncClient):
    response = await physician_client.get(f"/api/v1/clinical/duplicates?patient_id={_TEST_PATIENT_ID}")
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["total"] == 0
    assert data["duplicates"] == []


@pytest.mark.asyncio
async def test_create_and_list_duplicate(physician_client: AsyncClient):
    """Test creating a duplicate entry."""
    resource_1 = uuid.uuid4()
    resource_2 = uuid.uuid4()
    
    async with _TestSessionLocal() as session:
        duplicate = Duplicate(
            tenant_id=_TEST_TENANT_ID,
            patient_id=_TEST_PATIENT_ID,
            resource_1_id=resource_1,
            resource_2_id=resource_2,
            resource_type="Condition",
            org_1_id=_TEST_ORG_ID,
            org_2_id=uuid.uuid4(),
            is_cross_hospital=True,
            similarity_score=0.92,
            similarity_method="fuzzy_token",
            matching_fields=["display_name", "code"],
            differing_fields=["onset_date"],
            status="pending",
            detection_algorithm="fuzzy_matcher_v1"
        )
        session.add(duplicate)
        await session.commit()
    
    response = await physician_client.get(f"/api/v1/clinical/duplicates?patient_id={_TEST_PATIENT_ID}")
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["total"] == 1
    assert data["duplicates"][0]["similarity_score"] == 0.92
    assert data["duplicates"][0]["is_cross_hospital"] is True


@pytest.mark.asyncio
async def test_resolve_duplicate(physician_client: AsyncClient):
    """Test resolving a duplicate."""
    async with _TestSessionLocal() as session:
        duplicate = Duplicate(
            tenant_id=_TEST_TENANT_ID,
            patient_id=_TEST_PATIENT_ID,
            resource_1_id=uuid.uuid4(),
            resource_2_id=uuid.uuid4(),
            resource_type="Condition",
            similarity_score=0.95,
            status="pending",
            detection_algorithm="test"
        )
        session.add(duplicate)
        await session.commit()
        await session.refresh(duplicate)
        duplicate_id = duplicate.id
    
    response = await physician_client.post(
        f"/api/v1/clinical/duplicates/{duplicate_id}/resolve",
        json={
            "resolution_action": "merge",
            "resolution_notes": "Confirmed duplicate, merging records"
        }
    )
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["status"] == "resolved"
    assert data["resolution_action"] == "merge"


# ============================================================================
# Conflict Management Tests
# ============================================================================

@pytest.mark.asyncio
async def test_list_conflicts_empty(physician_client: AsyncClient):
    response = await physician_client.get(f"/api/v1/clinical/conflicts?patient_id={_TEST_PATIENT_ID}")
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["total"] == 0


@pytest.mark.asyncio
async def test_create_and_list_conflict(physician_client: AsyncClient):
    """Test creating a conflict entry."""
    async with _TestSessionLocal() as session:
        entity = ResolvedEntity(
            tenant_id=_TEST_TENANT_ID,
            patient_id=_TEST_PATIENT_ID,
            entity_type="condition",
            display_name="Hypertension",
            normalized_data={},
            confidence_score=0.8,
            source_count=2,
            status="active",
            has_conflicts=True,
            last_resolved_at=datetime.now(timezone.utc)
        )
        session.add(entity)
        await session.flush()
        
        conflict = Conflict(
            tenant_id=_TEST_TENANT_ID,
            patient_id=_TEST_PATIENT_ID,
            resolved_entity_id=entity.id,
            conflict_type="date",
            field_name="onset_date",
            conflicting_values={
                "hospital_a": "2020-01-15",
                "hospital_b": "2020-03-20"
            },
            severity="medium",
            clinical_impact="moderate",
            description="Different onset dates reported",
            status="open",
            detection_algorithm="test"
        )
        session.add(conflict)
        await session.commit()
    
    response = await physician_client.get(f"/api/v1/clinical/conflicts?patient_id={_TEST_PATIENT_ID}")
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["total"] == 1
    assert data["conflicts"][0]["conflict_type"] == "date"
    assert data["conflicts"][0]["severity"] == "medium"


@pytest.mark.asyncio
async def test_resolve_conflict(physician_client: AsyncClient):
    """Test resolving a conflict."""
    async with _TestSessionLocal() as session:
        conflict = Conflict(
            tenant_id=_TEST_TENANT_ID,
            patient_id=_TEST_PATIENT_ID,
            conflict_type="value",
            field_name="blood_pressure",
            conflicting_values={"source1": "120/80", "source2": "130/85"},
            severity="low",
            status="open",
            detection_algorithm="test"
        )
        session.add(conflict)
        await session.commit()
        await session.refresh(conflict)
        conflict_id = conflict.id
    
    response = await physician_client.post(
        f"/api/v1/clinical/conflicts/{conflict_id}/resolve",
        json={
            "resolved_value": {"accepted": "120/80"},
            "resolution_notes": "Accepted first reading as more recent"
        }
    )
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["status"] == "resolved"


# ============================================================================
# Clinical Summary Tests
# ============================================================================

@pytest.mark.asyncio
async def test_clinical_summary_empty(physician_client: AsyncClient):
    """Test clinical summary with no data."""
    response = await physician_client.post(
        "/api/v1/clinical/summary",
        json={"patient_id": str(_TEST_PATIENT_ID)}
    )
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["total_entities"] == 0
    assert data["total_conflicts"] == 0
    assert data["total_missing_data_alerts"] == 0


@pytest.mark.asyncio
async def test_clinical_summary_with_data(physician_client: AsyncClient):
    """Test clinical summary with entities."""
    async with _TestSessionLocal() as session:
        # Create some entities
        for i in range(3):
            entity = ResolvedEntity(
                tenant_id=_TEST_TENANT_ID,
                patient_id=_TEST_PATIENT_ID,
                entity_type="condition",
                display_name=f"Condition {i}",
                normalized_data={},
                confidence_score=0.9,
                source_count=1,
                status="active",
                last_resolved_at=datetime.now(timezone.utc)
            )
            session.add(entity)
        await session.commit()
    
    response = await physician_client.post(
        "/api/v1/clinical/summary",
        json={"patient_id": str(_TEST_PATIENT_ID)}
    )
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["total_entities"] == 3
    assert len(data["entities_by_type"]) == 1
    assert data["entities_by_type"][0]["entity_type"] == "condition"
    assert data["entities_by_type"][0]["count"] == 3


# ============================================================================
# Fuzzy Matching Tests
# ============================================================================

class TestFuzzyMatcher:
    """Unit tests for fuzzy matching logic."""
    
    def test_normalize_text(self):
        from app.fuzzy_matcher import FuzzyMatcher
        matcher = FuzzyMatcher()
        
        assert matcher.normalize_text("Type 2 Diabetes Mellitus") == "type 2 diabetes mellitus"
        assert matcher.normalize_text("Hypertension  (Essential)") == "hypertension essential"
    
    def test_exact_match(self):
        from app.fuzzy_matcher import FuzzyMatcher
        matcher = FuzzyMatcher()
        
        assert matcher.exact_match("Diabetes", "diabetes")
        assert matcher.exact_match("Type-2 Diabetes", "Type 2 Diabetes")
        assert not matcher.exact_match("Diabetes Type 1", "Diabetes Type 2")
    
    def test_levenshtein_similarity(self):
        from app.fuzzy_matcher import FuzzyMatcher
        matcher = FuzzyMatcher()
        
        # Similar strings
        score = matcher.levenshtein_similarity("Diabetes", "Diabetis")
        assert score > 0.8
        
        # Identical strings
        score = matcher.levenshtein_similarity("Hypertension", "Hypertension")
        assert score == 1.0
        
        # Very different strings
        score = matcher.levenshtein_similarity("Diabetes", "Cancer")
        assert score < 0.5
    
    def test_code_similarity(self):
        from app.fuzzy_matcher import FuzzyMatcher
        matcher = FuzzyMatcher()
        
        # Exact match
        score, reason = matcher.code_similarity("E11.9", "E11.9", "ICD-10", "ICD-10")
        assert score == 1.0
        assert "exact" in reason
        
        # Hierarchical match
        score, reason = matcher.code_similarity("E11", "E11.9", "ICD-10", "ICD-10")
        assert score == 0.85
        assert "hierarchical" in reason
    
    def test_match_entities(self):
        from app.fuzzy_matcher import FuzzyMatcher
        matcher = FuzzyMatcher(threshold=0.85)
        
        entity1 = {
            "standard_code": "E11.9",
            "standard_system": "ICD-10",
            "display_name": "Type 2 Diabetes Mellitus",
            "normalized_data": {}
        }
        
        entity2 = {
            "standard_code": "E11.9",
            "standard_system": "ICD-10",
            "display_name": "Diabetes Type 2",
            "normalized_data": {}
        }
        
        result = matcher.match_entities(entity1, entity2)
        assert result.similarity_score >= 0.85
        assert "code" in result.matched_fields or "display_name" in " ".join(result.matched_fields)


@pytest.mark.asyncio
async def test_terminology_normalize_fdc_and_safety_endpoints(physician_client: AsyncClient):
    """P1: Test FDC ingredient decomposition and AYUSH/allopathy medication safety endpoints."""
    norm_res = await physician_client.post(
        "/api/v1/clinical/terminology/normalize",
        params={"term": "Telma-H 40mg OD", "category": "medication"},
    )
    assert norm_res.status_code == 200
    ndata = norm_res.json()["data"]
    assert ndata["is_fdc"] is True
    assert [i["canonical_name"] for i in ndata["ingredients"]] == ["Telmisartan", "Hydrochlorothiazide"]

    safety_res = await physician_client.post(
        "/api/v1/clinical/medications/safety-check",
        json={
            "medications": ["Telma-H 40mg", "Telmisartan 40mg", "Thyronorm 50mcg", "Ashwagandha"],
            "allergies": ["Sulfa"],
        },
    )
    assert safety_res.status_code == 200
    sdata = safety_res.json()["data"]
    types = {a["alert_type"] for a in sdata["alerts"]}
    assert "duplicate_therapy" in types
    assert "ayush_interaction" in types
    assert "allergy" in types


@pytest.mark.asyncio
async def test_lab_intelligence_endpoint(physician_client: AsyncClient, monkeypatch):
    """P2: Test unit normalization, same-sample dedup, eGFR & velocity alerts endpoint."""
    from app.service import ClinicalService

    async def fake_fhir_resources(self, patient_id, resource_type=None):
        return [
            {
                "id": str(uuid.uuid4()),
                "resource_type": "Observation",
                "source_organization_name": "City Lab",
                "ingested_at": "2026-10-01T09:00:00+00:00",
                "resource_data": {
                    "code": {"text": "Serum Creatinine"},
                    "valueString": "88.4 umol/L",
                    "effectiveDateTime": "2026-10-01",
                    "sourceTrust": "hospital_verified",
                },
            },
            {
                "id": str(uuid.uuid4()),
                "resource_type": "Observation",
                "source_organization_name": "Metro Lab",
                "ingested_at": "2026-10-03T09:00:00+00:00",
                "resource_data": {
                    "code": {"text": "Serum Creatinine"},
                    "valueString": "1.9 mg/dL",
                    "effectiveDateTime": "2026-10-03",
                    "sourceTrust": "hospital_verified",
                },
            },
        ]

    monkeypatch.setattr(ClinicalService, "get_fhir_resources_for_patient", fake_fhir_resources)
    res = await physician_client.get(f"/api/v1/clinical/patients/{_TEST_PATIENT_ID}/lab-intelligence")
    assert res.status_code == 200
    payload = res.json()["data"]
    assert payload["deduplicated_count"] == 2
    assert len(payload["velocity_alerts"]) == 1
    assert payload["velocity_alerts"][0]["direction"] == "rapid_rise"


@pytest.mark.asyncio
async def test_clinical_service_unified_terminology_normalization():
    """Verify ClinicalService normalizes labs (CLNtk->BHTS), conditions (SNOMED), and meds (CDCI) cleanly."""
    import httpx
    from ccip_shared.terminology import (
        BHTSClient,
        CLNtkClient,
        CDCI_SYSTEM,
        LOINC_SYSTEM,
        SNOMED_CT_SYSTEM,
        TerminologySettings,
        UnifiedTerminologyClient,
    )
    from app.service import ClinicalService

    def clntk_handler(request: httpx.Request) -> httpx.Response:
        if "timeout" in request.url.params.get("q", "").lower():
            raise httpx.ConnectError("CLNtk down", request=request)
        return httpx.Response(
            200,
            json={"results": [{"loinc_num": "2345-7", "long_common_name": "Glucose [Mass/volume] in Serum or Plasma"}]},
        )

    def bhts_handler(request: httpx.Request) -> httpx.Response:
        filt = request.url.params.get("filter", "")
        if "Telma" in filt or "Metformin" in filt:
            code, sys_uri, disp = "CDCI-500", CDCI_SYSTEM, "Metformin Hydrochloride 500mg"
        elif "timeout" in filt.lower():
            raise httpx.ReadTimeout("BHTS timeout", request=request)
        else:
            code, sys_uri, disp = "38341003", SNOMED_CT_SYSTEM, "Hypertensive disorder"
        return httpx.Response(
            200,
            json={"resourceType": "ValueSet", "expansion": {"contains": [{"system": sys_uri, "code": code, "display": disp}]}},
        )

    t_settings = TerminologySettings(ENABLE_BHTS=True, ENABLE_CLNTK=True, TERMINOLOGY_MAX_RETRIES=0, TERMINOLOGY_RETRY_BASE_SECONDS=0.0)
    term_client = UnifiedTerminologyClient(
        settings=t_settings,
        clntk_client=CLNtkClient(base_url="http://clntk.mock", max_retries=0, retry_base_seconds=0.0, http_client=httpx.AsyncClient(transport=httpx.MockTransport(clntk_handler))),
        bhts_client=BHTSClient(base_url="https://bhts.mock/fhir", max_retries=0, retry_base_seconds=0.0, http_client=httpx.AsyncClient(transport=httpx.MockTransport(bhts_handler))),
    )

    async with _TestSessionLocal() as session:
        svc = ClinicalService(session, _TEST_TENANT_ID, _TEST_USER_ID, terminology_client=term_client)
        try:
            obs = await svc._normalize_entity_terminology({"entity_type": "observation", "display_name": "Fasting Glucose", "normalized_data": {}})
            assert obs["standard_code"] == "2345-7"
            assert obs["standard_system"] == LOINC_SYSTEM
            assert obs["normalized_data"]["canonical_terminology"]["provider"] == "clntk"

            cond = await svc._normalize_entity_terminology({"entity_type": "condition", "display_name": "Hypertension", "normalized_data": {}})
            assert cond["standard_code"] == "38341003"
            assert cond["standard_system"] == SNOMED_CT_SYSTEM

            med = await svc._normalize_entity_terminology({"entity_type": "medication", "display_name": "Telma-H 40mg", "normalized_data": {}})
            assert med["standard_code"] == "CDCI-500"
            assert med["standard_system"] == CDCI_SYSTEM
            assert med["normalized_data"]["is_fdc"] is True

            # Offline / timeout fallback must never crash or fabricate code
            offline = await svc._normalize_entity_terminology({"entity_type": "observation", "display_name": "Timeout Marker", "normalized_data": {}})
            assert offline.get("standard_code") is None
            assert offline["normalized_data"]["terminology_status"] == "unavailable"
        finally:
            await svc.close()
