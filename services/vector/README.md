# Vector Service

**Port:** 8007  
**Base Path:** `/api/v1/vector`  
**Databases:** Qdrant (vectors) + PostgreSQL `vector_schema` (metadata)

---

## Overview

The Vector Service generates **semantic embeddings** for clinical entities and powers **similarity search** across the entire CCIP knowledge base. It bridges the structured graph (Knowledge Graph Service) and the generative layer (GraphRAG Service).

```
Clinical Service resolved entities
        │
        ▼ POST /patients/{id}/embed
  vector-service (FastAPI:8007)
        │
   ┌────┴────┐
   ▼         ▼
Qdrant    PostgreSQL
(vectors) (vector_schema
           metadata)
        │
        ▼ used by
  GraphRAG Service (LLM context retrieval)
```

---

## Embedding Providers

| Provider | Model | Dimensions | Use case |
|----------|-------|-----------|---------|
| **OpenAI** (default) | `text-embedding-3-small` | 1536 | Production — best quality |
| **Local** | `all-MiniLM-L6-v2` | 384 | Dev / air-gapped — no API key |

Set `EMBEDDING_PROVIDER=openai` (default) or `EMBEDDING_PROVIDER=local` in your `.env`.

---

## API Endpoints

### Embedding

| Method | Path | Description |
|--------|------|-------------|
| `POST` | `/api/v1/vector/embed` | Embed single clinical text |
| `POST` | `/api/v1/vector/embed/batch` | Batch embed up to 500 items |
| `POST` | `/api/v1/vector/patients/{id}/embed` | Auto-embed all patient entities |

### Patient Vector Management

| Method | Path | Description |
|--------|------|-------------|
| `GET` | `/api/v1/vector/patients/{id}/vectors` | List stored vectors |
| `DELETE` | `/api/v1/vector/patients/{id}/vectors` | Delete all patient vectors (GDPR) |

### Search

| Method | Path | Description |
|--------|------|-------------|
| `POST` | `/api/v1/vector/search/semantic` | Semantic similarity search (enforces Qdrant `Filter(must_not=...)` stigma exclusions & date bounds via `ConsentScope`) |
| `POST` | `/api/v1/vector/search/hybrid` | Vector + metadata filter search |

> **Stigma-Safe Tagging:** `embed_and_store` and `embed_patient_entities` automatically tag vectors with `sensitivity_category` (`mental_health`, `hiv_sti`, `tuberculosis`, `reproductive_obgyn`) and `clinical_date` so excluded categories are filtered inside Qdrant before reaching GraphRAG.

### Statistics

| Method | Path | Description |
|--------|------|-------------|
| `GET` | `/api/v1/vector/statistics` | Collection stats + entity breakdown |

---

## Example Usage

### 1. Embed a clinical entity

```bash
curl -X POST http://localhost:8007/api/v1/vector/embed \
  -H "Authorization: Bearer <token>" \
  -H "Content-Type: application/json" \
  -d '{
    "text": "Type 2 Diabetes Mellitus | Code: E11 (ICD-10) | severity: moderate",
    "source_id": "entity-uuid-001",
    "source_service": "clinical",
    "entity_type": "condition",
    "patient_id": "550e8400-e29b-41d4-a716-446655440000"
  }'
```

**Response:**
```json
{
  "vector_id": "a1b2c3d4...",
  "qdrant_point_id": "f5e6d7c8...",
  "reused": false,
  "dimensions": 1536,
  "model": "text-embedding-3-small",
  "message": "Vector stored successfully"
}
```

---

### 2. Auto-embed all patient entities

```bash
curl -X POST http://localhost:8007/api/v1/vector/patients/550e8400.../embed \
  -H "Authorization: Bearer <token>"
```

**Response:**
```json
{
  "patient_id": "550e8400...",
  "job_id": "job-uuid-001",
  "total": 42,
  "processed": 42,
  "vectors_created": 38,
  "failed": 0,
  "duration_seconds": 3
}
```

---

### 3. Semantic search

```bash
curl -X POST http://localhost:8007/api/v1/vector/search/semantic \
  -H "Authorization: Bearer <token>" \
  -H "Content-Type: application/json" \
  -d '{
    "query": "insulin resistance and elevated HbA1c",
    "top_k": 5,
    "score_threshold": 0.65,
    "entity_type": "condition"
  }'
```

**Response:**
```json
{
  "results": [
    {
      "score": 0.94,
      "entity_type": "condition",
      "source_id": "entity-001",
      "text_preview": "Type 2 Diabetes Mellitus | Code: E11...",
      "code": "E11",
      "system": "ICD-10",
      "patient_id": "550e8400..."
    }
  ],
  "result_count": 1,
  "query": "insulin resistance and elevated HbA1c"
}
```

---

### 4. Hybrid search (vector + filter)

```bash
curl -X POST http://localhost:8007/api/v1/vector/search/hybrid \
  -H "Authorization: Bearer <token>" \
  -H "Content-Type: application/json" \
  -d '{
    "query": "beta blocker for heart failure",
    "metadata_filters": {
      "entity_type": "medication",
      "patient_id": "550e8400..."
    },
    "top_k": 10,
    "score_threshold": 0.5
  }'
```

---

## Local Development

### Start dependencies

```bash
cd f:\ABHA
docker compose -f infrastructure/docker/docker-compose.yml up -d postgres redis qdrant
```

### Run service

```bash
cd services/vector
pip install -r requirements.txt
pip install -e ../../shared/

$env:POSTGRES_PASSWORD = "ccip_dev_password"
$env:JWT_SECRET = "dev_jwt_secret_at_least_32_chars_long"
$env:OPENAI_API_KEY = "sk-..."          # or set EMBEDDING_PROVIDER=local

uvicorn app.main:app --host 0.0.0.0 --port 8007 --reload
```

### Run tests

```bash
cd services/vector
pip install pytest pytest-asyncio
pytest tests/ -v
```

### Run migrations

```bash
alembic upgrade head
```

---

## PostgreSQL Schema (`vector_schema`)

### `vector_records`
One row per embedded text chunk. Tracks the Qdrant point ID and source metadata.

| Column | Type | Notes |
|--------|------|-------|
| `qdrant_point_id` | String | Link to Qdrant point |
| `source_id` | String | Source entity UUID |
| `entity_type` | String | condition, medication, etc. |
| `text_hash` | String(64) | SHA-256 for deduplication |
| `embedding_model` | String | Model used to generate vector |
| `is_active` | Boolean | Soft-delete flag |

### `embedding_jobs`
Async batch job tracking.

### `search_logs`
Audit trail for all search queries (supports relevance analytics).

---

## Configuration

| Variable | Default | Description |
|----------|---------|-------------|
| `EMBEDDING_PROVIDER` | `openai` | `openai` or `local` |
| `OPENAI_API_KEY` | — | Required for openai provider |
| `OPENAI_EMBEDDING_MODEL` | `text-embedding-3-small` | OpenAI model |
| `EMBEDDING_DIMENSIONS` | `1536` | Must match model output |
| `QDRANT_HOST` | `qdrant` | Qdrant service hostname |
| `QDRANT_COLLECTION_NAME` | `clinical_vectors` | Qdrant collection |
| `EMBEDDING_BATCH_SIZE` | `32` | Items per OpenAI API call |
| `CLINICAL_SERVICE_URL` | `http://clinical-service:8005` | For patient entity fetch |

