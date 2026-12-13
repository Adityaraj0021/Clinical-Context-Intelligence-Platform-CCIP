"use client";

import React, { useEffect, useState } from "react";
import { fhirApi } from "@/lib/api";
import { Card } from "@/components/ui/Card";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { CheckCircle2, Eye, FileWarning, XCircle } from "lucide-react";

interface PrescriptionReviewQueueCardProps {
  patientId?: string;
  onPromoted?: () => void;
}

export function PrescriptionReviewQueueCard({ patientId, onPromoted }: PrescriptionReviewQueueCardProps) {
  const [queue, setQueue] = useState<any[]>([]);
  const [edits, setEdits] = useState<Record<string, Array<{ medication: string; dosage_text: string }>>>({});
  const [previewUrl, setPreviewUrl] = useState<Record<string, string>>({});
  const [submittingId, setSubmittingId] = useState<string | null>(null);

  const loadQueue = async () => {
    try {
      const res = await fhirApi.listReviewQueue(patientId);
      const items = res.data?.data?.items || [];
      setQueue(items);
      const nextEdits: Record<string, Array<{ medication: string; dosage_text: string }>> = {};
      for (const item of items) {
        nextEdits[item.bundle_id] = (item.medications || []).map((m: any) => ({
          medication: m.medication || "",
          dosage_text: m.dosage_text || "",
        }));
      }
      setEdits(nextEdits);
    } catch {
      setQueue([]);
    }
  };

  useEffect(() => {
    loadQueue();
  }, [patientId]);

  const handleLoadPreview = async (bundleId: string) => {
    if (previewUrl[bundleId]) {
      setPreviewUrl((prev) => {
        const copy = { ...prev };
        delete copy[bundleId];
        return copy;
      });
      return;
    }
    try {
      const token = typeof window !== "undefined" ? localStorage.getItem("ccip_token") : null;
      const resp = await fetch(fhirApi.getDocumentAttachmentUrl(bundleId), {
        headers: token ? { Authorization: `Bearer ${token}` } : {},
      });
      if (!resp.ok) return;
      const blob = await resp.blob();
      const objUrl = URL.createObjectURL(blob);
      setPreviewUrl((prev) => ({ ...prev, [bundleId]: objUrl }));
    } catch {
      // ignore preview fetch error
    }
  };

  const handleReview = async (bundleId: string, approve: boolean) => {
    setSubmittingId(bundleId);
    try {
      await fhirApi.reviewDocument(bundleId, approve, edits[bundleId] || []);
      await loadQueue();
      onPromoted?.();
    } finally {
      setSubmittingId(null);
    }
  };

  if (queue.length === 0) {
    return null;
  }

  return (
    <Card
      title="Handwritten / Low-Confidence Prescription Review Queue"
      subtitle="Quarantined unverified_draft extractions — inspect side-by-side before promoting to Knowledge Graph"
    >
      <div className="space-y-4">
        {queue.map((item) => {
          const itemMeds = edits[item.bundle_id] || [];
          const confPct = Math.round((item.extraction_confidence || 0) * 100);
          return (
            <div key={item.bundle_id} className="p-3 border border-amber-200 bg-amber-50/40 rounded-lg space-y-3 text-xs">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center space-x-2">
                  <FileWarning className="h-4 w-4 text-amber-600" />
                  <span className="font-semibold text-slate-900">{item.filename || "Prescription Upload"}</span>
                  <Badge variant="amber">unverified_draft</Badge>
                  <Badge variant="slate">{item.source_trust}</Badge>
                  <Badge variant={confPct >= 80 ? "emerald" : "rose"}>
                    {item.extraction_tier || "ocr"} • {confPct}% conf
                  </Badge>
                </div>
                <Button size="sm" variant="outline" onClick={() => handleLoadPreview(item.bundle_id)}>
                  <Eye className="h-3.5 w-3.5 mr-1" />
                  {previewUrl[item.bundle_id] ? "Hide Original" : "Side-by-Side Image"}
                </Button>
              </div>

              <div className={`grid gap-3 ${previewUrl[item.bundle_id] ? "grid-cols-1 md:grid-cols-2" : "grid-cols-1"}`}>
                {previewUrl[item.bundle_id] && (
                  <div className="border border-slate-200 bg-white rounded p-2">
                    <img
                      src={previewUrl[item.bundle_id]}
                      alt="Uploaded prescription"
                      className="max-h-64 w-full object-contain rounded"
                    />
                  </div>
                )}

                <div className="space-y-2">
                  {item.ambiguous_tokens?.length > 0 && (
                    <div className="text-[11px] text-rose-700 bg-rose-50 border border-rose-200 rounded px-2 py-1">
                      Ambiguous tokens flagged: {item.ambiguous_tokens.join(", ")}
                    </div>
                  )}
                  {itemMeds.length > 0 ? (
                    itemMeds.map((med, idx) => (
                      <div key={idx} className="grid grid-cols-1 sm:grid-cols-2 gap-2 bg-white p-2 rounded border border-slate-200">
                        <input
                          value={med.medication}
                          onChange={(e) => {
                            const updated = [...itemMeds];
                            updated[idx] = { ...updated[idx], medication: e.target.value };
                            setEdits((prev) => ({ ...prev, [item.bundle_id]: updated }));
                          }}
                          placeholder="Medication name & strength"
                          className="px-2 py-1 text-xs border border-slate-300 rounded"
                        />
                        <input
                          value={med.dosage_text}
                          onChange={(e) => {
                            const updated = [...itemMeds];
                            updated[idx] = { ...updated[idx], dosage_text: e.target.value };
                            setEdits((prev) => ({ ...prev, [item.bundle_id]: updated }));
                          }}
                          placeholder="Frequency / timing (e.g. 1-0-1 after food)"
                          className="px-2 py-1 text-xs border border-slate-300 rounded"
                        />
                      </div>
                    ))
                  ) : (
                    <div className="p-2 bg-white rounded border border-slate-200 text-[11px] text-slate-600 whitespace-pre-wrap">
                      {item.extracted_text || "No text extracted — review original image."}
                    </div>
                  )}
                  <div className="flex gap-2 pt-1">
                    <Button
                      size="sm"
                      disabled={submittingId === item.bundle_id}
                      onClick={() => handleReview(item.bundle_id, true)}
                    >
                      <CheckCircle2 className="h-3.5 w-3.5 mr-1" />
                      Confirm &amp; Promote to KG
                    </Button>
                    <Button
                      size="sm"
                      variant="outline"
                      disabled={submittingId === item.bundle_id}
                      onClick={() => handleReview(item.bundle_id, false)}
                    >
                      <XCircle className="h-3.5 w-3.5 mr-1 text-rose-600" />
                      Reject Draft
                    </Button>
                  </div>
                </div>
              </div>
            </div>
          );
        })}
      </div>
    </Card>
  );
}
