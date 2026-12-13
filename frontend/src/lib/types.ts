export type Role = "patient" | "physician" | "hospital_admin" | "admin";

export interface User {
  id: string;
  email: string;
  name: string;
  role: Role;
  tenant_id: string;
  patient_id?: string;
  facility_name?: string;
}

export interface Patient {
  id: string;
  first_name: string;
  last_name: string;
  date_of_birth: string;
  gender: string;
  phone: string;
  email: string;
  abha_number?: string;
  abha_address?: string;
}

export interface Condition {
  id: string;
  name: string;
  code?: string;
  onset_date?: string;
  status: string;
}

export interface Medication {
  id: string;
  name: string;
  dosage?: string;
  frequency?: string;
  start_date?: string;
  status: string;
}

export interface LabResult {
  id: string;
  test_name: string;
  value: string;
  unit: string;
  reference_range?: string;
  status: string;
  date: string;
}

export interface Citation {
  source_type: string;
  source_id: string;
  display_name: string;
  evidence: string;
  confidence?: number;
}

export interface GraphRAGQueryResponse {
  patient_id: string;
  question: string;
  answer: string;
  specialty: string;
  citations: Citation[];
  uncertainties: string[];
  conflicts_detected: any[];
  latency_ms: number;
  llm_model: string;
}

export interface GraphRAGSummaryResponse {
  patient_id: string;
  specialty: string;
  profile?: string;
  summary_text: string;
  key_findings: string[];
  active_conditions: string[];
  current_medications: string[];
  missing_data_alerts: string[];
  opd_sections?: Array<{ title: string; items: string[] }>;
  er_card?: any;
  break_glass_invoked?: boolean;
  citations: Citation[];
  llm_model: string;
  generated_at: string;
}

export interface ABHAProfile {
  abha_number: string;
  abha_address: string;
  name: string;
  gender: string;
  date_of_birth: string;
  mobile: string;
  address?: string;
}

export interface ConsentArtifact {
  id: string;
  consent_request_id: string;
  consent_artifact_id: string;
  status: string;
  patient_id: string;
  abha_address: string;
  hi_types: string[];
  created_at: string;
  expires_at: string;
}

export interface AuditLogItem {
  id: string;
  patient_id?: string;
  user_id: string;
  user_role?: string;
  action: string;
  resource_type: string;
  resource_id?: string;
  purpose: string;
  ip_address?: string;
  details: any;
  created_at: string;
}

