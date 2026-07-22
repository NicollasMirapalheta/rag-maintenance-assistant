# 03 — Scope and phases

Divergences from `Plano_Projeto_1_Assistente_RAG_Industrial.md` and the replanning they imply.
Where this document is silent, the original plan stands.

---

## Corrections to the original plan

| # | Original plan | Correction | Impact |
|---|---|---|---|
| 1 | "Anthropic and OpenAI SDKs (**embeddings** + generation)" | Anthropic has **no** embeddings endpoint. OpenAI (or Voyage) for embeddings; Anthropic for generation only | High — reshapes the multi-provider design |
| 2 | "Mandatory citations in the answer" via prompt | Use the Messages API's **native citations** → verifiable, testable citations | High — this is the project's differentiator |
| 3 | "Docker Compose with Postgres + pgvector" in Phase 0 | Neon/Supabase for development; `docker-compose.yml` committed but not part of the daily loop | Medium — only 4.9 GB free on C: |
| 4 | LangChain for orchestration | Hand-rolled core; LangChain only if the job posting names it | Medium — still open |
| 5 | Next.js UI under "Extras (if time permits)" | **Promoted to main scope**, time-boxed to 3 days | Medium — it is what makes the project clickable |
| 6 | Chunking "~500–1,000 tokens with overlap" | 700 ± 100 overlap, **never crossing a page boundary** | Low — citation precision |
| 7 | Index "ivfflat or hnsw" | HNSW, settled. IVFFlat needs data to train | Low |
| 8 | Phases sequential by layer | Insert a **vertical slice** (end-to-end skeleton) before going deep | High — see below |
| 9 | (absent) | Score floor before the LLM call: deterministic anti-hallucination | Low effort, good signal |
| 10 | (absent) | Spend limits on both API accounts before the first line of code | Low effort, prevents accidents |

---

## The structural change: vertical slice first

The original plan is sequential by layer: full ingestion (days 1–5) → embeddings (6–8) → RAG
(9–14) → API (15–18) → quality (19–24). That means **the first working `/ask` lands around day
15**.

Concrete risk: this is being built during a job search. If it stalls in week three — another
interview, a Windows OCR bug, life — the result is an ingestion pipeline and no demo.

**Counter-proposal:** a deliberately shallow end-to-end skeleton working by **day 4**, then deepen
each layer. From day 4 onward there is always something that runs and can be shown.

Useful side effect: commits distribute naturally across the weeks — which is itself an acceptance
criterion ("commits spread out, not a single dump").

---

## Current status

Last updated after the citations module landed. Seven commits, 44 tests passing.

| Phase | State | Notes |
|---|---|---|
| 0 — Setup | **Done** | uv, Python 3.12, 64 deps locked, CI config, Neon live, `/health` green |
| 1 — Vertical slice | **~40%** | Chunker and citations built; blocked on an embedding provider |
| 2 — Real ingestion | **~25%** | Chunker done; extraction, OCR and CLI not started |
| 3 — Citations | **~60%** | Core module built and verified against the live API; needs wiring and the score floor |
| 4 — Reliability & API | **~10%** | `/health` only |
| 5 — Evaluation | Not started | |
| 6 — Frontend | Not started | |
| 7 — Deploy | Not started | |

Work has run deeper than the phase order, deliberately: whatever was unblocked got built. That
puts Phase 3 — the hard part, and the differentiator — largely ahead of Phase 1's plumbing.

**Built and tested:** `app/config.py`, `app/main.py`, `ingestion/chunk.py` (23 tests),
`app/rag/citations.py` (17 tests), `sql/schema.sql` applied and verified.

**Not started:** `app/db.py`, `ingestion/extract.py`, `ingestion/ocr.py`, `ingestion/cli.py`,
`app/rag/embed.py`, `app/rag/retrieve.py`, `app/rag/generate.py`, `app/routers/`, frontend, deploy.

**Blocking:** an embeddings provider (see [04-open-decisions.md](04-open-decisions.md)), one source
PDF, and the GitHub repository.

## Revised phases

### Phase 0 — Setup *(1 day)*
- [ ] Public GitHub repository, MIT license, initial README in English
- [ ] Environment per [01-local-environment.md](01-local-environment.md): uv, Python 3.12, ruff, folder layout — **everything on D:**
- [ ] Neon project created, `CREATE EXTENSION vector`, `sql/schema.sql` applied
- [ ] `.env.example` committed, `.env` gitignored **in the first commit**
- [ ] **Monthly spend limit** set on the Anthropic and OpenAI accounts
- [ ] `docker-compose.yml` written and verified once (portability for anyone cloning)

**Done when:** `uv run python -c "import app"` succeeds and `GET /health` returns `200` with the
database connected.

### Phase 1 — Vertical slice *(2–3 days)* ← **new**
A thin path through the entire system. No OCR, no error handling, no optimization.
- [ ] **One** PDF with a text layer, ingested by a direct script
- [ ] Naive fixed-token chunking
- [ ] Embeddings via OpenAI, written to pgvector
- [ ] `POST /ask` → top-k search → prompt → Claude Sonnet 5 → plain-text answer
- [ ] One integration test that asks a real question and gets a plausible answer

**Done when:** `curl -X POST /ask -d '{"question":"..."}'` returns a correct answer grounded in
the PDF. **At this point the project exists.** Everything after this is depth.

### Phase 2 — Real ingestion *(3–4 days)*
- [ ] Gather 8–10 public manuals/datasheets (motors, pumps, compressors) — see
      [04-open-decisions.md](04-open-decisions.md) on corpus language
- [ ] Per-page extraction with pdfplumber; detection of pages without text
- [ ] OCR: pypdfium2 (raster) → pytesseract (`eng+por`), path from `TESSERACT_CMD`
- [ ] Chunking with metadata: page, section title, ordinal, `extraction`
- [ ] Re-runnable, idempotent CLI (`sha256` unique, `--force` flag)
- [ ] `POST /documents` with `BackgroundTasks` and status polling

**Done when:** `uv run python -m ingestion.cli data/raw/` runs twice in a row without duplicating
anything, and the full corpus is indexed.

### Phase 3 — Citations and anti-hallucination *(3–4 days)* ← **the heart of the project**
- [ ] Move generation to `document` blocks with `citations: {enabled: true}`
- [ ] Map returned citations back to `filename` + `page`
- [ ] Score floor (`< 0.35` → refuse without calling the LLM); calibrate against the eval set
- [ ] Anti-hallucination prompt with a canonical refusal response
- [ ] Tests: (a) every citation resolves to a chunk that was in the top-k; (b) an out-of-corpus
      question returns `found: false`

**Done when:** every citation in a response is programmatically traceable to a real chunk.

### Phase 4 — Reliability and API *(3 days)*
- [ ] Anthropic → OpenAI fallback per the decision tree in [02-architecture.md](02-architecture.md#5-provider-fallback)
- [ ] **No** fallback on 400/401 — fail loudly
- [ ] Complete Pydantic schemas, error handlers, structured JSON logging (structlog)
- [ ] Chaos endpoint to demonstrate the fallback
- [ ] Reviewed OpenAPI: titles, descriptions, examples on every field
- [ ] `GET /health` checking the database **and** both providers

**Done when:** flipping the chaos flag kills the primary provider and `/ask` keeps answering, with
`provider: "openai"` in the response.

### Phase 5 — Evaluation and metrics *(3 days)*
- [ ] `data/eval/questions.yaml`: 15–20 questions with expected document and page
- [ ] Evaluation script measuring retrieval **recall@1 / @3 / @5** and **MRR**
- [ ] `/ask` p50/p95 latency (warm database — the free tier suspends; state the condition)
- [ ] Real cost per query, computed from returned `usage`, not estimated
- [ ] Unit tests: chunking (boundaries, overlap, never crosses a page), retrieval, fallback
- [ ] CI on GitHub Actions: ruff + pytest on every push

**Done when:** `uv run python -m eval` prints a table of numbers that can be pasted into the README
unedited.

### Phase 6 — Frontend *(3 days, time-boxed)* ← **promoted from "extras"**
- [ ] Next.js 15, single-turn chat
- [ ] Clickable inline citations → panel with highlighted `cited_text`, filename, page
- [ ] List of indexed documents
- [ ] Honest empty state for `found: false`
- [ ] Route Handler as proxy (backend URL and keys out of the client bundle)

**The time-box is real.** Past three days, freeze whatever exists and go back to the README.

### Phase 7 — Deploy and README *(2 days)*
- [ ] Backend containerized, deployed to Render or Railway
- [ ] Frontend on Vercel
- [ ] Database: the same Neon instance used in development — no migration, no surprises
- [ ] Production smoke test
- [ ] **Final README:** problem statement, architecture diagram, how to run, measured metrics,
      technical decisions with reasoning (including the rejected ones)

**Total: 20–23 working days** — within the original plan's 3–4 week part-time estimate.

---

## API cost estimate

Arithmetic, not guesswork. Assumptions: 10 manuals × ~200 pages × ~600 tokens/page ≈ 1.2M corpus
tokens; each `/ask` uses 5 chunks of 700 tokens plus system prompt and question ≈ 4,050 input
tokens and ~200 output tokens.

| Item | Calculation | Cost |
|---|---|---:|
| Ingestion embeddings (once) | 1.2M tok × $0.02/1M | **$0.02** |
| Re-ingestion during development (~20×) | 20 × $0.02 | **$0.48** |
| Query embeddings | ~700 queries × 20 tok | **< $0.01** |
| Generation — Sonnet 5 (promo $2/$10) | (4,050 × $2 + 200 × $10) / 1M = $0.0101/query | |
| ↳ 700 queries (dev + eval + demo) | 700 × $0.0101 | **$7.07** |
| **Project total** | | **≈ $8** |

Realistic range with slack: **$5–15**. Once published, a recruiter asking 20 questions costs
**$0.20**.

**Set a $10/month cap on both accounts.** Not frugality — it is the guard against a buggy
ingestion loop, the classic way to burn credit while asleep. Sonnet 5's promotional price runs
through **2026-08-31**; after that the same work costs about 1.5× ($3/$15). Even if the project
slips into September, it is still pocket change.

Downgrading to `claude-haiku-4-5` ($1/$5) would roughly halve this, but it is not worth it — the
difference in faithfulness to the provided context matters more than $4.

---

## Metrics to publish in the README

Measured numbers, not adjectives. This table is the first thing a technical reviewer looks for:

| Metric | How it is measured |
|---|---|
| Recall@1 / @3 / @5 | Fraction of eval questions whose correct chunk appears in the top-k |
| MRR | Mean of 1/(rank of the first correct chunk) |
| `/ask` latency p50 / p95 | Server-side, warm database, N ≥ 50 |
| Cost per query | From returned `usage` × the price table |
| OCR coverage | % of chunks with `extraction = 'ocr'` |
| Correct-refusal rate | % of out-of-corpus questions returning `found: false` |
| Corpus size | Documents, pages, chunks, vector dimensions |
