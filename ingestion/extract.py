"""PDF -> pages, deciding per page whether OCR is needed.

The OCR step is injected rather than imported. Tesseract is an external binary that
may not be installed, and the extraction logic is worth testing without it - so the
caller passes a callable, and `ingestion.ocr` supplies the real one when available.

Rasterisation uses pypdfium2 rather than pdf2image: pdf2image needs poppler binaries
that must be downloaded and added to PATH by hand on Windows, which is the usual
source of "works on my machine" in OCR projects. See docs/00-stack-and-decisions.md.

Three corrections that a real corpus forced, none of which the synthetic fixture
could have surfaced - see docs/06-corpus-dry-run.md:

1. **Columns.** `extract_text()` reads a two-column page straight across, splicing
   two unrelated paragraphs into one line. Pages are now split on a detected gutter
   and each column extracted separately.
2. **Rotated text.** Spine labels extract backwards ("hsilgnE" for "English").
   Non-upright characters are dropped.
3. **Running headers.** "Instruction book" on 39 of 70 pages is noise in every
   chunk it lands in. Lines that repeat at the top or bottom of most pages are
   removed, which needs a document-wide pass before any page is finalised.
"""

from __future__ import annotations

import hashlib
import re
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

import pdfplumber
import pypdfium2 as pdfium
import structlog

from ingestion.chunk import Page, detect_heading

logger = structlog.get_logger()

# Below this many characters a page is treated as scanned. A page with a digital
# header and an image body is the common case, not a page with literally no text -
# hence a threshold rather than a zero check.
MIN_CHARS_FOR_TEXT = 100

# ~144 DPI. Higher barely improves accuracy on technical manuals and makes OCR
# three to four times slower.
RENDER_SCALE = 2.0

OcrFunction = Callable[["object"], str]

# --- Column detection -------------------------------------------------------

# A gutter is looked for only in the middle of the page. Manuals put body text in
# balanced columns; a split at 20% would be a margin note, not a column.
GUTTER_SEARCH_RANGE = (0.35, 0.65)
GUTTER_SEARCH_STEP = 0.01

# Each side must hold at least this share of the page's words. Without it, a page
# with one stray word in the outer margin would "split" into a column of one.
MIN_COLUMN_WORD_SHARE = 0.15

# A page with almost no words has no reliable geometry to reason about.
MIN_WORDS_FOR_COLUMN_DETECTION = 40

# Two passes: a two-column page whose halves are themselves split gives four
# columns. Beyond that the shape is more likely a table than a text layout.
MAX_COLUMN_DEPTH = 2

# --- Running headers and footers --------------------------------------------

# Only the first and last few lines of a page can be boilerplate. Restricting by
# position is what keeps a legitimately repeated sentence in body text from being
# deleted from the whole corpus.
BOILERPLATE_EDGE_LINES = 2

# Share of pages a line must appear on to count as boilerplate.
BOILERPLATE_MIN_SHARE = 0.5
BOILERPLATE_MIN_PAGES = 3

# Masking digits is what lets "page 17" and "page 18" count as the same line, but it
# also makes two different sentences look alike if they differ only in their numbers.
# Headers and footers are short; a long line is content, so it is never eligible.
BOILERPLATE_MAX_CHARS = 80

# Page numbers differ on every page, so "18 Flygt 2250 ... Manual" never repeats
# verbatim. Digits are masked before counting so it does.
_DIGITS = re.compile(r"\d+")

# When a PDF embeds a font without a usable character map, pdfplumber falls back to
# the raw glyph id and emits "(cid:23)(cid:26)(cid:19)". It is unreadable to a human
# and it is tokens spent on nothing, so it is dropped rather than embedded.
_CID_GLYPH = re.compile(r"\(cid:\d+\)")


@dataclass(frozen=True)
class ExtractedDocument:
    """A PDF read into pages, ready for chunking."""

    filename: str
    sha256: str
    page_count: int
    pages: list[Page]

    @property
    def ocr_page_count(self) -> int:
        return sum(1 for p in self.pages if p.extraction == "ocr")


def clean_text(text: str) -> str:
    """Undo PDF line-wrapping so chunks read as prose.

    A PDF stores each visual line separately, so extracted text arrives broken at
    the page's column width. That leaks straight into `cited_text` and into what
    gets embedded:

        "following a cross\\npattern."          -> "following a cross pattern."
        "above threshold.\\n   Stop the pump"   -> "above threshold. Stop the pump"

    Blank-line paragraph breaks are preserved, because the chunker splits on them.

    Hyphens at a line end keep the hyphen rather than being joined into one word.
    Distinguishing a soft hyphenation ("coup-\\nling") from a real compound
    ("lithium-\\ncomplex") is not reliably possible, and technical manuals are far
    more likely to contain the latter - "lithiumcomplex" would be a corruption.
    """
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = _CID_GLYPH.sub("", text)
    text = re.sub(r"-\n(?!\n)", "-", text)  # keep the hyphen, drop the break

    blocks: list[str] = []
    for block in re.split(r"\n\s*\n", text):
        wrapped: list[str] = []
        for raw_line in block.split("\n"):
            line = raw_line.strip()
            if not line:
                continue
            # A heading becomes its own block. Joining it into the paragraph below
            # would hide it from detect_heading, and every chunk on the page would
            # lose its section_title.
            if detect_heading(line):
                if wrapped:
                    blocks.append(" ".join(wrapped))
                    wrapped = []
                blocks.append(line)
            else:
                wrapped.append(line)
        if wrapped:
            blocks.append(" ".join(wrapped))

    cleaned = "\n\n".join(b for b in blocks if b)
    return re.sub(r"[ \t]+", " ", cleaned).strip()


def sha256_of(path: Path) -> str:
    """Content hash, used to make ingestion idempotent.

    Streamed rather than read whole: manuals run to tens of megabytes.
    """
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def render_page_image(path: Path, page_index: int, scale: float = RENDER_SCALE):
    """Rasterise one page for OCR. `page_index` is 0-based."""
    document = pdfium.PdfDocument(str(path))
    try:
        return document[page_index].render(scale=scale).to_pil()
    finally:
        document.close()


# --- Columns ----------------------------------------------------------------


def find_gutter(words: Sequence[dict], left: float, right: float) -> float | None:
    """The x of a vertical band no word crosses, or None if there is no column break.

    "No word crosses it" is the whole test, and it is deliberately strict: one word
    spanning the candidate line disqualifies it. A full-width table or a banner
    headline therefore keeps the page in single-column mode, which is the safe
    outcome - the old behaviour, not a worse one.

    Among the best-balanced positions the median is taken, so the split lands in
    the middle of the gutter rather than hard against one column's edge - which
    matters, because `crop` at the very edge clips glyphs that overhang it.
    """
    if len(words) < MIN_WORDS_FOR_COLUMN_DETECTION:
        return None

    span = right - left
    if span <= 0:
        return None

    candidates: list[tuple[int, float]] = []
    fraction = GUTTER_SEARCH_RANGE[0]
    while fraction <= GUTTER_SEARCH_RANGE[1]:
        x = left + span * fraction
        fraction += GUTTER_SEARCH_STEP

        if any(word["x0"] < x < word["x1"] for word in words):
            continue

        left_count = sum(1 for word in words if word["x1"] <= x)
        right_count = len(words) - left_count
        if min(left_count, right_count) < MIN_COLUMN_WORD_SHARE * len(words):
            continue

        candidates.append((abs(left_count - right_count), x))

    if not candidates:
        return None

    best_imbalance = min(imbalance for imbalance, _ in candidates)
    positions = sorted(x for imbalance, x in candidates if imbalance == best_imbalance)
    return positions[len(positions) // 2]


def column_bounds(
    words: Sequence[dict],
    left: float,
    right: float,
    depth: int = 0,
) -> list[tuple[float, float]]:
    """Split [left, right] into column x-ranges, recursively."""
    if depth >= MAX_COLUMN_DEPTH:
        return [(left, right)]

    gutter = find_gutter(words, left, right)
    if gutter is None:
        return [(left, right)]

    left_words = [w for w in words if w["x1"] <= gutter]
    right_words = [w for w in words if w["x0"] >= gutter]
    return [
        *column_bounds(left_words, left, gutter, depth + 1),
        *column_bounds(right_words, gutter, right, depth + 1),
    ]


def page_text(page) -> str:
    """Text of one page, upright-only and column-aware.

    Columns are joined with a blank line so the chunker treats the seam as a
    paragraph break rather than running the last line of one column into the first
    line of the next.
    """
    # Rotated glyphs - spine labels, sideways table headers - extract in visual
    # order, which for a 90-degree rotation is backwards. They are decoration, not
    # content, so they go before anything else looks at the page.
    upright = page.filter(lambda obj: obj.get("upright", True))

    words = upright.extract_words()
    bounds = column_bounds(words, 0.0, float(page.width))

    if len(bounds) == 1:
        return upright.extract_text() or ""

    columns: list[str] = []
    for x0, x1 in bounds:
        cropped = upright.crop((x0, 0, x1, page.height))
        text = cropped.extract_text() or ""
        if text.strip():
            columns.append(text)
    return "\n\n".join(columns)


# --- Running headers and footers --------------------------------------------


def _normalise(line: str) -> str:
    """Collapse whitespace and mask digits, so page numbers stop being unique."""
    return _DIGITS.sub("#", " ".join(line.split()))


def _edge_lines(text: str) -> list[str]:
    lines = [ln for ln in text.splitlines() if ln.strip()]
    return lines[:BOILERPLATE_EDGE_LINES] + lines[-BOILERPLATE_EDGE_LINES:]


def find_boilerplate(texts: Sequence[str]) -> set[str]:
    """Normalised lines that recur at the edge of most pages.

    Both conditions matter. Position alone would delete a genuine heading that
    happens to open a page; frequency alone would delete a sentence that a manual
    legitimately repeats in its body text.
    """
    if len(texts) < BOILERPLATE_MIN_PAGES:
        return set()

    counter: Counter[str] = Counter()
    for text in texts:
        edges = {_normalise(ln) for ln in _edge_lines(text) if ln.strip()}
        for line in edges:
            if len(line) <= BOILERPLATE_MAX_CHARS:
                counter[line] += 1

    threshold = max(BOILERPLATE_MIN_PAGES, int(len(texts) * BOILERPLATE_MIN_SHARE))
    return {line for line, count in counter.items() if count >= threshold}


def strip_boilerplate(text: str, boilerplate: set[str]) -> str:
    """Drop boilerplate lines, but only where they appear - at the page edges."""
    if not boilerplate:
        return text

    lines = text.splitlines()
    non_blank = [i for i, ln in enumerate(lines) if ln.strip()]
    edges = set(non_blank[:BOILERPLATE_EDGE_LINES] + non_blank[-BOILERPLATE_EDGE_LINES:])

    keep = [
        line
        for index, line in enumerate(lines)
        if not (index in edges and _normalise(line) in boilerplate)
    ]
    return "\n".join(keep)


# --- Extraction -------------------------------------------------------------


def extract_pages(
    path: Path,
    ocr: OcrFunction | None = None,
    min_chars: int = MIN_CHARS_FOR_TEXT,
) -> list[Page]:
    """Extract every page, falling back to OCR where there is no text layer.

    With `ocr=None`, pages that need OCR are returned with whatever little text they
    had and marked "text". They are not silently dropped - the chunker skips blank
    pages, and the caller can see the shortfall by comparing page counts.

    Two passes, because boilerplate can only be recognised across a whole document:
    raw text first, then strip and clean.
    """
    raw: list[tuple[int, str, str]] = []

    with pdfplumber.open(path) as pdf:
        for index, page in enumerate(pdf.pages):
            number = index + 1
            text = page_text(page)

            if len(text.strip()) >= min_chars:
                raw.append((number, text, "text"))
                continue

            if ocr is None:
                logger.debug("page_has_no_text_layer", page=number, ocr_available=False)
                raw.append((number, text, "text"))
                continue

            image = render_page_image(path, index)
            raw.append((number, ocr(image), "ocr"))
            logger.info("page_ocr_applied", page=number)

    boilerplate = find_boilerplate([text for _, text, _ in raw])
    if boilerplate:
        logger.info("boilerplate_detected", count=len(boilerplate), samples=sorted(boilerplate)[:3])

    return [
        Page(number=number, text=clean_text(strip_boilerplate(text, boilerplate)), extraction=kind)
        for number, text, kind in raw
    ]


def extract(path: Path, ocr: OcrFunction | None = None) -> ExtractedDocument:
    """Read a PDF into an ExtractedDocument."""
    path = Path(path)
    pages = extract_pages(path, ocr=ocr)

    document = ExtractedDocument(
        filename=path.name,
        sha256=sha256_of(path),
        page_count=len(pages),
        pages=pages,
    )
    logger.info(
        "document_extracted",
        filename=document.filename,
        pages=document.page_count,
        ocr_pages=document.ocr_page_count,
    )
    return document
