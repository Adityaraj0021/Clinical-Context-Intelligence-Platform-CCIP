"""
Vector Service — Embedder

Abstraction over embedding providers (OpenAI, local sentence-transformers).
Handles text truncation, batching, and provider fallback.
"""

import hashlib
import asyncio
from typing import List, Tuple

from app.config import settings
from shared.ccip_shared.logging import get_logger

logger = get_logger(__name__)


def _truncate_text(text: str, max_chars: int = None) -> str:
    """Truncate text to avoid token limit errors."""
    limit = max_chars or settings.MAX_TEXT_LENGTH
    if len(text) > limit:
        logger.warning(f"Text truncated from {len(text)} to {limit} chars")
        return text[:limit]
    return text


def text_hash(text: str) -> str:
    """SHA-256 hash of text for deduplication."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class OpenAIEmbedder:
    """Embedding via OpenAI text-embedding-3-small (or other OpenAI models)."""

    def __init__(self):
        try:
            from openai import AsyncOpenAI
            self.client = AsyncOpenAI(api_key=settings.OPENAI_API_KEY)
        except ImportError:
            raise RuntimeError("openai package not installed. Add openai to requirements.txt")
        self.model = settings.OPENAI_EMBEDDING_MODEL
        self.dimensions = settings.EMBEDDING_DIMENSIONS

    async def embed_one(self, text: str) -> List[float]:
        """Embed a single text string."""
        text = _truncate_text(text)
        response = await self.client.embeddings.create(
            model=self.model,
            input=text,
            dimensions=self.dimensions,
        )
        return response.data[0].embedding

    async def embed_batch(self, texts: List[str]) -> List[List[float]]:
        """
        Embed a list of texts in one API call.
        Splits into sub-batches of EMBEDDING_BATCH_SIZE.
        """
        truncated = [_truncate_text(t) for t in texts]
        all_embeddings: List[List[float]] = []

        batch_size = settings.EMBEDDING_BATCH_SIZE
        for i in range(0, len(truncated), batch_size):
            batch = truncated[i : i + batch_size]
            response = await self.client.embeddings.create(
                model=self.model,
                input=batch,
                dimensions=self.dimensions,
            )
            # Sort by index to preserve order
            sorted_data = sorted(response.data, key=lambda x: x.index)
            all_embeddings.extend([d.embedding for d in sorted_data])

        return all_embeddings

    @property
    def model_name(self) -> str:
        return self.model

    @property
    def provider(self) -> str:
        return "openai"


class LocalEmbedder:
    """
    Embedding via sentence-transformers (runs locally, no API key needed).

    Useful for development and air-gapped environments.
    Model is loaded lazily on first use.
    """

    def __init__(self):
        self._model = None
        self._model_name = settings.LOCAL_EMBEDDING_MODEL

    def _load_model(self):
        if self._model is None:
            try:
                from sentence_transformers import SentenceTransformer
                self._model = SentenceTransformer(self._model_name)
                logger.info(f"Loaded local embedding model: {self._model_name}")
            except ImportError:
                raise RuntimeError(
                    "sentence-transformers not installed. "
                    "Add sentence-transformers to requirements.txt or use EMBEDDING_PROVIDER=openai"
                )

    async def embed_one(self, text: str) -> List[float]:
        """Embed a single text string (runs in thread pool to avoid blocking)."""
        self._load_model()
        text = _truncate_text(text)
        loop = asyncio.get_event_loop()
        embedding = await loop.run_in_executor(
            None, lambda: self._model.encode(text, normalize_embeddings=True).tolist()
        )
        return embedding

    async def embed_batch(self, texts: List[str]) -> List[List[float]]:
        """Batch embedding in thread pool."""
        self._load_model()
        truncated = [_truncate_text(t) for t in texts]
        loop = asyncio.get_event_loop()
        embeddings = await loop.run_in_executor(
            None,
            lambda: self._model.encode(
                truncated, batch_size=settings.EMBEDDING_BATCH_SIZE, normalize_embeddings=True
            ).tolist(),
        )
        return embeddings

    @property
    def model_name(self) -> str:
        return self._model_name

    @property
    def provider(self) -> str:
        return "local"


def get_embedder() -> OpenAIEmbedder | LocalEmbedder:
    """
    Factory — returns the configured embedder.

    Falls back to local if OPENAI_API_KEY is not set,
    regardless of EMBEDDING_PROVIDER setting.
    """
    provider = settings.EMBEDDING_PROVIDER.lower()
    if provider == "openai":
        if not settings.OPENAI_API_KEY:
            logger.warning(
                "EMBEDDING_PROVIDER=openai but OPENAI_API_KEY not set. Falling back to local embedder."
            )
            return LocalEmbedder()
        return OpenAIEmbedder()
    return LocalEmbedder()


# Module-level singleton — instantiated at import time
_embedder: OpenAIEmbedder | LocalEmbedder | None = None


def embedder() -> OpenAIEmbedder | LocalEmbedder:
    """Return (or lazily create) the global embedder instance."""
    global _embedder
    if _embedder is None:
        _embedder = get_embedder()
    return _embedder

