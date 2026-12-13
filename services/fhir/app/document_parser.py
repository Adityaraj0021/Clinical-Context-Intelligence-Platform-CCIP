"""
Multi-Format Healthcare Document Parser

Detects and parses clinical records across:
- FHIR R4 JSON (.json)
- FHIR R4 XML & HL7 CDA / C-CDA (.xml)
- HL7 v2.x messages (.hl7)
- PDF documents (.pdf)
- Images via Tesseract OCR (.jpg, .jpeg, .png, .tiff, .webp)
- Tabular lab exports (.csv)
- Word documents & plain text (.docx, .txt, .rtf)
- DICOM medical imaging metadata (.dcm)
"""

from __future__ import annotations

import csv
import io
import json
import re
try:
    import defusedxml.ElementTree as ET
except ImportError:
    import xml.etree.ElementTree as _stdlib_ET

    class _SafeET:
        ParseError = _stdlib_ET.ParseError

        @staticmethod
        def fromstring(text: str | bytes):
            raw = text.decode("utf-8", errors="ignore") if isinstance(text, bytes) else text
            if re.search(r"<!(DOCTYPE|ENTITY)\b", raw, re.IGNORECASE):
                raise ValueError("XML DOCTYPE/ENTITY declarations are forbidden for security")
            return _stdlib_ET.fromstring(text)

    ET = _SafeET()
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from app.ocr_pipeline import run_tiered_image_ocr, run_tiered_pdf_ocr
from app.prescription_normalizer import extract_prescription_candidates, looks_like_prescription


SUPPORTED_EXTENSIONS = {
    ".pdf": "pdf",
    ".jpg": "image",
    ".jpeg": "image",
    ".png": "image",
    ".tiff": "image",
    ".tif": "image",
    ".webp": "image",
    ".json": "fhir_json",
    ".xml": "xml",
    ".hl7": "hl7_v2",
    ".csv": "csv",
    ".docx": "docx",
    ".txt": "text",
    ".rtf": "text",
    ".dcm": "dicom",
}


@dataclass
class PatientIdentifiers:
    name: str | None = None
    dob: str | None = None
    abha_or_mrn: str | None = None
    gender: str | None = None


@dataclass
class ParsedDocument:
    detected_format: str
    document_type: str
    extracted_text: str
    patient_identifiers: PatientIdentifiers = field(default_factory=PatientIdentifiers)
    observations: list[dict[str, Any]] = field(default_factory=list)
    fhir_bundle: dict[str, Any] | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


def detect_format(filename: str, content_type: str | None, data: bytes) -> str:
    """Detect healthcare document format from extension, MIME type, and magic bytes."""
    ext = Path(filename or "").suffix.lower()
    if ext in SUPPORTED_EXTENSIONS:
        fmt = SUPPORTED_EXTENSIONS[ext]
        if fmt == "xml":
            return _classify_xml(data)
        return fmt

    if content_type:
        ct = content_type.lower()
        if "pdf" in ct:
            return "pdf"
        if "image/" in ct:
            return "image"
        if "json" in ct:
            return "fhir_json"
        if "xml" in ct:
            return _classify_xml(data)
        if "csv" in ct:
            return "csv"
        if "dicom" in ct:
            return "dicom"

    if data.startswith(b"%PDF"):
        return "pdf"
    if len(data) > 132 and data[128:132] == b"DICM":
        return "dicom"
    if data.lstrip().startswith(b"{"):
        return "fhir_json"
    if data.lstrip().startswith(b"<"):
        return _classify_xml(data)
    if data.lstrip().startswith(b"MSH|"):
        return "hl7_v2"
    raise ValueError(f"Unsupported file format: {filename} ({content_type or 'unknown'})")


def _classify_xml(data: bytes) -> str:
    head = data[:1024].decode("utf-8", errors="ignore")
    if "ClinicalDocument" in head:
        return "cda_xml"
    return "fhir_xml"


def parse_document(filename: str, content_type: str | None, data: bytes) -> ParsedDocument:
    """Parse any supported healthcare document into text, patient identifiers, and observations."""
    fmt = detect_format(filename, content_type, data)
    parsers = {
        "fhir_json": _parse_fhir_json,
        "fhir_xml": _parse_fhir_xml,
        "cda_xml": _parse_cda_xml,
        "hl7_v2": _parse_hl7_v2,
        "pdf": _parse_pdf,
        "image": _parse_image,
        "csv": _parse_csv,
        "docx": _parse_docx,
        "text": _parse_text,
        "dicom": _parse_dicom,
    }
    doc = parsers[fmt](data)
    if not doc.observations and doc.extracted_text:
        doc.observations = _extract_lab_observations_from_text(doc.extracted_text)
    if doc.extracted_text:
        _fill_identifiers_from_text(doc.extracted_text, doc.patient_identifiers)
        _fill_report_metadata_from_text(doc.extracted_text, doc.metadata)
        if not doc.metadata.get("medications") and looks_like_prescription(doc.extracted_text, filename):
            meds, ambiguous = extract_prescription_candidates(
                doc.extracted_text,
                base_confidence=float(doc.metadata.get("average_confidence", 0.85)),
            )
            if meds:
                doc.metadata["medications"] = [m.model_dump() for m in meds]
                doc.metadata["ambiguous_tokens"] = ambiguous
                doc.document_type = "Prescription"
    for obs in doc.observations:
        if not obs.get("status"):
            obs["status"] = evaluate_observation_status(obs.get("value"), obs.get("reference_range"))
    doc.metadata["summary"] = build_deterministic_summary(doc.observations, doc.metadata)
    return doc


def _parse_fhir_json(data: bytes) -> ParsedDocument:
    payload = json.loads(data.decode("utf-8"))
    ident = PatientIdentifiers()
    observations: list[dict[str, Any]] = []
    entries = payload.get("entry", []) if payload.get("resourceType") == "Bundle" else [{"resource": payload}]
    lines: list[str] = []

    for entry in entries:
        res = entry.get("resource", {})
        rtype = res.get("resourceType")
        if rtype == "Patient":
            names = res.get("name", [])
            if names:
                n = names[0]
                ident.name = n.get("text") or " ".join(n.get("given", []) + ([n["family"]] if n.get("family") else []))
            ident.dob = res.get("birthDate")
            ident.gender = res.get("gender")
            for identifier in res.get("identifier", []):
                if identifier.get("value"):
                    ident.abha_or_mrn = identifier["value"]
                    break
        elif rtype == "Observation":
            code = res.get("code", {}).get("text") or _first_coding_display(res.get("code", {})) or "Observation"
            vq = res.get("valueQuantity", {})
            val = vq.get("value", res.get("valueString"))
            unit = vq.get("unit", "")
            observations.append({"test": code, "value": val, "unit": unit})
            lines.append(f"{code}: {val} {unit}".strip())
        elif rtype == "Condition":
            code = res.get("code", {}).get("text") or _first_coding_display(res.get("code", {}))
            if code:
                lines.append(f"Condition: {code}")
        elif rtype == "DiagnosticReport":
            code = res.get("code", {}).get("text") or _first_coding_display(res.get("code", {})) or "DiagnosticReport"
            lines.append(f"DiagnosticReport: {code} - {res.get('conclusion', '')}".strip())

    return ParsedDocument(
        detected_format="fhir_json",
        document_type="DiagnosticReport",
        extracted_text="\n".join(lines) or json.dumps(payload, indent=2)[:4000],
        patient_identifiers=ident,
        observations=observations,
        fhir_bundle=payload if payload.get("resourceType") == "Bundle" else None,
    )


def _first_coding_display(code_obj: dict[str, Any]) -> str | None:
    codings = code_obj.get("coding", [])
    if codings:
        return codings[0].get("display") or codings[0].get("code")
    return None


def _parse_fhir_xml(data: bytes) -> ParsedDocument:
    root = ET.fromstring(data.decode("utf-8", errors="ignore"))
    text_parts = [elem.attrib["value"] for elem in root.iter() if "value" in elem.attrib]
    text = "\n".join(text_parts)
    return ParsedDocument(
        detected_format="fhir_xml",
        document_type="DiagnosticReport",
        extracted_text=text,
    )


def _parse_cda_xml(data: bytes) -> ParsedDocument:
    root = ET.fromstring(data.decode("utf-8", errors="ignore"))
    ns = {"cda": "urn:hl7-org:v3"}
    ident = PatientIdentifiers()

    patient_role = root.find(".//cda:recordTarget/cda:patientRole", ns) or root.find(".//recordTarget/patientRole")
    if patient_role is not None:
        id_el = patient_role.find("cda:id", ns) or patient_role.find("id")
        if id_el is not None:
            ident.abha_or_mrn = id_el.attrib.get("extension")
        patient = patient_role.find("cda:patient", ns) or patient_role.find("patient")
        if patient is not None:
            given = [el.text for el in patient.findall(".//cda:given", ns) + patient.findall(".//given") if el.text]
            family_el = patient.find(".//cda:family", ns) or patient.find(".//family")
            family = family_el.text if family_el is not None and family_el.text else ""
            if given or family:
                ident.name = " ".join(given + ([family] if family else []))
            birth_el = patient.find("cda:birthTime", ns) or patient.find("birthTime")
            if birth_el is not None and birth_el.attrib.get("value"):
                raw_dob = birth_el.attrib["value"][:8]
                if len(raw_dob) == 8 and raw_dob.isdigit():
                    ident.dob = f"{raw_dob[:4]}-{raw_dob[4:6]}-{raw_dob[6:8]}"

    texts = [el.text.strip() for el in root.iter() if el.text and el.text.strip()]
    return ParsedDocument(
        detected_format="cda_xml",
        document_type="DischargeSummary",
        extracted_text="\n".join(texts),
        patient_identifiers=ident,
    )

    


def _parse_hl7_v2(data: bytes) -> ParsedDocument:
    raw = data.decode("utf-8", errors="ignore")
    segments = [line.strip() for line in re.split(r"[\r\n]+", raw) if line.strip()]
    ident = PatientIdentifiers()
    observations: list[dict[str, Any]] = []
    lines: list[str] = []

    for seg in segments:
        fields = seg.split("|")
        tag = fields[0]
        if tag == "PID":
            if len(fields) > 3 and fields[3]:
                ident.abha_or_mrn = fields[3].split("^")[0]
            if len(fields) > 5 and fields[5]:
                parts = fields[5].split("^")
                family = parts[0] if len(parts) > 0 else ""
                given = parts[1] if len(parts) > 1 else ""
                ident.name = f"{given} {family}".strip()
            if len(fields) > 7 and fields[7]:
                raw_dob = fields[7][:8]
                if len(raw_dob) == 8 and raw_dob.isdigit():
                    ident.dob = f"{raw_dob[:4]}-{raw_dob[4:6]}-{raw_dob[6:8]}"
            if len(fields) > 8 and fields[8]:
                ident.gender = fields[8]
        elif tag == "OBX" and len(fields) > 5:
            test_name = fields[3].split("^")[1] if "^" in fields[3] else fields[3]
            val = fields[5]
            unit = fields[6].split("^")[0] if len(fields) > 6 else ""
            observations.append({"test": test_name, "value": val, "unit": unit})
            lines.append(f"{test_name}: {val} {unit}".strip())
        else:
            lines.append(seg)

    return ParsedDocument(
        detected_format="hl7_v2",
        document_type="DiagnosticReport",
        extracted_text="\n".join(lines),
        patient_identifiers=ident,
        observations=observations,
    )


def _parse_pdf(data: bytes) -> ParsedDocument:
    ocr_res = run_tiered_pdf_ocr(data)
    doc_type = "Prescription" if ocr_res.medications and not ocr_res.is_handwritten is False else "DiagnosticReport"
    return ParsedDocument(
        detected_format="pdf",
        document_type="Prescription" if ocr_res.medications else doc_type,
        extracted_text=ocr_res.extracted_text,
        metadata={
            "page_count": ocr_res.page_count,
            "extraction_tier": ocr_res.extraction_tier,
            "average_confidence": ocr_res.average_confidence,
            "is_handwritten": ocr_res.is_handwritten,
            "escalations": ocr_res.escalations,
            "ambiguous_tokens": ocr_res.ambiguous_tokens,
            "medications": ocr_res.medications,
        },
    )


def _parse_image(data: bytes) -> ParsedDocument:
    from PIL import Image

    image = Image.open(io.BytesIO(data))
    ocr_res = run_tiered_image_ocr(data)
    return ParsedDocument(
        detected_format="image",
        document_type="Prescription" if (ocr_res.medications or ocr_res.is_handwritten) else "DiagnosticReport",
        extracted_text=ocr_res.extracted_text,
        metadata={
            "width": image.width,
            "height": image.height,
            "image_format": image.format,
            "extraction_tier": ocr_res.extraction_tier,
            "average_confidence": ocr_res.average_confidence,
            "is_handwritten": ocr_res.is_handwritten,
            "escalations": ocr_res.escalations,
            "ambiguous_tokens": ocr_res.ambiguous_tokens,
            "medications": ocr_res.medications,
        },
    )


def _parse_csv(data: bytes) -> ParsedDocument:
    text_raw = data.decode("utf-8", errors="ignore")
    reader = csv.DictReader(io.StringIO(text_raw))
    ident = PatientIdentifiers()
    observations: list[dict[str, Any]] = []
    lines: list[str] = []

    for row in reader:
        lower = {k.strip().lower(): (v or "").strip() for k, v in row.items() if k}
        if not ident.name and (lower.get("patient_name") or lower.get("name")):
            ident.name = lower.get("patient_name") or lower.get("name")
        if not ident.dob and (lower.get("dob") or lower.get("date_of_birth")):
            ident.dob = lower.get("dob") or lower.get("date_of_birth")
        if not ident.abha_or_mrn and (lower.get("abha_number") or lower.get("abha_id") or lower.get("mrn")):
            ident.abha_or_mrn = lower.get("abha_number") or lower.get("abha_id") or lower.get("mrn")

        test = lower.get("test") or lower.get("test_name") or lower.get("parameter")
        val = lower.get("value") or lower.get("result")
        unit = lower.get("unit") or ""
        if test and val:
            observations.append({"test": test, "value": val, "unit": unit})
            lines.append(f"{test}: {val} {unit}".strip())
        else:
            lines.append(", ".join(f"{k}: {v}" for k, v in row.items() if v))

    return ParsedDocument(
        detected_format="csv",
        document_type="DiagnosticReport",
        extracted_text="\n".join(lines),
        patient_identifiers=ident,
        observations=observations,
    )


def _parse_docx(data: bytes) -> ParsedDocument:
    from docx import Document

    doc = Document(io.BytesIO(data))
    paragraphs = [p.text.strip() for p in doc.paragraphs if p.text.strip()]
    for table in doc.tables:
        for row in table.rows:
            cells = [c.text.strip() for c in row.cells if c.text.strip()]
            if cells:
                paragraphs.append(" | ".join(cells))
    return ParsedDocument(
        detected_format="docx",
        document_type="ClinicalNote",
        extracted_text="\n".join(paragraphs),
    )


def _parse_text(data: bytes) -> ParsedDocument:
    text = data.decode("utf-8", errors="ignore")
    return ParsedDocument(
        detected_format="text",
        document_type="ClinicalNote",
        extracted_text=text.strip(),
    )


def _parse_dicom(data: bytes) -> ParsedDocument:
    import pydicom

    ds = pydicom.dcmread(io.BytesIO(data), stop_before_pixels=True)
    raw_name = str(getattr(ds, "PatientName", "") or "").replace("^", " ").strip() or None
    raw_dob = str(getattr(ds, "PatientBirthDate", "") or "").strip()
    dob = f"{raw_dob[:4]}-{raw_dob[4:6]}-{raw_dob[6:8]}" if len(raw_dob) == 8 and raw_dob.isdigit() else None
    ident = PatientIdentifiers(
        name=raw_name,
        dob=dob,
        abha_or_mrn=str(getattr(ds, "PatientID", "") or "").strip() or None,
        gender=str(getattr(ds, "PatientSex", "") or "").strip() or None,
    )
    modality = str(getattr(ds, "Modality", "Unknown"))
    study = str(getattr(ds, "StudyDescription", "Imaging Study"))
    summary = f"DICOM Imaging Study | Modality: {modality} | Study: {study} | Patient: {raw_name or 'Unknown'}"
    return ParsedDocument(
        detected_format="dicom",
        document_type="ImagingStudy",
        extracted_text=summary,
        patient_identifiers=ident,
        metadata={"modality": modality, "study_description": study},
    )


def _fill_identifiers_from_text(text: str, ident: PatientIdentifiers) -> None:
    """Extract patient identifiers from unstructured report text if not already populated."""
    if not ident.name:
        m = re.search(r"(?:Patient\s*Name|Name)\s*[:\-]\s*([A-Za-z][A-Za-z\s\.]{1,60})", text, re.IGNORECASE)
        if m:
            ident.name = m.group(1).splitlines()[0].strip()
    if not ident.dob:
        m = re.search(
            r"(?:DOB|Date\s*of\s*Birth|Birth\s*Date)\s*[:\-]\s*(\d{4}[-/]\d{2}[-/]\d{2}|\d{2}[-/]\d{2}[-/]\d{4})",
            text,
            re.IGNORECASE,
        )
        if m:
            ident.dob = _normalize_date(m.group(1))
    if not ident.abha_or_mrn:
        m = re.search(
            r"(?:ABHA(?:\s*(?:ID|No|Number))?|MRN|Patient\s*ID)\s*[:\-]\s*([A-Za-z0-9\-]{4,32})",
            text,
            re.IGNORECASE,
        )
        if m:
            ident.abha_or_mrn = m.group(1).strip()


def _normalize_date(raw: str) -> str:
    cleaned = raw.replace("/", "-")
    parts = cleaned.split("-")
    if len(parts) == 3 and len(parts[2]) == 4:
        return f"{parts[2]}-{parts[1]}-{parts[0]}"
    return cleaned


def _extract_lab_observations_from_text(text: str) -> list[dict[str, Any]]:
    """Extract lab test name, value, unit, and reference range from structured report lines."""
    unit_group = (
        r"(?:g/dL|gm/dL|mg/dL|mg/dl|ug/dL|µg/dL|ng/mL|pg/mL|mIU/L|uIU/mL|µIU/mL|"
        r"U/L|IU/L|mmol/L|mEq/L|mL/min(?:/1\.73m2)?|mm/hr|10\^\d+/[a-zA-Zµ\.]+|"
        r"lakhs/cu\.mm|cells/cu\.mm|fL|pg|%)"
    )
    line_pattern = re.compile(
        rf"^\s*([A-Za-z][A-Za-z0-9\s/\-\(\),\.]+?)\s+"
        rf"(\d+(?:\.\d+)?)\s+"
        rf"({unit_group})"
        rf"(?:\s+(\d+(?:\.\d+)?\s*-\s*\d+(?:\.\d+)?|[<>]=?\s*\d+(?:\.\d+)?))?",
        re.IGNORECASE,
    )
    ignore_prefixes = (
        "page ", "age", "customer", "po no", "lab visit", "barcode", "order id",
        "collection", "report ", "sample ", "address", "this test", "comment",
        "note", "reference", "bio. ref", "test name",
    )

    results: list[dict[str, Any]] = []
    seen_tests: set[str] = set()
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.lower().startswith(ignore_prefixes):
            continue
        match = line_pattern.match(line)
        if not match:
            continue
        test_name = re.sub(r"\s+", " ", match.group(1)).strip(" :-")
        if len(test_name) < 2 or len(test_name) > 70:
            continue
        key = test_name.lower()
        if key in seen_tests:
            continue
        seen_tests.add(key)
        results.append({
            "test": test_name,
            "value": match.group(2),
            "unit": match.group(3).strip(),
            "reference_range": (match.group(4) or "").strip(),
        })
    return results


def _fill_report_metadata_from_text(text: str, metadata: dict[str, Any]) -> None:
    """Extract lab/hospital name, referring doctor, and report date from report text."""
    if not metadata.get("facility"):
        m = re.search(
            r"(?:Collected\s*Via|Performed\s*at|Lab\s*Name|Hospital|Clinic|Center)\s*[:\-]\s*([A-Za-z0-9\s\.,&\-\/]{3,60})",
            text,
            re.IGNORECASE,
        )
        if m:
            facility = m.group(1).splitlines()[0].strip(" :-.")
            if facility:
                metadata["facility"] = facility

    if not metadata.get("doctor_name"):
        m = re.search(
            r"(?:Referred\s*By|Consultant|Ordered\s*By|Doctor)\s*[:\-]\s*(Dr\.?\s*[A-Za-z][A-Za-z\s\.]{2,50})",
            text,
            re.IGNORECASE,
        )
        if m:
            doc_name = m.group(1).splitlines()[0].strip(" :-.")
            if len(doc_name) > 4:
                metadata["doctor_name"] = doc_name

    if not metadata.get("report_date"):
        m = re.search(
            r"(?:Report\s*Date|Collection\s*Date|Date)\s*[:\-]\s*(\d{1,2}[/-](?:[A-Za-z]{3}|\d{1,2})[/-]\d{2,4})",
            text,
            re.IGNORECASE,
        )
        if m:
            metadata["report_date"] = m.group(1).strip()


def evaluate_observation_status(value: Any, ref_range: str | None) -> str:
    """Compare numeric observation value against its reference range ('High', 'Low', 'Normal', or 'Verified')."""
    if value is None or not ref_range:
        return "Verified"
    try:
        num = float(str(value).strip())
    except ValueError:
        return "Verified"

    cleaned = ref_range.strip()
    band = re.match(r"^(\d+(?:\.\d+)?)\s*-\s*(\d+(?:\.\d+)?)$", cleaned)
    if band:
        low, high = float(band.group(1)), float(band.group(2))
        if num < low:
            return "Low"
        if num > high:
            return "High"
        return "Normal"

    upper = re.match(r"^<=?\s*(\d+(?:\.\d+)?)$", cleaned)
    if upper:
        return "High" if num > float(upper.group(1)) else "Normal"

    lower = re.match(r"^>=?\s*(\d+(?:\.\d+)?)$", cleaned)
    if lower:
        return "Low" if num < float(lower.group(1)) else "Normal"

    return "Verified"


def build_deterministic_summary(observations: list[dict[str, Any]], metadata: dict[str, Any]) -> str:
    """Build a factual, non-hallucinated clinical summary from extracted observations and metadata."""
    facility = metadata.get("facility")
    source_label = f" from {facility}" if facility else ""
    if not observations:
        return f"Clinical document ingested{source_label}."

    flagged = [o for o in observations if o.get("status") in ("High", "Low")]
    total = len(observations)
    if not flagged:
        return f"{total} lab parameters analyzed{source_label}. All checked values are within reference range."

    flagged_text = ", ".join(
        f"{o['test']} ({o['value']} {o.get('unit', '')} - {o['status']}, ref {o.get('reference_range', '')})".strip()
        for o in flagged[:5]
    )
    extra = f" (+{len(flagged) - 5} more)" if len(flagged) > 5 else ""
    return (
        f"{total} lab parameters analyzed{source_label}. "
        f"Flagged out-of-range ({len(flagged)}): {flagged_text}{extra}."
    )
