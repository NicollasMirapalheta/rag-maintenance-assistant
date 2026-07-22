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

| Item | Location | Size |
|---|---|---:|
| `uv` binary | `D:\tools\uv` | ~40 MB |
| Python 3.12 (installed by uv) | `D:\tools\python` | ~150 MB |
| uv package cache | `D:\.uv-cache` | 1.0–2.5 GB |
| Project `.venv` | project folder | 600 MB – 1.2 GB |
| Tesseract + `eng` + `por` data | `D:\tools\tesseract` | ~150 MB |
| Source PDFs (10 manuals) | `data/raw/` | 100–400 MB |
| `node_modules` (Next.js) | `web/` | 400–700 MB |
| `.next` build + cache | `web/` | 200–500 MB |
| Git repository + history | project folder | ~100 MB |
| **Total** | | **≈ 3.5 – 6 GB** |

Reserve **30 GB on D:** for the project plus caches and room to grow. Nothing touches C: beyond
what Windows and the already-installed Node.js occupy today.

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

1. Free account at `neon.tech`, create a project, pick the nearest region.
2. Copy the connection string (`postgresql://user:pass@host/db?sslmode=require`).
3. In Neon's SQL editor, run the contents of `sql/schema.sql` (it starts with
   `CREATE EXTENSION IF NOT EXISTS vector;`).
4. Store the string in `.env` — which is gitignored. `.env.example` with empty keys is committed.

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
