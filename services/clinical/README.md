# Clinical Service

**Service Port:** 8005  
**Schema:** `clinical_schema`  
**Purpose:** Entity resolution, duplicate detection, conflict management, and clinical data quality enhancement across multiple healthcare sources.

## Table of Contents

- [Purpose](#purpose)
- [Architecture](#architecture)
- [API Endpoints](#api-endpoints)
- [Fuzzy Matching](#fuzzy-matching)
- [Environment Variables](#environment-variables)
- [Running Locally](#running-locally)
- [Testing](#testing)
- [Integration](#integration)
- [Known Limitations](#known-limitations)

---

## Purpose

The Clinical Service resolves and deduplicates clinical entities across multiple healthcare organizations. It addresses the challenge of **fragmented health records** where a single patient's data exists across multiple systems with variations in formatting, coding, and terminology.

### Key Features

- **Entity Resolution:** Match and link clinical entities (`condition`, `medication`, `procedure`, `observation`) across organizations with `sourceTrust`, `review_state`, and `sensitivity_category` tagging
- **Indian FDC & AYUSH Safety Engine:** Many-to-many Fixed-Dose Combination ingredient decomposition (`Telma-H`, `Glycomet-GP`, `Ecosprin-AV`, `Pan-D`, `Augmentin`, `Combiflam`, `Metolar-H`) + AYUSH–Allopathy interaction rules with explicit uncertainty/references
- **Cross-Lab Unit Normalization & Velocity Alerts:** Canonical LOINC unit conversion (`mmol/L`, `umol/L`, `g/L` → `mg/dL`, `g/dL`), `hospital_verified` same-sample deduplication, 2021 CKD-EPI eGFR, and acute Creatinine/Hemoglobin/Glucose velocity alerts
- **Open-Loop Follow-Up Closure:** Extract advised investigations from `ServiceRequest`/`CarePlan`/notes, auto-close on matching incoming `Observation`/`DiagnosticReport`, and dispatch overdue nudges via `notification-service`
- **Fuzzy Matching & Conflict/Duplicate Detection:** Multi-algorithm matching, duplicate detection, and conflict flagging across sources
- **Consent Filtering:** Enforces `authorize_patient_access` and `ConsentScope` stigma/date exclusions before returning entities

### Supported Entity Types

- **Conditions:** Diagnoses, problems, chronic diseases
- **Medications:** Prescriptions, medication statements
- **Procedures:** Surgical and diagnostic procedures
- **Observations:** Lab results, vitals, clinical measurements

---

## Architecture

### Data Flow

```
FHIR Service (Source Data)
    ↓
Clinical Service (Entity Resolution)
    ↓
┌────────────────────────────────────────────────┐
│ 1. Fetch FHIR resources for patient            │
│ 2. Extract entities (conditions, meds, etc.)   │
│ 3. Fuzzy match against existing entities       │
│ 4. Link or create resolved entities            │
│ 5. Detect duplicates (similarity > 90%)        │
│ 6. Detect conflicts (contradictory data)       │
│ 7. Identify missing data gaps                  │
└────────────────────────────────────────────────┘
    ↓
Knowledge Graph Service (Temporal relationships)
```

### Database Schema

#### `clinical_schema.resolved_entities`
Master entities after cross-hospital resolution.

| Column              | Type          | Description                                  |
|---------------------|---------------|----------------------------------------------|
| `id`                | UUID          | Primary key                                  |
| `tenant_id`         | UUID          | Multi-tenancy isolation                      |
| `patient_id`        | UUID          | Link to patient service                      |
| `entity_type`       | VARCHAR(50)   | condition, medication, procedure, observation |
| `standard_code`     | VARCHAR(100)  | ICD-10, SNOMED, LOINC, RxNorm code          |
| `standard_system`   | VARCHAR(100)  | Coding system URI                            |
| `display_name`      | VARCHAR(500)  | Human-readable entity name                   |
| `normalized_data`   | JSONB         | Standardized representation                  |
| `confidence_score`  | FLOAT         | 0.0 (uncertain) to 1.0 (certain)            |
| `source_count`      | INTEGER       | Number of source entities merged             |
| `has_conflicts`     | BOOLEAN       | Contains conflicting data?                   |
| `has_missing_data`  | BOOLEAN       | Has identified gaps?                         |
| `status`            | VARCHAR(50)   | active, inactive, resolved, error            |

**Indexes:** tenant_id, patient_id, entity_type, standard_code, status

#### `clinical_schema.entity_links`
Links source FHIR resources to resolved entities.

| Column                      | Type        | Description                          |
|-----------------------------|-------------|--------------------------------------|
| `id`                        | UUID        | Primary key                          |
| `resolved_entity_id`        | UUID        | FK to resolved_entities              |
| `source_resource_id`        | UUID        | FK to fhir_schema.fhir_resources     |
| `source_organization_id`    | UUID        | Source hospital                      |
| `confidence_score`          | FLOAT       | Match confidence                     |
| `match_method`              | VARCHAR(50) | exact, fuzzy, ml_model               |
| `match_reason`              | TEXT        | Why this link was created            |
| `is_primary`                | BOOLEAN     | Authoritative source?                |

**Constraint:** UNIQUE(resolved_entity_id, source_resource_id)

#### `clinical_schema.duplicates`
Detected duplicate records.

| Column              | Type        | Description                          |
|---------------------|-------------|--------------------------------------|
| `resource_1_id`     | UUID        | First resource                       |
| `resource_2_id`     | UUID        | Second resource                      |
| `similarity_score`  | FLOAT       | 0.0 to 1.0                          |
| `similarity_method` | VARCHAR(50) | fuzzy_matching, ml_model             |
| `matching_fields`   | ARRAY       | Fields that matched                  |
| `differing_fields`  | ARRAY       | Fields that differ                   |
| `status`            | VARCHAR(50) | pending, confirmed, rejected, merged |

#### `clinical_schema.conflicts`
Conflicting clinical data across sources.

| Column               | Type        | Description                          |
|----------------------|-------------|--------------------------------------|
| `conflict_type`      | VARCHAR(50) | date, value, code, status, dosage    |
| `field_name`         | VARCHAR(100)| Which field has conflict?            |
| `conflicting_values` | JSONB       | Array of conflicting values          |
| `severity`           | VARCHAR(50) | low, medium, high, critical          |
| `clinical_impact`    | VARCHAR(50) | minimal, moderate, significant       |
| `status`             | VARCHAR(50) | open, investigating, resolved        |

#### `clinical_schema.missing_data_alerts`
Identified gaps in clinical records.

| Column           | Type        | Description                          |
|------------------|-------------|--------------------------------------|
| `data_type`      | VARCHAR(50) | lab_result, medication, vital_sign   |
| `priority`       | VARCHAR(50) | low, medium, high, critical          |
| `clinical_impact`| TEXT        | How does this gap affect care?       |
| `status`         | VARCHAR(50) | open, investigating, found           |

---

## API Endpoints

All endpoints require JWT authentication. Base path: `/api/v1/clinical`

### 1. Resolve Entities

**POST** `/entities/resolve`

Resolve entities for a patient across all source systems.

**Request Body:**
```json
{
  "patient_id": "550e8400-e29b-41d4-a716-446655440000",
  "entity_types": ["condition", "medication"],  // optional
  "reprocess": false  // force reprocessing
}
```

**Response (200):**
```json
{
  "success": true,
  "data": {
    "patient_id": "550e8400-e29b-41d4-a716-446655440000",
    "entities_processed": 45,
    "entities_resolved": 38,
    "entities_linked": 42,
    "duplicates_detected": 3,
    "conflicts_detected": 2,
    "missing_data_alerts": 1,
    "processing_time_seconds": 2.5
  }
}
```

**cURL:**
```bash
curl -X POST http://localhost:8005/api/v1/clinical/entities/resolve \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"patient_id":"550e8400-..."}'
```

---

### 2. List Resolved Entities

**GET** `/entities`

List resolved entities for a patient.

**Query Parameters:**
- `patient_id` (UUID, required)
- `entity_type` (string, optional): Filter by type
- `limit` (int, default 50)
- `offset` (int, default 0)

**Response (200):**
```json
{
  "success": true,
  "data": [
    {
      "id": "770e8400-e29b-41d4-a716-446655440002",
      "patient_id": "550e8400-e29b-41d4-a716-446655440000",
      "entity_type": "condition",
      "standard_code": "E11.9",
      "standard_system": "http://hl7.org/fhir/sid/icd-10",
      "display_name": "Type 2 diabetes mellitus without complications",
      "confidence_score": 0.95,
      "source_count": 3,
      "has_conflicts": false,
      "status": "active",
      "created_at": "2026-10-15T10:00:00Z"
    }
  ]
}
```

---

### 3. Get Resolved Entity Details

**GET** `/entities/{entity_id}`

Get a specific resolved entity with all source links.

**Response (200):**
```json
{
  "success": true,
  "data": {
    "id": "770e8400-...",
    "display_name": "Type 2 diabetes mellitus",
    "confidence_score": 0.95,
    "source_count": 3,
    "entity_links": [
      {
        "source_resource_id": "880e8400-...",
        "source_organization_id": "990e8400-...",
        "source_organization_name": "City Hospital",
        "confidence_score": 0.98,
        "match_method": "code_based",
        "is_primary": true
      },
      {
        "source_resource_id": "aa0e8400-...",
        "source_organization_id": "bb0e8400-...",
        "source_organization_name": "Regional Clinic",
        "confidence_score": 0.92,
        "match_method": "fuzzy_token"
      }
    ]
  }
}
```

---

### 4. List Duplicates

**GET** `/duplicates`

List detected duplicates for a patient.

**Query Parameters:**
- `patient_id` (UUID, required)
- `status` (string, optional): pending, confirmed, rejected, merged
- `limit` (int, default 50)
- `offset` (int, default 0)

**Response (200):**
```json
{
  "success": true,
  "data": {
    "duplicates": [
      {
        "id": "cc0e8400-...",
        "resource_1_id": "dd0e8400-...",
        "resource_2_id": "ee0e8400-...",
        "resource_type": "Condition",
        "is_cross_hospital": true,
        "similarity_score": 0.94,
        "similarity_method": "fuzzy_token",
        "matching_fields": ["display_name", "code"],
        "differing_fields": ["onset_date"],
        "status": "pending",
        "detected_at": "2026-11-01T14:30:00Z"
      }
    ],
    "total": 1,
    "limit": 50,
    "offset": 0
  }
}
```

---

### 5. Resolve Duplicate

**POST** `/duplicates/{duplicate_id}/resolve`

Resolve a detected duplicate.

**Request Body:**
```json
{
  "resolution_action": "merge",  // or "keep_both", "delete_one"
  "keep_resource_id": "dd0e8400-...",  // optional: for delete_one
  "resolution_notes": "Confirmed duplicate, merging records"
}
```

---

### 6. List Conflicts

**GET** `/conflicts`

List detected conflicts for a patient.

**Query Parameters:**
- `patient_id` (UUID, required)
- `status` (string, optional): open, investigating, resolved, dismissed
- `limit` (int, default 50)
- `offset` (int, default 0)

**Response (200):**
```json
{
  "success": true,
  "data": {
    "conflicts": [
      {
        "id": "ff0e8400-...",
        "conflict_type": "date",
        "field_name": "onset_date",
        "conflicting_values": {
          "hospital_a": "2020-01-15",
          "hospital_b": "2020-03-20"
        },
        "severity": "medium",
        "clinical_impact": "moderate",
        "description": "Different onset dates for diabetes diagnosis",
        "recommendation": "Review medical records to confirm",
        "status": "open",
        "requires_human_review": true
      }
    ],
    "total": 1
  }
}
```

---

### 7. Resolve Conflict

**POST** `/conflicts/{conflict_id}/resolve`

Resolve a detected conflict.

**Request Body:**
```json
{
  "resolved_value": {"accepted_date": "2020-01-15"},
  "resolution_notes": "Confirmed with original medical records"
}
```

---

### 8. List Missing Data Alerts

**GET** `/missing-data`

List missing data alerts for a patient.

---

### 9. Resolve Missing Data Alert

**POST** `/missing-data/{alert_id}/resolve`

Resolve a missing data alert.

---

### 10. Get Clinical Summary

**POST** `/summary`

Get comprehensive clinical summary for a patient.

**Request Body:**
```json
{
  "patient_id": "550e8400-...",
  "include_conflicts": true,
  "include_missing_data": true,
  "include_duplicates": false
}
```

**Response (200):**
```json
{
  "success": true,
  "data": {
    "patient_id": "550e8400-...",
    "summary_generated_at": "2026-11-02T10:00:00Z",
    "total_entities": 42,
    "entities_by_type": [
      {
        "entity_type": "condition",
        "count": 12,
        "active_count": 10,
        "with_conflicts": 2,
        "average_confidence": 0.92
      },
      {
        "entity_type": "medication",
        "count": 18,
        "active_count": 15,
        "with_conflicts": 1,
        "average_confidence": 0.95
      }
    ],
    "total_conflicts": 3,
    "critical_conflicts": 1,
    "total_missing_data_alerts": 2,
    "average_confidence_score": 0.93,
    "low_confidence_entities": 4
  }
}
```

---

### 11. Fuzzy Match Utility

**POST** `/match/fuzzy`

Test fuzzy matching for an entity (utility endpoint).

**Request Body:**
```json
{
  "entity_type": "condition",
  "display_name": "Diabetes Type 2",
  "code": "E11",
  "system": "ICD-10"
}
```

**Response (200):**
```json
{
  "success": true,
  "data": {
    "candidates": [
      {
        "entity_id": "110e8400-...",
        "display_name": "Type 2 diabetes mellitus",
        "standard_code": "E11.9",
        "similarity_score": 0.95,
        "match_reason": "exact_code_different_system + token_similarity"
      }
    ],
    "best_match": { "..." },
    "threshold_used": 0.85
  }
}
```

---

### 12. Terminology, Medication Safety, Lab Intelligence & Open Loops

- **POST** `/terminology/normalize?term=...&category=medication|observation|condition` — Normalizes Indian brands/FDCs/AYUSH herbs, labs, and conditions (returns decomposed `ingredients`)
- **POST** `/medications/safety-check` (alias `/medication-safety`) — Checks `medications` (plus optional `patient_id` active entities) & `allergies` for hidden FDC duplicate ingredients, drug–drug & AYUSH–allopathy interactions, and allergy contraindications
- **GET** `/patients/{patient_id}/lab-intelligence` — Returns unit-normalized observations, same-sample deduplicated values, 2021 CKD-EPI eGFR, and organ-trend velocity alerts
- **POST** `/patients/{patient_id}/open-loops/close` — Closes open `MissingDataAlert` loops matching an incoming `Observation` or `DiagnosticReport`

*Schema note:* Alembic migration `002_open_loops_and_unit_norm.py` adds `source_trust`, `review_state`, `sensitivity_category` on `resolved_entities` and open-loop tracking columns (`normalized_code`, `code_system`, `risk_tier`, `due_at`, `order_resource_id`, `nudge_count`, `last_nudged_at`) on `missing_data_alerts`.

---

## Fuzzy Matching

The Clinical Service uses a sophisticated fuzzy matching algorithm to handle variations in clinical terminology:

### Matching Methods

1. **Code-Based Matching (Highest Priority)**
   - Exact code match (ICD-10, SNOMED, LOINC, RxNorm)
   - Hierarchical matching (E11 matches E11.9)
   - Cross-system code mapping

2. **Text-Based Matching**
   - **Token Similarity:** Word-level matching (best for medical terms)
   - **Levenshtein Distance:** Character-level similarity
   - **Partial Matching:** Substring matching for abbreviations

3. **Normalized Data Matching**
   - Compare dosage, frequency, route, severity, status
   - Field-specific scoring

### Thresholds

- **Entity Resolution:** 0.85 (configurable via `FUZZY_MATCH_THRESHOLD`)
- **Duplicate Detection:** 0.90 (configurable via `DUPLICATE_THRESHOLD`)
- **Minimum Confidence:** 0.70 (configurable via `MIN_CONFIDENCE_SCORE`)

### Example Matches

```
"Type 2 Diabetes Mellitus" ↔ "Diabetes Type 2" → 0.92 (token similarity)
"Hypertension" ↔ "High Blood Pressure" → 0.75 (partial match)
"E11.9" ↔ "E11" → 0.85 (hierarchical code)
"Metformin 500mg" ↔ "Metformin 500 mg" → 1.0 (exact after normalization)
```

---

## Environment Variables

| Variable                    | Required | Default              | Description                          |
|-----------------------------|----------|----------------------|--------------------------------------|
| `SERVICE_NAME`              | Yes      | clinical-service     | Service identifier                   |
| `POSTGRES_*`                | Yes      | -                    | Database connection                  |
| `REDIS_*`                   | Yes      | -                    | Redis for caching                    |
| `JWT_SECRET`                | Yes      | -                    | JWT signing secret                   |
| `FHIR_SERVICE_URL`          | Yes      | http://fhir-service:8004 | FHIR Service endpoint          |
| `PATIENT_SERVICE_URL`       | Yes      | http://patient-service:8002 | Patient Service endpoint    |
| `ORGANIZATION_SERVICE_URL`  | Yes      | http://org-service:8003 | Organization Service endpoint   |
| `FUZZY_MATCH_THRESHOLD`     | No       | 0.85                 | Minimum similarity for entity match  |
| `MIN_CONFIDENCE_SCORE`      | No       | 0.70                 | Minimum confidence for entity linking |
| `DUPLICATE_THRESHOLD`       | No       | 0.90                 | Threshold for duplicate detection    |
| `MAX_ENTITY_HISTORY_DAYS`   | No       | 1825 (5 years)       | Clinical history window              |

---

## Running Locally

### Prerequisites

- Python 3.11+
- PostgreSQL 15+ (with `clinical_schema` created)
- Redis
- FHIR Service running (for source data)

### Setup

```bash
cd services/clinical
pip install -r requirements.txt
pip install /path/to/shared/

# Configure environment
cp ../../.env.example .env
# Edit .env with your configuration

# Run database migrations
alembic upgrade head

# Start the service
uvicorn app.main:app --host 0.0.0.0 --port 8005 --reload
```

### Verify

```bash
curl http://localhost:8005/health
```

---

## Testing

### Run Unit Tests

```bash
cd services/clinical
pytest tests/ -v
```

### Test Coverage

- ✅ Entity resolution workflow
- ✅ Duplicate detection
- ✅ Conflict management
- ✅ Clinical summary generation
- ✅ Fuzzy matching algorithms
- ✅ API endpoints
- ✅ Schema validation

---

## Integration

### With FHIR Service

Clinical Service fetches FHIR resources to resolve entities:

```python
# Automatic during entity resolution
resp = httpx.post("http://clinical-service:8005/api/v1/clinical/entities/resolve", json={
    "patient_id": "550e8400-..."
})
```

### With Knowledge Graph Service

Resolved entities feed into the knowledge graph:

```python
# KG Service queries resolved entities
resolved_entities = clinical_service.get_resolved_entities(patient_id)

for entity in resolved_entities:
    kg_service.create_node(
        node_type=entity.entity_type,
        properties=entity.normalized_data,
        confidence=entity.confidence_score
    )
```

### Event-Driven Architecture

Clinical Service publishes events:

```python
# After entity resolution
event_bus.publish("clinical.entities.resolved", {
    "patient_id": patient_id,
    "entities_resolved": 38,
    "duplicates_detected": 3,
    "conflicts_detected": 2
})
```

---

## Known Limitations

### Current Version (v1.0.0)

1. **No ML-Based Matching:** Currently uses rule-based fuzzy matching. Future: ML models for entity resolution.

2. **Synchronous Processing:** Entity resolution is synchronous. Large patient histories may timeout.

3. **Limited Missing Data Detection:** Basic missing data rules. Future: ML-based anomaly detection.

4. **No Auto-Merge:** Duplicates require manual resolution. Future: Configurable auto-merge rules.

5. **English Only:** Fuzzy matching optimized for English medical terminology.

### Performance

- **Throughput:** ~20 patients/sec entity resolution
- **Latency:** p50: 200ms, p95: 2s, p99: 5s (depends on FHIR data volume)

### Roadmap

- [ ] ML-based entity resolution models
- [ ] Async job queue for large processing
- [ ] Auto-merge configurable rules
- [ ] Multi-language support
- [ ] Advanced missing data detection
- [ ] Bulk patient processing API

---

## Support

For issues or questions:
- **Project:** Clinical Context Intelligence Platform (CCIP)
- **Service:** Clinical Service
- **Documentation:** [ARCHITECTURE.md](../../ARCHITECTURE.md)
