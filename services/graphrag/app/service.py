"""
GraphRAG Service — Orchestration Logic

Combines multi-hop graph traversal, semantic vector search, and LLM reasoning
with clinical citations, data conflict detection, and uncertainty reporting.
"""

import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from uuid import UUID

import httpx
from sqlalchemy import select, desc
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.llm_client import get_llm_client, BaseLLMClient
from app.retrievers import GraphRetriever, VectorRetriever, ClinicalDataQualityRetriever
from app.prompts import (
    SYSTEM_PROMPT_OPD_30SEC,
    SYSTEM_PROMPT_QA,
    SYSTEM_PROMPT_SUMMARY,
    USER_PROMPT_OPD_30SEC_TEMPLATE,
    USER_PROMPT_QA_TEMPLATE,
    USER_PROMPT_SUMMARY_TEMPLATE,
)
from app.models import QueryHistory, ClinicalSummary
from app.schemas import (
    ClinicalQueryRequest,
    ClinicalQueryResponse,
    ERGoldenHourCard,
    OPDBriefSection,
    SummarizeRequest,
    SummarizeResponse,
    Citation,
)
from shared.ccip_shared.audit_client import emit_audit_event
from shared.ccip_shared.llm_policy import is_external_llm_allowed, redact_phi
from shared.ccip_shared.logging import get_logger

logger = get_logger(__name__)


class GraphRAGService:
    def __init__(
        self,
        db: AsyncSession,
        tenant_id: UUID,
        user_id: Optional[UUID] = None,
        llm_client: Optional[BaseLLMClient] = None,
    ):
        self.db = db
        self.tenant_id = tenant_id
        self.user_id = user_id
        self.llm = llm_client or get_llm_client()
        self.http_client = httpx.AsyncClient(timeout=35.0, trust_env=False)
        self.graph_retriever = GraphRetriever(self.http_client)
        self.vector_retriever = VectorRetriever(self.http_client)
        self.quality_retriever = ClinicalDataQualityRetriever(self.http_client)

    async def close(self):
        await self.http_client.aclose()

    # =========================================================================
    # Clinical Question Answering (GraphRAG)
    # =========================================================================

    async def answer_query(
        self,
        request: ClinicalQueryRequest,
        auth_token: str = "",
        identity_headers: Optional[Dict[str, str]] = None,
    ) -> ClinicalQueryResponse:
        t0 = time.time()
        patient_id = request.patient_id
        retrieval_errors: List[str] = []

        # 1. Parallel / Multi-source Retrieval
        subgraph = await self.graph_retriever.get_patient_subgraph(
            patient_id,
            auth_token,
            max_depth=request.max_depth or settings.MAX_GRAPH_DEPTH,
            identity_headers=identity_headers,
            errors=retrieval_errors,
        )
        timeline = await self.graph_retriever.get_condition_timeline(
            patient_id, auth_token, identity_headers=identity_headers, errors=retrieval_errors
        )
        meds = await self.graph_retriever.get_medication_history(
            patient_id, auth_token, identity_headers=identity_headers, errors=retrieval_errors
        )

        vector_matches = await self.vector_retriever.search_patient_vectors(
            query=request.question,
            patient_id=patient_id,
            auth_token=auth_token,
            top_k=settings.VECTOR_TOP_K,
            score_threshold=settings.VECTOR_MIN_SCORE,
            identity_headers=identity_headers,
            errors=retrieval_errors,
        )

        quality_context = await self.quality_retriever.get_data_quality_context(
            patient_id, auth_token, identity_headers=identity_headers, errors=retrieval_errors
        )

        evidence_counts = {
            "graph_nodes": len(subgraph.get("nodes", [])),
            "conditions": len(timeline),
            "medications": len(meds),
            "vector_matches": len(vector_matches),
            "conflicts": len(quality_context.get("conflicts", [])),
            "missing_data": len(quality_context.get("missing_data", [])),
        }
        total_evidence = (
            evidence_counts["graph_nodes"]
            + evidence_counts["conditions"]
            + evidence_counts["medications"]
            + evidence_counts["vector_matches"]
        )
        degraded = bool(retrieval_errors) or total_evidence == 0
        is_mock = self.llm.model_name == "mock-clinical-synthesizer"

        # 2. Build Context Strings & Citations
        graph_summary_str = self._format_graph_context(subgraph)
        timeline_str = self._format_timeline(timeline)
        meds_str = self._format_meds(meds)
        vector_str = self._format_vector_matches(vector_matches)
        quality_str = self._format_data_quality(quality_context)

        citations = self._build_citations(subgraph, timeline, meds, vector_matches)
        uncertainties = self._extract_uncertainties(quality_context, subgraph, vector_matches)
        if retrieval_errors:
            uncertainties.append(f"Partial retrieval failure: {len(retrieval_errors)} source(s) unavailable")
        conflicts = quality_context.get("conflicts", [])

        # 3. Refuse to fabricate when no clinical evidence was retrieved
        if total_evidence == 0:
            answer = (
                "Insufficient clinical evidence was retrieved for this patient to answer the query safely. "
                + (
                    f"Upstream retrieval errors: {'; '.join(retrieval_errors)}"
                    if retrieval_errors
                    else "No knowledge graph nodes, timelines, medications, or vector passages were found."
                )
            )
        else:
            user_prompt = redact_phi(
                USER_PROMPT_QA_TEMPLATE.format(
                    patient_id=str(patient_id),
                    specialty=request.specialty or "general",
                    question=request.question,
                    graph_summary=graph_summary_str,
                    condition_timeline=timeline_str,
                    medication_history=meds_str,
                    vector_evidence=vector_str,
                    data_quality_evidence=quality_str,
                )
            )

            if not is_external_llm_allowed(settings.LLM_PROVIDER) and not is_mock:
                answer = (
                    "External LLM provider blocked by ON_PREM_ONLY / LLM policy. "
                    "Use an on-prem model or review structured citations below."
                )
                uncertainties.append("Outbound LLM call blocked by ccip_shared.llm_policy")
            else:
                answer = await self.llm.generate(
                    system_prompt=SYSTEM_PROMPT_QA,
                    user_prompt=user_prompt,
                )
            valid_ids = {f"E{i+1}" for i in range(len(citations))}
            import re as _re
            referenced = set(_re.findall(r"\[E\d+\]", answer))
            unknown = [r for r in referenced if r.strip("[]") not in valid_ids]
            if unknown:
                uncertainties.append(f"Unverified citation IDs referenced by model: {', '.join(sorted(unknown))}")
            if is_mock:
                answer = "[MOCK OUTPUT — Configure an LLM API key for live clinical synthesis]\n\n" + answer

        latency_ms = int((time.time() - t0) * 1000)

        # 4. Save Query History
        history = QueryHistory(
            tenant_id=self.tenant_id,
            patient_id=patient_id,
            user_id=self.user_id,
            query_text=request.question,
            query_type="qa",
            specialty=request.specialty,
            answer=answer,
            graph_context=subgraph if request.include_raw_context else None,
            vector_context=vector_matches if request.include_raw_context else None,
            citations=[c.dict() for c in citations],
            uncertainties=uncertainties,
            conflicts_detected=conflicts,
            llm_model=self.llm.model_name,
            latency_ms=latency_ms,
        )
        self.db.add(history)
        await self.db.commit()

        return ClinicalQueryResponse(
            patient_id=patient_id,
            question=request.question,
            answer=answer,
            specialty=request.specialty or "general",
            citations=citations,
            uncertainties=uncertainties,
            conflicts_detected=conflicts,
            latency_ms=latency_ms,
            llm_model=self.llm.model_name,
            is_mock=is_mock,
            degraded=degraded,
            evidence_counts=evidence_counts,
            retrieval_errors=retrieval_errors,
            graph_context=subgraph if request.include_raw_context else None,
            vector_context=vector_matches if request.include_raw_context else None,
        )

    # =========================================================================
    # Specialty Patient Summarization
    # =========================================================================

    async def summarize_patient(
        self,
        request: SummarizeRequest,
        auth_token: str = "",
        identity_headers: Optional[Dict[str, str]] = None,
        break_glass_invoked: bool = False,
        break_glass_reason: Optional[str] = None,
    ) -> SummarizeResponse:
        patient_id = request.patient_id
        specialty = request.specialty or "general"
        profile = request.profile or "standard"
        retrieval_errors: List[str] = []

        subgraph = await self.graph_retriever.get_patient_subgraph(
            patient_id,
            auth_token,
            max_depth=2,
            identity_headers=identity_headers,
            errors=retrieval_errors,
        )
        timeline = await self.graph_retriever.get_condition_timeline(
            patient_id, auth_token, identity_headers=identity_headers, errors=retrieval_errors
        )
        meds = await self.graph_retriever.get_medication_history(
            patient_id, auth_token, identity_headers=identity_headers, errors=retrieval_errors
        )
        vector_matches = await self.vector_retriever.search_patient_vectors(
            query=f"clinical history summary key diagnoses {specialty}",
            patient_id=patient_id,
            auth_token=auth_token,
            top_k=6,
            identity_headers=identity_headers,
            errors=retrieval_errors,
        )
        quality_context = await self.quality_retriever.get_data_quality_context(
            patient_id, auth_token, identity_headers=identity_headers, errors=retrieval_errors
        )

        # Fetch optional patient profile & FHIR lab observations for OPD deltas / ER Golden-Hour card
        patient_profile: Dict[str, Any] = {}
        fhir_resources: List[Dict[str, Any]] = []
        if profile in ("opd_30sec", "er_5sec"):
            patient_profile = await self._fetch_patient_profile(patient_id, auth_token, identity_headers)
            fhir_resources = await self._fetch_fhir_resources(patient_id, auth_token, identity_headers)

        if break_glass_invoked:
            await self._record_break_glass_side_effects(
                patient_id=patient_id,
                patient_profile=patient_profile,
                break_glass_reason=break_glass_reason or request.break_glass_reason or "Emergency care",
                auth_token=auth_token,
                identity_headers=identity_headers,
            )

        evidence_counts = {
            "graph_nodes": len(subgraph.get("nodes", [])),
            "conditions": len(timeline),
            "medications": len(meds),
            "vector_matches": len(vector_matches),
            "conflicts": len(quality_context.get("conflicts", [])),
            "missing_data": len(quality_context.get("missing_data", [])),
        }
        total_evidence = (
            evidence_counts["graph_nodes"]
            + evidence_counts["conditions"]
            + evidence_counts["medications"]
            + evidence_counts["vector_matches"]
            + len(fhir_resources)
        )
        degraded = bool(retrieval_errors) or total_evidence == 0
        is_mock = self.llm.model_name == "mock-clinical-synthesizer"

        opd_sections: List[OPDBriefSection] = []
        er_card: Optional[ERGoldenHourCard] = None

        if profile == "er_5sec":
            er_card = self._build_er_golden_hour_card(
                patient_id=patient_id,
                patient_profile=patient_profile,
                subgraph=subgraph,
                timeline=timeline,
                meds=meds,
                fhir_resources=fhir_resources,
                quality_context=quality_context,
            )
            summary_text = self._format_er_card_text(er_card)
        elif profile == "opd_30sec":
            opd_sections = self._build_opd_sections(
                subgraph=subgraph,
                timeline=timeline,
                meds=meds,
                fhir_resources=fhir_resources,
                quality_context=quality_context,
            )
            if total_evidence == 0:
                summary_text = (
                    "Insufficient clinical evidence was retrieved for this patient to generate a 30-second OPD brief safely."
                )
            elif is_mock or not is_external_llm_allowed(settings.LLM_PROVIDER):
                summary_text = self._format_opd_sections_text(opd_sections)
            else:
                lab_text = self._format_lab_deltas(fhir_resources)
                user_prompt = redact_phi(
                    USER_PROMPT_OPD_30SEC_TEMPLATE.format(
                        patient_id=str(patient_id),
                        specialty=specialty,
                        graph_summary=self._format_graph_context(subgraph),
                        condition_timeline=self._format_timeline(timeline),
                        medication_history=self._format_meds(meds),
                        lab_observations=lab_text,
                        vector_evidence=self._format_vector_matches(vector_matches),
                        data_quality_evidence=self._format_data_quality(quality_context),
                    )
                )
                summary_text = await self.llm.generate(
                    system_prompt=SYSTEM_PROMPT_OPD_30SEC,
                    user_prompt=user_prompt,
                )
        elif total_evidence == 0:
            summary_text = (
                "Insufficient clinical evidence was retrieved for this patient to generate a summary safely. "
                + (
                    f"Upstream retrieval errors: {'; '.join(retrieval_errors)}"
                    if retrieval_errors
                    else "No knowledge graph nodes, timelines, medications, or vector passages were found."
                )
            )
        else:
            user_prompt = redact_phi(
                USER_PROMPT_SUMMARY_TEMPLATE.format(
                    patient_id=str(patient_id),
                    specialty=specialty,
                    graph_summary=self._format_graph_context(subgraph),
                    condition_timeline=self._format_timeline(timeline),
                    medication_history=self._format_meds(meds),
                    vector_evidence=self._format_vector_matches(vector_matches),
                    data_quality_evidence=self._format_data_quality(quality_context),
                )
            )

            if not is_external_llm_allowed(settings.LLM_PROVIDER) and not is_mock:
                summary_text = "External LLM provider blocked by ON_PREM_ONLY / LLM policy."
            else:
                summary_text = await self.llm.generate(
                    system_prompt=SYSTEM_PROMPT_SUMMARY.format(specialty=specialty),
                    user_prompt=user_prompt,
                )
            if is_mock:
                summary_text = "[MOCK OUTPUT — Configure an LLM API key for live clinical synthesis]\n\n" + summary_text

        citations = self._build_citations(subgraph, timeline, meds, vector_matches)
        valid_ids = {f"E{i+1}" for i in range(len(citations))}
        uncertainties: List[str] = []
        if summary_text:
            import re as _re
            referenced = set(_re.findall(r"\[E\d+\]", summary_text))
            unknown = [r for r in referenced if r.strip("[]") not in valid_ids]
            if unknown:
                uncertainties.append(f"Unverified citation IDs referenced by model: {', '.join(sorted(unknown))}")

        # Extract discrete lists for structured views
        active_conditions = [f"{c.get('condition')} ({c.get('code')})" for c in timeline if c.get("condition")]
        current_meds = [f"{m.get('medication')} ({m.get('dosage') or ''})" for m in meds if m.get("medication")]
        missing_alerts = [m.get("description", str(m)) for m in quality_context.get("missing_data", [])]

        summary_record = ClinicalSummary(
            tenant_id=self.tenant_id,
            patient_id=patient_id,
            specialty=specialty,
            summary_text=summary_text,
            active_conditions=active_conditions,
            current_medications=current_meds,
            missing_data_alerts=missing_alerts,
            citations=[c.dict() for c in citations],
            llm_model=self.llm.model_name,
        )
        self.db.add(summary_record)
        await self.db.commit()

        return SummarizeResponse(
            patient_id=patient_id,
            specialty=specialty,
            profile=profile,
            summary_text=summary_text,
            active_conditions=active_conditions,
            current_medications=current_meds,
            missing_data_alerts=missing_alerts,
            opd_sections=opd_sections,
            er_card=er_card,
            break_glass_invoked=break_glass_invoked,
            citations=citations,
            llm_model=self.llm.model_name,
            is_mock=is_mock,
            degraded=degraded,
            evidence_counts=evidence_counts,
            retrieval_errors=retrieval_errors,
            generated_at=datetime.now(timezone.utc),
        )

    # =========================================================================
    # Query History
    # =========================================================================

    async def get_history(self, patient_id: UUID, limit: int = 20) -> List[QueryHistory]:
        stmt = (
            select(QueryHistory)
            .where(
                QueryHistory.tenant_id == self.tenant_id,
                QueryHistory.patient_id == patient_id,
            )
            .order_by(desc(QueryHistory.created_at))
            .limit(limit)
        )
        result = await self.db.execute(stmt)
        return list(result.scalars().all())

    # =========================================================================
    # Helpers: Formatting & Citation Parsing
    # =========================================================================

    def _format_graph_context(self, subgraph: Dict[str, Any]) -> str:
        nodes = subgraph.get("nodes", [])
        relationships = subgraph.get("relationships", [])
        if not nodes:
            return "No connected graph entities recorded."

        lines = [f"Total Nodes: {len(nodes)}, Total Relationships: {len(relationships)}"]
        for node in nodes[:25]:
            labels = node.get("labels", [])
            name = node.get("name") or node.get("display_name") or "Unnamed"
            code = node.get("code") or ""
            lines.append(f"- [{', '.join(labels)}] {name} {f'(Code: {code})' if code else ''}")

        for rel in relationships[:25]:
            lines.append(f"- Relationship: ({rel.get('start')}) --[{rel.get('type')}]--> ({rel.get('end')})")

        return "\n".join(lines)

    def _format_timeline(self, timeline: List[Dict[str, Any]]) -> str:
        if not timeline:
            return "No documented condition timeline."
        lines = []
        for c in timeline:
            lines.append(f"- {c.get('onset_date', 'Unknown date')}: {c.get('condition')} [Code: {c.get('code')}] Status: {c.get('status')}")
        return "\n".join(lines)

    def _format_meds(self, meds: List[Dict[str, Any]]) -> str:
        if not meds:
            return "No documented medication records."
        lines = []
        for m in meds:
            lines.append(f"- {m.get('start_date', 'Unknown date')}: {m.get('medication')} ({m.get('dosage', 'Standard dose')}) Status: {m.get('status')}")
        return "\n".join(lines)

    def _format_vector_matches(self, vector_matches: List[Dict[str, Any]]) -> str:
        if not vector_matches:
            return "No matching semantic passages found."
        lines = []
        for v in vector_matches:
            lines.append(f"- [Score: {v.get('score', 0):.2f}] {v.get('text_preview', '')}")
        return "\n".join(lines)

    def _format_data_quality(self, quality_context: Dict[str, Any]) -> str:
        conflicts = quality_context.get("conflicts", [])
        missing = quality_context.get("missing_data", [])
        if not conflicts and not missing:
            return "No data conflicts or missing data alerts recorded."

        lines = []
        if conflicts:
            lines.append("Active Conflicts:")
            for c in conflicts:
                lines.append(f"  * {c.get('conflict_type')}: {c.get('description', '')}")
        if missing:
            lines.append("Missing Data Alerts:")
            for m in missing:
                lines.append(f"  * Missing {m.get('data_type')}: {m.get('reason', '')}")
        return "\n".join(lines)

    def _build_citations(
        self,
        subgraph: Dict[str, Any],
        timeline: List[Dict[str, Any]],
        meds: List[Dict[str, Any]],
        vector_matches: List[Dict[str, Any]],
    ) -> List[Citation]:
        citations = []
        # Add citations from timeline
        for t in timeline[:5]:
            citations.append(
                Citation(
                    source_type="graph",
                    source_id=t.get("code") or "condition",
                    display_name=t.get("condition", "Condition"),
                    evidence=f"Diagnosed on {t.get('onset_date')}, status {t.get('status')}",
                    confidence=1.0,
                )
            )
        # Add citations from meds
        for m in meds[:5]:
            citations.append(
                Citation(
                    source_type="graph",
                    source_id=m.get("code") or "medication",
                    display_name=m.get("medication", "Medication"),
                    evidence=f"Started {m.get('start_date')}, dosage: {m.get('dosage')}",
                    confidence=1.0,
                )
            )
        # Add citations from vectors
        for v in vector_matches[:3]:
            citations.append(
                Citation(
                    source_type="vector",
                    source_id=str(v.get("source_id", "vector")),
                    display_name=v.get("entity_type", "narrative"),
                    evidence=v.get("text_preview", "")[:120],
                    confidence=v.get("score"),
                )
            )
        return citations

    def _extract_uncertainties(
        self,
        quality_context: Dict[str, Any],
        subgraph: Dict[str, Any],
        vector_matches: List[Dict[str, Any]],
    ) -> List[str]:
        uncertainties = []
        for m in quality_context.get("missing_data", []):
            uncertainties.append(f"Missing clinical data: {m.get('description', 'Key clinical parameters not documented')}")
        for c in quality_context.get("conflicts", []):
            uncertainties.append(f"Data contradiction detected: {c.get('conflict_type')} across provider sources")
        if not subgraph.get("nodes") and not vector_matches:
            uncertainties.append("Sparse longitudinal record — inference made on partial data")
        return uncertainties

    # =========================================================================
    # OPD 30-Second Brief, 5-Second ER Card & Break-Glass Helpers
    # =========================================================================

    async def _fetch_patient_profile(
        self,
        patient_id: UUID,
        auth_token: str,
        identity_headers: Optional[Dict[str, str]],
    ) -> Dict[str, Any]:
        headers = dict(identity_headers or {})
        if auth_token:
            headers["Authorization"] = f"Bearer {auth_token}"
        try:
            resp = await self.http_client.get(
                f"{settings.PATIENT_SERVICE_URL}/api/v1/patients/{patient_id}",
                headers=headers,
            )
            if resp.status_code == 200:
                return resp.json().get("data") or {}
        except Exception as exc:
            logger.debug("Optional patient profile lookup skipped: %s", exc)
        return {}

    async def _fetch_fhir_resources(
        self,
        patient_id: UUID,
        auth_token: str,
        identity_headers: Optional[Dict[str, str]],
    ) -> List[Dict[str, Any]]:
        headers = dict(identity_headers or {})
        if auth_token:
            headers["Authorization"] = f"Bearer {auth_token}"
        try:
            resp = await self.http_client.get(
                f"{settings.FHIR_SERVICE_URL}/api/v1/fhir/patients/{patient_id}/resources",
                headers=headers,
            )
            if resp.status_code == 200:
                return (resp.json().get("data") or {}).get("resources", [])
        except Exception as exc:
            logger.debug("Optional FHIR lookup skipped: %s", exc)
        return []

    async def _record_break_glass_side_effects(
        self,
        *,
        patient_id: UUID,
        patient_profile: Dict[str, Any],
        break_glass_reason: str,
        auth_token: str,
        identity_headers: Optional[Dict[str, str]],
    ) -> None:
        actor_role = (identity_headers or {}).get("X-User-Role", "physician")
        await emit_audit_event(
            service_name="graphrag-service",
            action="BREAK_GLASS_ACCESS",
            resource_type="PatientClinicalSummary",
            tenant_id=self.tenant_id,
            user_id=self.user_id,
            user_role=actor_role,
            patient_id=patient_id,
            purpose="EMERGENCY_BREAK_GLASS",
            outcome="ALLOW",
            details={"break_glass_reason": break_glass_reason[:200]},
        )

        recipient_addr = (
            patient_profile.get("contact_email")
            or patient_profile.get("contact_phone")
            or f"patient-{patient_id}@ccip.local"
        )
        headers = dict(identity_headers or {})
        if auth_token:
            headers["Authorization"] = f"Bearer {auth_token}"
        try:
            await self.http_client.post(
                f"{settings.NOTIFICATION_SERVICE_URL}/api/v1/notifications/send",
                headers=headers,
                json={
                    "recipient_id": str(patient_id),
                    "channel": "email",
                    "recipient_address": recipient_addr,
                    "priority": "urgent",
                    "template_code": "BREAK_GLASS_ALERT",
                    "template_data": {
                        "recipient_name": patient_profile.get("first_name") or "Patient",
                        "actor_user_id": str(self.user_id),
                        "actor_role": actor_role,
                        "break_glass_reason": break_glass_reason[:200],
                        "accessed_at": datetime.now(timezone.utc).isoformat(),
                    },
                },
            )
        except Exception as exc:
            logger.debug("Break-glass notification skipped: %s", exc)

    def _extract_numeric(self, raw: Any) -> Optional[float]:
        import re as _re
        m = _re.search(r"(-?\d+(?:\.\d+)?)", str(raw or ""))
        return float(m.group(1)) if m else None

    def _compute_lab_deltas(self, fhir_resources: List[Dict[str, Any]]) -> List[str]:
        by_test: Dict[str, List[tuple[str, float, str, str]]] = {}
        for r in fhir_resources:
            if r.get("resource_type") != "Observation":
                continue
            rdata = r.get("resource_data") or {}
            test = (rdata.get("code") or {}).get("text") or "Observation"
            val_str = rdata.get("valueString") or ""
            num = self._extract_numeric(val_str)
            if num is None:
                continue
            status_val = ((rdata.get("interpretation") or [{}])[0]).get("text", "")
            trust = rdata.get("sourceTrust") or (r.get("metadata_") or {}).get("source_trust") or "hospital_verified"
            dt = str(r.get("ingested_at") or rdata.get("effectiveDateTime") or "")
            by_test.setdefault(test, []).append((dt, num, f"{val_str} ({status_val or 'Checked'}, {trust})", status_val))

        out_lines: List[str] = []
        for test, pts in by_test.items():
            pts.sort(key=lambda x: x[0])
            latest = pts[-1]
            is_abnormal = latest[3] in ("High", "Low", "Critical")
            if len(pts) >= 2:
                prev = pts[-2]
                arrow = "↑" if latest[1] > prev[1] else ("↓" if latest[1] < prev[1] else "→")
                if is_abnormal or arrow != "→":
                    out_lines.append(f"{test}: {latest[2]} {arrow} vs prior {prev[1]}")
            elif is_abnormal:
                out_lines.append(f"{test}: {latest[2]}")
        return out_lines[:6]

    def _format_lab_deltas(self, fhir_resources: List[Dict[str, Any]]) -> str:
        deltas = self._compute_lab_deltas(fhir_resources)
        return "\n".join(f"- {d}" for d in deltas) if deltas else "No out-of-range lab deltas recorded."

    def _build_opd_sections(
        self,
        *,
        subgraph: Dict[str, Any],
        timeline: List[Dict[str, Any]],
        meds: List[Dict[str, Any]],
        fhir_resources: List[Dict[str, Any]],
        quality_context: Dict[str, Any],
    ) -> List[OPDBriefSection]:
        risks: List[str] = []
        for r in fhir_resources:
            if r.get("resource_type") == "AllergyIntolerance":
                rdata = r.get("resource_data") or {}
                name = (rdata.get("code") or {}).get("text") or "Documented Allergy"
                trust = rdata.get("sourceTrust") or "hospital_verified"
                risks.append(f"Allergy: {name} [{trust}]")
        for c in timeline:
            cond = c.get("condition")
            if cond:
                risks.append(f"{cond} ({c.get('code') or 'active'}) [hospital_verified]")
        if not risks:
            risks = ["No critical risks or documented allergies found in retrieved context."]

        med_lines: List[str] = []
        seen_meds = set()
        for m in meds:
            name = m.get("medication")
            if not name:
                continue
            key = name.strip().lower()
            if key in seen_meds:
                continue
            seen_meds.add(key)
            med_lines.append(f"{name} {m.get('dosage') or ''}".strip() + " [hospital_verified]")
        if not med_lines:
            med_lines = ["No active medications documented."]

        lab_deltas = self._compute_lab_deltas(fhir_resources) or ["No out-of-range labs with prior deltas."]

        conflicts = quality_context.get("conflicts", [])
        conflict_lines = [
            f"{c.get('conflict_type', 'conflict').upper()}: {c.get('description') or c.get('field_name')}"
            for c in conflicts[:5]
        ] or ["No unresolved cross-hospital discrepancies."]

        return [
            OPDBriefSection(title="1. Top 3 Critical Risks & Documented Allergies", items=risks[:3]),
            OPDBriefSection(title="2. Effective Active Medication Regimen", items=med_lines[:8]),
            OPDBriefSection(title="3. Out-of-Range Labs with Directional Delta", items=lab_deltas),
            OPDBriefSection(title="4. Pending Unresolved Cross-Hospital Discrepancies", items=conflict_lines),
        ]

    def _format_opd_sections_text(self, sections: List[OPDBriefSection]) -> str:
        blocks = []
        for sec in sections:
            lines = "\n".join(f"  - {item}" for item in sec.items)
            blocks.append(f"**{sec.title}**\n{lines}")
        return "\n\n".join(blocks)

    def _build_er_golden_hour_card(
        self,
        *,
        patient_id: UUID,
        patient_profile: Dict[str, Any],
        subgraph: Dict[str, Any],
        timeline: List[Dict[str, Any]],
        meds: List[Dict[str, Any]],
        fhir_resources: List[Dict[str, Any]],
        quality_context: Dict[str, Any],
    ) -> ERGoldenHourCard:
        anticoag_insulin_kw = ("warfarin", "heparin", "enoxaparin", "apixaban", "rivaroxaban", "aspirin", "clopidogrel", "insulin", "lantus")
        high_risk_meds: List[str] = []
        for m in meds:
            name = (m.get("medication") or "").strip()
            if any(k in name.lower() for k in anticoag_insulin_kw):
                high_risk_meds.append(f"{name} ({m.get('dosage') or 'dose unrecorded'})")

        allergies: List[str] = []
        devices: List[str] = []
        renal_val: Optional[str] = None
        trust_notes: List[str] = []

        for r in fhir_resources:
            rtype = r.get("resource_type")
            rdata = r.get("resource_data") or {}
            trust = rdata.get("sourceTrust") or "hospital_verified"
            if rtype == "AllergyIntolerance":
                label = (rdata.get("code") or {}).get("text") or "Unspecified allergy"
                allergies.append(f"{label} ({trust})")
            elif rtype in ("Device", "Procedure"):
                txt = (rdata.get("code") or {}).get("text") or rdata.get("deviceName", [{}])[0].get("name", "")
                if any(k in str(txt).lower() for k in ("pacemaker", "stent", "implant", "prosthesis", "icd")):
                    devices.append(f"{txt} ({trust})")
            elif rtype == "Observation":
                test = ((rdata.get("code") or {}).get("text") or "").lower()
                if "creatinine" in test or "egfr" in test:
                    renal_val = f"{(rdata.get('code') or {}).get('text')}: {rdata.get('valueString')} ({trust})"

        critical_alerts = [
            f"{c.get('conflict_type')}: {c.get('description')}"
            for c in quality_context.get("conflicts", [])[:3]
        ]
        if not allergies:
            trust_notes.append("No formal AllergyIntolerance resource recorded; verify verbally if conscious.")

        return ERGoldenHourCard(
            patient_id=patient_id,
            blood_group=patient_profile.get("blood_group") or "Unknown",
            active_anticoagulants_and_insulin=high_risk_meds,
            drug_allergies=allergies,
            latest_renal_function=renal_val or "Not recorded",
            implanted_devices=devices,
            critical_alerts=critical_alerts,
            emergency_contacts=patient_profile.get("emergency_contacts") or [],
            source_trust_notes=trust_notes,
        )

    def _format_er_card_text(self, card: ERGoldenHourCard) -> str:
        return (
            f"**5-SECOND ER GOLDEN-HOUR CARD**\n"
            f"- Blood Group: {card.blood_group}\n"
            f"- Anticoagulants / Insulin: {', '.join(card.active_anticoagulants_and_insulin) or 'None recorded'}\n"
            f"- Drug Allergies: {', '.join(card.drug_allergies) or 'None documented'}\n"
            f"- Latest Renal Function: {card.latest_renal_function}\n"
            f"- Implanted Devices: {', '.join(card.implanted_devices) or 'None documented'}"
        )


