"""Tests for PDF text cleanup.

A PDF stores each visual line separately, so extracted text arrives broken at the
page's column width. Left alone, those breaks end up inside `cited_text` and inside
what gets embedded.
"""

from ingestion.extract import clean_text


def test_joins_a_soft_wrapped_line():
    assert clean_text("following a cross\npattern.") == "following a cross pattern."


def test_inserts_a_space_when_joining():
    """Observed in practice: 'threshold.' and 'Stop' collided into one word."""
    cleaned = clean_text("above threshold.\n    Stop the pump")
    assert cleaned == "above threshold. Stop the pump"
    assert "threshold.Stop" not in cleaned


def test_preserves_paragraph_breaks():
    """The chunker splits on blank lines, so these have to survive."""
    assert clean_text("6.3 Coupling\n\nAlign the halves.") == "6.3 Coupling\n\nAlign the halves."


def test_collapses_runs_of_blank_lines():
    assert clean_text("First.\n\n\n\nSecond.") == "First.\n\nSecond."


def test_collapses_repeated_spaces():
    assert clean_text("E-041     Bearing fault") == "E-041 Bearing fault"


def test_strips_leading_and_trailing_whitespace():
    assert clean_text("\n\n  Text.  \n\n") == "Text."


def test_normalises_windows_line_endings():
    assert clean_text("first\r\nsecond") == "first second"


def test_keeps_the_hyphen_in_a_line_broken_compound():
    """Joining into 'lithiumcomplex' would corrupt a real compound word.

    Soft hyphenation and a genuine compound hyphen are not reliably
    distinguishable, and technical manuals contain far more of the latter.
    """
    assert clean_text("use lithium-\ncomplex grease") == "use lithium-complex grease"


def test_does_not_join_across_a_paragraph_break_after_a_hyphen():
    assert clean_text("ends with-\n\nNew paragraph.") == "ends with-\n\nNew paragraph."


def test_empty_input_stays_empty():
    assert clean_text("") == ""
    assert clean_text("   \n  \n ") == ""


def test_indented_continuation_lines_lose_their_indent():
    assert clean_text("Header\n      indented body") == "Header indented body"


# --- Headings ---------------------------------------------------------------
# PDFs often have no blank line between a heading and its body. Joining every soft
# wrap therefore merged headings into the paragraph below them, which hid them from
# detect_heading and left every chunk on the page with section_title = None.


def test_heading_is_separated_from_the_body_that_follows():
    cleaned = clean_text("6.3 Coupling assembly\nAlign the halves to 0.05 mm.")
    assert cleaned == "6.3 Coupling assembly\n\nAlign the halves to 0.05 mm."


def test_heading_survives_as_its_own_line():
    """detect_heading scans lines, so the heading must not be glued to prose."""
    cleaned = clean_text("7.1 Lubrication\nReplace the grease every 4000 hours.")
    assert cleaned.splitlines()[0] == "7.1 Lubrication"


def test_heading_after_a_paragraph_starts_a_new_block():
    cleaned = clean_text("Some body text.\n6.3 Coupling assembly\nMore body text.")
    assert cleaned == "Some body text.\n\n6.3 Coupling assembly\n\nMore body text."


def test_a_fault_code_line_is_not_treated_as_a_heading():
    """E-041 starts with a letter, so it stays part of the flowing paragraph."""
    cleaned = clean_text("E-041 Bearing temperature high.\nStop the pump.")
    assert cleaned == "E-041 Bearing temperature high. Stop the pump."


def test_a_measurement_line_is_not_treated_as_a_heading():
    """Guards the false positive that a looser pattern produced."""
    text = "45 N.m is the specified torque for this coupling under continuous duty\nconditions."
    assert clean_text(text) == (
        "45 N.m is the specified torque for this coupling under continuous duty conditions."
    )
