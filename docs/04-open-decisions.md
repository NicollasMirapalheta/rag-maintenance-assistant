# 04 — Decisions: settled and open

## Settled

| # | Decision | Outcome |
|---|---|---|
| 1 | Backend language | **Python 3.12 + FastAPI.** Not a choice — the role requires FastAPI |
| 2 | Frontend | **Next.js 15 in main scope**, time-boxed to 3 days (Phase 6) |
| 3 | Documentation language | **English throughout** — docs, code, commits, README. Ships with the repository |
| 4 | Disk | **Everything on D:.** C: is off-limits: 4.9 GB free, below what Windows needs for itself. No local Docker as a direct consequence |
| 5 | Database | **Neon free tier** for development; `docker-compose.yml` committed for portability |
| 6 | Embeddings | **OpenAI `text-embedding-3-small`** (1536 dims — fits pgvector's 2000-dim index limit) |
| 7 | Generation | **Claude Sonnet 5** primary, **OpenAI GPT** fallback |
| 8 | Git host | **Personal GitHub** (`nicollasMirapalheta`), repository created via browser then `git remote add` |

---

## Open

### 1. Does the job posting name LangChain explicitly?

**Why it matters:** determines whether the RAG core is hand-rolled (more transparent, fewer
dependencies, demonstrates real understanding) or routed through LangChain (matches ATS keyword
filters).

**Current position:** hand-rolled. If the posting names LangChain, add
`app/rag/chain_langchain.py` later as an adapter behind the same interface and mention both in the
README — "core hand-rolled for transparency; LangChain adapter provided" — which turns it into a
positive rather than a cost. See [00-stack-and-decisions.md § 3](00-stack-and-decisions.md#3-langchain-recommend-against--pending-confirmation).

**Reversible at any point.** Not a blocker — paste the posting text whenever convenient.

---

### 2. What language is the corpus in?

**Why it matters more than it looks:**

- If the manuals and the questions are in Portuguese, **a recruiter who does not read Portuguese
  cannot evaluate the demo** — which is the entire purpose of the project.
- It affects the Tesseract configuration and embedding quality (`text-embedding-3-small` is
  multilingual but performs better in English).

**Current position — proceeding on this assumption:** **English corpus.** There are plenty of
public English-language manuals and datasheets for motors, pumps, and compressors (Brazilian
manufacturers such as WEG publish English versions too). Keep `por` installed in Tesseract and
mention bilingual support in the README as a capability — but **the demo a recruiter clicks must
be in English.**

Say the word if the corpus should be Portuguese instead; it changes the Tesseract `lang` string
and the evaluation set, nothing structural.

---

### 3. Is there an application deadline?

**Why it matters:** the plan is 20–23 working days. If the posting closes in 10 days, the shape
changes — cut Phase 6 (frontend), reduce the corpus to 4 manuals, and the Phase 1 end-to-end
skeleton becomes the primary deliverable rather than an intermediate milestone.

**Current position:** no hard deadline; following the 7-phase plan. If the deadline is under two
weeks, say so and the phases get rewritten.

---

### 4. Hosting budget

| Option | Cost | Trade-off |
|---|---|---|
| Render free | $0 | **Suspends when idle; ~50 s cold start.** The recruiter clicks and watches a loading screen. Mitigable with a cron ping |
| Render Starter | ~$7/month | Always warm |
| Railway | ~$5/month | Always warm, simpler deploys |
| Vercel (frontend) | $0 | No cold start in any scenario |

**Current position:** Vercel for the frontend (free) plus **Railway (~$5/month)** for the backend
while actively applying, switched off afterwards. Five dollars so the link responds instantly at
the moment someone decides to evaluate you is the best value in the whole project. If it must be
$0: Render free + a 10-minute cron ping + an honest note in the README about the cold start.

**Not needed until Phase 7.** No rush.

---

## Note on session integrations

Several MCP connectors (GitHub, Linear, Notion, Slack, Jira, …) are configured but **not
authorized**, and this session cannot run the OAuth flow. Authorizing them requires claude.ai
connector settings, or `claude mcp` in an interactive session.

This does not block anything: the `gh` CLI is not installed either, so the repository gets created
in the browser and pushed with plain `git` — which is already installed and configured. See
[01-local-environment.md § Step 6](01-local-environment.md#step-6--github).
