"""Page-layout handling: columns, running headers, and unmapped glyphs.

These cover the three corrections the real corpus forced (docs/06-corpus-dry-run.md).
They work on synthetic geometry rather than a PDF fixture, deliberately: a word is
just a box with an x-range as far as column detection is concerned, and constructing
the boxes directly makes the boundary cases - a word straddling the gutter, a lone
word in the margin - expressible in one line each.
"""

from __future__ import annotations

from itertools import pairwise

from ingestion.extract import (
    BOILERPLATE_EDGE_LINES,
    MIN_WORDS_FOR_COLUMN_DETECTION,
    clean_text,
    column_bounds,
    find_boilerplate,
    find_gutter,
    strip_boilerplate,
)

PAGE_WIDTH = 600.0


def word(x0: float, x1: float) -> dict:
    return {"x0": x0, "x1": x1}


def two_columns(count: int = 60) -> list[dict]:
    """Half the words left of x=290, half right of x=310. Gutter at 290-310."""
    left = [word(50 + (i % 5) * 40, 80 + (i % 5) * 40) for i in range(count // 2)]
    right = [word(320 + (i % 5) * 40, 350 + (i % 5) * 40) for i in range(count // 2)]
    return left + right


def full_width(count: int = 60) -> list[dict]:
    """Words spread evenly across the page, with several crossing the middle."""
    return [word(50 + i * 8, 90 + i * 8) for i in range(count)]


# --- Gutter detection -------------------------------------------------------


def test_finds_the_gutter_on_a_two_column_page():
    gutter = find_gutter(two_columns(), 0.0, PAGE_WIDTH)
    assert gutter is not None
    # The words end at x=240 on the left and start at x=320 on the right.
    assert 240 <= gutter <= 320


def test_no_gutter_on_a_single_column_page():
    assert find_gutter(full_width(), 0.0, PAGE_WIDTH) is None


def test_one_word_straddling_the_gutter_disqualifies_it():
    """A full-width table or banner keeps the page single-column - the safe result."""
    words = [*two_columns(), word(200, 400)]  # spans the whole search range
    assert find_gutter(words, 0.0, PAGE_WIDTH) is None


def test_a_lone_word_in_the_margin_is_not_a_column():
    words = [*full_width(), word(560, 580)]
    assert find_gutter(words, 0.0, PAGE_WIDTH) is None


def test_a_nearly_empty_page_is_not_analysed():
    """Too few words to have reliable geometry."""
    words = two_columns(MIN_WORDS_FOR_COLUMN_DETECTION - 2)
    assert find_gutter(words, 0.0, PAGE_WIDTH) is None


def test_gutter_is_not_searched_at_the_page_edges():
    """A split at 10% would be a margin note, not a column."""
    words = [word(10, 30) for _ in range(30)] + [word(200 + i * 8, 240 + i * 8) for i in range(30)]
    gutter = find_gutter(words, 0.0, PAGE_WIDTH)
    assert gutter is None or gutter > PAGE_WIDTH * 0.3


# --- Column bounds ----------------------------------------------------------


def test_single_column_returns_the_whole_page():
    assert column_bounds(full_width(), 0.0, PAGE_WIDTH) == [(0.0, PAGE_WIDTH)]


def test_two_column_page_yields_two_ranges():
    bounds = column_bounds(two_columns(), 0.0, PAGE_WIDTH)
    assert len(bounds) == 2
    assert bounds[0][0] == 0.0
    assert bounds[-1][1] == PAGE_WIDTH


def test_column_ranges_are_contiguous_and_ordered():
    """No text can fall between two columns and be lost."""
    bounds = column_bounds(two_columns(), 0.0, PAGE_WIDTH)
    for (_, end), (start, _) in pairwise(bounds):
        assert end == start


def test_recursion_is_bounded():
    """Four columns maximum; beyond that the shape is a table, not a layout."""
    words = []
    for base in (20, 170, 320, 470):
        words += [word(base + (i % 3) * 20, base + 15 + (i % 3) * 20) for i in range(20)]
    assert len(column_bounds(words, 0.0, PAGE_WIDTH)) <= 4


# --- Running headers and footers --------------------------------------------


BODIES = [
    "Check the oil level before every start.",
    "Vibration above the limit means realign the coupling.",
    "Replace the air filter when the indicator shows red.",
    "Grease the drive-end bearing on the stated schedule.",
    "Torque the foundation bolts in a diagonal sequence.",
    "Isolate the supply before opening the terminal box.",
    "Inspect the seal faces for scoring during overhaul.",
    "Record the winding resistance at commissioning.",
    "Confirm the rotation direction before coupling the load.",
    "Store spare bearings in their original packaging.",
]


def pages_with_footer(count: int = 10) -> list[str]:
    """A running header, a unique body, and a page number - the common manual page."""
    return [f"Instruction book\n\n{BODIES[i % len(BODIES)]}\n\npage {i}" for i in range(count)]


def test_a_line_on_every_page_is_boilerplate():
    assert "Instruction book" in find_boilerplate(pages_with_footer())


def test_page_numbers_are_recognised_despite_differing():
    """Digits are masked, so "page 1" and "page 2" count as the same line."""
    assert "page #" in find_boilerplate(pages_with_footer())


def test_body_text_is_never_boilerplate():
    boilerplate = find_boilerplate(pages_with_footer())
    assert not any(body in line for line in boilerplate for body in BODIES)


def test_a_repeated_line_in_the_middle_of_a_page_is_kept():
    """Position is half the test - a warning repeated mid-page is real content."""
    pages = [
        "\n\n".join(
            [
                f"Header {i}",
                f"Opening line {BODIES[i % len(BODIES)]}",
                "WARNING: disconnect the power supply.",
                f"Closing line {BODIES[(i + 1) % len(BODIES)]}",
                f"Footer {i}",
            ]
        )
        for i in range(10)
    ]
    assert not any("WARNING" in line for line in find_boilerplate(pages))


def test_a_long_line_is_never_boilerplate():
    """Digit masking can make two different sentences look alike; length guards it."""
    long_line = (
        "The measured radial clearance was # mm, which is within the stated "
        "tolerance band for this bearing size"
    )
    pages = [f"{long_line.replace('#', str(i))}\n\nbody {BODIES[i]}" for i in range(10)]
    assert not any("measured clearance" in line for line in find_boilerplate(pages))


def test_a_short_document_has_no_boilerplate():
    """Two pages sharing a line is not evidence of anything."""
    assert find_boilerplate(["Title\n\nbody", "Title\n\nbody"]) == set()


def test_stripping_removes_the_header_and_keeps_the_body():
    pages = pages_with_footer()
    stripped = strip_boilerplate(pages[3], find_boilerplate(pages))
    assert "Instruction book" not in stripped
    assert BODIES[3] in stripped


def test_stripping_only_touches_the_page_edges():
    boilerplate = {"Instruction book"}
    text = "\n".join(["Top", "x", "Instruction book", "y", "Bottom"])
    assert "Instruction book" in strip_boilerplate(text, boilerplate)


def test_stripping_is_a_no_op_without_boilerplate():
    text = "Some page\n\ncontent"
    assert strip_boilerplate(text, set()) == text


def test_edge_window_is_the_documented_size():
    """Guards the constant the two tests above depend on."""
    assert BOILERPLATE_EDGE_LINES == 2


# --- Unmapped glyphs --------------------------------------------------------


def test_cid_glyphs_are_removed():
    """A PDF with no usable character map emits raw glyph ids."""
    assert "cid" not in clean_text("Galvanic isolation (cid:23)(cid:26)(cid:19) PWM output")


def test_removing_cid_glyphs_keeps_the_surrounding_words():
    assert clean_text("Galvanic isolation (cid:23) PWM") == "Galvanic isolation PWM"
