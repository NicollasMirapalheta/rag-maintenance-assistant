# 02 — Architecture

## Overview

```
                        ┌──────────────────────────────┐
   PDF ──► POST /documents ──►  Ingestion pipeline      │
                        │  pdfplumber → has text?       │
                        │     no → pypdfium2 raster     │
                        │          → pytesseract OCR    │
                        │  → clean → chunk (tiktoken)   │
                        └──────────────┬────────────────┘
                                       │  batch embed (OpenAI)
                                       ▼
                    ┌──────────────────────────────────┐
                    │  PostgreSQL 18 + pgvector 0.8    │
                    │  documents / chunks(vector 1536) │
                    │  HNSW cosine index               │
                    └──────────────┬───────────────────┘
                                   │  top-k similarity
   question ──► POST /ask ─────────┤
                                   ▼
                    ┌───────────────────────────────────┐
                    │  Generation                       │
                    │  chunks → content blocks with     │
                    │           citations: enabled      │
                    │  Claude Sonnet 5 ──fail──► OpenAI │
                    └──────────────┬────────────────────┘
                                   ▼
             { answer, citations[{doc, page, quoted text}], usage, latency_ms }
                                   │
                                   ▼
                    Next.js — chat with clickable citations
```

---

## 1. Ingestion

### Per-page extraction with an OCR decision

The original plan says "detect pages without text and apply OCR". Refining the criterion: a page
with *zero* text is rare — the common case is a page with a digital header and the actual content
as a scanned image. Proposed heuristic:

```
for each page:
    text = pdfplumber.extract_text()
    if len(text.strip()) < CHAR_THRESHOLD (~100):
        img  = pypdfium2.render(page, scale=2.0)      # ~144 DPI
        text = pytesseract.image_to_string(img, lang="eng+por")
        extraction = "ocr"
    else:
        extraction = "text"
```

Store `extraction` per chunk. That enables two things worth having in the README: a metric ("X% of
the corpus came from OCR") and a testable hypothesis ("do OCR chunks retrieve worse?"). Real
analysis on your own data, not a generic claim.

**Scale 2.0 (~144 DPI)** is the balance point: 300 DPI barely improves accuracy on technical
manuals and makes OCR three to four times slower.

### Chunking

| Parameter | Value | Reason |
|---|---|---|
| Target size | **700 tokens** | Inside the plan's 500–1000 range; leaves room for 5 chunks plus prompt without approaching any limit |
| Overlap | **100 tokens (~15%)** | Prevents cutting a procedure in half at the boundary |
| Tokenizer | `tiktoken` (`cl100k_base`) | It is `text-embedding-3-small`'s tokenizer — see [00](00-stack-and-decisions.md#tokenization-two-counters-two-purposes) |
| Preferred split | paragraph → sentence → hard cut | Never split mid-word |
| Never cross | **a page boundary** | See below |

**A chunk never spans pages.** This costs a little context on procedures that continue overhead,
but guarantees every citation points at exactly one page. Since page-level citation is the
project's stated differentiator, the trade is worth it — a chunk covering pages 41–42 would
produce a citation of "41–42" and lose precision.

Required chunk metadata: `document_id`, `page_start`, `page_end` (equal, per the rule above),
`section_title` (last heading seen — heuristic on pdfplumber font size), `ordinal`, `token_count`,
`extraction`.

### Idempotency

The plan asks for a "re-runnable ingestion CLI". Implementation: `sha256` of the file with a
`UNIQUE` constraint. Re-running on the same PDF does nothing; `--force` deletes its chunks (via
`ON DELETE CASCADE`) and reindexes. One column, and it prevents corpus duplication — which
silently corrupts recall metrics.

---

## 2. Schema

```sql
CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE documents (
    id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    filename     text        NOT NULL,
    sha256       text        NOT NULL UNIQUE,
    page_count   int         NOT NULL,
    status       text        NOT NULL DEFAULT 'pending',   -- pending|processing|ready|failed
    error        text,
    created_at   timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE chunks (
    id            bigserial    PRIMARY KEY,
    document_id   uuid         NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    ordinal       int          NOT NULL,
    page_start    int          NOT NULL,
    page_end      int          NOT NULL,
    section_title text,
    extraction    text         NOT NULL,       -- 'text' | 'ocr'
    token_count   int          NOT NULL,
    content       text         NOT NULL,
    embedding     vector(1536) NOT NULL,
    created_at    timestamptz  NOT NULL DEFAULT now(),
    UNIQUE (document_id, ordinal)
);

CREATE INDEX chunks_embedding_idx ON chunks USING hnsw (embedding vector_cosine_ops);
CREATE INDEX chunks_document_id_idx ON chunks (document_id);
```

**HNSW, not IVFFlat.** IVFFlat needs existing rows to train its lists — creating the index before
ingesting produces a poor index and nobody notices. HNSW builds incrementally, has better recall,
and has no such trap. It costs more RAM during construction, which is irrelevant at this scale.

**Expected scale:** 10 manuals × ~200 pages × ~2 chunks/page ≈ **4,000 chunks**. The whole table
is about 30 MB (4,000 × 1536 × 4 bytes = 24 MB of vectors, plus text). At that size a sequential
scan would also be fast — the index is there because it is the correct decision at real scale, and
because being able to justify the choice is the point.

**Distance operator:** OpenAI embeddings are L2-normalized. With normalized vectors, cosine
distance (`<=>`) and negative inner product (`<#>`) produce identical ordering, and `<#>` is
marginally faster. Use `<=>` anyway — readability beats micro-optimization over 4,000 rows. But
**know the equivalence**; it comes up in interviews.

---

## 3. Retrieval

```sql
SELECT c.id, c.content, c.page_start, c.section_title, d.filename,
       1 - (c.embedding <=> %(q)s::vector) AS score
FROM chunks c
JOIN documents d ON d.id = c.document_id
WHERE (%(doc_ids)s::uuid[] IS NULL OR c.document_id = ANY(%(doc_ids)s))
ORDER BY c.embedding <=> %(q)s::vector
LIMIT %(k)s;
```

- `k = 5` by default, overridable per request (capped at 20).
- Optional per-document filter — a Phase 2 requirement in the plan.
- **Score floor:** if the best result scores below ~0.35, do not call the LLM at all. Return the
  "not found in the manuals" response directly. This saves an API call and makes the
  anti-hallucination rule **deterministic** instead of depending on the model obeying a prompt.
  Calibrate the threshold against the evaluation set, not by intuition.

---

## 4. Generation and citations — the differentiator

### The problem with the original plan's approach

> Plan, Phase 3: *"Mandatory citations in the answer (document + page)"*

If citations come from a prompt instruction, the model **writes** the citation — and a model that
hallucinates content also hallucinates page numbers. There is no way to verify it
programmatically, and it is exactly what the project promises to deliver.

### The better approach: native API citations

The Messages API has first-class citations. Setting `citations: {enabled: true}` on the `document`
content blocks of a request causes the response to be split into multiple `text` blocks, where
citing blocks carry a `citations` array. Each citation includes:

- `cited_text` — the **literal** span from the source
- `document_index` — which document in the request
- `document_title`
- a location, whose `type` varies: `page_location` (`start_page_number` / `end_page_number`,
  1-indexed) for PDFs, `char_location` for plain text, `content_block_location` for custom content

By passing the retrieved chunks as `document` blocks with custom content and mapping the returned
index back to the chunk's metadata (`filename` + `page_start`), a citation stops being generated
text and becomes **an API-resolved reference to a span of material you supplied**. That gives you:

1. The exact quoted span, highlightable in the UI.
2. **Testable** citations: assert in pytest that every citation resolves to a chunk that was
   actually in that query's top-k. Impossible with model-written citations.
3. A truthful README claim that citations are verified rather than generated.

### Verified payload shape

Probed against the live API rather than inferred. Each retrieved chunk is sent as:

```python
{
    "type": "document",
    "source": {"type": "content", "content": [{"type": "text", "text": sentence}, ...]},
    "title": "manual.pdf p.47 - 6.3 Coupling assembly",
    "citations": {"enabled": True},
}
```

The response comes back split into multiple `text` blocks. Blocks that make a factual claim carry
a `citations` array of `content_block_location` entries:

```json
{
  "type": "content_block_location",
  "document_index": 0,
  "start_block_index": 2,
  "end_block_index": 3,
  "cited_text": "Apply a torque of 45 N.m to the coupling bolts following a cross pattern.",
  "document_title": "manual.pdf p.47"
}
```

`document_index` is the position among the document blocks sent, which is why
`build_user_content` puts documents first and the question last — `chunks[i]` must stay aligned
with the i-th document.

### Granularity follows the blocks you send — this is the non-obvious part

Sending a chunk as **one** text block returns the **entire chunk** as `cited_text`. Too coarse to
highlight: a five-sentence chunk cited for a single torque value returns all five sentences.

Sending it as **one block per sentence** returns the individual sentence, with
`start_block_index`/`end_block_index` identifying exactly which. Measured, same chunk, same
question:

| Blocks sent | `cited_text` returned |
|---|---|
| 1 block (whole chunk) | all 5 sentences |
| 1 block per sentence | `"Apply a torque of 45 N.m…"` — just that sentence |

So `build_document` splits on sentence boundaries. The cost is a handful of extra block
delimiters per chunk; the gain is that the UI can highlight the exact sentence a claim came from,
and a test can assert a citation resolves to a chunk that was genuinely in the top-k.

The refusal path was verified in the same probe: asked a question outside the supplied documents,
the model returned `NOT_FOUND_IN_MANUALS` verbatim.

> ⚠️ **Citations are incompatible with structured outputs** (`output_config.format`) — the
> combination returns 400. Pick one. For this project **citations win**: they are the
> differentiator. Shape the JSON response in your own code from the returned blocks.

### Call configuration

```python
resp = client.messages.create(
    model="claude-sonnet-5",
    max_tokens=1024,
    thinking={"type": "disabled"},      # latency — see 00-stack-and-decisions
    system=SYSTEM_PROMPT,
    messages=[{"role": "user", "content": [
        *chunk_documents,                # each with citations: {"enabled": True}
        {"type": "text", "text": question},
    ]}],
    # no temperature — returns 400 on Sonnet 5 / Opus 4.8
)
```

### Anti-hallucination: three layers

1. **Deterministic:** the score floor, before the LLM is called (section 3).
2. **Prompt:** an explicit instruction to answer `NOT_FOUND_IN_MANUALS` when the context does not
   cover the question — no paraphrasing, no inference, no prior knowledge.
3. **Post-processing:** an affirmative answer that came back with zero citations is suspect. Log
   it, and optionally downgrade it to the refusal.

Required automated test: a question clearly outside the corpus ("what is the capital of France?")
**must** produce the refusal. It is in the plan's acceptance criteria and it is the test that
lands hardest in code review.

---

## 5. Provider fallback

The acceptance criteria ask for "at least one demonstrable reliability mechanism (provider
fallback)".

```
try: Claude Sonnet 5
  ├─ RateLimitError (429) ──────► honour retry-after → 1 retry → then OpenAI
  ├─ InternalServerError (5xx) / Overloaded (529) ──► exponential backoff, 2 attempts → OpenAI
  ├─ APIConnectionError / timeout ──────► OpenAI immediately
  ├─ BadRequestError (400) ──────► DO NOT fall back. This is your bug. Fail loudly
  └─ AuthenticationError (401) ──► DO NOT fall back. This is config. Fail loudly
```

**What separates a good fallback from a bad one: never fall back on a non-retryable error.** A 400
means the request is malformed — sending the same malformed request to another provider masks the
bug and burns credit. Stating that distinction explicitly in the README is worth more than the
existence of the fallback.

Use the SDK's typed exception classes (`anthropic.RateLimitError`, `anthropic.APIStatusError`,
`anthropic.APIConnectionError`, …) — **never** string-match on the error message.

The `provider` field must appear in the `/ask` response and in the structured log; that is how the
fallback gets *demonstrated* rather than merely claimed. For the demo, add
`POST /admin/chaos?fail_primary=true` to force a primary failure. A reviewer clicks it and watches
it work.

> Note: Anthropic does have a server-side `fallbacks` parameter, but it covers **policy refusals**
> within the Anthropic ecosystem — it is not cross-vendor. The Anthropic → OpenAI fallback is your
> own code.

---

## 6. API contract

| Method | Route | Request | Response |
|---|---|---|---|
| `POST` | `/documents` | `multipart/form-data`, `file` field (PDF) | `202` → `{document_id, filename, status:"pending"}` |
| `GET` | `/documents` | — | `{documents: [{id, filename, page_count, chunk_count, status, created_at}]}` |
| `GET` | `/documents/{id}` | — | as above, plus `error` when `status="failed"` |
| `DELETE` | `/documents/{id}` | — | `204` (cascades to chunks) |
| `POST` | `/ask` | `{question, document_ids?, top_k?}` | see below |
| `GET` | `/health` | — | `{status, database, providers:{anthropic, openai}, version}` |

`POST /ask` →

```json
{
  "answer": "Tighten to 45 N·m in a cross pattern.",
  "found": true,
  "citations": [
    {
      "document_id": "…",
      "filename": "WEG-W22-motor-manual.pdf",
      "page": 47,
      "section_title": "6.3 Coupling assembly",
      "cited_text": "Apply a torque of 45 N·m following a cross pattern.",
      "score": 0.83
    }
  ],
  "model": "claude-sonnet-5",
  "provider": "anthropic",
  "usage": {"input_tokens": 4210, "output_tokens": 118},
  "latency_ms": 1840
}
```

`found: false` with `citations: []` is the canonical "not in the manuals" response — an explicit
boolean rather than making the client parse the answer string.

`202` on upload rather than `200`: ingestion runs in `BackgroundTasks` and the client polls
`GET /documents/{id}` until `status="ready"`. A 200-page PDF with OCR takes minutes; holding an
HTTP connection open that long times out behind any proxy.

---

## 7. Frontend (Next.js)

Minimum worthwhile scope, in order:

1. Chat box, one question at a time, no persisted history.
2. Answer with **clickable inline citations** → side panel showing the highlighted `cited_text`,
   filename, and page.
3. List of indexed documents with chunk counts.
4. An honest empty state when `found: false`.

Out of scope: authentication, multi-tenancy, conversation history, browser upload (use the
ingestion CLI). The UI exists to make the RAG demoable — it is not the product.

Call the backend through a Next Route Handler (`app/api/ask/route.ts`) rather than directly from
the browser: that keeps the backend URL and any key out of the client bundle.

Frontend deploys to Vercel (free, no cold start); backend to Render or Railway. A single
`BACKEND_URL` environment variable connects them.
