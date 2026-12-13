import axios from "axios";
import {
  Patient,
  GraphRAGQueryResponse,
  GraphRAGSummaryResponse,
  ABHAProfile,
  ConsentArtifact,
  AuditLogItem,
} from "./types";

const api = axios.create({
  baseURL: process.env.NEXT_PUBLIC_API_URL || "/api/v1",
  headers: {
    "Content-Type": "application/json",
  },
});

// Interceptor to add auth token
api.interceptors.request.use((config) => {
  if (typeof window !== "undefined") {
    const token = localStorage.getItem("ccip_token");
    if (token) {
      config.headers.Authorization = `Bearer ${token}`;
    }
  }
  return config;
});

// Auth endpoints
export const authApi = {
  register: (data: {
    email: string;
    password: string;
    full_name: string;
    phone?: string;
    role: "patient" | "physician" | "hospital_admin";
  }) => api.post("/auth/register", { ...data, tenant_slug: "default" }),
  login: (data: { email: string; password: string }) =>
    api.post("/auth/login", { ...data, tenant_slug: "default" }),
};

// Patient endpoints
export const patientApi = {
  getMyProfile: () => api.get("/patients/profile"),
  createProfile: (data: any) => api.post("/patients/profile", data),
  updateProfile: (data: any) => api.put("/patients/profile", data),
  getProfile: (patientId: string) => api.get<Patient>(`/patients/${patientId}`),
  listPatients: (q?: string) =>
    api.get(`/patients?limit=20${q ? `&q=${encodeURIComponent(q)}` : ""}`),
  verifyIdentity: (patientId: string) => api.post(`/patients/${patientId}/verify-identity`),
  verifyInsurance: (patientId: string) => api.post(`/patients/${patientId}/verify-insurance`),
  getTimeline: (patientId: string) => api.get(`/patients/${patientId}/timeline`),
  listConsents: () => api.get("/patients/consents"),
  createConsent: (data: {
    granted_to_user_id?: string;
    granted_to_org_id?: string;
    consent_type: "data_access" | "data_share" | "abdm_hip" | "abdm_hiu" | "caregiver";
    purpose?: string;
    hi_types?: string[];
    excluded_categories?: string[];
    date_range_from?: string;
    date_range_to?: string;
    expiry_at?: string;
  }) => api.post("/patients/consents", data),
  updateConsent: (consentId: string, status: "granted" | "denied" | "revoked") =>
    api.put(`/patients/consents/${consentId}`, { status }),
  createCaregiverDelegation: (data: {
    caregiver_user_id: string;
    relationship?: string;
    expires_in_days?: number;
    excluded_categories?: string[];
  }) => api.post("/patients/caregivers", data),
  listCaregiverDelegations: () => api.get("/patients/caregivers"),
  listDelegatedDependents: () => api.get("/patients/caregivers/delegated-to-me"),
  revokeCaregiverDelegation: (consentId: string) => api.delete(`/patients/caregivers/${consentId}`),
};

// Clinical intelligence endpoints (entity resolution, FDC/AYUSH safety, conflicts, open loops, lab intelligence)
export const clinicalApi = {
  resolveEntities: (patientId: string, entityTypes?: string[], reprocess = false) =>
    api.post("/clinical/entities/resolve", {
      patient_id: patientId,
      entity_types: entityTypes,
      reprocess,
    }),
  listEntities: (patientId: string, entityType?: string) =>
    api.get(`/clinical/entities?patient_id=${patientId}${entityType ? `&entity_type=${encodeURIComponent(entityType)}` : ""}`),
  listDuplicates: (patientId: string, status?: string) =>
    api.get(`/clinical/duplicates?patient_id=${patientId}${status ? `&status=${encodeURIComponent(status)}` : ""}`),
  resolveDuplicate: (duplicateId: string, resolutionAction: string, resolutionNotes?: string) =>
    api.post(`/clinical/duplicates/${duplicateId}/resolve`, {
      resolution_action: resolutionAction,
      resolution_notes: resolutionNotes,
    }),
  listConflicts: (patientId: string, status?: string) =>
    api.get(`/clinical/conflicts?patient_id=${patientId}${status ? `&status=${encodeURIComponent(status)}` : ""}`),
  resolveConflict: (conflictId: string, resolvedValue: Record<string, any>, resolutionNotes?: string) =>
    api.post(`/clinical/conflicts/${conflictId}/resolve`, {
      resolved_value: resolvedValue,
      resolution_notes: resolutionNotes,
    }),
  listMissingData: (patientId: string, status?: string) =>
    api.get(`/clinical/missing-data?patient_id=${patientId}${status ? `&status=${encodeURIComponent(status)}` : ""}`),
  resolveMissingData: (alertId: string, payload: { found_resource_id?: string; resolution_notes?: string }) =>
    api.post(`/clinical/missing-data/${alertId}/resolve`, payload),
  normalizeTerm: (term: string, category: "medication" | "observation" | "condition" = "medication") =>
    api.post(`/clinical/terminology/normalize?term=${encodeURIComponent(term)}&category=${category}`),
  checkMedicationSafety: (medications: string[], allergies?: string[], patientId?: string) =>
    api.post("/clinical/medications/safety-check", {
      medications,
      allergies: allergies || [],
      patient_id: patientId || null,
    }),
  getLabIntelligence: (patientId: string) =>
    api.get(`/clinical/patients/${patientId}/lab-intelligence`),
};

// GraphRAG endpoints
export const graphragApi = {
  query: (patientId: string, question: string, specialty = "general", breakGlassReason?: string) =>
    api.post<GraphRAGQueryResponse>(
      "/graphrag/query",
      {
        patient_id: patientId,
        question,
        specialty,
        break_glass_reason: breakGlassReason,
      },
      breakGlassReason ? { headers: { "X-Break-Glass-Reason": breakGlassReason } } : undefined
    ),
  summarize: (
    patientId: string,
    specialty = "general",
    profile: "standard" | "opd_30sec" | "er_5sec" = "standard",
    breakGlassReason?: string
  ) =>
    api.post<GraphRAGSummaryResponse>(
      "/graphrag/summarize",
      {
        patient_id: patientId,
        specialty,
        profile,
        break_glass_reason: breakGlassReason,
      },
      breakGlassReason ? { headers: { "X-Break-Glass-Reason": breakGlassReason } } : undefined
    ),
  explainVernacular: (patientId: string, language: "en" | "hi" | "mr" | "ta" | "bn" | "te" = "hi") =>
    api.post("/graphrag/explain/vernacular", {
      patient_id: patientId,
      language,
      include_discharge: true,
    }),
  getHistory: (patientId: string) => api.get(`/graphrag/patients/${patientId}/history`),
};

// Knowledge Graph endpoints
export const kgApi = {
  getPatientGraph: (patientId: string, maxDepth = 3) =>
    api.get(`/kg/patients/${patientId}/graph?max_depth=${maxDepth}`),
  syncPatient: (patientId: string) =>
    api.post("/kg/sync/patient", { patient_id: patientId }),
  getConditionTimeline: (patientId: string) =>
    api.get(`/kg/patients/${patientId}/conditions/timeline`),
  getMedicationHistory: (patientId: string) =>
    api.get(`/kg/patients/${patientId}/medications/history`),
};

// ABDM endpoints
export const abdmApi = {
  generateOtp: (aadhaarNumber: string) =>
    api.post("/abdm/abha/generate-aadhaar-otp", { aadhaar_number: aadhaarNumber }),
  verifyOtp: (transactionId: string, otp: string) =>
    api.post<ABHAProfile>("/abdm/abha/verify-aadhaar-otp", { transaction_id: transactionId, otp }),
  linkAbha: (patientId: string, abhaNumber: string, abhaAddress: string) =>
    api.post("/abdm/abha/link", { patient_id: patientId, abha_number: abhaNumber, abha_address: abhaAddress }),
  listConsents: (patientId?: string) =>
    api.get<ConsentArtifact[]>(patientId ? `/abdm/consents?patient_id=${patientId}` : "/abdm/consents"),
};

// FHIR ingestion
export const fhirApi = {
  uploadBundle: (bundleJson: any) => api.post("/fhir/bundles", bundleJson),
  uploadDocument: (file: File, patientId?: string, confirmUnverified = false) => {
    const formData = new FormData();
    formData.append("file", file);
    if (patientId) formData.append("patient_id", patientId);
    if (confirmUnverified) formData.append("confirm_unverified", "true");
    return api.post("/fhir/documents/upload", formData, {
      headers: { "Content-Type": "multipart/form-data" },
    });
  },
  listResources: (type: string, patientId?: string) =>
    api.get(`/fhir/resources/${type}${patientId ? `?patient_id=${patientId}` : ""}`),
  listPatientResources: (patientId: string) =>
    api.get(`/fhir/patients/${patientId}/resources`),
  verifyDocument: (bundleId: string) =>
    api.post(`/fhir/documents/${bundleId}/verify`),
  listReviewQueue: (patientId?: string) =>
    api.get(`/fhir/documents/review-queue${patientId ? `?patient_id=${patientId}` : ""}`),
  reviewDocument: (bundleId: string, approve: boolean, medications: Array<{ medication?: string; dosage_text?: string }>) =>
    api.post(`/fhir/documents/${bundleId}/review`, { approve, medications }),
  getDocumentAttachmentUrl: (bundleId: string) =>
    `${process.env.NEXT_PUBLIC_API_URL || "/api/v1"}/fhir/documents/${bundleId}/attachment`,
  checkPreAuth: (patientId: string, icd10Code: string, organizationId?: string) =>
    api.post("/fhir/preauth/check", {
      patient_id: patientId,
      icd10_code: icd10Code,
      organization_id: organizationId || null,
    }),
  exportPreAuth: (patientId: string, icd10Code: string, organizationId?: string) =>
    api.post("/fhir/preauth/export", {
      patient_id: patientId,
      icd10_code: icd10Code,
      organization_id: organizationId || null,
    }),
  getStatistics: () => api.get("/fhir/statistics"),
  listBundles: (limit = 10) => api.get(`/fhir/bundles?limit=${limit}`),
};

// Organization & Hospital endpoints
export const orgApi = {
  listOrganizations: () => api.get("/organizations"),
  createOrganization: (data: any) => api.post("/organizations", data),
  listDepartments: (orgId: string) => api.get(`/organizations/${orgId}/departments`),
  createDepartment: (orgId: string, data: any) => api.post(`/organizations/${orgId}/departments`, data),
};

// Audit logs
export const auditApi = {
  getLogs: (params?: any) => api.get<{ items: AuditLogItem[]; total: number }>("/audit/events", { params }),
  exportCsv: (params?: any) =>
    api.get("/audit/compliance/export", { params, responseType: "blob" }),
  getPatientAccessSummary: (patientId: string) =>
    api.get(`/audit/patients/${patientId}/access-summary`),
};

export default api;

