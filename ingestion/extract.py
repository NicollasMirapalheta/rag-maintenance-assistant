"""PDF -> pages, deciding per page whether OCR is needed.

The OCR step is injected rather than imported. Tesseract is an external binary that
may not be installed, and the extraction logic is worth testing without it - so the
caller passes a callable, and `ingestion.ocr` supplies the real one when available.

Rasterisation uses pypdfium2 rather than pdf2image: pdf2image needs poppler binaries
that must be downloaded and added to PATH by hand on Windows, which is the usual
source of "works on my machine" in OCR projects. See docs/00-stack-and-decisions.md.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Callable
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


def extract_pages(
    path: Path,
    ocr: OcrFunction | None = None,
    min_chars: int = MIN_CHARS_FOR_TEXT,
) -> list[Page]:
    """Extract every page, falling back to OCR where there is no text layer.

    With `ocr=None`, pages that need OCR are returned with whatever little text they
    had and marked "text". They are not silently dropped - the chunker skips blank
    pages, and the caller can see the shortfall by comparing page counts.
    """
    pages: list[Page] = []

    with pdfplumber.open(path) as pdf:
        for index, page in enumerate(pdf.pages):
            number = index + 1
            text = clean_text(page.extract_text() or "")

            if len(text.strip()) >= min_chars:
                pages.append(Page(number=number, text=text, extraction="text"))
                continue

            if ocr is None:
                logger.debug("page_has_no_text_layer", page=number, ocr_available=False)
                pages.append(Page(number=number, text=text, extraction="text"))
                continue

            image = render_page_image(path, index)
            pages.append(Page(number=number, text=clean_text(ocr(image)), extraction="ocr"))
            logger.info("page_ocr_applied", page=number)

    return pages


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
