"""Split extracted pages into retrievable chunks.

Two rules drive the design:

1. A chunk NEVER spans a page boundary. Page-level citation is the project's
   differentiator; a chunk covering pages 41-42 would cite "41-42" and lose
   precision. This costs a little context on procedures that continue overhead,
   which is the accepted trade.

2. Token counting uses tiktoken, not Anthropic's counter. Chunks are sized for
   the OpenAI embedding model (text-embedding-3-small, 8191-token limit), and
   tiktoken is that model's tokenizer. Anthropic's count_tokens is for the
   assembled prompt budget instead - see docs/00-stack-and-decisions.md.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache
from typing import Literal

import tiktoken

ENCODING_NAME = "cl100k_base"
DEFAULT_TARGET_TOKENS = 700
DEFAULT_OVERLAP_TOKENS = 100
CHUNK_SEPARATOR = "\n\n"

# A chunk shorter than this is a figure caption or a stray label - "Fig. 3-4" was a
# real one. It cannot answer a question, but it can still win a similarity contest
# against a longer, better passage, so it is dropped rather than indexed.
MIN_CHUNK_TOKENS = 24

# Numbered headings are near-universal in technical manuals: "6.3 Coupling assembly".
# The length and word-count limits below matter more than the number prefix: without
# them, "45 N.m is the specified torque for this coupling..." reads as a heading.
#
# The capture groups split the numbering from the title because the two are judged
# differently: a dotted number ("6.3") is strong evidence on its own, a bare one
# ("26") is almost none - see _title_is_plausible.
_HEADING = re.compile(r"^(\d+(?:\.\d+){0,3})\.?\s+(\S.{0,58})$")
_HEADING_MAX_WORDS = 8

# A bare leading integer is the weak case. Every false positive found on the real
# corpus had one - an Atlas Copco part number ("26 2022 2096 26"), a procedure step
# ("1. Switch off the power supply."), a page footer, a troubleshooting row code
# ("29 Liquid contaminants reduce the lubricant viscosity"). See
# docs/06-corpus-dry-run.md. So an undotted number must earn its heading with a
# title that also looks like one: short, or shouted in capitals.
_UNDOTTED_MAX_WORDS = 4
_UPPERCASE_SHARE = 0.6

_PARAGRAPH_BREAK = re.compile(r"\n\s*\n")
_SENTENCE_BREAK = re.compile(r"(?<=[.!?])\s+")


@dataclass(frozen=True)
class Page:
    """One extracted page, before chunking."""

    number: int
    text: str
    extraction: Literal["text", "ocr"] = "text"


@dataclass(frozen=True)
class Chunk:
    """One retrievable unit. Maps 1:1 onto a row of the `chunks` table."""

    ordinal: int
    page_start: int
    page_end: int
    section_title: str | None
    extraction: str
    token_count: int
    content: str


@lru_cache(maxsize=1)
def _encoding() -> tiktoken.Encoding:
    """Cached: building the encoding is slow and it is stateless."""
    return tiktoken.get_encoding(ENCODING_NAME)


def count_tokens(text: str) -> int:
    return len(_encoding().encode(text))


def _tokens_of(units: list[str]) -> int:
    """Token count of the units as they will actually be stored.

    Counts the joined string rather than summing the parts: the separators cost
    tokens too, and summing silently underestimates a hard budget.
    """
    return count_tokens(CHUNK_SEPARATOR.join(units)) if units else 0


def _mostly_uppercase(title: str) -> bool:
    letters = [c for c in title if c.isalpha()]
    if not letters:
        return False
    return sum(c.isupper() for c in letters) / len(letters) >= _UPPERCASE_SHARE


def _title_is_plausible(title: str, dotted: bool) -> bool:
    """Judge the text after the number. See the constants above for the evidence."""
    words = title.split()

    if len(words) > _HEADING_MAX_WORDS:
        return False

    # No letters at all: a part number or a row of figures, never a section title.
    if not any(c.isalpha() for c in title):
        return False

    # A trailing full stop marks a sentence, and a numbered sentence is a procedure
    # step. Headings are labels; they do not punctuate.
    if title.rstrip().endswith("."):
        return False

    if dotted:
        return True

    return len(words) <= _UNDOTTED_MAX_WORDS or _mostly_uppercase(title)


def detect_heading(line: str) -> str | None:
    """Return the line if it looks like a numbered section heading."""
    match = _HEADING.match(line.strip())
    if not match:
        return None

    numbering, title = match.group(1), match.group(2)
    if not _title_is_plausible(title, dotted="." in numbering):
        return None
    return line.strip()


def _hard_split(text: str, max_tokens: int) -> list[str]:
    """Last resort for a single unit larger than the budget: split on token count."""
    enc = _encoding()
    tokens = enc.encode(text)
    return [enc.decode(tokens[i : i + max_tokens]) for i in range(0, len(tokens), max_tokens)]


def _split_into_units(text: str, max_tokens: int) -> list[str]:
    """Break a page into the smallest units that still fit the budget.

    Preference order: paragraph, then sentence, then a hard token split.
    """
    units: list[str] = []
    for raw_paragraph in _PARAGRAPH_BREAK.split(text):
        paragraph = raw_paragraph.strip()
        if not paragraph:
            continue
        if count_tokens(paragraph) <= max_tokens:
            units.append(paragraph)
            continue

        for raw_sentence in _SENTENCE_BREAK.split(paragraph):
            sentence = raw_sentence.strip()
            if not sentence:
                continue
            if count_tokens(sentence) <= max_tokens:
                units.append(sentence)
            else:
                units.extend(_hard_split(sentence, max_tokens))
    return units


def _overlap_tail(units: list[str], overlap_tokens: int) -> list[str]:
    """Trailing units worth roughly `overlap_tokens`, to seed the next chunk.

    Never returns the whole list: carrying every unit forward would make no
    progress and loop forever.
    """
    if overlap_tokens <= 0 or len(units) <= 1:
        return []

    tail: list[str] = []
    total = 0
    for unit in reversed(units[1:]):
        cost = count_tokens(unit)
        if total + cost > overlap_tokens:
            break
        tail.insert(0, unit)
        total += cost
    return tail


def chunk_pages(
    pages: list[Page],
    target_tokens: int = DEFAULT_TARGET_TOKENS,
    overlap_tokens: int = DEFAULT_OVERLAP_TOKENS,
) -> list[Chunk]:
    """Chunk pages in order, returning globally-ordered chunks.

    `section_title` carries forward across pages: a heading on page 12 still
    describes the content on page 13 until a new heading appears.
    """
    if target_tokens <= 0:
        raise ValueError("target_tokens must be positive")
    if overlap_tokens >= target_tokens:
        raise ValueError("overlap_tokens must be smaller than target_tokens")

    chunks: list[Chunk] = []
    ordinal = 0
    section_title: str | None = None

    for page in pages:
        if not page.text.strip():
            continue

        for line in page.text.splitlines():
            heading = detect_heading(line)
            if heading:
                section_title = heading
                break

        units = _split_into_units(page.text, target_tokens)
        buffer: list[str] = []
        # Leading units carried over as overlap. A buffer holding only these has no
        # new content, so flushing it would emit a chunk that merely duplicates the
        # tail of the previous one.
        seed_len = 0

        def flush(units_to_emit: list[str], page: Page = page, title: str | None = None) -> None:
            nonlocal ordinal
            content = CHUNK_SEPARATOR.join(units_to_emit).strip()
            if not content or count_tokens(content) < MIN_CHUNK_TOKENS:
                return
            chunks.append(
                Chunk(
                    ordinal=ordinal,
                    page_start=page.number,
                    page_end=page.number,
                    section_title=title,
                    extraction=page.extraction,
                    token_count=count_tokens(content),
                    content=content,
                )
            )
            ordinal += 1

        for unit in units:
            if len(buffer) > seed_len and _tokens_of([*buffer, unit]) > target_tokens:
                flush(buffer, title=section_title)
                buffer = _overlap_tail(buffer, overlap_tokens)
                seed_len = len(buffer)

            # The carried-over overlap must never push a chunk past the budget.
            # If it would, drop it - staying under the embedding model's limit
            # matters more than preserving context across the seam.
            if seed_len and len(buffer) == seed_len and _tokens_of([*buffer, unit]) > target_tokens:
                buffer = []
                seed_len = 0

            buffer.append(unit)

        if len(buffer) > seed_len:
            flush(buffer, title=section_title)

    return chunks
