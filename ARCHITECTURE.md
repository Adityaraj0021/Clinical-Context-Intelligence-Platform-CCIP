# System Architecture
**Clinical Context Intelligence Platform (CCIP)**

**Version:** 0.1.0  
**Last Updated:** 2026-11-01  
**Status:** Foundation Phase Complete

---

## Table of Contents

1. [Overview](#overview)
2. [System Architecture](#system-architecture-diagram)
3. [Service Architecture](#service-architecture)
4. [Data Architecture](#data-architecture)
5. [Security Architecture](#security-architecture)
6. [Deployment Architecture](#deployment-architecture)
7. [Integration Patterns](#integration-patterns)
8. [Technology Stack](#technology-stack)

---

## Overview

### Purpose

The Clinical Context Intelligence Platform is an **ABDM-compliant healthcare data platform** that:
- Ingests FHIR R4 clinical data from multiple hospitals
- Builds temporal knowledge graphs of patient medical histories
- Uses GraphRAG for evidence-backed clinical summaries
- Provides cross-hospital entity resolution
- Detects duplicates, conflicts, and missing data
- Offers AI-powered medical history retrieval

### Core Principles

1. **Microservices Architecture** - Independent, scalable services
2. **Event-Driven Communication** - Async messaging for loose coupling
3. **Multi-Tenancy** - Isolated data per healthcare organization
4. **Security by Design** - JWT auth, RBAC, consent management
5. **FHIR Compliance** - FHIR R4 for interoperability
6. **ABDM Integration** - National health stack compatibility

---

## System Architecture Diagram

```
┌─────────────────────────────────────────────────────────────────────┐
│                        CLIENT APPLICATIONS                          │
├──────────────┬──────────────┬──────────────┬──────────────────────┤
│ Patient      │ Physician    │ Hospital     │ Admin                │
│ Portal       │ Portal       │ Portal       │ Portal               │
│ (Next.js)    │ (Next.js)    │ (Next.js)    │ (Next.js)            │
└──────────────┴──────────────┴──────────────┴──────────────────────┘
                                │
                    HTTPS (JWT Authentication)
                                │
                                ▼
┌───────────────────────────────────────────────────────────────────────┐
│                           API GATEWAY                                 │
│  • JWT Verification  • Rate Limiting  • Request Routing               │
│  • CORS              • User Context Injection                         │
└───────────────────────────────────────────────────────────────────────┘
          │          │          │          │          │
    ┌─────┴─────┬────┴────┬────┴────┬────┴────┬────┴────┐
    │           │         │         │         │         │
    ▼           ▼         ▼         ▼         ▼         ▼
┌─────────┐ ┌──────┐ ┌──────┐ ┌─────────┐ ┌──────┐ ┌──────┐
│  Auth   │ │Patient│ │ Org  │ │  FHIR   │ │Clinical│ │ KG   │
│ Service │ │Service│ │Service│ │ Service │ │Service│ │Service│
│         │ │       │ │      │ │         │ │       │ │      │
│ :8001   │ │:8002  │ │:8003 │ │ :8004   │ │ :8005 │ │:8006 │
└─────────┘ └───────┘ └──────┘ └─────────┘ └───────┘ └──────┘
    │           │         │         │           │         │
    │           │         │         │           │         │
    │     ┌─────┴─────────┴─────────┴───────────┴─────────┴────┐
    │     │                                                      │
    ▼     ▼                                                      ▼
┌────────────────┐                                    ┌──────────────────┐
│  PostgreSQL    │                                    │     Neo4j        │
│  (Shared DB)   │                                    │ Knowledge Graph  │
│                │                                    │                  │
│ • auth_schema  │                                    │ • Temporal Graph │
│ • patient_schema│                                   │ • Entity Linking │
│ • org_schema   │                                    │ • Cypher Queries │
│ • fhir_schema  │                                    └──────────────────┘
└────────────────┘
         │                                                      
         │          ┌──────────┐      ┌──────────┐      ┌──────────┐
         │          │  Redis   │      │  Qdrant  │      │  MinIO   │
         └──────────│ Caching  │      │  Vector  │      │ Document │
                    │ Sessions │      │  Search  │      │ Storage  │
                    │ Rate Lim │      │          │      │ (FHIR)   │
                    └──────────┘      └──────────┘      └──────────┘

            ┌────────────────────────────────────────┐
            │        MONITORING & OBSERVABILITY      │
            ├─────────────┬──────────────┬───────────┤
            │ Prometheus  │   Grafana    │  Jaeger   │
            │  Metrics    │  Dashboards  │  Tracing  │
            └─────────────┴──────────────┴───────────┘
```

---

## Service Architecture

### Core Services (Implemented)

#### 1. **API Gateway** (:8000)
**Purpose:** Single entry point for all client requests

**Responsibilities:**
- JWT verification on protected routes
- Rate limiting (Redis-backed)
- Request routing to microservices
- User context injection (X-User-* headers)
- CORS handling
- Correlation ID generation

**Technology:** FastAPI, httpx, Redis

---

#### 2. **Auth Service** (:8001)
**Purpose:** Authentication and authorization

**Responsibilities:**
- User registration and login
- JWT token generation and refresh
- Password management
- Multi-tenant management
- Role-based access control (RBAC)
- Session management

**Database:** PostgreSQL (`auth_schema`)  
**Models:** Tenant, User, Session

**API Endpoints:** 9 endpoints (6 auth, 3 admin)

---

#### 3. **Patient Service** (:8002)
**Purpose:** Patient profile and consent management

**Responsibilities:**
- Patient demographic management
- ABHA ID linking
- Consent creation and management
- Emergency contact storage
- Cross-hospital patient identifiers

**Database:** PostgreSQL (`patient_schema`)  
**Models:** PatientProfile, Consent

**API Endpoints:** 8 endpoints

---

#### 4. **Organization Service** (:8003)
**Purpose:** Healthcare organization management

**Responsibilities:**
- Hospital/clinic registration
- Department/ward management
- Staff member management
- External identifiers (ABDM facility ID)
- Capacity tracking (beds, ICU)

**Database:** PostgreSQL (`organization_schema`)  
**Models:** Organization, Department, StaffMember, OrganizationIdentifier

**API Endpoints:** 13 endpoints

---

### Clinical Services (Pending)

#### 5. **FHIR Service** (:8004)
**Purpose:** FHIR R4 resource ingestion and storage

**Responsibilities:**
- FHIR bundle validation and parsing
- Resource storage (PostgreSQL + MinIO)
- Clinical entity extraction
- Provenance tracking
- ABDM-compliant extensions

**Database:** PostgreSQL (`fhir_schema`), MinIO  
**Supported Resources:** Patient, Encounter, Condition, Observation, Medication, Procedure, DiagnosticReport

---

#### 6. **Clinical Service** (:8005)
**Purpose:** Entity resolution and quality assessment

**Responsibilities:**
- Cross-hospital entity resolution
- Duplicate record detection
- Conflicting data identification
- Missing data identification
- Uncertainty quantification
- Clinical entity linking

---

#### 7. **Knowledge Graph Service** (:8006)
**Purpose:** Temporal clinical knowledge graph

**Responsibilities:**
- Neo4j graph construction from FHIR
- Temporal relationships (conditions over time)
- Cross-hospital entity merging
- Provenance metadata
- Cypher query API

**Database:** Neo4j  
**Node Types:** Patient, Condition, Medication, Procedure, Observation, Encounter  
**Relationships:** HAS_CONDITION, PRESCRIBED, UNDERWENT, MEASURED_BY

---

#### 8. **Vector Service** (:8007)
**Purpose:** Semantic embeddings and search

**Responsibilities:**
- Embedding generation (OpenAI/local)
- Vector storage in Qdrant
- Semantic search API
- Hybrid search (vector + metadata)
- Batch embedding jobs

**Database:** Qdrant

---

#### 9. **GraphRAG Service** (:8008)
**Purpose:** LLM-based clinical summarization

**Responsibilities:**
- Multi-hop graph retrieval
- Vector search integration
- Clinical summarization with LLMs
- Evidence-backed answers
- Specialty-specific context
- Missing data reporting
- LLM provider abstraction

**Dependencies:** KG Service, Vector Service  
**LLM Providers:** OpenAI, Anthropic

---

### Integration Services (Pending)

#### 10. **ABDM Integration Service** (:8009)
**Purpose:** ABDM gateway integration

**Responsibilities:**
- ABHA ID creation and verification
- M3 consent artifact management
- Health information request (HIU)
- Health information provider (HIP)
- Mock mode for development

---

#### 11. **Notification Service** (:8010)
**Purpose:** User notifications

**Responsibilities:**
- Email, SMS, push notifications
- Event-driven triggers
- Template management
- Delivery status tracking

---

#### 12. **Audit Service** (:8011)
**Purpose:** Compliance and audit logging

**Responsibilities:**
- Immutable audit log
- Data access tracking
- Consent change tracking
- ABDM transaction logging
- Compliance reporting

---

## Data Architecture

### Database Strategy

**Pattern:** Shared PostgreSQL database with **per-service schemas**

```
PostgreSQL Database: ccip
├── auth_schema
│   ├── tenants (multi-tenancy)
│   ├── users (platform users)
│   └── sessions (active sessions)
│
├── patient_schema
│   ├── patient_profiles (demographics)
│   └── consents (data sharing)
│
├── organization_schema
│   ├── organizations (hospitals, clinics)
│   ├── departments (wards, units)
│   ├── staff_members (healthcare staff)
│   └── organization_identifiers (external IDs)
│
├── fhir_schema (pending)
│   └── fhir_resources (JSONB storage)
│
├── clinical_schema (pending)
│   └── entity_resolutions
│
├── audit_schema (pending)
│   └── audit_logs
│
└── (additional schemas for future services)
```

**Benefits:**
- Single database connection pool
- Cross-schema queries possible (if needed)
- Easier backup and restore
- Simpler local development

**Trade-offs:**
- Not true microservice data isolation
- Schema migrations coordinated
- Suitable for development; production may use separate DBs

---

### Data Stores

| Store | Purpose | Data Types |
|-------|---------|-----------|
| **PostgreSQL** | Relational data | Users, patients, organizations, FHIR resources |
| **Neo4j** | Graph data | Clinical knowledge graph, temporal relationships |
| **Qdrant** | Vector data | Clinical text embeddings, semantic search |
| **Redis** | Cache & sessions | Rate limiting, session tokens, caching |
| **MinIO** | Object storage | FHIR documents, medical images, PDFs |

---

### Data Flow

#### FHIR Ingestion Flow

```
1. Hospital → API Gateway → FHIR Service
   └─ POST /api/v1/fhir/bundles

2. FHIR Service:
   ├─ Validate FHIR R4 bundle
   ├─ Store original in MinIO
   ├─ Parse individual resources
   ├─ Store resources in PostgreSQL (JSONB)
   └─ Publish FHIRIngested event

3. Clinical Service (subscribes to event):
   ├─ Extract clinical entities
   ├─ Resolve duplicates
   └─ Publish EntityResolved event

4. KG Service (subscribes to event):
   ├─ Create/update graph nodes
   ├─ Create temporal relationships
   └─ Add provenance metadata

5. Vector Service (subscribes to event):
   ├─ Generate embeddings
   └─ Store in Qdrant

6. Response:
   └─ Ingestion confirmation with resource IDs
```

#### Clinical Query Flow

```
1. Physician → API Gateway → GraphRAG Service
   └─ POST /api/v1/graphrag/query
       {"patient_id": "uuid", "question": "Summarize cardiac history"}

2. GraphRAG Service:
   ├─ Query KG Service (graph traversal)
   │   └─ Get related conditions, medications, procedures
   ├─ Query Vector Service (semantic search)
   │   └─ Find similar clinical events
   ├─ Aggregate evidence
   ├─ Call LLM with context
   └─ Return summary with evidence citations

3. Response:
   {
     "summary": "Patient has 5-year history of hypertension...",
     "evidence": [
       {"source": "Encounter 2021-03-15", "text": "..."},
       {"source": "Medication Record", "text": "..."}
     ],
     "confidence": 0.92
   }
```

---

## Security Architecture

### Authentication & Authorization

#### JWT-Based Authentication

```
1. User Login:
   POST /api/v1/auth/login
   └─ Returns access_token (15 min) + refresh_token (7 days)

2. Protected Request:
   GET /api/v1/patients/profile
   Authorization: Bearer {access_token}
   
   Gateway:
   ├─ Verify JWT signature
   ├─ Check expiration
   ├─ Extract user context
   └─ Forward with headers:
       X-User-Id: {user_id}
       X-Tenant-Id: {tenant_id}
       X-User-Role: {role}

3. Service:
   ├─ Read headers via get_current_user()
   ├─ Check role via require_role()
   └─ Execute business logic
```

#### Role-Based Access Control (RBAC)

| Role | Permissions |
|------|-------------|
| **patient** | Own profile, own consents, own health data |
| **physician** | Patient data (with consent), clinical queries |
| **hospital_admin** | Organization management, staff management, reports |
| **admin** | User management, tenant management, system config |

---

### Data Security

#### Implemented ✅
- JWT authentication with short expiry
- Password hashing (bcrypt, 12 rounds)
- RBAC enforcement
- Correlation IDs for audit trail
- User-scoped data access

#### Pending ⚠️
- Encryption at rest (PostgreSQL, MinIO)
- Field-level encryption for PII
- Data masking for sensitive fields
- Audit logging of all data access
- Consent enforcement middleware
- Row-level security (RLS) in PostgreSQL

---

### Network Security

#### Current Setup
```
Client (Browser)
    │ HTTPS (production)
    ▼
API Gateway :8000
    │ HTTP (internal network)
    ▼
Services :8001-8011
    │ Async connections
    ▼
Data Stores (PostgreSQL, Neo4j, Redis, etc.)
```

#### Production Requirements
- TLS/HTTPS enforcement
- mTLS between services
- Network segmentation (VPC)
- Firewall rules (allow only gateway → services)
- Secrets management (Vault, AWS Secrets Manager)

---

## Deployment Architecture

### Development (Docker Compose)

```yaml
Services:
  - gateway (1 instance)
  - auth-service (1 instance)
  - patient-service (1 instance)
  - organization-service (1 instance)
  - postgres (1 instance, 9 schemas)
  - redis (1 instance)
  - neo4j (1 instance)
  - qdrant (1 instance)
  - minio (1 instance)
  - prometheus (1 instance)
  - grafana (1 instance)

Network: Bridge (ccip-network)
Volumes: Persistent for all data stores
```

**Usage:**
```bash
docker compose -f infrastructure/docker/docker-compose.yml up -d
```

---

### Production (Kubernetes)

**Pending Implementation**

```
Kubernetes Cluster
├── Namespace: ccip-prod
│   ├── Deployments (3 replicas each)
│   │   ├── gateway (HPA: 2-10 pods)
│   │   ├── auth-service (HPA: 2-5 pods)
│   │   ├── patient-service (HPA: 2-5 pods)
│   │   └── (other services)
│   │
│   ├── Services (ClusterIP)
│   │   └── Internal service discovery
│   │
│   ├── Ingress (NGINX)
│   │   └── TLS termination, routing
│   │
│   └── ConfigMaps & Secrets
│       ├── Service configs
│       └── Database credentials
│
├── StatefulSets
│   ├── PostgreSQL (with persistent volumes)
│   ├── Neo4j (with persistent volumes)
│   └── Redis (master-replica)
│
└── External Services
    ├── Qdrant (managed or self-hosted)
    └── MinIO (S3-compatible, AWS S3)
```

**Infrastructure as Code:**
- Helm charts (pending)
- Terraform for cloud resources (pending)
- ArgoCD for GitOps (pending)

---

## Integration Patterns

### Synchronous Communication

**Pattern:** HTTP/REST via API Gateway

**Use Cases:**
- Client → Gateway → Service (all requests)
- Service → Service (rare, via internal URLs)

**Example:**
```python
# Gateway forwards patient profile request
response = await httpx.get(
    f"{PATIENT_SERVICE_URL}/api/v1/patients/profile",
    headers={
        "X-User-Id": user_id,
        "X-Tenant-Id": tenant_id,
        "X-Request-ID": request_id
    }
)
```

---

### Asynchronous Communication

**Pattern:** Event-driven via Redis Streams (planned)

**Use Cases:**
- FHIR ingestion triggers downstream processing
- Entity resolution triggers graph update
- Clinical events trigger notifications

**Event Schema:**
```python
class EventMessage(BaseModel):
    event_id: str
    event_type: str  # "fhir.ingested", "entity.resolved"
    source_service: str
    tenant_id: str
    user_id: str | None
    payload: dict
    timestamp: datetime
    correlation_id: str
```

**Example Flow:**
```
FHIR Service:
  └─ publish("fhir.ingested", {"resource_id": "..."})

Clinical Service (subscriber):
  └─ on_fhir_ingested() → resolve entities

KG Service (subscriber):
  └─ on_entity_resolved() → update graph
```

**Status:** Event bus placeholder exists in `ccip_shared.events`, not yet implemented

---

### Data Access Patterns

#### Read-Heavy Services
- Use Redis caching
- Cache patient profiles, organization data
- TTL: 5-15 minutes

#### Write-Heavy Services
- Direct database writes
- Invalidate cache on update

#### Query Services (GraphRAG, KG)
- Read from multiple sources
- Aggregate and synthesize
- No direct database writes

---

## Technology Stack

### Backend Services

| Technology | Version | Purpose |
|------------|---------|---------|
| **Python** | 3.11+ | All microservices |
| **FastAPI** | 0.104+ | API framework |
| **SQLAlchemy** | 2.0+ | ORM (async) |
| **Pydantic** | 2.5+ | Data validation |
| **Alembic** | 1.13+ | Database migrations |
| **asyncpg** | 0.29+ | PostgreSQL async driver |
| **httpx** | 0.25+ | Async HTTP client |
| **python-jose** | 3.3+ | JWT handling |
| **passlib** | 1.7+ | Password hashing |
| **Redis** | 5.0+ | Caching, rate limiting |

---

### Data Stores

| Store | Version | Purpose |
|-------|---------|---------|
| **PostgreSQL** | 16 | Primary relational database |
| **Neo4j** | 5.15 | Knowledge graph |
| **Qdrant** | 1.7.4 | Vector database |
| **Redis** | 7 | Cache, sessions, rate limiting |
| **MinIO** | Latest | S3-compatible object storage |

---

### Frontend (Pending)

| Technology | Purpose |
|------------|---------|
| **Next.js** | 14+ (App Router) |
| **React** | 18+ |
| **TypeScript** | 5+ |
| **Tailwind CSS** | 3+ |
| **shadcn/ui** | Component library |
| **React Query** | Data fetching |
| **Zustand** | State management |

---

### AI/ML Stack (Pending)

| Technology | Purpose |
|------------|---------|
| **LangChain** | LLM orchestration |
| **LangGraph** | GraphRAG workflows |
| **OpenAI API** | GPT-4 for summarization |
| **Anthropic API** | Claude for analysis |
| **fhir.resources** | FHIR R4 validation |
| **spaCy** | NLP for entity extraction |

---

### Monitoring & Observability

| Tool | Purpose | Status |
|------|---------|--------|
| **Prometheus** | Metrics collection | ✅ Configured |
| **Grafana** | Dashboards | ✅ Configured |
| **OpenTelemetry** | Distributed tracing | ⏳ Configured, not active |
| **Jaeger** | Trace visualization | ⏳ Pending |
| **Structlog** | Structured logging | ✅ Implemented |

---

## Development Workflow

### Service Development Lifecycle

```
1. Design
   ├─ Define API endpoints
   ├─ Design database schema
   └─ Document integration points

2. Implement
   ├─ Create directory structure
   ├─ Implement models, schemas, service, router
   ├─ Add Alembic migration
   └─ Write unit tests

3. Document
   ├─ Create service README.md
   ├─ Document all endpoints with examples
   ├─ Update ARCHITECTURE.md
   └─ Update DEVELOPMENT_STATUS.md

4. Test
   ├─ Run unit tests
   ├─ Test in Docker
   ├─ Integration testing
   └─ Fix issues

5. Deploy
   ├─ Build Docker image
   ├─ Run migrations
   ├─ Update docker-compose.yml
   └─ Verify health checks

6. Review
   └─ Code review, documentation review
```

---

## Scalability Considerations

### Current Limitations
- Single instance of each service
- Shared database (development pattern)
- No load balancing
- No horizontal scaling

### Production Scaling Strategy

#### Horizontal Scaling
- **Gateway:** 3-10 replicas (auto-scale on CPU/requests)
- **Auth Service:** 2-5 replicas (session reads)
- **Patient Service:** 2-5 replicas
- **Organization Service:** 2-3 replicas
- **FHIR Service:** 3-10 replicas (write-heavy)
- **GraphRAG Service:** 2-5 replicas (expensive LLM calls)

#### Database Scaling
- **PostgreSQL:** Read replicas for query-heavy services
- **Neo4j:** Cluster mode for high availability
- **Redis:** Master-replica setup
- **Qdrant:** Distributed mode

#### Caching Strategy
- Redis for frequently accessed data
- CDN for static assets
- Response caching for deterministic queries

---

## Future Architecture Enhancements

### Phase 2 (Next 3-6 months)
- [ ] Complete all 12 microservices
- [ ] Event-driven architecture (Redis Streams)
- [ ] Distributed tracing (Jaeger)
- [ ] Kubernetes deployment
- [ ] CI/CD pipeline (GitHub Actions)

### Phase 3 (6-12 months)
- [ ] Service mesh (Istio/Linkerd)
- [ ] API versioning (v1, v2)
- [ ] GraphQL gateway
- [ ] WebSocket support (real-time updates)
- [ ] Multi-region deployment
- [ ] Disaster recovery

### Phase 4 (12+ months)
- [ ] Federated learning for privacy-preserving AI
- [ ] Blockchain-based consent ledger
- [ ] Edge computing for IoT devices
- [ ] Multi-cloud deployment

---

**Document Version:** 1.0  
**Last Updated:** 2026-11-01  
**Maintained By:** CCIP Development Team
