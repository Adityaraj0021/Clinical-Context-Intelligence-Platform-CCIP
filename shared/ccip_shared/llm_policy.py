"""
Centralized LLM Policy & PHI Redaction Layer.

Controls whether external LLM providers may be called and redacts
direct patient identifiers before outbound text leaves the platform.
"""

from __future__ import annotations

import os
import re

_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_PHONE_RE = re.compile(r"(?:\+91[\s-]?)?\b[6-9]\d{9}\b")
_ABHA_RE = re.compile(r"\b\d{2}-\d{4}-\d{4}-\d{4}\b")
_AADHAAR_RE = re.compile(r"\b\d{4}[\s-]?\d{4}[\s-]?\d{4}\b")


_LOCAL_PROVIDERS = {"mock", "local", "ollama", "vllm"}


def is_external_llm_allowed(provider: str = "openai") -> bool:
    """Return True if outbound calls to `provider` are permitted by policy."""
    prov = (provider or "").strip().lower()
    if os.getenv("ON_PREM_ONLY", "false").lower() == "true":
        return prov in _LOCAL_PROVIDERS
    if prov in _LOCAL_PROVIDERS:
        return True
    allowed = os.getenv("LLM_ALLOWED_PROVIDERS", "openai,anthropic,gemini,google,mock,local,ollama,vllm")
    allow_set = {p.strip().lower() for p in allowed.split(",") if p.strip()}
    return prov in allow_set


def redact_phi(text: str) -> str:
    """Redact direct personal identifiers (email, phone, ABHA, Aadhaar) from clinical text."""
    if not text:
        return text
    redacted = _EMAIL_RE.sub("[REDACTED_EMAIL]", text)
    redacted = _ABHA_RE.sub("[REDACTED_ABHA]", redacted)
    redacted = _AADHAAR_RE.sub("[REDACTED_ID]", redacted)
    redacted = _PHONE_RE.sub("[REDACTED_PHONE]", redacted)
    return redacted
