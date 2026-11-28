# GraphRAG Service

**Port:** 8008  
**Base Path:** `/api/v1/graphrag`  
**Databases:** PostgreSQL `graphrag_schema` (audit & synthesis history)  
**Dependencies:** Knowledge Graph Service (`:8006`), Vector Service (`:8007`), Clinical Service (`:8005`)

---

## Overview

The GraphRAG Service is the **clinical intelligence synthesis engine** of CCIP. It integrates:
1. **Multi-hop Knowledge Graph Traversal** (Neo4j via Knowledge Graph Service)
2. **Semantic Similarity Vector Search** (Qdrant via Vector Service)
3. **Cross-Hospital Conflict & Data Quality Detection** (Clinical Service)
4. **LLM Synthesis with Evidence Citations & Uncertainty Reporting**

```
Clinical User / Frontend
        │
        ▼ POST /api/v1/graphrag/query
┌─────────────────────────────────────────────────────────┐
│                   GraphRAG Service                      │
│                                                         │
│   ┌───────────────┬─────────────────┬───────────────┐   │
│   ▼               ▼                 ▼               │   │
│ kg-service   vector-service   clinical-service      │   │
│  (Graph)       (Vectors)      (Data Quality)        │   │
│   │               │                 │               │   │
│   └───────────────┼─────────────────┘               │   │
│                   ▼                                 │   │
│        Context Assembly & Citations                 │   │
│                   ▼                                 │   │
│     LLM Synthesizer (OpenAI / Anthropic / Mock)     │   │
└─────────────────────────────────────────────────────────┘
```

---

## Key Features

- **Evidence-Backed Clinical QA:** Every generated answer is grounded in graph relationships and narrative vectors with traceable citations.
- **Cross-Hospital Conflict Surfacing:** Discrepancies in dosages, diagnoses, or timelines between hospital EHRs are explicitly highlighted in responses.
- **Uncertainty & Missing Data Alerts:** Missing lab panels, overdue screenings, or sparse records are flagged rather than hallucinated.
- **Specialty Context Injections:** Generates tailored summaries from specific clinical viewpoints (e.g. cardiology, nephrology, oncology, diabetes).
- **Audit Logging:** Every query, context bundle, latency, and response is immutably logged in `graphrag_schema.query_history`.

---

## API Endpoints

### Clinical QA

| Method | Path | Description |
|--------|------|-------------|
| `POST` | `/api/v1/graphrag/query` | Ask clinical question using GraphRAG |
| `GET` | `/api/v1/graphrag/patients/{id}/history` | Retrieve query audit history |

### Clinical Summarization

| Method | Path | Description |
|--------|------|-------------|
| `POST` | `/api/v1/graphrag/summarize` | Specialty-specific longitudinal summary |

---

## Example Usage

### 1. Clinical QA Query

```bash
curl -X POST http://localhost:8008/api/v1/graphrag/query \
  -H "Authorization: Bearer <token>" \
  -H "Content-Type: application/json" \
  -d '{
    "patient_id": "550e8400-e29b-41d4-a716-446655440000",
    "question": "What is the patient active diabetic regimen and are there any contraindications with recent renal lab values?",
    "specialty": "endocrinology",
    "include_raw_context": false
  }'
```

**Response:**
```json
{
  "patient_id": "550e8400-e29b-41d4-a716-446655440000",
  "question": "What is the patient active diabetic regimen...",
  "answer": "The patient is currently prescribed Metformin 500mg BID...",
  "specialty": "endocrinology",
  "citations": [
    {
      "source_type": "graph",
      "source_id": "E11",
      "display_name": "Type 2 Diabetes Mellitus",
      "evidence": "Diagnosed on 2023-01-15, status active",
      "confidence": 1.0
    },
    {
      "source_type": "vector",
      "source_id": "encounter-004",
      "display_name": "clinical_note",
      "evidence": "eGFR observed at 48 mL/min/1.73m2 on recent metabolic panel.",
      "confidence": 0.89
    }
  ],
  "uncertainties": [
    "Missing clinical data: Urinary albumin-to-creatinine ratio (uACR) not performed in last 12 months."
  ],
  "conflicts_detected": [],
  "latency_ms": 1120,
  "llm_model": "gpt-4o-mini"
}
```

---

### 2. Specialty Clinical Summary

```bash
curl -X POST http://localhost:8008/api/v1/graphrag/summarize \
  -H "Authorization: Bearer <token>" \
  -H "Content-Type: application/json" \
  -d '{
    "patient_id": "550e8400-e29b-41d4-a716-446655440000",
    "specialty": "cardiology"
  }'
```

---

## Configuration

| Variable | Default | Description |
|----------|---------|-------------|
| `LLM_PROVIDER` | `openai` | `openai`, `anthropic`, or `mock` |
| `OPENAI_API_KEY` | — | OpenAI API key |
| `OPENAI_MODEL` | `gpt-4o-mini` | OpenAI synthesis model |
| `ANTHROPIC_API_KEY` | — | Anthropic API key |
| `ANTHROPIC_MODEL` | `claude-3-5-sonnet-20241022` | Anthropic model |
| `KG_SERVICE_URL` | `http://kg-service:8006` | Knowledge Graph Service |
| `VECTOR_SERVICE_URL` | `http://vector-service:8007` | Vector Service |
| `CLINICAL_SERVICE_URL` | `http://clinical-service:8005` | Clinical Service |
| `MAX_GRAPH_DEPTH` | `2` | Graph traversal hops |
| `VECTOR_TOP_K` | `8` | Vector retrieval count |

