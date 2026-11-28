# Clinical Context Intelligence Platform (CCIP)

**ABDM-Compliant Clinical GraphRAG Synthesizer**

A production-oriented healthcare platform that combines temporal knowledge graphs, vector embeddings, and GraphRAG to provide evidence-backed clinical summaries, cross-hospital entity resolution, and AI-powered medical history retrieval.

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
- **Lab Trends and Analytics**: Track biomarkers and vital signs with interactive charts
- **Document Upload & Parsing**: Upload clinical documents (PDF, images, HL7, XML, FHIR JSON, CSV, DOCX, TXT, DICOM) with automatic identity verification and observation extraction
- **Insurance Coverage Profile**: Store insurance company, plan name, policy number, status, and validity dates (`verification_status` resets to `self_reported` on edits until staff-verified)
- **3-Tier Identity Verification & Locking**: Clearly distinguishes `self_reported` from `staff_verified` / `abdm_verified`; verified core identity fields (`first_name`, `last_name`, `date_of_birth`, `gender`) are locked against self-editing
- **Consent Management**: Grant, view, and revoke data access permissions
- **ABHA Integration**: Link your Ayushman Bharat Health Account

### For Physicians
- **Unique Patient Lookup**: Search patients by Patient UUID, ABHA Number, ABHA Address, or Phone
- **Verification & Trust Signals**: See `identity_status`, insurance `verification_status`, and document `sourceTrust` (`hospital_verified` vs `patient_self_uploaded`) with a clinician verification queue
- **Clinical Summaries**: AI-generated, evidence-backed patient summaries via GraphRAG
- **Graph Exploration**: Interactive Neo4j knowledge graph of patient medical history
- **Specialty-Specific Context**: Cardiology, oncology, neurology, and general views
- **Multi-hop Reasoning & Conflict Detection**: Answer complex clinical questions and surface conflicting or redundant records

### For Hospitals
- **Facility & Department Onboarding**: Register healthcare facilities (ABDM HFR / HIP / HIU) and manage clinical departments
- **Patient Identity & Insurance Verification**: Verify patient identity (locking core demographics) and verify self-reported insurance coverage at admission
- **Multi-Format & Bulk FHIR Ingestion**: Batch-upload clinical documents or ingest FHIR R4 bundles directly into MinIO + PostgreSQL + Neo4j + Qdrant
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

### Run Unit Tests

```bash
# Auth service
docker exec ccip-auth pytest tests/ -v

# Patient service
docker exec ccip-patient pytest tests/ -v
```

### Run Integration Tests

```bash
# (To be implemented)
pytest integration_tests/ -v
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
- ✅ JWT-based authentication with refresh tokens
- ✅ Password hashing (bcrypt)
- ✅ RBAC with roles: `patient`, `physician`, `hospital_admin`, `system_admin`
- ✅ 3-tier verification & field locking (`self_reported` vs `staff_verified` / `abdm_verified`, plus `sourceTrust` on `DocumentReference`)
- ✅ Request correlation IDs for tracing
- ✅ Rate limiting at gateway

### Pending
- ⚠️ Cross-organization `Consent` enforcement on clinical/patient read endpoints
- ⚠️ Row-level security in PostgreSQL
- ⚠️ Encryption at rest
- ⚠️ mTLS between services
- ⚠️ Data masking for sensitive fields
- ⚠️ Audit logging enforcement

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

**Status:** Core microservices (`auth`, `patient`, `organization`, `fhir`, `clinical`, `kg`, `vector`, `graphrag`, `abdm`, `notification`, `audit`, `gateway`) and Next.js portals (`/patient`, `/physician`, `/hospital`, `/admin`) are implemented with 3-tier identity, insurance, and document source-trust verification.

**Last Updated:** 2026-11-01 23:50 IST
