# Clinical Context Intelligence Platform (CCIP)

**ABDM-Aligned Clinical GraphRAG Synthesizer (Development Prototype)**

A healthcare intelligence prototype that combines temporal knowledge graphs, vector embeddings, and GraphRAG to provide evidence-backed clinical summaries, cross-hospital entity resolution, India-specific medication/lab safety, and AI-powered medical history retrieval.

> **Disclaimer:** CCIP is an ABDM sandbox/development prototype and is **not ABDM-certified or production-ready**.

---

## 🏥 Overview

The Clinical Context Intelligence Platform is a microservices-based healthcare system designed to:

- **Integrate clinical data** from multiple hospitals and FHIR sources
- **Resolve patient identities** across healthcare facilities
- **Build temporal knowledge graphs** of patient medical histories
- **Generate evidence-backed clinical summaries** using GraphRAG and LLMs
- **Detect duplicates and conflicts** in medical records
- **Identify missing data and uncertainty** in clinical documentation
- **Provide specialty-specific context** for physicians
- **Support ABDM (Ayushman Bharat Digital Mission)** integration for India's national health stack

---

## 🌟 Core Features

### For Patients
- **Complete Medical History Timeline**: Visualize encounters, diagnoses, medications, and lab results over time
- **Lab Trends, Unit Normalization & Analytics**: Auto-converts mixed lab units (`mmol/L`, `umol/L`, `g/L` → canonical `mg/dL`, `g/dL`), prefers `hospital_verified` over `patient_self_uploaded` same-sample points, and computes 2021 CKD-EPI eGFR
- **Document Upload & 3-Tier OCR/VLM Parsing**: Upload clinical documents (PDF, images, HL7, XML, FHIR JSON, CSV, DOCX, TXT, DICOM) with 3-tier extraction (`pymupdf`/`pypdf` → `rapidocr-onnxruntime` + `pypdfium2` → VLM behind `ccip_shared.llm_policy`) and automatic quarantine (`unverified_draft`) for low-confidence/handwritten prescriptions
- **Active Medications & FDC Overlap Badges**: View decomposed Fixed-Dose Combination (FDC) ingredients with `"Hidden Same Ingredient"` overlap alerts
- **Zero-Hallucination Vernacular Explainer**: Generate daily Morning/Afternoon/Night medication schedules in English, Hindi, Marathi, Tamil, Bengali, and Telugu strictly from clinician-verified records (withholding unverified drafts)
- **Caregiver Delegation & Stigma-Safe Consents**: Grant expiring family caregiver proxy access, exclude sensitive categories (`mental_health`, `hiv_sti`, `tuberculosis`, `reproductive_obgyn`), and bound consents by date range
- **Insurance Coverage & 3-Tier Identity Locking**: Verified core identity fields (`first_name`, `last_name`, `date_of_birth`, `gender`) stay locked; insurance edits reset `verification_status` to `self_reported`
- **ABHA Integration**: Link your Ayushman Bharat Health Account

### For Physicians
- **Unique Patient Lookup & Clinical Entity Sync**: Search patients by UUID/ABHA/Phone, trigger backend entity resolution (`clinicalApi.resolveEntities`), and persist conflict/duplicate resolutions
- **Indian FDC & AYUSH–Allopathy Pre-Prescription Safety**: Live debounced medication safety checks detecting hidden duplicate ingredients across FDCs, herb–drug interactions, and drug–allergy contraindications
- **30-Second OPD Brief & 5-Second Break-Glass ER Card**: Zero-scroll 4-block OPD synthesis (`opd_30sec`) plus audited emergency Break-Glass access (`er_5sec`) with automatic patient/emergency-contact alerts
- **Side-by-Side Handwritten Prescription Verification Queue**: Inspect MinIO-stored prescription images alongside extracted medications before promoting `unverified_draft` items to the Knowledge Graph
- **Overdue Critical Follow-Ups & Organ-Trend Velocity Alerts**: Track open diagnostic loops (`ADVISED_INVESTIGATION` → `FULFILLED_BY`) and acute Creatinine/Hemoglobin velocity alerts
- **Graph Exploration & Specialty Context**: Interactive Neo4j knowledge graph and traceable citations across specialties

### For Hospitals
- **Facility & Department Onboarding**: Register healthcare facilities (ABDM HFR / HIP / HIU) and manage clinical departments
- **Patient Identity & Insurance Verification**: Verify patient identity (locking core demographics) and verify self-reported insurance coverage at admission
- **Multi-Format, Batch & Bulk FHIR Ingestion + Review Queue**: Batch-upload clinical documents, review quarantined prescriptions side-by-side, or ingest FHIR R4 bundles into MinIO + PostgreSQL + Neo4j + Qdrant
- **PM-JAY / TPA Cashless Pre-Authorization Evidence Assembler**: Check ICD-10 package evidence gaps (`hospital_verified` vs `patient_self_uploaded` vs `missing`) and export audit-stamped provenance manifests (SHA-256)
- **Live Ingestion Telemetry**: Monitor bundle counts, extracted resources, and recent ingestion status

### For Administrators
- **User Management**: Create users, assign roles, manage permissions
- **Tenant Management**: Multi-hospital support
- **Audit Logs**: Compliance reporting and data access tracking
- **System Monitoring**: Health metrics and observability

---

## 🏗️ Architecture

### Microservices

| Service | Port | Purpose |
|---------|------|---------|
| **Gateway** | 8000 | API Gateway, auth, rate limiting, routing |
| **Auth Service** | 8001 | User authentication, JWT, RBAC |
| **Patient Service** | 8002 | Patient profiles, consent, ABHA linking |
| **Organization Service** | 8003 | Hospital/facility management |
| **FHIR Service** | 8004 | FHIR R4 ingestion, validation, storage |
| **Clinical Service** | 8005 | Entity resolution, duplicate detection |
| **KG Service** | 8006 | Neo4j temporal knowledge graph |
| **Vector Service** | 8007 | Qdrant embeddings, semantic search |
| **GraphRAG Service** | 8008 | LangGraph, LLM summarization |
| **ABDM Service** | 8009 | ABDM gateway integration |
| **Notification Service** | 8010 | Email, SMS, push notifications |
| **Audit Service** | 8011 | Immutable audit logging |

### Data Stores

- **PostgreSQL 16**: Relational data (users, patients, organizations, FHIR resources)
- **Neo4j 5.15**: Temporal knowledge graph
- **Qdrant 1.7.4**: Vector embeddings for semantic search
- **Redis 7**: Caching, rate limiting, pub/sub
- **MinIO**: S3-compatible object storage for FHIR documents

### Monitoring

- **Prometheus**: Metrics collection
- **Grafana**: Dashboards and visualization
- **OpenTelemetry**: Distributed tracing (planned)

---

## 🚀 Quick Start

### Prerequisites

- **Docker** and **Docker Compose** installed
- **Python 3.11+** (for local development)
- **Node.js 18+** (for frontend development)
- Minimum 8GB RAM, 20GB disk space

### 1. Clone Repository

```bash
git clone <repository-url>
cd ABHA
```

### 2. Configure Environment

```bash
cp .env.example .env
# Edit .env and set:
# - SECRET_KEY (generate with: openssl rand -hex 32)
# - JWT_SECRET_KEY (generate with: openssl rand -hex 32)
# - Database passwords
# - LLM API keys (OPENAI_API_KEY or ANTHROPIC_API_KEY)
```

### 3. Start Infrastructure

```bash
docker compose -f infrastructure/docker/docker-compose.yml up -d
```

This starts:
- All data stores (Postgres, Neo4j, Qdrant, Redis, MinIO)
- All microservices
- Monitoring stack (Prometheus, Grafana)

### 4. Run Database Migrations

```bash
# Auth service
docker exec ccip-auth alembic upgrade head

# Patient service
docker exec ccip-patient alembic upgrade head

# (Repeat for other services as they're implemented)
```

### 5. Access Services

- **Frontend Portals**: http://localhost:3000 (`/patient`, `/physician`, `/hospital`, `/admin`, `/login`)
- **API Gateway**: http://localhost:8000
- **API Docs**: http://localhost:8000/docs
- **Neo4j Browser**: http://localhost:7474 (user: `neo4j`, password: from .env)
- **Grafana**: http://localhost:3001 (user: `admin`, password: from .env)
- **MinIO Console**: http://localhost:9001

---

## 🧪 Testing

### Run Unit & Cross-Cutting Tests

```bash
# Cross-cutting security, policy, LLM redaction & P0-P4 feature tests
python -m pytest testing/ -v

# Per-service unit/integration suites (run per service to isolate app/ namespaces)
python -m pytest services/clinical/tests -v
python -m pytest services/fhir/tests -v
python -m pytest services/graphrag/tests -v
python -m pytest services/patient/tests -v
python -m pytest services/kg/tests -v
python -m pytest services/vector/tests -v
python -m pytest services/abdm/tests -v
python -m pytest services/notification/tests -v

# Frontend lint & Next.js production build
cd frontend && npm run lint && npm run build
```

---

## 📚 Documentation

- **[DEVELOPMENT_STATUS.md](./DEVELOPMENT_STATUS.md)**: Current implementation state
- **[TODO.md](./TODO.md)**: Prioritized task backlog
- **API Documentation**: Available at `/docs` endpoint of each service
- **Architecture Diagrams**: (To be added)

---

## 🔐 Security

### Implemented
- ✅ JWT-based authentication with refresh tokens & gateway header-spoofing protection
- ✅ Password hashing (bcrypt)
- ✅ RBAC with roles: `patient`, `physician`, `hospital_admin`, `admin`
- ✅ 3-tier verification & field locking (`self_reported` vs `staff_verified` / `abdm_verified`, plus `sourceTrust` and `unverified_draft` quarantine)
- ✅ Consent & Policy Decision Point (`ccip_shared.policy`) with caregiver proxy delegation, break-glass emergency access + notifications, and stigma-safe pre-retrieval filtering across PostgreSQL, Neo4j, and Qdrant
- ✅ Outbound LLM PHI redaction & on-prem VLM/LLM policy gating (`ccip_shared.llm_policy`)
- ✅ Immutable audit logging (`audit_schema.audit_logs`) via `ccip_shared.audit_client`
- ✅ Request correlation IDs & Redis rate limiting at gateway

### Pending
- ⚠️ Row-level security (RLS) in PostgreSQL
- ⚠️ Encryption at rest (PostgreSQL/MinIO KMS)
- ⚠️ mTLS between internal services

**⚠️ This is development software. Do NOT use in production without a full security audit.**

---

## 🏥 ABDM Compliance

This platform provides **foundation** for ABDM compliance, including:
- ABHA ID linking (implemented in Patient Service)
- FHIR R4 resource support
- Consent management framework

**Note:** Full ABDM certification requires:
- Extensive testing with ABDM Sandbox
- M3 consent flow implementation
- HIU/HIP role certification
- Compliance with ABDM security standards

**This software is NOT certified by ABDM. Use for development and testing only.**

---

## 🛠️ Development

### Project Structure

```
ABHA/
├── services/
│   ├── auth/              # Authentication service (JWT, RBAC)
│   ├── patient/           # Patient profiles, insurance, identity verification, consent, ABHA linking
│   ├── gateway/           # API Gateway & routing
│   ├── organization/      # Hospital/facility & department management
│   ├── fhir/              # FHIR R4 bundle & multi-format document ingestion + sourceTrust tagging
│   ├── clinical/          # Entity resolution & duplicate/conflict detection
│   ├── kg/                # Neo4j temporal knowledge graph
│   ├── vector/            # Qdrant embeddings & semantic search
│   ├── graphrag/          # LangGraph & LLM clinical summarization
│   ├── abdm/              # ABDM gateway integration
│   ├── notification/      # Notifications
│   └── audit/             # Audit logging
├── shared/
│   └── ccip_shared/       # Shared utilities (auth, logging, middleware)
├── infrastructure/
│   ├── docker/            # Docker Compose, init scripts
│   └── monitoring/        # Prometheus config
├── frontend/              # Next.js portals (/patient, /physician, /hospital, /admin)
├── .env.example           # Environment template
├── DEVELOPMENT_STATUS.md  # Implementation status
├── TODO.md                # Task backlog
└── README.md              # This file
```

### Add a New Service

1. Create directory: `services/<service-name>/`
2. Add `Dockerfile`, `requirements.txt`, `alembic.ini`
3. Implement `app/main.py`, `app/config.py`, `app/router.py`
4. Use shared library: `from ccip_shared import ...`
5. Add to `docker-compose.yml`
6. Update gateway routes in `services/gateway/app/routes.py`

### Coding Standards

- **Python**: Type hints, docstrings, async/await
- **FastAPI**: Dependency injection, Pydantic schemas
- **Database**: SQLAlchemy async, Alembic migrations
- **Testing**: pytest, pytest-asyncio, 80%+ coverage target
- **Logging**: Structured logging with correlation IDs
- **Error Handling**: Custom exceptions, global handlers

---

## 🤝 Contributing

(To be added)

---

## 📄 License

(To be specified)

---

## 📧 Contact

(To be specified)

---

## ⚠️ Disclaimer

This software is provided for **development and research purposes only**.

- **Not for clinical use** without proper validation and regulatory approval
- **Not ABDM-certified** without formal certification process
- **No warranty** of fitness for any particular purpose
- **Not a substitute** for professional medical advice

Consult healthcare professionals and legal counsel before deploying in any healthcare setting.

---

**Status:** All 12 microservices (`auth`, `patient`, `organization`, `fhir`, `clinical`, `kg`, `vector`, `graphrag`, `abdm`, `notification`, `audit`, `gateway`), Next.js portals (`/patient`, `/physician`, `/hospital`, `/admin`), and P0–P4 India-specific clinical intelligence features are implemented (Alembic `002_*.py` migrations authored for `patient`, `fhir`, `clinical`, and `abdm`).

**Last Updated:** 2026-12-13
