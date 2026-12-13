"use client";

import React, { useEffect, useState } from "react";
import { useAuth } from "@/lib/auth";
import { fhirApi, orgApi, patientApi } from "@/lib/api";
import { Card } from "@/components/ui/Card";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { DocumentUploadCard } from "@/components/DocumentUploadCard";
import { PrescriptionReviewQueueCard } from "@/components/PrescriptionReviewQueueCard";
import {
  Building2,
  UploadCloud,
  CheckCircle2,
  Radio,
  Search,
  ShieldCheck,
  AlertTriangle,
  Plus,
  FileCheck2,
} from "lucide-react";

export default function HospitalPortalPage() {
  const { user } = useAuth();

  // Organization state
  const [org, setOrg] = useState<any>(null);
  const [loadingOrg, setLoadingOrg] = useState(true);
  const [orgName, setOrgName] = useState("");
  const [orgType, setOrgType] = useState("hospital");
  const [abdmFacilityId, setAbdmFacilityId] = useState("");
  const [orgCity, setOrgCity] = useState("");
  const [savingOrg, setSavingOrg] = useState(false);
  const [orgError, setOrgError] = useState("");

  // Departments
  const [departments, setDepartments] = useState<any[]>([]);
  const [newDeptName, setNewDeptName] = useState("");

  // Target patient & insurance
  const [patients, setPatients] = useState<any[]>([]);
  const [selectedPatient, setSelectedPatient] = useState<any>(null);
  const [patientQuery, setPatientQuery] = useState("");

  // Batch multi-file upload
  const [batchFiles, setBatchFiles] = useState<File[]>([]);
  const [batchResults, setBatchResults] = useState<Array<{ name: string; status: string; detail: string }>>([]);
  const [batchRunning, setBatchRunning] = useState(false);

  // Bulk FHIR bundle ingestion
  const [bundleText, setBundleText] = useState("");
  const [bundleStatus, setBundleStatus] = useState<"idle" | "ingesting" | "success" | "error">("idle");
  const [bundleMsg, setBundleMsg] = useState("");

  // Live telemetry & recent bundles
  const [stats, setStats] = useState<any>(null);
  const [recentBundles, setRecentBundles] = useState<any[]>([]);

  // PM-JAY / TPA Pre-Auth Evidence Assembler
  const [preAuthIcd10, setPreAuthIcd10] = useState("I21");
  const [preAuthResult, setPreAuthResult] = useState<any>(null);
  const [checkingPreAuth, setCheckingPreAuth] = useState(false);
  const [exportingPreAuth, setExportingPreAuth] = useState(false);

  const sampleBundle = `{
  "resourceType": "Bundle",
  "type": "collection",
  "entry": [
    {
      "resource": {
        "resourceType": "Condition",
        "id": "cond-demo-1",
        "code": { "coding": [{ "system": "http://hl7.org/fhir/sid/icd-10", "code": "E11", "display": "Type 2 diabetes mellitus" }] }
      }
    }
  ]
}`;

  const loadTelemetry = async () => {
    try {
      const [sRes, bRes] = await Promise.all([fhirApi.getStatistics(), fhirApi.listBundles(5)]);
      setStats(sRes.data?.data || sRes.data);
      setRecentBundles((bRes.data?.data || bRes.data)?.bundles || []);
    } catch {
      // ignore
    }
  };

  const loadOrganization = async () => {
    setLoadingOrg(true);
    try {
      const res = await orgApi.listOrganizations();
      const orgs = (res.data?.data || res.data)?.organizations || [];
      if (orgs.length > 0) {
        setOrg(orgs[0]);
        try {
          const dRes = await orgApi.listDepartments(orgs[0].id);
          setDepartments((dRes.data?.data || dRes.data)?.departments || []);
        } catch {
          setDepartments([]);
        }
      }
    } catch {
      setOrg(null);
    } finally {
      setLoadingOrg(false);
    }
  };

  const loadPatients = async (q?: string) => {
    try {
      const res = await patientApi.listPatients(q);
      const list = res.data?.data || [];
      setPatients(list);
      if (list.length > 0 && (!selectedPatient || !list.some((p: any) => p.id === selectedPatient.id))) {
        setSelectedPatient(list[0]);
      } else if (list.length === 0) {
        setSelectedPatient(null);
      }
    } catch {
      setPatients([]);
    }
  };

  useEffect(() => {
    if (!user || user.role !== "hospital_admin") return;
    loadOrganization();
    loadPatients();
    loadTelemetry();
  }, [user]);

  const handleCreateOrg = async (e: React.FormEvent) => {
    e.preventDefault();
    setSavingOrg(true);
    setOrgError("");
    try {
      await orgApi.createOrganization({
        name: orgName.trim(),
        organization_type: orgType,
        abdm_facility_id: abdmFacilityId.trim() || null,
        city: orgCity.trim() || null,
        is_hip: true,
        is_hiu: true,
      });
      await loadOrganization();
    } catch (err: any) {
      setOrgError(err?.response?.data?.message || err?.response?.data?.detail || "Failed to save facility");
    } finally {
      setSavingOrg(false);
    }
  };

  const handleAddDepartment = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!org || !newDeptName.trim()) return;
    await orgApi.createDepartment(org.id, { name: newDeptName.trim(), department_type: "clinical" });
    setNewDeptName("");
    const dRes = await orgApi.listDepartments(org.id);
    setDepartments((dRes.data?.data || dRes.data)?.departments || []);
  };

  const handleBatchUpload = async () => {
    if (!selectedPatient || batchFiles.length === 0) return;
    setBatchRunning(true);
    const results: Array<{ name: string; status: string; detail: string }> = [];
    for (const file of batchFiles) {
      try {
        const res = await fhirApi.uploadDocument(file, selectedPatient.id, false);
        const d = res.data?.data || res.data;
        results.push({
          name: file.name,
          status: "verified",
          detail: `${d.detected_format} • ${d.observations_extracted?.length || 0} observations`,
        });
      } catch (err: any) {
        results.push({
          name: file.name,
          status: "error",
          detail: err?.response?.data?.message || err?.response?.data?.detail || "Verification/Upload failed",
        });
      }
    }
    setBatchResults(results);
    setBatchRunning(false);
    loadTelemetry();
  };

  const handleBundleUpload = async () => {
    setBundleStatus("ingesting");
    setBundleMsg("");
    try {
      const parsed = JSON.parse(bundleText || sampleBundle);
      const res = await fhirApi.uploadBundle({
        bundle: parsed,
        organization_id: org?.id || null,
        source_system: org?.name || "hospital-portal",
      });
      const d = res.data?.data || res.data;
      setBundleStatus("success");
      setBundleMsg(
        `Ingested ${d.resource_count || 0} resource(s). MinIO Path: ${d.minio_path || "stored"}`
      );
      loadTelemetry();
    } catch (err: any) {
      setBundleStatus("error");
      setBundleMsg(err?.response?.data?.message || err?.message || "Invalid FHIR R4 JSON bundle");
    }
  };

  const insurance = selectedPatient?.insurance;

  return (
    <div className="space-y-6">
      {/* Hospital Facility Overview */}
      {!loadingOrg && !org ? (
        <Card
          title="Register Your Healthcare Facility"
          subtitle="First-time hospital setup — configure your ABDM HIP/HIU organization profile"
        >
          <form onSubmit={handleCreateOrg} className="grid grid-cols-1 md:grid-cols-4 gap-3 items-end">
            <div>
              <label className="block text-xs font-medium text-slate-700 mb-1">Facility Name *</label>
              <input
                required
                value={orgName}
                onChange={(e) => setOrgName(e.target.value)}
                placeholder="Apollo Multispeciality Hospital"
                className="w-full px-3 py-2 text-xs border border-slate-300 rounded-lg"
              />
            </div>
            <div>
              <label className="block text-xs font-medium text-slate-700 mb-1">Facility Type *</label>
              <select
                value={orgType}
                onChange={(e) => setOrgType(e.target.value)}
                className="w-full px-3 py-2 text-xs border border-slate-300 rounded-lg bg-white"
              >
                <option value="hospital">Hospital</option>
                <option value="diagnostic_center">Diagnostic Lab</option>
                <option value="clinic">Clinic</option>
              </select>
            </div>
            <div>
              <label className="block text-xs font-medium text-slate-700 mb-1">ABDM HFR / Facility ID</label>
              <input
                value={abdmFacilityId}
                onChange={(e) => setAbdmFacilityId(e.target.value)}
                placeholder="IN-DL-APL-0914"
                className="w-full px-3 py-2 text-xs border border-slate-300 rounded-lg"
              />
            </div>
            <div className="flex gap-2">
              <input
                value={orgCity}
                onChange={(e) => setOrgCity(e.target.value)}
                placeholder="City"
                className="flex-1 px-3 py-2 text-xs border border-slate-300 rounded-lg"
              />
              <Button type="submit" size="sm" disabled={savingOrg}>
                {savingOrg ? "Saving..." : "Save Facility"}
              </Button>
            </div>
          </form>
          {orgError && (
            <p className="mt-2 text-xs text-red-600">{orgError}</p>
          )}
        </Card>
      ) : (
        <div className="bg-white rounded-xl border border-slate-200 p-6 shadow-sm flex flex-col md:flex-row justify-between items-start md:items-center gap-4">
          <div>
            <div className="flex items-center space-x-2">
              <Building2 className="h-5 w-5 text-blue-600" />
              <h1 className="text-2xl font-bold text-slate-900">{org?.name || "Hospital Portal"}</h1>
              <Badge variant="emerald">HIP / HIU Enabled</Badge>
            </div>
            <div className="flex flex-wrap items-center gap-x-4 text-xs text-slate-500 mt-1">
              <span>
                ABDM Facility ID:{" "}
                <strong className="text-slate-800">{org?.abdm_facility_id || "Pending HFR Link"}</strong>
              </span>
              <span>•</span>
              <span>Type: {org?.organization_type || "hospital"}</span>
              <span>•</span>
              <span>Departments: {departments.length}</span>
            </div>
          </div>

          <div className="flex items-center space-x-2 bg-emerald-50 text-emerald-800 px-3 py-1.5 rounded-lg text-xs font-medium">
            <Radio className="h-4 w-4 text-emerald-600 animate-pulse" />
            <span>ABDM Gateway Live</span>
          </div>
        </div>
      )}

      {/* Target Patient Selector + Insurance Verification Banner */}
      <Card
        title="Target Patient & Insurance Coverage Check"
        subtitle="Select a patient by ABHA, Phone, or Patient ID before uploading records"
      >
        <div className="space-y-4">
          <div className="flex flex-wrap items-center gap-2">
            <div className="relative flex-1 min-w-[220px]">
              <Search className="h-4 w-4 absolute left-3 top-2.5 text-slate-400" />
              <input
                type="text"
                value={patientQuery}
                onChange={(e) => setPatientQuery(e.target.value)}
                onKeyDown={(e) => e.key === "Enter" && loadPatients(patientQuery)}
                placeholder="Search by ABHA, Phone, or Patient ID..."
                className="w-full pl-9 pr-3 py-1.5 text-xs border border-slate-300 rounded-lg"
              />
            </div>
            <Button size="sm" variant="outline" onClick={() => loadPatients(patientQuery)}>
              Find Patient
            </Button>
            {patients.length > 0 && (
              <select
                value={selectedPatient?.id || ""}
                onChange={(e) => setSelectedPatient(patients.find((p) => p.id === e.target.value) || null)}
                className="text-xs border border-slate-300 rounded-lg px-2.5 py-1.5 bg-white"
              >
                {patients.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.first_name} {p.last_name || ""} • {p.date_of_birth || "DOB —"} •{" "}
                    {p.abha_number || p.contact_phone || p.id.slice(0, 8)}
                  </option>
                ))}
              </select>
            )}
          </div>

          {selectedPatient && (
            <div className="p-3 rounded-lg border border-slate-200 bg-slate-50 flex flex-col gap-2 text-xs">
              <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="font-semibold text-slate-900">
                    {selectedPatient.first_name} {selectedPatient.last_name || ""}
                  </span>
                  <Badge
                    variant={
                      selectedPatient.identity_status === "staff_verified" ||
                      selectedPatient.identity_status === "abdm_verified"
                        ? "emerald"
                        : "amber"
                    }
                  >
                    {selectedPatient.identity_status === "staff_verified"
                      ? "Identity Verified"
                      : selectedPatient.identity_status === "abdm_verified"
                      ? "ABDM Verified"
                      : "Self-Reported Identity"}
                  </Badge>
                  <span className="text-slate-500">
                    DOB: {selectedPatient.date_of_birth || "—"} • ABHA: {selectedPatient.abha_number || "Not linked"}
                  </span>
                </div>
                {selectedPatient.identity_status === "self_reported" && (
                  <Button
                    size="sm"
                    variant="outline"
                    onClick={async () => {
                      await patientApi.verifyIdentity(selectedPatient.id);
                      await loadPatients(patientQuery);
                    }}
                  >
                    Verify Identity
                  </Button>
                )}
              </div>

              <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2 pt-2 border-t border-slate-200">
                {insurance ? (
                  <div className="flex flex-wrap items-center gap-2">
                    <ShieldCheck className="h-4 w-4 text-emerald-600" />
                    <span className="font-medium text-slate-800">
                      {insurance.company_name} — {insurance.plan_name}
                      {insurance.policy_number ? ` (#${insurance.policy_number})` : ""}
                    </span>
                    <Badge variant={insurance.status === "active" ? "emerald" : "rose"}>
                      {insurance.status}
                    </Badge>
                    <Badge variant={insurance.verification_status === "staff_verified" ? "blue" : "amber"}>
                      {insurance.verification_status === "staff_verified"
                        ? "Staff Verified"
                        : "Self-Reported (Verify with Payer)"}
                    </Badge>
                    {insurance.valid_until && (
                      <span className="text-[11px] text-slate-500">Valid until {insurance.valid_until}</span>
                    )}
                  </div>
                ) : (
                  <Badge variant="slate">No Insurance Policy on File</Badge>
                )}
                {insurance && insurance.verification_status !== "staff_verified" && (
                  <Button
                    size="sm"
                    variant="outline"
                    onClick={async () => {
                      await patientApi.verifyInsurance(selectedPatient.id);
                      await loadPatients(patientQuery);
                    }}
                  >
                    Verify Insurance
                  </Button>
                )}
              </div>
            </div>
          )}
        </div>
      </Card>

      {/* Main Grid */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        <div className="lg:col-span-2 space-y-6">
          {selectedPatient ? (
            <DocumentUploadCard
              patientId={selectedPatient.id}
              title="Single Record Ingestion (Verified)"
              subtitle={`Upload PDF, OCR Image, HL7 v2, CDA XML, FHIR, CSV, DOCX, or DICOM for ${selectedPatient.first_name} ${selectedPatient.last_name || ""}`}
              onSuccess={loadTelemetry}
            />
          ) : (
            <Card title="Single Record Ingestion">
              <p className="text-xs text-slate-500">Select a target patient above to upload clinical documents.</p>
            </Card>
          )}

          {selectedPatient && (
            <PrescriptionReviewQueueCard patientId={selectedPatient.id} onPromoted={loadTelemetry} />
          )}

          {/* PM-JAY / TPA Cashless Pre-Authorization Evidence Assembler */}
          <Card
            title="PM-JAY / TPA Cashless Pre-Authorization Evidence Assembler"
            subtitle="Cross-facility diagnostic proof checklist & audit-stamped provenance manifest"
          >
            {!selectedPatient ? (
              <p className="text-xs text-slate-500">Select a patient above to assemble a pre-authorization dossier.</p>
            ) : (
              <div className="space-y-3 text-xs">
                <div className="flex flex-wrap items-center gap-2">
                  <select
                    value={preAuthIcd10}
                    onChange={(e) => setPreAuthIcd10(e.target.value)}
                    className="px-2.5 py-1.5 border border-slate-300 rounded-md bg-white"
                  >
                    <option value="I21">I21 — Acute Coronary Syndrome / PTCA</option>
                    <option value="H25">H25 — Cataract Phacoemulsification</option>
                    <option value="N18">N18 — CKD / Maintenance Hemodialysis</option>
                    <option value="S72">S72 — Orthopaedic Trauma Fixation</option>
                  </select>
                  <Button
                    size="sm"
                    variant="outline"
                    disabled={checkingPreAuth}
                    onClick={async () => {
                      setCheckingPreAuth(true);
                      try {
                        const res = await fhirApi.checkPreAuth(selectedPatient.id, preAuthIcd10, org?.id);
                        setPreAuthResult(res.data?.data || res.data);
                      } finally {
                        setCheckingPreAuth(false);
                      }
                    }}
                  >
                    <FileCheck2 className="h-3.5 w-3.5 mr-1" />
                    {checkingPreAuth ? "Checking..." : "Check Pre-Auth Gaps"}
                  </Button>
                  <Button
                    size="sm"
                    disabled={exportingPreAuth}
                    onClick={async () => {
                      setExportingPreAuth(true);
                      try {
                        const res = await fhirApi.exportPreAuth(selectedPatient.id, preAuthIcd10, org?.id);
                        setPreAuthResult(res.data?.data || res.data);
                      } finally {
                        setExportingPreAuth(false);
                      }
                    }}
                  >
                    {exportingPreAuth ? "Exporting..." : "Export Audit-Stamped Dossier"}
                  </Button>
                </div>

                {preAuthResult && (
                  <div className="p-3 bg-slate-50 border border-slate-200 rounded-lg space-y-2.5">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="font-semibold text-slate-900">{preAuthResult.package_name}</div>
                      <div className="flex items-center gap-2">
                        <Badge variant={preAuthResult.ready_for_submission ? "emerald" : "amber"}>
                          Readiness: {preAuthResult.readiness_score_pct}%
                        </Badge>
                        <Badge variant={preAuthResult.insurance_verification_status === "staff_verified" ? "blue" : "amber"}>
                          Insurance: {preAuthResult.insurance_verification_status}
                        </Badge>
                      </div>
                    </div>
                    <div className="space-y-1">
                      {(preAuthResult.checklist || []).map((item: any) => (
                        <div key={item.key} className="flex items-center justify-between bg-white p-2 rounded border border-slate-200">
                          <span className="font-medium text-slate-800">{item.label}</span>
                          <Badge
                            variant={
                              item.status === "hospital_verified"
                                ? "emerald"
                                : item.status === "patient_self_uploaded"
                                ? "amber"
                                : "rose"
                            }
                          >
                            {item.status}
                          </Badge>
                        </div>
                      ))}
                    </div>
                    {preAuthResult.provenance_manifest?.manifest_sha256 && (
                      <div className="text-[11px] font-mono text-slate-600 bg-white p-2 rounded border border-slate-200 break-all">
                        Manifest SHA-256: {preAuthResult.provenance_manifest.manifest_sha256}
                      </div>
                    )}
                  </div>
                )}
              </div>
            )}
          </Card>

          {/* Multi-File Batch Ingestion */}
          <Card
            title="Multi-File Batch Ingestion"
            subtitle="Upload multiple lab reports or clinical records for the selected patient with per-file identity verification"
          >
            <div className="space-y-3">
              <input
                type="file"
                multiple
                accept=".pdf,.jpg,.jpeg,.png,.tiff,.tif,.webp,.json,.xml,.hl7,.csv,.docx,.txt,.rtf,.dcm"
                onChange={(e) => {
                  setBatchFiles(Array.from(e.target.files || []));
                  setBatchResults([]);
                }}
                className="text-xs text-slate-600"
              />
              <Button
                size="sm"
                disabled={!selectedPatient || batchFiles.length === 0 || batchRunning}
                onClick={handleBatchUpload}
              >
                <UploadCloud className="h-4 w-4 mr-1.5" />
                {batchRunning ? "Processing Batch..." : `Ingest ${batchFiles.length} File(s)`}
              </Button>
              {batchResults.length > 0 && (
                <div className="divide-y divide-slate-100 border border-slate-200 rounded-lg">
                  {batchResults.map((r, i) => (
                    <div key={i} className="p-2.5 flex items-center justify-between text-xs">
                      <span className="font-medium text-slate-800">{r.name}</span>
                      <div className="flex items-center space-x-2">
                        <span className="text-[11px] text-slate-500">{r.detail}</span>
                        <Badge variant={r.status === "verified" ? "emerald" : "rose"}>{r.status}</Badge>
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </Card>

          {/* Real Bulk FHIR R4 Bundle Ingestion */}
          <Card
            title="Bulk FHIR R4 Bundle Ingestion"
            subtitle="Dual-storage ingestion: JSONB in PostgreSQL fhir_schema + Raw Bundle in MinIO S3"
          >
            <div className="space-y-4">
              <textarea
                rows={7}
                value={bundleText}
                onChange={(e) => setBundleText(e.target.value)}
                placeholder={sampleBundle}
                className="w-full p-3 font-mono text-xs border border-slate-300 rounded-lg bg-slate-50/50"
              />
              <div className="flex items-center justify-between">
                <Button size="sm" variant="outline" onClick={() => setBundleText(sampleBundle)}>
                  Load Sample Bundle
                </Button>
                <Button size="sm" onClick={handleBundleUpload} disabled={bundleStatus === "ingesting"}>
                  <UploadCloud className="h-4 w-4 mr-1.5" />
                  {bundleStatus === "ingesting" ? "Ingesting..." : "Validate & Ingest Bundle"}
                </Button>
              </div>
              {bundleStatus === "success" && (
                <div className="p-3 bg-emerald-50 text-emerald-900 border border-emerald-200 rounded-lg text-xs flex items-center space-x-2">
                  <CheckCircle2 className="h-4 w-4 text-emerald-600" />
                  <span>{bundleMsg}</span>
                </div>
              )}
              {bundleStatus === "error" && (
                <div className="p-3 bg-rose-50 text-rose-900 border border-rose-200 rounded-lg text-xs flex items-center space-x-2">
                  <AlertTriangle className="h-4 w-4 text-rose-600" />
                  <span>{bundleMsg}</span>
                </div>
              )}
            </div>
          </Card>
        </div>

        {/* Right Col: Live Telemetry & Departments */}
        <div className="space-y-6">
          <Card title="Live Ingestion Telemetry">
            <div className="space-y-3 text-xs">
              <div className="flex justify-between items-center pb-2 border-b">
                <span className="text-slate-500">Total Bundles / Documents</span>
                <span className="font-bold text-slate-800">{stats?.total_bundles ?? 0}</span>
              </div>
              <div className="flex justify-between items-center pb-2 border-b">
                <span className="text-slate-500">Total FHIR Resources</span>
                <span className="font-bold text-slate-800">{stats?.total_resources ?? 0}</span>
              </div>
              <div className="flex justify-between items-center">
                <span className="text-slate-500">Unique Patients</span>
                <span className="font-bold text-slate-800">{stats?.total_patients ?? 0}</span>
              </div>
            </div>
          </Card>

          <Card title="Recent Ingestions">
            {recentBundles.length === 0 ? (
              <p className="text-xs text-slate-500">No bundles ingested yet.</p>
            ) : (
              <div className="divide-y divide-slate-100 text-xs">
                {recentBundles.map((b: any) => (
                  <div key={b.id} className="py-2 flex justify-between items-center">
                    <div>
                      <div className="font-medium text-slate-800">{b.bundle_type || "fhir"}</div>
                      <div className="text-[11px] text-slate-400">{b.resource_count} resources</div>
                    </div>
                    <Badge variant={b.status === "completed" ? "emerald" : "amber"}>{b.status}</Badge>
                  </div>
                ))}
              </div>
            )}
          </Card>

          <Card title="Active Departments">
            <div className="space-y-2">
              {departments.map((dept: any) => (
                <div key={dept.id} className="flex justify-between items-center text-xs p-2 rounded bg-slate-50">
                  <span className="font-medium text-slate-800">{dept.name}</span>
                  <Badge variant="blue">{dept.is_active ? "Active" : "Inactive"}</Badge>
                </div>
              ))}
              {org && (
                <form onSubmit={handleAddDepartment} className="flex gap-1.5 pt-2">
                  <input
                    value={newDeptName}
                    onChange={(e) => setNewDeptName(e.target.value)}
                    placeholder="Add department..."
                    className="flex-1 px-2.5 py-1.5 text-xs border border-slate-300 rounded-md"
                  />
                  <Button type="submit" size="sm" variant="outline">
                    <Plus className="h-3.5 w-3.5" />
                  </Button>
                </form>
              )}
            </div>
          </Card>
        </div>
      </div>
    </div>
  );
}
