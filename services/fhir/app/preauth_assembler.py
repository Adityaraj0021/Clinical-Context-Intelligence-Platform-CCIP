"""
PM-JAY / TPA Cashless Pre-Authorization Evidence Assembler.

Maps ICD-10 diagnosis codes & procedure packages to required supporting clinical proofs,
verifies hospital_verified vs patient_self_uploaded status across longitudinal records,
and produces an audit-stamped provenance dossier manifest.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from typing import Any
from pydantic import BaseModel, Field


PMJAY_PACKAGE_CHECKLISTS: dict[str, dict[str, Any]] = {
    "I21": {
        "package_name": "Acute Coronary Syndrome / PTCA Management",
        "required_evidence": [
            {"key": "ecg", "label": "12-Lead ECG", "keywords": ("ecg", "electrocardiogram", "st-elevation", "11524-6"), "mandatory": True},
            {"key": "troponin", "label": "Cardiac Troponin I / T", "keywords": ("troponin", "10839-9", "cpk-mb"), "mandatory": True},
            {"key": "echo", "label": "2D Echocardiogram", "keywords": ("echo", "echocardiogram", "lvef", "34552-0"), "mandatory": True},
            {"key": "admission_note", "label": "Cardiology Admission / Clinical Note", "keywords": ("admission", "consultation", "cardiology", "clinical note"), "mandatory": True},
        ],
    },
    "H25": {
        "package_name": "Cataract Phacoemulsification with IOL",
        "required_evidence": [
            {"key": "biometry", "label": "Ophthalmic Biometry / A-Scan", "keywords": ("biometry", "a-scan", "iol", "keratometry"), "mandatory": True},
            {"key": "pre_anesthesia", "label": "Pre-Anesthesia Lab Panel (FBS/CBC/ECG)", "keywords": ("glucose", "fbs", "hemoglobin", "ecg", "4548-4", "1558-6"), "mandatory": True},
            {"key": "consent", "label": "Signed Surgical Consent", "keywords": ("consent", "surgical"), "mandatory": True},
        ],
    },
    "N18": {
        "package_name": "Chronic Kidney Disease / Maintenance Hemodialysis",
        "required_evidence": [
            {"key": "creatinine", "label": "Serum Creatinine / eGFR", "keywords": ("creatinine", "egfr", "2160-0", "33914-3"), "mandatory": True},
            {"key": "serology", "label": "Viral Serology (HBsAg / HCV / HIV)", "keywords": ("hbsag", "hcv", "serology", "viral"), "mandatory": True},
            {"key": "nephrology_note", "label": "Nephrologist Clinical Note", "keywords": ("nephrology", "dialysis", "ckd", "consultation"), "mandatory": True},
        ],
    },
    "S72": {
        "package_name": "Femur Fracture / Orthopaedic Surgical Fixation",
        "required_evidence": [
            {"key": "imaging", "label": "X-Ray / Orthopaedic Imaging Report", "keywords": ("x-ray", "xray", "radiograph", "fracture", "imaging"), "mandatory": True},
            {"key": "cbc_coag", "label": "CBC & Coagulation Profile", "keywords": ("hemoglobin", "cbc", "pt/inr", "coagulation", "718-7"), "mandatory": True},
            {"key": "surgical_plan", "label": "Orthopaedic Surgical Plan", "keywords": ("surgical", "orthopaedic", "fixation", "implant"), "mandatory": True},
        ],
    },
}


class PreAuthCheckRequest(BaseModel):
    patient_id: str
    icd10_code: str = Field(..., min_length=2, max_length=20)
    organization_id: str | None = None


def _resource_searchable_text(res: dict[str, Any]) -> str:
    rdata = res.get("resource_data") or {}
    meta = res.get("metadata_") or {}
    parts = [
        res.get("resource_type"),
        str(rdata.get("code") or ""),
        str(rdata.get("type") or ""),
        rdata.get("description"),
        rdata.get("conclusion"),
        rdata.get("extractedText"),
        meta.get("filename"),
        meta.get("summary"),
    ]
    return " ".join(str(p) for p in parts if p).lower()


def _resource_sha256(res: dict[str, Any]) -> str:
    meta = res.get("metadata_") or {}
    if meta.get("sha256"):
        return str(meta["sha256"])
    canonical = json.dumps(res.get("resource_data") or {}, sort_keys=True, default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def assemble_preauth_package(
    *,
    patient_id: str,
    icd10_code: str,
    resources: list[dict[str, Any]],
    patient_profile: dict[str, Any] | None = None,
    organization_info: dict[str, Any] | None = None,
) -> dict[str, Any]:
    prefix = (icd10_code or "").strip().upper()[:3]
    pkg = PMJAY_PACKAGE_CHECKLISTS.get(prefix)
    if not pkg:
        pkg = {
            "package_name": f"General Inpatient / Daycare Package ({icd10_code.upper()})",
            "required_evidence": [
                {"key": "clinical_note", "label": "Treating Clinician Admission / Consultation Note", "keywords": ("consultation", "admission", "clinical", "discharge"), "mandatory": True},
                {"key": "lab_report", "label": "Diagnostic Lab / Imaging Proof", "keywords": ("observation", "diagnosticreport", "imaging", "lab"), "mandatory": True},
            ],
        }

    checklist_results: list[dict[str, Any]] = []
    attached_evidence: list[dict[str, Any]] = []
    missing_docs: list[str] = []
    verified_hits = 0

    for req in pkg["required_evidence"]:
        matched_res: list[dict[str, Any]] = []
        for res in resources:
            if res.get("review_state") == "unverified_draft":
                continue
            blob = _resource_searchable_text(res)
            if any(kw in blob for kw in req["keywords"]):
                matched_res.append(res)

        if not matched_res:
            checklist_results.append(
                {
                    "key": req["key"],
                    "label": req["label"],
                    "mandatory": req["mandatory"],
                    "status": "missing",
                    "matched_count": 0,
                    "sources": [],
                }
            )
            missing_docs.append(req["label"])
            continue

        trust_levels = [
            (r.get("source_trust") or (r.get("resource_data") or {}).get("sourceTrust") or "patient_self_uploaded")
            for r in matched_res
        ]
        has_hospital_verified = any(t == "hospital_verified" for t in trust_levels)
        status_label = "hospital_verified" if has_hospital_verified else "patient_self_uploaded"
        if has_hospital_verified:
            verified_hits += 1

        sources = []
        for r in matched_res:
            sha = _resource_sha256(r)
            trust = r.get("source_trust") or (r.get("resource_data") or {}).get("sourceTrust") or "patient_self_uploaded"
            entry = {
                "resource_id": str(r.get("id")),
                "bundle_id": str(r.get("bundle_id")) if r.get("bundle_id") else None,
                "resource_type": r.get("resource_type"),
                "source_trust": trust,
                "facility": r.get("source_organization_name") or (r.get("metadata_") or {}).get("facility"),
                "sha256": sha,
            }
            sources.append(entry)
            attached_evidence.append(entry)

        checklist_results.append(
            {
                "key": req["key"],
                "label": req["label"],
                "mandatory": req["mandatory"],
                "status": status_label,
                "matched_count": len(matched_res),
                "sources": sources,
            }
        )

    total_req = len(pkg["required_evidence"])
    present_count = total_req - len(missing_docs)
    readiness_pct = round((present_count / max(total_req, 1)) * 100)

    ins = (patient_profile or {}).get("insurance") or {}
    ins_status = ins.get("verification_status") or "missing"
    hfr_id = (organization_info or {}).get("abdm_facility_id") or (organization_info or {}).get("hfr_id")

    manifest_hash = hashlib.sha256(
        json.dumps(
            {
                "patient_id": patient_id,
                "icd10": icd10_code.upper(),
                "evidence": attached_evidence,
            },
            sort_keys=True,
        ).encode("utf-8")
    ).hexdigest()

    return {
        "patient_id": patient_id,
        "icd10_code": icd10_code.upper(),
        "package_name": pkg["package_name"],
        "readiness_score_pct": readiness_pct,
        "ready_for_submission": len(missing_docs) == 0 and verified_hits == total_req,
        "insurance_verification_status": ins_status,
        "facility_hfr_id": hfr_id,
        "checklist": checklist_results,
        "missing_documents": missing_docs,
        "provenance_manifest": {
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "manifest_sha256": manifest_hash,
            "evidence_items": attached_evidence,
        },
    }
