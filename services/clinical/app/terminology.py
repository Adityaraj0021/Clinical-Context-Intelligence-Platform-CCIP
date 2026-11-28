"""
Clinical Terminology Normalization (LOINC, ICD-10, SNOMED CT, RxNorm + Indian Brand Map).
"""

from __future__ import annotations

import re
from dataclasses import dataclass

# Indian brand-to-generic + RxNorm code map
INDIAN_BRAND_TO_GENERIC: dict[str, tuple[str, str, str]] = {
    "glycomet": ("Metformin", "6809", "biguanide"),
    "glucophage": ("Metformin", "6809", "biguanide"),
    "metformin": ("Metformin", "6809", "biguanide"),
    "amlong": ("Amlodipine", "17767", "ccb"),
    "stamlo": ("Amlodipine", "17767", "ccb"),
    "amlodipine": ("Amlodipine", "17767", "ccb"),
    "atorva": ("Atorvastatin", "83367", "statin"),
    "lipitor": ("Atorvastatin", "83367", "statin"),
    "atorvastatin": ("Atorvastatin", "83367", "statin"),
    "ecosprin": ("Aspirin", "1191", "antiplatelet"),
    "disprin": ("Aspirin", "1191", "antiplatelet"),
    "aspirin": ("Aspirin", "1191", "antiplatelet"),
    "clopilet": ("Clopidogrel", "32968", "antiplatelet"),
    "plavix": ("Clopidogrel", "32968", "antiplatelet"),
    "clopidogrel": ("Clopidogrel", "32968", "antiplatelet"),
    "telma": ("Telmisartan", "73494", "arb"),
    "telmisartan": ("Telmisartan", "73494", "arb"),
    "pan-d": ("Pantoprazole", "40790", "ppi"),
    "pantocid": ("Pantoprazole", "40790", "ppi"),
    "pantoprazole": ("Pantoprazole", "40790", "ppi"),
    "dolo": ("Acetaminophen", "161", "analgesic"),
    "crocin": ("Acetaminophen", "161", "analgesic"),
    "paracetamol": ("Acetaminophen", "161", "analgesic"),
    "augmentin": ("Amoxicillin-Clavulanate", "19711", "penicillin"),
    "amoxicillin": ("Amoxicillin", "723", "penicillin"),
    "thyronorm": ("Levothyroxine", "10582", "thyroid"),
    "eltroxin": ("Levothyroxine", "10582", "thyroid"),
    "levothyroxine": ("Levothyroxine", "10582", "thyroid"),
    "coumadin": ("Warfarin", "11289", "anticoagulant"),
    "warfarin": ("Warfarin", "11289", "anticoagulant"),
    "brufen": ("Ibuprofen", "5640", "nsaid"),
    "ibuprofen": ("Ibuprofen", "5640", "nsaid"),
}

LAB_TO_LOINC: dict[str, tuple[str, str]] = {
    "hba1c": ("Hemoglobin A1c", "4548-4"),
    "hemoglobin a1c": ("Hemoglobin A1c", "4548-4"),
    "fasting blood sugar": ("Fasting Glucose", "1558-6"),
    "fbs": ("Fasting Glucose", "1558-6"),
    "fasting glucose": ("Fasting Glucose", "1558-6"),
    "serum creatinine": ("Creatinine [Mass/volume] in Serum", "2160-0"),
    "creatinine": ("Creatinine [Mass/volume] in Serum", "2160-0"),
    "egfr": ("Glomerular filtration rate", "33914-3"),
    "total cholesterol": ("Cholesterol [Mass/volume] in Serum", "2093-3"),
    "hemoglobin": ("Hemoglobin [Mass/volume] in Blood", "718-7"),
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
}


@dataclass
class NormalizedTerm:
    original: str
    canonical_name: str
    system: str
    code: str
    drug_class: str | None = None


def normalize_medication(name: str) -> NormalizedTerm:
    cleaned = re.sub(r"\b\d+\s*(mg|mcg|g|ml)\b", "", name or "", flags=re.IGNORECASE).strip().lower()
    for key, (generic, rxnorm, drug_class) in INDIAN_BRAND_TO_GENERIC.items():
        if key in cleaned:
            return NormalizedTerm(
                original=name,
                canonical_name=generic,
                system="RxNorm",
                code=rxnorm,
                drug_class=drug_class,
            )
    return NormalizedTerm(original=name, canonical_name=name.strip(), system="UNMAPPED", code="")


def normalize_term(term: str, category: str = "medication") -> NormalizedTerm:
    cat = category.lower()
    if cat == "medication":
        return normalize_medication(term)
    cleaned = (term or "").strip().lower()
    if cat == "observation":
        for key, (canon, loinc) in LAB_TO_LOINC.items():
            if key in cleaned:
                return NormalizedTerm(original=term, canonical_name=canon, system="LOINC", code=loinc)
    if cat == "condition":
        for key, (canon, icd10) in CONDITION_TO_ICD10.items():
            if key in cleaned:
                return NormalizedTerm(original=term, canonical_name=canon, system="ICD-10", code=icd10)
    return NormalizedTerm(original=term, canonical_name=term.strip(), system="UNMAPPED", code="")
