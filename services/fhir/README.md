# FHIR Service

**Service Port:** 8004  
**Schema:** `fhir_schema`  
**Purpose:** FHIR R4 bundle ingestion, resource storage, validation, and retrieval with dual storage (PostgreSQL JSONB + MinIO object storage).

## Table of Contents

- [Purpose](#purpose)
- [Architecture](#architecture)
- [API Endpoints](#api-endpoints)
- [Environment Variables](#environment-variables)
- [Running Locally](#running-locally)
- [Testing](#testing)
- [Integration](#integration)
- [Security](#security)
- [Known Limitations](#known-limitations)

---

## Purpose

The FHIR Service provides a standardized way to ingest, store, and retrieve healthcare data in **FHIR R4 format**. It serves as the primary ingestion point for clinical data from external systems (EHRs, HIEs, ABDM bridges) and enables downstream services (Clinical Service, GraphRAG) to access structured health information.

### Key Features

- **FHIR R4 Bundle & Multi-Format Ingestion:** Validate and ingest FHIR bundles plus PDF, image, HL7 v2, CDA/FHIR XML, CSV, DOCX, TXT, and DICOM
- **3-Tier OCR / VLM Pipeline (`ocr_pipeline.py`):**
  - **Tier 1 (`pymupdf` / `pypdf`):** Native text extraction (`< 30 chars/page` or image escalates to Tier 2)
  - **Tier 2 (`rapidocr-onnxruntime` + `pypdfium2`):** CPU OCR on scans/phone photos (`avg_confidence < 0.70`, garbled text, or handwritten prescription escalates to Tier 3)
  - **Tier 3 (VLM behind `ccip_shared.llm_policy`):** Sends only failed/handwritten page image(s) to Ollama/vLLM (`qwen2.5vl:7b`) or Gemini (if permitted), strictly validated via Pydantic `StructuredPrescriptionExtraction`
- **`sourceTrust` & Quarantine Review Queue:** Low-confidence/handwritten patient uploads enter `review_state="unverified_draft"` and are excluded from automated KG/Clinical certainty until confirmed via the side-by-side clinician review queue
- **PM-JAY / TPA Pre-Authorization Assembler:** ICD-10 evidence checklists (`I21`, `H25`, `N18`, `S72`) + audit-stamped SHA-256 provenance manifests
- **Stigma-Safe Consent Pre-Filtering:** Filters `list_resources_by_patient` using `ConsentScope` (`excluded_categories`, `hi_types`, date bounds)
- **Dual Storage Architecture:** PostgreSQL JSONB (`fhir_schema`, Alembic `001` + `002`) + MinIO object storage

### Supported FHIR Resources

- **Patient:** Demographics and identifiers
- **Encounter:** Care episodes
- **Condition:** Diagnoses and problems
- **Observation:** Vitals, labs, clinical measurements
- **MedicationStatement:** Medication usage
- **Procedure:** Surgical and diagnostic procedures
- **DiagnosticReport:** Lab reports and imaging results
- **DocumentReference:** Clinical documents and attachments

---

## Architecture

### Data Flow

```
External System (EHR/HIE/ABDM)
    ↓
POST /api/v1/fhir/bundles (FHIR Bundle JSON)
    ↓
FHIR Parser (fhir.resources validation)
    ↓
┌─────────────────────────┬──────────────────────────┐
│ PostgreSQL JSONB        │ MinIO Object Storage     │
│ - fhir_bundles table    │ - Original bundles       │
│ - fhir_resources table  │ - Audit trail            │
│ - Indexed for queries   │ - Compliance retention   │
└─────────────────────────┴──────────────────────────┘
    ↓
Downstream Services (Clinical, GraphRAG, ABDM Gateway)
```

### Database Schema

#### `fhir_schema.fhir_bundles`
Stores metadata about ingested FHIR bundles.

| Column            | Type          | Description                                  |
|-------------------|---------------|----------------------------------------------|
| `id`              | UUID          | Primary key                                  |
| `tenant_id`       | UUID          | Multi-tenancy isolation                      |
| `bundle_type`     | VARCHAR(50)   | transaction, batch, document, message        |
| `bundle_id`       | VARCHAR(100)  | Original FHIR bundle.id                      |
| `timestamp`       | TIMESTAMPTZ   | Bundle timestamp                             |
| `patient_id`      | UUID          | Link to patient service (nullable)           |
| `organization_id` | UUID          | Link to organization service (nullable)      |
| `resource_count`  | INTEGER       | Number of resources in bundle                |
| `minio_path`      | VARCHAR(500)  | S3 path to original bundle                   |
| `status`          | VARCHAR(20)   | ingested, processed, failed                  |
| `metadata`        | JSONB         | Additional metadata                          |
| `created_at`      | TIMESTAMPTZ   | Ingestion timestamp                          |
| `updated_at`      | TIMESTAMPTZ   | Last update                                  |

**Indexes:**
- `idx_bundle_tenant` (tenant_id)
- `idx_bundle_type` (bundle_type)
- `idx_bundle_patient` (patient_id)
- `idx_bundle_org` (organization_id)
- `idx_bundle_status` (status)
- `idx_bundle_created` (created_at)

#### `fhir_schema.fhir_resources`
Stores individual FHIR resources extracted from bundles.

| Column            | Type          | Description                                  |
|-------------------|---------------|----------------------------------------------|
| `id`              | UUID          | Primary key                                  |
| `tenant_id`       | UUID          | Multi-tenancy isolation                      |
| `bundle_id`       | UUID          | Foreign key to fhir_bundles                  |
| `resource_type`   | VARCHAR(50)   | Patient, Observation, Condition, etc.        |
| `resource_id`     | VARCHAR(100)  | Original FHIR resource.id                    |
| `patient_id`      | UUID          | Link to patient service (nullable)           |
| `organization_id` | UUID          | Link to organization service (nullable)      |
| `encounter_id`    | VARCHAR(100)  | FHIR Encounter reference                     |
| `recorded_date`   | TIMESTAMPTZ   | Clinical date (effectiveDateTime, etc.)      |
| `resource_data`   | JSONB         | Full FHIR resource JSON                      |
| `status`          | VARCHAR(20)   | active, inactive, entered-in-error           |
| `metadata`        | JSONB         | Additional metadata                          |
| `created_at`      | TIMESTAMPTZ   | Storage timestamp                            |
| `updated_at`      | TIMESTAMPTZ   | Last update                                  |

**Indexes:**
- `idx_resource_tenant` (tenant_id)
- `idx_resource_bundle` (bundle_id)
- `idx_resource_type` (resource_type)
- `idx_resource_patient` (patient_id)
- `idx_resource_org` (organization_id)
- `idx_resource_encounter` (encounter_id)
- `idx_resource_date` (recorded_date)
- `idx_resource_data_gin` (resource_data jsonb_path_ops) — GIN index for full-text search

### Components

#### `fhir_parser.py`
- **Validation:** Uses `fhir.resources.bundle.Bundle.parse_obj()` to validate FHIR R4 bundles
- **Metadata Extraction:** Extract bundle type, ID, timestamp, resource count
- **Reference Extraction:** Parse patient/organization references from resources

#### `minio_client.py`
- **S3-compatible client** for MinIO object storage
- Stores original FHIR bundles as JSON files
- Path format: `{tenant_id}/{year}/{month}/{bundle_id}.json`

#### `service.py`
- **Business Logic Layer:** `FHIRService` class
- **Methods:**
  - `ingest_bundle()`: Validate → Store to MinIO → Save to PostgreSQL → Extract resources
  - `store_resource()`: Save individual FHIR resource
  - `list_bundles()`: Query with filters (patient, org, date range)
  - `list_resources()`: Query by resource type
  - `get_patient_resources()`: All resources for a patient
  - `validate_bundle()`: Pre-ingestion validation
  - `get_statistics()`: Aggregate metrics

#### `router.py`
- **FastAPI Endpoints:** 9 REST API routes
- **Role-based access:** `require_role(UserRole.PHYSICIAN, UserRole.ADMIN)`
- **Input validation:** Pydantic schemas

---

## API Endpoints

All endpoints require JWT authentication. Base path: `/api/v1/fhir`

### 1. Ingest FHIR Bundle

**POST** `/bundles`

Ingest and store a FHIR bundle.

**Request Body:**
```json
{
  "bundle": {
    "resourceType": "Bundle",
    "type": "transaction",
    "entry": [
      {
        "resource": {
          "resourceType": "Patient",
          "id": "patient-001",
          "name": [{"family": "Kumar", "given": ["Raj"]}],
          "gender": "male",
          "birthDate": "1990-05-15"
        }
      }
    ]
  },
  "patient_id": "550e8400-e29b-41d4-a716-446655440000",  // optional
  "organization_id": "660e8400-e29b-41d4-a716-446655440001"  // optional
}
```

**Response (200):**
```json
{
  "success": true,
  "data": {
    "id": "770e8400-e29b-41d4-a716-446655440002",
    "tenant_id": "880e8400-e29b-41d4-a716-446655440003",
    "bundle_id": "bundle-001",
    "bundle_type": "transaction",
    "resource_count": 1,
    "patient_id": "550e8400-e29b-41d4-a716-446655440000",
    "organization_id": "660e8400-e29b-41d4-a716-446655440001",
    "minio_path": "880e8400.../2026/11/bundle-001.json",
    "status": "ingested",
    "created_at": "2026-11-01T10:00:00Z"
  }
}
```

**cURL:**
```bash
curl -X POST http://localhost:8004/api/v1/fhir/bundles \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d @bundle.json
```

**Python:**
```python
import httpx

bundle = {
    "resourceType": "Bundle",
    "type": "transaction",
    "entry": [...]
}

resp = httpx.post(
    "http://localhost:8004/api/v1/fhir/bundles",
    json={"bundle": bundle, "patient_id": "550e8400-..."},
    headers={"Authorization": f"Bearer {token}"}
)
print(resp.json())
```

---

### 2. List Bundles

**GET** `/bundles`

List ingested FHIR bundles with optional filters.

**Query Parameters:**
- `patient_id` (UUID, optional): Filter by patient
- `organization_id` (UUID, optional): Filter by organization
- `bundle_type` (string, optional): Filter by type (transaction, batch, etc.)
- `limit` (int, default 50): Pagination limit
- `offset` (int, default 0): Pagination offset

**Response (200):**
```json
{
  "success": true,
  "data": {
    "bundles": [
      {
        "id": "770e8400-e29b-41d4-a716-446655440002",
        "bundle_id": "bundle-001",
        "bundle_type": "transaction",
        "resource_count": 5,
        "patient_id": "550e8400-e29b-41d4-a716-446655440000",
        "created_at": "2026-11-01T10:00:00Z"
      }
    ],
    "total": 1,
    "limit": 50,
    "offset": 0
  }
}
```

**cURL:**
```bash
curl "http://localhost:8004/api/v1/fhir/bundles?patient_id=550e8400-...&limit=10" \
  -H "Authorization: Bearer $TOKEN"
```

---

### 3. Get Bundle by ID

**GET** `/bundles/{bundle_id}`

Retrieve a specific FHIR bundle by ID.

**Response (200):**
```json
{
  "success": true,
  "data": {
    "id": "770e8400-e29b-41d4-a716-446655440002",
    "bundle_id": "bundle-001",
    "bundle_type": "transaction",
    "resource_count": 5,
    "minio_path": "880e8400.../2026/11/bundle-001.json",
    "status": "ingested",
    "metadata": {},
    "created_at": "2026-11-01T10:00:00Z"
  }
}
```

---

### 4. List Resources by Type

**GET** `/resources/{resource_type}`

List FHIR resources by type (e.g., Observation, Condition).

**Path Parameters:**
- `resource_type` (string): Patient, Observation, Condition, etc.

**Query Parameters:**
- `patient_id` (UUID, optional): Filter by patient
- `organization_id` (UUID, optional): Filter by organization
- `limit` (int, default 50)
- `offset` (int, default 0)

**Response (200):**
```json
{
  "success": true,
  "data": {
    "resources": [
      {
        "id": "990e8400-e29b-41d4-a716-446655440004",
        "resource_type": "Observation",
        "resource_id": "obs-001",
        "patient_id": "550e8400-e29b-41d4-a716-446655440000",
        "recorded_date": "2026-10-15T14:30:00Z",
        "resource_data": { ... },
        "created_at": "2026-11-01T10:00:00Z"
      }
    ],
    "total": 1,
    "limit": 50,
    "offset": 0
  }
}
```

**cURL:**
```bash
curl "http://localhost:8004/api/v1/fhir/resources/Observation?patient_id=550e8400-..." \
  -H "Authorization: Bearer $TOKEN"
```

---

### 5. Get Patient Resources

**GET** `/patients/{patient_id}/resources`

Retrieve all FHIR resources for a specific patient.

**Query Parameters:**
- `resource_type` (string, optional): Filter by type
- `limit` (int, default 50)
- `offset` (int, default 0)

**Response (200):**
```json
{
  "success": true,
  "data": {
    "resources": [
      { "resource_type": "Patient", ... },
      { "resource_type": "Observation", ... },
      { "resource_type": "Condition", ... }
    ],
    "total": 3,
    "limit": 50,
    "offset": 0
  }
}
```

**cURL:**
```bash
curl "http://localhost:8004/api/v1/fhir/patients/550e8400-.../resources?resource_type=Observation" \
  -H "Authorization: Bearer $TOKEN"
```

---

### 6. Get Resource by ID

**GET** `/resources/{resource_id}`

Retrieve a specific FHIR resource by ID.

**Response (200):**
```json
{
  "success": true,
  "data": {
    "id": "990e8400-e29b-41d4-a716-446655440004",
    "resource_type": "Observation",
    "resource_data": {
      "resourceType": "Observation",
      "id": "obs-001",
      "status": "final",
      "code": { ... },
      "valueQuantity": { ... }
    },
    "created_at": "2026-11-01T10:00:00Z"
  }
}
```

---

### 7. Validate FHIR Bundle

**POST** `/validate`

Validate a FHIR bundle without ingesting it.

**Request Body:**
```json
{
  "bundle": {
    "resourceType": "Bundle",
    "type": "transaction",
    "entry": [...]
  }
}
```

**Response (200):**
```json
{
  "success": true,
  "data": {
    "is_valid": true,
    "resource_count": 5,
    "errors": []
  }
}
```

**If invalid:**
```json
{
  "success": true,
  "data": {
    "is_valid": false,
    "resource_count": 0,
    "errors": [
      "1 validation error for Bundle: resourceType -> unexpected value; permitted: 'Bundle'"
    ]
  }
}
```

**cURL:**
```bash
curl -X POST http://localhost:8004/api/v1/fhir/validate \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d @bundle.json
```

---

### 8. Get Statistics

**GET** `/statistics`

Get aggregate statistics on ingested FHIR data.

**Response (200):**
```json
{
  "success": true,
  "data": {
    "total_bundles": 42,
    "total_resources": 315,
    "resource_types": {
      "Patient": 42,
      "Observation": 120,
      "Condition": 58,
      "MedicationStatement": 45,
      "Procedure": 30,
      "DiagnosticReport": 20
    },
    "bundles_by_type": {
      "transaction": 35,
      "batch": 5,
      "document": 2
    },
    "oldest_bundle": "2026-01-15T08:00:00Z",
    "newest_bundle": "2026-11-01T10:00:00Z"
  }
}
```

**cURL:**
```bash
curl http://localhost:8004/api/v1/fhir/statistics \
  -H "Authorization: Bearer $TOKEN"
```

---

### 9. Prescription Review Queue & PM-JAY Pre-Authorization Endpoints

- **POST** `/documents/upload` — Multi-format ingestion through the 3-tier OCR/VLM pipeline with automatic `unverified_draft` quarantine for handwritten/low-confidence prescriptions
- **GET** `/documents/review-queue` — List quarantined `unverified_draft` prescriptions/documents
- **GET** `/documents/{bundle_id}/attachment` — Stream original MinIO attachment bytes for side-by-side preview
- **POST** `/documents/{bundle_id}/review` — Confirm or correct extracted medications and promote `review_state` to `verified` (preserving `sourceTrust`)
- **POST** `/preauth/check` — Evaluate PM-JAY / TPA package readiness (`hospital_verified` vs `patient_self_uploaded` vs `missing`)
- **POST** `/preauth/export` — Export audit-stamped dossier manifest with SHA-256 hashes

*Schema note:* Alembic migration `002_ocr_tiers_and_quarantine.py` adds `source_trust`, `review_state`, `extraction_tier`, `extraction_confidence`, `sensitivity_category`, and `clinical_recorded_at` to `fhir_schema.fhir_resources`.

---

### 10. Health Check

**GET** `/health`

Service health and readiness check.

**Response (200):**
```json
{
  "status": "ok",
  "service": "fhir-service",
  "version": "1.0.0",
  "timestamp": "2026-11-01T10:00:00Z"
}
```

---

## Environment Variables

Configuration via `.env` file or environment variables:

| Variable                | Required | Default              | Description                          |
|-------------------------|----------|----------------------|--------------------------------------|
| `SERVICE_NAME`          | Yes      | fhir-service         | Service identifier                   |
| `POSTGRES_USER`         | Yes      | ccip_admin           | PostgreSQL username                  |
| `POSTGRES_PASSWORD`     | Yes      | -                    | PostgreSQL password                  |
| `POSTGRES_HOST`         | Yes      | localhost            | PostgreSQL host                      |
| `POSTGRES_PORT`         | Yes      | 5432                 | PostgreSQL port                      |
| `POSTGRES_DB`           | Yes      | ccip                 | Database name                        |
| `MINIO_ENDPOINT`        | Yes      | minio:9000           | MinIO server endpoint                |
| `MINIO_ACCESS_KEY`      | Yes      | -                    | MinIO access key                     |
| `MINIO_SECRET_KEY`      | Yes      | -                    | MinIO secret key                     |
| `MINIO_BUCKET_NAME`     | Yes      | ccip-fhir-documents  | S3 bucket for FHIR bundles           |
| `MINIO_SECURE`          | No       | false                | Use HTTPS for MinIO                  |
| `JWT_SECRET`            | Yes      | -                    | JWT signing secret                   |
| `JWT_ALGORITHM`         | No       | HS256                | JWT algorithm                        |
| `LOG_LEVEL`             | No       | INFO                 | Logging level                        |

**Example `.env`:**
```bash
SERVICE_NAME=fhir-service
POSTGRES_USER=ccip_admin
POSTGRES_PASSWORD=secure_password
POSTGRES_HOST=localhost
POSTGRES_PORT=5432
POSTGRES_DB=ccip

MINIO_ENDPOINT=minio:9000
MINIO_ACCESS_KEY=minioadmin
MINIO_SECRET_KEY=minioadmin
MINIO_BUCKET_NAME=ccip-fhir-documents
MINIO_SECURE=false

JWT_SECRET=your-secret-key-change-in-production
JWT_ALGORITHM=HS256
LOG_LEVEL=INFO
```

---

## Running Locally

### Prerequisites

- Python 3.11+
- PostgreSQL 15+ (with `fhir_schema` created)
- MinIO server (or AWS S3-compatible storage)
- Shared library (`ccip_shared`) installed

### Setup

1. **Install Dependencies:**
   ```bash
   cd services/fhir
   pip install -r requirements.txt
   pip install /path/to/shared/
   ```

2. **Configure Environment:**
   ```bash
   cp ../../.env.example .env
   # Edit .env with your configuration
   ```

3. **Run Database Migrations:**
   ```bash
   alembic upgrade head
   ```

4. **Start MinIO (Docker):**
   ```bash
   docker run -d -p 9000:9000 -p 9001:9001 \
     --name minio \
     -e MINIO_ROOT_USER=minioadmin \
     -e MINIO_ROOT_PASSWORD=minioadmin \
     minio/minio server /data --console-address ":9001"
   ```

5. **Start the Service:**
   ```bash
   uvicorn app.main:app --host 0.0.0.0 --port 8004 --reload
   ```

6. **Verify:**
   ```bash
   curl http://localhost:8004/health
   ```

---

## Testing

### Run Unit Tests

```bash
cd services/fhir
pytest tests/ -v
```

### Run with Coverage

```bash
pytest tests/ --cov=app --cov-report=html
```

### Test Coverage

- ✅ Bundle ingestion (valid/invalid)
- ✅ Resource extraction
- ✅ Validation endpoint
- ✅ Query endpoints (list bundles, resources)
- ✅ Patient resource retrieval
- ✅ Statistics endpoint
- ✅ Schema validation
- ✅ FHIR parser unit tests

### Sample Test Data

Located in `tests/fixtures/`:
- `sample_bundle.json`: Valid FHIR R4 transaction bundle
- `invalid_bundle.json`: Malformed bundle for validation tests

---

## Integration

### With Patient Service

FHIR Service links resources to patients via `patient_id`:

```python
# Ingest bundle with patient link
resp = httpx.post(
    "http://fhir-service:8004/api/v1/fhir/bundles",
    json={
        "bundle": fhir_bundle,
        "patient_id": "550e8400-..."  # From Patient Service
    }
)
```

### With Organization Service

Link FHIR data to organizations:

```python
resp = httpx.post(
    "http://fhir-service:8004/api/v1/fhir/bundles",
    json={
        "bundle": fhir_bundle,
        "organization_id": "660e8400-..."  # From Organization Service
    }
)
```

### With Clinical Service

Clinical Service queries FHIR Service for entity resolution:

```python
# Get all conditions for a patient
conditions = httpx.get(
    f"http://fhir-service:8004/api/v1/fhir/patients/{patient_id}/resources",
    params={"resource_type": "Condition"}
).json()["data"]["resources"]
```

### With ABDM Gateway

ABDM Gateway pushes health information via FHIR bundles:

```python
# ABDM HIU receives health data
health_info = abdm_gateway.fetch_health_records(consent_id)

# Forward to FHIR Service
resp = httpx.post(
    "http://fhir-service:8004/api/v1/fhir/bundles",
    json={
        "bundle": health_info["fhir_bundle"],
        "patient_id": patient_id,
        "organization_id": hip_id
    }
)
```

### Event-Driven Architecture

FHIR Service publishes events on ingestion:

```python
# After successful bundle ingestion
event_bus.publish("fhir.bundle.ingested", {
    "bundle_id": bundle.id,
    "patient_id": bundle.patient_id,
    "resource_types": ["Patient", "Observation", "Condition"]
})
```

Consumers:
- **Clinical Service:** Triggers entity resolution
- **GraphRAG Service:** Starts knowledge graph update
- **Audit Service:** Logs data ingestion

---

## Security

### Authentication & Authorization

- **JWT Required:** All endpoints require valid JWT tokens
- **Role-Based Access:**
  - `PHYSICIAN` role: Can ingest, query, and validate
  - `ADMIN` role: Full access + statistics
  - `PATIENT` role: Limited to own data (future)

### Data Privacy

- **Multi-Tenancy:** All queries filtered by `tenant_id`
- **Patient Consent:** Integration with Patient Service consent management
- **Audit Trail:** All ingestion events logged to Audit Service

### MinIO Security

- **Access Control:** Pre-signed URLs with expiration
- **Encryption:** Optional at-rest encryption
- **Bucket Policies:** Restrict access to FHIR Service credentials

### Validation

- **Pre-Ingestion:** All bundles validated against FHIR R4 specification
- **Schema Enforcement:** Pydantic models for request/response validation
- **Input Sanitization:** UUIDs validated, JSONB escaped

---

## Known Limitations

### Current Version (v1.0.0)

1. **MinIO Required:** Service fails to start if MinIO is unavailable. Future: graceful degradation with PostgreSQL-only mode.

2. **Bundle Size Limit:** Max 100 resources per bundle. Large bundles (> 10MB) may timeout.

3. **No Update/Delete:** Resources are immutable after ingestion. Future: FHIR PATCH/DELETE operations.

4. **Limited Search:** Basic filters only (patient, org, type). No FHIR Search specification support.

5. **No Versioning:** Resource updates create new records, no history tracking. Future: FHIR versioning support.

6. **Synchronous Processing:** Bundle ingestion is synchronous. Future: async job queue for large bundles.

7. **No Subscription:** No FHIR Subscription support for real-time notifications. Future: WebSocket/SSE subscriptions.

### Performance

- **Throughput:** ~100 bundles/sec with 10 resources each (PostgreSQL + MinIO on same host)
- **Latency:** p50: 50ms, p95: 200ms, p99: 500ms (ingestion)
- **Storage:** 1 million resources ≈ 50GB PostgreSQL + 10GB MinIO

### Roadmap

- [ ] FHIR Search specification support
- [ ] Async job queue for large bundle ingestion
- [ ] Resource update/delete operations
- [ ] FHIR Subscription for real-time notifications
- [ ] Advanced querying (date ranges, complex filters)
- [ ] Bundle transformation (R3 → R4 conversion)
- [ ] Performance optimization (bulk insert, parallel processing)

---

## Support

For issues or questions:
- **Project:** Clinical Context Intelligence Platform (CCIP)
- **Service:** FHIR Service
- **Contact:** dev@ccip.example.com
- **Documentation:** [ARCHITECTURE.md](../../ARCHITECTURE.md), [API_DOCUMENTATION.md](../../API_DOCUMENTATION.md)
