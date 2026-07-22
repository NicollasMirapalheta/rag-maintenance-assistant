"""Text -> vector, behind a provider interface.

Anthropic has no embeddings endpoint, so this is the one part of the pipeline that
cannot run on Claude. The interface exists so that swapping to Voyage, or to a local
model, is a config change rather than a rewrite.

An important asymmetry, worth keeping in mind: this is NOT a failover point. Vectors
from different models are not comparable, so changing provider means re-embedding the
whole corpus. Retries here stay within one provider; only generation fails over.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol, runtime_checkable

import openai
import structlog

from app.config import settings

logger = structlog.get_logger()

# OpenAI accepts up to 2048 inputs per request, but the per-request token ceiling
# binds first. At ~700 tokens per chunk, 128 inputs is roughly 90k tokens - a
# comfortable margin, and few enough that one failed batch is cheap to retry.
BATCH_SIZE = 128


@runtime_checkable
class EmbeddingProvider(Protocol):
    """What the rest of the pipeline depends on. Deliberately small."""

    @property
    def model(self) -> str: ...

    @property
    def dimensions(self) -> int: ...

    async def embed(self, texts: Sequence[str]) -> list[list[float]]: ...


class OpenAIEmbeddings:
    """text-embedding-3-small by default.

    Chosen over -large (3072 dimensions) because pgvector's HNSW index supports at
    most 2000 dimensions - see docs/00-stack-and-decisions.md.
    """

    def __init__(
        self,
        api_key: str | None = None,
        model: str | None = None,
        dimensions: int | None = None,
        client: openai.AsyncOpenAI | None = None,
    ) -> None:
        self._model = model or settings.embedding_model
        self._dimensions = dimensions or settings.embedding_dimensions
        self._client = client or openai.AsyncOpenAI(api_key=api_key or settings.openai_api_key)

    @property
    def model(self) -> str:
        return self._model

    @property
    def dimensions(self) -> int:
        return self._dimensions

    async def embed(self, texts: Sequence[str]) -> list[list[float]]:
        """Embed in batches, preserving input order.

        The response carries an explicit `index` per item; results are ordered by it
        rather than by position. Relying on arrival order would be a silent
        corruption - every chunk would get its neighbour's vector.
        """
        if not texts:
            return []

        vectors: list[list[float]] = []
        for start in range(0, len(texts), BATCH_SIZE):
            batch = list(texts[start : start + BATCH_SIZE])
            response = await self._client.embeddings.create(model=self._model, input=batch)

            ordered = sorted(response.data, key=lambda item: item.index)
            if len(ordered) != len(batch):
                raise RuntimeError(
                    f"embedding count mismatch: sent {len(batch)}, received {len(ordered)}"
                )

            for item in ordered:
                if len(item.embedding) != self._dimensions:
                    raise RuntimeError(
                        f"embedding dimension mismatch: model returned {len(item.embedding)}, "
                        f"schema expects {self._dimensions}"
                    )
                vectors.append(item.embedding)

            logger.info(
                "embedded_batch",
                model=self._model,
                count=len(batch),
                tokens=response.usage.total_tokens,
            )

        return vectors

    async def embed_one(self, text: str) -> list[float]:
        """Convenience for the query path, which embeds exactly one string."""
        return (await self.embed([text]))[0]


def default_provider() -> OpenAIEmbeddings:
    return OpenAIEmbeddings()
