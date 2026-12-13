"use client";

import React, { useEffect, useState } from "react";
import { abdmApi, clinicalApi, fhirApi, kgApi } from "@/lib/api";
import { Card } from "@/components/ui/Card";
import { Button } from "@/components/ui/Button";
import { Badge } from "@/components/ui/Badge";
import { Stethoscope, Network, Share2, CheckCircle2, X, AlertTriangle } from "lucide-react";

interface PhysicianActionsPanelProps {
  patientId: string;
  patientName: string;
  abhaAddress?: string;
  liveDocs: any[];
  liveLabs: any[];
  onRecordSaved: () => void;
}

export function PhysicianActionsPanel({
  patientId,
  patientName,
  abhaAddress,
  liveDocs,
  liveLabs,
  onRecordSaved,
}: PhysicianActionsPanelProps) {
  const [activeAction, setActiveAction] = useState<"note" | "kg" | "abdm" | null>(null);
  const [condition, setCondition] = useState("");
  const [medication, setMedication] = useState("");
  const [noteText, setNoteText] = useState("");
  const [saving, setSaving] = useState(false);
  const [actionMsg, setActionMsg] = useState<string | null>(null);

  const [kgNodes, setKgNodes] = useState<any[] | null>(null);
  const [kgRels, setKgRels] = useState<any[]>([]);
  const [syncingKg, setSyncingKg] = useState(false);
  const [consents, setConsents] = useState<any[] | null>(null);
  const [safetyAlerts, setSafetyAlerts] = useState<any[]>([]);
  const [decomposedIngredients, setDecomposedIngredients] = useState<any[]>([]);

  useEffect(() => {
    const trimmed = medication.trim();
    if (activeAction !== "note" || trimmed.length < 3) {
      setSafetyAlerts([]);
      setDecomposedIngredients([]);
      return;
    }
    const timer = setTimeout(async () => {
      try {
        const res = await clinicalApi.checkMedicationSafety([trimmed], [], patientId);
        const data = res.data?.data || {};
        setSafetyAlerts(data.alerts || []);
        const map = data.decomposed_medications || {};
        setDecomposedIngredients(map[trimmed] || []);
      } catch {
        setSafetyAlerts([]);
      }
    }, 350);
    return () => clearTimeout(timer);
  }, [medication, activeAction, patientId]);

  const handleSaveConsultation = async (e: React.FormEvent) => {
    e.preventDefault();
    setSaving(true);
    setActionMsg(null);
    try {
      const nowId = Date.now();
      const entries: any[] = [];
      if (condition.trim()) {
        entries.push({
          resource: {
            resourceType: "Condition",
            id: `cond-${nowId}`,
            clinicalStatus: { coding: [{ code: "active" }] },
            code: { text: condition.trim() },
            subject: { reference: `Patient/${patientId}` },
          },
        });
      }
      if (medication.trim()) {
        entries.push({
          resource: {
            resourceType: "MedicationRequest",
            id: `med-${nowId}`,
            status: "active",
            intent: "order",
            medicationCodeableConcept: { text: medication.trim() },
            subject: { reference: `Patient/${patientId}` },
          },
        });
      }
      if (noteText.trim()) {
        entries.push({
          resource: {
            resourceType: "DiagnosticReport",
            id: `note-${nowId}`,
            status: "final",
            code: { text: "Consultation Note" },
            subject: { reference: `Patient/${patientId}` },
            conclusion: noteText.trim(),
          },
        });
      }
      if (entries.length === 0) {
        setActionMsg("Enter at least a condition, medication, or clinical note.");
        setSaving(false);
        return;
      }
      await fhirApi.uploadBundle({
        bundle: { resourceType: "Bundle", type: "collection", entry: entries },
        source_system: "physician-portal",
      });
      setCondition("");
      setMedication("");
      setNoteText("");
      setActionMsg("Consultation note saved as FHIR R4 Bundle.");
      onRecordSaved();
    } catch (err: any) {
      setActionMsg(err?.response?.data?.message || err?.message || "Failed to save consultation note");
    } finally {
      setSaving(false);
    }
  };

  const fetchKG = async () => {
    try {
      const res = await kgApi.getPatientGraph(patientId, 3);
      const raw: any = res.data;
      const data = raw?.data || raw;
      setKgNodes(data?.nodes || []);
      setKgRels(data?.relationships || []);
    } catch {
      setKgNodes([]);
      setKgRels([]);
    }
  };

  const handleOpenKG = async () => {
    const next = activeAction === "kg" ? null : "kg";
    setActiveAction(next);
    setActionMsg(null);
    if (next === "kg") {
      await fetchKG();
    }
  };

  const handleSyncKG = async () => {
    setSyncingKg(true);
    try {
      await kgApi.syncPatient(patientId);
      await fetchKG();
    } finally {
      setSyncingKg(false);
    }
  };

  const handleOpenABDM = async () => {
    setActiveAction(activeAction === "abdm" ? null : "abdm");
    setActionMsg(null);
    try {
      const res = await abdmApi.listConsents(patientId);
      const raw: any = res.data;
      setConsents(raw?.data || raw || []);
    } catch {
      setConsents([]);
    }
  };

  return (
    <Card title="Clinical Actions">
      <div className="space-y-2">
        <Button
          variant="outline"
          size="sm"
          className="w-full justify-start"
          onClick={() => {
            setActiveAction(activeAction === "note" ? null : "note");
            setActionMsg(null);
          }}
        >
          <Stethoscope className="h-3.5 w-3.5 mr-2" />
          Record Consultation Note (FHIR)
        </Button>
        <Button variant="outline" size="sm" className="w-full justify-start" onClick={handleOpenKG}>
          <Network className="h-3.5 w-3.5 mr-2" />
          Explore Neo4j Knowledge Graph
        </Button>
        <Button variant="outline" size="sm" className="w-full justify-start" onClick={handleOpenABDM}>
          <Share2 className="h-3.5 w-3.5 mr-2" />
          Request ABDM Health Records
        </Button>
      </div>

      {activeAction === "note" && (
        <form onSubmit={handleSaveConsultation} className="mt-4 pt-3 border-t border-slate-200 space-y-2.5">
          <div className="flex justify-between items-center text-xs font-semibold text-slate-800">
            <span>New Consultation for {patientName}</span>
            <button type="button" onClick={() => setActiveAction(null)}>
              <X className="h-3.5 w-3.5 text-slate-400" />
            </button>
          </div>
          <input
            value={condition}
            onChange={(e) => setCondition(e.target.value)}
            placeholder="Diagnosis / Condition (e.g. Iron Deficiency)"
            className="w-full px-2.5 py-1.5 text-xs border border-slate-300 rounded-md"
          />
          <input
            value={medication}
            onChange={(e) => setMedication(e.target.value)}
            placeholder="Medication / Dosage (e.g. Telma-H 40mg OD or Ashwagandha)"
            className="w-full px-2.5 py-1.5 text-xs border border-slate-300 rounded-md"
          />
          {decomposedIngredients.length > 0 && (
            <div className="flex flex-wrap gap-1">
              {decomposedIngredients.map((ing: any, idx: number) => (
                <Badge key={idx} variant={ing.is_ayush ? "purple" : "blue"}>
                  {ing.canonical_name} {ing.strength || ""}
                </Badge>
              ))}
            </div>
          )}
          {safetyAlerts.length > 0 && (
            <div className="p-2 bg-rose-50 border border-rose-200 rounded-md space-y-1">
              <div className="flex items-center space-x-1 text-[11px] font-semibold text-rose-800">
                <AlertTriangle className="h-3.5 w-3.5 text-rose-600" />
                <span>Medication Safety Alert ({safetyAlerts.length})</span>
              </div>
              {safetyAlerts.map((a: any, i: number) => (
                <div key={i} className="text-[11px] text-rose-700">
                  <strong>[{a.severity?.toUpperCase()}]</strong> {a.message}
                  {a.uncertainty_note && <div className="text-[10px] text-rose-600 italic">{a.uncertainty_note}</div>}
                </div>
              ))}
            </div>
          )}
          <textarea
            rows={3}
            value={noteText}
            onChange={(e) => setNoteText(e.target.value)}
            placeholder="Clinical assessment & plan..."
            className="w-full px-2.5 py-1.5 text-xs border border-slate-300 rounded-md"
          />
          <Button type="submit" size="sm" className="w-full" disabled={saving}>
            {saving ? "Saving FHIR Bundle..." : "Save Consultation"}
          </Button>
          {actionMsg && (
            <p className="text-[11px] text-emerald-700 flex items-center space-x-1">
              <CheckCircle2 className="h-3.5 w-3.5" />
              <span>{actionMsg}</span>
            </p>
          )}
        </form>
      )}

      {activeAction === "kg" && (
        <div className="mt-4 pt-3 border-t border-slate-200 space-y-2.5 text-xs">
          <div className="flex items-center justify-between">
            <span className="font-semibold text-slate-800">Neo4j Knowledge Graph</span>
            <Button size="sm" variant="outline" onClick={handleSyncKG} disabled={syncingKg}>
              {syncingKg ? "Syncing..." : "Sync to Neo4j"}
            </Button>
          </div>
          {kgNodes && kgNodes.length > 0 ? (
            <div className="space-y-2">
              <div className="text-[11px] text-emerald-700 font-medium">
                Live Neo4j Graph: {kgNodes.length} nodes • {kgRels.length} relationships
              </div>
              <div className="flex flex-wrap gap-1.5">
                {kgNodes.slice(0, 16).map((n: any, idx: number) => {
                  const label = (n.labels && n.labels[0]) || n.label || n.type || "Node";
                  const name = n.properties?.name || n.properties?.patient_id?.slice(0, 8) || n.name || n.id;
                  const variant = label === "Document" ? "blue" : label === "Facility" ? "emerald" : label === "LabTest" ? "purple" : "slate";
                  return (
                    <Badge key={idx} variant={variant as any}>
                      {label}: {name}
                    </Badge>
                  );
                })}
              </div>
            </div>
          ) : (
            <div className="text-[11px] text-slate-600 space-y-1">
              <p>No Neo4j nodes synced yet for this patient. Click &quot;Sync to Neo4j&quot; above to build the graph from ingested FHIR records.</p>
            </div>
          )}
        </div>
      )}

      {activeAction === "abdm" && (
        <div className="mt-4 pt-3 border-t border-slate-200 space-y-2 text-xs">
          <div className="font-semibold text-slate-800">ABDM HIU Consent Status</div>
          <p className="text-[11px] text-slate-600">
            Target ABHA: <strong>{abhaAddress || "Not linked for this patient"}</strong>
          </p>
          {consents && consents.length > 0 ? (
            <div className="space-y-1">
              {consents.slice(0, 3).map((c: any, i: number) => (
                <div key={i} className="p-2 bg-slate-50 rounded border border-slate-200 text-[11px]">
                  {c.purpose || "Care Context"} — <Badge variant="emerald">{c.status}</Badge>
                </div>
              ))}
            </div>
          ) : (
            <p className="text-[11px] text-slate-500">
              No active external ABDM consent artifacts found yet. Patient can approve consent in ABHA &amp; Consent Manager.
            </p>
          )}
        </div>
      )}
    </Card>
  );
}
