# ABDM Integration Service

**Port:** 8009  
**Base Path:** `/api/v1/abdm`  
**Databases:** PostgreSQL `abdm_schema`  
**Compliance Standards:** National Health Authority (NHA) Ayushman Bharat Digital Mission (ABDM) v0.5 M1, M2, and M3 Specifications

---

## Overview

The ABDM Integration Service manages India's national digital health stack connectivity for the Clinical Context Intelligence Platform (CCIP).

```
Patient Mobile / Aadhaar          ABDM Gateway (NHA)               Other Hospitals (HIP)
        │                                 │                                  │
        ▼ (OTP / ABHA)                    ▼ (M3 Consents)                    ▼ (ECDH + AES-GCM Encrypted Data)
┌──────────────────────────────────────────────────────────────────────────────────┐
│                           ABDM Integration Service                               │
│                                                                                  │
│   ┌─────────────────────┬───────────────────────┬────────────────────────────┐   │
│   │   ABHA Management   │   M3 Consent Manager  │   Cryptographic HIU / HIP  │   │
│   │   (Aadhaar/Mobile)  │ (Request/Grant/Revoke)│    (X25519 ECDH + AES-GCM) │   │
│   └─────────────────────┴───────────────────────┴────────────────────────────┘   │
└──────────────────────────────────────────────────────────────────────────────────┘
```

---

## Key Capabilities

1. **ABHA Onboarding & Verification:**
   - Aadhaar OTP generation & verification
   - Creation of 14-digit ABHA Numbers (`91-XXXX-XXXX-XXXX`) and ABHA Addresses (`user@abdm`)
   - Linking verified ABHA identifiers to internal patient profiles
2. **M3 Consent Manager Integration:**
   - Create formal Consent Requests with granularity (purpose, HI types, time ranges, expiry dates, and stigma-safe `excluded_categories` added in Alembic `002`)
   - Handle Consent Grant / Denial / Revocation webhooks
3. **Cryptographic Health Data Exchange (HIU & HIP):**
   - Implements ABDM ECDH over Curve25519 (X25519) + HKDF-SHA256
   - Symmetric 256-bit AES-GCM encryption with 128-bit authentication tags and 12-byte IVs
   - Decryption of clinical bundles from external hospitals into local FHIR format
4. **Environment Modes:**
   - `mock` (default for local development and CI testing)
   - `sandbox` (connects to ABDM Developer Sandbox at `https://dev.abdm.gov.in/gateway`)
   - `production` (live national gateway)

---

## API Endpoints

### ABHA Management

| Method | Path | Description |
|--------|------|-------------|
| `POST` | `/api/v1/abdm/abha/generate-aadhaar-otp` | Request OTP for Aadhaar registration |
| `POST` | `/api/v1/abdm/abha/verify-aadhaar-otp` | Verify OTP and return ABHA profile |
| `POST` | `/api/v1/abdm/abha/link` | Link ABHA to local patient record |
| `GET` | `/api/v1/abdm/patients/{id}/abha` | Retrieve patient's linked ABHA details |

### M3 Consent Management

| Method | Path | Description |
|--------|------|-------------|
| `POST` | `/api/v1/abdm/consent/requests` | Dispatch consent request to ABDM |
| `GET` | `/api/v1/abdm/consents` | List active consent artifacts |

### HIU Data Exchange

| Method | Path | Description |
|--------|------|-------------|
| `POST` | `/api/v1/abdm/hiu/data-request` | Initiate health data transfer from HIP |

---

## Example Usage

### 1. Generate Aadhaar OTP

```bash
curl -X POST http://localhost:8009/api/v1/abdm/abha/generate-aadhaar-otp \
  -H "Authorization: Bearer <token>" \
  -H "Content-Type: application/json" \
  -d '{"aadhaar_number": "123456789012"}'
```

**Response:**
```json
{
  "transaction_id": "mock_txn_a1b2c3d4",
  "message": "OTP sent to mobile registered with Aadhaar (Use 123456 for Mock)",
  "expires_in_seconds": 600
}
```

---

### 2. Verify OTP & Link ABHA

```bash
curl -X POST http://localhost:8009/api/v1/abdm/abha/verify-aadhaar-otp \
  -H "Authorization: Bearer <token>" \
  -H "Content-Type: application/json" \
  -d '{"transaction_id": "mock_txn_a1b2c3d4", "otp": "123456"}'
```

---

### 3. Create M3 Consent Request

```bash
curl -X POST http://localhost:8009/api/v1/abdm/consent/requests \
  -H "Authorization: Bearer <token>" \
  -H "Content-Type: application/json" \
  -d '{
    "patient_id": "550e8400-e29b-41d4-a716-446655440000",
    "abha_address": "patient_01@abdm",
    "purpose": {"code": "CAREMGT", "text": "Care Management"},
    "hi_types": ["DiagnosticReport", "Prescription", "DischargeSummary"],
    "date_range": {
      "from": "2023-01-01T00:00:00Z",
      "to": "2026-11-23T00:00:00Z"
    },
    "data_erase_at": "2027-01-01T00:00:00Z"
  }'
```

---

## Configuration

| Variable | Default | Description |
|----------|---------|-------------|
| `ABDM_ENV` | `mock` | `mock`, `sandbox`, or `production` |
| `ABDM_CLIENT_ID` | — | NHA developer client ID |
| `ABDM_CLIENT_SECRET` | — | NHA developer client secret |
| `ABDM_GATEWAY_BASE_URL` | `https://dev.abdm.gov.in/gateway` | Gateway base URL |
| `ABDM_HIU_ID` | `CCIP_HIU_01` | Health Information User ID |
| `ABDM_HIP_ID` | `CCIP_HIP_01` | Health Information Provider ID |

