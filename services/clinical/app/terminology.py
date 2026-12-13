"""
Clinical Terminology Normalization (LOINC, ICD-10, SNOMED CT, RxNorm + Indian Brand, FDC & AYUSH Map).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field


@dataclass(frozen=True)
class IngredientSpec:
    """Canonical active ingredient metadata for single-drug, FDC, and AYUSH products."""

    canonical_name: str
    rxnorm_code: str
    drug_class: str
    strength: str | None = None
    is_ayush: bool = False


# Many-to-many Indian brand, Fixed-Dose Combination (FDC), and AYUSH formulation map
INDIAN_MEDICATION_INGREDIENTS: dict[str, list[IngredientSpec]] = {
    # Indian Fixed-Dose Combinations (FDCs) — longer keys matched before single-ingredient prefixes
    "telma-h": [
        IngredientSpec("Telmisartan", "73494", "arb", "40mg"),
        IngredientSpec("Hydrochlorothiazide", "5487", "thiazide_diuretic", "12.5mg"),
    ],
    "telma h": [
        IngredientSpec("Telmisartan", "73494", "arb", "40mg"),
        IngredientSpec("Hydrochlorothiazide", "5487", "thiazide_diuretic", "12.5mg"),
    ],
    "glycomet-gp": [
        IngredientSpec("Metformin", "6809", "biguanide", "500mg"),
        IngredientSpec("Glimepiride", "25789", "sulfonylurea", "1mg"),
    ],
    "glycomet gp": [
        IngredientSpec("Metformin", "6809", "biguanide", "500mg"),
        IngredientSpec("Glimepiride", "25789", "sulfonylurea", "1mg"),
    ],
    "ecosprin-av": [
        IngredientSpec("Aspirin", "1191", "antiplatelet", "75mg"),
        IngredientSpec("Atorvastatin", "83367", "statin", "10mg"),
    ],
    "ecosprin av": [
        IngredientSpec("Aspirin", "1191", "antiplatelet", "75mg"),
        IngredientSpec("Atorvastatin", "83367", "statin", "10mg"),
    ],
    "pan-d": [
        IngredientSpec("Pantoprazole", "40790", "ppi", "40mg"),
        IngredientSpec("Domperidone", "3616", "prokinetic", "30mg"),
    ],
    "pan d": [
        IngredientSpec("Pantoprazole", "40790", "ppi", "40mg"),
        IngredientSpec("Domperidone", "3616", "prokinetic", "30mg"),
    ],
    "combiflam": [
        IngredientSpec("Ibuprofen", "5640", "nsaid", "400mg"),
        IngredientSpec("Acetaminophen", "161", "analgesic", "325mg"),
    ],
    "metolar-h": [
        IngredientSpec("Metoprolol", "6918", "beta_blocker", "50mg"),
        IngredientSpec("Hydrochlorothiazide", "5487", "thiazide_diuretic", "12.5mg"),
    ],
    "augmentin": [
        IngredientSpec("Amoxicillin", "723", "penicillin", "500mg"),
        IngredientSpec("Clavulanate", "48203", "beta_lactamase_inhibitor", "125mg"),
    ],
    # Single-ingredient Allopathic brands & generics
    "glycomet": [IngredientSpec("Metformin", "6809", "biguanide")],
    "glucophage": [IngredientSpec("Metformin", "6809", "biguanide")],
    "metformin": [IngredientSpec("Metformin", "6809", "biguanide")],
    "glimepiride": [IngredientSpec("Glimepiride", "25789", "sulfonylurea")],
    "amlong": [IngredientSpec("Amlodipine", "17767", "ccb")],
    "stamlo": [IngredientSpec("Amlodipine", "17767", "ccb")],
    "amlodipine": [IngredientSpec("Amlodipine", "17767", "ccb")],
    "atorva": [IngredientSpec("Atorvastatin", "83367", "statin")],
    "lipitor": [IngredientSpec("Atorvastatin", "83367", "statin")],
    "atorvastatin": [IngredientSpec("Atorvastatin", "83367", "statin")],
    "ecosprin": [IngredientSpec("Aspirin", "1191", "antiplatelet")],
    "disprin": [IngredientSpec("Aspirin", "1191", "antiplatelet")],
    "aspirin": [IngredientSpec("Aspirin", "1191", "antiplatelet")],
    "clopilet": [IngredientSpec("Clopidogrel", "32968", "antiplatelet")],
    "plavix": [IngredientSpec("Clopidogrel", "32968", "antiplatelet")],
    "clopidogrel": [IngredientSpec("Clopidogrel", "32968", "antiplatelet")],
    "telma": [IngredientSpec("Telmisartan", "73494", "arb")],
    "telmisartan": [IngredientSpec("Telmisartan", "73494", "arb")],
    "hydrochlorothiazide": [IngredientSpec("Hydrochlorothiazide", "5487", "thiazide_diuretic")],
    "pantocid": [IngredientSpec("Pantoprazole", "40790", "ppi")],
    "pantoprazole": [IngredientSpec("Pantoprazole", "40790", "ppi")],
    "domperidone": [IngredientSpec("Domperidone", "3616", "prokinetic")],
    "dolo": [IngredientSpec("Acetaminophen", "161", "analgesic")],
    "crocin": [IngredientSpec("Acetaminophen", "161", "analgesic")],
    "paracetamol": [IngredientSpec("Acetaminophen", "161", "analgesic")],
    "acetaminophen": [IngredientSpec("Acetaminophen", "161", "analgesic")],
    "amoxicillin": [IngredientSpec("Amoxicillin", "723", "penicillin")],
    "thyronorm": [IngredientSpec("Levothyroxine", "10582", "thyroid")],
    "eltroxin": [IngredientSpec("Levothyroxine", "10582", "thyroid")],
    "levothyroxine": [IngredientSpec("Levothyroxine", "10582", "thyroid")],
    "coumadin": [IngredientSpec("Warfarin", "11289", "anticoagulant")],
    "warfarin": [IngredientSpec("Warfarin", "11289", "anticoagulant")],
    "brufen": [IngredientSpec("Ibuprofen", "5640", "nsaid")],
    "ibuprofen": [IngredientSpec("Ibuprofen", "5640", "nsaid")],
    "metoprolol": [IngredientSpec("Metoprolol", "6918", "beta_blocker")],
    "insulin": [IngredientSpec("Insulin", "5856", "insulin")],
    "lantus": [IngredientSpec("Insulin Glargine", "274783", "insulin")],
    # AYUSH herbs & formulations
    "ashwagandha": [IngredientSpec("Ashwagandha", "AYUSH-ASHW", "ayush_adaptogen", is_ayush=True)],
    "giloy": [IngredientSpec("Giloy", "AYUSH-GILOY", "ayush_immunomodulator", is_ayush=True)],
    "guduchi": [IngredientSpec("Giloy", "AYUSH-GILOY", "ayush_immunomodulator", is_ayush=True)],
    "guggul": [IngredientSpec("Guggul", "AYUSH-GUGG", "ayush_lipid_resin", is_ayush=True)],
    "arjuna": [IngredientSpec("Arjuna", "AYUSH-ARJ", "ayush_cardiotonic", is_ayush=True)],
    "yashtimadhu": [IngredientSpec("Licorice", "AYUSH-YASH", "ayush_mineralocorticoid", is_ayush=True)],
    "licorice": [IngredientSpec("Licorice", "AYUSH-YASH", "ayush_mineralocorticoid", is_ayush=True)],
    "triphala": [IngredientSpec("Triphala", "AYUSH-TRIP", "ayush_gi_laxative", is_ayush=True)],
    "brahmi": [IngredientSpec("Brahmi", "AYUSH-BRAH", "ayush_nootropic", is_ayush=True)],
}

# Pre-sorted keys (longest first) so FDC names (e.g. "telma-h") match before prefixes ("telma")
_SORTED_MED_KEYS: list[str] = sorted(INDIAN_MEDICATION_INGREDIENTS.keys(), key=len, reverse=True)

# Backward-compatible 1:1 primary-ingredient view
INDIAN_BRAND_TO_GENERIC: dict[str, tuple[str, str, str]] = {
    key: (specs[0].canonical_name, specs[0].rxnorm_code, specs[0].drug_class)
    for key, specs in INDIAN_MEDICATION_INGREDIENTS.items()
}

LAB_TO_LOINC: dict[str, tuple[str, str]] = {
    "hba1c": ("Hemoglobin A1c", "4548-4"),
    "hemoglobin a1c": ("Hemoglobin A1c", "4548-4"),
    "fasting blood sugar": ("Fasting Glucose", "1558-6"),
    "fbs": ("Fasting Glucose", "1558-6"),
    "fasting glucose": ("Fasting Glucose", "1558-6"),
    "blood glucose": ("Glucose [Mass/volume] in Blood", "2339-0"),
    "glucose": ("Glucose [Mass/volume] in Serum", "2345-7"),
    "serum creatinine": ("Creatinine [Mass/volume] in Serum", "2160-0"),
    "creatinine": ("Creatinine [Mass/volume] in Serum", "2160-0"),
    "egfr": ("Glomerular filtration rate", "33914-3"),
    "total cholesterol": ("Cholesterol [Mass/volume] in Serum", "2093-3"),
    "hemoglobin": ("Hemoglobin [Mass/volume] in Blood", "718-7"),
    "hb": ("Hemoglobin [Mass/volume] in Blood", "718-7"),
    "total bilirubin": ("Bilirubin.total [Mass/volume] in Serum", "1975-2"),
    "bilirubin": ("Bilirubin.total [Mass/volume] in Serum", "1975-2"),
    "tsh": ("Thyrotropin [Units/volume] in Serum", "3016-3"),
}

CONDITION_TO_ICD10: dict[str, tuple[str, str]] = {
    "type 2 diabetes": ("Type 2 diabetes mellitus", "E11"),
    "diabetes mellitus": ("Type 2 diabetes mellitus", "E11"),
    "t2dm": ("Type 2 diabetes mellitus", "E11"),
    "hypertension": ("Essential hypertension", "I10"),
    "essential hypertension": ("Essential hypertension", "I10"),
    "hypothyroidism": ("Hypothyroidism, unspecified", "E03.9"),
    "dyslipidemia": ("Disorder of lipoprotein metabolism", "E78.5"),
    "chronic kidney disease": ("Chronic kidney disease", "N18.9"),
    "ckd": ("Chronic kidney disease", "N18.9"),
    "acute coronary syndrome": ("Acute myocardial infarction", "I21"),
}


@dataclass
class NormalizedTerm:
    original: str
    canonical_name: str
    system: str
    code: str
    drug_class: str | None = None
    ingredients: list[IngredientSpec] = field(default_factory=list)
    is_fdc: bool = False
    is_ayush: bool = False


def _clean_medication_text(name: str) -> str:
    cleaned = re.sub(r"\b\d+(?:\.\d+)?\s*(?:mg|mcg|g|ml|iu|units?)\b", "", name or "", flags=re.IGNORECASE)
    cleaned = re.sub(r"\b(?:od|bd|bid|tds|tid|qid|hs|ac|pc|sos)\b", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\b[01]-[01]-[01]\b", "", cleaned)
    return re.sub(r"\s+", " ", cleaned).strip().lower()


def _match_medication_key(cleaned: str) -> list[IngredientSpec] | None:
    if not cleaned:
        return None
    for key in _SORTED_MED_KEYS:
        if re.search(rf"(?<![a-z0-9]){re.escape(key)}(?![a-z0-9])", cleaned):
            return INDIAN_MEDICATION_INGREDIENTS[key]
    for key in _SORTED_MED_KEYS:
        if key in cleaned:
            return INDIAN_MEDICATION_INGREDIENTS[key]
    return None


def decompose_medication(name: str) -> list[NormalizedTerm]:
    """Decompose a brand/FDC/AYUSH product into a list of canonical NormalizedTerm ingredients."""
    cleaned = _clean_medication_text(name)
    specs = _match_medication_key(cleaned)
    if not specs:
        return [NormalizedTerm(original=name, canonical_name=(name or "").strip(), system="UNMAPPED", code="")]
    is_fdc = len(specs) > 1
    return [
        NormalizedTerm(
            original=name,
            canonical_name=spec.canonical_name,
            system="AYUSH" if spec.is_ayush else "RxNorm",
            code=spec.rxnorm_code,
            drug_class=spec.drug_class,
            ingredients=[spec],
            is_fdc=is_fdc,
            is_ayush=spec.is_ayush,
        )
        for spec in specs
    ]


def normalize_medication(name: str) -> NormalizedTerm:
    """Normalize a medication name (returns combined canonical_name + decomposed ingredients for FDCs)."""
    cleaned = _clean_medication_text(name)
    specs = _match_medication_key(cleaned)
    if specs:
        if len(specs) == 1:
            primary = specs[0]
            return NormalizedTerm(
                original=name,
                canonical_name=primary.canonical_name,
                system="AYUSH" if primary.is_ayush else "RxNorm",
                code=primary.rxnorm_code,
                drug_class=primary.drug_class,
                ingredients=list(specs),
                is_fdc=False,
                is_ayush=primary.is_ayush,
            )
        return NormalizedTerm(
            original=name,
            canonical_name=" + ".join(s.canonical_name for s in specs),
            system="RxNorm",
            code="+".join(s.rxnorm_code for s in specs),
            drug_class="+".join(s.drug_class for s in specs),
            ingredients=list(specs),
            is_fdc=True,
            is_ayush=any(s.is_ayush for s in specs),
        )
    return NormalizedTerm(original=name, canonical_name=(name or "").strip(), system="UNMAPPED", code="")


def normalize_term(term: str, category: str = "medication") -> NormalizedTerm:
    cat = (category or "medication").lower()
    if cat == "medication":
        return normalize_medication(term)
    cleaned = (term or "").strip().lower()
    if cat == "observation":
        for key, (canon, loinc) in sorted(LAB_TO_LOINC.items(), key=lambda kv: len(kv[0]), reverse=True):
            if key in cleaned:
                return NormalizedTerm(original=term, canonical_name=canon, system="LOINC", code=loinc)
    if cat == "condition":
        for key, (canon, icd10) in sorted(CONDITION_TO_ICD10.items(), key=lambda kv: len(kv[0]), reverse=True):
            if key in cleaned:
                return NormalizedTerm(original=term, canonical_name=canon, system="ICD-10", code=icd10)
    return NormalizedTerm(original=term, canonical_name=(term or "").strip(), system="UNMAPPED", code="")
