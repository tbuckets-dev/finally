---
last_mapped_commit: 5a2ad152c49629faaffdda106adfca36d6d66bc5
last_mapped_at: 2026-12-29
---
# Technology Stack

**Analysis Date:** 2026-12-29

**Repo state:** The `frontend/` directory is currently absent from the working tree. Its 24 tracked files are deleted but the deletion is uncommitted, so they remain in git HEAD. This document describes only the working tree. Nothing under `frontend/` is present, and the Next.js stack described in `planning/PLAN.md` is planned, not implemented.

## Languages

**Primary:**
- Python 3.12+ - entire implemented application: `backend/app/` (FastAPI server, market data, database, LLM integration). `backend/pyproject.toml` sets `requires-python = ">=3.12"`.

**Secondary:**
- TypeScript - Playwright E2E tests only: `test/e2e/*.spec.ts`, `test/e2e/helpers.ts`, `test/playwright.config.ts`, `test/tsconfig.json`.
- SQL (SQLite dialect) - schema DDL in `backend/app/db/schema.py`.
- Bash / PowerShell - container start/stop wrappers in `scripts/`.

## Runtime

**Environment:**
- CPython 3.12 (container image `python:3.12-slim`, stage 2 of `Dockerfile`).
- Node 22 is referenced only by Dockerfile stage 1 (`node:22-slim`), which builds `frontend/`. That stage cannot succeed while `frontend/` is absent.
- Node is used locally for the E2E suite; `test/package.json` has no engines pin.

**Package Managers:**
- `uv` (Astral) for Python - `backend/pyproject.toml` with `backend/uv.lock` (lockfile version 1). Container pins `uv` 0.12 via `COPY --from=ghcr.io/astral-sh/uv:0.12` and installs with `uv sync --frozen --no-dev`.
- Build backend: `hatchling` (`[build-system]` in `backend/pyproject.toml`; wheel packages `app`).
- npm for `test/` - `test/package-lock.json` present; `test/` uses `npm ci` in its compose runner.
- Lockfiles: Python present (`backend/uv.lock`); npm present for `test/` only.

## Frameworks

**Core (implemented):**
- FastAPI >=0.115.0 (lock: 0.128.7) - HTTP API, lifespan startup/shutdown, SSE via `StreamingResponse`. Entry point `app.main:app` (`backend/app/main.py`).
- Uvicorn >=0.32.0 with `[standard]` extras (lock: 0.40.0) - ASGI server, started by the Dockerfile `CMD`.
- Pydantic >=2.12.5 (lock: 2.12.5) - request/response models (`backend/app/routes/chat.py`) and LLM structured-output schema (`backend/app/llm/schema.py`).
- Starlette `StaticFiles` (via FastAPI) - serves the static frontend mount at `/` when `static/` exists (`backend/app/main.py`).

**Testing:**
- pytest >=8.3.0 (lock: 9.0.2) with pytest-asyncio >=0.24.0 (`asyncio_mode = "auto"`), pytest-cov >=5.0.0 - configured in `backend/pyproject.toml` under `[tool.pytest.ini_options]`. Tests live in `backend/tests/`.
- httpx >=0.27.0 (lock: 0.29.0) - dev dependency, used by FastAPI test client.
- Playwright `@playwright/test` 1.66.0 (`test/package.json`) - E2E runner, config `test/playwright.config.ts`, Chromium only, serial single worker, base URL `BASE_URL` (default `http://localhost:8000`).
- TypeScript ^5.7.0 and `@types/node` ^22.10.0 - devDependencies in `test/package.json`.

**Build/Dev:**
- Ruff >=0.7.0 (lock: 0.15.0) - lint and format. Config in `backend/pyproject.toml` `[tool.ruff]`: line-length 100, target py312, rules E, F, I, N, W (E501 ignored).
- Hatchling - Python build backend.
- Docker multi-stage build - `Dockerfile`.
- Docker Compose - `docker-compose.yml` (app service, named volume `finally-data`), `test/docker-compose.test.yml` (app with `LLM_MOCK=true` on tmpfs DB, plus `mcr.microsoft.com/playwright:v1.66.0-noble` runner).

## Key Dependencies

**Critical (runtime, from `backend/pyproject.toml`):**
- `litellm` >=1.114.0 (lock: 1.114.0) - LLM client. `backend/app/llm/client.py` imports `acompletion` lazily and calls model `openrouter/openai/gpt-oss-120b` with `extra_body={"provider": {"order": ["cerebras"]}}`, `response_format=LLMResponse`, `reasoning_effort="low"`, 30 s timeout.
- `massive` >=1.0.0 (lock: 2.2.0) - Massive (formerly Polygon.io) Python SDK. `backend/app/market/massive_client.py` imports `RESTClient`, `massive.exceptions.BadResponse`, `massive.rest.models` (`SnapshotMarketType`, `TickerSnapshot`). Only used when `MASSIVE_API_KEY` is set.
- `numpy` >=2.0.0 (lock: 2.4.2) - used by the GBM simulator, `backend/app/market/simulator.py`.
- `python-dotenv` >=1.2.4 (lock: 1.2.4) - loads the project-root `.env` in `backend/app/config.py` (`override=False`).
- `rich` >=13.0.0 (lock: 14.3.2) - declared dependency; no import found under `backend/app/` (only usage, if any, is in `backend/market_data_demo.py`).
- `fastapi`, `uvicorn[standard]`, `pydantic` - see Core above.

**Infrastructure:**
- `sqlite3` - Python standard library. No ORM. Connection helper in `backend/app/db/connection.py` (autocommit mode, `PRAGMA foreign_keys = ON`, `busy_timeout` 30000, `BEGIN IMMEDIATE` for writes).
- `zoneinfo` / `datetime.UTC` - standard library, used for market-hours logic in the Massive client.

**Not present:** No Node.js frontend dependencies (no `frontend/package.json`), no Tailwind, no Lightweight Charts, no Recharts, no Vitest in the working tree.

## Configuration

**Environment variables (names only; values are never read or recorded here):**
- `OPENROUTER_API_KEY` - required for real LLM chat. Read through LiteLLM's OpenRouter provider; not referenced directly in `backend/app/`.
- `MASSIVE_API_KEY` - if non-blank, `backend/app/market/factory.py` selects `MassiveDataSource`; otherwise `SimulatorDataSource`.
- `MASSIVE_POLL_INTERVAL` - parsed in `backend/app/market/factory.py`; default 15.0 s; ignored if empty, non-numeric, non-finite, or <= 0.
- `LLM_MOCK` - `backend/app/llm/mock.py` treats the value `true` (case-insensitive) as mock mode, read at call time.
- `DB_PATH` - `backend/app/db/connection.py`; default `<project root>/db/finally.db` locally, set to `/app/db/finally.db` by the Dockerfile.
- `STATIC_DIR` - `backend/app/config.py`; default `backend/static`; set to `/app/static` in the Dockerfile.
- `BASE_URL` - E2E tests only (`test/playwright.config.ts`).

**Env file handling:**
- `.env.example` (committed) lists the variables above with blank or placeholder values.
- `.env` exists or may exist at the project root; it is gitignored (`.gitignore`). It is not read by this analysis. Locally, `backend/app/config.py` loads it; in Docker it is passed with `--env-file` or compose `env_file:` (optional, `required: false`) and is excluded from the build context by `.dockerignore`.

**Build configuration:**
- `backend/pyproject.toml` - project metadata, dependencies, build system, pytest, ruff, coverage.
- `backend/uv.lock` - pinned Python dependency graph.
- `Dockerfile` - two stages: `node:22-slim` frontend build (currently non-functional, see repo state) and `python:3.12-slim` runtime. Creates non-root user `finally` (uid 1000), `VOLUME ["/app/db"]`, `EXPOSE 8000`, HEALTHCHECK against `/api/health`, `CMD uvicorn app.main:app --host 0.0.0.0 --port 8000`.
- `.dockerignore` - excludes `.git`, `.github`, `.claude`, `.env*` (except `.env.example`), `backend/tests`, `planning/`, `test/`, `db/`.
- `test/tsconfig.json`, `test/playwright.config.ts` - E2E build and run config.
- `.claude/settings.json` - Claude Code plugin settings (`playwright`, `context7`, `frontend-design` plugins enabled). Not an application config.
- `.claude/skills/cerebras/SKILL.md` - project skill documenting the LiteLLM/OpenRouter/Cerebras call pattern.

**Frontend build configuration:** None in the working tree (`frontend/` absent).

## Platform Requirements

**Development:**
- Python 3.12+ and `uv` for backend work (`cd backend && uv sync --dev`, `uv run pytest`, `uv run ruff check .`).
- Node.js and npm for `test/` (Playwright 1.66.0) and for the frontend once it is restored.
- Docker Desktop (macOS/Windows) or Docker Engine for the container path. Start scripts: `scripts/start_mac.sh`, `scripts/start_windows.ps1`, plus matching stop scripts.
- Chromium is installed through `npm run install:browsers` in `test/`.

**Production / deployment target:**
- Single container image `finally` built from the root `Dockerfile`, serving HTTP on port 8000.
- SQLite file persisted via volume mount at `/app/db`.
- No cloud provider configuration is present in the repo (no Terraform, no `deploy/` directory). `planning/PLAN.md` lists AWS App Runner, Render, or any container platform as targets; none is configured.

**Current build status:** `docker build` will fail at `COPY frontend/ ./` in stage 1 because `frontend/` is absent from the working tree. The backend itself is runnable without a container via `uv run uvicorn app.main:app` from `backend/`; with `frontend/` absent, `static/` will not exist and the root route will not be served.

---

*Stack analysis: 2026-12-29*
