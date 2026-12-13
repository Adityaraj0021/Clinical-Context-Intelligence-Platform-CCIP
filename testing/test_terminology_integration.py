"""
Comprehensive unit tests for Unified Clinical Terminology Integration
(BHTS FHIR R4 + C-DAC LOINC Toolkit CLNtk v3.0 + Redis Caching + PHI Guardrails).

All HTTP and Redis operations use in-memory mocks / httpx.MockTransport;
zero external network requests are performed.
"""

from __future__ import annotations

import uuid
from typing import Any
from unittest.mock import AsyncMock

import httpx
import pytest

from ccip_shared.terminology import (
    BHTSClient,
    CLNtkClient,
    ICD10_SYSTEM,
    LOINC_SYSTEM,
    SNOMED_CT_SYSTEM,
    CDCI_SYSTEM,
    TerminologyPHIError,
    TerminologySettings,
    UnifiedTerminologyClient,
    assert_phi_free_terminology_input,
)


class FakeRedis:
    """In-memory async Redis stub tracking keys, TTLs, hits, and writes."""

    def __init__(self, fail_reads: bool = False, fail_writes: bool = False) -> None:
        self.store: dict[str, tuple[str, int | None]] = {}
        self.get_calls: list[str] = []
        self.set_calls: list[tuple[str, int | None]] = []
        self.fail_reads = fail_reads
        self.fail_writes = fail_writes

    async def get(self, key: str) -> str | None:
        self.get_calls.append(key)
        if self.fail_reads:
            raise ConnectionError("Simulated Redis read failure")
        entry = self.store.get(key)
        return entry[0] if entry else None

    async def set(self, key: str, value: str, ex: int | None = None) -> bool:
        self.set_calls.append((key, ex))
        if self.fail_writes:
            raise ConnectionError("Simulated Redis write failure")
        self.store[key] = (value, ex)
        return True


def _make_settings(**overrides: Any) -> TerminologySettings:
    defaults = dict(
        ENABLE_BHTS=True,
        BHTS_BASE_URL="https://bhts.mock.local/fhir",
        ENABLE_CLNTK=True,
        CLNTK_BASE_URL="http://clntk.mock.local:8080",
        TERMINOLOGY_TIMEOUT_SECONDS=2.0,
        TERMINOLOGY_CACHE_TTL_SECONDS=86400,
        TERMINOLOGY_MAX_RETRIES=2,
        TERMINOLOGY_RETRY_BASE_SECONDS=0.0,
    )
    defaults.update(overrides)
    return TerminologySettings(**defaults)


# ─── Routing & Fallback Tests ─────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_clntk_primary_routing_for_loinc_clci_without_hitting_bhts():
    """LOINC / CLCI queries hit CLNtk v3.0 first when ENABLE_CLNTK=True and skip BHTS."""
    calls: list[str] = []

    def clntk_handler(request: httpx.Request) -> httpx.Response:
        calls.append(f"clntk:{request.url.path}?{request.url.query.decode()}")
        return httpx.Response(
            200,
            json={
                "results": [
                    {
                        "loinc_num": "2160-0",
                        "long_common_name": "Creatinine [Mass/volume] in Serum or Plasma",
                        "score": 0.98,
                    }
                ]
            },
        )

    def bhts_handler(request: httpx.Request) -> httpx.Response:
        calls.append(f"bhts:{request.url.path}")
        raise AssertionError("BHTS should not be called when CLNtk returns a match")

    settings = _make_settings(ENABLE_CLNTK=True, ENABLE_BHTS=True)
    redis_mock = FakeRedis()
    client = UnifiedTerminologyClient(
        settings=settings,
        clntk_client=CLNtkClient(
            base_url=settings.CLNTK_BASE_URL,
            retry_base_seconds=0.0,
            http_client=httpx.AsyncClient(transport=httpx.MockTransport(clntk_handler)),
        ),
        bhts_client=BHTSClient(
            base_url=settings.BHTS_BASE_URL,
            retry_base_seconds=0.0,
            http_client=httpx.AsyncClient(transport=httpx.MockTransport(bhts_handler)),
        ),
        redis_client=redis_mock,
    )

    res = await client.normalize_term("Serum Creatinine", category="loinc")
    assert res.status == "ok"
    assert res.provider == "clntk"
    assert res.normalized is True
    assert res.cached is False
    assert res.best_match is not None
    assert res.best_match.system == LOINC_SYSTEM
    assert res.best_match.code == "2160-0"
    assert len(calls) == 1
    assert calls[0].startswith("clntk:")


@pytest.mark.asyncio
async def test_clntk_failure_and_empty_fallbacks_to_bhts():
    """LOINC / CLCI automatically falls back to BHTS if CLNtk fails, is disabled, or returns empty."""
    for failure_mode in ("connect_error", "empty_results", "disabled"):
        calls: list[str] = []

        def clntk_handler(request: httpx.Request, mode: str = failure_mode) -> httpx.Response:
            calls.append("clntk")
            if mode == "connect_error":
                raise httpx.ConnectError("CLNtk unreachable", request=request)
            return httpx.Response(200, json={"results": []})

        def bhts_handler(request: httpx.Request) -> httpx.Response:
            calls.append(f"bhts:{request.url.path}")
            return httpx.Response(
                200,
                json={
                    "resourceType": "ValueSet",
                    "expansion": {
                        "contains": [
                            {
                                "system": LOINC_SYSTEM,
                                "code": "4548-4",
                                "display": "Hemoglobin A1c/Hemoglobin.total in Blood",
                            }
                        ]
                    },
                },
            )

        settings = _make_settings(
            ENABLE_CLNTK=(failure_mode != "disabled"),
            ENABLE_BHTS=True,
            TERMINOLOGY_MAX_RETRIES=1,
        )
        client = UnifiedTerminologyClient(
            settings=settings,
            clntk_client=CLNtkClient(
                base_url=settings.CLNTK_BASE_URL,
                max_retries=1,
                retry_base_seconds=0.0,
                http_client=httpx.AsyncClient(transport=httpx.MockTransport(clntk_handler)),
            ),
            bhts_client=BHTSClient(
                base_url=settings.BHTS_BASE_URL,
                max_retries=1,
                retry_base_seconds=0.0,
                http_client=httpx.AsyncClient(transport=httpx.MockTransport(bhts_handler)),
            ),
            redis_client=FakeRedis(),
        )

        res = await client.normalize_term("HbA1c", category="loinc")
        assert res.status == "ok"
        assert res.provider == "bhts"
        assert res.best_match is not None
        assert res.best_match.code == "4548-4"
        assert res.best_match.system == LOINC_SYSTEM
        assert any(c.startswith("bhts:") for c in calls)
        if failure_mode == "disabled":
            assert "clntk" not in calls


@pytest.mark.asyncio
async def test_bhts_operations_lookup_validate_translate_subsumes_and_non_lab_routing():
    """Verify BHTS direct routing for SNOMED, ICD-10, CDCI and FHIR R4 terminology operations."""
    seen_paths: list[str] = []

    def clntk_handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError("CLNtk must never be called for SNOMED/ICD-10/CDCI/operations")

    def bhts_handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        seen_paths.append(path)
        if path.endswith("CodeSystem/$lookup"):
            return httpx.Response(
                200,
                json={
                    "resourceType": "Parameters",
                    "parameter": [
                        {"name": "display", "valueString": "Type 2 diabetes mellitus"},
                        {"name": "name", "valueString": "SNOMED CT"},
                    ],
                },
            )
        if path.endswith("CodeSystem/$validate-code"):
            return httpx.Response(
                200,
                json={
                    "resourceType": "Parameters",
                    "parameter": [
                        {"name": "result", "valueBoolean": True},
                        {"name": "display", "valueString": "Essential hypertension"},
                    ],
                },
            )
        if path.endswith("ConceptMap/$translate"):
            return httpx.Response(
                200,
                json={
                    "resourceType": "Parameters",
                    "parameter": [
                        {"name": "result", "valueBoolean": True},
                        {
                            "name": "match",
                            "part": [
                                {"name": "equivalence", "valueCode": "equivalent"},
                                {
                                    "name": "concept",
                                    "valueCoding": {
                                        "system": ICD10_SYSTEM,
                                        "code": "E11.9",
                                        "display": "Type 2 diabetes mellitus without complications",
                                    },
                                },
                            ],
                        },
                    ],
                },
            )
        if path.endswith("CodeSystem/$subsumes"):
            return httpx.Response(
                200,
                json={
                    "resourceType": "Parameters",
                    "parameter": [{"name": "outcome", "valueCode": "subsumes"}],
                },
            )
        if path.endswith("ValueSet/$expand"):
            filt = request.url.params.get("filter", "")
            if "Metformin" in filt:
                return httpx.Response(
                    200,
                    json={
                        "resourceType": "ValueSet",
                        "expansion": {
                            "contains": [
                                {
                                    "system": CDCI_SYSTEM,
                                    "code": "CDCI-1042",
                                    "display": "Metformin 500 mg Tablet",
                                }
                            ]
                        },
                    },
                )
            return httpx.Response(
                200,
                json={
                    "resourceType": "ValueSet",
                    "expansion": {
                        "contains": [
                            {
                                "system": SNOMED_CT_SYSTEM,
                                "code": "44054006",
                                "display": "Diabetes mellitus type 2",
                            }
                        ]
                    },
                },
            )
        return httpx.Response(404)

    settings = _make_settings(ENABLE_CLNTK=True, ENABLE_BHTS=True)
    client = UnifiedTerminologyClient(
        settings=settings,
        clntk_client=CLNtkClient(
            base_url=settings.CLNTK_BASE_URL,
            http_client=httpx.AsyncClient(transport=httpx.MockTransport(clntk_handler)),
        ),
        bhts_client=BHTSClient(
            base_url=settings.BHTS_BASE_URL,
            http_client=httpx.AsyncClient(transport=httpx.MockTransport(bhts_handler)),
        ),
        redis_client=FakeRedis(),
    )

    lk = await client.lookup("snomed", "44054006")
    assert lk.status == "ok"
    assert lk.display == "Type 2 diabetes mellitus"

    val = await client.validate_code("icd10", "I10", "Essential hypertension")
    assert val.status == "ok"
    assert val.valid is True

    tr = await client.translate("snomed", "44054006", "icd10")
    assert tr.status == "ok"
    assert tr.match_found is True
    assert tr.matches[0].concept.code == "E11.9"

    sub = await client.subsumes("snomed", "73211009", "44054006")
    assert sub.status == "ok"
    assert sub.outcome == "subsumes"

    med = await client.normalize_term("Metformin 500mg", category="cdci")
    assert med.status == "ok"
    assert med.best_match is not None
    assert med.best_match.system == CDCI_SYSTEM
    assert med.best_match.code == "CDCI-1042"

    cond = await client.normalize_term("Type 2 diabetes", category="snomed")
    assert cond.status == "ok"
    assert cond.best_match is not None
    assert cond.best_match.code == "44054006"
    assert len(seen_paths) == 6


# ─── Redis Caching Tests ──────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_redis_cache_miss_then_hit_and_ttl():
    """Verify deterministic Redis caching on miss -> hit and configured 24h TTL."""
    http_calls = 0

    def bhts_handler(request: httpx.Request) -> httpx.Response:
        nonlocal http_calls
        http_calls += 1
        return httpx.Response(
            200,
            json={
                "resourceType": "Parameters",
                "parameter": [{"name": "display", "valueString": "Asthma"}],
            },
        )

    fake_redis = FakeRedis()
    settings = _make_settings(TERMINOLOGY_CACHE_TTL_SECONDS=86400)
    client = UnifiedTerminologyClient(
        settings=settings,
        bhts_client=BHTSClient(
            base_url=settings.BHTS_BASE_URL,
            http_client=httpx.AsyncClient(transport=httpx.MockTransport(bhts_handler)),
        ),
        redis_client=fake_redis,
    )

    first = await client.lookup(SNOMED_CT_SYSTEM, "195967001")
    assert first.status == "ok"
    assert first.cached is False
    assert first.display == "Asthma"
    assert http_calls == 1
    assert len(fake_redis.set_calls) == 1
    assert fake_redis.set_calls[0][0].startswith("ccip:terminology:lookup:")
    assert fake_redis.set_calls[0][1] == 86400

    second = await client.lookup("snomed", "195967001")
    assert second.status == "ok"
    assert second.cached is True
    assert second.display == "Asthma"
    assert http_calls == 1  # Zero extra HTTP calls on cache hit


@pytest.mark.asyncio
async def test_unavailable_results_are_not_cached_and_redis_errors_do_not_crash():
    """Transient outages must not poison Redis cache, and Redis errors gracefully degrade."""
    attempts = 0

    def bhts_handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            return httpx.Response(503, json={"error": "Service unavailable"})
        return httpx.Response(
            200,
            json={
                "resourceType": "Parameters",
                "parameter": [{"name": "result", "valueBoolean": True}],
            },
        )

    fake_redis = FakeRedis()
    settings = _make_settings(TERMINOLOGY_MAX_RETRIES=0, ENABLE_CLNTK=False)
    client = UnifiedTerminologyClient(
        settings=settings,
        bhts_client=BHTSClient(
            base_url=settings.BHTS_BASE_URL,
            max_retries=0,
            http_client=httpx.AsyncClient(transport=httpx.MockTransport(bhts_handler)),
        ),
        redis_client=fake_redis,
    )

    res1 = await client.validate_code("icd10", "E11.9")
    assert res1.status == "unavailable"
    assert res1.valid is None
    assert len(fake_redis.set_calls) == 0  # Unavailable result is never cached

    res2 = await client.validate_code("icd10", "E11.9")
    assert res2.status == "ok"
    assert res2.valid is True
    assert len(fake_redis.set_calls) == 1

    # Simulate broken Redis read/write: lookup must still succeed cleanly
    broken_redis_client = UnifiedTerminologyClient(
        settings=settings,
        bhts_client=BHTSClient(
            base_url=settings.BHTS_BASE_URL,
            max_retries=0,
            http_client=httpx.AsyncClient(transport=httpx.MockTransport(bhts_handler)),
        ),
        redis_client=FakeRedis(fail_reads=True, fail_writes=True),
    )
    res3 = await broken_redis_client.validate_code("icd10", "E11.9")
    assert res3.status == "ok"
    assert res3.cached is False


# ─── Resilience: 429/5xx Retries, Timeout & Disabled Fallback Tests ────────────


@pytest.mark.asyncio
async def test_429_retry_recovery_and_timeout_explicit_unavailable_fallback():
    """Verify bounded retries on 429/5xx recover, and timeouts return unavailable without fabricated codes."""
    call_count = 0

    def flaky_bhts_handler(request: httpx.Request) -> httpx.Response:
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            return httpx.Response(429, headers={"Retry-After": "0"})
        if call_count == 2:
            return httpx.Response(502)
        return httpx.Response(
            200,
            json={
                "resourceType": "Parameters",
                "parameter": [{"name": "display", "valueString": "Recovered Display"}],
            },
        )

    settings = _make_settings(TERMINOLOGY_MAX_RETRIES=2, TERMINOLOGY_RETRY_BASE_SECONDS=0.0)
    retry_client = UnifiedTerminologyClient(
        settings=settings,
        bhts_client=BHTSClient(
            base_url=settings.BHTS_BASE_URL,
            max_retries=2,
            retry_base_seconds=0.0,
            http_client=httpx.AsyncClient(transport=httpx.MockTransport(flaky_bhts_handler)),
        ),
        redis_client=FakeRedis(),
    )
    recovered = await retry_client.lookup("snomed", "123456")
    assert recovered.status == "ok"
    assert recovered.display == "Recovered Display"
    assert call_count == 3

    def timeout_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("Simulated BHTS timeout", request=request)

    timeout_client = UnifiedTerminologyClient(
        settings=settings,
        bhts_client=BHTSClient(
            base_url=settings.BHTS_BASE_URL,
            max_retries=2,
            retry_base_seconds=0.0,
            http_client=httpx.AsyncClient(transport=httpx.MockTransport(timeout_handler)),
        ),
        clntk_client=CLNtkClient(
            base_url=settings.CLNTK_BASE_URL,
            max_retries=1,
            retry_base_seconds=0.0,
            http_client=httpx.AsyncClient(transport=httpx.MockTransport(timeout_handler)),
        ),
        redis_client=FakeRedis(),
    )
    timed_out = await timeout_client.normalize_term("Vitamin B12", category="loinc")
    assert timed_out.status == "unavailable"
    assert timed_out.normalized is False
    assert timed_out.best_match is None  # Never fabricates a code

    disabled_client = UnifiedTerminologyClient(
        settings=_make_settings(ENABLE_BHTS=False, ENABLE_CLNTK=False),
        redis_client=FakeRedis(),
    )
    disabled = await disabled_client.normalize_term("Vitamin B12", category="loinc")
    assert disabled.status == "disabled"
    assert disabled.best_match is None


# ─── PHI / PII Guardrail Enforcement Tests ────────────────────────────────────


@pytest.mark.asyncio
async def test_phi_guardrail_blocks_patient_identifiers_and_notes_zero_http_calls():
    """ABHA numbers, emails, phones, Aadhaar, and long clinical notes must never be sent over HTTP."""
    http_called = False

    def fail_if_called(request: httpx.Request) -> httpx.Response:
        nonlocal http_called
        http_called = True
        raise AssertionError("HTTP transport must not be invoked for PHI payloads")

    settings = _make_settings(ENABLE_BHTS=True, ENABLE_CLNTK=True)
    client = UnifiedTerminologyClient(
        settings=settings,
        bhts_client=BHTSClient(
            base_url=settings.BHTS_BASE_URL,
            http_client=httpx.AsyncClient(transport=httpx.MockTransport(fail_if_called)),
        ),
        clntk_client=CLNtkClient(
            base_url=settings.CLNTK_BASE_URL,
            http_client=httpx.AsyncClient(transport=httpx.MockTransport(fail_if_called)),
        ),
        redis_client=FakeRedis(),
    )

    forbidden_inputs = [
        "12-3456-7890-1234",
        "ramesh.kumar@abdm",
        "Patient: Ramesh Kumar Creatinine",
        "MRN: 883920 HbA1c",
        "Call 9876543210 for lipid profile",
        "4321 8765 1234",
        "ramesh@example.com",
        "Patient presented with acute chest pain. ECG shows ST elevation in V2-V4.",
        "x" * 130,
    ]

    for bad in forbidden_inputs:
        with pytest.raises(TerminologyPHIError):
            assert_phi_free_terminology_input(bad)

        res = await client.normalize_term(bad, category="loinc")
        assert res.status == "blocked"
        assert res.best_match is None

        val = await client.validate_code("loinc", bad)
        assert val.status == "blocked"
        assert val.valid is None

    assert http_called is False
