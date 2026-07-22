"""Tests for the chunker.

These assert the invariants the citation guarantee depends on, not that the
function merely runs.
"""

import itertools

import pytest

from ingestion.chunk import (
    Page,
    chunk_pages,
    count_tokens,
    detect_heading,
)


def paragraph(word: str, times: int) -> str:
    """A paragraph of predictable token size (one token per repeated word)."""
    return " ".join([word] * times)


def page_of(number: int, paragraphs: list[str], extraction: str = "text") -> Page:
    return Page(number=number, text="\n\n".join(paragraphs), extraction=extraction)


# --- The page-boundary rule -------------------------------------------------


def test_chunk_never_spans_a_page_boundary():
    pages = [
        page_of(1, [paragraph("alpha", 300)]),
        page_of(2, [paragraph("bravo", 300)]),
        page_of(3, [paragraph("charlie", 300)]),
    ]
    chunks = chunk_pages(pages, target_tokens=200, overlap_tokens=40)

    assert chunks
    for chunk in chunks:
        assert chunk.page_start == chunk.page_end


def test_chunk_content_never_mixes_two_pages():
    pages = [page_of(1, [paragraph("alpha", 50)]), page_of(2, [paragraph("bravo", 50)])]
    chunks = chunk_pages(pages, target_tokens=700, overlap_tokens=100)

    for chunk in chunks:
        assert not ("alpha" in chunk.content and "bravo" in chunk.content)


# --- Token budget -----------------------------------------------------------


def test_chunks_respect_the_token_budget():
    pages = [page_of(1, [paragraph("word", 100) for _ in range(20)])]
    chunks = chunk_pages(pages, target_tokens=300, overlap_tokens=50)

    assert len(chunks) > 1
    for chunk in chunks:
        assert chunk.token_count <= 300


def test_paragraph_larger_than_the_budget_is_split():
    pages = [page_of(1, [paragraph("word", 2000)])]
    chunks = chunk_pages(pages, target_tokens=200, overlap_tokens=0)

    assert len(chunks) > 1
    for chunk in chunks:
        assert chunk.token_count <= 200


def test_reported_token_count_matches_the_content():
    pages = [page_of(1, [paragraph("word", 500)])]
    for chunk in chunk_pages(pages, target_tokens=200, overlap_tokens=30):
        assert chunk.token_count == count_tokens(chunk.content)


# --- Overlap ----------------------------------------------------------------


def test_consecutive_chunks_share_context():
    paragraphs = [f"Section body number {i}. " + paragraph("filler", 60) for i in range(12)]
    chunks = chunk_pages([page_of(1, paragraphs)], target_tokens=250, overlap_tokens=80)

    assert len(chunks) > 1
    shared = [
        any(line and line in chunks[i + 1].content for line in chunks[i].content.split("\n\n"))
        for i in range(len(chunks) - 1)
    ]
    assert any(shared), "expected at least one overlapping unit between adjacent chunks"


def test_no_chunk_is_purely_a_duplicate_of_the_previous_one():
    """Guards the bug where an overlap-only buffer got flushed as its own chunk."""
    paragraphs = [paragraph(f"w{i}", 90) for i in range(15)]
    chunks = chunk_pages([page_of(1, paragraphs)], target_tokens=200, overlap_tokens=90)

    for previous, current in itertools.pairwise(chunks):
        assert current.content not in previous.content


def test_overlap_must_be_smaller_than_target():
    with pytest.raises(ValueError, match="overlap_tokens"):
        chunk_pages([page_of(1, ["text"])], target_tokens=100, overlap_tokens=100)


def test_target_must_be_positive():
    with pytest.raises(ValueError, match="target_tokens"):
        chunk_pages([page_of(1, ["text"])], target_tokens=0)


# --- Ordering and metadata --------------------------------------------------


def test_ordinals_are_sequential_and_global_across_pages():
    pages = [page_of(n, [paragraph("word", 400)]) for n in (1, 2, 3)]
    chunks = chunk_pages(pages, target_tokens=150, overlap_tokens=20)

    assert [c.ordinal for c in chunks] == list(range(len(chunks)))


def test_pages_are_processed_in_order():
    pages = [page_of(n, [paragraph("word", 100)]) for n in (1, 2, 3)]
    numbers = [c.page_start for c in chunk_pages(pages)]

    assert numbers == sorted(numbers)


def test_extraction_flag_propagates():
    pages = [
        page_of(1, [paragraph("alpha", 50)], extraction="text"),
        page_of(2, [paragraph("bravo", 50)], extraction="ocr"),
    ]
    by_page = {c.page_start: c.extraction for c in chunk_pages(pages)}

    assert by_page[1] == "text"
    assert by_page[2] == "ocr"


def test_blank_pages_produce_no_chunks():
    pages = [page_of(1, ["   \n  "]), page_of(2, [paragraph("real", 40)])]
    chunks = chunk_pages(pages)

    assert len(chunks) == 1
    assert chunks[0].page_start == 2


def test_no_pages_produce_no_chunks():
    assert chunk_pages([]) == []


# --- Heading detection ------------------------------------------------------


@pytest.mark.parametrize(
    "line",
    ["6.3 Coupling assembly", "1 Introduction", "4.2.1 Torque specifications", "10.1. Lubrication"],
)
def test_detects_numbered_headings(line):
    assert detect_heading(line) == line.strip()


@pytest.mark.parametrize(
    "line",
    [
        "45 N.m is the specified torque for this coupling under continuous duty conditions",
        "Apply the torque in a cross pattern.",
        "",
        "   ",
    ],
)
def test_ignores_non_headings(line):
    assert detect_heading(line) is None


def test_section_title_carries_forward_to_later_pages():
    """A heading on one page still describes the next page until a new one appears."""
    pages = [
        page_of(1, ["6.3 Coupling assembly", paragraph("alpha", 40)]),
        page_of(2, [paragraph("bravo", 40)]),
        page_of(3, ["7.1 Lubrication", paragraph("charlie", 40)]),
    ]
    titles = {c.page_start: c.section_title for c in chunk_pages(pages)}

    assert titles[1] == "6.3 Coupling assembly"
    assert titles[2] == "6.3 Coupling assembly"
    assert titles[3] == "7.1 Lubrication"
