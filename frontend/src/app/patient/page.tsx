"use client";

import React, { useEffect, useState } from "react";
import { useAuth } from "@/lib/auth";
import { abdmApi, clinicalApi, fhirApi, graphragApi, patientApi } from "@/lib/api";
import { mapPatientFhirResources } from "@/lib/labUtils";
import { Card } from "@/components/ui/Card";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { DocumentUploadCard } from "@/components/DocumentUploadCard";
import { PatientOnboardingCard } from "@/components/PatientOnboardingCard";
import { LabTrendsSection } from "@/components/LabTrendsSection";
import {
  Calendar,
  Pill,
  Activity,
  Shield,
  Bot,
  Send,
  CheckCircle2,
  AlertTriangle,
  QrCode,
  FileText,
} from "lucide-react";

export default function PatientPortalPage() {
  const { user } = useAuth();
  const [profile, setProfile] = useState<any>(null);
  const [needsOnboarding, setNeedsOnboarding] = useState(false);
  const [editingInsurance, setEditingInsurance] = useState(false);
  const [insCompany, setInsCompany] = useState("");
  const [insPlan, setInsPlan] = useState("");
  const [insPolicyNo, setInsPolicyNo] = useState("");
  const [insStatus, setInsStatus] = useState("active");
  const [insValidUntil, setInsValidUntil] = useState("");
  const [savingInsurance, setSavingInsurance] = useState(false);
  const [liveLabs, setLiveLabs] = useState<any[]>([]);
  const [liveDocs, setLiveDocs] = useState<any[]>([]);
  const [activeTab, setActiveTab] = useState<"timeline" | "meds" | "labs" | "abha" | "ai">("timeline");

  const loadPatientResources = async (patientId: string) => {
    try {
      const res = await fhirApi.listPatientResources(patientId);
      const resources = res.data?.data?.resources || [];
      const { docs: enrichedDocs, observations: obs } = mapPatientFhirResources(resources);

      setLiveLabs(obs);
      setLiveDocs(enrichedDocs);

      const meds = resources
        .filter((r: any) => r.resource_type === "MedicationRequest" || r.resource_type === "MedicationStatement")
        .map((r: any) => ({
          name: r.resource_data?.medicationCodeableConcept?.text || r.resource_data?.medicationReference?.display || "Medication",
          dose: r.resource_data?.dosageInstruction?.[0]?.text || "As prescribed",
          freq: r.resource_data?.dosageInstruction?.[0]?.timing?.code?.text || "Per regimen",
          purpose: r.resource_data?.reasonCode?.[0]?.text || "Clinical care",
          status: r.resource_data?.status || "Active",
          reviewState: r.resource_data?.reviewState || "verified",
          sourceTrust: r.resource_data?.sourceTrust || "hospital_verified",
        }));
      setLiveMeds(meds);
      if (meds.length > 0) {
        try {
          const safetyRes = await clinicalApi.checkMedicationSafety(meds.map((m: any) => m.name), [], patientId);
          setMedSafety(safetyRes.data?.data || null);
        } catch {
          setMedSafety(null);
        }
      }
    } catch {
      setLiveLabs([]);
      setLiveDocs([]);
      setLiveMeds([]);
    }
  };

  const [liveMeds, setLiveMeds] = useState<Array<{ name: string; dose: string; freq: string; purpose: string; status: string; reviewState?: string; sourceTrust?: string }>>([]);
  const [medSafety, setMedSafety] = useState<{ alerts: any[]; decomposed_medications: Record<string, any[]> } | null>(null);
  const [vernacularLang, setVernacularLang] = useState<"hi" | "mr" | "ta" | "bn" | "te" | "en">("hi");
  const [vernacularResult, setVernacularResult] = useState<any>(null);
  const [loadingVernacular, setLoadingVernacular] = useState(false);

  const [consents, setConsents] = useState<any[]>([]);
  const [caregivers, setCaregivers] = useState<any[]>([]);
  const [caregiverUserId, setCaregiverUserId] = useState("");
  const [caregiverRel, setCaregiverRel] = useState("family_caregiver");
  const [caregiverDays, setCaregiverDays] = useState(30);
  const [stigmaExclusions, setStigmaExclusions] = useState<string[]>(["mental_health"]);
  const [consentDateFrom, setConsentDateFrom] = useState("");
  const [consentDateTo, setConsentDateTo] = useState("");
  const [consentPurpose, setConsentPurpose] = useState("Routine Care Sharing");

  const loadConsents = async (patientId: string) => {
    try {
      const [pRes, aRes, cRes] = await Promise.allSettled([
        patientApi.listConsents(),
        abdmApi.listConsents(patientId),
        patientApi.listCaregiverDelegations(),
      ]);
      const pItems = pRes.status === "fulfilled" ? (pRes.value.data?.data || []) : [];
      const aItems = aRes.status === "fulfilled" ? (Array.isArray(aRes.value.data) ? aRes.value.data : (aRes.value.data as any)?.data || []) : [];
      const cgItems = cRes.status === "fulfilled" ? (cRes.value.data?.data || []) : [];
      setConsents([...pItems, ...aItems]);
      setCaregivers(cgItems);
    } catch {
      setConsents([]);
      setCaregivers([]);
    }
  };

  const handleLoadVernacular = async (lang: "hi" | "mr" | "ta" | "bn" | "te" | "en" = vernacularLang) => {
    if (!profile?.id) return;
    setLoadingVernacular(true);
    try {
      const res = await graphragApi.explainVernacular(profile.id, lang);
      setVernacularResult(res.data);
    } catch {
      setVernacularResult(null);
    } finally {
      setLoadingVernacular(false);
    }
  };

  useEffect(() => {
    if (!user || user.role !== "patient") return;
    patientApi
      .getMyProfile()
      .then((res) => {
        const prof = res.data?.data || res.data;
        setProfile(prof);
        setNeedsOnboarding(false);
        if (prof?.id) {
          loadPatientResources(prof.id);
          loadConsents(prof.id);
        }
      })
      .catch((err) => {
        if (err?.response?.status === 404) {
          setNeedsOnboarding(true);
        }
      });
  }, [user]);
  const [chatInput, setChatInput] = useState("");
  const [messages, setMessages] = useState<Array<{ sender: "user" | "ai"; text: string }>>([
    {
      sender: "ai",
      text: "Hello! I am your CCIP Health Assistant. Ask me questions about your uploaded reports, lab values, or clinical history.",
    },
  ]);
  const [loadingChat, setLoadingChat] = useState(false);

  const handleSendMessage = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!chatInput.trim()) return;

    const userMsg = chatInput.trim();
    setMessages((prev) => [...prev, { sender: "user", text: userMsg }]);
    setChatInput("");
    if (!profile?.id) {
      setMessages((prev) => [
        ...prev,
        { sender: "ai", text: "Please complete your patient profile setup before querying your health records." },
      ]);
      return;
    }

    setLoadingChat(true);
    try {
      const res = await graphragApi.query(profile.id, userMsg, "general");
      const raw: any = res.data;
      const data = raw?.data || raw;
      const prefix = data?.degraded ? "[Limited Evidence] " : "";
      setMessages((prev) => [
        ...prev,
        {
          sender: "ai",
          text: `${prefix}${data?.answer || "No clinical answer returned."}`,
        },
      ]);
    } catch {
      setMessages((prev) => [
        ...prev,
        {
          sender: "ai",
          text: "Unable to reach the clinical assistant right now. Please try again later.",
        },
      ]);
    } finally {
      setLoadingChat(false);
    }
  };

  return (
    <div className="space-y-6">
      {/* Patient Header Card */}
      <div className="bg-white rounded-xl border border-slate-200 p-6 shadow-sm flex flex-col md:flex-row justify-between items-start md:items-center gap-4">
        <div>
          <div className="flex items-center space-x-3">
            <h1 className="text-2xl font-bold text-slate-900">
              {profile ? `${profile.first_name} ${profile.last_name || ""}`.trim() : user?.name || "Patient"}
            </h1>
            <Badge
              variant={
                needsOnboarding
                  ? "amber"
                  : profile?.identity_status === "staff_verified" || profile?.identity_status === "abdm_verified"
                  ? "emerald"
                  : "amber"
              }
            >
              {needsOnboarding
                ? "Profile Setup Required"
                : profile?.identity_status === "staff_verified"
                ? "Identity Verified"
                : profile?.identity_status === "abdm_verified"
                ? "ABDM Verified"
                : "Self-Reported (Unverified)"}
            </Badge>
          </div>
          <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-slate-500 mt-1">
            <span>DOB: {profile?.date_of_birth || "Not set"}</span>
            <span>•</span>
            <span>Gender: {profile?.gender || "Not set"}</span>
            <span>•</span>
            <span>
              ABHA Address:{" "}
              <strong className="text-slate-800">{profile?.abha_address || "Not linked"}</strong>
            </span>
          </div>
        </div>

        <div className="flex flex-col sm:flex-row items-start sm:items-center gap-2">
          <div className="flex items-center space-x-2 bg-blue-50 text-blue-800 px-3 py-2 rounded-lg text-xs font-medium">
            <QrCode className="h-4 w-4 text-blue-600" />
            <span>ABHA Number: {profile?.abha_number || "Not linked"}</span>
          </div>
          {profile && (
            <Button
              size="sm"
              variant="outline"
              onClick={() => {
                const ins = profile.insurance || {};
                setInsCompany(ins.company_name || "");
                setInsPlan(ins.plan_name || "");
                setInsPolicyNo(ins.policy_number || "");
                setInsStatus(ins.status || "active");
                setInsValidUntil(ins.valid_until || "");
                setEditingInsurance(!editingInsurance);
              }}
            >
              {profile.insurance ? `${profile.insurance.company_name} (${profile.insurance.status})` : "Add Insurance"}
            </Button>
          )}
        </div>
      </div>

      {editingInsurance && profile && (
        <Card title="Update Insurance Coverage" subtitle="Visible to hospitals & physicians for admission/billing checks">
          <form
            onSubmit={async (e) => {
              e.preventDefault();
              setSavingInsurance(true);
              try {
                const res = await patientApi.updateProfile({
                  insurance: {
                    company_name: insCompany.trim(),
                    plan_name: insPlan.trim() || "Standard Health Plan",
                    policy_number: insPolicyNo.trim() || null,
                    status: insStatus,
                    valid_until: insValidUntil || null,
                  },
                });
                setProfile(res.data?.data || res.data);
                setEditingInsurance(false);
              } finally {
                setSavingInsurance(false);
              }
            }}
            className="grid grid-cols-1 md:grid-cols-5 gap-3 items-end"
          >
            <div>
              <label className="block text-xs font-medium text-slate-700 mb-1">Company *</label>
              <input
                required
                value={insCompany}
                onChange={(e) => setInsCompany(e.target.value)}
                placeholder="Star Health"
                className="w-full px-2.5 py-1.5 text-xs border border-slate-300 rounded-lg"
              />
            </div>
            <div>
              <label className="block text-xs font-medium text-slate-700 mb-1">Plan Name *</label>
              <input
                required
                value={insPlan}
                onChange={(e) => setInsPlan(e.target.value)}
                placeholder="Family Optima"
                className="w-full px-2.5 py-1.5 text-xs border border-slate-300 rounded-lg"
              />
            </div>
            <div>
              <label className="block text-xs font-medium text-slate-700 mb-1">Policy #</label>
              <input
                value={insPolicyNo}
                onChange={(e) => setInsPolicyNo(e.target.value)}
                placeholder="POL-2026-88412"
                className="w-full px-2.5 py-1.5 text-xs border border-slate-300 rounded-lg"
              />
            </div>
            <div>
              <label className="block text-xs font-medium text-slate-700 mb-1">Status</label>
              <select
                value={insStatus}
                onChange={(e) => setInsStatus(e.target.value)}
                className="w-full px-2.5 py-1.5 text-xs border border-slate-300 rounded-lg bg-white"
              >
                <option value="active">Active</option>
                <option value="inactive">Inactive</option>
                <option value="expired">Expired</option>
              </select>
            </div>
            <div className="flex gap-2">
              <input
                type="date"
                value={insValidUntil}
                onChange={(e) => setInsValidUntil(e.target.value)}
                className="flex-1 px-2 py-1.5 text-xs border border-slate-300 rounded-lg"
              />
              <Button type="submit" size="sm" disabled={savingInsurance}>
                {savingInsurance ? "Saving..." : "Save"}
              </Button>
            </div>
          </form>
        </Card>
      )}

      {needsOnboarding && (
        <PatientOnboardingCard
          defaultEmail={user?.email || ""}
          defaultName={user?.name || ""}
          onComplete={(created) => {
            setProfile(created);
            setNeedsOnboarding(false);
          }}
        />
      )}

      {/* Tabs */}
      <div className="flex border-b border-slate-200 space-x-6 text-sm font-medium">
        {[
          { id: "timeline", label: "Care Timeline", icon: Calendar },
          { id: "meds", label: "Medications", icon: Pill },
          { id: "labs", label: "Lab Results & Vitals", icon: Activity },
          { id: "abha", label: "ABHA & Consent Manager", icon: Shield },
          { id: "ai", label: "AI Health Assistant", icon: Bot },
        ].map((tab) => {
          const Icon = tab.icon;
          const isActive = activeTab === tab.id;
          return (
            <button
              key={tab.id}
              onClick={() => setActiveTab(tab.id as any)}
              className={`flex items-center space-x-2 py-3 border-b-2 font-medium transition-colors ${
                isActive
                  ? "border-blue-600 text-blue-600"
                  : "border-transparent text-slate-500 hover:text-slate-800"
              }`}
            >
              <Icon className="h-4 w-4" />
              <span>{tab.label}</span>
            </button>
          );
        })}
      </div>

      {/* Tab Contents */}
      {activeTab === "timeline" && (
        <div className="space-y-4">
          <Card
            title="Longitudinal Care Timeline"
            subtitle="Verified clinical records ingested into your profile"
          >
            {liveDocs.length === 0 ? (
              <p className="text-xs text-slate-500 py-4">
                No clinical documents ingested yet. Go to <strong>Lab Results &amp; Vitals</strong> to upload a report.
              </p>
            ) : (
              <div className="relative border-l-2 border-slate-200 ml-4 space-y-6 py-2">
                {liveDocs.map((ev, idx) => (
                  <div key={idx} className="relative pl-6">
                    <div className="absolute -left-2 top-1.5 h-3.5 w-3.5 rounded-full border-2 border-white bg-blue-600" />
                    <div className="flex items-center justify-between">
                      <span className="text-xs font-semibold text-slate-500">{ev.date}</span>
                      <Badge variant={ev.badge === "Visit" ? "blue" : ev.badge === "Lab" ? "emerald" : "purple"}>
                        {ev.type}
                      </Badge>
                    </div>
                    <h4 className="text-sm font-semibold text-slate-900 mt-1">{ev.facility}</h4>
                    <p className="text-xs text-slate-600 mt-0.5">{ev.details}</p>
                  </div>
                ))}
              </div>
            )}
          </Card>
        </div>
      )}

      {activeTab === "meds" && (
        <div className="space-y-6">
          <Card title="Active Prescriptions & FDC Ingredient Check" subtitle="Cross-facility medication regimen with hidden duplicate-ingredient alerts">
            {medSafety && medSafety.alerts?.length > 0 && (
              <div className="mb-4 p-3 bg-amber-50 border border-amber-200 rounded-lg space-y-1.5 text-xs">
                <div className="font-semibold text-amber-900 flex items-center space-x-1.5">
                  <AlertTriangle className="h-4 w-4 text-amber-600" />
                  <span>Important Medicine Overlap / Interaction Notices</span>
                </div>
                {medSafety.alerts.map((a: any, i: number) => (
                  <div key={i} className="text-amber-800 flex items-center gap-2">
                    {a.shared_ingredient && <Badge variant="rose">Hidden Same Ingredient: {a.shared_ingredient}</Badge>}
                    <span>{a.message}</span>
                  </div>
                ))}
              </div>
            )}
            {liveMeds.length === 0 ? (
              <p className="text-xs text-slate-500 py-4">
                No medication records found in your ingested FHIR resources yet.
              </p>
            ) : (
              <div className="divide-y divide-slate-100">
                {liveMeds.map((m, idx) => {
                  const decomposed = medSafety?.decomposed_medications?.[m.name] || [];
                  const hasSharedOverlap = decomposed.some((ing: any) =>
                    (medSafety?.alerts || []).some(
                      (a: any) => a.shared_ingredient && a.shared_ingredient.toLowerCase() === ing.canonical_name?.toLowerCase()
                    )
                  );
                  return (
                    <div key={idx} className="py-3 flex flex-col sm:flex-row sm:items-center justify-between gap-2">
                      <div>
                        <div className="flex items-center gap-2">
                          <h4 className="text-sm font-semibold text-slate-900">{m.name}</h4>
                          {hasSharedOverlap && <Badge variant="rose">Hidden Same Ingredient</Badge>}
                          {m.reviewState === "unverified_draft" && <Badge variant="amber">Pending Clinician Review</Badge>}
                        </div>
                        <div className="text-xs text-slate-500 mt-0.5">
                          {m.dose} • {m.freq}
                        </div>
                        {decomposed.length > 0 && (
                          <div className="flex flex-wrap gap-1 mt-1">
                            {decomposed.map((ing: any, i: number) => (
                              <Badge key={i} variant={ing.is_ayush ? "purple" : "blue"}>
                                {ing.canonical_name} {ing.strength || ""}
                              </Badge>
                            ))}
                          </div>
                        )}
                      </div>
                      <div className="text-right">
                        <Badge variant="emerald">{m.status}</Badge>
                        <div className="text-xs text-slate-400 mt-1">{m.sourceTrust}</div>
                      </div>
                    </div>
                  );
                })}
              </div>
            )}
          </Card>

          <Card
            title="Plain-Language Vernacular Schedule"
            subtitle="Zero-hallucination daily schedule generated strictly from clinician-verified medications"
            action={
              <div className="flex items-center gap-2">
                <select
                  value={vernacularLang}
                  onChange={(e) => {
                    const lang = e.target.value as any;
                    setVernacularLang(lang);
                    handleLoadVernacular(lang);
                  }}
                  className="text-xs border border-slate-300 rounded-md px-2 py-1 bg-white"
                >
                  <option value="hi">हिन्दी (Hindi)</option>
                  <option value="mr">मराठी (Marathi)</option>
                  <option value="ta">தமிழ் (Tamil)</option>
                  <option value="bn">বাংলা (Bengali)</option>
                  <option value="te">తెలుగు (Telugu)</option>
                  <option value="en">English</option>
                </select>
                <Button size="sm" onClick={() => handleLoadVernacular(vernacularLang)} disabled={loadingVernacular || !profile?.id}>
                  {loadingVernacular ? "Generating..." : "Explain Schedule"}
                </Button>
              </div>
            }
          >
            {vernacularResult ? (
              <div className="space-y-3 text-xs">
                {vernacularResult.withheld_notice && (
                  <div className="p-2.5 bg-amber-50 border border-amber-200 rounded text-amber-900">
                    {vernacularResult.withheld_notice}
                  </div>
                )}
                {(vernacularResult.verified_schedules || []).length === 0 ? (
                  <p className="text-slate-500">No verified medication schedules available yet.</p>
                ) : (
                  <div className="space-y-2">
                    {vernacularResult.verified_schedules.map((s: any, i: number) => (
                      <div key={i} className="p-3 bg-slate-50 border border-slate-200 rounded-lg space-y-1">
                        <div className="flex justify-between font-semibold text-slate-900">
                          <span>{s.medication} {s.dosage || ""}</span>
                          <Badge variant="emerald">{s.schedule_text}</Badge>
                        </div>
                        <p className="text-[11px] text-slate-600">{s.warning_text}</p>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            ) : (
              <p className="text-xs text-slate-500">
                Select your preferred Indian language and click &quot;Explain Schedule&quot; to view Morning/Afternoon/Night instructions.
              </p>
            )}
          </Card>
        </div>
      )}

      {activeTab === "labs" && (
        <div className="space-y-6">
          <DocumentUploadCard
            title="Upload Lab Report or Clinical Record"
            subtitle="Upload your own PDF, photo/scan (OCR), FHIR JSON/XML, HL7, CDA, CSV, or DICOM record — verified against your patient profile"
            onSuccess={() => {
              if (profile?.id) loadPatientResources(profile.id);
            }}
          />
          <LabTrendsSection
            observations={liveLabs}
            isLive={liveLabs.length > 0}
          />
        </div>
      )}

      {activeTab === "abha" && (
        <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
          <Card title="ABHA Identity & Ayushman Bharat" subtitle="National Health Stack Account">
            <div className="space-y-4">
              <div className={`p-4 border rounded-lg ${profile?.abha_number ? "bg-emerald-50 border-emerald-200 text-emerald-900" : "bg-amber-50 border-amber-200 text-amber-900"}`}>
                <div className="flex items-center space-x-2 font-semibold text-sm">
                  <CheckCircle2 className="h-4 w-4" />
                  <span>{profile?.abha_number ? "ABHA Account Linked & Active" : "ABHA Not Linked Yet"}</span>
                </div>
                <p className="text-xs mt-1">
                  {profile?.abha_number
                    ? "Your electronic medical records from ABDM-registered hospitals can be synchronized via consent."
                    : "Link your 14-digit ABHA number to enable ABDM health record exchange."}
                </p>
              </div>
              <div className="space-y-2 text-xs">
                <div className="flex justify-between py-1 border-b">
                  <span className="text-slate-500">ABHA Address:</span>
                  <span className="font-semibold text-slate-800">{profile?.abha_address || "Not linked"}</span>
                </div>
                <div className="flex justify-between py-1 border-b">
                  <span className="text-slate-500">ABHA Number:</span>
                  <span className="font-semibold text-slate-800">{profile?.abha_number || "Not linked"}</span>
                </div>
              </div>
            </div>
          </Card>

          <Card title="M3, Stigma-Safe & Caregiver Consents" subtitle="Control time-bounded sharing, excluded sensitive categories, and family caregiver access">
            <div className="space-y-4">
              {/* Stigma-safe consent builder */}
              <form
                onSubmit={async (e) => {
                  e.preventDefault();
                  await patientApi.createConsent({
                    consent_type: "data_share",
                    purpose: consentPurpose,
                    excluded_categories: stigmaExclusions,
                    date_range_from: consentDateFrom ? new Date(consentDateFrom).toISOString() : undefined,
                    date_range_to: consentDateTo ? new Date(consentDateTo).toISOString() : undefined,
                  });
                  if (profile?.id) loadConsents(profile.id);
                }}
                className="p-3 bg-slate-50 border border-slate-200 rounded-lg space-y-2.5 text-xs"
              >
                <div className="font-semibold text-slate-800">Create Stigma-Safe Time-Bounded Consent</div>
                <input
                  value={consentPurpose}
                  onChange={(e) => setConsentPurpose(e.target.value)}
                  placeholder="Purpose (e.g. Cardiology Consult)"
                  className="w-full px-2.5 py-1.5 border border-slate-300 rounded bg-white"
                />
                <div className="flex flex-wrap gap-2">
                  {[
                    { id: "mental_health", label: "Exclude Mental Health" },
                    { id: "hiv_sti", label: "Exclude HIV/STI" },
                    { id: "tuberculosis", label: "Exclude TB" },
                    { id: "reproductive_obgyn", label: "Exclude OB/GYN" },
                  ].map((cat) => (
                    <label key={cat.id} className="inline-flex items-center space-x-1 text-[11px] text-slate-700">
                      <input
                        type="checkbox"
                        checked={stigmaExclusions.includes(cat.id)}
                        onChange={(e) =>
                          setStigmaExclusions((prev) =>
                            e.target.checked ? [...prev, cat.id] : prev.filter((x) => x !== cat.id)
                          )
                        }
                      />
                      <span>{cat.label}</span>
                    </label>
                  ))}
                </div>
                <div className="grid grid-cols-2 gap-2">
                  <input type="date" value={consentDateFrom} onChange={(e) => setConsentDateFrom(e.target.value)} className="px-2 py-1 border border-slate-300 rounded bg-white" />
                  <input type="date" value={consentDateTo} onChange={(e) => setConsentDateTo(e.target.value)} className="px-2 py-1 border border-slate-300 rounded bg-white" />
                </div>
                <Button type="submit" size="sm">Create Scoped Consent</Button>
              </form>

              {/* Caregiver delegation */}
              <form
                onSubmit={async (e) => {
                  e.preventDefault();
                  if (!caregiverUserId.trim()) return;
                  await patientApi.createCaregiverDelegation({
                    caregiver_user_id: caregiverUserId.trim(),
                    relationship: caregiverRel,
                    expires_in_days: caregiverDays,
                    excluded_categories: stigmaExclusions,
                  });
                  setCaregiverUserId("");
                  if (profile?.id) loadConsents(profile.id);
                }}
                className="p-3 bg-blue-50/50 border border-blue-200 rounded-lg space-y-2 text-xs"
              >
                <div className="font-semibold text-blue-900">Caregiver / Dependent Proxy Delegation</div>
                <div className="grid grid-cols-1 sm:grid-cols-3 gap-2">
                  <input
                    value={caregiverUserId}
                    onChange={(e) => setCaregiverUserId(e.target.value)}
                    placeholder="Caregiver User UUID"
                    className="px-2 py-1 border border-slate-300 rounded bg-white"
                  />
                  <input
                    value={caregiverRel}
                    onChange={(e) => setCaregiverRel(e.target.value)}
                    placeholder="Relationship"
                    className="px-2 py-1 border border-slate-300 rounded bg-white"
                  />
                  <input
                    type="number"
                    min={1}
                    max={365}
                    value={caregiverDays}
                    onChange={(e) => setCaregiverDays(parseInt(e.target.value || "30", 10))}
                    className="px-2 py-1 border border-slate-300 rounded bg-white"
                  />
                </div>
                <Button type="submit" size="sm" variant="outline">Grant Expiring Caregiver Access</Button>
                {caregivers.length > 0 && (
                  <div className="space-y-1 pt-1">
                    {caregivers.map((cg: any) => (
                      <div key={cg.id} className="flex justify-between items-center bg-white p-2 rounded border border-blue-100 text-[11px]">
                        <span>
                          {cg.caregiver_permissions?.relationship || "Caregiver"} ({String(cg.granted_to_user_id || "").slice(0, 8)}) — {cg.status}
                        </span>
                        {cg.status === "granted" && (
                          <button
                            type="button"
                            className="text-rose-600 hover:underline"
                            onClick={async () => {
                              await patientApi.revokeCaregiverDelegation(cg.id);
                              if (profile?.id) loadConsents(profile.id);
                            }}
                          >
                            Revoke
                          </button>
                        )}
                      </div>
                    ))}
                  </div>
                )}
              </form>

              {consents.length === 0 ? (
                <p className="text-xs text-slate-500 py-2">No active or pending consent artifacts found.</p>
              ) : (
                <div className="space-y-2.5">
                  {consents.map((c: any, idx: number) => (
                    <div key={c.id || idx} className="p-3 border border-slate-200 rounded-lg">
                      <div className="flex justify-between items-start">
                        <div>
                          <h5 className="text-xs font-bold text-slate-900">{c.hiu_name || c.requester_name || "Healthcare Organization"}</h5>
                          <p className="text-xs text-slate-500">Purpose: {c.purpose || "Care Management"}</p>
                          {c.excluded_categories?.length > 0 && (
                            <div className="flex flex-wrap gap-1 mt-1">
                              {c.excluded_categories.map((ex: string) => (
                                <Badge key={ex} variant="amber">Excluded: {ex}</Badge>
                              ))}
                            </div>
                          )}
                        </div>
                        <Badge variant={String(c.status).toLowerCase() === "granted" ? "emerald" : "amber"}>
                          {c.status}
                        </Badge>
                      </div>
                      <div className="text-[10px] text-slate-400 mt-2 flex justify-between">
                        <span>Valid until: {c.expires_at || c.expiry_at || c.date_to || "N/A"}</span>
                        <div className="space-x-2">
                          {c.id && String(c.status).toLowerCase() === "requested" && (
                            <button
                              className="text-emerald-700 hover:underline"
                              onClick={async () => {
                                await patientApi.updateConsent(c.id, "granted");
                                if (profile?.id) loadConsents(profile.id);
                              }}
                            >
                              Grant
                            </button>
                          )}
                          {c.id && String(c.status).toLowerCase() === "granted" && (
                            <button
                              className="text-rose-600 hover:underline"
                              onClick={async () => {
                                await patientApi.updateConsent(c.id, "revoked");
                                if (profile?.id) loadConsents(profile.id);
                              }}
                            >
                              Revoke
                            </button>
                          )}
                        </div>
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </Card>
        </div>
      )}

      {activeTab === "ai" && (
        <Card title="AI Clinical Health Assistant" subtitle="Ask questions about your medical history, test results, or medications">
          <div className="flex flex-col h-96">
            <div className="flex-1 overflow-y-auto space-y-3 p-2">
              {messages.map((msg, i) => (
                <div key={i} className={`flex ${msg.sender === "user" ? "justify-end" : "justify-start"}`}>
                  <div
                    className={`max-w-md p-3 rounded-lg text-xs leading-relaxed ${
                      msg.sender === "user" ? "bg-blue-600 text-white" : "bg-slate-100 text-slate-800"
                    }`}
                  >
                    {msg.text}
                  </div>
                </div>
              ))}
              {loadingChat && (
                <div className="text-xs text-slate-400 italic">Synthesizing clinical answer...</div>
              )}
            </div>
            <form onSubmit={handleSendMessage} className="mt-3 flex gap-2">
              <input
                type="text"
                value={chatInput}
                onChange={(e) => setChatInput(e.target.value)}
                placeholder="e.g. When was my last HbA1c test and what was the value?"
                className="flex-1 px-3 py-2 border border-slate-300 rounded-lg text-xs focus:outline-none focus:ring-2 focus:ring-blue-500"
              />
              <Button type="submit" size="sm">
                <Send className="h-3.5 w-3.5" />
              </Button>
            </form>
          </div>
        </Card>
      )}
    </div>
  );
}

