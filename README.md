# Industrial Maintenance RAG Assistant

A REST API that answers technical questions about industrial equipment manuals (PDFs), grounded
strictly in the source documents, with **citations verified by the API rather than written by the
model**, and automatic fallback between LLM providers.

> **Status: in development.** Phase 0 of 7. Sections marked _pending_ will be filled with measured
> numbers, not estimates. See [docs/03-scope.md](docs/03-scope.md) for the phase plan.

---

## The problem

A maintenance technician standing in front of a failed compressor needs one number — a torque
spec, a clearance tolerance, a fault code — and it is on page 213 of a 400-page PDF that may be a
scan. Full-text search fails on paraphrase; a general-purpose chatbot invents plausible torque
values, which is worse than no answer.

This system retrieves the relevant passages and answers only from them, returning the document and
page number for every claim — and refuses explicitly when the manuals do not cover the question.

## What makes it different from a tutorial RAG

1. **Citations are verified, not generated.** The Anthropic Messages API resolves each citation to
   a literal span of the material supplied in the request. Every citation is programmatically
   traceable to a chunk that was actually retrieved — and there is a test asserting exactly that.
   A model that hallucinates content also hallucinates page numbers; prompt-written citations
   cannot be checked.
2. **Deterministic refusal.** Below a calibrated similarity threshold, the LLM is never called —
   the refusal comes from the retrieval layer. Prompt instructions are the second line of defence,
   not the first.
3. **Fallback that knows what not to retry.** A 429 or a 5xx falls through to the secondary
   provider. A 400 does not — a malformed request is a bug, and sending it to a second vendor
   masks the bug and burns credit.
4. **Measured, not asserted.** Retrieval recall against a versioned evaluation set, p50/p95
   latency, and real cost per query computed from returned token usage.

## Architecture

```
   PDF ──► POST /documents ──►  pdfplumber ──► page has text?
                                    │              │ no
                                    │              ▼
                                    │        pypdfium2 raster ──► Tesseract OCR
                                    ▼
                          chunk (700 tok, page-bounded) ──► OpenAI embeddings
                                    │
                                    ▼
                    PostgreSQL 18 + pgvector — HNSW cosine index
                                    │
   question ──► POST /ask ──────────┤ top-k
                                    ▼
                    score floor ──► below? refuse without calling the LLM
                                    │ above
                                    ▼
                    Claude Sonnet 5 with citations enabled
                                    │ 429 / 5xx / timeout
                                    ▼
                              OpenAI GPT
                                    │
                                    ▼
              { answer, citations[{file, page, quoted span}], provider, usage }
```

Design reasoning, including rejected alternatives, is in [`docs/`](docs/).

## Stack

| Layer | Choice |
|---|---|
| API | Python 3.12, FastAPI, Uvicorn |
| Vector store | PostgreSQL 18 + pgvector 0.8 (HNSW, cosine) |
| Embeddings | OpenAI `text-embedding-3-small` (1536 dims) |
| Generation | Anthropic `claude-sonnet-5` → OpenAI fallback |
| PDF / OCR | pdfplumber, pypdfium2, Tesseract |
| Frontend | Next.js 15, TypeScript |
| Tooling | uv, ruff, pytest |

**Note on embeddings:** Anthropic exposes no embeddings endpoint, so embeddings come from OpenAI
while generation runs on Claude. These two are not symmetric: generation failover happens per
request at runtime, but embedding vectors from different models are not comparable — changing the
embedding provider requires reindexing the entire corpus. That is an offline migration, not a
fallback. See [docs/00-stack-and-decisions.md](docs/00-stack-and-decisions.md).

## Running locally

Requires Python 3.12 and either Docker or a Postgres instance with pgvector.

```bash
git clone https://github.com/nicollasMirapalheta/rag-maintenance-assistant.git
cd rag-maintenance-assistant

cp .env.example .env        # fill in ANTHROPIC_API_KEY, OPENAI_API_KEY, DATABASE_URL

docker compose up -d        # Postgres + pgvector, schema applied automatically
uv sync                     # creates .venv and installs from uv.lock

uv run python -m ingestion.cli data/raw/     # index the corpus
uv run uvicorn app.main:app --reload         # http://localhost:8000/docs
```

Windows-specific setup (including Tesseract) is in
[docs/01-local-environment.md](docs/01-local-environment.md).

## API

| Method | Route | Purpose |
|---|---|---|
| `POST` | `/documents` | Upload a PDF; returns `202`, ingestion runs in the background |
| `GET` | `/documents` | List indexed documents with chunk counts and status |
| `GET` | `/documents/{id}` | Ingestion status for one document |
| `DELETE` | `/documents/{id}` | Remove a document and its chunks |
| `POST` | `/ask` | Ask a question against the corpus |
| `GET` | `/health` | Database and provider reachability |

```jsonc
// POST /ask  →  {"question": "What is the coupling bolt torque for the W22 motor?"}
{
  "answer": "Tighten to 45 N·m in a cross pattern.",
  "found": true,
  "citations": [{
    "filename": "WEG-W22-motor-manual.pdf",
    "page": 47,
    "section_title": "6.3 Coupling assembly",
    "cited_text": "Apply a torque of 45 N·m following a cross pattern.",
    "score": 0.83
  }],
  "provider": "anthropic",
  "model": "claude-sonnet-5",
  "usage": {"input_tokens": 4210, "output_tokens": 118},
  "latency_ms": 1840
}
```

When the manuals do not cover the question, `found` is `false` and `citations` is empty — an
explicit field rather than something the client has to detect by parsing prose.

Interactive OpenAPI documentation is at `/docs`.

## Metrics

_Pending — measured in Phase 5 against the evaluation set in
[`data/eval/questions.yaml`](data/eval/questions.yaml). No numbers will appear here until they are
real._

| Metric | Value |
|---|---|
| Corpus size (documents / pages / chunks) | _pending_ |
| Retrieval recall@1 / @3 / @5 | _pending_ |
| Mean reciprocal rank | _pending_ |
| `/ask` latency p50 / p95 | _pending_ |
| Cost per query | _pending_ |
| Chunks sourced from OCR | _pending_ |
| Correct-refusal rate (out-of-corpus questions) | _pending_ |

## Technical decisions

Full reasoning, including what was considered and rejected, in [`docs/`](docs/):

- [00 — Stack and decisions](docs/00-stack-and-decisions.md) — why hand-rolled RAG over LangChain,
  why `text-embedding-3-small` over `-large` (pgvector's 2000-dimension index limit), why prompt
  caching does not apply here
- [01 — Local environment](docs/01-local-environment.md) — Windows setup, OCR without poppler
- [02 — Architecture](docs/02-architecture.md) — chunking strategy, schema, retrieval, citations,
  fallback decision tree
- [03 — Scope and phases](docs/03-scope.md) — build plan and cost model
- [04 — Open decisions](docs/04-open-decisions.md) — what is settled and what is not

## License

MIT — see [LICENSE](LICENSE).
