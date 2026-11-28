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
  updateConsent: (consentId: string, status: "granted" | "denied" | "revoked") =>
    api.put(`/patients/consents/${consentId}`, { status }),
};

// GraphRAG endpoints
export const graphragApi = {
  query: (patientId: string, question: string, specialty = "general") =>
    api.post<GraphRAGQueryResponse>("/graphrag/query", {
      patient_id: patientId,
      question,
      specialty,
    }),
  summarize: (patientId: string, specialty = "general") =>
    api.post<GraphRAGSummaryResponse>("/graphrag/summarize", {
      patient_id: patientId,
      specialty,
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

