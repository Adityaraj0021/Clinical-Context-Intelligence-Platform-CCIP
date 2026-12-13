"""
GraphRAG Service — Unit Tests

Tests for LLM client abstraction, prompt construction, GraphRAG orchestration,
and citation/conflict/uncertainty formatting.
"""

import uuid
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.llm_client import MockLLMClient, get_llm_client
from app.prompts import (
    SYSTEM_PROMPT_QA,
    SYSTEM_PROMPT_SUMMARY,
    USER_PROMPT_QA_TEMPLATE,
    USER_PROMPT_SUMMARY_TEMPLATE,
)
from app.schemas import ClinicalQueryRequest, SummarizeRequest, Citation
from app.service import GraphRAGService

TENANT_ID = uuid.uuid4()
PATIENT_ID = uuid.uuid4()
USER_ID = uuid.uuid4()


@pytest.fixture
def mock_db():
    db = AsyncMock()
    db.add = MagicMock()
    db.commit = AsyncMock()
    db.refresh = AsyncMock()
    db.execute = AsyncMock()
    return db


@pytest.fixture
def mock_llm():
    client = AsyncMock()
    client.model_name = "test-clinical-llm"
    client.generate = AsyncMock(
        return_value="Patient has controlled Type 2 Diabetes on Metformin without reported adverse events."
    )
    return client


class TestLLMClients:
    @pytest.mark.asyncio
    async def test_mock_llm_qa_response(self):
        mock = MockLLMClient()
        assert mock.model_name == "mock-clinical-synthesizer"
        ans = await mock.generate("You are a clinical assistant", "What is patient diagnosis?")
        assert "Clinical Analysis" in ans

    @pytest.mark.asyncio
    async def test_mock_llm_summary_response(self):
        mock = MockLLMClient()
        ans = await mock.generate("Generate summary", "Please summarize cardiology history")
        assert "Clinical Synthesis Summary" in ans
        assert "Active Conditions" in ans

    def test_get_llm_client_fallback_to_mock(self):
        with patch("app.llm_client.settings.OPENAI_API_KEY", None):
            with patch("app.llm_client.settings.LLM_PROVIDER", "openai"):
                client = get_llm_client()
                assert isinstance(client, MockLLMClient)


class TestGraphRAGOrchestrator:
    def _create_service(self, mock_db, mock_llm):
        svc = GraphRAGService(
            db=mock_db,
            tenant_id=TENANT_ID,
            user_id=USER_ID,
            llm_client=mock_llm,
        )
        # Mock cross-service retrievers
        svc.graph_retriever.get_patient_subgraph = AsyncMock(
            return_value={
                "nodes": [
                    {"labels": ["Condition"], "name": "Type 2 Diabetes", "code": "E11"},
                    {"labels": ["Medication"], "name": "Metformin", "code": "860975"},
                ],
                "relationships": [
                    {"start": "Condition", "type": "TREATED_WITH", "end": "Medication"}
                ],
            }
        )
        svc.graph_retriever.get_condition_timeline = AsyncMock(
            return_value=[
                {"condition": "Type 2 Diabetes", "code": "E11", "onset_date": "2023-01-01", "status": "active"}
            ]
        )
        svc.graph_retriever.get_medication_history = AsyncMock(
            return_value=[
                {"medication": "Metformin", "code": "860975", "start_date": "2023-01-05", "dosage": "500mg", "status": "active"}
            ]
        )
        svc.vector_retriever.search_patient_vectors = AsyncMock(
            return_value=[
                {
                    "source_id": "note-1",
                    "entity_type": "encounter_note",
                    "text_preview": "Patient tolerating metformin well, HbA1c 6.8%",
                    "score": 0.88,
                }
            ]
        )
        svc.quality_retriever.get_data_quality_context = AsyncMock(
            return_value={
                "conflicts": [
                    {"conflict_type": "dosage_discrepancy", "description": "Metformin 500mg vs 1000mg between clinics"}
                ],
                "missing_data": [
                    {"data_type": "HbA1c", "description": "HbA1c overdue by 6 months"}
                ],
            }
        )
        return svc

    @pytest.mark.asyncio
    async def test_answer_query_orchestration(self, mock_db, mock_llm):
        svc = self._create_service(mock_db, mock_llm)
        req = ClinicalQueryRequest(
            patient_id=PATIENT_ID,
            question="What is current diabetic management?",
            specialty="endocrinology",
        )

        resp = await svc.answer_query(req, auth_token="fake_token")

        assert resp.patient_id == PATIENT_ID
        assert resp.question == req.question
        assert "Diabetes" in resp.answer
        assert len(resp.citations) >= 2
        assert len(resp.uncertainties) >= 1
        assert len(resp.conflicts_detected) == 1
        assert resp.conflicts_detected[0]["conflict_type"] == "dosage_discrepancy"

        mock_llm.generate.assert_called_once()
        mock_db.add.assert_called_once()
        mock_db.commit.assert_called_once()
        await svc.close()

    @pytest.mark.asyncio
    async def test_summarize_patient_orchestration(self, mock_db, mock_llm):
        svc = self._create_service(mock_db, mock_llm)
        req = SummarizeRequest(
            patient_id=PATIENT_ID,
            specialty="cardiology",
        )

        resp = await svc.summarize_patient(req, auth_token="fake_token")

        assert resp.patient_id == PATIENT_ID
        assert resp.specialty == "cardiology"
        assert len(resp.active_conditions) >= 1
        assert len(resp.current_medications) >= 1
        assert len(resp.missing_data_alerts) >= 1

        mock_llm.generate.assert_called_once()
        mock_db.add.assert_called_once()
        mock_db.commit.assert_called_once()
        await svc.close()


class TestPromptsAndSchemas:
    def test_qa_prompt_formatting(self):
        prompt = USER_PROMPT_QA_TEMPLATE.format(
            patient_id="123",
            specialty="cardiology",
            question="Is there chest pain?",
            graph_summary="Graph context",
            condition_timeline="Timeline",
            medication_history="Medications",
            vector_evidence="Vectors",
            data_quality_evidence="Quality",
        )
        assert "Is there chest pain?" in prompt
        assert "cardiology" in prompt
        assert "KNOWLEDGE GRAPH CONTEXT" in prompt

    def test_citation_schema(self):
        c = Citation(
            source_type="graph",
            source_id="E11",
            display_name="Type 2 Diabetes",
            evidence="Diagnosed 2023",
            confidence=0.99,
        )
        assert c.source_type == "graph"
        assert c.confidence == 0.99


class TestOPDBriefERCardAndVernacular:
    @pytest.mark.asyncio
    async def test_opd_30sec_brief_and_er_golden_hour_card(self, mock_db, mock_llm):
        svc = GraphRAGService(db=mock_db, tenant_id=TENANT_ID, user_id=USER_ID, llm_client=mock_llm)
        svc.graph_retriever.get_patient_subgraph = AsyncMock(return_value={"nodes": [{"labels": ["Condition"], "name": "CAD"}], "relationships": []})
        svc.graph_retriever.get_condition_timeline = AsyncMock(return_value=[{"condition": "CAD", "code": "I25", "onset_date": "2024-01-01", "status": "active"}])
        svc.graph_retriever.get_medication_history = AsyncMock(return_value=[{"medication": "Warfarin", "dosage": "5mg", "status": "active"}])
        svc.vector_retriever.search_patient_vectors = AsyncMock(return_value=[])
        svc.quality_retriever.get_data_quality_context = AsyncMock(return_value={"conflicts": [], "missing_data": []})
        svc._fetch_patient_profile = AsyncMock(return_value={"blood_group": "O+", "emergency_contacts": [{"name": "Asha", "phone": "9999999999"}]})
        svc._fetch_fhir_resources = AsyncMock(return_value=[
            {"resource_type": "AllergyIntolerance", "resource_data": {"code": {"text": "Penicillin"}, "sourceTrust": "hospital_verified"}},
            {"resource_type": "Observation", "resource_data": {"code": {"text": "Serum Creatinine"}, "valueString": "1.6 mg/dL", "interpretation": [{"text": "High"}], "sourceTrust": "hospital_verified"}, "ingested_at": "2026-10-05"},
        ])

        opd_resp = await svc.summarize_patient(SummarizeRequest(patient_id=PATIENT_ID, specialty="cardiology", profile="opd_30sec"))
        assert opd_resp.profile == "opd_30sec"
        assert len(opd_resp.opd_sections) == 4

        with patch("app.service.emit_audit_event", new_callable=AsyncMock) as audit_mock:
            er_resp = await svc.summarize_patient(
                SummarizeRequest(patient_id=PATIENT_ID, specialty="emergency", profile="er_5sec", break_glass_reason="ER Trauma"),
                break_glass_invoked=True,
                break_glass_reason="ER Trauma",
            )
            audit_mock.assert_called_once()
            assert er_resp.break_glass_invoked is True
            assert er_resp.er_card is not None
            assert er_resp.er_card.blood_group == "O+"
            assert any("Warfarin" in m for m in er_resp.er_card.active_anticoagulants_and_insulin)
            assert any("Penicillin" in a for a in er_resp.er_card.drug_allergies)
        await svc.close()

