"""
Indian Prescription Shorthand Normalizer & Strict Pydantic Extraction Schema.
"""

from __future__ import annotations

import re
from typing import Literal
from pydantic import BaseModel, Field

INDIAN_FREQUENCY_MAP: dict[str, str] = {
    "od": "once daily",
    "bd": "twice daily",
    "bid": "twice daily",
    "tds": "three times daily",
    "tid": "three times daily",
    "qid": "four times daily",
    "hs": "at bedtime",
    "sos": "as needed",
    "stat": "immediately",
    "1-0-1": "morning & night (twice daily)",
    "1-1-1": "morning, afternoon & night (three times daily)",
    "1-0-0": "morning only (once daily)",
    "0-0-1": "night only (once daily)",
    "0-1-0": "afternoon only (once daily)",
}

INDIAN_TIMING_MAP: dict[str, str] = {
    "ac": "before food",
    "pc": "after food",
    "before food": "before food",
    "after food": "after food",
    "empty stomach": "before food (empty stomach)",
    "bedtime": "bedtime",
    "hs": "bedtime",
}


class ExtractedMedicationItem(BaseModel):
    brand_or_name: str = Field(..., min_length=1)
    strength: str | None = None
    frequency_raw: str | None = None
    frequency_normalized: str | None = None
    timing: str | None = None
    duration_days: int | None = None
    confidence: float = Field(..., ge=0.0, le=1.0)
    source_span: str | None = None
    needs_review: bool = False


class StructuredPrescriptionExtraction(BaseModel):
    extraction_tier: Literal["tier1_native_pdf", "tier2_rapidocr", "tier3_vlm"]
    average_confidence: float = Field(..., ge=0.0, le=1.0)
    is_handwritten: bool = False
    escalations: list[str] = Field(default_factory=list)
    ambiguous_tokens: list[str] = Field(default_factory=list)
    medications: list[ExtractedMedicationItem] = Field(default_factory=list)
    raw_text: str = ""


_MED_LINE_RE = re.compile(
    r"^\s*(?:rx\s*[:.\-]?\s*)?(?:tab\.?|cap\.?|syr\.?|inj\.?)?\s*"
    r"([A-Za-z][A-Za-z0-9\-]{2,40}(?:\s+[A-Za-z0-9\-]{2,20})?)"
    r"(?:\s+(\d+(?:\.\d+)?\s*(?:mg|mcg|g|ml|iu)))?"
    r"(?:\s+([01]-[01]-[01]|OD|BD|BID|TDS|TID|QID|HS|SOS|STAT))?"
    r"(?:\s+(AC|PC|before\s+food|after\s+food))?"
    r"(?:\s*(?:x|for)\s*(\d+)\s*d(?:ays?)?)?",
    re.IGNORECASE,
)

_HANDWRITING_MARKERS = ("rx", "handwritten", "whatsapp", "prescription", "tab.", "cap.", "1-0-1", "bd", "tds", "od")


def looks_like_prescription(text: str, filename: str = "") -> bool:
    lowered = f"{filename}\n{text}".lower()
    hits = sum(1 for m in _HANDWRITING_MARKERS if m in lowered)
    return hits >= 2 or "rx" in lowered.splitlines()[:3] or "prescription" in (filename or "").lower()


def normalize_shorthand_frequency(raw: str | None) -> str | None:
    if not raw:
        return None
    return INDIAN_FREQUENCY_MAP.get(raw.strip().lower(), raw.strip())


def normalize_shorthand_timing(raw: str | None) -> str | None:
    if not raw:
        return None
    return INDIAN_TIMING_MAP.get(raw.strip().lower(), raw.strip())


def extract_prescription_candidates(
    text: str,
    base_confidence: float = 0.85,
) -> tuple[list[ExtractedMedicationItem], list[str]]:
    """Deterministically parse prescription lines into structured medication candidates with per-field confidence."""
    items: list[ExtractedMedicationItem] = []
    ambiguous: list[str] = []

    for line in (text or "").splitlines():
        stripped = line.strip()
        if not stripped or len(stripped) < 4:
            continue
        # Skip obvious headers/lab rows
        if re.search(r"(?:patient\s*name|abha|report\s*date|reference\s*range|mg/dl|g/dl|mmol/l)", stripped, re.I):
            continue
        m = _MED_LINE_RE.match(stripped)
        if not m:
            continue
        med_name = (m.group(1) or "").strip()
        if med_name.lower() in ("name", "date", "age", "sex", "doctor", "hospital", "clinic", "diagnosis"):
            continue
        strength = m.group(2).strip() if m.group(2) else None
        freq_raw = m.group(3).strip() if m.group(3) else None
        timing_raw = m.group(4).strip() if m.group(4) else None
        dur_raw = int(m.group(5)) if m.group(5) else None

        # Require either clinical Rx prefix, strength, or dosing shorthand to avoid false positives on plain notes
        has_rx_signal = bool(
            re.match(r"^(?:rx|tab\.?|cap\.?|syr\.?|inj\.?)\b", stripped, re.I) or strength or freq_raw
        )
        if not has_rx_signal:
            continue

        conf = base_confidence
        if not strength:
            conf -= 0.08
        if not freq_raw:
            conf -= 0.08
        if "?" in stripped or re.search(r"[^\x20-\x7E]", stripped):
            conf -= 0.20
            ambiguous.append(stripped[:60])
        conf = round(max(0.10, min(0.99, conf)), 2)

        items.append(
            ExtractedMedicationItem(
                brand_or_name=med_name,
                strength=strength,
                frequency_raw=freq_raw,
                frequency_normalized=normalize_shorthand_frequency(freq_raw),
                timing=normalize_shorthand_timing(timing_raw),
                duration_days=dur_raw,
                confidence=conf,
                source_span=stripped[:120],
                needs_review=(conf < 0.80),
            )
        )

    return items, ambiguous
