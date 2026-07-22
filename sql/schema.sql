-- Industrial Maintenance RAG Assistant — schema
-- Idempotent: safe to run repeatedly. See docs/02-architecture.md for the reasoning.

CREATE EXTENSION IF NOT EXISTS vector;

-- ---------------------------------------------------------------------------
-- documents: one row per ingested PDF.
-- `sha256` is UNIQUE so the ingestion CLI is idempotent — re-running on the
-- same file is a no-op instead of duplicating the corpus (which would silently
-- corrupt the recall metrics).
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS documents (
    id           uuid        PRIMARY KEY DEFAULT gen_random_uuid(),
    filename     text        NOT NULL,
    sha256       text        NOT NULL UNIQUE,
    page_count   int         NOT NULL,
    status       text        NOT NULL DEFAULT 'pending'
                             CHECK (status IN ('pending', 'processing', 'ready', 'failed')),
    error        text,
    created_at   timestamptz NOT NULL DEFAULT now()
);

-- ---------------------------------------------------------------------------
-- chunks: retrievable units.
--
-- A chunk NEVER spans a page boundary (page_start = page_end), so every
-- citation resolves to exactly one page. Page-level citation is the project's
-- differentiator; a chunk covering pages 41-42 would produce "41-42" and lose
-- that precision.
--
-- vector(1536) = OpenAI text-embedding-3-small. Chosen over -large (3072)
-- because pgvector's HNSW index supports at most 2000 dimensions.
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS chunks (
    id            bigserial    PRIMARY KEY,
    document_id   uuid         NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    ordinal       int          NOT NULL,
    page_start    int          NOT NULL,
    page_end      int          NOT NULL,
    section_title text,
    extraction    text         NOT NULL CHECK (extraction IN ('text', 'ocr')),
    token_count   int          NOT NULL,
    content       text         NOT NULL,
    embedding     vector(1536) NOT NULL,
    created_at    timestamptz  NOT NULL DEFAULT now(),
    UNIQUE (document_id, ordinal)
);

-- HNSW rather than IVFFlat: IVFFlat needs existing rows to train its lists, so
-- building it on an empty table yields a poor index and nobody notices. HNSW
-- builds incrementally and has better recall.
CREATE INDEX IF NOT EXISTS chunks_embedding_idx
    ON chunks USING hnsw (embedding vector_cosine_ops);

CREATE INDEX IF NOT EXISTS chunks_document_id_idx
    ON chunks (document_id);
