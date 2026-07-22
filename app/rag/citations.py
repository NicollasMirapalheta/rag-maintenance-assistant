"""Build citable documents from retrieved chunks, and resolve the API's citations back.

This is the project's differentiator, so it is worth being precise about what it does.
The model does not write citations; it marks spans of the material it was given, and
the API returns those spans with indices. Every citation therefore resolves to text
that provably came from the corpus.

The payload shape and the granularity behaviour below were verified against the live
API, not inferred:

- A document with `source: {"type": "content", "content": [...]}` and
  `citations: {"enabled": true}` returns `content_block_location` citations carrying
  `document_index`, `start_block_index`, `end_block_index`, and `cited_text`.
- Granularity follows the blocks you send. Passing a whole chunk as ONE text block
  returns the whole chunk as `cited_text` - too coarse to highlight. Passing it as one
  block per sentence returns the individual sentences. Hence `_split_sentences`.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

_PARAGRAPH_BREAK = re.compile(r"\n\s*\n")
_SENTENCE_BREAK = re.compile(r"(?<=[.!?])\s+")


@dataclass(frozen=True)
class SourceChunk:
    """A retrieved chunk, with the metadata a citation needs to be useful."""

    chunk_id: int
    document_id: str
    filename: str
    page: int
    section_title: str | None
    content: str
    score: float


@dataclass(frozen=True)
class ResolvedCitation:
    """One citation, mapped back from API indices to real document coordinates."""

    chunk_id: int
    document_id: str
    filename: str
    page: int
    section_title: str | None
    cited_text: str
    score: float


def _split_sentences(text: str) -> list[str]:
    """Split into citation-sized blocks. Never returns an empty list for non-blank text.

    Paragraphs are split before sentences. A section heading carries no terminal
    punctuation, so sentence splitting alone would leave it fused to the sentence
    below it and every citation there would open with the heading.
    """
    blocks: list[str] = []
    for paragraph in _PARAGRAPH_BREAK.split(text):
        stripped = paragraph.strip()
        if not stripped:
            continue
        blocks.extend(s.strip() for s in _SENTENCE_BREAK.split(stripped) if s.strip())
    return blocks or [text.strip()]


def build_document(chunk: SourceChunk) -> dict:
    """One citable document block, split into sentences for fine-grained citations.

    The title carries filename and page so it is human-readable in the raw response,
    but nothing downstream parses it - resolution goes through `document_index`.
    """
    page_label = f"{chunk.filename} p.{chunk.page}"
    title = f"{page_label} - {chunk.section_title}" if chunk.section_title else page_label
    return {
        "type": "document",
        "source": {
            "type": "content",
            "content": [{"type": "text", "text": s} for s in _split_sentences(chunk.content)],
        },
        "title": title,
        "citations": {"enabled": True},
    }


def build_user_content(chunks: Sequence[SourceChunk], question: str) -> list[dict]:
    """Documents first, question last.

    Order matters: `document_index` in the response is the position among document
    blocks, so `chunks[i]` must stay aligned with the i-th document sent.
    """
    return [*(build_document(c) for c in chunks), {"type": "text", "text": question}]


def resolve(blocks: Iterable, chunks: Sequence[SourceChunk]) -> tuple[str, list[ResolvedCitation]]:
    """Flatten response blocks into answer text plus resolved citations.

    Citations are de-duplicated on (chunk, cited text): the model often cites the same
    sentence for two adjacent claims, and the caller wants one entry per source span.

    An out-of-range `document_index` is skipped rather than raised on - a malformed
    citation should not fail an otherwise good answer.
    """
    answer_parts: list[str] = []
    resolved: list[ResolvedCitation] = []
    seen: set[tuple[int, str]] = set()

    for block in blocks:
        if getattr(block, "type", None) != "text":
            continue
        text = getattr(block, "text", "")
        if text:
            answer_parts.append(text)

        for citation in getattr(block, "citations", None) or []:
            index = getattr(citation, "document_index", None)
            if index is None or not 0 <= index < len(chunks):
                continue

            chunk = chunks[index]
            cited_text = (getattr(citation, "cited_text", "") or "").strip()
            if not cited_text:
                continue

            key = (chunk.chunk_id, cited_text)
            if key in seen:
                continue
            seen.add(key)

            resolved.append(
                ResolvedCitation(
                    chunk_id=chunk.chunk_id,
                    document_id=chunk.document_id,
                    filename=chunk.filename,
                    page=chunk.page,
                    section_title=chunk.section_title,
                    cited_text=cited_text,
                    score=chunk.score,
                )
            )

    return "".join(answer_parts).strip(), resolved
