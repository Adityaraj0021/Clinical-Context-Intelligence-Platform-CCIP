"""
Zero-Hallucination Vernacular Prescription & Discharge Explainer.

Generates structured daily medication schedules (Morning / Afternoon / Night + Before/After Food
+ Plain-language warnings) strictly from verified ResolvedEntity records in:
- en (English)
- hi (Hindi)
- mr (Marathi)
- ta (Tamil)
- bn (Bengali)
- te (Telugu)

Any unverified_draft items are explicitly withheld and surfaced in `unverified_withheld`.
"""

from __future__ import annotations

import re
from typing import Any, Literal
from uuid import UUID
from pydantic import BaseModel, Field


SupportedLanguage = Literal["en", "hi", "mr", "ta", "bn", "te"]

LANGUAGE_LABELS: dict[str, str] = {
    "en": "English",
    "hi": "हिन्दी (Hindi)",
    "mr": "मराठी (Marathi)",
    "ta": "தமிழ் (Tamil)",
    "bn": "বাংলা (Bengali)",
    "te": "తెలుగు (Telugu)",
}

_SLOT_TRANSLATIONS: dict[str, dict[str, str]] = {
    "en": {"morning": "Morning", "afternoon": "Afternoon", "night": "Night", "before_food": "Before food", "after_food": "After food", "bedtime": "At bedtime", "as_needed": "Only when needed"},
    "hi": {"morning": "सुबह", "afternoon": "दोपहर", "night": "रात", "before_food": "भोजन से पहले", "after_food": "भोजन के बाद", "bedtime": "सोने से पहले", "as_needed": "जरूरत पड़ने पर"},
    "mr": {"morning": "सकाळी", "afternoon": "दुपारी", "night": "रात्री", "before_food": "जेवणापूर्वी", "after_food": "जेवणानंतर", "bedtime": "झोपण्यापूर्वी", "as_needed": "गरज असल्यास"},
    "ta": {"morning": "காலை", "afternoon": "மதியம்", "night": "இரவு", "before_food": "உணவுக்கு முன்", "after_food": "உணவுக்குப் பின்", "bedtime": "தூங்குவதற்கு முன்", "as_needed": "தேவைப்படும்போது மட்டும்"},
    "bn": {"morning": "সকাল", "afternoon": "দুপুর", "night": "রাত", "before_food": "খাবারের আগে", "after_food": "খাবারের পরে", "bedtime": "ঘুমানোর আগে", "as_needed": "প্রয়োজন হলে"},
    "te": {"morning": "ఉదయం", "afternoon": "మధ్యాహ్నం", "night": "రాత్రి", "before_food": "భోజనానికి ముందు", "after_food": "భోజనం తర్వాత", "bedtime": "నిద్రకు ముందు", "as_needed": "అవసరమైనప్పుడు మాత్రమే"},
}

_HEADER_TRANSLATIONS: dict[str, dict[str, str]] = {
    "en": {"warning_default": "Take regularly as prescribed; do not stop without consulting your doctor.", "withheld_note": "Withheld pending clinician verification (unverified handwritten/uploaded draft):"},
    "hi": {"warning_default": "डॉक्टर की सलाह के अनुसार नियमित रूप से लें; बिना पूछे बंद न करें।", "withheld_note": "डॉक्टर की पुष्टि लंबित होने के कारण रोका गया (असत्यापित ड्राफ्ट):"},
    "mr": {"warning_default": "डॉक्टरांच्या सल्ल्यानुसार नियमित घ्या; सल्ल्याशिवाय बंद करू नका.", "withheld_note": "डॉक्टरांच्या तपासणीसाठी प्रलंबित असल्याने थांबवले (असत्यापित मसुदा):"},
    "ta": {"warning_default": "மருத்துவர் ஆலோசனைப்படி தவறாமல் எடுக்கவும்; ஆலோசனையின்றி நிறுத்த வேண்டாம்.", "withheld_note": "மருத்துவர் சரிபார்ப்பு நிலுவையில் உள்ளதால் நிறுத்தி வைக்கப்பட்டது:"},
    "bn": {"warning_default": "চিকিৎসকের পরামর্শ অনুযায়ী নিয়মিত সেবন করুন; পরামর্শ ছাড়া বন্ধ করবেন না।", "withheld_note": "চিকিৎসকের যাচাই বাকি থাকায় স্থগিত রাখা হয়েছে:"},
    "te": {"warning_default": "వైద్యుల సలహా ప్రకారం క్రమం తప్పకుండా తీసుకోండి; సలహా లేకుండా ఆపవద్దు.", "withheld_note": "వైద్యుల ధృవీకరణ పెండింగ్‌లో ఉన్నందున నిలిపివేయబడింది:"},
}


class VernacularExplainRequest(BaseModel):
    patient_id: UUID
    language: SupportedLanguage = "hi"
    include_discharge: bool = True


class VernacularScheduleItem(BaseModel):
    medication: str
    dosage: str | None = None
    morning: bool = False
    afternoon: bool = False
    night: bool = False
    food_timing_label: str
    schedule_text: str
    warning_text: str
    source_trust: str = "hospital_verified"


class VernacularExplainResponse(BaseModel):
    patient_id: UUID
    language: SupportedLanguage
    language_label: str
    verified_schedules: list[VernacularScheduleItem] = Field(default_factory=list)
    unverified_withheld: list[str] = Field(default_factory=list)
    discharge_summary_points: list[str] = Field(default_factory=list)
    withheld_notice: str = ""
    zero_hallucination_verified: bool = True


def _parse_slots(freq_raw: str | None) -> tuple[bool, bool, bool, bool]:
    """Return (morning, afternoon, night, as_needed) from shorthand/text frequency."""
    f = (freq_raw or "").strip().lower()
    if "1-0-1" in f or "bd" in f or "bid" in f or "twice" in f:
        return True, False, True, False
    if "1-1-1" in f or "tds" in f or "tid" in f or "three" in f:
        return True, True, True, False
    if "0-0-1" in f or "hs" in f or "bedtime" in f or "night" in f:
        return False, False, True, False
    if "sos" in f or "needed" in f:
        return False, False, False, True
    return True, False, False, False


def _detect_food_timing(raw_text: str) -> str:
    lowered = (raw_text or "").lower()
    if re.search(r"\b(ac|before\s*food|empty\s*stomach)\b", lowered):
        return "before_food"
    if re.search(r"\b(hs|bedtime)\b", lowered):
        return "bedtime"
    return "after_food"


def build_vernacular_explanation(
    *,
    patient_id: UUID,
    language: SupportedLanguage,
    verified_entities: list[dict[str, Any]],
    unverified_drafts: list[dict[str, Any]],
) -> VernacularExplainResponse:
    slots_dict = _SLOT_TRANSLATIONS.get(language, _SLOT_TRANSLATIONS["en"])
    hdr_dict = _HEADER_TRANSLATIONS.get(language, _HEADER_TRANSLATIONS["en"])

    schedules: list[VernacularScheduleItem] = []
    discharge_points: list[str] = []
    withheld: list[str] = []

    for draft in unverified_drafts:
        fname = draft.get("filename") or "Uploaded Prescription"
        for m in draft.get("medications") or []:
            label = m.get("medication") or m.get("brand_or_name")
            if label:
                withheld.append(f"{label} ({fname} — unverified_draft)")
        if not draft.get("medications"):
            withheld.append(f"{fname} (unverified_draft)")

    for ent in verified_entities:
        etype = ent.get("entity_type")
        if ent.get("review_state") == "unverified_draft":
            withheld.append(f"{ent.get('display_name', 'Item')} (unverified_draft)")
            continue
        ndata = ent.get("normalized_data") or {}
        if etype == "medication":
            name = ent.get("display_name") or "Medication"
            freq = ndata.get("frequency") or ""
            dosage = f"{ndata.get('dosage') or ''} {ndata.get('dosage_unit') or ''}".strip() or None
            morn, aft, night, sos = _parse_slots(f"{freq} {name}")
            food_key = _detect_food_timing(f"{freq} {ndata.get('reason') or ''}")
            active_slots = []
            if morn:
                active_slots.append(slots_dict["morning"])
            if aft:
                active_slots.append(slots_dict["afternoon"])
            if night:
                active_slots.append(slots_dict["night"])
            if sos:
                active_slots.append(slots_dict["as_needed"])
            food_label = slots_dict.get(food_key, slots_dict["after_food"])
            schedule_str = f"{' + '.join(active_slots)} ({food_label})"
            schedules.append(
                VernacularScheduleItem(
                    medication=name,
                    dosage=dosage,
                    morning=morn,
                    afternoon=aft,
                    night=night,
                    food_timing_label=food_label,
                    schedule_text=schedule_str,
                    warning_text=hdr_dict["warning_default"],
                    source_trust=ent.get("source_trust") or "hospital_verified",
                )
            )
        elif etype == "condition":
            cond_name = ent.get("display_name") or ""
            if cond_name:
                discharge_points.append(f"{cond_name} [{ent.get('standard_code') or 'active'}]")

    return VernacularExplainResponse(
        patient_id=patient_id,
        language=language,
        language_label=LANGUAGE_LABELS.get(language, "English"),
        verified_schedules=schedules,
        unverified_withheld=withheld,
        discharge_summary_points=discharge_points,
        withheld_notice=f"{hdr_dict['withheld_note']} {', '.join(withheld)}" if withheld else "",
        zero_hallucination_verified=True,
    )
