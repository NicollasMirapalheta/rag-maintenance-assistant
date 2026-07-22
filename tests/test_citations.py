"""Tests for citation construction and resolution.

The resolution logic is pure, so it is tested against stub response objects shaped
like the real SDK blocks rather than by calling the API.
"""

from dataclasses import dataclass

from app.rag.citations import (
    SourceChunk,
    build_document,
    build_user_content,
    resolve,
)


def chunk(
    chunk_id: int = 1, page: int = 47, content: str = "First one. Second one."
) -> SourceChunk:
    return SourceChunk(
        chunk_id=chunk_id,
        document_id="doc-uuid",
        filename="manual.pdf",
        page=page,
        section_title="6.3 Coupling assembly",
        content=content,
        score=0.83,
    )


# --- Stubs shaped like the SDK's response blocks ----------------------------


@dataclass
class StubCitation:
    document_index: int
    cited_text: str


@dataclass
class StubBlock:
    type: str
    text: str = ""
    citations: list | None = None


# --- Document construction --------------------------------------------------


def test_document_enables_citations():
    assert build_document(chunk())["citations"] == {"enabled": True}


def test_document_content_is_split_into_sentence_blocks():
    """One block per sentence is what makes citations resolve to a sentence.

    Sending the chunk as a single block returns the whole chunk as cited_text,
    which is too coarse to highlight - verified against the live API.
    """
    document = build_document(chunk(content="Align the halves. Apply 45 N.m. Recheck after."))
    texts = [b["text"] for b in document["source"]["content"]]

    assert texts == ["Align the halves.", "Apply 45 N.m.", "Recheck after."]


def test_document_source_uses_the_content_type():
    source = build_document(chunk())["source"]
    assert source["type"] == "content"
    assert all(b["type"] == "text" for b in source["content"])


def test_title_carries_filename_page_and_section():
    title = build_document(chunk())["title"]
    assert "manual.pdf" in title
    assert "p.47" in title
    assert "6.3 Coupling assembly" in title


def test_title_omits_section_when_absent():
    bare = SourceChunk(1, "doc", "manual.pdf", 47, None, "Text.", 0.9)
    assert build_document(bare)["title"] == "manual.pdf p.47"


def test_heading_becomes_its_own_block_not_glued_to_the_next_sentence():
    """A heading has no terminal punctuation, so sentence splitting alone keeps it
    fused to the sentence below and every citation there opens with the heading."""
    document = build_document(chunk(content="7.1 Lubrication\n\nReplace every 4000 hours."))
    texts = [b["text"] for b in document["source"]["content"]]

    assert texts == ["7.1 Lubrication", "Replace every 4000 hours."]


def test_content_without_sentence_punctuation_still_yields_a_block():
    document = build_document(chunk(content="TORQUE SPECIFICATIONS TABLE"))
    assert document["source"]["content"] == [
        {"type": "text", "text": "TORQUE SPECIFICATIONS TABLE"}
    ]


# --- User content ordering --------------------------------------------------


def test_question_comes_after_the_documents():
    content = build_user_content([chunk(1), chunk(2)], "What torque?")

    assert [b["type"] for b in content] == ["document", "document", "text"]
    assert content[-1]["text"] == "What torque?"


def test_document_order_matches_chunk_order():
    """document_index resolution depends on this alignment holding."""
    chunks = [chunk(1, page=10), chunk(2, page=20), chunk(3, page=30)]
    content = build_user_content(chunks, "q")

    for i, c in enumerate(chunks):
        assert f"p.{c.page}" in content[i]["title"]


# --- Resolution -------------------------------------------------------------


def test_resolves_document_index_to_chunk_metadata():
    chunks = [chunk(11, page=47), chunk(22, page=51)]
    blocks = [
        StubBlock("text", "Tighten to 45 N.m.", [StubCitation(1, "Apply 45 N.m.")]),
    ]

    answer, citations = resolve(blocks, chunks)

    assert answer == "Tighten to 45 N.m."
    assert len(citations) == 1
    assert citations[0].chunk_id == 22
    assert citations[0].page == 51
    assert citations[0].cited_text == "Apply 45 N.m."


def test_concatenates_text_across_blocks():
    blocks = [StubBlock("text", "The torque is "), StubBlock("text", "45 N.m.")]
    answer, _ = resolve(blocks, [chunk()])
    assert answer == "The torque is 45 N.m."


def test_skips_empty_text_blocks():
    """The API can end a response with an empty text block - observed in practice."""
    blocks = [StubBlock("text", "Answer."), StubBlock("text", "")]
    answer, _ = resolve(blocks, [chunk()])
    assert answer == "Answer."


def test_ignores_non_text_blocks():
    blocks = [StubBlock("thinking", "internal"), StubBlock("text", "Answer.")]
    answer, _ = resolve(blocks, [chunk()])
    assert answer == "Answer."


def test_deduplicates_the_same_span_cited_twice():
    """The model often cites one sentence for two adjacent claims."""
    blocks = [
        StubBlock("text", "First claim.", [StubCitation(0, "Apply 45 N.m.")]),
        StubBlock("text", " Second claim.", [StubCitation(0, "Apply 45 N.m.")]),
    ]
    _, citations = resolve(blocks, [chunk()])
    assert len(citations) == 1


def test_keeps_distinct_spans_from_the_same_chunk():
    blocks = [
        StubBlock("text", "A.", [StubCitation(0, "Apply 45 N.m.")]),
        StubBlock("text", "B.", [StubCitation(0, "Recheck after.")]),
    ]
    _, citations = resolve(blocks, [chunk()])
    assert len(citations) == 2


def test_out_of_range_document_index_is_skipped_not_raised():
    """A malformed citation must not fail an otherwise good answer."""
    blocks = [StubBlock("text", "Answer.", [StubCitation(99, "ghost")])]

    answer, citations = resolve(blocks, [chunk()])

    assert answer == "Answer."
    assert citations == []


def test_blank_cited_text_is_skipped():
    blocks = [StubBlock("text", "Answer.", [StubCitation(0, "   ")])]
    _, citations = resolve(blocks, [chunk()])
    assert citations == []


def test_uncited_answer_resolves_to_no_citations():
    """A refusal has text but nothing to cite - it must not raise."""
    blocks = [StubBlock("text", "NOT_FOUND_IN_MANUALS")]

    answer, citations = resolve(blocks, [chunk()])

    assert answer == "NOT_FOUND_IN_MANUALS"
    assert citations == []
