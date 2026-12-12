"""
GraphRAG Service — Cross-Service Retrievers

Fetches patient knowledge graph, vector semantics, and clinical data quality flags.
"""

from typing import Any, Dict, List, Optional
from uuid import UUID
import httpx

from app.config import settings
from shared.ccip_shared.logging import get_logger

logger = get_logger(__name__)


def _build_auth_headers(
    auth_token: str = "",
    identity_headers: Optional[Dict[str, str]] = None,
) -> Dict[str, str]:
    headers: Dict[str, str] = {}
    if identity_headers:
        headers.update({k: v for k, v in identity_headers.items() if v is not None})
    if auth_token:
        headers["Authorization"] = f"Bearer {auth_token}"
    return headers


class GraphRetriever:
    """Retrieves patient knowledge graph nodes, timelines, and relationships from kg-service."""

    def __init__(self, http_client: httpx.AsyncClient):
        self.http = http_client
        self.base_url = settings.KG_SERVICE_URL

    async def get_patient_subgraph(
        self,
        patient_id: UUID,
        auth_token: str = "",
        max_depth: int = 2,
        identity_headers: Optional[Dict[str, str]] = None,
        errors: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        url = f"{self.base_url}/api/v1/kg/patients/{patient_id}/graph"
        headers = _build_auth_headers(auth_token, identity_headers)
        params = {"max_depth": max_depth}
        try:
            resp = await self.http.get(url, headers=headers, params=params)
            resp.raise_for_status()
            return resp.json()
        except Exception as e:
            msg = f"kg_subgraph: {e}"
            logger.warning(f"Failed to retrieve graph for patient {patient_id}: {e}")
            if errors is not None:
                errors.append(msg)
            return {"nodes": [], "relationships": [], "node_count": 0, "relationship_count": 0}

    async def get_condition_timeline(
        self,
        patient_id: UUID,
        auth_token: str = "",
        identity_headers: Optional[Dict[str, str]] = None,
        errors: Optional[List[str]] = None,
    ) -> List[Dict[str, Any]]:
        url = f"{self.base_url}/api/v1/kg/patients/{patient_id}/conditions/timeline"
        headers = _build_auth_headers(auth_token, identity_headers)
        try:
            resp = await self.http.get(url, headers=headers)
            resp.raise_for_status()
            return resp.json()
        except Exception as e:
            msg = f"kg_condition_timeline: {e}"
            logger.warning(f"Failed to retrieve condition timeline: {e}")
            if errors is not None:
                errors.append(msg)
            return []

    async def get_medication_history(
        self,
        patient_id: UUID,
        auth_token: str = "",
        identity_headers: Optional[Dict[str, str]] = None,
        errors: Optional[List[str]] = None,
    ) -> List[Dict[str, Any]]:
        url = f"{self.base_url}/api/v1/kg/patients/{patient_id}/medications/history"
        headers = _build_auth_headers(auth_token, identity_headers)
        try:
            resp = await self.http.get(url, headers=headers)
            resp.raise_for_status()
            return resp.json()
        except Exception as e:
            msg = f"kg_medication_history: {e}"
            logger.warning(f"Failed to retrieve medication history: {e}")
            if errors is not None:
                errors.append(msg)
            return []


class VectorRetriever:
    """Retrieves semantic chunks and embeddings from vector-service."""

    def __init__(self, http_client: httpx.AsyncClient):
        self.http = http_client
        self.base_url = settings.VECTOR_SERVICE_URL

    async def search_patient_vectors(
        self,
        query: str,
        patient_id: UUID,
        auth_token: str = "",
        top_k: int = 8,
        score_threshold: float = 0.55,
        entity_type: Optional[str] = None,
        identity_headers: Optional[Dict[str, str]] = None,
        errors: Optional[List[str]] = None,
    ) -> List[Dict[str, Any]]:
        url = f"{self.base_url}/api/v1/vector/search/semantic"
        headers = _build_auth_headers(auth_token, identity_headers)
        payload = {
            "query": query,
            "patient_id": str(patient_id),
            "top_k": top_k,
            "score_threshold": score_threshold,
            "entity_type": entity_type,
        }
        try:
            resp = await self.http.post(url, headers=headers, json=payload)
            resp.raise_for_status()
            data = resp.json()
            return data.get("results", [])
        except Exception as e:
            msg = f"vector_search: {e}"
            logger.warning(f"Failed vector search for patient {patient_id}: {e}")
            if errors is not None:
                errors.append(msg)
            return []


class ClinicalDataQualityRetriever:
    """Retrieves duplicates, conflicts, and missing data alerts from clinical-service."""

    def __init__(self, http_client: httpx.AsyncClient):
        self.http = http_client
        self.base_url = settings.CLINICAL_SERVICE_URL

    async def get_data_quality_context(
        self,
        patient_id: UUID,
        auth_token: str = "",
        identity_headers: Optional[Dict[str, str]] = None,
        errors: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        headers = _build_auth_headers(auth_token, identity_headers)
        result = {"conflicts": [], "missing_data": []}

        # Conflicts
        try:
            resp = await self.http.get(
                f"{self.base_url}/api/v1/clinical/conflicts",
                headers=headers,
                params={"patient_id": str(patient_id), "status": "detected"},
            )
            resp.raise_for_status()
            payload = resp.json().get("data") or {}
            result["conflicts"] = payload.get("conflicts", []) if isinstance(payload, dict) else payload
        except Exception as e:
            msg = f"clinical_conflicts: {e}"
            logger.warning(f"Could not fetch conflicts: {e}")
            if errors is not None:
                errors.append(msg)

        # Missing data alerts
        try:
            resp = await self.http.get(
                f"{self.base_url}/api/v1/clinical/missing-data",
                headers=headers,
                params={"patient_id": str(patient_id), "status": "active"},
            )
            resp.raise_for_status()
            payload = resp.json().get("data") or {}
            result["missing_data"] = payload.get("alerts", []) if isinstance(payload, dict) else payload
        except Exception as e:
            msg = f"clinical_missing_data: {e}"
            logger.warning(f"Could not fetch missing data: {e}")
            if errors is not None:
                errors.append(msg)

        return result

