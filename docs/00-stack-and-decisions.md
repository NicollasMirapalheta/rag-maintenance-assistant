# 00 — Stack and technical decisions

## Summary

| Layer | Choice | One-line reason |
|---|---|---|
| Backend | **Python 3.12** | The role requires FastAPI; Python is not a choice here |
| API | **FastAPI + Uvicorn** | Explicit job requirement |
| Frontend | **Next.js 15 (App Router) + TypeScript** | Plays to existing strength, makes the project demoable |
| Database | **PostgreSQL 17 + pgvector 0.8** | Satisfies "relational databases / SQL" and the vector store with one piece of infrastructure |
| Embeddings | **OpenAI `text-embedding-3-small`** | Anthropic has **no** embeddings endpoint (see below) |
| Generation | **Claude Sonnet 5** (primary) → **OpenAI GPT** (fallback) | Multi-provider fallback is an acceptance criterion |
| Package manager | **uv** | Fast, single binary, deterministic lockfile, installs Python itself |
| PDF | **pdfplumber** (text) + **pypdfium2** (raster) + **pytesseract** (OCR) | See "Why not pdf2image" below |
| Tests | **pytest + pytest-asyncio + httpx** | Standard for FastAPI |
| Lint/format | **ruff** | One binary replaces flake8 + isort + black |
| Containers | **Docker Compose** (committed, not used day to day) | See [01-local-environment.md](01-local-environment.md) |

---

## 1. Language

### Backend: Python 3.12 — settled

The point of this project is to map to a job posting that asks for **FastAPI**, **RAG**, and
**LLM SDK integration**. Rewriting it in Node/TypeScript would ship the same product and
**none** of the signal the role is looking for. Python stays.

**Why 3.12 and not 3.13:** 3.13 works, but 3.12 has broader pre-built wheel coverage across the
PDF/OCR ecosystem (`pdfplumber`, `pillow`, `pytesseract`, `psycopg[binary]`). On Windows, a
package without a wheel means compiling with MSVC Build Tools — a ~6 GB install. 3.12 avoids
that entirely.

**Why not 3.11:** no reason to lag; 3.12 has been stable long enough.

### Frontend: TypeScript + Next.js 15

The original plan filed the UI under "Extras (only if there is time left)". It is **in the main
scope**, time-boxed to three days:

- A link a recruiter can click and talk to is worth more than any README.
- It is the fastest part of the build for this developer, so the marginal cost is low.
- Streaming answers with clickable citations is a real visual differentiator.

**Next.js rather than Vite** because: server-side route handlers keep the backend URL and any
key out of the browser bundle, SSE streaming is native, and Vercel deploys are free with no
cold start. A Vite SPA would need a separate proxy or would expose the backend directly.

---

## 2. The error in the original plan: Anthropic embeddings

> Original plan, line 14: *"Anthropic and OpenAI SDKs (**embeddings** + generation)"*

**The Anthropic API exposes no embeddings endpoint.** The endpoint catalogue — `/v1/messages`,
`/v1/messages/batches`, `/v1/files`, `/v1/models`, `/v1/messages/count_tokens` — contains
nothing for embeddings. Anthropic's own guidance is to use a third-party provider; historically
Voyage AI.

This changes the shape of the multi-provider story.

| Stage | Provider | Fallback |
|---|---|---|
| Embeddings (ingestion + query) | OpenAI `text-embedding-3-small` | Voyage `voyage-3` *(optional; requires full reindex — see below)* |
| Answer generation | Anthropic Claude Sonnet 5 | OpenAI GPT |

**The embedding fallback trap:** vectors from different models are **not comparable**. If the
corpus was indexed with `text-embedding-3-small` (1536 dims), queries must use the same model —
switching providers mid-flight requires reindexing everything. Therefore:

- **Generation fallback:** real, per-request, at runtime. This is what the acceptance criterion
  is asking for.
- **Embedding fallback:** retry with backoff against the same provider only. Changing models is
  an offline maintenance operation, not a fallback.

**Document this distinction in the README.** It shows the difference was understood rather than
glossed over, and it is exactly the kind of detail that separates candidates.

### Why `text-embedding-3-small` and not `-large`

`text-embedding-3-large` produces 3072 dimensions. **pgvector's HNSW and IVFFlat indexes support
at most 2000 dimensions** for the `vector` type. With `-large` there are only bad options: use
OpenAI's `dimensions` parameter to truncate, migrate to `halfvec` (indexable up to 4000 dims), or
run without an index.

`text-embedding-3-small`: 1536 dims (fits HNSW), roughly 6× cheaper, and the retrieval-quality
difference on technical manuals is marginal. Easy call.

---

## 3. LangChain: recommend **against** — pending confirmation

The original plan lists LangChain for orchestration. The counter-argument:

**Against using it:**
- The core of what LangChain would do here — `embed(query) → similarity search → build prompt →
  call LLM → parse citations` — is roughly 150 lines of plain Python. Writing it **demonstrates**
  an understanding of RAG. Hiding it behind `RetrievalQA.from_chain_type()` demonstrates the
  ability to follow a tutorial.
- Dependency weight: `langchain` plus `langchain-community` plus integrations pulls hundreds of
  megabytes and dozens of transitive packages.
- API churn: LangChain breaks signatures between minor versions regularly. A portfolio repository
  that no longer runs in six months is worse than no repository.
- **Payload control:** Anthropic's native citations feature (see
  [02-architecture.md](02-architecture.md)) requires assembling content blocks by hand. A wrapper
  gets in the way.

**For using it:**
- If the job posting names LangChain explicitly, ATS filters and technical screeners will look
  for the word.

**Decision:** hand-rolled core using the `anthropic` and `openai` SDKs directly. **If** the
posting requires LangChain, add `app/rag/chain_langchain.py` later as an alternative
implementation behind the same interface, and mention both in the README — "core hand-rolled for
transparency; LangChain adapter provided". That turns it into a positive rather than a cost.

→ Still open in [04-open-decisions.md](04-open-decisions.md).

---

## 4. Models and pricing (cached 2026-06-24)

| Model | Exact ID | Context | Input $/1M | Output $/1M |
|---|---|---|---|---|
| Claude Sonnet 5 | `claude-sonnet-5` | 1M | $3.00 (**$2.00 promo through 2026-08-31**) | $15.00 (**$10.00 promo**) |
| Claude Haiku 4.5 | `claude-haiku-4-5` | 200K | $1.00 | $5.00 |
| Claude Opus 4.8 | `claude-opus-4-8` | 1M | $5.00 | $25.00 |

**Choice: `claude-sonnet-5` as the primary model for `/ask`.** Near-Opus quality on factual and
agentic work, a 1M context window that will never be a constraint here, and promotional pricing
through August 2026 that makes the development phase effectively free.

`claude-haiku-4-5` is a **rate-limit degradation tier**, not an error fallback — worth one line
in the README explaining the difference between the two concepts.

> ⚠️ **Use the model ID strings exactly as written.** They are complete — never append a date
> suffix (`claude-sonnet-5`, never `claude-sonnet-5-20260101`). An invented ID returns 404.

### API traps that will return HTTP 400

These break precisely the code every RAG tutorial teaches:

| Tutorial pattern | What happens | Correct |
|---|---|---|
| `temperature=0` | **400** — `temperature`/`top_p`/`top_k` were removed on Opus 4.8/4.7, and non-default values are rejected on Sonnet 5 | Omit it. Steer with the prompt (`temperature=0` never guaranteed identical output anyway) |
| `thinking={"type":"enabled","budget_tokens":N}` | **400** — removed | `thinking={"type":"adaptive"}` or `{"type":"disabled"}` |
| Assistant-turn prefill at the end of `messages` | **400** | `output_config={"format": {...}}` or a system-prompt instruction |
| `output_format=...` on `messages.create()` | Deprecated | `output_config={"format": {...}}` |

**For the `/ask` endpoint specifically:** set `thinking={"type": "disabled"}`. On Sonnet 5,
**omitting the `thinking` field turns adaptive thinking on by default** — which spends reasoning
tokens and adds seconds of latency. Since average latency gets published in the README (Phase 5),
turning it off explicitly is the right call. Adaptive is reserved for an optional "deep" mode.

### Prompt caching: **not worth it here**

The minimum cacheable prefix is 2048–4096 tokens depending on the model. A RAG system prompt is
roughly 400–800 tokens, and the retrieved context **changes on every query** — there is no stable
prefix large enough. Enabling `cache_control` would only pay the write premium (~1.25×) and never
produce a read. **Skip it.** Mentioning in the README that it was evaluated and why it does not
apply is worth more than using it incorrectly.

---

## 5. Tooling

| Tool | Target version | Purpose | Note |
|---|---|---|---|
| `uv` | latest | Virtualenv + resolution + lock | Replaces pip/poetry/pyenv; installs Python too |
| `ruff` | 0.8+ | Lint + format | `ruff check --fix` and `ruff format` |
| `pytest` | 8.x | Tests | Plus `pytest-asyncio`, `pytest-cov` |
| `httpx` | 0.28+ | HTTP client + async FastAPI test client | |
| `pydantic` | 2.x | Request/response schemas | Already a FastAPI dependency |
| `pydantic-settings` | 2.x | Typed `.env` loading | Avoids `os.environ` scattered across modules |
| `psycopg` | 3.x (`[binary,pool]`) | Postgres driver | **Not** `psycopg2` — v3 has native async |
| `pgvector` (Python package) | 0.3+ | Adapts the `vector` type for psycopg | |
| `pdfplumber` | 0.11+ | Text, layout and table extraction | |
| `pypdfium2` | 4.x | Rasterize a page to an image for OCR | See below |
| `pytesseract` | 0.3.x | Tesseract wrapper | Requires the external binary |
| `tiktoken` | 0.8+ | Token counting for chunking | See below |
| `anthropic` | latest | Claude SDK | |
| `openai` | latest | Embeddings + generation fallback | |
| `structlog` | 24.x | Structured JSON logging | Phase 4 requirement |
| `alembic` | 1.x | Migrations | Optional; an idempotent `schema.sql` is enough at this size |

### Why **not** `pdf2image` + poppler

`pdf2image` is the usual way to rasterize a PDF before OCR, but it depends on **poppler**
binaries, which on Windows means downloading from an unofficial repository, extracting manually,
and adding to PATH. It is the number-one source of "works on my machine" in Windows OCR projects,
and it breaks the Linux deployment unless the path is parameterized.

`pypdfium2` is a plain `pip install`, no external binary, permissive license (BSD-3/Apache), and
does the same job. **PyMuPDF (`fitz`)** would also work and is excellent, but it is AGPL — for a
public portfolio repository, avoid the licensing conversation entirely.

### Tokenization: two counters, two purposes

A subtle point worth putting in the README:

- **For chunking → use `tiktoken`.** Chunks feed the **OpenAI** embedding model
  (`text-embedding-3-small`, 8191-token limit). `tiktoken` is that model's correct tokenizer.
- **For the final prompt budget → use Anthropic's `client.messages.count_tokens()`.** `tiktoken`
  undercounts Claude tokens by roughly 15–20% on ordinary prose, and considerably more on code.

Using `tiktoken` to estimate Claude cost is a common mistake. Getting it right and explaining why
is cheap, strong signal.

---

## 6. Alternatives considered and rejected

| Alternative | Why not |
|---|---|
| Qdrant / Weaviate / Chroma | The role asks for **relational databases / SQL**. pgvector satisfies both requirements with one system, and it is what most companies actually run |
| Local embeddings (`sentence-transformers`) | Pulls PyTorch: 2.5–3 GB of disk, more with CUDA. Bad trade given the disk situation, and `text-embedding-3-small` is better quality |
| Poetry | uv resolves faster, installs its own Python, and has a deterministic lockfile. Poetry adds nothing here |
| Django / Flask | The role says FastAPI |
| Vite + SPA | See the frontend section — would need a separate proxy or would expose the backend |
| LangGraph | Only justified with a genuine multi-step flow. Stays a real "extra", after the linear flow works |
| Celery / RQ for ingestion | Overkill for 10 PDFs. FastAPI `BackgroundTasks` plus a status column on `documents` covers it, with less infrastructure for a reviewer to parse |

---

## 7. What to call out specifically (for the public README)

Five things that separate this from any RAG tutorial and should be **explicit** in the README:

1. **Citations verified by the API**, not written by the model — see [02-architecture.md](02-architecture.md).
2. **The generation-fallback vs. embedding-reindex distinction**, explained.
3. **Measured metrics**: retrieval recall@k against a versioned evaluation set, `/ask` p50/p95
   latency, real cost per query in dollars.
4. **A tested anti-hallucination rule**, not just a promised one: an automated test that asks a
   question outside the corpus and asserts an explicit refusal.
5. **Technical decisions with the reasoning** — including the rejected ones (prompt caching,
   local embeddings, LangChain). Technical reviewers read that section first.
