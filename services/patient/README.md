# Patient Service

Patient profile management, consent management, and ABHA (Ayushman Bharat Health Account) linking microservice.

## Purpose

The Patient Service manages all patient-related data including:
- Patient demographic profiles
- Health information consent management
- ABHA ID linking for ABDM integration
- Patient identifiers across healthcare systems
- Emergency contact information

## Architecture

### Technology Stack
- **Framework:** FastAPI 0.104+
- **Database:** PostgreSQL with SQLAlchemy 2.0+ (async)
- **Validation:** Pydantic 2.5+
- **Migrations:** Alembic
- **Caching:** Redis

### Database Schema

**Schema:** `patient_schema`

**Tables:**

1. **patient_profiles** - Patient demographic data
   - `id` (UUID, PK)
   - `user_id` (UUID, unique) - Links to auth service user
   - `tenant_id` (UUID)
   - `abha_number`, `abha_address` - ABDM integration
   - `first_name`, `last_name`
   - `date_of_birth`, `gender`, `blood_group`
   - `contact_phone`, `contact_email`
   - `address` (JSONB) - Structured address
   - `emergency_contacts` (JSONB array)
   - `metadata` (JSONB), timestamps

2. **consents** - Health information sharing consents
   - `id` (UUID, PK)
   - `tenant_id` (UUID)
   - `patient_id` (FK → patient_profiles.id)
   - `granted_to_user_id` (UUID) - Physician/staff
   - `granted_to_org_id` (UUID) - Organization
   - `consent_type` - Type of consent
   - `purpose` - Reason for data access
   - `hi_types` (array) - Health information types
   - `date_range_from`, `date_range_to` - Date range filter
   - `expiry_at` - Consent expiration
   - `status` - requested, granted, denied, revoked
   - `abdm_consent_id`, `abdm_consent_artifact` (JSONB)
   - `excluded_categories` (JSONB) — Stigma-safe exclusions (`mental_health`, `hiv_sti`, `tuberculosis`, `reproductive_obgyn`)
   - `caregiver_permissions` (JSONB) — Scoped proxy delegation flags & relationship (added in Alembic `002`)
   - `granted_at`, `revoked_at`, timestamps

## API Endpoints

### Patient Profile Endpoints

#### POST `/api/v1/patients/profile`
Create patient profile for the current authenticated user.

**Headers:**
```
Authorization: Bearer {access_token}
```

**Request:**
```json
{
  "first_name": "Rajesh",
  "last_name": "Kumar",
  "date_of_birth": "1985-05-15",
  "gender": "male",
  "blood_group": "O+",
  "contact_phone": "+91-9876543210",
  "contact_email": "rajesh@example.com",
  "address": {
    "line1": "123 MG Road",
    "line2": "Apt 4B",
    "city": "Mumbai",
    "state": "Maharashtra",
    "postal_code": "400001",
    "country": "India"
  },
  "emergency_contacts": [
    {
      "name": "Priya Kumar",
      "relationship": "spouse",
      "phone": "+91-9876543211"
    }
  ]
}
```

**Response:**
```json
{
  "success": true,
  "message": "Profile created",
  "data": {
    "id": "uuid",
    "user_id": "uuid",
    "tenant_id": "uuid",
    "first_name": "Rajesh",
    "last_name": "Kumar",
    "date_of_birth": "1985-05-15",
    "gender": "male",
    "blood_group": "O+",
    "created_at": "2026-11-01T10:00:00Z"
  }
}
```

---

#### GET `/api/v1/patients/profile`
Get current user's patient profile.

**Headers:**
```
Authorization: Bearer {access_token}
```

**Response:**
```json
{
  "success": true,
  "data": {
    "id": "uuid",
    "user_id": "uuid",
    "first_name": "Rajesh",
    "last_name": "Kumar",
    "abha_number": "12-3456-7890-1234",
    "abha_address": "rajesh.kumar@abdm",
    "date_of_birth": "1985-05-15",
    "gender": "male",
    "blood_group": "O+",
    "contact_phone": "+91-9876543210",
    "address": {...},
    "emergency_contacts": [...]
  }
}
```

---

#### PUT `/api/v1/patients/profile`
Update current user's patient profile.

**Headers:**
```
Authorization: Bearer {access_token}
```

**Request:**
```json
{
  "contact_phone": "+91-9876543299",
  "address": {
    "line1": "456 New Street",
    "city": "Pune",
    "state": "Maharashtra",
    "postal_code": "411001",
    "country": "India"
  }
}
```

**Response:**
```json
{
  "success": true,
  "message": "Profile updated",
  "data": {
    "id": "uuid",
    "contact_phone": "+91-9876543299",
    "updated_at": "2026-11-01T11:00:00Z"
  }
}
```

---

#### GET `/api/v1/patients/{patient_id}`
Get patient profile by ID (physician/admin only, consent required).

**Headers:**
```
Authorization: Bearer {physician_access_token}
```

**Response:**
```json
{
  "success": true,
  "data": {
    "id": "uuid",
    "first_name": "Rajesh",
    "last_name": "Kumar",
    "date_of_birth": "1985-05-15",
    "gender": "male",
    "blood_group": "O+"
  }
}
```

**Note:** Actual data returned depends on consent grants.

---

### ABHA Linking Endpoints

#### POST `/api/v1/patients/abha/link`
Link ABHA ID to patient profile.

**Headers:**
```
Authorization: Bearer {access_token}
```

**Request:**
```json
{
  "abha_number": "12-3456-7890-1234",
  "abha_address": "rajesh.kumar@abdm"
}
```

**Response:**
```json
{
  "success": true,
  "message": "ABHA linked",
  "data": {
    "abha_number": "12-3456-7890-1234",
    "abha_address": "rajesh.kumar@abdm"
  }
}
```

**Status:** Stub implementation - actual ABHA verification pending ABDM service integration.

---

### Consent Management Endpoints

#### GET `/api/v1/patients/consents`
List all consents for the current patient.

**Headers:**
```
Authorization: Bearer {access_token}
```

**Response:**
```json
{
  "success": true,
  "data": [
    {
      "id": "uuid",
      "patient_id": "uuid",
      "granted_to_user_id": "uuid",
      "granted_to_org_id": "uuid",
      "consent_type": "data_share",
      "purpose": "treatment",
      "status": "granted",
      "expiry_at": "2027-11-01T00:00:00Z",
      "granted_at": "2026-11-01T10:00:00Z",
      "created_at": "2026-11-01T09:00:00Z"
    }
  ]
}
```

---

#### POST `/api/v1/patients/consents`
Create a new data-sharing consent.

**Headers:**
```
Authorization: Bearer {access_token}
```

**Request:**
```json
{
  "granted_to_user_id": "physician_uuid",
  "granted_to_org_id": "hospital_uuid",
  "consent_type": "data_share",
  "purpose": "treatment",
  "hi_types": ["Prescription", "DiagnosticReport", "Condition"],
  "date_range_from": "2020-01-01T00:00:00Z",
  "date_range_to": "2026-12-31T23:59:59Z",
  "expiry_at": "2027-12-31T23:59:59Z"
}
```

**Response:**
```json
{
  "success": true,
  "message": "Consent created",
  "data": {
    "id": "uuid",
    "status": "requested",
    "created_at": "2026-11-01T10:00:00Z"
  }
}
```

---

#### PUT `/api/v1/patients/consents/{consent_id}`
Grant, deny, or revoke a consent.

**Headers:**
```
Authorization: Bearer {access_token}
```

**Request:**
```json
{
  "status": "granted"  // or "denied", "revoked"
}
```

**Response:**
```json
{
  "success": true,
  "message": "Consent granted",
  "data": {
    "id": "uuid",
    "status": "granted",
    "granted_at": "2026-11-01T10:05:00Z"
  }
}
```

---

## Internal Architecture

### Directory Structure
```
services/patient/
├── app/
│   ├── __init__.py
│   ├── config.py        # Environment configuration
│   ├── database.py      # SQLAlchemy async engine
│   ├── main.py          # FastAPI application
│   ├── models.py        # PatientProfile, Consent models
│   ├── router.py        # API endpoints
│   ├── schemas.py       # Pydantic request/response models
│   └── service.py       # Business logic
├── alembic/
│   ├── env.py
│   └── versions/
│       └── 001_initial_patient_schema.py
├── tests/
│   ├── __init__.py
│   └── test_patient.py  # 10 unit tests
├── alembic.ini
├── Dockerfile
├── requirements.txt
└── README.md
```

### Service Layer (`service.py`)

**PatientService** class handles:
- Patient profile CRUD
- ABHA linking
- Consent management
- Data validation

**Key Methods:**
- `create_profile()` - Create patient profile
- `get_profile()` - Get profile by user_id
- `get_profile_by_id()` - Get profile by patient_id
- `update_profile()` - Update profile data
- `link_abha()` - Link ABHA ID
- `create_consent()` - Create consent request
- `list_consents()` - List patient consents
- `update_consent_status()` - Grant/deny/revoke consent

### Data Models

**Address Structure (JSONB):**
```json
{
  "line1": "123 Street",
  "line2": "Apartment 4B",
  "city": "Mumbai",
  "state": "Maharashtra",
  "postal_code": "400001",
  "country": "India",
  "coordinates": {
    "latitude": 19.0760,
    "longitude": 72.8777
  }
}
```

**Emergency Contact Structure (JSONB array):**
```json
[
  {
    "name": "Contact Name",
    "relationship": "spouse|parent|sibling|friend|other",
    "phone": "+91-9876543210",
    "email": "contact@example.com"
  }
]
```

### Consent Types

- **`data_access` / `data_share`** — Share health information with time windows & stigma-safe `excluded_categories`
- **`abdm_hip` / `abdm_hiu`** — ABDM Health Information Provider / User consents
- **`caregiver`** — Expiring family caregiver proxy delegation (`POST /api/v1/patients/caregivers`, `GET /api/v1/patients/caregivers`, `GET /api/v1/patients/caregivers/delegated-to-me`, `DELETE /api/v1/patients/caregivers/{consent_id}`)

### Consent Status Lifecycle

```
requested → granted/denied
granted → revoked
```

## Environment Variables

| Variable | Description | Default | Required |
|----------|-------------|---------|----------|
| `SERVICE_NAME` | Service identifier | `patient-service` | No |
| `SERVICE_PORT` | Port to bind | `8002` | No |
| `ENVIRONMENT` | Environment name | `development` | No |
| `DEBUG` | Debug mode | `True` | No |
| `LOG_LEVEL` | Logging level | `INFO` | No |
| `POSTGRES_HOST` | PostgreSQL host | `postgres` | **Yes** |
| `POSTGRES_PORT` | PostgreSQL port | `5432` | No |
| `POSTGRES_USER` | Database user | `ccip_admin` | **Yes** |
| `POSTGRES_PASSWORD` | Database password | ⚠️ CHANGE ME | **Yes** |
| `POSTGRES_DB` | Database name | `ccip` | **Yes** |
| `REDIS_HOST` | Redis host | `redis` | **Yes** |
| `REDIS_PORT` | Redis port | `6379` | No |
| `AUTH_SERVICE_URL` | Auth service URL | `http://auth-service:8001` | **Yes** |

## Running Locally

### With Docker Compose

```bash
# Start services
docker compose -f infrastructure/docker/docker-compose.yml up -d postgres redis patient-service

# Run migrations
docker exec ccip-patient alembic upgrade head

# View logs
docker logs -f ccip-patient

# Run tests
docker exec ccip-patient pytest tests/ -v
```

### Standalone (Development)

```bash
cd services/patient

# Install dependencies
pip install -r requirements.txt
pip install ../../shared/

# Set environment variables
export POSTGRES_HOST=localhost
export POSTGRES_DB=ccip
export SERVICE_PORT=8002

# Run migrations
alembic upgrade head

# Start service
uvicorn app.main:app --host 0.0.0.0 --port 8002 --reload
```

## Testing

### Run Unit Tests
```bash
pytest tests/ -v
```

### Run with Coverage
```bash
pytest tests/ --cov=app --cov-report=html
```

### Test Summary
- **Total Tests:** 37 passing (including caregiver proxy delegation & stigma-safe `excluded_categories`)
- **Test Framework:** pytest with pytest-asyncio

### Test Cases
- Profile creation (success, duplicate)
- Profile retrieval
- Profile update
- ABHA linking
- Consent creation
- Consent listing
- Consent status update (grant, revoke)
- Access control (physician accessing patient data)

## Integration with Other Services

### Auth Service
- `user_id` links patient profile to user account
- Patient role assigned during registration

### Organization Service
- `granted_to_org_id` in consents references organizations
- Hospital-specific consent management

### FHIR Service (Pending)
- FHIR Patient resources will reference patient profiles
- Consent enforcement on FHIR data access

### ABDM Service (Pending)
- ABHA verification workflow
- M3 consent artifact management
- HIU/HIP integration

### API Gateway
- All endpoints routed via `/api/v1/patients/*`
- JWT verification and user context injection

## Security & Privacy

### Implemented
- ✅ User-scoped data access (patients see only their data)
- ✅ Role-based access (physicians require consent)
- ✅ Soft consent revocation (audit trail preserved)
- ✅ Correlation IDs for audit trail

### Pending
- ⚠️ Consent enforcement middleware (not yet active)
- ⚠️ Data masking for sensitive fields
- ⚠️ Audit logging of all data access
- ⚠️ Encryption at rest for PII
- ⚠️ GDPR/Data protection compliance features

## ABDM Integration Status

### Implemented
- ✅ ABHA number and address storage
- ✅ Consent data model (ABDM-compatible)

### Pending
- ⚠️ ABHA ID verification via ABDM gateway
- ⚠️ M3 consent flow implementation
- ⚠️ Health information request/response
- ⚠️ Consent artifact digital signatures
- ⚠️ HIU/HIP role implementation

## Known Limitations

1. **ABHA Linking is Stub:** No actual verification with ABDM
2. **No Consent Enforcement:** Consents stored but not enforced
3. **No Patient Identifiers Table:** Cross-hospital IDs not implemented
4. **No Patient Search:** No search by demographics
5. **No Data Export:** No patient data export feature

## Future Enhancements

- [ ] Complete ABHA verification workflow
- [ ] Implement consent enforcement middleware
- [ ] Patient identifier management (MRN, national ID)
- [ ] Patient search by demographics
- [ ] Data export (PDF, JSON)
- [ ] Health record timeline view
- [ ] Family member linking
- [ ] Caregiver access management
- [ ] Consent templates
- [ ] Bulk consent operations

## Troubleshooting

### Issue: "Patient profile not found"
**Cause:** Profile not created for user  
**Fix:** Call POST `/api/v1/patients/profile` to create profile

### Issue: "Forbidden" when accessing another patient
**Cause:** Insufficient permissions or missing consent  
**Fix:** Ensure physician role and valid consent exists

### Issue: ABHA linking fails
**Cause:** Stub implementation, no actual verification  
**Fix:** Wait for ABDM service integration

---

**Service Version:** 0.1.0  
**Last Updated:** 2026-11-01  
**Maintainer:** CCIP Development Team
