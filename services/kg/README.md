# Knowledge Graph Service

**Port:** 8006  
**Base Path:** `/api/v1/kg`  
**Database:** Neo4j (graph) + PostgreSQL `kg_schema` (metadata)

---

## Overview

The Knowledge Graph Service builds and maintains a **temporal clinical knowledge graph** in Neo4j. It consumes resolved clinical entities from the [Clinical Service](../clinical/README.md) and represents them as interconnected nodes with provenance-tracked relationships.

```
Patient ──HAS_CONDITION──► Condition ──TREATED_WITH──► Medication
        ──TAKES_MEDICATION──► Medication
        ──UNDERWENT_PROCEDURE──► Procedure
        ──HAS_OBSERVATION──► Observation
        ──HAD_ENCOUNTER──► Encounter ──TREATED_AT──► Organization
```

---

## Architecture

```
Clinical Service  ──► kg-service (FastAPI:8006)
                            │
                    ┌───────┼────────┐
                    ▼               ▼
                 Neo4j         PostgreSQL
               (graph)         (metadata:
                              kg_schema)
```

**Dual-store design:**
- **Neo4j** — stores the actual graph (nodes + relationships) for Cypher traversal
- **PostgreSQL `kg_schema`** — tracks sync jobs and node metadata for auditability

---

## Node Types

| Node | Key Properties | Description |
|------|---------------|-------------|
| `Patient` | `patient_id`, `tenant_id` | Central patient anchor |
| `Condition` | `condition_id`, `name`, `code`, `system` | ICD-10/SNOMED diagnosis |
| `Medication` | `medication_id`, `name`, `code`, `dosage` | RxNorm medication |
| `Procedure` | `procedure_id`, `name`, `code` | CPT/SNOMED procedure |
| `Observation` | `observation_id`, `name`, `code`, `value` | LOINC observation/lab |
| `Encounter` | `encounter_id`, `date` | Hospital visit |
| `Organization` | `org_id`, `name` | Healthcare facility |
| `InvestigationOrder` | `order_id`, `name`, `code`, `status`, `risk_tier` | Open/closed diagnostic follow-up loop |

---

## Relationship Types

| Relationship | From → To | Key Properties |
|-------------|-----------|---------------|
| `HAS_CONDITION` | Patient → Condition | `onset_date`, `status` |
| `TAKES_MEDICATION` | Patient → Medication | `start_date`, `status` |
| `UNDERWENT_PROCEDURE` | Patient → Procedure | `procedure_date` |
| `HAS_OBSERVATION` | Patient → Observation | `observation_date` |
| `HAD_ENCOUNTER` | Patient → Encounter | `encounter_date` |
| `TREATED_WITH` | Condition → Medication | `start_date` |
| `PRESCRIBED_FOR` | Medication → Condition | — |
| `INDICATES` | Observation → Condition | — |
| `TREATED_AT` | Encounter → Organization | — |
| `ADVISED_INVESTIGATION` | Patient → InvestigationOrder | `status`, `risk_tier` |
| `FULFILLED_BY` | InvestigationOrder → Observation | `fulfilled_at` |
| `FOLLOWED_BY` | Any → Any | Temporal sequence |
| `CAUSED_BY` | Any → Any | Causal relationship |

> **Quarantine & Consent Filtering:** `_sync_fhir_resources_to_neo4j` excludes `review_state = 'unverified_draft'` records, and patient graph/timeline/medication queries enforce `ConsentScope` (`sensitivity_category` exclusions & date bounds) inside Cypher `WHERE` predicates (overridden only by Break-Glass access).

---

## API Endpoints

### Schema Management

| Method | Path | Description |
|--------|------|-------------|
| `POST` | `/api/v1/kg/schema/initialize` | Create Neo4j constraints & indexes |

### Graph Synchronisation

| Method | Path | Description |
|--------|------|-------------|
| `POST` | `/api/v1/kg/sync/patient` | Sync patient entities to graph |
| `GET` | `/api/v1/kg/sync/jobs` | List recent sync jobs |

### Patient Graph Queries

| Method | Path | Description |
|--------|------|-------------|
| `GET` | `/api/v1/kg/patients/{patient_id}/graph` | Full patient knowledge graph |
| `GET` | `/api/v1/kg/patients/{patient_id}/conditions/timeline` | Condition timeline |
| `GET` | `/api/v1/kg/patients/{patient_id}/medications/history` | Medication history |
| `GET` | `/api/v1/kg/patients/{patient_id}/similar` | Similar patients by clinical profile |

### Advanced

| Method | Path | Description |
|--------|------|-------------|
| `POST` | `/api/v1/kg/query/cypher` | Execute raw Cypher query |
| `GET` | `/api/v1/kg/statistics` | Graph node/relationship counts |

---

## Example Usage

### 1. Initialize Schema (run once)

```bash
curl -X POST http://localhost:8006/api/v1/kg/schema/initialize \
  -H "Authorization: Bearer <token>"
```

**Response:**
```json
{
  "constraints_created": 24,
  "message": "Schema initialized successfully"
}
```

---

### 2. Sync Patient to Graph

```bash
curl -X POST http://localhost:8006/api/v1/kg/sync/patient \
  -H "Authorization: Bearer <token>" \
  -H "Content-Type: application/json" \
  -d '{"patient_id": "550e8400-e29b-41d4-a716-446655440000"}'
```

**Response:**
```json
{
  "patient_id": "550e8400-e29b-41d4-a716-446655440000",
  "entities_processed": 42,
  "nodes_created": 38,
  "nodes_updated": 4,
  "relationships_created": 55,
  "message": "Patient graph synced successfully"
}
```

---

### 3. Get Patient Graph

```bash
curl "http://localhost:8006/api/v1/kg/patients/550e8400.../graph?max_depth=2" \
  -H "Authorization: Bearer <token>"
```

**Response:**
```json
{
  "patient_id": "550e8400...",
  "nodes": [
    {"patient_id": "550e8400...", "labels": ["Patient"]},
    {"condition_id": "cond-001", "name": "Type 2 Diabetes", "code": "E11", "labels": ["Condition"]},
    {"medication_id": "med-001", "name": "Metformin", "code": "860975", "labels": ["Medication"]}
  ],
  "relationships": [
    {"type": "HAS_CONDITION", "start_node_id": "...", "end_node_id": "...", "properties": {"onset_date": "2022-01-15"}},
    {"type": "TAKES_MEDICATION", "start_node_id": "...", "end_node_id": "...", "properties": {"start_date": "2022-02-01"}}
  ],
  "node_count": 3,
  "relationship_count": 2
}
```

---

### 4. Condition Timeline

```bash
curl "http://localhost:8006/api/v1/kg/patients/550e8400.../conditions/timeline" \
  -H "Authorization: Bearer <token>"
```

**Response:**
```json
[
  {"condition": "Hypertension", "code": "I10", "onset_date": "2023-03-01", "status": "active"},
  {"condition": "Type 2 Diabetes", "code": "E11", "onset_date": "2022-01-15", "status": "active"}
]
```

---

### 5. Raw Cypher Query

```bash
curl -X POST http://localhost:8006/api/v1/kg/query/cypher \
  -H "Authorization: Bearer <token>" \
  -H "Content-Type: application/json" \
  -d '{
    "query": "MATCH (p:Patient)-[:HAS_CONDITION]->(c:Condition) WHERE c.code = $code RETURN p.patient_id LIMIT 10",
    "parameters": {"code": "E11"}
  }'
```

---

## Local Development

### Prerequisites

- Docker Desktop running
- Neo4j available at `bolt://localhost:7687`

### Start Dependencies

```bash
cd f:\ABHA
docker compose -f infrastructure/docker/docker-compose.yml up -d postgres redis neo4j
```

### Run Service

```bash
cd services/kg
pip install -r requirements.txt
pip install -e ../../shared/

# Set env vars
$env:POSTGRES_PASSWORD = "ccip_dev_password"
$env:NEO4J_PASSWORD = "ccip_neo4j_dev"
$env:JWT_SECRET = "dev_jwt_secret_at_least_32_chars_long"

uvicorn app.main:app --host 0.0.0.0 --port 8006 --reload
```

### Run Tests

```bash
cd services/kg
pip install pytest pytest-asyncio
pytest tests/ -v
```

### Run Migrations

```bash
cd services/kg
alembic upgrade head
```

---

## PostgreSQL Schema (`kg_schema`)

### `graph_sync_jobs`
Tracks synchronization runs from Clinical Service → Neo4j.

| Column | Type | Description |
|--------|------|-------------|
| `id` | UUID | Primary key |
| `tenant_id` | UUID | Multi-tenant isolation |
| `patient_id` | UUID | Patient being synced |
| `job_type` | String | `patient_sync`, `full_sync` |
| `status` | String | `pending`, `running`, `completed`, `failed` |
| `entities_processed` | Int | Entities fetched from Clinical Service |
| `nodes_created` | Int | Neo4j nodes created |
| `relationships_created` | Int | Neo4j relationships created |
| `duration_seconds` | Int | Wall-clock time |

### `graph_nodes`
Lightweight metadata about nodes tracked in Neo4j.

| Column | Type | Description |
|--------|------|-------------|
| `neo4j_element_id` | String | Neo4j internal element ID |
| `node_type` | String | `Patient`, `Condition`, etc. |
| `source_entity_id` | UUID | Link to `clinical_schema.resolved_entities` |
| `source_service` | String | `clinical`, `fhir` |

---

## Service Integration

```
FHIR Service
     │
     ▼ (ingest FHIR bundle)
Clinical Service (entity resolution)
     │
     ▼ POST /api/v1/kg/sync/patient
Knowledge Graph Service
     │
     ├──► Neo4j (graph traversal, Cypher)
     └──► GraphRAG Service (next: LLM summarization)
```

---

## Configuration

| Variable | Default | Description |
|----------|---------|-------------|
| `NEO4J_URI` | `bolt://neo4j:7687` | Neo4j Bolt URI |
| `NEO4J_USER` | `neo4j` | Neo4j username |
| `NEO4J_PASSWORD` | _(required)_ | Neo4j password |
| `NEO4J_DATABASE` | `neo4j` | Neo4j database name |
| `MAX_GRAPH_DEPTH` | `5` | Max Cypher traversal depth |
| `CLINICAL_SERVICE_URL` | `http://clinical-service:8005` | Clinical service base URL |
| `ENABLE_GRAPH_CACHING` | `true` | Redis query caching |
| `CACHE_TTL_SECONDS` | `300` | Cache TTL (5 min) |

