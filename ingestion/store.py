"""Persist extracted documents and their embedded chunks.

Inserts are batched. At ~159 ms round-trip latency to us-east-1, inserting a few
thousand chunks one statement at a time would be ten minutes of pure network wait.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

import structlog

from app.db import connection
from ingestion.chunk import Chunk

logger = structlog.get_logger()

# Rows per round trip. Large enough that latency stops dominating, small enough that
# a single failed batch is cheap to retry.
INSERT_BATCH_SIZE = 200

_INSERT_CHUNK = """
INSERT INTO chunks
    (document_id, ordinal, page_start, page_end, section_title,
     extraction, token_count, content, embedding)
VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s::vector)
"""


@dataclass(frozen=True)
class StoredDocument:
    document_id: str
    filename: str
    chunk_count: int
    skipped: bool


async def find_by_sha256(sha256: str) -> str | None:
    async with connection() as conn, conn.cursor() as cur:
        await cur.execute("SELECT id FROM documents WHERE sha256 = %s", (sha256,))
        row = await cur.fetchone()
    return str(row[0]) if row else None


async def delete_document(document_id: str) -> None:
    """Chunks go with it, via ON DELETE CASCADE."""
    async with connection() as conn, conn.cursor() as cur:
        await cur.execute("DELETE FROM documents WHERE id = %s", (document_id,))
        await conn.commit()


async def store(
    filename: str,
    sha256: str,
    page_count: int,
    chunks: Sequence[Chunk],
    embeddings: Sequence[Sequence[float]],
    force: bool = False,
) -> StoredDocument:
    """Insert a document and its chunks. Idempotent on sha256.

    Re-ingesting the same file is a no-op unless `force`, which deletes the previous
    version first. Without this, a repeated run would double the corpus and quietly
    corrupt every recall measurement taken afterwards.
    """
    if len(chunks) != len(embeddings):
        raise ValueError(f"chunk/embedding count mismatch: {len(chunks)} vs {len(embeddings)}")

    existing = await find_by_sha256(sha256)
    if existing and not force:
        logger.info("document_already_ingested", filename=filename, document_id=existing)
        return StoredDocument(existing, filename, 0, skipped=True)
    if existing:
        logger.info("document_replaced", filename=filename, document_id=existing)
        await delete_document(existing)

    async with connection() as conn:
        async with conn.cursor() as cur:
            await cur.execute(
                "INSERT INTO documents (filename, sha256, page_count, status) "
                "VALUES (%s, %s, %s, 'processing') RETURNING id",
                (filename, sha256, page_count),
            )
            document_id = str((await cur.fetchone())[0])

            rows = [
                (
                    document_id,
                    chunk.ordinal,
                    chunk.page_start,
                    chunk.page_end,
                    chunk.section_title,
                    chunk.extraction,
                    chunk.token_count,
                    chunk.content,
                    list(vector),
                )
                for chunk, vector in zip(chunks, embeddings, strict=True)
            ]

            for start in range(0, len(rows), INSERT_BATCH_SIZE):
                batch = rows[start : start + INSERT_BATCH_SIZE]
                await cur.executemany(_INSERT_CHUNK, batch)
                logger.info("inserted_chunk_batch", count=len(batch))

            await cur.execute("UPDATE documents SET status = 'ready' WHERE id = %s", (document_id,))

        await conn.commit()

    logger.info("document_stored", filename=filename, document_id=document_id, chunks=len(rows))
    return StoredDocument(document_id, filename, len(rows), skipped=False)
