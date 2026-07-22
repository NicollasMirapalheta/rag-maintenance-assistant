"""Similarity search over indexed chunks.

Cosine distance via pgvector's `<=>`. OpenAI embeddings are L2-normalised, so
negative inner product (`<#>`) would order identically and run marginally faster;
`<=>` is used for readability, and the difference is immaterial at this scale.

`score` is similarity, not distance: 1 - distance, so higher is better and the
SCORE_FLOOR comparison reads the way you would expect.
"""

from __future__ import annotations

from collections.abc import Sequence

from app.config import settings
from app.db import connection
from app.rag.citations import SourceChunk

_SEARCH = """
SELECT c.id,
       c.document_id,
       d.filename,
       c.page_start,
       c.section_title,
       c.content,
       1 - (c.embedding <=> %(query)s::vector) AS score
FROM chunks c
JOIN documents d ON d.id = c.document_id
WHERE (%(document_ids)s::uuid[] IS NULL OR c.document_id = ANY(%(document_ids)s::uuid[]))
ORDER BY c.embedding <=> %(query)s::vector
LIMIT %(limit)s
"""


async def search(
    embedding: Sequence[float],
    top_k: int | None = None,
    document_ids: Sequence[str] | None = None,
) -> list[SourceChunk]:
    """Return the top-k most similar chunks, best first.

    `document_ids` optionally restricts the search to specific documents.
    """
    limit = top_k or settings.top_k
    params = {
        "query": list(embedding),
        "limit": limit,
        "document_ids": list(document_ids) if document_ids else None,
    }

    async with connection() as conn, conn.cursor() as cur:
        await cur.execute(_SEARCH, params)
        rows = await cur.fetchall()

    return [
        SourceChunk(
            chunk_id=row[0],
            document_id=str(row[1]),
            filename=row[2],
            page=row[3],
            section_title=row[4],
            content=row[5],
            score=float(row[6]),
        )
        for row in rows
    ]


def above_floor(chunks: Sequence[SourceChunk], floor: float | None = None) -> bool:
    """Whether the best hit clears the confidence floor.

    Below it, the answer is a refusal and the LLM is never called - deterministic
    anti-hallucination, and one fewer billable request.
    """
    threshold = settings.score_floor if floor is None else floor
    return bool(chunks) and chunks[0].score >= threshold
