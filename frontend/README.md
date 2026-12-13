# CCIP Frontend Web Applications

**Port:** 3000  
**Stack:** Next.js 14 (App Router) + TypeScript + Tailwind CSS + Lucide React  
**Backend Gateway:** Connects to API Gateway on `http://localhost:8000/api/v1`

---

## 4 Specialized Portals

1. **Patient Portal (`/patient`):**
   - Health history care timeline across all visited hospitals
   - Active prescriptions with FDC ingredient decomposition and `"Hidden Same Ingredient"` overlap badges
   - Zero-hallucination Vernacular Schedule Explainer (`en`, `hi`, `mr`, `ta`, `bn`, `te`) strictly from verified records (withholding `unverified_draft` items)
   - Longitudinal diagnostic lab results with client-side unit normalization & `hospital_verified` same-sample preference
   - ABDM ABHA linking, M3 consents, **Stigma-Safe Category/Time-Bounded Consents**, and **Caregiver Proxy Delegation**
   - AI Health Assistant chat interface
2. **Physician Portal (`/physician`):**
   - Persisted backend conflict & duplicate resolution + one-click **Resolve Clinical** entity sync (`clinicalApi`)
   - Live debounced Indian FDC & AYUSH–Allopathy pre-prescription safety checks in `PhysicianActionsPanel`
   - **30-Second OPD Brief** (`opd_30sec`) and **Emergency Break-Glass** modal + **5-Second ER Golden-Hour Card** (`er_5sec`)
   - Derived 2021 CKD-EPI eGFR & organ-trend velocity alerts (`LabTrendsSection`)
   - Open diagnostic follow-up loop queue & side-by-side handwritten/low-confidence `PrescriptionReviewQueueCard`
   - GraphRAG Longitudinal Clinical Synthesizer & interactive clinical Q&A
3. **Hospital Portal (`/hospital`):**
   - Facility configuration, department management, and patient identity/insurance verification
   - Single-file, multi-file batch, and bulk FHIR R4 JSON bundle ingestion
   - Side-by-side handwritten prescription verification queue (`PrescriptionReviewQueueCard`)
   - **PM-JAY / TPA Cashless Pre-Authorization Evidence Assembler** (ICD-10 package checklists + SHA-256 dossier manifest export)
   - Real-time ingestion telemetry (FHIR JSONB, MinIO bundles, Neo4j graph nodes)
4. **Admin Portal (`/admin`):**
   - Immutable security and access event stream (`audit_schema.audit_logs`)
   - Multi-parameter audit filtering (actor, patient, action, date)
   - One-click RFC-4180 compliant CSV export for HIPAA § 164.312(b) and GDPR audits

---

## Local Development

```bash
cd frontend
npm install
npm run dev
```

Open [http://localhost:3000](http://localhost:3000) in your browser.
