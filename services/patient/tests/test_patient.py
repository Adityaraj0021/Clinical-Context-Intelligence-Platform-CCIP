"""
Patient Service — Tests

Comprehensive tests for patient profile CRUD, ABHA linking, and consent management.
Uses an in-memory async SQLite database for isolation.
"""

import uuid
from datetime import datetime, timezone

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import ARRAY, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.ext.compiler import compiles


@compiles(JSONB, "sqlite")
def _compile_jsonb_sqlite(type_, compiler, **kw):
    return "JSON"


@compiles(ARRAY, "sqlite")
def _compile_array_sqlite(type_, compiler, **kw):
    return "JSON"

from shared.ccip_shared.schemas import UserContext, UserRole
from app.database import Base, get_db
from app.models import PatientProfile, Consent
from app.main import app
from shared.ccip_shared.auth import get_current_user, require_role

# ---------------------------------------------------------------------------
# Test constants
# ---------------------------------------------------------------------------

_TEST_USER_ID = uuid.uuid4()
_TEST_TENANT_ID = uuid.uuid4()
_TEST_PHYSICIAN_ID = uuid.uuid4()
_TEST_ADMIN_ID = uuid.uuid4()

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
    role: UserRole = UserRole.PATIENT,
) -> UserContext:
    return UserContext(user_id=user_id, tenant_id=tenant_id, role=role, email="test@example.com")


async def _override_get_db():
    async with _TestSessionLocal() as session:
        try:
            yield session
        finally:
            await session.close()


def _override_patient_user():
    return _make_user_context()


def _override_physician_user():
    return _make_user_context(user_id=_TEST_PHYSICIAN_ID, role=UserRole.PHYSICIAN)


def _override_admin_user():
    return _make_user_context(user_id=_TEST_ADMIN_ID, role=UserRole.ADMIN)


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
async def patient_client():
    """AsyncClient authenticated as a patient."""
    app.dependency_overrides[get_db] = _override_get_db
    app.dependency_overrides[get_current_user] = _override_patient_user
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac
    app.dependency_overrides.clear()


@pytest_asyncio.fixture()
async def physician_client():
    """AsyncClient authenticated as a physician."""
    app.dependency_overrides[get_db] = _override_get_db
    app.dependency_overrides[get_current_user] = _override_physician_user
    # Override role-gated deps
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
async def created_profile(patient_client: AsyncClient):
    """Create and return a patient profile for use in other tests."""
    resp = await patient_client.post("/api/v1/patients/profile", json={
        "first_name": "Raj",
        "last_name": "Kumar",
        "date_of_birth": "1990-05-15",
        "gender": "male",
        "blood_group": "O+",
        "contact_phone": "+919876543210",
        "contact_email": "raj@example.com",
        "address": {"line": "123 MG Road", "city": "Bengaluru", "state": "Karnataka", "pin": "560001"},
        "emergency_contacts": [{"name": "Priya Kumar", "phone": "+919876543211", "relationship": "spouse"}],
    })
    assert resp.status_code == 200
    return resp.json()["data"]


# ============================================================================
# Health Check
# ============================================================================

@pytest.mark.asyncio
async def test_health_liveness(patient_client: AsyncClient):
    response = await patient_client.get("/health")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "ok"
    assert data["service"] == "patient-service"


# ============================================================================
# Patient Profile — Create
# ============================================================================

@pytest.mark.asyncio
async def test_create_profile_success(patient_client: AsyncClient):
    response = await patient_client.post("/api/v1/patients/profile", json={
        "first_name": "Ananya",
        "last_name": "Sharma",
        "date_of_birth": "1995-08-20",
        "gender": "female",
        "blood_group": "A+",
        "contact_phone": "+919123456789",
    })
    assert response.status_code == 200
    data = response.json()
    assert data["success"] is True
    assert data["data"]["first_name"] == "Ananya"
    assert data["data"]["last_name"] == "Sharma"
    assert data["data"]["gender"] == "female"
    assert data["data"]["blood_group"] == "A+"
    assert data["data"]["user_id"] == str(_TEST_USER_ID)
    assert data["data"]["tenant_id"] == str(_TEST_TENANT_ID)


@pytest.mark.asyncio
async def test_create_profile_minimal(patient_client: AsyncClient):
    """Only first_name is required."""
    response = await patient_client.post("/api/v1/patients/profile", json={
        "first_name": "Min",
    })
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["first_name"] == "Min"
    assert data["last_name"] is None
    assert data["date_of_birth"] is None


@pytest.mark.asyncio
async def test_create_profile_duplicate(patient_client: AsyncClient, created_profile):
    """Creating a second profile for the same user should fail with 409."""
    response = await patient_client.post("/api/v1/patients/profile", json={
        "first_name": "Duplicate",
    })
    assert response.status_code == 409


@pytest.mark.asyncio
async def test_create_profile_validation_missing_name(patient_client: AsyncClient):
    """Missing required first_name → 422."""
    response = await patient_client.post("/api/v1/patients/profile", json={})
    assert response.status_code == 422


@pytest.mark.asyncio
async def test_create_profile_empty_first_name(patient_client: AsyncClient):
    """first_name must have min_length=1 → 422."""
    response = await patient_client.post("/api/v1/patients/profile", json={
        "first_name": "",
    })
    assert response.status_code == 422


# ============================================================================
# Patient Profile — Read
# ============================================================================

@pytest.mark.asyncio
async def test_get_profile_success(patient_client: AsyncClient, created_profile):
    response = await patient_client.get("/api/v1/patients/profile")
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["first_name"] == "Raj"
    assert data["last_name"] == "Kumar"
    assert data["contact_phone"] == "+919876543210"
    assert data["address"]["city"] == "Bengaluru"
    assert len(data["emergency_contacts"]) == 1


@pytest.mark.asyncio
async def test_get_profile_not_found(patient_client: AsyncClient):
    """No profile created yet → 404."""
    response = await patient_client.get("/api/v1/patients/profile")
    assert response.status_code == 404


# ============================================================================
# Patient Profile — Update
# ============================================================================

@pytest.mark.asyncio
async def test_update_profile_success(patient_client: AsyncClient, created_profile):
    response = await patient_client.put("/api/v1/patients/profile", json={
        "last_name": "Kumar-Updated",
        "blood_group": "B+",
    })
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["last_name"] == "Kumar-Updated"
    assert data["blood_group"] == "B+"
    assert data["first_name"] == "Raj"  # unchanged


@pytest.mark.asyncio
async def test_update_profile_not_found(patient_client: AsyncClient):
    response = await patient_client.put("/api/v1/patients/profile", json={
        "first_name": "Ghost",
    })
    assert response.status_code == 404


@pytest.mark.asyncio
async def test_update_profile_empty_body(patient_client: AsyncClient, created_profile):
    """Empty update — should succeed and return existing profile."""
    response = await patient_client.put("/api/v1/patients/profile", json={})
    assert response.status_code == 200
    assert response.json()["data"]["first_name"] == "Raj"


# ============================================================================
# Patient Profile — Get By ID (physician/admin)
# ============================================================================

@pytest.mark.asyncio
async def test_physician_can_get_patient_by_id(patient_client: AsyncClient, created_profile):
    patient_id = created_profile["id"]
    # Without consent, physician must be denied
    app.dependency_overrides[get_current_user] = _override_physician_user
    denied_resp = await patient_client.get(f"/api/v1/patients/{patient_id}")
    assert denied_resp.status_code == 403

    # Grant consent as patient
    app.dependency_overrides[get_current_user] = _override_patient_user
    c_resp = await patient_client.post("/api/v1/patients/consents", json={
        "granted_to_user_id": str(_TEST_PHYSICIAN_ID),
        "consent_type": "data_access",
        "purpose": "treatment",
    })
    assert c_resp.status_code == 200
    consent_id = c_resp.json()["data"]["id"]
    g_resp = await patient_client.put(f"/api/v1/patients/consents/{consent_id}", json={"status": "granted"})
    assert g_resp.status_code == 200

    # With consent, physician can read profile
    app.dependency_overrides[get_current_user] = _override_physician_user
    response = await patient_client.get(f"/api/v1/patients/{patient_id}")
    assert response.status_code == 200
    assert response.json()["data"]["first_name"] == "Raj"


@pytest.mark.asyncio
async def test_admin_can_get_patient_by_id(patient_client: AsyncClient, created_profile):
    patient_id = created_profile["id"]
    app.dependency_overrides[get_current_user] = _override_admin_user
    response = await patient_client.get(f"/api/v1/patients/{patient_id}")
    assert response.status_code == 200


@pytest.mark.asyncio
async def test_get_nonexistent_patient_by_id(patient_client: AsyncClient):
    fake_id = str(uuid.uuid4())
    # Physician without consent gets 403; admin gets 404
    app.dependency_overrides[get_current_user] = _override_physician_user
    phys_resp = await patient_client.get(f"/api/v1/patients/{fake_id}")
    assert phys_resp.status_code == 403
    app.dependency_overrides[get_current_user] = _override_admin_user
    response = await patient_client.get(f"/api/v1/patients/{fake_id}")
    assert response.status_code == 404


# ============================================================================
# ABHA Linking
# ============================================================================

@pytest.mark.asyncio
async def test_link_abha_success(patient_client: AsyncClient, created_profile):
    response = await patient_client.post("/api/v1/patients/abha/link", json={
        "abha_number": "91-2345-6789-0123",
        "abha_address": "raj.kumar@abdm",
    })
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["abha_number"] == "91-2345-6789-0123"
    assert data["abha_address"] == "raj.kumar@abdm"


@pytest.mark.asyncio
async def test_link_abha_no_profile(patient_client: AsyncClient):
    """Cannot link ABHA without a profile → 404."""
    response = await patient_client.post("/api/v1/patients/abha/link", json={
        "abha_number": "91-2345-6789-0123",
    })
    assert response.status_code == 404


@pytest.mark.asyncio
async def test_link_abha_too_short(patient_client: AsyncClient, created_profile):
    """ABHA number must be at least 14 characters → 422."""
    response = await patient_client.post("/api/v1/patients/abha/link", json={
        "abha_number": "short",
    })
    assert response.status_code == 422


@pytest.mark.asyncio
async def test_link_abha_update(patient_client: AsyncClient, created_profile):
    """Linking ABHA again should update the existing one."""
    await patient_client.post("/api/v1/patients/abha/link", json={
        "abha_number": "91-0000-0000-0001",
    })
    response = await patient_client.post("/api/v1/patients/abha/link", json={
        "abha_number": "91-0000-0000-0002",
    })
    assert response.status_code == 200
    assert response.json()["data"]["abha_number"] == "91-0000-0000-0002"

    # Verify it persisted
    profile = await patient_client.get("/api/v1/patients/profile")
    assert profile.json()["data"]["abha_number"] == "91-0000-0000-0002"


# ============================================================================
# Consent Management — Create
# ============================================================================

@pytest.mark.asyncio
async def test_create_consent_success(patient_client: AsyncClient, created_profile):
    response = await patient_client.post("/api/v1/patients/consents", json={
        "consent_type": "data_access",
        "purpose": "Treatment",
        "granted_to_user_id": str(uuid.uuid4()),
        "hi_types": ["Prescription", "DiagnosticReport"],
        "expiry_at": "2027-12-31T23:59:59Z",
    })
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["consent_type"] == "data_access"
    assert data["status"] == "requested"
    assert data["purpose"] == "Treatment"


@pytest.mark.asyncio
async def test_create_consent_all_types(patient_client: AsyncClient, created_profile):
    """All four consent types should be accepted."""
    for ct in ["data_access", "data_share", "abdm_hip", "abdm_hiu"]:
        response = await patient_client.post("/api/v1/patients/consents", json={
            "consent_type": ct,
        })
        assert response.status_code == 200, f"consent_type={ct} failed"
        assert response.json()["data"]["consent_type"] == ct


@pytest.mark.asyncio
async def test_create_consent_invalid_type(patient_client: AsyncClient, created_profile):
    """Invalid consent_type → 422."""
    response = await patient_client.post("/api/v1/patients/consents", json={
        "consent_type": "invalid_type",
    })
    assert response.status_code == 422


@pytest.mark.asyncio
async def test_create_consent_no_profile(patient_client: AsyncClient):
    """Cannot create consent without a patient profile → 404."""
    response = await patient_client.post("/api/v1/patients/consents", json={
        "consent_type": "data_access",
    })
    assert response.status_code == 404


# ============================================================================
# Consent Management — List
# ============================================================================

@pytest.mark.asyncio
async def test_list_consents_empty(patient_client: AsyncClient, created_profile):
    response = await patient_client.get("/api/v1/patients/consents")
    assert response.status_code == 200
    assert response.json()["data"] == []


@pytest.mark.asyncio
async def test_list_consents_with_data(patient_client: AsyncClient, created_profile):
    await patient_client.post("/api/v1/patients/consents", json={"consent_type": "data_access", "purpose": "Treatment"})
    await patient_client.post("/api/v1/patients/consents", json={"consent_type": "data_share", "purpose": "Research"})

    response = await patient_client.get("/api/v1/patients/consents")
    assert response.status_code == 200
    consents = response.json()["data"]
    assert len(consents) == 2


# ============================================================================
# Consent Management — Update Status
# ============================================================================

@pytest.mark.asyncio
async def test_grant_consent(patient_client: AsyncClient, created_profile):
    resp = await patient_client.post("/api/v1/patients/consents", json={
        "consent_type": "data_access",
        "purpose": "Treatment",
    })
    consent_id = resp.json()["data"]["id"]

    response = await patient_client.put(f"/api/v1/patients/consents/{consent_id}", json={
        "status": "granted",
    })
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["status"] == "granted"
    assert data["granted_at"] is not None


@pytest.mark.asyncio
async def test_revoke_consent(patient_client: AsyncClient, created_profile):
    resp = await patient_client.post("/api/v1/patients/consents", json={"consent_type": "data_access"})
    consent_id = resp.json()["data"]["id"]

    await patient_client.put(f"/api/v1/patients/consents/{consent_id}", json={"status": "granted"})
    response = await patient_client.put(f"/api/v1/patients/consents/{consent_id}", json={"status": "revoked"})
    assert response.status_code == 200
    assert response.json()["data"]["status"] == "revoked"


@pytest.mark.asyncio
async def test_deny_consent(patient_client: AsyncClient, created_profile):
    resp = await patient_client.post("/api/v1/patients/consents", json={"consent_type": "data_share"})
    consent_id = resp.json()["data"]["id"]

    response = await patient_client.put(f"/api/v1/patients/consents/{consent_id}", json={"status": "denied"})
    assert response.status_code == 200
    assert response.json()["data"]["status"] == "denied"


@pytest.mark.asyncio
async def test_update_nonexistent_consent(patient_client: AsyncClient, created_profile):
    fake_id = str(uuid.uuid4())
    response = await patient_client.put(f"/api/v1/patients/consents/{fake_id}", json={"status": "granted"})
    assert response.status_code == 404


@pytest.mark.asyncio
async def test_update_consent_invalid_status(patient_client: AsyncClient, created_profile):
    resp = await patient_client.post("/api/v1/patients/consents", json={"consent_type": "data_access"})
    consent_id = resp.json()["data"]["id"]

    response = await patient_client.put(f"/api/v1/patients/consents/{consent_id}", json={"status": "invalid_status"})
    assert response.status_code == 422


@pytest.mark.asyncio
async def test_cannot_update_other_users_consent(patient_client: AsyncClient, created_profile):
    """Create consent as one user, try to update as a different user → 403 or 404."""
    resp = await patient_client.post("/api/v1/patients/consents", json={"consent_type": "data_access"})
    consent_id = resp.json()["data"]["id"]

    # Switch to a different patient user
    other_user_id = uuid.uuid4()
    app.dependency_overrides[get_current_user] = lambda: _make_user_context(user_id=other_user_id)

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as other_client:
        response = await other_client.put(f"/api/v1/patients/consents/{consent_id}", json={"status": "granted"})
        # Should fail — 404 (no profile for other user) or 403 (not authorized)
        assert response.status_code in (403, 404)


# ============================================================================
# Schema Validation (unit tests)
# ============================================================================

class TestSchemaValidation:
    def test_patient_profile_create_schema(self):
        from app.schemas import PatientProfileCreate
        p = PatientProfileCreate(first_name="Test")
        assert p.first_name == "Test"
        assert p.emergency_contacts == []

    def test_consent_create_valid_types(self):
        from app.schemas import ConsentCreateRequest
        for ct in ["data_access", "data_share", "abdm_hip", "abdm_hiu"]:
            c = ConsentCreateRequest(consent_type=ct)
            assert c.consent_type == ct

    def test_consent_update_valid_statuses(self):
        from app.schemas import ConsentUpdateRequest
        for s in ["granted", "denied", "revoked"]:
            c = ConsentUpdateRequest(status=s)
            assert c.status == s

    def test_abha_link_min_length(self):
        from app.schemas import ABHALinkRequest
        with pytest.raises(Exception):
            ABHALinkRequest(abha_number="short")

    def test_abha_link_valid(self):
        from app.schemas import ABHALinkRequest
        a = ABHALinkRequest(abha_number="91-2345-6789-0123")
        assert a.abha_number == "91-2345-6789-0123"


@pytest.mark.asyncio
async def test_cross_tenant_isolation_get_profile_by_id(patient_client: AsyncClient, created_profile):
    """PAT-01: A physician from a different tenant cannot access another tenant's patient."""
    patient_id = created_profile["id"]
    other_tenant_id = uuid.uuid4()
    app.dependency_overrides[get_current_user] = lambda: _make_user_context(
        user_id=_TEST_PHYSICIAN_ID,
        tenant_id=other_tenant_id,
        role=UserRole.PHYSICIAN,
    )
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as other_tenant_client:
        response = await other_tenant_client.get(f"/api/v1/patients/{patient_id}")
        assert response.status_code in (403, 404)


@pytest.mark.asyncio
async def test_caregiver_delegation_and_stigma_consent_endpoints(patient_client: AsyncClient, created_profile):
    """P3/P4: Test caregiver delegation create/list/delegated-to-me/revoke and stigma-safe excluded_categories."""
    caregiver_uid = uuid.uuid4()
    cg_res = await patient_client.post(
        "/api/v1/patients/caregivers",
        json={
            "caregiver_user_id": str(caregiver_uid),
            "relationship": "daughter",
            "expires_in_days": 14,
            "excluded_categories": ["mental_health", "hiv_sti"],
        },
    )
    assert cg_res.status_code == 200
    cg_data = cg_res.json()["data"]
    assert cg_data["consent_type"] == "caregiver"
    assert cg_data["status"] == "granted"
    assert cg_data["excluded_categories"] == ["mental_health", "hiv_sti"]

    list_res = await patient_client.get("/api/v1/patients/caregivers")
    assert list_res.status_code == 200
    assert len(list_res.json()["data"]) == 1

    # Switch active caller to caregiver user and verify delegated-to-me & profile proxy read
    app.dependency_overrides[get_current_user] = lambda: _make_user_context(
        user_id=caregiver_uid,
        tenant_id=_TEST_TENANT_ID,
        role=UserRole.PATIENT,
    )
    dep_res = await patient_client.get("/api/v1/patients/caregivers/delegated-to-me")
    assert dep_res.status_code == 200
    assert len(dep_res.json()["data"]) == 1
    assert dep_res.json()["data"][0]["patient_id"] == created_profile["id"]

    # Switch back to patient owner and revoke caregiver delegation
    app.dependency_overrides[get_current_user] = _override_patient_user
    del_res = await patient_client.delete(f"/api/v1/patients/caregivers/{cg_data['id']}")
    assert del_res.status_code == 200
    assert del_res.json()["data"]["status"] == "revoked"
