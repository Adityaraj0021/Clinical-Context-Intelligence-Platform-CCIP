"""
Medication Safety Engine:
- Many-to-many FDC ingredient decomposition & hidden duplicate ingredient detection
- Drug-drug & AYUSH-Allopathy interaction checks with explicit clinical uncertainty/references
- Drug-allergy cross-checks across all decomposed active ingredients
"""

from __future__ import annotations

from dataclasses import dataclass, field
from app.terminology import decompose_medication


@dataclass(frozen=True)
class InteractionRule:
    severity: str  # "high" | "moderate" | "low"
    message: str
    is_ayush: bool = False
    uncertainty_note: str | None = None
    source_reference: str | None = None


# Pairwise interactions keyed by sorted (generic_a_lower, generic_b_lower)
DRUG_INTERACTIONS: dict[tuple[str, str], InteractionRule] = {
    ("aspirin", "warfarin"): InteractionRule(
        severity="high",
        message="Increased risk of major gastrointestinal and systemic bleeding",
        source_reference="Standard anticoagulation-antiplatelet safety guidance",
    ),
    ("clopidogrel", "warfarin"): InteractionRule(
        severity="high",
        message="Combined antiplatelet + anticoagulant therapy elevates bleeding risk",
        source_reference="Standard anticoagulation-antiplatelet safety guidance",
    ),
    ("aspirin", "ibuprofen"): InteractionRule(
        severity="moderate",
        message="Ibuprofen may attenuate cardioprotective antiplatelet effect of aspirin and increase GI risk",
        source_reference="FDA/CDSCO NSAID-Aspirin interaction advisory",
    ),
    ("ibuprofen", "telmisartan"): InteractionRule(
        severity="moderate",
        message="NSAIDs may reduce antihypertensive efficacy of ARBs and impair renal function",
        source_reference="Standard ARB-NSAID nephrotoxicity caution",
    ),
    ("hydrochlorothiazide", "ibuprofen"): InteractionRule(
        severity="moderate",
        message="NSAIDs may blunt diuretic natriuresis and increase risk of acute kidney injury with thiazides",
        source_reference="Standard triple-whammy renal safety advisory",
    ),
    ("amlodipine", "atorvastatin"): InteractionRule(
        severity="low",
        message="Mildly increased systemic exposure; monitor for myopathy at high doses",
        source_reference="CYP3A4 substrate monitoring note",
    ),
    # AYUSH - Allopathy interaction rules (uncertainty & references kept explicit)
    ("ashwagandha", "levothyroxine"): InteractionRule(
        severity="moderate",
        message="Ashwagandha (Withania somnifera) may increase thyroid hormone levels and alter levothyroxine dosing requirements",
        is_ayush=True,
        uncertainty_note="Evidence based on small clinical trials & case reports; monitor TSH/free T4 closely",
        source_reference="AYUSH-Allopathy Pharmacovigilance Advisory / Thyroid case series",
    ),
    ("guggul", "warfarin"): InteractionRule(
        severity="high",
        message="Guggul may potentiate anticoagulant/antiplatelet effects and increase bleeding risk with Warfarin",
        is_ayush=True,
        uncertainty_note="Mechanistic & case-level herb-drug interaction signal; check INR",
        source_reference="CCIP AYUSH-Anticoagulant Safety Compendium",
    ),
    ("aspirin", "guggul"): InteractionRule(
        severity="moderate",
        message="Guggul has reported antiplatelet activity; concurrent Aspirin may elevate bleeding tendency",
        is_ayush=True,
        uncertainty_note="Moderate clinical uncertainty; monitor for bruising/GI bleeding",
        source_reference="CCIP AYUSH-Antiplatelet Safety Compendium",
    ),
    ("arjuna", "warfarin"): InteractionRule(
        severity="moderate",
        message="Terminalia arjuna may exert additive antiplatelet/cardiovascular effects alongside Warfarin",
        is_ayush=True,
        uncertainty_note="Preclinical & observational herb-drug signal; monitor INR closely",
        source_reference="AYUSH Cardiology Herb-Drug Reference",
    ),
    ("giloy", "atorvastatin"): InteractionRule(
        severity="moderate",
        message="Giloy (Tinospora cordifolia) has rare hepatotoxicity case reports; monitor LFTs when combined with statins",
        is_ayush=True,
        uncertainty_note="Idiosyncratic herb-induced liver injury signal reported in India; verify baseline LFTs",
        source_reference="Indian Journal of Clinical Hepatology / AYUSH DILI pharmacovigilance",
    ),
    ("hydrochlorothiazide", "licorice"): InteractionRule(
        severity="high",
        message="Licorice/Yashtimadhu causes mineralocorticoid-like potassium loss, risking severe hypokalemia with Hydrochlorothiazide",
        is_ayush=True,
        uncertainty_note="Well-established glycyrrhizin-thiazide electrolyte interaction; check serum potassium",
        source_reference="Standard Pharmacognosy & Electrolyte Safety Reference",
    ),
    ("licorice", "telmisartan"): InteractionRule(
        severity="moderate",
        message="Licorice/Yashtimadhu can elevate blood pressure and antagonize antihypertensive efficacy of Telmisartan",
        is_ayush=True,
        uncertainty_note="Dose-dependent glycyrrhizin sodium retention effect",
        source_reference="Standard Antihypertensive-Herb Safety Reference",
    ),
}

ALLERGY_CLASS_MAP: dict[str, set[str]] = {
    "penicillin": {"penicillin"},
    "nsaid": {"nsaid", "antiplatelet"},
    "aspirin": {"antiplatelet", "nsaid"},
    "sulfa": {"thiazide_diuretic", "sulfonylurea"},
    "sulfonamide": {"thiazide_diuretic", "sulfonylurea"},
}


@dataclass
class SafetyAlert:
    alert_type: str  # "drug_interaction" | "duplicate_therapy" | "allergy" | "ayush_interaction"
    severity: str    # "high" | "moderate" | "low"
    medications: list[str]
    message: str
    shared_ingredient: str | None = None
    uncertainty_note: str | None = None
    source_reference: str | None = None
    decomposed_ingredients: list[str] = field(default_factory=list)


def check_medication_safety(
    medications: list[str],
    allergies: list[str] | None = None,
) -> list[SafetyAlert]:
    alerts: list[SafetyAlert] = []
    decomposed_entries = []
    for raw_med in medications:
        if not raw_med or not raw_med.strip():
            continue
        decomposed_entries.extend(decompose_medication(raw_med))

    # 1. Duplicate ingredient / hidden FDC overlap detection
    by_ingredient: dict[str, list[str]] = {}
    for entry in decomposed_entries:
        key = entry.canonical_name.lower()
        by_ingredient.setdefault(key, []).append(entry.original)

    for ingredient_key, source_brands in by_ingredient.items():
        if len(source_brands) > 1:
            unique_sources = list(dict.fromkeys(source_brands))
            hidden_overlap = len(unique_sources) > 1
            msg = (
                f"Hidden duplicate active ingredient ({ingredient_key.title()}) across: {', '.join(unique_sources)}"
                if hidden_overlap
                else f"Duplicate therapy detected for {ingredient_key.title()}: {', '.join(source_brands)}"
            )
            alerts.append(
                SafetyAlert(
                    alert_type="duplicate_therapy",
                    severity="high",
                    medications=source_brands,
                    message=msg,
                    shared_ingredient=ingredient_key.title(),
                )
            )

    # 2. Drug-drug & AYUSH-Allopathy interactions across all decomposed ingredients
    unique_ingredients = sorted(by_ingredient.keys())
    for i in range(len(unique_ingredients)):
        for j in range(i + 1, len(unique_ingredients)):
            pair = (unique_ingredients[i], unique_ingredients[j])
            rule = DRUG_INTERACTIONS.get(pair)
            if not rule:
                continue
            src_a = by_ingredient[pair[0]][0]
            src_b = by_ingredient[pair[1]][0]
            alerts.append(
                SafetyAlert(
                    alert_type="ayush_interaction" if rule.is_ayush else "drug_interaction",
                    severity=rule.severity,
                    medications=[
                        f"{pair[0].title()} ({src_a})" if src_a.lower() != pair[0] else pair[0].title(),
                        f"{pair[1].title()} ({src_b})" if src_b.lower() != pair[1] else pair[1].title(),
                    ],
                    message=rule.message,
                    uncertainty_note=rule.uncertainty_note,
                    source_reference=rule.source_reference,
                    decomposed_ingredients=[pair[0].title(), pair[1].title()],
                )
            )

    # 3. Allergy cross-check across decomposed ingredients
    seen_allergy_pairs: set[tuple[str, str]] = set()
    for allergy in allergies or []:
        al = (allergy or "").strip().lower()
        if not al:
            continue
        blocked_classes = ALLERGY_CLASS_MAP.get(al, set())
        for entry in decomposed_entries:
            if al in entry.canonical_name.lower() or (entry.drug_class and entry.drug_class in blocked_classes):
                dedup_key = (entry.original.lower(), entry.canonical_name.lower())
                if dedup_key in seen_allergy_pairs:
                    continue
                seen_allergy_pairs.add(dedup_key)
                alerts.append(
                    SafetyAlert(
                        alert_type="allergy",
                        severity="high",
                        medications=[entry.original],
                        message=(
                            f"Potential allergy contraindication: '{entry.original}' "
                            f"(active ingredient: {entry.canonical_name}) vs documented allergy '{allergy}'"
                        ),
                        shared_ingredient=entry.canonical_name,
                    )
                )

    return alerts
