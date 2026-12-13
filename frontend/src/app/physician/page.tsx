"use client";

import React, { useEffect, useState } from "react";
import { useAuth } from "@/lib/auth";
import { clinicalApi, fhirApi, graphragApi, patientApi } from "@/lib/api";
import { mapPatientFhirResources } from "@/lib/labUtils";
import { Card } from "@/components/ui/Card";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { DocumentUploadCard } from "@/components/DocumentUploadCard";
import { LabTrendsSection, LabObservationItem } from "@/components/LabTrendsSection";
import { PhysicianActionsPanel } from "@/components/PhysicianActionsPanel";
import { PrescriptionReviewQueueCard } from "@/components/PrescriptionReviewQueueCard";
import {
  Search,
  Sparkles,
  AlertTriangle,
  FileCheck2,
  CheckCircle2,
  ShieldCheck,
  Siren,
  Clock,
  RefreshCw,
} from "lucide-react";

interface PatientSummary {
  id: string;
  first_name: string;
  last_name?: string;
  date_of_birth?: string;
  gender?: string;
  abha_number?: string;
  abha_address?: string;
  contact_phone?: string;
  identity_status?: string;
  insurance?: {
    company_name: string;
    plan_name: string;
    policy_number?: string;
    status: string;
    verification_status?: string;
    valid_until?: string;
  } | null;
}

export default function PhysicianPortalPage() {
  const { user } = useAuth();
  const [patients, setPatients] = useState<PatientSummary[]>([]);
  const [activePatient, setActivePatient] = useState<PatientSummary | null>(null);
  const [searchQuery, setSearchQuery] = useState("");
  const [loadingPatients, setLoadingPatients] = useState(false);

  const [liveDocs, setLiveDocs] = useState<any[]>([]);
  const [liveLabs, setLiveLabs] = useState<LabObservationItem[]>([]);
  const [verifyingId, setVerifyingId] = useState<string | null>(null);
  const [backendConflicts, setBackendConflicts] = useState<any[]>([]);
  const [backendDuplicates, setBackendDuplicates] = useState<any[]>([]);
  const [openLoops, setOpenLoops] = useState<any[]>([]);
  const [derivedEgfr, setDerivedEgfr] = useState<any>(null);
  const [velocityAlerts, setVelocityAlerts] = useState<any[]>([]);
  const [resolvingEntities, setResolvingEntities] = useState(false);

  const [resolvedConflicts, setResolvedConflicts] = useState<Record<string, { note: string; resolvedAt: string }>>({});
  const [resolutionNotes, setResolutionNotes] = useState<Record<string, string>>({});
  const [resolutionErrors, setResolutionErrors] = useState<Record<string, string>>({});

  const [selectedSpecialty, setSelectedSpecialty] = useState("general");
  const [summaryProfile, setSummaryProfile] = useState<"standard" | "opd_30sec">("opd_30sec");
  const [opdSections, setOpdSections] = useState<Array<{ title: string; items: string[] }>>([]);
  const [erCard, setErCard] = useState<any>(null);
  const [showBreakGlassModal, setShowBreakGlassModal] = useState(false);
  const [breakGlassReason, setBreakGlassReason] = useState("");
  const [breakGlassActiveReason, setBreakGlassActiveReason] = useState<string | undefined>(undefined);
  const [breakGlassLoading, setBreakGlassLoading] = useState(false);

  const [queryInput, setQueryInput] = useState("");
  const [qaAnswer, setQaAnswer] = useState<string | null>(null);
  const [assistantAnswer, setAssistantAnswer] = useState<string | null>(null);
  const [citations, setCitations] = useState<any[]>([]);
  const [synthesizing, setSynthesizing] = useState(false);
  const [askingAi, setAskingAi] = useState(false);

  const loadPatients = async (q?: string) => {
    setLoadingPatients(true);
    try {
      const res = await patientApi.listPatients(q);
      const list: PatientSummary[] = res.data?.data || [];
      setPatients(list);
      if (list.length > 0 && (!activePatient || !list.some((p) => p.id === activePatient.id))) {
        setActivePatient(list[0]);
      } else if (list.length === 0) {
        setActivePatient(null);
      }
    } catch {
      setPatients([]);
    } finally {
      setLoadingPatients(false);
    }
  };

  const loadSelectedPatientResources = async (patientId: string) => {
    try {
      const res = await fhirApi.listPatientResources(patientId);
      const resources = res.data?.data?.resources || [];
      const { docs, observations } = mapPatientFhirResources(resources);
      setLiveDocs(docs);
      setLiveLabs(observations);
    } catch {
      setLiveDocs([]);
      setLiveLabs([]);
    }

    try {
      const [cRes, dRes, mRes, labRes] = await Promise.allSettled([
        clinicalApi.listConflicts(patientId),
        clinicalApi.listDuplicates(patientId, "pending"),
        clinicalApi.listMissingData(patientId, "open"),
        clinicalApi.getLabIntelligence(patientId),
      ]);
      if (cRes.status === "fulfilled") setBackendConflicts(cRes.value.data?.data?.conflicts || []);
      if (dRes.status === "fulfilled") setBackendDuplicates(dRes.value.data?.data?.duplicates || []);
      if (mRes.status === "fulfilled") setOpenLoops(mRes.value.data?.data?.alerts || []);
      if (labRes.status === "fulfilled") {
        const ldata = labRes.value.data?.data || {};
        setDerivedEgfr(ldata.derived_egfr || null);
        setVelocityAlerts(ldata.velocity_alerts || []);
      }
    } catch {
      // keep silent if clinical service unavailable
    }
  };

  const handleSyncClinicalEntities = async () => {
    if (!activePatient) return;
    setResolvingEntities(true);
    try {
      await clinicalApi.resolveEntities(activePatient.id);
      await loadSelectedPatientResources(activePatient.id);
    } finally {
      setResolvingEntities(false);
    }
  };

  useEffect(() => {
    if (!user || user.role !== "physician") return;
    loadPatients();
  }, [user]);

  useEffect(() => {
    if (activePatient?.id) {
      loadSelectedPatientResources(activePatient.id);
      setQaAnswer(null);
      setAssistantAnswer(null);
      setOpdSections([]);
      setErCard(null);
      setBreakGlassActiveReason(undefined);
      setCitations([]);
      setResolvedConflicts({});
      setResolutionNotes({});
      setResolutionErrors({});
    }
  }, [activePatient?.id]);

  const handleVerifyDoc = async (bundleId: string) => {
    if (!bundleId || !activePatient) return;
    setVerifyingId(bundleId);
    try {
      await fhirApi.verifyDocument(bundleId);
      await loadSelectedPatientResources(activePatient.id);
    } finally {
      setVerifyingId(null);
    }
  };

  const buildLocalSummaryFallback = () => {
    const flagged = liveLabs.filter((l) => l.status === "High" || l.status === "Low");
    if (liveLabs.length === 0 && liveDocs.length === 0) {
      return "No clinical documents have been ingested for this patient yet. Upload a lab report or FHIR bundle to synthesize longitudinal context.";
    }
    const flaggedText =
      flagged.length > 0
        ? `Flagged out-of-range (${flagged.length}): ${flagged
            .slice(0, 6)
            .map((f) => `${f.test} ${f.latest} (${f.status}, ref ${f.normal})`)
            .join("; ")}.`
        : "All extracted lab parameters are within reference range.";
    return `Clinical Context (${selectedSpecialty}): Reviewed ${liveDocs.length} document(s) and ${liveLabs.length} observation(s) for ${patientFullName}. ${flaggedText}`;
  };

  const handleRunGraphRAG = async () => {
    if (!activePatient) return;
    setSynthesizing(true);
    try {
      const res = await graphragApi.summarize(
        activePatient.id,
        selectedSpecialty,
        summaryProfile,
        breakGlassActiveReason
      );
      const raw: any = res.data;
      const data = raw?.data || raw;
      const isMock = data?.is_mock || data?.llm_model === "mock-clinical-synthesizer";
      const isDegraded = Boolean(data?.degraded);
      const text = data?.summary_text || data?.summary || data?.answer;
      setOpdSections(data?.opd_sections || []);
      if (isMock && (!data?.opd_sections || data.opd_sections.length === 0)) {
        setQaAnswer(`[Local Lab Fallback — Mock/Unavailable LLM] ${buildLocalSummaryFallback()}`);
        setCitations([]);
      } else {
        setQaAnswer(isDegraded ? `[Degraded Context] ${text}` : text);
        setCitations(data?.citations || []);
      }
    } catch {
      setOpdSections([]);
      setQaAnswer(`[Offline Fallback — GraphRAG Unavailable] ${buildLocalSummaryFallback()}`);
      setCitations([]);
    } finally {
      setSynthesizing(false);
    }
  };

  const handleInvokeBreakGlass = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!activePatient || !breakGlassReason.trim()) return;
    setBreakGlassLoading(true);
    try {
      const reason = breakGlassReason.trim();
      setBreakGlassActiveReason(reason);
      const res = await graphragApi.summarize(activePatient.id, "emergency", "er_5sec", reason);
      const raw: any = res.data;
      const data = raw?.data || raw;
      setErCard(data?.er_card || null);
      setShowBreakGlassModal(false);
    } finally {
      setBreakGlassLoading(false);
    }
  };

  const handleAskQuestion = async () => {
    if (!activePatient || !queryInput.trim()) return;
    setAskingAi(true);
    try {
      const res = await graphragApi.query(
        activePatient.id,
        queryInput.trim(),
        selectedSpecialty,
        breakGlassActiveReason
      );
      const raw: any = res.data;
      const data = raw?.data || raw;
      const isMock = data?.is_mock || data?.llm_model === "mock-clinical-synthesizer";
      const isDegraded = Boolean(data?.degraded);
      const text = data?.answer;
      if (isMock || !text) {
        setAssistantAnswer(`[Local Lab Fallback — Mock/Unavailable LLM] ${buildLocalSummaryFallback()}`);
      } else {
        setAssistantAnswer(isDegraded ? `[Degraded Context] ${text}` : text);
      }
    } catch {
      setAssistantAnswer(buildLocalSummaryFallback());
    } finally {
      setAskingAi(false);
    }
  };

  const patientFullName = activePatient
    ? `${activePatient.first_name} ${activePatient.last_name || ""}`.trim()
    : "No Patient Found";

  // Detect true cross-hospital / cross-report conflicts (same test across different facilities or conflicting statuses)
  const crossHospitalConflicts = React.useMemo(() => {
    const byTest = new Map<string, LabObservationItem[]>();
    for (const lab of liveLabs) {
      const key = lab.test.trim().toLowerCase();
      const arr = byTest.get(key) || [];
      arr.push(lab);
      byTest.set(key, arr);
    }
    const conflicts: Array<{
      id: string;
      title: string;
      summary: string;
    }> = [];
    for (const [, items] of Array.from(byTest.entries())) {
      if (items.length < 2) continue;
      const facilities = new Set(items.map((i) => (i.facility || "").toLowerCase()));
      const values = new Set(items.map((i) => i.latest.toLowerCase()));
      const statuses = new Set(items.map((i) => i.status));
      if (facilities.size > 1 && (values.size > 1 || statuses.size > 1)) {
        conflicts.push({
          id: `conflict-${items[0].test.toLowerCase()}`,
          title: `${items[0].test} Discrepancy`,
          summary: items
            .slice(0, 3)
            .map((i) => `${i.latest} (${i.status}) at ${i.facility || "Unknown"} on ${i.date}`)
            .join(" vs "),
        });
      }
    }
    return conflicts;
  }, [liveLabs]);

  const handleResolveConflict = async (conflictId: string, isBackendRecord = false) => {
    const note = (resolutionNotes[conflictId] || "").trim();
    if (!note) {
      setResolutionErrors((prev) => ({
        ...prev,
        [conflictId]: "A clinical resolution note is required before resolving.",
      }));
      return;
    }
    setResolutionErrors((prev) => ({ ...prev, [conflictId]: "" }));
    if (isBackendRecord) {
      try {
        await clinicalApi.resolveConflict(conflictId, { resolved_note: note }, note);
        if (activePatient) await loadSelectedPatientResources(activePatient.id);
      } catch (err: any) {
        setResolutionErrors((prev) => ({
          ...prev,
          [conflictId]: err?.response?.data?.message || "Failed to persist resolution",
        }));
        return;
      }
    }
    setResolvedConflicts((prev) => ({
      ...prev,
      [conflictId]: { note, resolvedAt: new Date().toLocaleTimeString() },
    }));
  };

  return (
    <div className="space-y-6">
      {/* Patient Header & Unique-ID Search */}
      <div className="bg-white rounded-xl border border-slate-200 p-5 shadow-sm flex flex-col lg:flex-row justify-between items-start lg:items-center gap-4">
        <div>
          <div className="text-xs font-semibold text-blue-600 uppercase tracking-wider">Active Patient Review</div>
          <div className="flex items-center space-x-3 mt-1">
            <h1 className="text-2xl font-bold text-slate-900">{patientFullName}</h1>
            {activePatient && <Badge variant="blue">ID: {activePatient.id.slice(0, 8)}</Badge>}
            {activePatient && (
              <Badge
                variant={
                  activePatient.identity_status === "staff_verified" ||
                  activePatient.identity_status === "abdm_verified"
                    ? "emerald"
                    : "amber"
                }
              >
                {activePatient.identity_status === "staff_verified"
                  ? "Identity Verified"
                  : activePatient.identity_status === "abdm_verified"
                  ? "ABDM Verified"
                  : "Self-Reported Identity"}
              </Badge>
            )}
          </div>
          {activePatient ? (
            <div className="space-y-1 mt-1">
              <p className="text-xs text-slate-500">
                DOB: {activePatient.date_of_birth || "—"} • Phone: {activePatient.contact_phone || "—"} • ABHA:{" "}
                {activePatient.abha_number || activePatient.abha_address || "Not linked"}
              </p>
              {activePatient.insurance ? (
                <div className="flex flex-wrap items-center gap-2 text-xs">
                  <ShieldCheck className="h-3.5 w-3.5 text-emerald-600" />
                  <span className="text-slate-700 font-medium">
                    Insurance: {activePatient.insurance.company_name} ({activePatient.insurance.plan_name})
                  </span>
                  <Badge variant={activePatient.insurance.status === "active" ? "emerald" : "rose"}>
                    {activePatient.insurance.status}
                  </Badge>
                  <Badge variant={activePatient.insurance.verification_status === "staff_verified" ? "blue" : "amber"}>
                    {activePatient.insurance.verification_status === "staff_verified"
                      ? "Staff Verified"
                      : "Self-Reported"}
                  </Badge>
                </div>
              ) : (
                <p className="text-[11px] text-slate-400">Insurance: Not on file</p>
              )}
            </div>
          ) : (
            <p className="text-xs text-slate-500 mt-1">
              Search by unique identifier (ABHA Number, ABHA Address, Phone, or Patient ID).
            </p>
          )}
        </div>

        <div className="flex flex-wrap items-center gap-2 w-full lg:w-auto">
          <div className="relative flex-1 sm:flex-initial">
            <Search className="h-4 w-4 absolute left-3 top-2.5 text-slate-400" />
            <input
              type="text"
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              onKeyDown={(e) => e.key === "Enter" && loadPatients(searchQuery)}
              placeholder="ABHA, Phone, or Patient ID..."
              className="pl-9 pr-3 py-1.5 border border-slate-300 rounded-lg text-xs w-full sm:w-60 focus:outline-none focus:ring-2 focus:ring-blue-500"
            />
          </div>
          <Button size="sm" variant="outline" onClick={() => loadPatients(searchQuery)} disabled={loadingPatients}>
            {loadingPatients ? "Searching..." : "Find Patient"}
          </Button>
          {activePatient && (
            <>
              <Button size="sm" variant="outline" onClick={handleSyncClinicalEntities} disabled={resolvingEntities}>
                <RefreshCw className={`h-3.5 w-3.5 mr-1 ${resolvingEntities ? "animate-spin" : ""}`} />
                {resolvingEntities ? "Resolving..." : "Resolve Clinical"}
              </Button>
              <Button
                size="sm"
                className="bg-rose-600 hover:bg-rose-700 text-white"
                onClick={() => setShowBreakGlassModal(true)}
              >
                <Siren className="h-3.5 w-3.5 mr-1" />
                Break-Glass ER
              </Button>
            </>
          )}
          {patients.length > 0 && (
            <select
              value={activePatient?.id || ""}
              onChange={(e) => {
                const found = patients.find((p) => p.id === e.target.value) || null;
                setActivePatient(found);
              }}
              className="text-xs border border-slate-300 rounded-lg px-2.5 py-1.5 bg-white focus:outline-none focus:ring-2 focus:ring-blue-500"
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
      </div>

      {/* Break-Glass Emergency Modal */}
      {showBreakGlassModal && activePatient && (
        <div className="fixed inset-0 z-50 bg-slate-900/50 flex items-center justify-center p-4">
          <form
            onSubmit={handleInvokeBreakGlass}
            className="bg-white rounded-xl border border-rose-300 shadow-xl max-w-md w-full p-5 space-y-4"
          >
            <div className="flex items-center space-x-2 text-rose-700 font-bold text-sm">
              <Siren className="h-5 w-5" />
              <span>Emergency Break-Glass Access ({patientFullName})</span>
            </div>
            <p className="text-xs text-slate-600">
              Break-glass bypasses consent filters for emergency stabilization, records an immutable audit event, and notifies the patient / emergency contact.
            </p>
            <textarea
              required
              rows={3}
              value={breakGlassReason}
              onChange={(e) => setBreakGlassReason(e.target.value)}
              placeholder="Mandatory clinical justification (e.g. Unconscious trauma arrival in ER, suspected ACS)..."
              className="w-full px-3 py-2 text-xs border border-slate-300 rounded-lg"
            />
            <div className="flex justify-end gap-2">
              <Button type="button" size="sm" variant="outline" onClick={() => setShowBreakGlassModal(false)}>
                Cancel
              </Button>
              <Button type="submit" size="sm" className="bg-rose-600 hover:bg-rose-700 text-white" disabled={breakGlassLoading}>
                {breakGlassLoading ? "Generating ER Card..." : "Invoke Break-Glass & Load ER Card"}
              </Button>
            </div>
          </form>
        </div>
      )}

      {/* 5-Second ER Golden-Hour Card */}
      {erCard && (
        <Card
          title="5-Second ER Golden-Hour Card (Break-Glass Active)"
          subtitle={`Audited Emergency Justification: ${breakGlassActiveReason || "ER Access"}`}
        >
          <div className="grid grid-cols-1 md:grid-cols-5 gap-3 text-xs">
            <div className="p-3 bg-rose-50 border border-rose-200 rounded-lg">
              <div className="text-[11px] font-semibold text-rose-700 uppercase">Blood Group</div>
              <div className="text-lg font-bold text-rose-900 mt-1">{erCard.blood_group || "Unknown"}</div>
            </div>
            <div className="p-3 bg-amber-50 border border-amber-200 rounded-lg">
              <div className="text-[11px] font-semibold text-amber-800 uppercase">Anticoagulants / Insulin</div>
              <div className="mt-1 font-medium text-amber-950">
                {(erCard.active_anticoagulants_and_insulin || []).join(", ") || "None recorded"}
              </div>
            </div>
            <div className="p-3 bg-rose-50 border border-rose-200 rounded-lg">
              <div className="text-[11px] font-semibold text-rose-700 uppercase">Drug Allergies</div>
              <div className="mt-1 font-medium text-rose-950">
                {(erCard.drug_allergies || []).join(", ") || "None documented"}
              </div>
            </div>
            <div className="p-3 bg-blue-50 border border-blue-200 rounded-lg">
              <div className="text-[11px] font-semibold text-blue-700 uppercase">Renal (Cr / eGFR)</div>
              <div className="mt-1 font-medium text-blue-950">{erCard.latest_renal_function || "Not recorded"}</div>
            </div>
            <div className="p-3 bg-slate-50 border border-slate-200 rounded-lg">
              <div className="text-[11px] font-semibold text-slate-600 uppercase">Implanted Devices</div>
              <div className="mt-1 font-medium text-slate-900">
                {(erCard.implanted_devices || []).join(", ") || "None documented"}
              </div>
            </div>
          </div>
        </Card>
      )}

      {/* Main Grid */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        <div className="lg:col-span-2 space-y-6">
          {activePatient && (
            <DocumentUploadCard
              patientId={activePatient.id}
              title="Upload Patient Clinical Record"
              subtitle={`Ingest PDF, image (OCR), FHIR, HL7 v2, CDA XML, CSV, DOCX, or DICOM into ${patientFullName}'s verified record`}
              onSuccess={() => loadSelectedPatientResources(activePatient.id)}
            />
          )}

          {liveLabs.length > 0 ? (
            <LabTrendsSection
              observations={liveLabs}
              isLive
              derivedEgfr={derivedEgfr}
              velocityAlerts={velocityAlerts}
            />
          ) : (
            <Card
              title="Patient Lab Results"
              subtitle="Live observations extracted from patient and clinician uploads"
            >
              <p className="text-xs text-slate-500">No lab observations found for {patientFullName} yet.</p>
            </Card>
          )}

          {activePatient && (
            <PrescriptionReviewQueueCard
              patientId={activePatient.id}
              onPromoted={() => loadSelectedPatientResources(activePatient.id)}
            />
          )}

          {/* Document Verification Queue */}
          <Card
            title="Clinical Documents & Verification Queue"
            subtitle="Review and verify patient-uploaded reports before clinical sign-off"
          >
            {liveDocs.length === 0 ? (
              <p className="text-xs text-slate-500">No documents uploaded for this patient yet.</p>
            ) : (
              <div className="divide-y divide-slate-100">
                {liveDocs.map((doc, idx) => (
                  <div
                    key={doc.bundleId || idx}
                    className="py-3 flex flex-col sm:flex-row sm:items-center justify-between gap-3"
                  >
                    <div className="space-y-1">
                      <div className="flex items-center space-x-2">
                        <span className="text-xs font-semibold text-slate-900">
                          {doc.date} • {doc.facility}
                        </span>
                        <Badge variant={doc.clinicianVerified ? "emerald" : "amber"}>
                          {doc.clinicianVerified ? "Clinician Verified" : "Pending Review"}
                        </Badge>
                      </div>
                      <p className="text-xs text-slate-600">{doc.details}</p>
                    </div>
                    {!doc.clinicianVerified && doc.bundleId ? (
                      <Button
                        size="sm"
                        variant="outline"
                        disabled={verifyingId === doc.bundleId}
                        onClick={() => handleVerifyDoc(doc.bundleId)}
                      >
                        <ShieldCheck className="h-3.5 w-3.5 mr-1 text-emerald-600" />
                        {verifyingId === doc.bundleId ? "Verifying..." : "Mark Verified"}
                      </Button>
                    ) : (
                      <span className="inline-flex items-center text-xs text-emerald-700 font-medium">
                        <CheckCircle2 className="h-4 w-4 mr-1" />
                        Verified
                      </span>
                    )}
                  </div>
                ))}
              </div>
            )}
          </Card>

          <Card
            title="GraphRAG Longitudinal Clinical Synthesizer"
            subtitle="Multi-hop graph traversal and semantic vector retrieval across hospital networks"
            action={
              <div className="flex items-center space-x-2">
                <select
                  value={summaryProfile}
                  onChange={(e) => setSummaryProfile(e.target.value as "standard" | "opd_30sec")}
                  className="text-xs border border-slate-300 rounded-md px-2 py-1 bg-white focus:outline-none"
                >
                  <option value="opd_30sec">30-Sec OPD Brief</option>
                  <option value="standard">Full Specialty Summary</option>
                </select>
                <select
                  value={selectedSpecialty}
                  onChange={(e) => setSelectedSpecialty(e.target.value)}
                  className="text-xs border border-slate-300 rounded-md px-2 py-1 bg-white focus:outline-none"
                >
                  <option value="general">General Medicine</option>
                  <option value="endocrinology">Endocrinology & Diabetes</option>
                  <option value="cardiology">Cardiology</option>
                  <option value="nephrology">Nephrology</option>
                </select>
                <Button size="sm" onClick={handleRunGraphRAG} disabled={synthesizing || !activePatient}>
                  <Sparkles className="h-3.5 w-3.5 mr-1" />
                  {synthesizing ? "Synthesizing..." : "Synthesize Context"}
                </Button>
              </div>
            }
          >
            <div className="space-y-4">
              {opdSections.length > 0 && (
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                  {opdSections.map((sec, idx) => (
                    <div key={idx} className="p-3 bg-slate-50 border border-slate-200 rounded-lg space-y-1.5 text-xs">
                      <div className="font-bold text-slate-900">{sec.title}</div>
                      <ul className="list-disc pl-4 space-y-0.5 text-slate-700">
                        {sec.items.map((item, j) => (
                          <li key={j}>{item}</li>
                        ))}
                      </ul>
                    </div>
                  ))}
                </div>
              )}
              <div className="p-4 bg-slate-50 border border-slate-200 rounded-lg text-xs leading-relaxed text-slate-800 whitespace-pre-wrap">
                {qaAnswer || (
                  <span className="text-slate-400 italic">
                    Click &quot;Synthesize Context&quot; to run GraphRAG across ingested records and lab findings for{" "}
                    {patientFullName}.
                  </span>
                )}
              </div>
              {qaAnswer && (citations.length > 0 || liveDocs.length > 0) && (
                <div className="space-y-2 pt-1">
                  <h4 className="text-xs font-bold text-slate-900 uppercase tracking-wider flex items-center space-x-1.5">
                    <FileCheck2 className="h-3.5 w-3.5 text-blue-600" />
                    <span>Evidence Citations &amp; Source Provenance</span>
                  </h4>
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-2 text-xs">
                    {(citations.length > 0
                      ? citations.map((c: any) => ({
                          title: c.display_name || c.source_type,
                          subtitle: c.evidence,
                        }))
                      : liveDocs.slice(0, 4).map((d) => ({
                          title: d.filename,
                          subtitle: `${d.date} • ${d.rawFacility}`,
                        }))
                    ).map((item, i) => (
                      <div key={i} className="p-2.5 rounded border border-blue-100 bg-blue-50/50">
                        <div className="font-semibold text-blue-900">{item.title}</div>
                        <div className="text-[11px] text-blue-700 mt-0.5">{item.subtitle}</div>
                      </div>
                    ))}
                  </div>
                </div>
              )}
            </div>
          </Card>

          <Card
            title="Physician AI Query Assistant"
            subtitle="Ask ad-hoc clinical questions grounded strictly in patient data"
          >
            <div className="space-y-3">
              <div className="flex gap-2">
                <input
                  type="text"
                  value={queryInput}
                  onChange={(e) => setQueryInput(e.target.value)}
                  onKeyDown={(e) => e.key === "Enter" && handleAskQuestion()}
                  placeholder="e.g. Summarize out-of-range hematology or lipid parameters..."
                  className="flex-1 px-3 py-2 border border-slate-300 rounded-lg text-xs focus:outline-none focus:ring-2 focus:ring-blue-500"
                />
                <Button size="sm" onClick={handleAskQuestion} disabled={askingAi || !activePatient}>
                  {askingAi ? "Asking..." : "Ask GraphRAG"}
                </Button>
              </div>
              {assistantAnswer && (
                <div className="p-3 bg-blue-50/60 border border-blue-200 rounded-lg text-xs leading-relaxed text-slate-800">
                  {assistantAnswer}
                </div>
              )}
            </div>
          </Card>
        </div>

        {/* Right Col: Cross-Hospital Conflicts & Clinical Actions */}
        <div className="space-y-6">
          <Card title="Cross-Hospital Conflicts" subtitle="Persisted & live conflicting values across facilities">
            <div className="space-y-3">
              {backendConflicts.map((c) => {
                const isResolved = c.status === "resolved" || Boolean(resolvedConflicts[c.id]);
                const errMsg = resolutionErrors[c.id];
                return (
                  <div
                    key={c.id}
                    className={`p-3 rounded-lg border text-xs space-y-2 ${
                      isResolved ? "bg-slate-50 border-slate-200 text-slate-600" : "bg-rose-50 border-rose-200 text-rose-900"
                    }`}
                  >
                    <div className="flex items-center justify-between">
                      <div className="flex items-center space-x-1.5 font-bold">
                        <AlertTriangle className={`h-4 w-4 ${isResolved ? "text-slate-400" : "text-rose-600"}`} />
                        <span>{c.conflict_type?.toUpperCase()}: {c.field_name}</span>
                      </div>
                      <Badge variant={isResolved ? "emerald" : "rose"}>{isResolved ? "Resolved" : c.severity}</Badge>
                    </div>
                    <p className="text-[11px] leading-tight">{c.description}</p>
                    {!isResolved && (
                      <div className="space-y-1.5 pt-1">
                        <textarea
                          rows={2}
                          value={resolutionNotes[c.id] || ""}
                          onChange={(e) => {
                            setResolutionNotes((prev) => ({ ...prev, [c.id]: e.target.value }));
                            if (errMsg) setResolutionErrors((prev) => ({ ...prev, [c.id]: "" }));
                          }}
                          placeholder="Clinical resolution note (persisted to clinical-service)..."
                          className="w-full px-2 py-1.5 text-[11px] bg-white border border-rose-300 rounded"
                        />
                        {errMsg && <p className="text-[11px] text-rose-700 font-medium">{errMsg}</p>}
                        <Button type="button" size="sm" variant="outline" onClick={() => handleResolveConflict(c.id, true)}>
                          Resolve &amp; Persist
                        </Button>
                      </div>
                    )}
                  </div>
                );
              })}

              {crossHospitalConflicts.length > 0 ? (
                crossHospitalConflicts.map((conflict) => {
                  const resolved = resolvedConflicts[conflict.id];
                  const errMsg = resolutionErrors[conflict.id];
                  return (
                    <div
                      key={conflict.id}
                      className={`p-3 rounded-lg border text-xs space-y-2 ${
                        resolved
                          ? "bg-slate-50 border-slate-200 text-slate-600"
                          : "bg-amber-50 border-amber-200 text-amber-900"
                      }`}
                    >
                      <div className="flex items-center justify-between">
                        <div className="flex items-center space-x-1.5 font-bold">
                          <AlertTriangle className={`h-4 w-4 ${resolved ? "text-slate-400" : "text-amber-600"}`} />
                          <span>{conflict.title}</span>
                        </div>
                        {resolved && <Badge variant="emerald">Resolved</Badge>}
                      </div>
                      <p className="text-[11px] leading-tight">{conflict.summary}</p>
                      {resolved ? (
                        <div className="text-[11px] text-emerald-800 bg-emerald-50 border border-emerald-200 rounded p-2">
                          <strong>Resolution Note:</strong> {resolved.note} ({resolved.resolvedAt})
                        </div>
                      ) : (
                        <div className="space-y-1.5 pt-1">
                          <textarea
                            rows={2}
                            value={resolutionNotes[conflict.id] || ""}
                            onChange={(e) => {
                              setResolutionNotes((prev) => ({ ...prev, [conflict.id]: e.target.value }));
                              if (errMsg) setResolutionErrors((prev) => ({ ...prev, [conflict.id]: "" }));
                            }}
                            placeholder="Mandatory clinical resolution note..."
                            className="w-full px-2 py-1.5 text-[11px] bg-white border border-amber-300 rounded focus:outline-none focus:ring-1 focus:ring-amber-500"
                          />
                          {errMsg && <p className="text-[11px] text-rose-700 font-medium">{errMsg}</p>}
                          <Button
                            type="button"
                            size="sm"
                            variant="outline"
                            onClick={() => handleResolveConflict(conflict.id, false)}
                          >
                            Resolve Conflict
                          </Button>
                        </div>
                      )}
                    </div>
                  );
                })
              ) : backendConflicts.length === 0 ? (
                <p className="text-xs text-slate-500">
                  No cross-hospital conflicts detected across this patient&apos;s reports.
                </p>
              ) : null}
            </div>
          </Card>

          {/* Overdue Critical Follow-Ups & Duplicate Alerts */}
          <Card title="Open Follow-Up Loops & Duplicates" subtitle="Diagnostic loop closure & duplicate entity queue">
            <div className="space-y-2.5 text-xs">
              {openLoops.length === 0 && backendDuplicates.length === 0 ? (
                <p className="text-slate-500">No pending diagnostic follow-ups or duplicate alerts.</p>
              ) : (
                <>
                  {openLoops.map((loop) => (
                    <div key={loop.id} className="p-2.5 rounded border border-amber-200 bg-amber-50 space-y-1">
                      <div className="flex items-center justify-between font-semibold text-amber-900">
                        <span className="flex items-center space-x-1">
                          <Clock className="h-3.5 w-3.5 text-amber-600" />
                          <span>{loop.expected_field || loop.data_type}</span>
                        </span>
                        <Badge variant={loop.risk_tier === "critical" ? "rose" : "amber"}>
                          {loop.risk_tier || loop.priority}
                        </Badge>
                      </div>
                      <div className="text-[11px] text-amber-800">{loop.context}</div>
                    </div>
                  ))}
                  {backendDuplicates.map((dup) => (
                    <div key={dup.id} className="p-2.5 rounded border border-blue-200 bg-blue-50 flex items-center justify-between">
                      <div>
                        <div className="font-semibold text-blue-900">
                          Duplicate {dup.resource_type} ({Math.round((dup.similarity_score || 0) * 100)}%)
                        </div>
                        <div className="text-[11px] text-blue-700">
                          {dup.is_cross_hospital ? "Cross-hospital duplicate" : "Same-facility duplicate"}
                        </div>
                      </div>
                      <Button
                        size="sm"
                        variant="outline"
                        onClick={async () => {
                          await clinicalApi.resolveDuplicate(dup.id, "merge", "Confirmed merge in Physician Portal");
                          if (activePatient) await loadSelectedPatientResources(activePatient.id);
                        }}
                      >
                        Merge
                      </Button>
                    </div>
                  ))}
                </>
              )}
            </div>
          </Card>

          {activePatient && (
            <PhysicianActionsPanel
              patientId={activePatient.id}
              patientName={patientFullName}
              abhaAddress={activePatient.abha_address}
              liveDocs={liveDocs}
              liveLabs={liveLabs}
              onRecordSaved={() => loadSelectedPatientResources(activePatient.id)}
            />
          )}
        </div>
      </div>
    </div>
  );
}
