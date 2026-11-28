# CCIP Frontend Web Applications

**Port:** 3000  
**Stack:** Next.js 14 (App Router) + TypeScript + Tailwind CSS + Lucide React  
**Backend Gateway:** Connects to API Gateway on `http://localhost:8000/api/v1`

---

## 4 Specialized Portals

1. **Patient Portal (`/patient`):**
   - Health history care timeline across all visited hospitals
   - Active prescriptions and dosage schedules
   - Longitudinal diagnostic lab results & vitals trends
   - ABDM ABHA linking & M3 consent approvals
   - AI Health Assistant chat interface
2. **Physician Portal (`/physician`):**
   - GraphRAG Longitudinal Clinical Synthesizer with specialty perspective injection
   - Traceable evidence citations linked to ICD-10/SNOMED graph nodes and narrative vectors
   - Cross-hospital medication dosage & diagnosis conflict alerts
   - Interactive clinical Q&A
3. **Hospital Portal (`/hospital`):**
   - Facility configuration and active department management
   - Bulk drag-and-drop FHIR R4 JSON bundle uploader
   - Real-time ingestion telemetry (FHIR JSONB, MinIO bundles, Neo4j graph nodes)
4. **Admin Portal (`/admin`):**
   - Immutable security and access event stream (`audit_schema.audit_logs`)
   - Multi-field audit filtering (actor, patient, action, date)
   - One-click RFC-4180 compliant CSV export for HIPAA § 164.312(b) and GDPR audits

---

## Local Development

```bash
cd frontend
npm install
npm run dev
```

Open [http://localhost:3000](http://localhost:3000) in your browser.

