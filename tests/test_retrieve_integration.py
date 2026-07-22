"""End-to-end retrieval against the real database, using synthetic vectors.

Deliberately does not call an embedding API. Hand-built unit vectors make the
expected cosine similarities exact arithmetic rather than an approximation, so a
failure here means the storage or query is wrong, not that a model drifted.

Marked `integration`: needs a live DATABASE_URL, so CI skips it.
"""

import uuid

import pytest

from app.config import settings
from app.db import close_pool, connection, open_pool
from app.rag.retrieve import above_floor, search

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not settings.database_url, reason="DATABASE_URL not configured"),
]

DIMS = 1536
ROOT_HALF = 0.7071067811865476

# Unit vectors with known angles between them. Cosine similarity of unit vectors is
# just the dot product, so the expected scores below are exact:
#   A . A = 1.0     A . C = 0.7071     A . B = 0.0
VEC_A = [1.0, 0.0] + [0.0] * (DIMS - 2)
VEC_B = [0.0, 1.0] + [0.0] * (DIMS - 2)
VEC_C = [ROOT_HALF, ROOT_HALF] + [0.0] * (DIMS - 2)

TEST_SHA = "test-sha-retrieval-fixture"


@pytest.fixture
async def seeded():
    """Insert a document with three known chunks; remove it afterwards."""
    await open_pool()
    document_id = str(uuid.uuid4())

    async with connection() as conn, conn.cursor() as cur:
        await cur.execute("DELETE FROM documents WHERE sha256 = %s", (TEST_SHA,))
        await cur.execute(
            "INSERT INTO documents (id, filename, sha256, page_count, status) "
            "VALUES (%s, %s, %s, %s, 'ready')",
            (document_id, "fixture-manual.pdf", TEST_SHA, 3),
        )
        await cur.executemany(
            "INSERT INTO chunks (document_id, ordinal, page_start, page_end, section_title,"
            " extraction, token_count, content, embedding)"
            " VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s::vector)",
            [
                (document_id, 0, 10, 10, "6.3 Coupling", "text", 5, "chunk A", VEC_A),
                (document_id, 1, 20, 20, "7.1 Lubrication", "text", 5, "chunk B", VEC_B),
                (document_id, 2, 30, 30, None, "ocr", 5, "chunk C", VEC_C),
            ],
        )
        await conn.commit()

    yield document_id

    async with connection() as conn, conn.cursor() as cur:
        await cur.execute("DELETE FROM documents WHERE sha256 = %s", (TEST_SHA,))
        await conn.commit()
    await close_pool()


async def test_orders_by_cosine_similarity(seeded):
    results = await search(VEC_A, top_k=3, document_ids=[seeded])

    assert [c.content for c in results] == ["chunk A", "chunk C", "chunk B"]


async def test_scores_match_the_expected_geometry(seeded):
    results = await search(VEC_A, top_k=3, document_ids=[seeded])

    assert results[0].score == pytest.approx(1.0, abs=1e-6)
    assert results[1].score == pytest.approx(ROOT_HALF, abs=1e-6)
    assert results[2].score == pytest.approx(0.0, abs=1e-6)


async def test_returns_metadata_a_citation_needs(seeded):
    top = (await search(VEC_A, top_k=1, document_ids=[seeded]))[0]

    assert top.filename == "fixture-manual.pdf"
    assert top.page == 10
    assert top.section_title == "6.3 Coupling"
    assert top.document_id == seeded
    assert isinstance(top.chunk_id, int)


async def test_top_k_limits_the_result_count(seeded):
    assert len(await search(VEC_A, top_k=2, document_ids=[seeded])) == 2


async def test_document_filter_excludes_other_documents(seeded):
    unrelated = str(uuid.uuid4())
    assert await search(VEC_A, top_k=5, document_ids=[unrelated]) == []


async def test_null_document_filter_searches_everything(seeded):
    """The NULL branch of the filter must not silently return nothing."""
    results = await search(VEC_A, top_k=5, document_ids=None)

    assert any(c.document_id == seeded for c in results)


async def test_score_floor_accepts_a_close_match(seeded):
    results = await search(VEC_A, top_k=3, document_ids=[seeded])
    assert above_floor(results, floor=0.35) is True


async def test_score_floor_rejects_a_distant_match(seeded):
    """Querying orthogonal to everything must fall below the floor and refuse."""
    orthogonal = [0.0, 0.0, 1.0] + [0.0] * (DIMS - 3)
    results = await search(orthogonal, top_k=3, document_ids=[seeded])

    assert results, "expected rows back - the floor decides, not the query"
    assert above_floor(results, floor=0.35) is False


async def test_score_floor_rejects_empty_results():
    assert above_floor([], floor=0.35) is False
