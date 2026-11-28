"use client";

import React, { useState } from "react";
import { fhirApi } from "@/lib/api";
import { Card } from "@/components/ui/Card";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { UploadCloud, CheckCircle2, AlertTriangle, ShieldCheck, FileText } from "lucide-react";

interface DocumentUploadCardProps {
  patientId?: string;
  title?: string;
  subtitle?: string;
  onSuccess?: (result: any) => void;
}

const ACCEPTED_FORMATS =
  ".pdf,.jpg,.jpeg,.png,.tiff,.tif,.webp,.json,.xml,.hl7,.csv,.docx,.txt,.rtf,.dcm";

export function DocumentUploadCard({
  patientId,
  title = "Upload Healthcare Record",
  subtitle = "Supports PDF, Images (JPG/PNG OCR), FHIR JSON/XML, HL7 v2, CDA XML, CSV, DOCX, TXT, and DICOM (.dcm) with patient identity verification",
  onSuccess,
}: DocumentUploadCardProps) {
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [uploading, setUploading] = useState(false);
  const [result, setResult] = useState<any>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [needsConfirmation, setNeedsConfirmation] = useState(false);

  const handleUpload = async (confirmUnverified = false) => {
    if (!selectedFile) return;
    setUploading(true);
    setErrorMsg(null);
    setResult(null);
    setNeedsConfirmation(false);

    try {
      const res = await fhirApi.uploadDocument(selectedFile, patientId, confirmUnverified);
      const resData = res.data?.data || res.data;
      setResult(resData);
      onSuccess?.(resData);
    } catch (err: any) {
      const detail =
        err?.response?.data?.message ||
        err?.response?.data?.detail ||
        err?.message ||
        "Upload failed";
      setErrorMsg(detail);
      if (typeof detail === "string" && detail.includes("confirm_unverified=true")) {
        setNeedsConfirmation(true);
      }
    } finally {
      setUploading(false);
    }
  };

  return (
    <Card title={title} subtitle={subtitle}>
      <div className="space-y-4">
        <label className="flex flex-col items-center justify-center border-2 border-dashed border-slate-300 rounded-xl p-6 cursor-pointer hover:border-blue-400 hover:bg-blue-50/30 transition-colors">
          <UploadCloud className="h-8 w-8 text-blue-600 mb-2" />
          <span className="text-sm font-medium text-slate-800">
            {selectedFile ? selectedFile.name : "Choose a lab report, scan, or clinical record"}
          </span>
          <span className="text-[11px] text-slate-500 mt-1 text-center">
            PDF • JPG/PNG/TIFF/WEBP • FHIR JSON/XML • HL7 v2 • CDA XML • CSV • DOCX/TXT • DICOM
          </span>
          <input
            type="file"
            accept={ACCEPTED_FORMATS}
            className="hidden"
            onChange={(e) => {
              setSelectedFile(e.target.files?.[0] || null);
              setResult(null);
              setErrorMsg(null);
              setNeedsConfirmation(false);
            }}
          />
        </label>

        <div className="flex items-center justify-between">
          <div className="flex items-center space-x-1.5 text-xs text-slate-500">
            <ShieldCheck className="h-4 w-4 text-emerald-600" />
            <span>Patient identity &amp; cross-patient duplicate check enabled</span>
          </div>
          <Button
            size="sm"
            disabled={!selectedFile || uploading}
            onClick={() => handleUpload(false)}
          >
            {uploading ? "Verifying & Ingesting..." : "Verify & Upload"}
          </Button>
        </div>

        {errorMsg && (
          <div className="p-3 bg-rose-50 border border-rose-200 rounded-lg text-xs text-rose-900 space-y-2">
            <div className="flex items-start space-x-2">
              <AlertTriangle className="h-4 w-4 text-rose-600 shrink-0 mt-0.5" />
              <span>{errorMsg}</span>
            </div>
            {needsConfirmation && (
              <Button size="sm" variant="outline" onClick={() => handleUpload(true)} disabled={uploading}>
                Confirm &amp; Upload as Unverified
              </Button>
            )}
          </div>
        )}

        {result && (
          <div className="p-3 bg-emerald-50 border border-emerald-200 rounded-lg text-xs text-emerald-900 space-y-1.5">
            <div className="flex items-center justify-between">
              <div className="font-semibold flex items-center space-x-1.5">
                <CheckCircle2 className="h-4 w-4 text-emerald-600" />
                <span>Document Verified &amp; Ingested</span>
              </div>
              <Badge variant={result.verification_status === "verified" ? "emerald" : "amber"}>
                {result.verification_status}
              </Badge>
            </div>
            <div className="text-[11px] text-emerald-800 space-y-0.5">
              <p>
                <FileText className="inline h-3.5 w-3.5 mr-1" />
                Format: <strong>{result.detected_format}</strong> • Patient: <strong>{result.patient_name}</strong>
              </p>
              {result.matched_fields?.length > 0 && (
                <p>Matched identifiers: {result.matched_fields.join(", ")}</p>
              )}
              <p>
                MinIO: <code>{result.minio_path}</code> • Extracted observations:{" "}
                <strong>{result.observations_extracted?.length || 0}</strong>
              </p>
            </div>
          </div>
        )}
      </div>
    </Card>
  );
}
