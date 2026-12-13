"""
Comprehensive Cross-Cutting Test Suite for CCIP Additional Features (P0-P4):
- P1: Indian FDC Multi-Ingredient Decomposition & AYUSH-Allopathy Interaction Engine
- P2: Cross-Lab Unit Normalization, CKD-EPI eGFR, Velocity Alerts & Open-Loop Closure
- P3: 3-Tier OCR/VLM Pipeline (pypdf -> RapidOCR -> VLM behind llm_policy + Pydantic schema),
      Vernacular Zero-Hallucination Explainer & Caregiver Proxy Delegation
- P4: Stigma-Safe Category/Date Consent Filtering (PostgreSQL/KG/Qdrant) & PM-JAY Pre-Auth Assembler
"""

from __future__ import annotations

import os
import sys
import uuid
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import HTTPException

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)
SHARED_DIR = os.path.join(PROJECT_ROOT, "shared")
if SHARED_DIR not in sys.path:
    sys.path.insert(0, SHARED_DIR)


def _switch_service_app(service_name: str):
    service_dir = os.path.join(PROJECT_ROOT, "services", service_name)
    for k in list(sys.modules.keys()):
        if k == "app" or k.startswith("app."):
            del sys.modules[k]
    for p in list(sys.path):
        if os.path.join(PROJECT_ROOT, "services") in p:
            sys.path.remove(p)
    sys.path.insert(0, service_dir)


class TestIndianFDCAndAyushSafety:
    def test_fdc_decomposition_and_hidden_duplicate_detection(self):
        _switch_service_app("clinical")
        from app.terminology import decompose_medication, normalize_medication
        from app.medication_safety import check_medication_safety

        telma_h = normalize_medication("Telma-H 40mg OD")
        assert telma_h.is_fdc is True
        assert [i.canonical_name for i in telma_h.ingredients] == ["Telmisartan", "Hydrochlorothiazide"]

        glycomet_gp = decompose_medication("Glycomet-GP 1")
        assert {g.canonical_name for g in glycomet_gp} == {"Metformin", "Glimepiride"}

        alerts = check_medication_safety(["Telma-H 40mg", "Telmisartan 40mg", "Glycomet-GP", "Glycomet 500mg"])
        dup_ingredients = {a.shared_ingredient for a in alerts if a.alert_type == "duplicate_therapy"}
        assert "Telmisartan" in dup_ingredients
        assert "Metformin" in dup_ingredients

    def test_ayush_allopathy_interactions_with_uncertainty(self):
        _switch_service_app("clinical")
        from app.medication_safety import check_medication_safety

        alerts = check_medication_safety(["Thyronorm 50mcg", "Ashwagandha 500mg", "Coumadin 5mg", "Guggul"])
        ayush_alerts = [a for a in alerts if a.alert_type == "ayush_interaction"]
        assert len(ayush_alerts) >= 2
        assert all(a.uncertainty_note and a.source_reference for a in ayush_alerts)


class TestLabUnitNormalizationAndOpenLoops:
    def test_unit_conversion_dedup_egfr_and_velocity_alerts(self):
        _switch_service_app("clinical")
        from app.unit_normalizer import (
            compute_ckd_epi_egfr,
            deduplicate_same_sample_observations,
            detect_velocity_alerts,
            normalize_lab_value,
        )

        gluc = normalize_lab_value("Fasting Glucose", "10.0", "mmol/L")
        assert gluc.converted is True
        assert 179.0 <= gluc.canonical_value <= 181.0
        assert gluc.canonical_unit == "mg/dL"

        creat = normalize_lab_value("Serum Creatinine", "176.8", "umol/L")
        assert creat.converted is True
        assert creat.canonical_value == 2.0
        assert creat.canonical_unit == "mg/dL"

        deduped = deduplicate_same_sample_observations([
            {"loinc_code": "2160-0", "date": "2026-10-01", "source_trust": "patient_self_uploaded", "canonical_value": 1.1},
            {"loinc_code": "2160-0", "date": "2026-10-01", "source_trust": "hospital_verified", "canonical_value": 1.0},
        ])
        assert len(deduped) == 1
        assert deduped[0]["source_trust"] == "hospital_verified"
        assert len(deduped[0]["provenance_links"]) == 2

        egfr = compute_ckd_epi_egfr(1.8, 62, "male")
        assert egfr is not None
        assert egfr["equation"] == "CKD-EPI-2021"
        assert egfr["egfr"] < 60

        v_alerts = detect_velocity_alerts([
            {"loinc_code": "2160-0", "canonical_name": "Serum Creatinine", "canonical_value": 1.0, "canonical_unit": "mg/dL", "date": "2026-10-01"},
            {"loinc_code": "2160-0", "canonical_name": "Serum Creatinine", "canonical_value": 1.9, "canonical_unit": "mg/dL", "date": "2026-10-03"},
        ])
        assert len(v_alerts) == 1
        assert v_alerts[0].direction == "rapid_rise"

    def test_open_loop_extraction_and_cross_center_closure(self):
        _switch_service_app("clinical")
        from app.open_loops import extract_orders_from_fhir_resources, match_result_to_loop

        orders = extract_orders_from_fhir_resources([
            {
                "id": str(uuid.uuid4()),
                "resource_type": "ServiceRequest",
                "resource_data": {"resourceType": "ServiceRequest", "code": {"text": "Repeat HbA1c in 3 months"}},
            }
        ])
        assert len(orders) == 1
        assert orders[0].normalized_code == "4548-4"

        match = match_result_to_loop(
            orders[0].normalized_code,
            orders[0].expected_field,
            [{"id": str(uuid.uuid4()), "resource_type": "Observation", "resource_data": {"resourceType": "Observation", "code": {"text": "HbA1c"}, "valueString": "7.2 %"}}],
        )
        assert match is not None


class TestThreeTierOCRAndVernacular:
    def test_tiered_ocr_escalates_and_validates_vlm_schema(self, monkeypatch):
        _switch_service_app("fhir")
        from app.ocr_pipeline import run_tiered_image_ocr
        from app.prescription_normalizer import StructuredPrescriptionExtraction, ExtractedMedicationItem

        # Simulate Tier 2 low confidence (< 0.70) triggering Tier 3 VLM
        monkeypatch.setenv("ON_PREM_ONLY", "true")
        mock_vlm = StructuredPrescriptionExtraction(
            extraction_tier="tier3_vlm",
            average_confidence=0.64,
            is_handwritten=True,
            ambiguous_tokens=["Tab. ??? 1-0-1"],
            medications=[
                ExtractedMedicationItem(
                    brand_or_name="Telma-H",
                    strength="40mg",
                    frequency_raw="1-0-1",
                    frequency_normalized="morning & night (twice daily)",
                    timing="after food",
                    confidence=0.64,
                    needs_review=True,
                )
            ],
            raw_text="Rx Telma-H 40mg 1-0-1 PC",
        )
        with patch("app.ocr_pipeline._run_tier2_ocr_on_image", return_value=("Rx ???", 0.42, "rapidocr")):
            with patch("app.ocr_pipeline._call_vlm_tier3_sync", return_value=mock_vlm) as vlm_mock:
                res = run_tiered_image_ocr(b"fake-img", filename="whatsapp_rx.jpg")
                vlm_mock.assert_called_once()
                assert res.extraction_tier == "tier3_vlm"
                assert res.is_handwritten is True
                assert res.medications[0]["brand_or_name"] == "Telma-H"

    def test_vlm_blocked_by_llm_policy_when_cloud_forbidden(self, monkeypatch):
        _switch_service_app("fhir")
        from app.ocr_pipeline import _call_vlm_tier3_sync
        from app.config import settings

        monkeypatch.setenv("ON_PREM_ONLY", "true")
        monkeypatch.setattr(settings, "VLM_PROVIDER", "gemini")
        assert _call_vlm_tier3_sync([b"png"], "hint") is None

    def test_vernacular_explainer_withholds_unverified_drafts(self):
        _switch_service_app("graphrag")
        from app.vernacular_explainer import build_vernacular_explanation

        resp = build_vernacular_explanation(
            patient_id=uuid.uuid4(),
            language="hi",
            verified_entities=[
                {
                    "entity_type": "medication",
                    "display_name": "Metformin 500mg",
                    "review_state": "verified",
                    "source_trust": "hospital_verified",
                    "normalized_data": {"dosage": "500", "dosage_unit": "mg", "frequency": "1-0-1 PC"},
                }
            ],
            unverified_drafts=[
                {"filename": "rx_photo.jpg", "medications": [{"medication": "Ambiguous Drug X"}]}
            ],
        )
        assert len(resp.verified_schedules) == 1
        assert "सुबह" in resp.verified_schedules[0].schedule_text
        assert "भोजन के बाद" in resp.verified_schedules[0].schedule_text
        assert len(resp.unverified_withheld) == 1
        assert "Ambiguous Drug X" in resp.unverified_withheld[0]


class TestCaregiverStigmaConsentAndPreAuth:
    @pytest.mark.asyncio
    async def test_caregiver_delegation_and_stigma_consent_scope(self):
        from ccip_shared.policy import evaluate_patient_access
        from ccip_shared.schemas import UserContext, UserRole

        patient_id = uuid.uuid4()
        caregiver_user = UserContext(user_id=uuid.uuid4(), tenant_id=uuid.uuid4(), role=UserRole.PATIENT)
        physician_user = UserContext(user_id=uuid.uuid4(), tenant_id=caregiver_user.tenant_id, role=UserRole.PHYSICIAN)

        # 1. Caregiver lookup: self-profile returns None, caregiver consent query returns scoped row
        empty_res = MagicMock()
        empty_res.first.return_value = None
        cg_res = MagicMock()
        cg_res.first.return_value = ("2026-01-01", "2026-12-31", '["Prescription"]', '["mental_health"]', "caregiver")

        mock_db = MagicMock()
        mock_db.execute = AsyncMock(side_effect=[empty_res, cg_res])

        decision = await evaluate_patient_access(mock_db, caregiver_user, patient_id)
        assert decision.allowed is True
        assert decision.via == "caregiver_delegation"
        assert decision.scope is not None
        assert decision.scope.is_item_allowed(code="F32.9", text_blob="Major Depression") is False
        assert decision.scope.is_item_allowed(code="E11", text_blob="Type 2 Diabetes", recorded_at="2026-06-01") is True
        assert decision.scope.is_item_allowed(code="E11", text_blob="Type 2 Diabetes", recorded_at="2024-01-01") is False

        # 2. Break-glass overrides stigma exclusions
        bg = await evaluate_patient_access(
            mock_db, physician_user, patient_id, break_glass_reason="Acute suicidal ideation ER arrival"
        )
        assert bg.break_glass is True
        assert bg.scope is None

    def test_qdrant_filter_adds_must_not_sensitivity_category(self):
        _switch_service_app("vector")
        from app.qdrant_client import _build_filter

        qfilter = _build_filter({
            "tenant_id": "t1",
            "patient_id": "p1",
            "excluded_categories": ["mental_health", "hiv_sti"],
        })
        assert qfilter is not None
        assert len(qfilter.must) == 2
        assert len(qfilter.must_not) == 2

    def test_pmjay_preauth_assembler_detects_gaps_and_source_trust(self):
        _switch_service_app("fhir")
        from app.preauth_assembler import assemble_preauth_package

        dossier = assemble_preauth_package(
            patient_id=str(uuid.uuid4()),
            icd10_code="I21",
            resources=[
                {
                    "id": str(uuid.uuid4()),
                    "bundle_id": str(uuid.uuid4()),
                    "resource_type": "Observation",
                    "source_trust": "hospital_verified",
                    "review_state": "verified",
                    "resource_data": {"code": {"text": "Cardiac Troponin I"}, "valueString": "2.4 ng/mL"},
                },
                {
                    "id": str(uuid.uuid4()),
                    "bundle_id": str(uuid.uuid4()),
                    "resource_type": "DocumentReference",
                    "source_trust": "patient_self_uploaded",
                    "review_state": "verified",
                    "resource_data": {"description": "12-Lead ECG showing ST elevation"},
                },
            ],
            patient_profile={"insurance": {"verification_status": "staff_verified"}},
            organization_info={"abdm_facility_id": "IN2910000123"},
        )
        assert dossier["readiness_score_pct"] == 50
        assert dossier["ready_for_submission"] is False
        assert "2D Echocardiogram" in dossier["missing_documents"]
        assert dossier["provenance_manifest"]["manifest_sha256"]
