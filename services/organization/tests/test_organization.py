"""
Organization Service — Unit Tests

Tests for organization, department, and staff management.
"""

from __future__ import annotations

import pytest
import pytest_asyncio
import uuid
from httpx import AsyncClient, ASGITransport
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


from app.database import Base, get_db
from app.main import app
from shared.ccip_shared.auth import get_current_user
from shared.ccip_shared.schemas import UserContext, UserRole

_test_engine = create_async_engine(
    "sqlite+aiosqlite://",
    connect_args={"check_same_thread": False},
)
_TestSessionLocal = async_sessionmaker(_test_engine, class_=AsyncSession, expire_on_commit=False)


async def _override_get_db():
    async with _TestSessionLocal() as session:
        try:
            yield session
        finally:
            await session.close()


@pytest_asyncio.fixture(autouse=True)
async def setup_db():
    for table in Base.metadata.tables.values():
        table.schema = None
    async with _test_engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield
    async with _test_engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)


@pytest.fixture
def mock_user_context():
    """Override FastAPI DB and auth dependencies for testing."""
    user = UserContext(
        user_id=uuid.uuid4(),
        tenant_id=uuid.UUID("12345678-1234-5678-1234-567812345678"),
        role=UserRole.ADMIN,
        email="admin@test.com",
    )
    app.dependency_overrides[get_db] = _override_get_db
    app.dependency_overrides[get_current_user] = lambda: user
    yield user
    app.dependency_overrides.clear()


@pytest_asyncio.fixture
async def client(mock_user_context):
    """Async HTTP client for testing."""
    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://test"
    ) as ac:
        yield ac


@pytest.mark.asyncio
class TestOrganizationEndpoints:
    """Test organization management endpoints."""

    async def test_create_organization(self, client: AsyncClient, mock_user_context):
        """Test organization creation."""
        payload = {
            "tenant_id": "12345678-1234-5678-1234-567812345678",
            "name": "City General Hospital",
            "organization_type": "hospital",
            "display_name": "City General Hospital",
            "city": "Mumbai",
            "state": "Maharashtra",
            "country": "India",
            "specialties": ["cardiology", "neurology"],
            "bed_capacity": 500,
            "icu_beds": 50,
            "is_hip": True,
        }
        response = await client.post("/api/v1/organizations", json=payload)
        assert response.status_code == 200
        data = response.json()
        assert data["success"] is True
        assert "data" in data
        assert data["data"]["name"] == "City General Hospital"

    async def test_list_organizations(self, client: AsyncClient, mock_user_context):
        """Test listing organizations."""
        response = await client.get("/api/v1/organizations")
        assert response.status_code == 200
        data = response.json()
        assert data["success"] is True
        assert "data" in data

    async def test_get_organization(self, client: AsyncClient, mock_user_context):
        """Test getting organization by ID."""
        # First create an organization
        create_payload = {
            "tenant_id": "12345678-1234-5678-1234-567812345678",
            "name": "Test Hospital",
            "organization_type": "hospital",
        }
        create_response = await client.post("/api/v1/organizations", json=create_payload)
        org_id = create_response.json()["data"]["id"]

        # Get the organization
        response = await client.get(f"/api/v1/organizations/{org_id}")
        assert response.status_code == 200
        data = response.json()
        assert data["data"]["id"] == org_id
        assert data["data"]["name"] == "Test Hospital"

    async def test_update_organization(self, client: AsyncClient, mock_user_context):
        """Test updating organization."""
        # Create
        create_payload = {
            "tenant_id": "12345678-1234-5678-1234-567812345678",
            "name": "Old Name Hospital",
            "organization_type": "hospital",
        }
        create_response = await client.post("/api/v1/organizations", json=create_payload)
        org_id = create_response.json()["data"]["id"]

        # Update
        update_payload = {"name": "New Name Hospital", "bed_capacity": 300}
        response = await client.put(f"/api/v1/organizations/{org_id}", json=update_payload)
        assert response.status_code == 200
        data = response.json()
        assert data["data"]["name"] == "New Name Hospital"
        assert data["data"]["bed_capacity"] == 300


@pytest.mark.asyncio
class TestDepartmentEndpoints:
    """Test department management endpoints."""

    async def test_create_department(self, client: AsyncClient, mock_user_context):
        """Test department creation."""
        # First create an organization
        org_payload = {
            "tenant_id": "12345678-1234-5678-1234-567812345678",
            "name": "Hospital for Departments",
            "organization_type": "hospital",
        }
        org_response = await client.post("/api/v1/organizations", json=org_payload)
        org_id = org_response.json()["data"]["id"]

        # Create department
        dept_payload = {
            "organization_id": org_id,
            "name": "Cardiology",
            "department_type": "outpatient",
        }
        response = await client.post(f"/api/v1/organizations/{org_id}/departments", json=dept_payload)
        assert response.status_code == 200
        data = response.json()
        assert data["data"]["name"] == "Cardiology"

    async def test_list_departments(self, client: AsyncClient, mock_user_context):
        """Test listing departments."""
        # Create organization and department
        org_payload = {
            "tenant_id": "12345678-1234-5678-1234-567812345678",
            "name": "Test Hospital",
            "organization_type": "hospital",
        }
        org_response = await client.post("/api/v1/organizations", json=org_payload)
        org_id = org_response.json()["data"]["id"]

        dept_payload = {
            "organization_id": org_id,
            "name": "Neurology",
            "department_type": "inpatient",
        }
        await client.post(f"/api/v1/organizations/{org_id}/departments", json=dept_payload)

        # List departments
        response = await client.get(f"/api/v1/organizations/{org_id}/departments")
        assert response.status_code == 200
        data = response.json()
        assert data["data"]["total"] >= 1


@pytest.mark.asyncio
class TestStaffMemberEndpoints:
    """Test staff member management endpoints."""

    async def test_create_staff_member(self, client: AsyncClient, mock_user_context):
        """Test adding staff member."""
        # Create organization
        org_payload = {
            "tenant_id": "12345678-1234-5678-1234-567812345678",
            "name": "Staff Test Hospital",
            "organization_type": "hospital",
        }
        org_response = await client.post("/api/v1/organizations", json=org_payload)
        org_id = org_response.json()["data"]["id"]

        # Add staff member
        staff_payload = {
            "organization_id": org_id,
            "user_id": str(uuid.uuid4()),
            "role": "physician",
            "specialization": "Cardiology",
            "designation": "Senior Consultant",
        }
        response = await client.post(f"/api/v1/organizations/{org_id}/staff", json=staff_payload)
        assert response.status_code == 200
        data = response.json()
        assert data["data"]["role"] == "physician"
        assert data["data"]["specialization"] == "Cardiology"

    async def test_list_staff_members(self, client: AsyncClient, mock_user_context):
        """Test listing staff members."""
        # Create organization
        org_payload = {
            "tenant_id": "12345678-1234-5678-1234-567812345678",
            "name": "Staff List Hospital",
            "organization_type": "clinic",
        }
        org_response = await client.post("/api/v1/organizations", json=org_payload)
        org_id = org_response.json()["data"]["id"]

        # Add staff
        staff_payload = {
            "organization_id": org_id,
            "user_id": str(uuid.uuid4()),
            "role": "nurse",
        }
        await client.post(f"/api/v1/organizations/{org_id}/staff", json=staff_payload)

        # List staff
        response = await client.get(f"/api/v1/organizations/{org_id}/staff")
        assert response.status_code == 200
        data = response.json()
        assert data["data"]["total"] >= 1
