"""Tesseract OCR for pages that arrive without a text layer.

Scanned pages are the reason this project needs OCR at all: a maintenance manual
that has been photocopied and re-scanned carries exactly the numbers a technician
is looking for, and pdfplumber returns an empty string for it.

Two design points worth stating, because both are deliberate:

**Tesseract is an external binary, not a Python package.** `pytesseract` is only a
wrapper that shells out to it. So availability is a *runtime* question, not an
import question - the package installs fine on a machine with no Tesseract at all.
`load_ocr()` answers that question once, up front, instead of letting the run die
on page 40 of a 200-page scan.

**Missing OCR degrades, it does not fail.** Digital PDFs are the common case and
they need no OCR. Refusing to ingest anything because a binary is absent would
make the project unusable for the majority path. The shortfall stays visible:
`ExtractedDocument.ocr_page_count` reports zero and the pages come back short.

The Windows path is configured through `TESSERACT_CMD` (see .env.example) because
the installer does not put `tesseract.exe` on PATH. Empty means "look on PATH",
which is the Linux and container case.
"""

from __future__ import annotations

from collections.abc import Callable

import pytesseract
import structlog
from PIL import Image

from app.config import settings

logger = structlog.get_logger()

# Page segmentation mode 3 = "fully automatic, no orientation detection". Manuals
# are multi-column with tables and figures, which is what mode 3 is for; the
# single-block modes (6, 7) merge columns into nonsense on exactly those pages.
# OEM 3 = whichever engine the installed build provides (LSTM on any modern one).
TESSERACT_CONFIG = "--oem 3 --psm 3"


class OcrUnavailable(RuntimeError):
    """Raised when the Tesseract binary cannot be executed."""


def _configure() -> None:
    """Point pytesseract at the binary, when an explicit path is configured."""
    if settings.tesseract_cmd:
        pytesseract.pytesseract.tesseract_cmd = settings.tesseract_cmd


def tesseract_version() -> str | None:
    """Return the installed Tesseract version, or None when it cannot be run.

    This is the only reliable availability probe: the binary may be absent, may be
    present but not executable, or `TESSERACT_CMD` may point at the wrong file.
    All three surface here as the same answer.
    """
    _configure()
    try:
        return str(pytesseract.get_tesseract_version())
    except Exception as error:  # any failure to run it means "unavailable"
        logger.debug("tesseract_probe_failed", error=str(error))
        return None


def available_languages() -> list[str]:
    """Language packs installed alongside the binary. Empty when unavailable."""
    _configure()
    try:
        return sorted(pytesseract.get_languages(config=""))
    except Exception:
        return []


def _prepare(image: Image.Image) -> Image.Image:
    """Grayscale the render before handing it to Tesseract.

    Tesseract binarises internally, so colour carries no information for it and
    costs memory on every page. Nothing more aggressive is done here: contrast
    stretching and deskewing help some scans and corrupt others, and tuning them
    without a real scanned corpus to measure against would be guesswork.
    """
    return image.convert("L") if image.mode != "L" else image


def ocr_image(image: Image.Image, languages: str | None = None) -> str:
    """Read text out of a rendered page image.

    `languages` defaults to `OCR_LANGUAGES` ("eng+por"): the corpus is English, but
    Portuguese stays installed so a PT-BR manual works without a code change. The
    cost of the extra pack is a few percent of runtime.

    Raises OcrUnavailable rather than returning "" when Tesseract cannot run - an
    empty page and a broken install must not look the same to the caller.
    """
    _configure()
    lang = languages or settings.ocr_languages

    try:
        text = pytesseract.image_to_string(
            _prepare(image),
            lang=lang,
            config=TESSERACT_CONFIG,
        )
    except pytesseract.TesseractNotFoundError as error:
        raise OcrUnavailable(
            "Tesseract binary not found. Install it and set TESSERACT_CMD "
            "(see docs/01-local-environment.md)."
        ) from error
    except pytesseract.TesseractError as error:
        # The usual cause is a missing language pack, which is a configuration
        # error worth surfacing - not something to swallow into an empty page.
        raise OcrUnavailable(f"Tesseract failed for lang={lang!r}: {error}") from error

    return text


def load_ocr() -> Callable[[Image.Image], str] | None:
    """Return the OCR callable, or None when Tesseract is not usable.

    Probed once at startup so the decision - and the reason for it - is logged
    before any work begins, instead of surfacing mid-corpus.
    """
    version = tesseract_version()
    if version is None:
        logger.warning(
            "ocr_unavailable",
            reason="tesseract binary not found",
            tesseract_cmd=settings.tesseract_cmd or "(PATH)",
        )
        return None

    installed = available_languages()
    requested = settings.ocr_languages.split("+")
    missing = [lang for lang in requested if installed and lang not in installed]
    if missing:
        logger.warning("ocr_language_packs_missing", missing=missing, installed=installed)

    logger.info("ocr_ready", version=version, languages=settings.ocr_languages)
    return ocr_image
