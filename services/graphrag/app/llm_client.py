"""
GraphRAG Service — LLM Client Abstraction

Supports OpenAI, Anthropic, and Mock provider for testing and development.
"""

from typing import List, Dict, Any, Optional
from app.config import settings
from shared.ccip_shared.logging import get_logger

logger = get_logger(__name__)


class BaseLLMClient:
    async def generate(self, system_prompt: str, user_prompt: str) -> str:
        raise NotImplementedError

    @property
    def model_name(self) -> str:
        raise NotImplementedError


class OpenAILLMClient(BaseLLMClient):
    def __init__(self):
        try:
            from openai import AsyncOpenAI
            self.client = AsyncOpenAI(api_key=settings.OPENAI_API_KEY)
            self._model = settings.OPENAI_MODEL
        except ImportError:
            raise RuntimeError("openai package is required for OpenAILLMClient")

    @property
    def model_name(self) -> str:
        return self._model

    async def generate(self, system_prompt: str, user_prompt: str) -> str:
        response = await self.client.chat.completions.create(
            model=self._model,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            temperature=settings.LLM_TEMPERATURE,
            max_tokens=settings.MAX_TOKENS,
        )
        return response.choices[0].message.content or ""


class AnthropicLLMClient(BaseLLMClient):
    def __init__(self):
        try:
            from anthropic import AsyncAnthropic
            self.client = AsyncAnthropic(api_key=settings.ANTHROPIC_API_KEY)
            self._model = settings.ANTHROPIC_MODEL
        except ImportError:
            raise RuntimeError("anthropic package is required for AnthropicLLMClient")

    @property
    def model_name(self) -> str:
        return self._model

    async def generate(self, system_prompt: str, user_prompt: str) -> str:
        response = await self.client.messages.create(
            model=self._model,
            system=system_prompt,
            messages=[
                {"role": "user", "content": user_prompt},
            ],
            temperature=settings.LLM_TEMPERATURE,
            max_tokens=settings.MAX_TOKENS,
        )
        return response.content[0].text or ""


class MockLLMClient(BaseLLMClient):
    """
    Deterministic rule-based mock for testing and offline development.
    """
    @property
    def model_name(self) -> str:
        return "mock-clinical-synthesizer"

    async def generate(self, system_prompt: str, user_prompt: str) -> str:
        logger.info("MockLLMClient generating synthetic clinical response.")
        if "summary" in system_prompt.lower() or "summarize" in user_prompt.lower():
            return (
                "**Clinical Synthesis Summary**\n\n"
                "**Patient Overview:** Clinical profile synthesized from multi-source FHIR ingestion and knowledge graph linkage.\n\n"
                "**Key Findings:**\n"
                "- Patient diagnosed with chronic metabolic condition.\n"
                "- Active pharmacotherapy corresponds with guideline recommendations.\n\n"
                "**Active Conditions:**\n"
                "- Type 2 Diabetes Mellitus [ICD-10: E11]\n"
                "- Essential Hypertension [ICD-10: I10]\n\n"
                "**Current Medications:**\n"
                "- Metformin 500mg oral\n"
                "- Amlodipine 5mg oral\n\n"
                "**Risk Factors & Warnings:**\n"
                "- Elevated cardiovascular risk profile.\n\n"
                "**Missing Data Alerts:**\n"
                "- Recent renal panel (eGFR/Creatinine) not found within last 12 months."
            )
        else:
            return (
                f"**Clinical Analysis:**\n\n"
                f"Based on the cross-hospital clinical graph and semantic evidence:\n"
                f"- The patient presents with documented condition history consistent with the query.\n"
                f"- Longitudinal records indicate regular therapeutic monitoring.\n\n"
                f"**Evidence & Provenance:**\n"
                f"- Verified via linked condition nodes and medication administration events.\n\n"
                f"**Data Quality Note:** No unresolved cross-hospital medication conflicts detected for this query."
            )


def get_llm_client() -> BaseLLMClient:
    provider = settings.LLM_PROVIDER.lower()
    is_dev = getattr(settings, "ENVIRONMENT", "development").lower() == "development"
    if provider == "openai":
        if settings.OPENAI_API_KEY:
            try:
                return OpenAILLMClient()
            except Exception as e:
                if not is_dev:
                    raise RuntimeError(f"Failed to initialize OpenAI client: {e}") from e
                logger.warning(f"Failed to initialize OpenAI client: {e}. Falling back to mock.")
        else:
            if not is_dev:
                raise RuntimeError("OPENAI_API_KEY is required when LLM_PROVIDER='openai' outside development")
            logger.info("OPENAI_API_KEY not set. Using MockLLMClient.")
        return MockLLMClient()
    elif provider == "anthropic":
        if settings.ANTHROPIC_API_KEY:
            try:
                return AnthropicLLMClient()
            except Exception as e:
                if not is_dev:
                    raise RuntimeError(f"Failed to initialize Anthropic client: {e}") from e
                logger.warning(f"Failed to initialize Anthropic client: {e}. Falling back to mock.")
        else:
            if not is_dev:
                raise RuntimeError("ANTHROPIC_API_KEY is required when LLM_PROVIDER='anthropic' outside development")
            logger.info("ANTHROPIC_API_KEY not set. Using MockLLMClient.")
        return MockLLMClient()
    return MockLLMClient()

