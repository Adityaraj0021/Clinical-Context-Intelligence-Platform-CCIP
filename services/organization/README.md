# Organization Service

Healthcare organization, department, and staff management microservice.

## Features

- **Organization Management**: CRUD operations for hospitals, clinics, diagnostic centers
- **Department Management**: Create and manage departments/wards within organizations
- **Staff Management**: Link healthcare staff to organizations and departments
- **External Identifiers**: Support for ABDM facility IDs and other external identifiers
- **ABDM Integration**: HIP (Health Information Provider) and HIU (Health Information User) flags
- **Capacity Tracking**: Bed capacity, ICU beds, emergency beds
- **Services & Specialties**: Track services offered and medical specialties available

## Database Schema

### Tables (in `organization_schema`)

1. **organizations**: Healthcare facilities
   - Basic info: name, type, contact, address
   - Capacity: bed_capacity, icu_beds, emergency_beds
   - ABDM: abdm_facility_id, is_hip, is_hiu
   - Operational: operational_hours, services_offered, specialties

2. **departments**: Departments/wards within organizations
   - Links to organization
   - Department type (ward, outpatient, ICU, etc.)
   - Contact info and location

3. **staff_members**: Healthcare staff
   - Links to organization and optionally department
   - Links to user (auth service)
   - Role, specialization, designation, license_number
   - Joined/left dates

4. **organization_identifiers**: External identifiers
   - System (e.g., "abdm_hfr", "rohini")
   - Value
   - Verification status

## API Endpoints

### Organizations
- `POST /api/v1/organizations` - Create organization
- `GET /api/v1/organizations` - List organizations (paginated)
- `GET /api/v1/organizations/{id}` - Get organization
- `PUT /api/v1/organizations/{id}` - Update organization
- `DELETE /api/v1/organizations/{id}` - Soft delete

### Identifiers
- `POST /api/v1/organizations/{id}/identifiers` - Add external identifier
- `GET /api/v1/organizations/{id}/identifiers` - List identifiers

### Departments
- `POST /api/v1/organizations/{id}/departments` - Create department
- `GET /api/v1/organizations/{id}/departments` - List departments
- `GET /api/v1/organizations/departments/{id}` - Get department
- `PUT /api/v1/organizations/departments/{id}` - Update department
- `DELETE /api/v1/organizations/departments/{id}` - Soft delete

### Staff
- `POST /api/v1/organizations/{id}/staff` - Add staff member
- `GET /api/v1/organizations/{id}/staff` - List staff (optional: filter by department)
- `GET /api/v1/organizations/staff/{id}` - Get staff member
- `PUT /api/v1/organizations/staff/{id}` - Update staff member
- `DELETE /api/v1/organizations/staff/{id}` - Soft delete

## Running Locally

### With Docker Compose

```bash
# Start all services
docker compose -f infrastructure/docker/docker-compose.yml up -d

# Run migrations
docker exec ccip-org alembic upgrade head

# View logs
docker logs -f ccip-org
```

### Standalone (Development)

```bash
cd services/organization

# Install dependencies
pip install -r requirements.txt
pip install ../../shared/

# Set environment variables
export POSTGRES_HOST=localhost
export POSTGRES_DB=ccip_organization
export SERVICE_PORT=8003

# Run migrations
alembic upgrade head

# Start service
uvicorn app.main:app --host 0.0.0.0 --port 8003 --reload
```

## Testing

```bash
# Run tests
pytest tests/ -v

# With coverage
pytest tests/ --cov=app --cov-report=html
```

## Database Migration

```bash
# Create a new migration
alembic revision --autogenerate -m "Description of changes"

# Apply migrations
alembic upgrade head

# Rollback
alembic downgrade -1
```

## Environment Variables

| Variable | Description | Default |
|----------|-------------|---------|
| `SERVICE_NAME` | Service identifier | `organization-service` |
| `SERVICE_PORT` | Port to listen on | `8003` |
| `POSTGRES_HOST` | PostgreSQL host | `postgres` |
| `POSTGRES_PORT` | PostgreSQL port | `5432` |
| `POSTGRES_USER` | Database user | `ccip_admin` |
| `POSTGRES_PASSWORD` | Database password | Required |
| `POSTGRES_DB` | Database name | `ccip_organization` |
| `REDIS_HOST` | Redis host | `redis` |
| `REDIS_PORT` | Redis port | `6379` |
| `LOG_LEVEL` | Logging level | `INFO` |
| `DEBUG` | Debug mode | `True` |

## Authorization

Most endpoints require authentication via JWT (handled by API Gateway):

- **Hospital Admin** or **System Admin**: Can create, update, delete organizations
- **Any authenticated user**: Can view organizations, departments, staff

## Usage Example

```python
import httpx

# Create organization
async with httpx.AsyncClient() as client:
    response = await client.post(
        "http://localhost:8000/api/v1/organizations",
        json={
            "tenant_id": "12345678-1234-5678-1234-567812345678",
            "name": "City General Hospital",
            "organization_type": "hospital",
            "city": "Mumbai",
            "state": "Maharashtra",
            "specialties": ["cardiology", "neurology"],
            "bed_capacity": 500,
            "icu_beds": 50,
            "is_hip": True,
        },
        headers={"Authorization": "Bearer YOUR_JWT_TOKEN"}
    )
    org = response.json()["data"]
    print(f"Created organization: {org['id']}")

# Add ABDM facility ID
    await client.post(
        f"http://localhost:8000/api/v1/organizations/{org['id']}/identifiers",
        json={
            "system": "abdm_hfr",
            "value": "IN3810000001",
            "display": "ABDM Health Facility Registry ID"
        },
        headers={"Authorization": "Bearer YOUR_JWT_TOKEN"}
    )
```

## Integration with Other Services

### FHIR Service
- Uses organization_id to link FHIR resources to facilities
- Queries organization details for resource metadata

### Patient Service
- Consent records reference granted_to_org_id
- Links patient visits to organizations

### Auth Service
- Staff members reference user_id from auth service
- Role-based access control for organization management

## Next Steps

- [ ] Add organization logo/image upload
- [ ] Implement accreditation tracking
- [ ] Add license/registration expiry alerts
- [ ] Create organization hierarchy (multi-branch hospitals)
- [ ] Add insurance network participation tracking
