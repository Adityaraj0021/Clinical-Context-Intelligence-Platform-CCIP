import { LabObservationItem } from "@/components/LabTrendsSection";

export function normalizeLabValueString(testName: string, rawLatest: string): { display: string; converted: boolean } {
  const m = String(rawLatest || "").trim().match(/^(-?\d+(?:\.\d+)?)\s*(.*)$/);
  if (!m) return { display: rawLatest, converted: false };
  const val = parseFloat(m[1]);
  const unit = (m[2] || "").trim().toLowerCase().replace("μ", "µ");
  const test = (testName || "").toLowerCase();

  if (test.includes("glucose") || test.includes("sugar") || test.includes("fbs")) {
    if (unit === "mmol/l") return { display: `${(val * 18.0182).toFixed(1)} mg/dL`, converted: true };
  }
  if (test.includes("creatinine")) {
    if (unit === "umol/l" || unit === "µmol/l") return { display: `${(val / 88.4).toFixed(2)} mg/dL`, converted: true };
  }
  if (test.includes("hemoglobin") && !test.includes("a1c")) {
    if (unit === "g/l") return { display: `${(val / 10).toFixed(1)} g/dL`, converted: true };
  }
  if (test.includes("cholesterol")) {
    if (unit === "mmol/l") return { display: `${(val * 38.67).toFixed(1)} mg/dL`, converted: true };
  }
  return { display: rawLatest, converted: false };
}

export function computeLabStatus(latest: string, normal: string): string {
  const numMatch = String(latest || "").match(/^\s*(\d+(?:\.\d+)?)/);
  if (!numMatch || !normal) return "Verified";
  const num = parseFloat(numMatch[1]);
  const cleaned = normal.trim();
  const band = cleaned.match(/^(\d+(?:\.\d+)?)\s*-\s*(\d+(?:\.\d+)?)$/);
  if (band) {
    const low = parseFloat(band[1]);
    const high = parseFloat(band[2]);
    if (num < low) return "Low";
    if (num > high) return "High";
    return "Normal";
  }
  const upper = cleaned.match(/^<=?\s*(\d+(?:\.\d+)?)$/);
  if (upper) return num > parseFloat(upper[1]) ? "High" : "Normal";
  const lower = cleaned.match(/^>=?\s*(\d+(?:\.\d+)?)$/);
  if (lower) return num < parseFloat(lower[1]) ? "Low" : "Normal";
  return "Verified";
}

export function extractDocFallbackMeta(extractedText: string) {
  if (!extractedText) return {};
  const fac = extractedText.match(
    /(?:Collected\s*Via|Performed\s*at|Lab\s*Name|Hospital|Clinic)\s*[:\-]\s*([A-Za-z0-9\s\.,&\-\/]{3,60})/i
  );
  const doc = extractedText.match(
    /(?:Referred\s*By|Consultant|Ordered\s*By)\s*[:\-]\s*(Dr\.?\s*[A-Za-z][A-Za-z\s\.]{2,50})/i
  );
  const dt = extractedText.match(
    /(?:Report\s*Date|Collection\s*Date)\s*[:\-]\s*(\d{1,2}[/-](?:[A-Za-z]{3}|\d{1,2})[/-]\d{2,4})/i
  );
  return {
    facility: fac ? fac[1].split("\n")[0].trim() : undefined,
    doctorName: doc && doc[1].trim().length > 4 ? doc[1].split("\n")[0].trim() : undefined,
    reportDate: dt ? dt[1].trim() : undefined,
  };
}

export function mapPatientFhirResources(resources: any[]): {
  docs: any[];
  observations: LabObservationItem[];
} {
  const bundleMetaMap = new Map<
    string,
    { filename: string; facility: string; reportDate: string; doctorName?: string }
  >();

  const docs = resources
    .filter((r: any) => r.resource_type === "DocumentReference")
    .map((r: any) => {
      const fallback = extractDocFallbackMeta(r.resource_data?.extractedText || "");
      const facility =
        r.resource_data?.facility || r.source_organization_name || fallback.facility || "Patient Upload";
      const doctor = r.resource_data?.doctorName || fallback.doctorName;
      const filename = r.resource_data?.content?.[0]?.attachment?.title || "Clinical Document";
      const reportDate =
        r.resource_data?.reportDate ||
        fallback.reportDate ||
        (r.ingested_at ? new Date(r.ingested_at).toLocaleDateString() : "Today");

      if (r.bundle_id) {
        bundleMetaMap.set(r.bundle_id, { filename, facility, reportDate, doctorName: doctor });
      }
      return {
        bundleId: r.bundle_id,
        date: reportDate,
        facility: doctor ? `${facility} • ${doctor}` : facility,
        rawFacility: facility,
        type: r.resource_data?.type?.text || "DiagnosticReport",
        details: r.resource_data?.description ? `${filename} — ${r.resource_data.description}` : filename,
        filename,
        clinicianVerified: Boolean(r.resource_data?.clinicianVerified || r.metadata?.clinician_verified),
        badge: "Lab",
      };
    });

  const rawObservations: LabObservationItem[] = resources
    .filter((r: any) => r.resource_type === "Observation")
    .map((r: any) => {
      const testName = r.resource_data?.code?.text || "Observation";
      const rawLatest = r.resource_data?.valueString || "Recorded";
      const normRes = normalizeLabValueString(testName, rawLatest);
      const latest = normRes.display;
      const normal = r.resource_data?.referenceRange?.[0]?.text || "From uploaded report";
      const storedStatus = r.resource_data?.interpretation?.[0]?.text;
      const docMeta = r.bundle_id ? bundleMetaMap.get(r.bundle_id) : undefined;
      const sourceTrust =
        r.resource_data?.sourceTrust ||
        r.metadata?.source_trust ||
        (docMeta ? "patient_self_uploaded" : "hospital_verified");
      return {
        test: testName,
        latest,
        normal,
        status: storedStatus || computeLabStatus(latest, normal),
        date:
          r.resource_data?.reportMeta?.reportDate ||
          docMeta?.reportDate ||
          (r.ingested_at ? new Date(r.ingested_at).toLocaleDateString() : "Today"),
        bundleId: r.resource_data?.reportMeta?.bundleId || r.bundle_id,
        filename: r.resource_data?.reportMeta?.filename || docMeta?.filename || "Uploaded Report",
        facility:
          r.resource_data?.reportMeta?.facility ||
          docMeta?.facility ||
          r.source_organization_name ||
          "Uploaded Lab",
        sourceTrust,
        unitConverted: normRes.converted,
      };
    });

  // Prefer hospital_verified over patient_self_uploaded when same test + date exist
  const dedupMap = new Map<string, LabObservationItem>();
  for (const obs of rawObservations) {
    const key = `${obs.test.trim().toLowerCase()}::${obs.date}`;
    const existing = dedupMap.get(key);
    if (!existing) {
      dedupMap.set(key, obs);
    } else if (existing.sourceTrust !== "hospital_verified" && obs.sourceTrust === "hospital_verified") {
      dedupMap.set(key, obs);
    }
  }
  const observations = Array.from(dedupMap.values());

  const enrichedDocs = docs.map((d: any) => {
    if (d.details !== d.filename) return d;
    const relatedObs = observations.filter((o) => o.bundleId && o.bundleId === d.bundleId);
    if (relatedObs.length === 0) return d;
    const flagged = relatedObs.filter((o) => o.status === "High" || o.status === "Low");
    const summary =
      flagged.length > 0
        ? `${relatedObs.length} lab parameters analyzed. Flagged out-of-range (${flagged.length}): ${flagged
            .slice(0, 4)
            .map((f) => `${f.test} (${f.latest} - ${f.status})`)
            .join(", ")}.`
        : `${relatedObs.length} lab parameters analyzed. All checked values within reference range.`;
    return { ...d, details: `${d.filename} — ${summary}` };
  });

  return { docs: enrichedDocs, observations };
}
