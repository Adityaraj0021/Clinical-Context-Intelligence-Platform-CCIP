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
- **30-Second OPD Brief (`profile="opd_30sec"`):** Zero-scroll 4-block brief (Top 3 Risks/Allergies, Effective Regimen, Out-of-Range Labs with `↑`/`↓` deltas, Unresolved Discrepancies) preserving `sourceTrust`.
- **5-Second Break-Glass ER Card (`profile="er_5sec"`):** Prioritizes blood group, anticoagulants/insulin, allergies, renal function, and implanted devices; logs `BREAK_GLASS_ACCESS` audit events and triggers `BREAK_GLASS_ALERT` notifications.
- **Zero-Hallucination Vernacular Explainer:** Generates Morning/Afternoon/Night + Before/After Food schedules in `en`, `hi`, `mr`, `ta`, `bn`, `te` strictly from verified entities while withholding `unverified_draft` items.
- **LLM Policy & PHI Redaction:** Enforces `ccip_shared.llm_policy.redact_phi` and `is_external_llm_allowed` before outbound LLM calls.
- **Cross-Hospital Conflict & Missing Data Surfacing:** Queries `clinical-service` with `status="open"` and surfaces discrepancies explicitly.

---

## API Endpoints

### Clinical QA

| Method | Path | Description |
|--------|------|-------------|
| `POST` | `/api/v1/graphrag/query` | Ask clinical question using GraphRAG |
| `GET` | `/api/v1/graphrag/patients/{id}/history` | Retrieve query audit history |

### Clinical Summarization & Vernacular Explanation

| Method | Path | Description |
|--------|------|-------------|
| `POST` | `/api/v1/graphrag/summarize` | Longitudinal summary (`profile`: `standard` \| `opd_30sec` \| `er_5sec`, optional `break_glass_reason`) |
| `POST` | `/api/v1/graphrag/explain/vernacular` | Zero-hallucination medication schedule in `en`, `hi`, `mr`, `ta`, `bn`, `te` |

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

