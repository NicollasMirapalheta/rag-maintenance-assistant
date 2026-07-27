"""Section-heading detection, judged against real lines from the corpus.

`section_title` is shown to the user in every citation, so a false positive is a
visible defect, not a cosmetic one. Every rejection case below is a line that the
first version of `detect_heading` actually captured as a heading when the nine real
manuals were extracted - see docs/06-corpus-dry-run.md.
"""

from __future__ import annotations

import pytest

from ingestion.chunk import detect_heading

ACCEPTED = [
    ("6.3 Coupling assembly", "the canonical dotted heading"),
    ("3.3.1 General", "three levels deep"),
    ("7.5 Main fuses for SF1-8", "alphanumeric model codes in the title"),
    ("5.2.4. ROTATION DIRECTION", "trailing dot on the numbering, uppercase title"),
    ("5. INSTALLATION", "single number, shouted - a real WEG heading"),
    ("2 Safety", "single number, short title"),
]

REJECTED = [
    ("26 2022 2096 26", "an Atlas Copco document part number"),
    ("1. Switch off the power supply.", "step 1 of a procedure, not a section"),
    (
        "18 Flygt 2250 Installation, Operation, and Maintenance Manual",
        "a page footer",
    ),
    (
        "29 Liquid contaminants reduce the lubricant viscosity",
        "a row code in an SKF troubleshooting table",
    ),
    (
        "45 N.m is the specified torque for this coupling arrangement",
        "a sentence that happens to open with a number",
    ),
    ("2013 2014 2015 2016", "a row of years from a table"),
]


@pytest.mark.parametrize("line,reason", ACCEPTED, ids=[r for _, r in ACCEPTED])
def test_real_headings_are_detected(line, reason):
    assert detect_heading(line) == line


@pytest.mark.parametrize("line,reason", REJECTED, ids=[r for _, r in REJECTED])
def test_lines_that_only_look_like_headings_are_rejected(line, reason):
    assert detect_heading(line) is None


def test_leading_and_trailing_whitespace_is_stripped():
    assert detect_heading("   6.3 Coupling assembly  ") == "6.3 Coupling assembly"


def test_an_unnumbered_line_is_not_a_heading():
    assert detect_heading("Coupling assembly") is None


def test_a_very_long_title_is_not_a_heading():
    assert detect_heading("6.3 " + "word " * 20) is None


def test_a_dotted_number_tolerates_a_longer_title_than_a_bare_one():
    """The numbering itself is evidence: "6.3" is a section, "6" is often not."""
    title = "Assembly of the coupling and guard"
    assert detect_heading(f"6.3 {title}") is not None
    assert detect_heading(f"6 {title}") is None
