# 01 — Local environment (Windows 10 Home, build 19045)

> **Hard constraint for this project: nothing installs to C:.** Every tool, cache, runtime, and
> data directory below is redirected to `D:`. This is not a preference — see the disk audit.

## Machine audit (2026-07-22)

### Present

| Tool | Version / path |
|---|---|
| Node.js | **v24.11.0** — `C:\Program Files\nodejs\node.exe` |
| npm | present (cache redirected below) |
| Git | **2.51.2.windows.1** — identity `nicollasMirapalheta` |
| WSL | `C:\WINDOWS\system32\wsl.exe` present *(installed distro: unverified)* |

### Missing

| Tool | Status |
|---|---|
| **Python** | **Absent.** The `python.exe` under `WindowsApps` is the Microsoft Store stub — it launches the Store, it is not an interpreter |
| `uv` | absent |
| `tesseract` | absent |
| `docker` | absent — and staying that way, see below |
| `gh` (GitHub CLI) | absent — optional, see the GitHub section |
| `psql` | absent — not required; Neon has a web SQL editor |

### Disk

| Drive | Free | Used |
|---|---:|---:|
| **C:** | **4.9 GB** | 113.8 GB |
| **D:** | 113.9 GB | 817.5 GB |
| **E:** | 2,426.8 GB | 1,299.3 GB |

4.9 GB free on C: is below what Windows needs for its own feature updates (8–20 GB), page file,
and restore points. Independent of this project, C: has no room to give. Everything goes to D:.

**Why D: and not E:,** despite E: having 2.4 TB free: uv creates the virtualenv by **hardlinking**
from its package cache — installing a dependency links rather than copies bytes. Hardlinks
**cannot cross volumes**. If the project sits on `D:` and the cache on `E:`, uv silently falls
back to copying: slower installs and roughly double the disk consumed. **Project and
`UV_CACHE_DIR` must be on the same drive.** D: has 113.9 GB, which is far more than the ~6 GB
this project needs.

---

## Disk budget

Measured after Phase 0, not estimated:

| Item | Location | Size | |
|---|---|---:|---|
| `uv` binary | `D:\tools\uv` | 73.3 MB | measured |
| Python 3.12.13 | `D:\tools\python` | 61.8 MB | measured |
| uv package cache | `D:\.uv-cache` | 140.6 MB | measured (61 packages) |
| Project `.venv` | project folder | 132.2 MB | measured — mostly hardlinks into the cache, so real disk use is well below the sum |
| uv Python shims | `C:\Users\mirap\.local\bin` | ~0 MB | measured — the only thing uv put on C: |
| **Phase 0 subtotal** | | **≈ 408 MB** | |
| Tesseract + `eng` + `por` | `D:\tools\tesseract` | ~150 MB | estimate |
| Source PDFs (10 manuals) | `data/raw/` | 100–400 MB | estimate |
| `node_modules` (Next.js) | `web/` | 400–700 MB | estimate |
| `.next` build + cache | `web/` | 200–500 MB | estimate |
| Git repository + history | project folder | ~100 MB | estimate |
| **Projected total** | | **≈ 1.4 – 2.3 GB** | |

That is roughly a third of the original 3.5–6 GB estimate. The gap is uv's hardlinking: packages
are linked from the shared cache into `.venv` rather than copied, so the two figures overlap
heavily instead of adding up. This is also why project and `UV_CACHE_DIR` must share a drive —
hardlinks cannot cross volumes, and uv would silently fall back to copying.

Reserve **10 GB on D:** for the project plus room to grow. C: is untouched beyond a handful of
kilobytes of shims, which are unused here (`uv run python` is used instead of a bare `python`).

---

## Decision: no local Docker; managed Postgres from day one

The original plan puts "Docker Compose with Postgres + pgvector" in Phase 0. Inverted:

| Use | Where |
|---|---|
| Day-to-day development | **Neon** (free tier, pgvector available, zero local disk) |
| `docker-compose.yml` | **Committed to the repository**, verified once, not part of the daily loop |
| Offline fallback | WSL2 + `apt install postgresql-17 postgresql-17-pgvector` |

Docker Desktop places roughly 2.5 GB on C: and cannot be cleanly relocated; the WSL2 VHDX adds
another 3–6 GB. With 4.9 GB free that is simply not available.

**This is better than a workaround, not just cheaper:**

- Development runs against the same kind of infrastructure as production — which eliminates the
  entire class of "works locally, breaks on deploy" bugs.
- The `docker-compose.yml` stays in the repository (about 15 lines). Anyone can clone and run it.
  The "knows Docker" signal is intact in the README and in the file.
- Zero WSL2 and Docker Desktop setup before the first line of code.

Supabase's free tier works identically if Neon is not preferred. Pick one.

> ⚠️ Serverless Postgres free tiers **suspend** after inactivity (Neon: ~5 minutes). The first
> query after a sleep takes a few seconds. This will contaminate the Phase 5 latency numbers —
> measure `/ask` against a warm database and state that condition in the README.

---

## Install order

Run in order; each step assumes the previous one.

### Step 0 — Disable the Microsoft Store Python stub

Without this, typing `python` keeps opening the Store even after installing the real thing.

> Settings → Apps → Advanced app settings → **App execution aliases** → turn off `python.exe`
> and `python3.exe`.

### Step 1 — Redirect every cache and install directory to D:

Persistent user-level variables. Run in a normal PowerShell window (no admin needed):

```powershell
New-Item -ItemType Directory -Force D:\.uv-cache, D:\.npm-cache, D:\tools | Out-Null

[Environment]::SetEnvironmentVariable('UV_INSTALL_DIR',        'D:\tools\uv',      'User')
[Environment]::SetEnvironmentVariable('UV_CACHE_DIR',          'D:\.uv-cache',     'User')
[Environment]::SetEnvironmentVariable('UV_PYTHON_INSTALL_DIR', 'D:\tools\python',  'User')
[Environment]::SetEnvironmentVariable('PIP_CACHE_DIR',         'D:\.uv-cache\pip', 'User')

$path = [Environment]::GetEnvironmentVariable('Path', 'User')
if ($path -notlike '*D:\tools\uv*') {
    [Environment]::SetEnvironmentVariable('Path', "$path;D:\tools\uv", 'User')
}

npm config set cache D:\.npm-cache --global
```

`UV_INSTALL_DIR` matters: uv's own binary otherwise lands in `C:\Users\mirap\.local\bin`.

**Close and reopen the terminal.** Environment variables do not propagate into sessions that are
already running.

### Step 2 — uv and Python 3.12

```powershell
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
```

Reopen the terminal, then:

```powershell
uv --version
uv python install 3.12
uv python list
```

Verify the listed path is under `D:\tools\python`. If it points at `C:\`, the Step 1 variables did
not take effect — reopen the terminal and repeat.

### Step 3 — Tesseract OCR

Official Windows installer: the **UB Mannheim** build
(`https://github.com/UB-Mannheim/tesseract/wiki`).

During installation:
- **Change the target directory to `D:\tools\tesseract`** (the default is `C:\Program Files\`).
- Under *Additional language data*, select **English** and **Portuguese**. Without the language
  data the OCR output is garbage on non-English manuals.

Then:

```powershell
[Environment]::SetEnvironmentVariable('TESSERACT_CMD', 'D:\tools\tesseract\tesseract.exe', 'User')
```

Never hardcode the path in code — read it from the environment with a PATH fallback. That is what
makes the same code run on this Windows machine and inside the Linux deployment container:

```python
# ingestion/ocr.py
import os, shutil, pytesseract

_cmd = os.getenv("TESSERACT_CMD") or shutil.which("tesseract")
if _cmd:
    pytesseract.pytesseract.tesseract_cmd = _cmd
```

Verify: `& "D:\tools\tesseract\tesseract.exe" --list-langs` should list `eng` and `por`.

### Step 4 — Database (Neon)

1. Free account at `neon.tech`, create a project on **AWS**, region **US East (N. Virginia,
   `us-east-1`)**.

   Not the nearest region to you — the nearest region to the *backend*. A `/ask` makes one
   browser-to-backend hop but several backend-to-database round trips, so app-to-database
   latency is what multiplies. Render and Railway have no South America region, and US East is
   also close to the Anthropic and OpenAI endpoints, where the real time goes (LLM call 1–2 s
   versus a single-digit-millisecond vector search).

   During development the backend runs locally in Brazil. **Measured round-trip latency to
   `us-east-1` is 159 ms median** — higher than the 120 ms first estimated. Negligible next to a
   1–2 s LLM call, but decisive for ingestion: inserting 4,000 chunks one at a time would take
   over ten minutes of pure network wait. Inserts are batched, which is the correct
   implementation regardless.

   **Neon projects are region-locked** — changing this later means a new project and a migration.

2. Copy the connection string, with the **"Connection pooling" toggle off** — you want the host
   *without* `-pooler` in it. Neon's pooler is PgBouncer in transaction mode, and psycopg3 starts
   using prepared statements automatically once a query repeats; the two break each other, and
   only under load. The backend runs its own connection pool, so Neon's is redundant here.
3. Apply `sql/schema.sql` — paste it into Neon's SQL editor, or execute it from the application
   environment. It is idempotent either way.
4. Store the string in `.env`, which is gitignored. `.env.example` with empty keys is committed.

**What Neon actually provisions:** PostgreSQL 18 (18.4 at the time of writing) with pgvector
0.8.1 — not the 17 originally assumed. The repository's `docker-compose.yml` targets
`pgvector/pgvector:pg18` to match; the schema is compatible with 17 as well.

**Windows-only trap, already handled:** psycopg's async mode cannot run on Python's default
`ProactorEventLoop`. It raises rather than degrading, so every query fails and the error message
points nowhere near the cause. `app/main.py` switches to the selector loop at import time behind
a platform check; Linux deployments are unaffected. Recorded here because the symptom is opaque.

### Step 5 — API keys

`.env` at the repository root:

```
ANTHROPIC_API_KEY=
OPENAI_API_KEY=
DATABASE_URL=
```

Create keys at `console.anthropic.com` and `platform.openai.com`.

**Set a monthly spend limit on both accounts before writing code.** A buggy ingestion loop is the
most common way to burn credit without noticing. A $10 cap covers this entire project with room
to spare — see the cost table in [03-scope.md](03-scope.md).

> Never put a key in code, in a prompt, or in a commit message. `.env` goes into `.gitignore` in
> the *first* commit, not later. A secret that reaches Git history stays there even after the
> file is cleaned.

### Step 6 — GitHub

`gh` is not installed, and installing it via `winget` would write to C:. Two options:

**A. Browser (recommended, zero install).** Create an empty repository at
`github.com/new` — no README, no `.gitignore`, no license, since the local repository already has
them — then:

```powershell
git remote add origin https://github.com/nicollasMirapalheta/<repo-name>.git
git push -u origin main
```

**B. Portable `gh` on D: (optional).** Download the `windows_amd64.zip` release from
`github.com/cli/cli/releases`, extract to `D:\tools\gh`, add `D:\tools\gh\bin` to PATH, then
`gh auth login`. Worth it only for automating issue creation per phase.

> The GitHub MCP connector is configured but unauthorized, and this session cannot run the OAuth
> flow. Authorizing it requires claude.ai connector settings or `claude mcp` in an interactive
> session. Option A above avoids the whole question.

---

## Project layout

```
D:\rag-maintenance-assistant\
├── .env                      # NOT committed
├── .env.example              # committed
├── .gitignore
├── README.md                 # English — the shop window
├── LICENSE                   # MIT
├── docker-compose.yml        # Postgres + pgvector, for anyone cloning
├── pyproject.toml            # managed by uv
├── uv.lock                   # committed
├── docs/                     # these documents
├── sql/schema.sql            # idempotent DDL
├── data/
│   ├── raw/                  # source PDFs — gitignored (large)
│   └── eval/questions.yaml   # evaluation set — committed
├── app/
│   ├── main.py               # FastAPI application
│   ├── config.py             # pydantic-settings
│   ├── db.py                 # psycopg pool + vector type registration
│   ├── schemas.py            # Pydantic request/response models
│   ├── routers/              # documents.py, ask.py, health.py
│   ├── rag/                  # embed.py, retrieve.py, generate.py, citations.py
│   └── providers/            # anthropic.py, openai.py, fallback.py
├── ingestion/
│   ├── cli.py                # re-runnable ingestion script
│   ├── extract.py            # pdfplumber
│   ├── ocr.py                # pypdfium2 + pytesseract
│   └── chunk.py              # tiktoken
├── tests/
└── web/                      # Next.js 15
```

`ingestion/` sits outside `app/` deliberately: it is an offline batch process, not request-path
code. The separation is visible in five seconds to anyone opening the repository.
