"""
Diagnostic & Referral Open-Loop Closure Engine.

Extracts advised investigations (HbA1c, Serum Creatinine, Biopsy, MRI, Echo, etc.)
from FHIR ServiceRequest/CarePlan/DiagnosticReport resources, tracks due dates & risk tiers,
closes matching open loops automatically when new results arrive, and escalates overdue loops.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from app.terminology import normalize_term


@dataclass
class ExtractedOrderLoop:
    expected_field: str
    normalized_code: str
    code_system: str
    risk_tier: str  # "critical" | "urgent" | "routine"
    priority: str   # "critical" | "high" | "medium"
    due_days: int
    context: str
    order_resource_id: str | None = None


_HIGH_RISK_INVESTIGATIONS: dict[str, tuple[str, str, str, str, int]] = {
    "biopsy": ("Biopsy / Histopathology", "33746-9", "LOINC", "critical", 14),
    "mri": ("MRI Imaging", "LP29684-5", "LOINC", "urgent", 21),
    "echocardiogram": ("Echocardiogram", "34552-0", "LOINC", "urgent", 21),
    "echo": ("Echocardiogram", "34552-0", "LOINC", "urgent", 21),
    "troponin": ("Troponin", "10839-9", "LOINC", "critical", 1),
    "ecg": ("12-Lead ECG", "11524-6", "LOINC", "critical", 1),
    "hba1c": ("Hemoglobin A1c", "4548-4", "LOINC", "routine", 90),
    "serum creatinine": ("Creatinine [Mass/volume] in Serum", "2160-0", "LOINC", "urgent", 30),
    "creatinine": ("Creatinine [Mass/volume] in Serum", "2160-0", "LOINC", "urgent", 30),
    "egfr": ("Glomerular filtration rate", "33914-3", "LOINC", "urgent", 30),
    "sputum afb": ("Mycobacterium tuberculosis AFB", "11477-7", "LOINC", "critical", 7),
}

_ADVISED_RE = re.compile(
    r"(?:advised|order(?:ed)?|repeat|follow[\s-]*up|recommend(?:ed)?|pending)\s*[:\-]?\s*([A-Za-z0-9\s/\-\(\)]{3,80})",
    re.IGNORECASE,
)


def extract_orders_from_fhir_resources(resources: list[dict[str, Any]]) -> list[ExtractedOrderLoop]:
    """Extract structured advised investigation orders from ServiceRequest, CarePlan, and notes."""
    orders: list[ExtractedOrderLoop] = []
    seen_keys: set[str] = set()

    for res in resources:
        rdata = res.get("resource_data") or {}
        rtype = rdata.get("resourceType") or res.get("resource_type")
        res_id = str(res.get("id") or "")

        if rtype == "ServiceRequest":
            code_obj = rdata.get("code") or {}
            coding = (code_obj.get("coding") or [{}])[0]
            label = code_obj.get("text") or coding.get("display") or ""
            if label:
                loop = _build_order_loop(label, coding.get("code"), coding.get("system"), res_id, "FHIR ServiceRequest")
                if loop.normalized_code not in seen_keys:
                    seen_keys.add(loop.normalized_code)
                    orders.append(loop)

        elif rtype == "CarePlan":
            for act in rdata.get("activity") or []:
                detail = act.get("detail") or {}
                code_obj = detail.get("code") or {}
                coding = (code_obj.get("coding") or [{}])[0]
                label = code_obj.get("text") or coding.get("display") or detail.get("description") or ""
                if label:
                    loop = _build_order_loop(label, coding.get("code"), coding.get("system"), res_id, "FHIR CarePlan")
                    if loop.normalized_code not in seen_keys:
                        seen_keys.add(loop.normalized_code)
                        orders.append(loop)

        elif rtype in ("DiagnosticReport", "DocumentReference"):
            text_blob = "\n".join(
                str(x) for x in [rdata.get("conclusion"), rdata.get("description"), rdata.get("extractedText")] if x
            )
            for m in _ADVISED_RE.finditer(text_blob):
                snippet = m.group(1).strip()
                for kw, (canon, code, system, tier, days) in _HIGH_RISK_INVESTIGATIONS.items():
                    if kw in snippet.lower() and code not in seen_keys:
                        seen_keys.add(code)
                        orders.append(
                            ExtractedOrderLoop(
                                expected_field=canon,
                                normalized_code=code,
                                code_system=system,
                                risk_tier=tier,
                                priority="critical" if tier == "critical" else ("high" if tier == "urgent" else "medium"),
                                due_days=days,
                                context=f"Advised in {rtype}: {snippet[:120]}",
                                order_resource_id=res_id or None,
                            )
                        )
    return orders


def _build_order_loop(
    label: str,
    explicit_code: str | None,
    explicit_system: str | None,
    res_id: str | None,
    source_kind: str,
) -> ExtractedOrderLoop:
    lowered = label.strip().lower()
    for kw, (canon, code, system, tier, days) in _HIGH_RISK_INVESTIGATIONS.items():
        if kw in lowered:
            return ExtractedOrderLoop(
                expected_field=canon,
                normalized_code=explicit_code or code,
                code_system=explicit_system or system,
                risk_tier=tier,
                priority="critical" if tier == "critical" else ("high" if tier == "urgent" else "medium"),
                due_days=days,
                context=f"Ordered via {source_kind}: {label}",
                order_resource_id=res_id or None,
            )

    norm = normalize_term(label, category="observation")
    code = explicit_code or norm.code or label.strip().lower().replace(" ", "_")
    system = explicit_system or (norm.system if norm.system != "UNMAPPED" else "LOCAL")
    return ExtractedOrderLoop(
        expected_field=norm.canonical_name or label.strip(),
        normalized_code=code,
        code_system=system,
        risk_tier="routine",
        priority="medium",
        due_days=30,
        context=f"Ordered via {source_kind}: {label}",
        order_resource_id=res_id or None,
    )


def match_result_to_loop(
    loop_code: str | None,
    loop_field: str | None,
    result_resources: list[dict[str, Any]],
    after_dt: datetime | None = None,
) -> dict[str, Any] | None:
    """Find a fulfilling Observation or DiagnosticReport matching the open loop's LOINC/name."""
    target_code = (loop_code or "").strip().lower()
    target_field = (loop_field or "").strip().lower()

    for res in result_resources:
        rdata = res.get("resource_data") or {}
        rtype = rdata.get("resourceType") or res.get("resource_type")
        if rtype not in ("Observation", "DiagnosticReport"):
            continue
        code_obj = rdata.get("code") or {}
        coding = (code_obj.get("coding") or [{}])[0]
        res_code = (coding.get("code") or "").strip().lower()
        res_text = (code_obj.get("text") or coding.get("display") or "").strip().lower()
        norm = normalize_term(res_text, category="observation") if res_text else None
        norm_code = (norm.code or "").strip().lower() if norm and norm.system == "LOINC" else ""

        code_match = bool(target_code and target_code in {res_code, norm_code})
        name_match = bool(target_field and (target_field in res_text or res_text in target_field))
        if not (code_match or name_match):
            continue

        if after_dt is not None:
            raw_dt = rdata.get("effectiveDateTime") or res.get("ingested_at")
            if raw_dt:
                try:
                    res_dt = datetime.fromisoformat(str(raw_dt).replace("Z", "+00:00"))
                    if res_dt.tzinfo is None:
                        res_dt = res_dt.replace(tzinfo=timezone.utc)
                    cmp_dt = after_dt if after_dt.tzinfo else after_dt.replace(tzinfo=timezone.utc)
                    if res_dt < cmp_dt - timedelta(days=1):
                        continue
                except ValueError:
                    pass
        return res
    return None
