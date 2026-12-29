---
last_mapped_commit: 5a2ad152c49629faaffdda106adfca36d6d66bc5
last_mapped_at: 2026-12-29
---
# Codebase Structure

**Analysis Date:** 2026-12-29

## Current State

- `frontend/` is **absent from the working tree**. All 24 tracked files there are deleted, uncommitted; they remain in git HEAD. This map does not treat them as present, and they were not restored.
- Consequences in the current tree: `Dockerfile` stage 1 (`COPY frontend/...`) and `docker-compose.yml` build will fail; `backend/static/` does not exist, so `/` is not served.
- `.github/workflows/` contains Claude GitHub workflows only; there is no CI test workflow in the tree.

## Directory Layout

```
finally/                          # project root (F:/Git/finally)
├── backend/                      # FastAPI uv project (Python 3.12); implemented
│   ├── app/                      # Python package "app"
│   │   ├── main.py               # ASGI app factory, lifespan, error handlers
│   │   ├── config.py             # .env loading, static_dir()
│   │   ├── db/                   # SQLite schema, seed, connection, repository
│   │   ├── llm/                  # Chat orchestration, LiteLLM client, mock, prompt, schema
│   │   ├── market/               # Market data subsystem (complete)
│   │   ├── routes/               # HTTP routers: health, portfolio, watchlist, chat
│   │   └── services/             # Trading, watchlist, portfolio valuation, snapshots
│   ├── tests/                    # pytest suite (mirrors app/ layout)
│   ├── pyproject.toml            # deps, ruff, pytest, coverage config
│   ├── uv.lock
│   ├── market_data_demo.py       # standalone market demo script
│   ├── CLAUDE.md                 # backend developer guide (market API)
│   └── README.md
├── frontend/                     # ABSENT in working tree (deleted, uncommitted)
├── planning/                     # Agent-facing specs and design docs
│   ├── PLAN.md                   # master spec
│   ├── MARKET_DATA_DESIGN.md, MARKET_DATA_SUMMARY.md, MARKET_INTERFACE.md,
│   │   MARKET_SIMULATOR.md, MASSIVE_API.md, REVIEW.md, TEAM_CONTRACTS.md
│   └── archive/                  # superseded market data design docs
├── test/                         # Playwright E2E infra (no spec runs possible without frontend)
│   ├── e2e/                      # 6 spec files + helpers.ts
│   ├── docker-compose.test.yml
│   ├── playwright.config.ts, package.json, package-lock.json, tsconfig.json, README.md
├── scripts/                      # start/stop wrappers for Docker (mac + windows)
├── db/                           # runtime volume mount point; holds .gitkeep only
├── .claude/                      # Claude Code settings and project skill (cerebras)
├── .github/workflows/            # claude.yml, claude-code-review.yml
├── CLAUDE.md                     # project instructions for agents
├── Dockerfile                    # multi-stage: node (frontend) -> python runtime
├── docker-compose.yml
├── .dockerignore
├── .gitignore
├── .env.example                  # committed env template (do not copy secrets into docs)
├── README.md
└── LICENSE
```

Note: `.env` may exist locally (gitignored). Only its existence is noted here; its contents are not read.

## Directory Purposes

**`backend/app/` (package root):**
- Purpose: all server code. Imported as `app.*`.
- Contains: `main.py`, `config.py`, and the subpackages below.
- Key files: `backend/app/main.py` (entry point), `backend/app/config.py`.

**`backend/app/db/`:**
- Purpose: persistence.
- Contains: `schema.py` (DDL string, `DEFAULT_USER_ID`, `DEFAULT_CASH`, `DEFAULT_WATCHLIST`), `connection.py` (`init_db`, `connect`, `transaction`, `format_ts`, `now_iso`, `new_id`), `repository.py` (query functions and `apply_trade`), `__init__.py` (re-exports).
- Key files: `backend/app/db/repository.py`, `backend/app/db/schema.py`.

**`backend/app/llm/`:**
- Purpose: LLM chat turn.
- Contains: `service.py`, `client.py`, `prompt.py`, `schema.py`, `executor.py`, `mock.py`, `__init__.py` (exports `handle_chat`).
- Key files: `backend/app/llm/service.py`, `backend/app/llm/executor.py`.

**`backend/app/market/`:**
- Purpose: market data subsystem (complete per `planning/MARKET_DATA_SUMMARY.md`).
- Contains: `interface.py`, `simulator.py`, `massive_client.py`, `cache.py`, `models.py`, `tracking.py`, `factory.py`, `stream.py`, `tickers.py`, `seed_prices.py`, `__init__.py` (public API).
- Key files: `backend/app/market/factory.py`, `backend/app/market/tracking.py`, `backend/app/market/stream.py`.

**`backend/app/routes/`:**
- Purpose: HTTP routers. Each module exports `router`.
- Contains: `health.py`, `portfolio.py` (`/api/portfolio`, `/api/portfolio/trade`, `/api/portfolio/history`), `watchlist.py` (`/api/watchlist`), `chat.py` (`/api/chat`).
- Note: SSE (`/api/stream/prices`) is defined in `market/stream.py`, not here.

**`backend/app/services/`:**
- Purpose: use-case logic shared by routes and LLM.
- Contains: `trading.py`, `watchlist.py`, `portfolio.py`, `snapshots.py`, `errors.py`.

**`backend/tests/`:**
- Purpose: backend pytest suite. Subfolders mirror app packages: `api/`, `db/`, `llm/`, `market/`, `services/`.
- Contains: `conftest.py` (root), per-folder `conftest.py` in `db/` and `llm/`, and `test_*.py` modules.
- Key files: `backend/tests/api/test_routes.py`, `backend/tests/llm/test_service.py`, `backend/tests/market/test_simulator.py`, `backend/tests/db/test_db.py`, `backend/tests/services/test_services.py`.
- Note: the `planning/PLAN.md` §12 frontend unit tests and the `frontend/` Vitest setup do not exist in this tree.

**`planning/`:**
- Purpose: project-wide specs; agents coordinate through these files.
- Contains: markdown only. `PLAN.md` is the master spec; `TEAM_CONTRACTS.md` is referenced by `backend/app/db/__init__.py`.
- Generated: No. Committed: Yes.

**`test/`:**
- Purpose: Playwright E2E tests and the Docker stack that runs them (`test/docker-compose.test.yml`, which runs the app with `LLM_MOCK=true` and a tmpfs DB).
- Contains: `e2e/01-fresh-start.spec.ts` through `e2e/06-sse-resilience.spec.ts`, `e2e/helpers.ts`, `playwright.config.ts`.
- Note: these specs target UI behavior that depends on the absent `frontend/`.

**`scripts/`:**
- Purpose: Docker lifecycle wrappers. `start_mac.sh` / `stop_mac.sh` for POSIX, `start_windows.ps1` / `stop_windows.ps1` for PowerShell.

**`db/`:**
- Purpose: runtime volume mount target (`/app/db` in container). `finally.db` (+ `-wal`, `-shm`) is created here at runtime and is gitignored. Only `.gitkeep` is tracked.
- Generated: Yes (at runtime). Committed: directory only.

**`.claude/`:**
- Purpose: Claude Code project config. `settings.json` enables plugins; `skills/cerebras/SKILL.md` documents the LiteLLM/OpenRouter/Cerebras call pattern used by `backend/app/llm/client.py`.

## Key File Locations

**Entry Points:**
- `backend/app/main.py`: ASGI `app`, lifespan wiring.
- `Dockerfile`: container build and `CMD uvicorn app.main:app`.

**Configuration:**
- `backend/pyproject.toml`: dependencies, ruff (line length 100, rules E/F/I/N/W), pytest (`asyncio_mode = "auto"`), coverage.
- `backend/app/config.py`: `.env` loading and `static_dir()`.
- `.env.example`: variable template.
- `docker-compose.yml`: service `app`, volume `finally-data`, port 8000.

**Core Logic:**
- `backend/app/services/trading.py`: trade execution.
- `backend/app/db/repository.py`: `apply_trade` and all SQL.
- `backend/app/market/tracking.py`: tracked-ticker policy.
- `backend/app/llm/service.py`: chat turn.

**Testing:**
- `backend/tests/`: pytest suite (run from `backend/`).
- `test/e2e/`: Playwright specs (run via `test/docker-compose.test.yml`).

## Naming Conventions

**Files:**
- Python modules: `snake_case.py` (e.g., `massive_client.py`, `stream.py`).
- Tests: `test_<subject>.py` under `backend/tests/<area>/`.
- Playwright specs: `NN-kebab-name.spec.ts` (e.g., `01-fresh-start.spec.ts`) under `test/e2e/`.
- Planning docs: `UPPER_SNAKE.md` under `planning/`.
- Scripts: `start_<os>.<ext>` / `stop_<os>.<ext>`.

**Directories:**
- Python packages: lowercase single words (`db`, `llm`, `market`, `routes`, `services`).
- Test directories mirror app packages.

**Code identifiers (observed):**
- Routers: module-level `router = APIRouter(...)`.
- Pydantic request models: `<Thing>Request` (`TradeRequest`, `TickerRequest`, `ChatRequest`); LLM output models: `LLMResponse`, `TradeRequest`, `WatchlistChange` in `llm/schema.py`.
- Errors: `<Thing>Error` (`TradeError`, `InvalidTickerError`, `UnknownTickerError`, `PriceUnavailableError`, `NotFoundError`).
- Service functions: verbs (`execute_trade`, `add_ticker`, `remove_ticker`, `compute_portfolio`, `record_snapshot`).
- Constants: `UPPER_SNAKE` (`DEFAULT_CASH`, `FALLBACK_MESSAGE`, `MODEL`, `TIMEOUT_SECONDS`, `BAD_REQUEST_ERRORS`).

## Where to Add New Code

**New REST endpoint:**
- Router: add to the matching file in `backend/app/routes/` (or a new module exporting `router`), then `app.include_router(...)` in `create_app()` in `backend/app/main.py`. Register before the static mount.
- Business rule: put it in `backend/app/services/` so the LLM executor can reuse it.
- Storage: add a query function to `backend/app/db/repository.py` and re-export it in `backend/app/db/__init__.py`.
- Tests: `backend/tests/api/test_routes.py` (HTTP shape) and `backend/tests/services/test_services.py` (rules).

**New database table or column:**
- Add DDL to `SCHEMA_SQL` in `backend/app/db/schema.py` (uses `CREATE TABLE IF NOT EXISTS`; there is no migration tool). Existing databases will not gain new columns automatically.
- Tests: `backend/tests/db/test_db.py`.

**New market data provider:**
- Subclass `MarketDataSource` in `backend/app/market/` (follow `simulator.py` / `massive_client.py`), wire it in `backend/app/market/factory.py`, export from `backend/app/market/__init__.py`.
- Tests: `backend/tests/market/test_contract.py` covers interface conformance; add provider tests alongside `test_simulator*.py` / `test_massive*.py`.

**New LLM action type:**
- Schema: `backend/app/llm/schema.py`. Prompt: `backend/app/llm/prompt.py`. Execution: `backend/app/llm/executor.py` must call the same service function the REST route uses. Mock rules: `backend/app/llm/mock.py`.
- Tests: `backend/tests/llm/`.

**New service-layer logic:**
- `backend/app/services/<name>.py`. Raise domain errors from `app.db`, `app.market`, or `services/errors.py`; they map to HTTP automatically via `main.py`.

**Frontend (when restored or rebuilt):**
- Planned location per `planning/PLAN.md` §4: `frontend/` (Next.js, static export). It does not exist in this tree. Before creating it, confirm with the user whether the deleted HEAD files should be restored or replaced, since `Dockerfile` expects `frontend/package.json`, `frontend/package-lock.json`, and `frontend/out`.

**Utilities:**
- Shared backend helpers: `backend/app/db/connection.py` (timestamps, IDs), `backend/app/market/tickers.py` (ticker normalization). No general `utils` package exists.

**E2E tests:**
- `test/e2e/` as `NN-name.spec.ts`; shared helpers in `test/e2e/helpers.ts`.

## Special Directories

**`db/`:**
- Purpose: SQLite runtime file location.
- Generated: Yes (`finally.db`, WAL/SHM files). Committed: only `db/.gitkeep`.

**`backend/static/` (not present):**
- Purpose: built frontend copied in at Docker build time (`Dockerfile` stage 2) or placed manually for local serving. Path can be overridden by `STATIC_DIR`.
- Generated: Yes. Committed: No (gitignored). Currently absent.

**`frontend/out/` (not present):**
- Purpose: Next.js static export output, produced by stage 1 of the `Dockerfile`. Gitignored.

**`backend/.venv/`, `.venv/` (uv-managed, when present):**
- Purpose: Python virtualenv. Generated: Yes. Committed: No.

**`test/node_modules/`, `test-results/`, `playwright-report/`:**
- Generated test artifacts, gitignored.

**`.planning/codebase/`:**
- Purpose: this analysis output (consumed by `/gsd-plan-phase` and `/gsd-execute-phase`).

---

*Structure analysis: 2026-12-29*
