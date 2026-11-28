# Audit & Compliance Service

**Port:** 8011  
**Base Path:** `/api/v1/audit`  
**Databases:** PostgreSQL `audit_schema`  
**Compliance Standards:** HIPAA Security Rule § 164.312(b), GDPR Article 30 (Records of Processing Activities), ABDM Health Data Security Guidelines

---


## Overview

The Audit Service provides an **immutable, append-only security and compliance log** tracking every read, write, modification, export, and consent event involving patient clinical records across CCIP.

```
API Gateway / All Microservices
                │
                ▼ POST /api/v1/audit/events
┌────────────────────────────────────────────────────────┐
│               Audit & Compliance Service               │
│                                                        │
│   ┌────────────────────────────────────────────────┐   │
│   │       Immutable Append-Only Audit Trail        │   │
│   │     (Actor, Patient, Action, Resource, IP)     │   │
│   └────────────────────────────────────────────────┘   │
│                           │                            │
│         ┌─────────────────┼─────────────────┐          │
│         ▼                 ▼                 ▼          │
│   Multi-Filter      GDPR Access         Compliance     │
│   Query Engine       Disclosure         CSV Export     │
└────────────────────────────────────────────────────────┘
```

---

## Key Features

1. **Immutable Logging:** Append-only database table (`audit_schema.audit_logs`) preventing any updates or deletions.
2. **Actor & Resource Tracking:** Logs user ID, role (physician, patient, admin, system), action (`READ`, `WRITE`, `EXPORT`, etc.), resource type, purpose of use (`TREATMENT`, `RESEARCH`), IP address, and user agent.
3. **Patient Access Disclosure Summaries:** Directly supports patient requests for accounting of disclosures (who accessed my medical chart and why).
4. **Automated Compliance Reports:** Generates periodic HIPAA/GDPR audit summaries aggregated by action, purpose, and role.
5. **CSV Export:** Streamable RFC-4180 compliant CSV export for hospital compliance officers and regulatory audits.

---

## API Endpoints

### Event Ingestion

| Method | Path | Description |
|--------|------|-------------|
| `POST` | `/api/v1/audit/events` | Append an immutable audit event |

### Query & Filtering

| Method | Path | Description |
|--------|------|-------------|
| `GET` | `/api/v1/audit/events` | Query audit trail with multi-field filters |
| `GET` | `/api/v1/audit/patients/{id}/access-summary` | Breakdown of who accessed a patient's chart |

### Compliance & Export

| Method | Path | Description |
|--------|------|-------------|
| `POST` | `/api/v1/audit/compliance/reports` | Compile formal HIPAA / GDPR audit report |
| `GET` | `/api/v1/audit/compliance/export` | Export audit trail as CSV |

---

## Example Usage

### 1. Log a Data Access Event

```bash
curl -X POST http://localhost:8011/api/v1/audit/events \
  -H "Authorization: Bearer <token>" \
  -H "Content-Type: application/json" \
  -d '{
    "patient_id": "550e8400-e29b-41d4-a716-446655440000",
    "action": "READ",
    "resource_type": "FHIRResource",
    "resource_id": "diagnostic-report-bundle-01",
    "purpose": "TREATMENT",
    "details": {"action_context": "cardiology consultation review"}
  }'
```

**Response:**
```json
{
  "event_id": "3a4b5c6d-7e8f-9012-3456-7890abcdef12",
  "status": "LOGGED",
  "timestamp": "2026-11-23T15:20:00Z"
}
```

---

### 2. Query Patient Audit Trail

```bash
curl "http://localhost:8011/api/v1/audit/events?patient_id=550e8400-e29b-41d4-a716-446655440000&action=READ" \
  -H "Authorization: Bearer <token>"
```

---

### 3. Patient Access Disclosure Summary

```bash
curl http://localhost:8011/api/v1/audit/patients/550e8400-e29b-41d4-a716-446655440000/access-summary \
  -H "Authorization: Bearer <token>"
```

**Response:**
```json
{
  "patient_id": "550e8400-e29b-41d4-a716-446655440000",
  "total_access_count": 24,
  "distinct_users_count": 4,
  "access_by_role": {
    "physician": 18,
    "nurse": 4,
    "radiologist": 2
  },
  "last_accessed_at": "2026-11-23T14:30:00Z"
}
```

---

## Configuration

| Variable | Default | Description |
|----------|---------|-------------|
| `SERVICE_PORT` | `8011` | Microservice listening port |
| `POSTGRES_DB` | `ccip` | Target database |

