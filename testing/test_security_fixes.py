"""
Security & Correctness Regression Tests (Phase 0 fixes: F1, F3, F4, F5, O4, O5).
"""

from __future__ import annotations

import os
import re
import sys
import uuid
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest
from fastapi import Depends, FastAPI, Request
from fastapi.responses import JSONResponse
from jose import jwt

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)
SHARED_DIR = os.path.join(PROJECT_ROOT, "shared")
if SHARED_DIR not in sys.path:
    sys.path.insert(0, SHARED_DIR)


def _use_service(service_name: str) -> None:
    """Switch sys.path and sys.modules['app'] to the target microservice."""
    svc_dir = os.path.join(PROJECT_ROOT, "services", service_name)
    for k in list(sys.modules.keys()):
        if k == "app" or k.startswith("app."):
            del sys.modules[k]
    sys.path[:] = [p for p in sys.path if not p.startswith(os.path.join(PROJECT_ROOT, "services"))]
    sys.path.insert(0, svc_dir)


# ---------------------------------------------------------------------------
# F1: Gateway header spoofing & O5: Route boundary matching
# ---------------------------------------------------------------------------

class TestGatewaySecurity:
    @pytest.mark.asyncio
    async def test_proxy_strips_spoofed_identity_headers(self):
        _use_service("gateway")

        from app.proxy import proxy_request
        import app.proxy as proxy_mod

        echo_app = FastAPI()

        @echo_app.get("/echo")
        async def echo(request: Request):
            return JSONResponse({
                "role": request.headers.get("X-User-Role"),
                "roles_all": request.headers.getlist("x-user-role"),
                "user_id": request.headers.get("X-User-Id"),
                "tenant_id": request.headers.get("X-Tenant-Id"),
                "custom": request.headers.get("X-Custom-Header"),
            })

        transport = httpx.ASGITransport(app=echo_app)
        original_client = proxy_mod._client
        proxy_mod._client = httpx.AsyncClient(transport=transport, base_url="http://testserver")
        try:
            # Simulate incoming Starlette request with spoofed lowercase headers
            scope = {
                "type": "http",
                "method": "GET",
                "path": "/echo",
                "query_string": b"",
                "headers": [
                    (b"host", b"gateway:8000"),
                    (b"x-user-role", b"admin"),
                    (b"x-user-id", b"00000000-0000-0000-0000-000000000001"),
                    (b"x-tenant-id", b"00000000-0000-0000-0000-000000000099"),
                    (b"x-custom-header", b"kept"),
                ],
            }

            async def receive():
                return {"type": "http.request", "body": b"", "more_body": False}

            req = Request(scope, receive)
            resp = await proxy_request(
                req,
                "http://testserver/echo",
                extra_headers={
                    "X-User-Id": "11111111-1111-1111-1111-111111111111",
                    "X-Tenant-Id": "22222222-2222-2222-2222-222222222222",
                    "X-User-Role": "patient",
                    "X-User-Email": "patient@example.com",
                },
            )
            assert resp.status_code == 200
            import json
            body = json.loads(resp.body)
            assert body["role"] == "patient"
            assert body["roles_all"] == ["patient"]
            assert body["user_id"] == "11111111-1111-1111-1111-111111111111"
            assert body["tenant_id"] == "22222222-2222-2222-2222-222222222222"
            assert body["custom"] == "kept"
        finally:
            await proxy_mod._client.aclose()
            proxy_mod._client = original_client

    def test_route_resolution_segment_boundaries(self):
        _use_service("gateway")

        from app.routes import _resolve_route

        login_route = _resolve_route("/api/v1/auth/login")
        assert login_route is not None and login_route[1] is False

        me_route = _resolve_route("/api/v1/auth/me")
        assert me_route is not None and me_route[1] is True

        logout_route = _resolve_route("/api/v1/auth/logout")
        assert logout_route is not None and logout_route[1] is True

        assert _resolve_route("/api/v1/authxyz") is None


# ---------------------------------------------------------------------------
# F4: Token type & mandatory role
# ---------------------------------------------------------------------------

class TestTokenValidation:
    def test_refresh_token_rejected_as_access_token(self):
        from fastapi import HTTPException
        from ccip_shared.auth import create_refresh_token, decode_token

        secret = "test-secret-key-min-32-chars-long"
        refresh = create_refresh_token(
            user_id=str(uuid.uuid4()),
            tenant_id=str(uuid.uuid4()),
            secret_key=secret,
        )

        with pytest.raises(HTTPException) as exc:
            decode_token(refresh, secret_key=secret)
        assert exc.value.status_code == 401

        # Explicitly expecting refresh succeeds
        payload = decode_token(refresh, secret_key=secret, expected_type="refresh")
        assert payload.type == "refresh"

    def test_access_token_requires_role_claim(self):
        from fastapi import HTTPException
        from ccip_shared.auth import decode_token

        secret = "test-secret-key-min-32-chars-long"
        token_without_role = jwt.encode(
            {"sub": str(uuid.uuid4()), "tenant_id": str(uuid.uuid4()), "type": "access"},
            secret,
            algorithm="HS256",
        )
        with pytest.raises(HTTPException) as exc:
            decode_token(token_without_role, secret_key=secret)
        assert exc.value.status_code == 401


# ---------------------------------------------------------------------------
# F5: GraphRAG identity propagation & empty-evidence refusal
# ---------------------------------------------------------------------------

class TestGraphRAGSecurityAndReliability:
    @pytest.mark.asyncio
    async def test_graph_retriever_forwards_identity_headers(self):
        _use_service("graphrag")

        from ccip_shared.auth import get_current_user, UserContext
        from app.retrievers import GraphRetriever

        kg_app = FastAPI()
        pid = uuid.uuid4()

        @kg_app.get("/api/v1/kg/patients/{patient_id}/graph")
        async def get_graph(patient_id: uuid.UUID, user: UserContext = Depends(get_current_user)):
            return {
                "patient_id": str(patient_id),
                "nodes": [{"id": "n1", "labels": ["Condition"], "name": "Diabetes"}],
                "relationships": [],
                "node_count": 1,
                "relationship_count": 0,
            }

        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=kg_app), base_url="http://kg-service:8006"
        ) as client:
            retriever = GraphRetriever(client)
            retriever.base_url = "http://kg-service:8006"

            # Without identity_headers -> 401 recorded in errors
            errs_no_id: list[str] = []
            res_no_id = await retriever.get_patient_subgraph(pid, auth_token="tok", errors=errs_no_id)
            assert res_no_id["nodes"] == []
            assert len(errs_no_id) == 1

            # With identity_headers -> 200 with data
            errs_with_id: list[str] = []
            res_with_id = await retriever.get_patient_subgraph(
                pid,
                auth_token="tok",
                identity_headers={
                    "X-User-Id": str(uuid.uuid4()),
                    "X-Tenant-Id": str(uuid.uuid4()),
                    "X-User-Role": "physician",
                },
                errors=errs_with_id,
            )
            assert len(res_with_id["nodes"]) == 1
            assert errs_with_id == []

    @pytest.mark.asyncio
    async def test_graphrag_refuses_to_fabricate_on_empty_evidence(self):
        _use_service("graphrag")

        from app.service import GraphRAGService
        from app.schemas import ClinicalQueryRequest
        from app.llm_client import MockLLMClient

        mock_db = MagicMock()
        mock_db.add = MagicMock()
        mock_db.commit = AsyncMock()

        svc = GraphRAGService(
            db=mock_db,
            tenant_id=uuid.uuid4(),
            user_id=uuid.uuid4(),
            llm_client=MockLLMClient(),
        )
        svc.graph_retriever.get_patient_subgraph = AsyncMock(return_value={"nodes": [], "relationships": []})
        svc.graph_retriever.get_condition_timeline = AsyncMock(return_value=[])
        svc.graph_retriever.get_medication_history = AsyncMock(return_value=[])
        svc.vector_retriever.search_patient_vectors = AsyncMock(return_value=[])
        svc.quality_retriever.get_data_quality_context = AsyncMock(return_value={"conflicts": [], "missing_data": []})

        try:
            resp = await svc.answer_query(
                ClinicalQueryRequest(patient_id=uuid.uuid4(), question="What medications is the patient on?"),
                auth_token="",
            )
            assert resp.degraded is True
            assert resp.evidence_counts["graph_nodes"] == 0
            assert "Insufficient clinical evidence" in resp.answer
        finally:
            await svc.close()


# ---------------------------------------------------------------------------
# F3 & O4: Cypher write-clause guard & XML entity-expansion guard
# ---------------------------------------------------------------------------

class TestCypherAndXMLGuards:
    def test_cypher_pattern_blocks_writes(self):
        kg_dir = os.path.join(PROJECT_ROOT, "services", "kg")
        with open(os.path.join(kg_dir, "app", "router.py"), encoding="utf-8") as f:
            src = f.read()
        m = re.search(r'_FORBIDDEN_CYPHER_PATTERN\s*=\s*\(\s*r"([^"]+)"', src, re.DOTALL)
        assert m is not None
        pattern = m.group(1)
        assert re.search(pattern, "MATCH (n) DETACH DELETE n", re.IGNORECASE)
        assert re.search(pattern, "CREATE (n:Patient {id: '1'})", re.IGNORECASE)
        assert not re.search(pattern, "MATCH (p:Patient {tenant_id: $tenant_id}) RETURN p", re.IGNORECASE)

    def test_xml_doctype_rejected(self):
        _use_service("fhir")
        from app.document_parser import ET

        malicious_xml = '<?xml version="1.0"?><!DOCTYPE foo [<!ENTITY xxe SYSTEM "file:///etc/passwd">]><ClinicalDocument>&xxe;</ClinicalDocument>'
        with pytest.raises(Exception):
            ET.fromstring(malicious_xml)


class TestAuditAndConsentRegressions:
    @pytest.mark.asyncio
    async def test_emit_audit_event_accepts_uuid_and_str(self, monkeypatch):
        from shared.ccip_shared import audit_client

        published = []

        class FakePublisher:
            def __init__(self, redis):
                self.redis = redis

            async def publish(self, stream, event):
                published.append((stream, event))

        class FakeRedis:
            async def aclose(self):
                return None

        monkeypatch.setattr(audit_client.aioredis, "from_url", lambda *a, **kw: FakeRedis())
        monkeypatch.setattr(audit_client, "EventPublisher", FakePublisher)

        ok = await audit_client.emit_audit_event(
            service_name="fhir-service",
            action="READ",
            resource_type="FHIRResource",
            tenant_id=uuid.uuid4(),
            user_id=uuid.uuid4(),
            patient_id=uuid.uuid4(),
        )
        assert ok is True
        assert len(published) == 1
        assert isinstance(published[0][1].tenant_id, str)
        assert isinstance(published[0][1].user_id, str)

    @pytest.mark.asyncio
    async def test_authorize_patient_access_denies_unconsented_physician(self):
        from fastapi import HTTPException
        from shared.ccip_shared.auth import authorize_patient_access
        from shared.ccip_shared.schemas import UserContext, UserRole

        doc = UserContext(user_id=uuid.uuid4(), tenant_id=uuid.uuid4(), role=UserRole.PHYSICIAN)
        mock_res = MagicMock()
        mock_res.first.return_value = None
        mock_db = MagicMock()
        mock_db.execute = AsyncMock(return_value=mock_res)

        with pytest.raises(HTTPException) as exc:
            await authorize_patient_access(mock_db, doc, uuid.uuid4())
        assert exc.value.status_code == 403
