"""
Unified Clinical Terminology Client (BHTS FHIR R4 + C-DAC CLNtk v3.0)
=====================================================================
Provides a shared, Redis-cached async terminology integration layer across CCIP
microservices supporting:
- Bharat Health Terminology Service (BHTS) FHIR R4 API ($lookup, $validate-code,
  $translate, $subsumes, ValueSet/$expand)
- C-DAC LOINC Toolkit (CLNtk) v3.0 local server for high-volume LOINC / CLCI search
- Smart routing (LOINC/CLCI -> CLNtk primary with automatic BHTS fallback;
  SNOMED CT, ICD-10, CDCI, $translate, $subsumes -> BHTS)
- Bounded exponential-backoff retries on HTTP 429 / 5xx and explicit unavailable
  fallbacks (never fabricates codes or crashes ingestion)
- Strict PHI/PII guardrail ensuring only short clinical terms or standard codes
  leave the platform.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
from typing import Any, Literal
from urllib.parse import quote

import httpx
import redis.asyncio as aioredis
from pydantic import BaseModel, Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from ccip_shared.llm_policy import _AADHAAR_RE, _ABHA_RE, _EMAIL_RE, _PHONE_RE
from ccip_shared.logging import get_logger

logger = get_logger(__name__)

# Canonical FHIR CodeSystem URIs
SNOMED_CT_SYSTEM = "http://snomed.info/sct"
ICD10_SYSTEM = "http://hl7.org/fhir/sid/icd-10"
LOINC_SYSTEM = "http://loinc.org"
CLCI_SYSTEM = "https://nrces.in/ndhm/fhir/r4/CodeSystem/clci"
CDCI_SYSTEM = "https://nrces.in/ndhm/fhir/r4/CodeSystem/ndhm-drug-codes"

# Default ValueSet URIs for BHTS $expand when searching by category / system
DEFAULT_VALUESETS: dict[str, str] = {
    "loinc": "http://loinc.org/vs",
    "clci": "https://nrces.in/ndhm/fhir/r4/ValueSet/clci",
    "lab": "http://loinc.org/vs",
    "snomed": "http://snomed.info/sct?fhir_vs",
    "icd10": "http://hl7.org/fhir/ValueSet/icd-10",
    "condition": "http://snomed.info/sct?fhir_vs=isa/404684003",
    "diagnosis": "http://snomed.info/sct?fhir_vs=isa/404684003",
    "cdci": "https://nrces.in/ndhm/fhir/r4/ValueSet/ndhm-drug-codes",
    "medication": "https://nrces.in/ndhm/fhir/r4/ValueSet/ndhm-drug-codes",
}

_SYSTEM_ALIASES: dict[str, str] = {
    "snomed": SNOMED_CT_SYSTEM,
    "snomed-ct": SNOMED_CT_SYSTEM,
    "snomed_ct": SNOMED_CT_SYSTEM,
    "http://snomed.info/sct": SNOMED_CT_SYSTEM,
    "icd10": ICD10_SYSTEM,
    "icd-10": ICD10_SYSTEM,
    "icd_10": ICD10_SYSTEM,
    "http://hl7.org/fhir/sid/icd-10": ICD10_SYSTEM,
    "loinc": LOINC_SYSTEM,
    "http://loinc.org": LOINC_SYSTEM,
    "clci": CLCI_SYSTEM,
    CLCI_SYSTEM: CLCI_SYSTEM,
    "cdci": CDCI_SYSTEM,
    CDCI_SYSTEM: CDCI_SYSTEM,
}

_LAB_SYSTEM_ALIASES = frozenset({"loinc", "clci", "lab", LOINC_SYSTEM, CLCI_SYSTEM})

# Additional PHI / clinical-note markers beyond llm_policy regexes
_ABHA_ADDRESS_RE = re.compile(r"\S+@(?:abdm|ndhm|sbx)\b", re.IGNORECASE)
_PHI_LABEL_RE = re.compile(
    r"\b(?:patient(?:\s*name)?|mrn|uhid|abha(?:\s*(?:id|no|number|address))?|aadhaar|dob|date\s*of\s*birth)\s*[:=]",
    re.IGNORECASE,
)
_SENTENCE_SPLIT_RE = re.compile(r"[.!?]\s+[A-Z]")

MAX_TERMINOLOGY_INPUT_LENGTH = 120

TerminologyStatus = Literal["ok", "not_found", "unavailable", "disabled", "blocked"]


class TerminologyPHIError(ValueError):
    """Raised when input fails the PHI/PII terminology guardrail."""


class TerminologySettings(BaseSettings):
    """Configuration for unified BHTS + CLNtk terminology resolution."""

    ENABLE_BHTS: bool = True
    BHTS_BASE_URL: str = "https://www.nrces.in/bhts/api/v1/ts/fhir"
    BHTS_API_KEY: str = ""

    ENABLE_CLNTK: bool = False
    CLNTK_BASE_URL: str = "http://localhost:8090"
    CLNTK_SEARCH_PATH: str = "/api/v1/search"

    TERMINOLOGY_TIMEOUT_SECONDS: float = 5.0
    TERMINOLOGY_CACHE_TTL_SECONDS: int = 86400
    TERMINOLOGY_MAX_RETRIES: int = 2
    TERMINOLOGY_RETRY_BASE_SECONDS: float = 0.2
    TERMINOLOGY_VALIDATE_ON_INGEST: bool = False

    REDIS_URL: str = ""
    REDIS_HOST: str = "localhost"
    REDIS_PORT: int = 6379
    REDIS_DB: int = 0
    REDIS_PASSWORD: str = ""

    model_config = SettingsConfigDict(
        env_file=".env",
        case_sensitive=True,
        extra="ignore",
    )

    @property
    def effective_redis_url(self) -> str:
        """Build Redis connection URL from REDIS_URL or discrete settings."""
        if self.REDIS_URL:
            return self.REDIS_URL
        if self.REDIS_PASSWORD:
            pw = quote(self.REDIS_PASSWORD, safe="")
            return f"redis://:{pw}@{self.REDIS_HOST}:{self.REDIS_PORT}/{self.REDIS_DB}"
        return f"redis://{self.REDIS_HOST}:{self.REDIS_PORT}/{self.REDIS_DB}"


# ─── Typed Pydantic v2 Models ─────────────────────────────────────────────────


class TerminologyCoding(BaseModel):
    """Standardized FHIR-style coding pair."""

    system: str
    code: str
    display: str | None = None
    version: str | None = None


class LookupResult(BaseModel):
    """Result from FHIR CodeSystem/$lookup."""

    status: TerminologyStatus
    provider: str | None = None
    system: str
    code: str
    display: str | None = None
    designation: list[dict[str, Any]] = Field(default_factory=list)
    properties: dict[str, Any] = Field(default_factory=dict)
    cached: bool = False
    error: str | None = None


class ValidateCodeResult(BaseModel):
    """Result from FHIR CodeSystem/$validate-code."""

    status: TerminologyStatus
    provider: str | None = None
    valid: bool | None = None
    system: str
    code: str
    display: str | None = None
    message: str | None = None
    cached: bool = False
    error: str | None = None


class TranslateMatch(BaseModel):
    """Single cross-system ConceptMap/$translate mapping match."""

    equivalence: str | None = None
    concept: TerminologyCoding


class TranslateResult(BaseModel):
    """Result from FHIR ConceptMap/$translate (e.g., SNOMED CT <-> ICD-10)."""

    status: TerminologyStatus
    provider: str | None = None
    match_found: bool = False
    source_system: str
    source_code: str
    target_system: str
    matches: list[TranslateMatch] = Field(default_factory=list)
    message: str | None = None
    cached: bool = False
    error: str | None = None


class SubsumesResult(BaseModel):
    """Result from FHIR CodeSystem/$subsumes hierarchy check."""

    status: TerminologyStatus
    provider: str | None = None
    outcome: Literal["equivalent", "subsumes", "subsumed-by", "not-subsumed"] | None = None
    system: str
    code_a: str
    code_b: str
    cached: bool = False
    error: str | None = None


class TerminologyConcept(BaseModel):
    """Normalized clinical or lab concept candidate."""

    system: str
    code: str
    display: str
    score: float | None = None
    properties: dict[str, Any] = Field(default_factory=dict)


class NormalizeResult(BaseModel):
    """Result from normalizing a clinical/lab/medication term."""

    status: TerminologyStatus
    provider: str | None = None
    query: str
    category: str
    normalized: bool = False
    best_match: TerminologyConcept | None = None
    matches: list[TerminologyConcept] = Field(default_factory=list)
    cached: bool = False
    error: str | None = None


# ─── Helpers & Guardrails ─────────────────────────────────────────────────────


def resolve_system_uri(system: str) -> str:
    """Resolve short terminology system aliases (e.g. 'snomed', 'loinc') to canonical URIs."""
    cleaned = system.strip()
    return _SYSTEM_ALIASES.get(cleaned.lower(), cleaned)


def is_lab_system(system_or_category: str) -> bool:
    """Return True if the system or category corresponds to LOINC or CLCI lab codes."""
    return system_or_category.strip().lower() in _LAB_SYSTEM_ALIASES


def assert_phi_free_terminology_input(
    value: str,
    *,
    field_name: str = "term",
    max_length: int = MAX_TERMINOLOGY_INPUT_LENGTH,
) -> str:
    """
    Enforce the strict PHI/PII guardrail before any outbound terminology call.

    Only standardized code strings or short clinical/lab term strings may be sent
    to external BHTS or local CLNtk endpoints. Raises TerminologyPHIError if the
    input looks like PHI/PII or a multi-sentence clinical note.
    """
    if not isinstance(value, str):
        raise TerminologyPHIError(f"Terminology {field_name} must be a string")

    cleaned = value.strip()
    if not cleaned:
        raise TerminologyPHIError(f"Terminology {field_name} must not be empty")

    if len(cleaned) > max_length or "\n" in cleaned or "\r" in cleaned:
        raise TerminologyPHIError(
            f"Terminology {field_name} exceeds allowed short-term bounds (max {max_length} chars, single line)"
        )

    if _SENTENCE_SPLIT_RE.search(cleaned):
        raise TerminologyPHIError(
            f"Terminology {field_name} appears to contain a clinical note sentence"
        )

    if (
        _ABHA_RE.search(cleaned)
        or _ABHA_ADDRESS_RE.search(cleaned)
        or _AADHAAR_RE.search(cleaned)
        or _EMAIL_RE.search(cleaned)
        or _PHONE_RE.search(cleaned)
        or _PHI_LABEL_RE.search(cleaned)
    ):
        raise TerminologyPHIError(
            f"Terminology {field_name} blocked by PHI/PII guardrail"
        )

    return cleaned


def _parse_fhir_parameters(payload: dict[str, Any]) -> dict[str, Any]:
    """Flatten a FHIR R4 Parameters resource into a dict keyed by parameter name."""
    if payload.get("resourceType") != "Parameters":
        return payload

    parsed: dict[str, Any] = {}
    for param in payload.get("parameter", []):
        name = param.get("name")
        if not name:
            continue

        if "part" in param and isinstance(param["part"], list):
            part_value = _parts_to_dict(param["part"])
            _append_param(parsed, name, part_value)
            continue

        value = _extract_fhir_param_value(param)
        _append_param(parsed, name, value)
    return parsed


def _parts_to_dict(parts: list[dict[str, Any]]) -> dict[str, Any]:
    """Convert FHIR Parameter.part list to a dictionary."""
    result: dict[str, Any] = {}
    for part in parts:
        name = part.get("name")
        if not name:
            continue
        if "part" in part:
            _append_param(result, name, _parts_to_dict(part["part"]))
        else:
            _append_param(result, name, _extract_fhir_param_value(part))
    return result


def _extract_fhir_param_value(param: dict[str, Any]) -> Any:
    """Extract typed value[x] from a FHIR Parameter object."""
    for key, val in param.items():
        if key.startswith("value"):
            return val
    return None


def _append_param(container: dict[str, Any], name: str, value: Any) -> None:
    """Store single or repeated FHIR parameter values under name."""
    if name in container:
        existing = container[name]
        if isinstance(existing, list):
            existing.append(value)
        else:
            container[name] = [existing, value]
    else:
        container[name] = value


async def _request_with_retry(
    client: httpx.AsyncClient,
    method: str,
    url: str,
    *,
    params: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
    timeout: float = 5.0,
    max_retries: int = 2,
    retry_base_seconds: float = 0.2,
) -> httpx.Response:
    """Execute an HTTP request with bounded exponential-backoff retries on 429 and 5xx."""
    last_exc: Exception | None = None
    attempts = max(0, max_retries) + 1

    for attempt in range(attempts):
        try:
            response = await client.request(
                method,
                url,
                params=params,
                headers=headers,
                timeout=timeout,
            )
            if response.status_code == 429 or 500 <= response.status_code < 600:
                if attempt < attempts - 1:
                    retry_after = response.headers.get("Retry-After")
                    delay = retry_base_seconds * (2**attempt)
                    if retry_after:
                        try:
                            delay = max(0.0, min(float(retry_after), 2.0))
                        except ValueError:
                            pass
                    await asyncio.sleep(delay)
                    continue
            return response
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            last_exc = exc
            if attempt < attempts - 1:
                await asyncio.sleep(retry_base_seconds * (2**attempt))
                continue
            raise

    assert last_exc is not None  # pragma: no cover
    raise last_exc


# ─── Provider Clients ─────────────────────────────────────────────────────────


class BHTSClient:
    """Async FHIR R4 terminology client for NRCeS Bharat Health Terminology Service."""

    def __init__(
        self,
        base_url: str = "https://www.nrces.in/bhts/api/v1/ts/fhir",
        *,
        api_key: str = "",
        timeout_seconds: float = 5.0,
        max_retries: int = 2,
        retry_base_seconds: float = 0.2,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.timeout_seconds = timeout_seconds
        self.max_retries = max_retries
        self.retry_base_seconds = retry_base_seconds
        self._owns_client = http_client is None
        self._http_client = http_client or httpx.AsyncClient(timeout=timeout_seconds)

    async def close(self) -> None:
        """Close the owned HTTP client."""
        if self._owns_client:
            await self._http_client.aclose()

    def _headers(self) -> dict[str, str]:
        headers = {"Accept": "application/fhir+json, application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        return headers

    async def _get(self, path: str, params: dict[str, Any]) -> httpx.Response:
        return await _request_with_retry(
            self._http_client,
            "GET",
            f"{self.base_url}/{path.lstrip('/')}",
            params=params,
            headers=self._headers(),
            timeout=self.timeout_seconds,
            max_retries=self.max_retries,
            retry_base_seconds=self.retry_base_seconds,
        )

    async def lookup(self, system: str, code: str) -> LookupResult:
        """Call BHTS CodeSystem/$lookup for a standardized system and code."""
        safe_system = assert_phi_free_terminology_input(
            resolve_system_uri(system), field_name="system"
        )
        safe_code = assert_phi_free_terminology_input(code, field_name="code")

        try:
            resp = await self._get(
                "CodeSystem/$lookup",
                {"system": safe_system, "code": safe_code},
            )
            if resp.status_code == 404:
                return LookupResult(
                    status="not_found",
                    provider="bhts",
                    system=safe_system,
                    code=safe_code,
                    error="Code not found in BHTS",
                )
            resp.raise_for_status()
            parsed = _parse_fhir_parameters(resp.json())
            designations = parsed.get("designation", [])
            if isinstance(designations, dict):
                designations = [designations]

            properties: dict[str, Any] = {}
            raw_props = parsed.get("property", [])
            if isinstance(raw_props, dict):
                raw_props = [raw_props]
            for prop in raw_props:
                if isinstance(prop, dict) and "code" in prop:
                    properties[str(prop["code"])] = prop.get("value")

            return LookupResult(
                status="ok",
                provider="bhts",
                system=safe_system,
                code=safe_code,
                display=parsed.get("display"),
                designation=designations,
                properties=properties,
            )
        except (httpx.HTTPError, ValueError) as exc:
            logger.warning("bhts_lookup_unavailable", system=safe_system, error=str(exc))
            return LookupResult(
                status="unavailable",
                provider="bhts",
                system=safe_system,
                code=safe_code,
                error=str(exc),
            )

    async def validate_code(
        self,
        system: str,
        code: str,
        display: str | None = None,
    ) -> ValidateCodeResult:
        """Call BHTS CodeSystem/$validate-code for a code in a system."""
        safe_system = assert_phi_free_terminology_input(
            resolve_system_uri(system), field_name="system"
        )
        safe_code = assert_phi_free_terminology_input(code, field_name="code")
        params: dict[str, Any] = {"url": safe_system, "code": safe_code}
        if display:
            params["display"] = assert_phi_free_terminology_input(
                display, field_name="display"
            )

        try:
            resp = await self._get("CodeSystem/$validate-code", params)
            if resp.status_code == 404:
                return ValidateCodeResult(
                    status="not_found",
                    provider="bhts",
                    valid=False,
                    system=safe_system,
                    code=safe_code,
                    message="CodeSystem or code not found in BHTS",
                )
            resp.raise_for_status()
            parsed = _parse_fhir_parameters(resp.json())
            valid = parsed.get("result")
            return ValidateCodeResult(
                status="ok",
                provider="bhts",
                valid=bool(valid) if valid is not None else None,
                system=safe_system,
                code=safe_code,
                display=parsed.get("display"),
                message=parsed.get("message"),
            )
        except (httpx.HTTPError, ValueError) as exc:
            logger.warning("bhts_validate_unavailable", system=safe_system, error=str(exc))
            return ValidateCodeResult(
                status="unavailable",
                provider="bhts",
                valid=None,
                system=safe_system,
                code=safe_code,
                error=str(exc),
            )

    async def translate(
        self,
        source_system: str,
        code: str,
        target_system: str,
        *,
        concept_map_url: str | None = None,
    ) -> TranslateResult:
        """Call BHTS ConceptMap/$translate (e.g. SNOMED CT <-> ICD-10)."""
        safe_src = assert_phi_free_terminology_input(
            resolve_system_uri(source_system), field_name="source_system"
        )
        safe_code = assert_phi_free_terminology_input(code, field_name="code")
        safe_target = assert_phi_free_terminology_input(
            resolve_system_uri(target_system), field_name="target_system"
        )
        params: dict[str, Any] = {
            "system": safe_src,
            "code": safe_code,
            "targetsystem": safe_target,
        }
        if concept_map_url:
            params["url"] = assert_phi_free_terminology_input(
                concept_map_url, field_name="concept_map_url"
            )

        try:
            resp = await self._get("ConceptMap/$translate", params)
            if resp.status_code == 404:
                return TranslateResult(
                    status="not_found",
                    provider="bhts",
                    match_found=False,
                    source_system=safe_src,
                    source_code=safe_code,
                    target_system=safe_target,
                    message="No ConceptMap translation found in BHTS",
                )
            resp.raise_for_status()
            parsed = _parse_fhir_parameters(resp.json())
            raw_matches = parsed.get("match", [])
            if isinstance(raw_matches, dict):
                raw_matches = [raw_matches]

            matches: list[TranslateMatch] = []
            for item in raw_matches:
                if not isinstance(item, dict):
                    continue
                concept = item.get("concept")
                if isinstance(concept, dict) and concept.get("code"):
                    matches.append(
                        TranslateMatch(
                            equivalence=item.get("equivalence"),
                            concept=TerminologyCoding(
                                system=concept.get("system", safe_target),
                                code=str(concept["code"]),
                                display=concept.get("display"),
                            ),
                        )
                    )

            match_found = bool(parsed.get("result", bool(matches)))
            return TranslateResult(
                status="ok" if match_found else "not_found",
                provider="bhts",
                match_found=match_found,
                source_system=safe_src,
                source_code=safe_code,
                target_system=safe_target,
                matches=matches,
                message=parsed.get("message"),
            )
        except (httpx.HTTPError, ValueError) as exc:
            logger.warning("bhts_translate_unavailable", error=str(exc))
            return TranslateResult(
                status="unavailable",
                provider="bhts",
                match_found=False,
                source_system=safe_src,
                source_code=safe_code,
                target_system=safe_target,
                error=str(exc),
            )

    async def subsumes(
        self,
        system: str,
        code_a: str,
        code_b: str,
    ) -> SubsumesResult:
        """Call BHTS CodeSystem/$subsumes to test hierarchy subsumption (codeA vs codeB)."""
        safe_system = assert_phi_free_terminology_input(
            resolve_system_uri(system), field_name="system"
        )
        safe_a = assert_phi_free_terminology_input(code_a, field_name="code_a")
        safe_b = assert_phi_free_terminology_input(code_b, field_name="code_b")

        try:
            resp = await self._get(
                "CodeSystem/$subsumes",
                {"system": safe_system, "codeA": safe_a, "codeB": safe_b},
            )
            if resp.status_code == 404:
                return SubsumesResult(
                    status="not_found",
                    provider="bhts",
                    system=safe_system,
                    code_a=safe_a,
                    code_b=safe_b,
                    error="Code not found for subsumption check",
                )
            resp.raise_for_status()
            parsed = _parse_fhir_parameters(resp.json())
            outcome = parsed.get("outcome")
            return SubsumesResult(
                status="ok" if outcome else "not_found",
                provider="bhts",
                outcome=outcome,
                system=safe_system,
                code_a=safe_a,
                code_b=safe_b,
            )
        except (httpx.HTTPError, ValueError) as exc:
            logger.warning("bhts_subsumes_unavailable", error=str(exc))
            return SubsumesResult(
                status="unavailable",
                provider="bhts",
                system=safe_system,
                code_a=safe_a,
                code_b=safe_b,
                error=str(exc),
            )

    async def search_concepts(
        self,
        term: str,
        *,
        category: str = "snomed",
        valueset_url: str | None = None,
        limit: int = 5,
    ) -> NormalizeResult:
        """Search/normalize clinical concepts via BHTS ValueSet/$expand."""
        safe_term = assert_phi_free_terminology_input(term, field_name="term")
        vs_url = valueset_url or DEFAULT_VALUESETS.get(
            category.lower(), DEFAULT_VALUESETS["snomed"]
        )

        try:
            resp = await self._get(
                "ValueSet/$expand",
                {"url": vs_url, "filter": safe_term, "count": limit},
            )
            if resp.status_code == 404:
                return NormalizeResult(
                    status="not_found",
                    provider="bhts",
                    query=safe_term,
                    category=category,
                    normalized=False,
                )
            resp.raise_for_status()
            data = resp.json()
            contains = (data.get("expansion") or {}).get("contains") or []
            matches: list[TerminologyConcept] = []
            for item in contains[:limit]:
                code = item.get("code")
                if not code:
                    continue
                matches.append(
                    TerminologyConcept(
                        system=item.get("system") or resolve_system_uri(category),
                        code=str(code),
                        display=str(item.get("display") or code),
                    )
                )

            if not matches:
                return NormalizeResult(
                    status="not_found",
                    provider="bhts",
                    query=safe_term,
                    category=category,
                    normalized=False,
                )

            return NormalizeResult(
                status="ok",
                provider="bhts",
                query=safe_term,
                category=category,
                normalized=True,
                best_match=matches[0],
                matches=matches,
            )
        except (httpx.HTTPError, ValueError) as exc:
            logger.warning("bhts_expand_unavailable", category=category, error=str(exc))
            return NormalizeResult(
                status="unavailable",
                provider="bhts",
                query=safe_term,
                category=category,
                normalized=False,
                error=str(exc),
            )


class CLNtkClient:
    """Async client for local C-DAC LOINC Toolkit (CLNtk) v3.0 LOINC/CLCI search."""

    def __init__(
        self,
        base_url: str = "http://localhost:8090",
        *,
        search_path: str = "/api/v1/search",
        timeout_seconds: float = 5.0,
        max_retries: int = 2,
        retry_base_seconds: float = 0.2,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.search_path = "/" + search_path.lstrip("/")
        self.timeout_seconds = timeout_seconds
        self.max_retries = max_retries
        self.retry_base_seconds = retry_base_seconds
        self._owns_client = http_client is None
        self._http_client = http_client or httpx.AsyncClient(timeout=timeout_seconds)

    async def close(self) -> None:
        """Close the owned HTTP client."""
        if self._owns_client:
            await self._http_client.aclose()

    async def search_lab(
        self,
        term: str,
        *,
        system: str = "loinc",
        limit: int = 5,
    ) -> NormalizeResult:
        """Query local CLNtk v3.0 to normalize a lab test name into LOINC / CLCI codes."""
        safe_term = assert_phi_free_terminology_input(term, field_name="term")
        canonical_system = resolve_system_uri(system)

        try:
            resp = await _request_with_retry(
                self._http_client,
                "GET",
                f"{self.base_url}{self.search_path}",
                params={"q": safe_term, "system": system.lower(), "limit": limit},
                headers={"Accept": "application/json"},
                timeout=self.timeout_seconds,
                max_retries=self.max_retries,
                retry_base_seconds=self.retry_base_seconds,
            )
            if resp.status_code == 404:
                return NormalizeResult(
                    status="not_found",
                    provider="clntk",
                    query=safe_term,
                    category=system,
                    normalized=False,
                )
            resp.raise_for_status()
            payload = resp.json()
            matches = _parse_clntk_matches(payload, default_system=canonical_system, limit=limit)
            if not matches:
                return NormalizeResult(
                    status="not_found",
                    provider="clntk",
                    query=safe_term,
                    category=system,
                    normalized=False,
                )

            return NormalizeResult(
                status="ok",
                provider="clntk",
                query=safe_term,
                category=system,
                normalized=True,
                best_match=matches[0],
                matches=matches,
            )
        except (httpx.HTTPError, ValueError) as exc:
            logger.warning("clntk_search_unavailable", error=str(exc))
            return NormalizeResult(
                status="unavailable",
                provider="clntk",
                query=safe_term,
                category=system,
                normalized=False,
                error=str(exc),
            )


def _parse_clntk_matches(
    payload: Any,
    *,
    default_system: str,
    limit: int,
) -> list[TerminologyConcept]:
    """Normalize CLNtk v3.0 JSON payloads into TerminologyConcept items."""
    raw_items: list[Any]
    if isinstance(payload, list):
        raw_items = payload
    elif isinstance(payload, dict):
        if "expansion" in payload and isinstance(payload["expansion"], dict):
            raw_items = payload["expansion"].get("contains", []) or []
        else:
            raw_items = (
                payload.get("results")
                or payload.get("items")
                or payload.get("data")
                or payload.get("matches")
                or []
            )
    else:
        raw_items = []

    concepts: list[TerminologyConcept] = []
    for item in raw_items[:limit]:
        if not isinstance(item, dict):
            continue
        code = (
            item.get("code")
            or item.get("loinc_num")
            or item.get("loinc_code")
            or item.get("clci_code")
        )
        if not code:
            continue
        display = (
            item.get("display")
            or item.get("long_common_name")
            or item.get("component")
            or item.get("name")
            or str(code)
        )
        raw_system = item.get("system") or (
            CLCI_SYSTEM if item.get("clci_code") and not item.get("loinc_num") else default_system
        )
        props = {
            k: v
            for k, v in item.items()
            if k not in {"code", "loinc_num", "loinc_code", "clci_code", "display", "long_common_name", "name", "system", "score"}
            and v is not None
        }
        score_val = item.get("score")
        concepts.append(
            TerminologyConcept(
                system=resolve_system_uri(str(raw_system)),
                code=str(code),
                display=str(display),
                score=float(score_val) if score_val is not None else None,
                properties=props,
            )
        )
    return concepts


# ─── Unified Router & Redis-Cached Facade ─────────────────────────────────────


class UnifiedTerminologyClient:
    """
    Unified, Redis-cached clinical terminology client with smart routing & fallback.

    Routing policy:
    - LOINC / CLCI normalization & search: CLNtk v3.0 primary when ENABLE_CLNTK=True;
      automatically falls back to BHTS ValueSet/$expand when CLNtk is disabled,
      unreachable, or returns no match.
    - SNOMED CT, ICD-10, CDCI, $lookup, $validate-code, $translate, $subsumes: BHTS.
    """

    def __init__(
        self,
        settings: TerminologySettings | None = None,
        *,
        bhts_client: BHTSClient | None = None,
        clntk_client: CLNtkClient | None = None,
        redis_client: Any | None = None,
    ) -> None:
        self.settings = settings or TerminologySettings()
        self.bhts = bhts_client or BHTSClient(
            base_url=self.settings.BHTS_BASE_URL,
            api_key=self.settings.BHTS_API_KEY,
            timeout_seconds=self.settings.TERMINOLOGY_TIMEOUT_SECONDS,
            max_retries=self.settings.TERMINOLOGY_MAX_RETRIES,
            retry_base_seconds=self.settings.TERMINOLOGY_RETRY_BASE_SECONDS,
        )
        self.clntk = clntk_client or CLNtkClient(
            base_url=self.settings.CLNTK_BASE_URL,
            search_path=self.settings.CLNTK_SEARCH_PATH,
            timeout_seconds=self.settings.TERMINOLOGY_TIMEOUT_SECONDS,
            max_retries=self.settings.TERMINOLOGY_MAX_RETRIES,
            retry_base_seconds=self.settings.TERMINOLOGY_RETRY_BASE_SECONDS,
        )
        self._owns_redis = redis_client is None
        self._redis = redis_client

    async def _get_redis(self) -> Any | None:
        if self._redis is None:
            try:
                self._redis = aioredis.from_url(
                    self.settings.effective_redis_url,
                    decode_responses=True,
                )
            except Exception as exc:
                logger.warning("terminology_redis_init_failed", error=str(exc))
                return None
        return self._redis

    async def close(self) -> None:
        """Close owned HTTP and Redis clients."""
        await self.bhts.close()
        await self.clntk.close()
        if self._owns_redis and self._redis is not None:
            aclose = getattr(self._redis, "aclose", None) or getattr(self._redis, "close", None)
            if aclose:
                res = aclose()
                if asyncio.iscoroutine(res):
                    await res

    @staticmethod
    def build_cache_key(operation: str, payload: dict[str, Any]) -> str:
        """Build a deterministic SHA-256 Redis key for a terminology operation."""
        canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
        digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
        return f"ccip:terminology:{operation}:{digest}"

    async def _cache_get(self, key: str, model_cls: type[BaseModel]) -> Any | None:
        redis_conn = await self._get_redis()
        if redis_conn is None:
            return None
        try:
            raw = await redis_conn.get(key)
            if not raw:
                return None
            if isinstance(raw, bytes):
                raw = raw.decode("utf-8")
            obj = model_cls.model_validate_json(raw)
            if hasattr(obj, "cached"):
                obj = obj.model_copy(update={"cached": True})
            return obj
        except Exception as exc:
            logger.warning("terminology_cache_read_error", error=str(exc))
            return None

    async def _cache_set(self, key: str, result: BaseModel) -> None:
        if getattr(result, "status", None) != "ok":
            return
        ttl = self.settings.TERMINOLOGY_CACHE_TTL_SECONDS
        if ttl <= 0:
            return
        redis_conn = await self._get_redis()
        if redis_conn is None:
            return
        try:
            to_store = result.model_copy(update={"cached": False}) if hasattr(result, "cached") else result
            await redis_conn.set(key, to_store.model_dump_json(), ex=ttl)
        except Exception as exc:
            logger.warning("terminology_cache_write_error", error=str(exc))

    async def lookup(self, system: str, code: str) -> LookupResult:
        """Look up a code via BHTS with PHI check and Redis caching."""
        try:
            safe_system = assert_phi_free_terminology_input(
                resolve_system_uri(system), field_name="system"
            )
            safe_code = assert_phi_free_terminology_input(code, field_name="code")
        except TerminologyPHIError as exc:
            logger.warning("terminology_phi_blocked", operation="lookup")
            return LookupResult(
                status="blocked",
                system=resolve_system_uri(system),
                code="",
                error=str(exc),
            )

        if not self.settings.ENABLE_BHTS:
            return LookupResult(
                status="disabled",
                system=safe_system,
                code=safe_code,
                error="BHTS terminology provider is disabled",
            )

        cache_key = self.build_cache_key("lookup", {"system": safe_system, "code": safe_code})
        cached = await self._cache_get(cache_key, LookupResult)
        if cached is not None:
            return cached

        result = await self.bhts.lookup(safe_system, safe_code)
        await self._cache_set(cache_key, result)
        return result

    async def validate_code(
        self,
        system: str,
        code: str,
        display: str | None = None,
    ) -> ValidateCodeResult:
        """Validate a code via BHTS CodeSystem/$validate-code with Redis caching."""
        try:
            safe_system = assert_phi_free_terminology_input(
                resolve_system_uri(system), field_name="system"
            )
            safe_code = assert_phi_free_terminology_input(code, field_name="code")
            safe_display = (
                assert_phi_free_terminology_input(display, field_name="display")
                if display
                else None
            )
        except TerminologyPHIError as exc:
            logger.warning("terminology_phi_blocked", operation="validate_code")
            return ValidateCodeResult(
                status="blocked",
                valid=None,
                system=resolve_system_uri(system),
                code="",
                error=str(exc),
            )

        if not self.settings.ENABLE_BHTS:
            return ValidateCodeResult(
                status="disabled",
                valid=None,
                system=safe_system,
                code=safe_code,
                error="BHTS terminology provider is disabled",
            )

        cache_key = self.build_cache_key(
            "validate_code",
            {"system": safe_system, "code": safe_code, "display": safe_display},
        )
        cached = await self._cache_get(cache_key, ValidateCodeResult)
        if cached is not None:
            return cached

        result = await self.bhts.validate_code(safe_system, safe_code, safe_display)
        await self._cache_set(cache_key, result)
        return result

    async def translate(
        self,
        source_system: str,
        code: str,
        target_system: str,
        *,
        concept_map_url: str | None = None,
    ) -> TranslateResult:
        """Translate a code across systems (e.g. SNOMED CT <-> ICD-10) via BHTS."""
        try:
            safe_src = assert_phi_free_terminology_input(
                resolve_system_uri(source_system), field_name="source_system"
            )
            safe_code = assert_phi_free_terminology_input(code, field_name="code")
            safe_target = assert_phi_free_terminology_input(
                resolve_system_uri(target_system), field_name="target_system"
            )
            safe_cm = (
                assert_phi_free_terminology_input(concept_map_url, field_name="concept_map_url")
                if concept_map_url
                else None
            )
        except TerminologyPHIError as exc:
            logger.warning("terminology_phi_blocked", operation="translate")
            return TranslateResult(
                status="blocked",
                match_found=False,
                source_system=resolve_system_uri(source_system),
                source_code="",
                target_system=resolve_system_uri(target_system),
                error=str(exc),
            )

        if not self.settings.ENABLE_BHTS:
            return TranslateResult(
                status="disabled",
                match_found=False,
                source_system=safe_src,
                source_code=safe_code,
                target_system=safe_target,
                error="BHTS terminology provider is disabled",
            )

        cache_key = self.build_cache_key(
            "translate",
            {
                "source_system": safe_src,
                "code": safe_code,
                "target_system": safe_target,
                "concept_map_url": safe_cm,
            },
        )
        cached = await self._cache_get(cache_key, TranslateResult)
        if cached is not None:
            return cached

        result = await self.bhts.translate(
            safe_src, safe_code, safe_target, concept_map_url=safe_cm
        )
        await self._cache_set(cache_key, result)
        return result

    async def subsumes(self, system: str, code_a: str, code_b: str) -> SubsumesResult:
        """Check hierarchy subsumption between code_a and code_b via BHTS."""
        try:
            safe_system = assert_phi_free_terminology_input(
                resolve_system_uri(system), field_name="system"
            )
            safe_a = assert_phi_free_terminology_input(code_a, field_name="code_a")
            safe_b = assert_phi_free_terminology_input(code_b, field_name="code_b")
        except TerminologyPHIError as exc:
            logger.warning("terminology_phi_blocked", operation="subsumes")
            return SubsumesResult(
                status="blocked",
                system=resolve_system_uri(system),
                code_a="",
                code_b="",
                error=str(exc),
            )

        if not self.settings.ENABLE_BHTS:
            return SubsumesResult(
                status="disabled",
                system=safe_system,
                code_a=safe_a,
                code_b=safe_b,
                error="BHTS terminology provider is disabled",
            )

        cache_key = self.build_cache_key(
            "subsumes",
            {"system": safe_system, "code_a": safe_a, "code_b": safe_b},
        )
        cached = await self._cache_get(cache_key, SubsumesResult)
        if cached is not None:
            return cached

        result = await self.bhts.subsumes(safe_system, safe_a, safe_b)
        await self._cache_set(cache_key, result)
        return result

    async def normalize_term(
        self,
        term: str,
        *,
        category: str = "snomed",
        valueset_url: str | None = None,
        limit: int = 5,
    ) -> NormalizeResult:
        """
        Normalize a raw clinical/lab/medication term into canonical codes.

        - LOINC / CLCI / lab: tries CLNtk v3.0 first when ENABLE_CLNTK=True,
          then automatically falls back to BHTS if CLNtk is disabled, unreachable,
          or returns no match.
        - SNOMED CT / ICD-10 / CDCI / condition / medication: routes to BHTS.
        - Never fabricates codes; returns explicit 'disabled' or 'unavailable'
          when providers are off or offline.
        """
        try:
            safe_term = assert_phi_free_terminology_input(term, field_name="term")
            if valueset_url:
                assert_phi_free_terminology_input(valueset_url, field_name="valueset_url")
        except TerminologyPHIError as exc:
            logger.warning("terminology_phi_blocked", operation="normalize_term")
            return NormalizeResult(
                status="blocked",
                query="",
                category=category,
                normalized=False,
                error=str(exc),
            )

        lab_route = is_lab_system(category)
        if not lab_route and not self.settings.ENABLE_BHTS:
            return NormalizeResult(
                status="disabled",
                query=safe_term,
                category=category,
                normalized=False,
                error="BHTS terminology provider is disabled",
            )
        if lab_route and not self.settings.ENABLE_CLNTK and not self.settings.ENABLE_BHTS:
            return NormalizeResult(
                status="disabled",
                query=safe_term,
                category=category,
                normalized=False,
                error="Both CLNtk and BHTS terminology providers are disabled",
            )

        cache_key = self.build_cache_key(
            "normalize",
            {
                "query": safe_term.lower(),
                "category": category.lower(),
                "valueset_url": valueset_url,
                "limit": limit,
                "clntk": self.settings.ENABLE_CLNTK if lab_route else False,
                "bhts": self.settings.ENABLE_BHTS,
            },
        )
        cached = await self._cache_get(cache_key, NormalizeResult)
        if cached is not None:
            return cached

        clntk_result: NormalizeResult | None = None
        if lab_route and self.settings.ENABLE_CLNTK:
            clntk_system = "clci" if category.lower() == "clci" else "loinc"
            clntk_result = await self.clntk.search_lab(
                safe_term, system=clntk_system, limit=limit
            )
            if clntk_result.status == "ok" and clntk_result.best_match is not None:
                await self._cache_set(cache_key, clntk_result)
                return clntk_result

        if self.settings.ENABLE_BHTS:
            bhts_result = await self.bhts.search_concepts(
                safe_term,
                category=category,
                valueset_url=valueset_url,
                limit=limit,
            )
            if bhts_result.status == "ok" and bhts_result.best_match is not None:
                await self._cache_set(cache_key, bhts_result)
                return bhts_result

            # If CLNtk succeeded cleanly with not_found vs BHTS unavailable, surface informative status
            if (
                clntk_result is not None
                and clntk_result.status == "unavailable"
                and bhts_result.status == "unavailable"
            ):
                return NormalizeResult(
                    status="unavailable",
                    provider="clntk+bhts",
                    query=safe_term,
                    category=category,
                    normalized=False,
                    error=f"CLNtk error: {clntk_result.error}; BHTS error: {bhts_result.error}",
                )
            return bhts_result

        # Lab route where ENABLE_CLNTK=True and ENABLE_BHTS=False
        assert clntk_result is not None
        return clntk_result
