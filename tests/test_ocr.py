"""OCR tests that do not require Tesseract to be installed.

The binary is an external dependency and CI does not have it, so the wrapper is
tested against a stubbed `pytesseract`. What is being verified here is the
contract the rest of the pipeline depends on: the right arguments reach Tesseract,
a missing binary becomes `None` at load time rather than an exception mid-corpus,
and a broken install never masquerades as an empty page.

One test at the bottom does exercise the real binary; it skips itself when absent.
"""

from __future__ import annotations

import pytesseract
import pytest
from PIL import Image

from app.config import settings
from ingestion import ocr as ocr_module
from ingestion.ocr import (
    TESSERACT_CONFIG,
    OcrUnavailable,
    available_languages,
    load_ocr,
    ocr_image,
    tesseract_version,
)


def an_image(mode: str = "RGB", size: tuple[int, int] = (40, 20)) -> Image.Image:
    return Image.new(mode, size, color="white")


@pytest.fixture
def stub_tesseract(monkeypatch):
    """Replace the three pytesseract entry points with recorded fakes."""
    calls: dict[str, object] = {}

    def fake_image_to_string(image, lang=None, config=None):
        calls["image"] = image
        calls["lang"] = lang
        calls["config"] = config
        return "45 N.m applied in a cross pattern\n"

    monkeypatch.setattr(pytesseract, "image_to_string", fake_image_to_string)
    monkeypatch.setattr(pytesseract, "get_tesseract_version", lambda: "5.3.3")
    monkeypatch.setattr(pytesseract, "get_languages", lambda config="": ["por", "eng", "osd"])
    return calls


# --- Image preparation ------------------------------------------------------


def test_colour_images_are_converted_to_grayscale(stub_tesseract):
    ocr_image(an_image("RGB"))
    assert stub_tesseract["image"].mode == "L"


def test_grayscale_images_are_passed_through_unchanged(stub_tesseract):
    image = an_image("L")
    ocr_image(image)
    assert stub_tesseract["image"] is image


# --- Arguments reaching Tesseract -------------------------------------------


def test_returns_the_recognised_text(stub_tesseract):
    assert "45 N.m" in ocr_image(an_image())


def test_uses_the_configured_languages_by_default(stub_tesseract, monkeypatch):
    monkeypatch.setattr(settings, "ocr_languages", "eng+por")
    ocr_image(an_image())
    assert stub_tesseract["lang"] == "eng+por"


def test_explicit_languages_override_the_setting(stub_tesseract, monkeypatch):
    monkeypatch.setattr(settings, "ocr_languages", "eng+por")
    ocr_image(an_image(), languages="por")
    assert stub_tesseract["lang"] == "por"


def test_uses_the_multi_column_page_segmentation_mode(stub_tesseract):
    """psm 3, not 6 - manuals are multi-column and psm 6 merges the columns."""
    ocr_image(an_image())
    assert stub_tesseract["config"] == TESSERACT_CONFIG
    assert "--psm 3" in stub_tesseract["config"]


def test_explicit_binary_path_is_applied(monkeypatch, stub_tesseract):
    monkeypatch.setattr(settings, "tesseract_cmd", r"D:\tools\tesseract\tesseract.exe")
    monkeypatch.setattr(pytesseract.pytesseract, "tesseract_cmd", "tesseract")

    ocr_image(an_image())

    assert pytesseract.pytesseract.tesseract_cmd == r"D:\tools\tesseract\tesseract.exe"


def test_empty_binary_path_leaves_the_default_alone(monkeypatch, stub_tesseract):
    """Empty TESSERACT_CMD means "find it on PATH" - the container case."""
    monkeypatch.setattr(settings, "tesseract_cmd", "")
    monkeypatch.setattr(pytesseract.pytesseract, "tesseract_cmd", "tesseract")

    ocr_image(an_image())

    assert pytesseract.pytesseract.tesseract_cmd == "tesseract"


# --- Failures must not look like empty pages --------------------------------


def test_missing_binary_raises_rather_than_returning_empty(monkeypatch):
    def not_found(*args, **kwargs):
        raise pytesseract.TesseractNotFoundError()

    monkeypatch.setattr(pytesseract, "image_to_string", not_found)

    with pytest.raises(OcrUnavailable, match="TESSERACT_CMD"):
        ocr_image(an_image())


def test_missing_language_pack_raises_rather_than_returning_empty(monkeypatch):
    def failed(*args, **kwargs):
        raise pytesseract.TesseractError(1, "Failed loading language 'por'")

    monkeypatch.setattr(pytesseract, "image_to_string", failed)

    with pytest.raises(OcrUnavailable, match="por"):
        ocr_image(an_image(), languages="por")


# --- Availability probe -----------------------------------------------------


def test_version_is_reported_when_tesseract_runs(stub_tesseract):
    assert tesseract_version() == "5.3.3"


def test_version_is_none_when_tesseract_cannot_run(monkeypatch):
    def not_found():
        raise pytesseract.TesseractNotFoundError()

    monkeypatch.setattr(pytesseract, "get_tesseract_version", not_found)
    assert tesseract_version() is None


def test_languages_are_sorted(stub_tesseract):
    assert available_languages() == ["eng", "osd", "por"]


def test_languages_are_empty_when_tesseract_cannot_run(monkeypatch):
    def not_found(config=""):
        raise pytesseract.TesseractNotFoundError()

    monkeypatch.setattr(pytesseract, "get_languages", not_found)
    assert available_languages() == []


# --- load_ocr: the decision the CLI actually consumes -----------------------


def test_load_ocr_returns_the_callable_when_available(stub_tesseract):
    assert load_ocr() is ocr_image


def test_load_ocr_returns_none_when_unavailable(monkeypatch):
    monkeypatch.setattr(ocr_module, "tesseract_version", lambda: None)
    assert load_ocr() is None


def test_load_ocr_still_returns_the_callable_with_a_language_pack_missing(
    stub_tesseract, monkeypatch
):
    """A missing pack is worth a warning, not a refusal to OCR anything."""
    monkeypatch.setattr(settings, "ocr_languages", "eng+deu")
    assert load_ocr() is ocr_image


def test_the_loaded_callable_matches_what_extract_expects(stub_tesseract):
    """extract_pages calls ocr(image) with one positional argument."""
    ocr = load_ocr()
    assert isinstance(ocr(an_image()), str)


# --- Against the real binary ------------------------------------------------


@pytest.mark.integration
@pytest.mark.skipif(tesseract_version() is None, reason="Tesseract not installed")
def test_reads_text_from_a_rendered_page():
    """End-to-end proof, on an image with known text drawn into it."""
    from PIL import ImageDraw, ImageFont

    # The default bitmap font renders at ~11px, which Tesseract reads unreliably.
    # 48px is comfortably above the ~20px it wants for accurate recognition.
    image = Image.new("RGB", (700, 140), color="white")
    ImageDraw.Draw(image).text(
        (20, 30), "TORQUE 45 N.m", fill="black", font=ImageFont.load_default(size=48)
    )

    assert "45" in ocr_image(image, languages="eng")
