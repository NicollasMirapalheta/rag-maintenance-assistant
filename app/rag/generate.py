"""Answer generation with API-verified citations.

The model does not write citations. It marks spans of the material it was given, and
the API returns those spans with indices that resolve back to real chunks - see
app/rag/citations.py.

Two call parameters are deliberate and easy to get wrong:

- No `temperature`. It is removed on Opus 4.8/4.7 and rejected non-default on
  Sonnet 5; sending it returns 400. Every RAG tutorial sets temperature=0.
- `thinking` explicitly disabled. On Sonnet 5, OMITTING the field turns adaptive
  thinking ON, which spends reasoning tokens and seconds of latency on a path whose
  p50 gets published in the README.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

import anthropic
import structlog

from app.config import settings
from app.rag.citations import (
    ResolvedCitation,
    SourceChunk,
    build_user_content,
    resolve,
)

logger = structlog.get_logger()

REFUSAL = "NOT_FOUND_IN_MANUALS"

SYSTEM_PROMPT = """You answer maintenance questions about industrial equipment, using \
only the documents provided in the user message.

Rules:
- Use only the supplied documents. Never use prior knowledge about equipment, \
manufacturers, or specifications.
- Cite the document for every factual claim.
- If the documents do not contain the answer, reply with exactly NOT_FOUND_IN_MANUALS \
and nothing else. Do not guess, approximate, or offer a general explanation instead.
- Be direct. Give the specification or procedure asked for, without preamble.
- Quote exact values, units and tolerances as written. Never round or convert them."""


@dataclass(frozen=True)
class Answer:
    text: str
    found: bool
    citations: list[ResolvedCitation]
    model: str
    provider: str
    input_tokens: int
    output_tokens: int


def refusal(model: str = "", provider: str = "") -> Answer:
    """The canonical not-in-the-corpus response.

    Returned by the score floor without any model call, and by generation when the
    model itself declines - so both paths look identical to the caller.
    """
    return Answer(REFUSAL, False, [], model, provider, 0, 0)


class AnthropicGenerator:
    """Primary generation path."""

    provider = "anthropic"

    def __init__(
        self,
        api_key: str | None = None,
        model: str | None = None,
        client: anthropic.AsyncAnthropic | None = None,
    ) -> None:
        self._model = model or settings.anthropic_model
        self._client = client or anthropic.AsyncAnthropic(
            api_key=api_key or settings.anthropic_api_key
        )

    @property
    def model(self) -> str:
        return self._model

    async def generate(self, question: str, chunks: Sequence[SourceChunk]) -> Answer:
        response = await self._client.messages.create(
            model=self._model,
            max_tokens=1024,
            thinking={"type": "disabled"},
            system=SYSTEM_PROMPT,
            messages=[{"role": "user", "content": build_user_content(chunks, question)}],
        )

        text, citations = resolve(response.content, chunks)
        found = REFUSAL not in text

        # An affirmative answer with no citations means the model asserted something
        # the citation machinery could not tie to source text. Treat it as a refusal:
        # an unsupported claim is exactly what this project exists to prevent.
        if found and not citations:
            logger.warning("answer_without_citations", question=question, answer=text[:200])
            return refusal(self._model, self.provider)

        return Answer(
            text=text,
            found=found,
            citations=citations,
            model=self._model,
            provider=self.provider,
            input_tokens=response.usage.input_tokens,
            output_tokens=response.usage.output_tokens,
        )
