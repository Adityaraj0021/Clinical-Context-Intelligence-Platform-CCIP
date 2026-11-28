"""
Tests for Phase 1-4 Roadmap Implementations:
- Phase 1: Policy Decision Point (PDP)
- Phase 2: LLM Policy & PHI Redaction
- Phase 4: Terminology Normalization & Medication Safety
"""

from __future__ import annotations

import os
import sys
import uuid
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import HTTPException

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)
SHARED_DIR = os.path.join(PROJECT_ROOT, "shared")
if SHARED_DIR not in sys.path:
    sys.path.insert(0, SHARED_DIR)


class TestPolicyDecisionPoint:
    @pytest.mark.asyncio
    async def test_patient_self_access_allowed_and_cross_patient_denied(self):
        from ccip_shared.policy import evaluate_patient_access
        from ccip_shared.schemas import UserContext, UserRole

        own_pid = uuid.uuid4()
        other_pid = uuid.uuid4()
        user = UserContext(user_id=uuid.uuid4(), tenant_id=uuid.uuid4(), role=UserRole.PATIENT)

        mock_res = MagicMock()
        mock_res.first.return_value = (own_pid,)
        mock_db = MagicMock()
        mock_db.execute = AsyncMock(return_value=mock_res)

        decision = await evaluate_patient_access(mock_db, user, own_pid)
        assert decision.allowed is True
        assert decision.via == "self"

        with pytest.raises(HTTPException) as exc:
            await evaluate_patient_access(mock_db, user, other_pid)
        assert exc.value.status_code == 403

    @pytest.mark.asyncio
    async def test_physician_break_glass_and_consent_requirement(self):
        from ccip_shared.policy import evaluate_patient_access
        from ccip_shared.schemas import UserContext, UserRole

        pid = uuid.uuid4()
        doc = UserContext(user_id=uuid.uuid4(), tenant_id=uuid.uuid4(), role=UserRole.PHYSICIAN)

        mock_empty = MagicMock()
        mock_empty.first.return_value = None
        mock_db = MagicMock()
        mock_db.execute = AsyncMock(return_value=mock_empty)

        with pytest.raises(HTTPException) as exc:
            await evaluate_patient_access(mock_db, doc, pid, require_explicit_consent=True)
        assert exc.value.status_code == 403

        bg = await evaluate_patient_access(
            mock_db, doc, pid, break_glass_reason="Unconscious ER trauma", require_explicit_consent=True
        )
        assert bg.allowed is True
        assert bg.via == "break_glass"
        assert bg.break_glass is True


class TestLLMPolicyAndRedaction:
    def test_redact_phi_removes_identifiers(self):
        from ccip_shared.llm_policy import redact_phi

        raw = "Patient Rohan (rohan@example.com, +91 9876543210) ABHA 91-8842-1920-4102 Aadhaar 1234 5678 9012 has HbA1c 7.1%."
        safe = redact_phi(raw)
        assert "rohan@example.com" not in safe
        assert "9876543210" not in safe
        assert "91-8842-1920-4102" not in safe
        assert "1234 5678 9012" not in safe
        assert "HbA1c 7.1%" in safe

    def test_on_prem_only_blocks_external_providers(self, monkeypatch):
        from ccip_shared.llm_policy import is_external_llm_allowed

        monkeypatch.setenv("ON_PREM_ONLY", "true")
        assert is_external_llm_allowed("openai") is False
        assert is_external_llm_allowed("anthropic") is False
        assert is_external_llm_allowed("local") is True


class TestTerminologyAndMedicationSafety:
    def test_indian_brand_normalization_and_codes(self):
        clinical_dir = os.path.join(PROJECT_ROOT, "services", "clinical")
        for k in list(sys.modules.keys()):
            if k == "app" or k.startswith("app."):
                del sys.modules[k]
        if clinical_dir not in sys.path:
            sys.path.insert(0, clinical_dir)

        from app.terminology import normalize_term

        med = normalize_term("Glycomet 500 mg", category="medication")
        assert med.canonical_name == "Metformin"
        assert med.system == "RxNorm"
        assert med.code == "6809"

        lab = normalize_term("HbA1c", category="observation")
        assert lab.system == "LOINC"
        assert lab.code == "4548-4"

        cond = normalize_term("Type 2 Diabetes Mellitus", category="condition")
        assert cond.system == "ICD-10"
        assert cond.code == "E11"

    def test_medication_safety_detects_duplicates_interactions_and_allergies(self):
        clinical_dir = os.path.join(PROJECT_ROOT, "services", "clinical")
        for k in list(sys.modules.keys()):
            if k == "app" or k.startswith("app."):
                del sys.modules[k]
        if clinical_dir not in sys.path:
            sys.path.insert(0, clinical_dir)

        from app.medication_safety import check_medication_safety

        alerts = check_medication_safety(
            medications=["Glycomet 500mg", "Metformin 500mg", "Ecosprin 75mg", "Warfarin 5mg", "Augmentin 625mg"],
            allergies=["Penicillin"],
        )
        types = {a.alert_type for a in alerts}
        assert "duplicate_therapy" in types
        assert "drug_interaction" in types
        assert "allergy" in types
