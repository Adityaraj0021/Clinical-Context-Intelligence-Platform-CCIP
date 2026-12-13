"""
Cross-Lab Unit Normalization, Same-Sample Deduplication, Derived Scores (CKD-EPI eGFR),
and Organ-Trend Velocity Alerts.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from app.terminology import normalize_term


@dataclass(frozen=True)
class UnitConversionRule:
    canonical_unit: str
    conversions: dict[str, float]  # lowercase unit -> factor to multiply by to obtain canonical_unit


# Canonical conversion table keyed by LOINC code
LOINC_UNIT_RULES: dict[str, UnitConversionRule] = {
    # Fasting Glucose & Blood/Serum Glucose (canonical: mg/dL)
    "1558-6": UnitConversionRule("mg/dL", {"mg/dl": 1.0, "mmol/l": 18.0182, "g/l": 100.0}),
    "2339-0": UnitConversionRule("mg/dL", {"mg/dl": 1.0, "mmol/l": 18.0182, "g/l": 100.0}),
    "2345-7": UnitConversionRule("mg/dL", {"mg/dl": 1.0, "mmol/l": 18.0182, "g/l": 100.0}),
    # Serum Creatinine (canonical: mg/dL)
    "2160-0": UnitConversionRule("mg/dL", {"mg/dl": 1.0, "umol/l": 1.0 / 88.4, "µmol/l": 1.0 / 88.4, "mmol/l": 11.312}),
    # Hemoglobin (canonical: g/dL)
    "718-7": UnitConversionRule("g/dL", {"g/dl": 1.0, "gm/dl": 1.0, "g/l": 0.1, "mmol/l": 1.6114}),
    # Total Cholesterol (canonical: mg/dL)
    "2093-3": UnitConversionRule("mg/dL", {"mg/dl": 1.0, "mmol/l": 38.67}),
    # Total Bilirubin (canonical: mg/dL)
    "1975-2": UnitConversionRule("mg/dL", {"mg/dl": 1.0, "umol/l": 1.0 / 17.1, "µmol/l": 1.0 / 17.1}),
    # HbA1c (canonical: %)
    "4548-4": UnitConversionRule("%", {"%": 1.0}),
}


@dataclass
class NormalizedLabValue:
    loinc_code: str
    canonical_name: str
    original_value: float | None
    original_unit: str
    canonical_value: float | None
    canonical_unit: str
    converted: bool = False


def parse_numeric_and_unit(raw_value: Any, explicit_unit: str | None = None) -> tuple[float | None, str]:
    if isinstance(raw_value, (int, float)):
        return float(raw_value), (explicit_unit or "").strip()
    text = str(raw_value or "").strip()
    m = re.match(r"^\s*(-?\d+(?:\.\d+)?)\s*([A-Za-zµ%/.0-9^]+)?", text)
    if not m:
        return None, (explicit_unit or "").strip()
    val = float(m.group(1))
    unit = (explicit_unit or m.group(2) or "").strip()
    return val, unit


def normalize_lab_value(
    loinc_or_name: str,
    raw_value: Any,
    unit: str | None = None,
) -> NormalizedLabValue:
    """Convert an incoming lab value to its canonical clinical unit based on LOINC code or test name."""
    norm = normalize_term(loinc_or_name, category="observation")
    loinc = norm.code if norm.system == "LOINC" else loinc_or_name.strip()
    canon_name = norm.canonical_name if norm.system == "LOINC" else loinc_or_name.strip()

    val, raw_unit = parse_numeric_and_unit(raw_value, unit)
    rule = LOINC_UNIT_RULES.get(loinc)
    if not rule or val is None:
        return NormalizedLabValue(
            loinc_code=loinc,
            canonical_name=canon_name,
            original_value=val,
            original_unit=raw_unit,
            canonical_value=val,
            canonical_unit=raw_unit,
            converted=False,
        )

    unit_key = raw_unit.lower().replace("μ", "µ")
    factor = rule.conversions.get(unit_key)
    if factor is None:
        return NormalizedLabValue(
            loinc_code=loinc,
            canonical_name=canon_name,
            original_value=val,
            original_unit=raw_unit,
            canonical_value=val,
            canonical_unit=raw_unit or rule.canonical_unit,
            converted=False,
        )

    canon_val = round(val * factor, 2)
    return NormalizedLabValue(
        loinc_code=loinc,
        canonical_name=canon_name,
        original_value=val,
        original_unit=raw_unit,
        canonical_value=canon_val,
        canonical_unit=rule.canonical_unit,
        converted=(unit_key != rule.canonical_unit.lower()),
    )


def _trust_rank(source_trust: str | None) -> int:
    return 2 if (source_trust or "").lower() == "hospital_verified" else 1


def _sample_day(date_str: Any) -> str:
    s = str(date_str or "").strip()
    if len(s) >= 10 and re.match(r"^\d{4}-\d{2}-\d{2}", s):
        return s[:10]
    return s or "unknown"


def deduplicate_same_sample_observations(observations: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """
    When both hospital_verified and patient_self_uploaded observations report the same LOINC/test
    on the same date, prefer hospital_verified while retaining provenance_links.
    """
    grouped: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for obs in observations:
        code = str(obs.get("loinc_code") or obs.get("test") or "").strip().lower()
        day = _sample_day(obs.get("date") or obs.get("effective_date"))
        grouped.setdefault((code, day), []).append(obs)

    deduped: list[dict[str, Any]] = []
    for (_, _), group in grouped.items():
        group_sorted = sorted(group, key=lambda o: _trust_rank(o.get("source_trust")), reverse=True)
        winner = dict(group_sorted[0])
        winner["provenance_links"] = [
            {
                "resource_id": o.get("resource_id"),
                "source_trust": o.get("source_trust") or "patient_self_uploaded",
                "facility": o.get("facility"),
                "original_value": o.get("original_value"),
                "original_unit": o.get("original_unit"),
            }
            for o in group_sorted
        ]
        deduped.append(winner)

    deduped.sort(key=lambda o: str(o.get("date") or o.get("effective_date") or ""))
    return deduped


def compute_ckd_epi_egfr(
    creatinine_mg_dl: float,
    age_years: float,
    sex: str | None,
) -> dict[str, Any] | None:
    """Compute 2021 race-free CKD-EPI eGFR (mL/min/1.73m2) from Serum Creatinine in mg/dL."""
    if creatinine_mg_dl <= 0 or age_years <= 0:
        return None
    is_female = (sex or "").strip().lower() in ("f", "female")
    kappa = 0.7 if is_female else 0.9
    alpha = -0.241 if is_female else -0.302
    sex_mult = 1.012 if is_female else 1.0

    ratio = creatinine_mg_dl / kappa
    egfr = 142.0 * (min(ratio, 1.0) ** alpha) * (max(ratio, 1.0) ** -1.200) * (0.9938 ** age_years) * sex_mult
    egfr_rounded = round(egfr, 1)

    stage = "G1 (Normal/High)"
    if egfr_rounded < 15:
        stage = "G5 (Kidney Failure)"
    elif egfr_rounded < 30:
        stage = "G4 (Severely Decreased)"
    elif egfr_rounded < 45:
        stage = "G3b (Moderately-Severely Decreased)"
    elif egfr_rounded < 60:
        stage = "G3a (Mildly-Moderately Decreased)"
    elif egfr_rounded < 90:
        stage = "G2 (Mildly Decreased)"

    return {
        "egfr": egfr_rounded,
        "unit": "mL/min/1.73m2",
        "equation": "CKD-EPI-2021",
        "stage": stage,
        "creatinine_mg_dl": round(creatinine_mg_dl, 2),
    }


@dataclass
class VelocityAlert:
    loinc_code: str
    test_name: str
    severity: str  # "critical" | "high" | "moderate"
    direction: str  # "rapid_rise" | "rapid_drop"
    previous_value: float
    latest_value: float
    unit: str
    delta: float
    days_elapsed: float | None
    message: str


def _parse_iso_dt(raw: Any) -> datetime | None:
    if isinstance(raw, datetime):
        return raw
    if not raw:
        return None
    try:
        return datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
    except ValueError:
        return None


def detect_velocity_alerts(observations: list[dict[str, Any]]) -> list[VelocityAlert]:
    """Flag acute organ-trend velocity changes across sequential normalized observations."""
    by_loinc: dict[str, list[dict[str, Any]]] = {}
    for obs in observations:
        loinc = str(obs.get("loinc_code") or "").strip()
        val = obs.get("canonical_value")
        if not loinc or val is None:
            continue
        by_loinc.setdefault(loinc, []).append(obs)

    alerts: list[VelocityAlert] = []
    for loinc, pts in by_loinc.items():
        if len(pts) < 2:
            continue
        pts.sort(key=lambda o: str(o.get("date") or o.get("effective_date") or ""))
        prev, latest = pts[-2], pts[-1]
        v1 = float(prev["canonical_value"])
        v2 = float(latest["canonical_value"])
        delta = round(v2 - v1, 2)
        dt1 = _parse_iso_dt(prev.get("date") or prev.get("effective_date"))
        dt2 = _parse_iso_dt(latest.get("date") or latest.get("effective_date"))
        days = round((dt2 - dt1).total_seconds() / 86400.0, 1) if (dt1 and dt2) else None

        # Creatinine acute kidney injury velocity: >= 0.3 mg/dL rise or >= 1.5x baseline
        if loinc == "2160-0" and (delta >= 0.3 or (v1 > 0 and v2 / v1 >= 1.5)):
            alerts.append(
                VelocityAlert(
                    loinc_code=loinc,
                    test_name=latest.get("canonical_name") or "Serum Creatinine",
                    severity="critical" if (v2 / max(v1, 0.1) >= 2.0 or delta >= 0.8) else "high",
                    direction="rapid_rise",
                    previous_value=v1,
                    latest_value=v2,
                    unit=latest.get("canonical_unit") or "mg/dL",
                    delta=delta,
                    days_elapsed=days,
                    message=(
                        f"Acute Serum Creatinine rise: {v1} -> {v2} {latest.get('canonical_unit', 'mg/dL')} "
                        f"(+{delta}; KDIGO AKI velocity threshold met)"
                    ),
                )
            )
        # Hemoglobin acute drop: >= 2.0 g/dL decrease
        elif loinc == "718-7" and delta <= -2.0:
            alerts.append(
                VelocityAlert(
                    loinc_code=loinc,
                    test_name=latest.get("canonical_name") or "Hemoglobin",
                    severity="critical" if v2 < 7.0 or delta <= -3.0 else "high",
                    direction="rapid_drop",
                    previous_value=v1,
                    latest_value=v2,
                    unit=latest.get("canonical_unit") or "g/dL",
                    delta=delta,
                    days_elapsed=days,
                    message=(
                        f"Acute Hemoglobin drop: {v1} -> {v2} {latest.get('canonical_unit', 'g/dL')} "
                        f"({delta}); evaluate for acute bleeding or hemolysis"
                    ),
                )
            )
        # Glucose rapid spike: >= 120 mg/dL jump and >= 250 mg/dL
        elif loinc in ("1558-6", "2339-0", "2345-7") and delta >= 120.0 and v2 >= 250.0:
            alerts.append(
                VelocityAlert(
                    loinc_code=loinc,
                    test_name=latest.get("canonical_name") or "Blood Glucose",
                    severity="high",
                    direction="rapid_rise",
                    previous_value=v1,
                    latest_value=v2,
                    unit=latest.get("canonical_unit") or "mg/dL",
                    delta=delta,
                    days_elapsed=days,
                    message=f"Rapid glycemic surge: {v1} -> {v2} mg/dL (+{delta})",
                )
            )
    return alerts
