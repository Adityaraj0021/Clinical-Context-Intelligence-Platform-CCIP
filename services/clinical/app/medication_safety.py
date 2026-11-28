"""
Medication Safety Engine:
- Drug-drug interaction checks
- Duplicate therapy detection across normalized generics/brands
- Drug-allergy cross-checks
"""

from __future__ import annotations

from dataclasses import dataclass
from app.terminology import normalize_medication

# Pairwise interactions keyed by sorted (generic_a_lower, generic_b_lower)
DRUG_INTERACTIONS: dict[tuple[str, str], tuple[str, str]] = {
    ("aspirin", "warfarin"): ("high", "Increased risk of major gastrointestinal and systemic bleeding"),
    ("clopidogrel", "warfarin"): ("high", "Combined antiplatelet + anticoagulant therapy elevates bleeding risk"),
    ("aspirin", "ibuprofen"): ("moderate", "Ibuprofen may attenuate cardioprotective antiplatelet effect of aspirin and increase GI risk"),
    ("ibuprofen", "telmisartan"): ("moderate", "NSAIDs may reduce antihypertensive efficacy of ARBs and impair renal function"),
    ("amlodipine", "atorvastatin"): ("low", "Mildly increased systemic exposure; monitor for myopathy at high doses"),
}

ALLERGY_CLASS_MAP: dict[str, set[str]] = {
    "penicillin": {"penicillin"},
    "nsaid": {"nsaid", "antiplatelet"},
    "aspirin": {"antiplatelet", "nsaid"},
}


@dataclass
class SafetyAlert:
    alert_type: str  # "drug_interaction" | "duplicate_therapy" | "allergy"
    severity: str    # "high" | "moderate" | "low"
    medications: list[str]
    message: str


def check_medication_safety(
    medications: list[str],
    allergies: list[str] | None = None,
) -> list[SafetyAlert]:
    alerts: list[SafetyAlert] = []
    normalized = [normalize_medication(m) for m in medications if m and m.strip()]

    # 1. Duplicate therapy (same canonical generic appearing multiple times, e.g. Glycomet + Metformin)
    by_generic: dict[str, list[str]] = {}
    for n in normalized:
        key = n.canonical_name.lower()
        by_generic.setdefault(key, []).append(n.original)
    for generic, originals in by_generic.items():
        if len(originals) > 1:
            alerts.append(
                SafetyAlert(
                    alert_type="duplicate_therapy",
                    severity="high",
                    medications=originals,
                    message=f"Duplicate therapy detected for {generic.title()}: {', '.join(originals)}",
                )
            )

    # 2. Drug-drug interactions
    unique_generics = sorted(by_generic.keys())
    for i in range(len(unique_generics)):
        for j in range(i + 1, len(unique_generics)):
            pair = (unique_generics[i], unique_generics[j])
            if pair in DRUG_INTERACTIONS:
                severity, msg = DRUG_INTERACTIONS[pair]
                alerts.append(
                    SafetyAlert(
                        alert_type="drug_interaction",
                        severity=severity,
                        medications=[pair[0].title(), pair[1].title()],
                        message=msg,
                    )
                )

    # 3. Allergy cross-check
    for allergy in allergies or []:
        al = allergy.strip().lower()
        blocked_classes = ALLERGY_CLASS_MAP.get(al, set())
        for n in normalized:
            if al in n.canonical_name.lower() or (n.drug_class and n.drug_class in blocked_classes):
                alerts.append(
                    SafetyAlert(
                        alert_type="allergy",
                        severity="high",
                        medications=[n.original],
                        message=f"Potential allergy contraindication: '{n.original}' ({n.canonical_name}) vs documented allergy '{allergy}'",
                    )
                )

    return alerts
