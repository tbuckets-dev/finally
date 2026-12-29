---
last_mapped_commit: 5a2ad152c49629faaffdda106adfca36d6d66bc5
last_mapped_at: 2026-12-29
---
<!-- refreshed: 2026-12-29 -->
# Architecture

**Analysis Date:** 2026-12-29

## Current State Summary

- **Frontend is absent from the working tree.** All 24 tracked files under `frontend/` are deleted in the working tree (the deletion is uncommitted; they still exist in git HEAD). Nothing in this document describes frontend code as present. The `Dockerfile` (stage 1 copies `frontend/`) and `docker-compose.yml` therefore cannot build as the tree stands.
- **Backend is the only implemented runtime.** `backend/app/` contains the FastAPI application, the market data subsystem, the SQLite layer, portfolio/trading/watchlist services, and LLM chat orchestration.
- **`backend/static/` does not exist.** `app/main.py` mounts static files only when `STATIC_DIR` (default `backend/static`) is a directory, so today the server serves `/api/*` only and `/` returns 404.
- **Planning documents are specs.** `CLAUDE.md`, `planning/PLAN.md`, and `planning/*.md` describe intent. Where they differ from the code, the code is described here.

## Pattern Overview

**Overall:** Layered, single-process async backend (FastAPI + asyncio) with a shared in-memory price cache fed by one background market data task. Business logic lives in `services/` and is reused by both REST routes and LLM chat actions. Persistence is a synchronous SQLite module.

**Key Characteristics:**
- One process, one event loop. Market data, snapshot, and SSE work all run as asyncio tasks in the same process (`backend/app/main.py`).
- Single user: every table row is keyed by `user_id = 'default'` (`backend/app/db/schema.py`). No authentication.
- Market data is push-based: a source writes into `PriceCache`; consumers (SSE, portfolio valuation, trade fills) read the cache and never ask the source for prices (`backend/app/market/interface.py` docstring).
- The LLM-requested actions and REST requests share one code path: `services/watchlist.py` and `services/trading.py` (`backend/app/llm/executor.py` calls them directly).
- Two interchangeable market data implementations behind one ABC, selected by environment variable (`backend/app/market/factory.py`).

## Layers

**Entry / Composition (`backend/app/main.py`):**
- Purpose: build the FastAPI app, lifespan startup/shutdown, exception-to-HTTP mapping, router registration, optional static mount.
- Location: `backend/app/main.py`
- Contains: `create_app()`, the `lifespan` context manager, `BAD_REQUEST_ERRORS` tuple, `_error_handler(status_code)`.
- Depends on: `app.db`, `app.market`, `app.routes.*`, `app.services.snapshots`, `app.config`.
- Used by: uvicorn (`CMD` in `Dockerfile` runs `app.main:app`).

**HTTP Routes (`backend/app/routes/`):**
- Purpose: parse request bodies (Pydantic), call services or `db`, return JSON.
- Location: `backend/app/routes/{health,portfolio,watchlist,chat}.py`
- Contains: `APIRouter` objects; request models `TradeRequest`, `TickerRequest`, `ChatRequest`.
- Depends on: `app.services.*`, `app.db`, `app.llm`, `request.app.state` (`cache`, `tracker`).
- Used by: FastAPI app (`main.py`).
- Note: the SSE route is not in `routes/`; it is built by `app.market.stream.create_stream_router` and mounted from `main.py`.

**Services (`backend/app/services/`):**
- Purpose: business rules shared by REST and LLM paths.
- Location: `backend/app/services/`
- Contains:
  - `trading.py`: `execute_trade()` validates side/quantity, obtains a fill price via the tracker, calls `db.apply_trade`, releases tracking, records a snapshot.
  - `watchlist.py`: `add_ticker()` (validate → DB insert → track) and `remove_ticker()` (DB delete → release tracking).
  - `portfolio.py`: `compute_portfolio(cache)` builds the `GET /api/portfolio` body; `total_value(cache)`.
  - `snapshots.py`: `record_snapshot()`, `start_snapshot_task()` (immediate snapshot, then every 30 s).
  - `errors.py`: `NotFoundError` (mapped to 404).
- Depends on: `app.db`, `app.market` (`PriceCache`, `TickerTracker`, `normalize_ticker`).
- Used by: `routes/portfolio.py`, `routes/watchlist.py`, `llm/executor.py`, `main.py` (snapshots).

**Market Data (`backend/app/market/`):**
- Purpose: produce live prices, hold them in a cache, decide which tickers are tracked, stream them over SSE.
- Location: `backend/app/market/`
- Contains: `interface.py` (ABC `MarketDataSource`), `simulator.py` (`SimulatorDataSource` + `GBMSimulator`), `massive_client.py` (`MassiveDataSource`, REST polling), `cache.py` (`PriceCache`), `models.py` (`PriceUpdate`), `tracking.py` (`TickerTracker`), `factory.py`, `stream.py` (SSE), `tickers.py` (`normalize_ticker`), `seed_prices.py`.
- Depends on: `fastapi` (stream router), `massive` SDK (Massive source), `numpy` (simulator).
- Used by: `main.py`, `services/`, `llm/prompt.py`.
- Note: the subsystem is documented as complete in `planning/MARKET_DATA_SUMMARY.md`. Its public API is re-exported from `backend/app/market/__init__.py`.

**Persistence (`backend/app/db/`):**
- Purpose: SQLite schema, seed data, connection handling, all SQL.
- Location: `backend/app/db/`
- Contains: `schema.py` (DDL `SCHEMA_SQL`, `DEFAULT_CASH`, `DEFAULT_WATCHLIST`), `connection.py` (path resolution, `connect()`, `transaction()`, `init_db()`, ISO timestamp helpers), `repository.py` (query functions, `apply_trade`, `TradeError`, `Position`).
- Depends on: stdlib `sqlite3` only.
- Used by: services, routes, `llm/service.py`, `llm/prompt.py`, `main.py` lifespan.
- Note: the module is synchronous. Calls from `async` code block the event loop for the duration of the query. The database is small and local, so this is accepted, but any new long query should be treated with this in mind.

**LLM Chat (`backend/app/llm/`):**
- Purpose: one chat turn: store user message, build prompt, call LLM (or mock), validate structured output, execute actions, store reply.
- Location: `backend/app/llm/`
- Contains: `service.py` (`handle_chat`, `get_llm_response`, `parse_response`, `FALLBACK_MESSAGE`), `client.py` (LiteLLM `acompletion`, model `openrouter/openai/gpt-oss-120b`, 30 s timeout), `prompt.py` (system prompt, portfolio context, history of 20), `schema.py` (`LLMResponse`, `TradeRequest`, `WatchlistChange` Pydantic models), `executor.py` (`execute_actions`), `mock.py` (`LLM_MOCK=true` rules).
- Depends on: `app.db`, `app.market`, `app.services`, `litellm` (imported lazily inside `client.complete`).
- Used by: `routes/chat.py`.

**Configuration (`backend/app/config.py`):**
- Purpose: load project-root `.env` (`python-dotenv`, existing env vars win), resolve `static_dir()`.
- Location: `backend/app/config.py`
- Used by: `main.py`. `db/connection.py` reads `DB_PATH` from the environment separately.

## Data Flow

### Primary Request Path: Manual Trade

1. `POST /api/portfolio/trade` parses `TradeRequest` (`backend/app/routes/portfolio.py`, `trade()`).
2. `execute_trade()` normalizes the ticker, validates side and quantity (`backend/app/services/trading.py`).
3. `TickerTracker.price_for_trade()` runs `check_exists` (validates via source), `track` (adds to source if untracked), then reads `PriceCache.get_price()` (`backend/app/market/tracking.py`). Missing price raises `PriceUnavailableError` after releasing the ticker.
4. `db.apply_trade()` runs in one `BEGIN IMMEDIATE` transaction: cash check, weighted-average cost, position upsert or delete, trade row insert (`backend/app/db/repository.py`, line 107).
5. `tracker.release()` in a `finally` untracks the ticker if it is neither on the watchlist nor held (`backend/app/market/tracking.py`).
6. `db.record_snapshot(total_value(cache))` writes a portfolio snapshot; failure is logged, not raised (`backend/app/services/trading.py`).
7. The response returns `{"trade": ..., "cash_balance": ...}`. The frontend (absent in this tree) is specified to refetch `GET /api/portfolio`.

### Primary Request Path: Chat Turn

1. `POST /api/chat` → `handle_chat(tracker, cache, message)` (`backend/app/llm/service.py`).
2. User message is stored; last 20 messages are loaded as history (`HISTORY_LIMIT`).
3. `get_llm_response()` uses `mock_completion()` when `LLM_MOCK=true`, otherwise `client.complete(build_messages(...))`. Any exception, timeout, or `ValidationError` yields `None`.
4. On `None`: a `FALLBACK_MESSAGE` assistant row with `actions=None` is stored and returned (HTTP 200).
5. On success: `execute_actions()` runs watchlist changes first, then trades, each independently, via `services/watchlist.py` and `services/trading.py` (`backend/app/llm/executor.py`).
6. The assistant row is stored with the `actions` dict (`db.add_chat_message`) and returned.

### Price Streaming Path

1. Lifespan creates the source with `create_market_data_source(cache)` and calls `source.start(sorted(tracked))` (`backend/app/main.py`).
2. The source's background asyncio task writes each tick into `PriceCache.update()`. `SimulatorDataSource` runs `GBMSimulator.step()` every 0.5 s (`backend/app/market/simulator.py`). `MassiveDataSource` polls REST via `asyncio.to_thread` (`backend/app/market/massive_client.py`).
3. `PriceCache.update()` bumps a `version` counter under a `threading.Lock` and carries `session_open` forward (`backend/app/market/cache.py`).
4. `generate_events()` in `backend/app/market/stream.py` polls the version every 0.5 s and yields `data: {ticker: PriceUpdate.to_dict()}` only when it changed. The first frame is `retry: 1000`.

### Startup Sequence

Defined in `create_app()`'s `lifespan` (`backend/app/main.py`):
1. `db.init_db()`: create schema (`CREATE TABLE IF NOT EXISTS`), set WAL mode, seed user `default` with `$10,000` and the 10 default watchlist tickers only if `users_profile` row `default` is missing (`backend/app/db/connection.py`).
2. Tracked set = `db.watchlist_tickers() | db.position_tickers()`.
3. Create and start the market source.
4. Create `TickerTracker(source, cache, is_needed=db.is_ticker_needed)` on `app.state.tracker`.
5. `start_snapshot_task(cache)`: immediate snapshot, then 30 s loop.
6. On shutdown: cancel snapshot task, then `source.stop()`.

**State Management:**
- Durable state: SQLite file at `DB_PATH` (`/app/db/finally.db` in the container; `<root>/db/finally.db` locally). Balance, positions, trades, watchlist, snapshots, chat messages.
- Volatile state: `PriceCache` (in memory, lost on restart; session open resets), the source's internal simulator or poller state, and `app.state` references.
- The frontend-side state described in `planning/PLAN.md` §10 is not present in this tree.

## Key Abstractions

**`MarketDataSource` (ABC):**
- Purpose: uniform provider contract: `start(tickers)`, `stop()`, `add_ticker()`, `remove_ticker()`, `get_tickers()`, `validate_ticker()`.
- Examples: `backend/app/market/interface.py`, `backend/app/market/simulator.py` (`SimulatorDataSource`), `backend/app/market/massive_client.py` (`MassiveDataSource`).
- Pattern: strategy selected in `create_market_data_source()` by `MASSIVE_API_KEY`. Both must be called from the event loop.

**`PriceCache` / `PriceUpdate`:**
- Purpose: single shared source of truth for latest price, previous price, session open, and version.
- Examples: `backend/app/market/cache.py`, `backend/app/market/models.py`.
- Pattern: one writer (the active source), many readers. Prices are rounded to 2 dp on write (`round(price, 2)`).

**`TickerTracker`:**
- Purpose: policy layer deciding when to start or stop tracking a ticker (tracked set = watchlist ∪ positions). It is injected with `is_needed` as a callable so `market/` does not import `app.db`.
- Examples: `backend/app/market/tracking.py`.
- Pattern: call `check_exists` → `track` → mutate DB → `release`. `release` is always called after the DB change, including after failed trades.

**Repository functions:**
- Purpose: all SQL, module-level functions (no ORM, no repository class).
- Examples: `backend/app/db/repository.py` (`apply_trade`, `add_chat_message`, `get_positions`, `record_snapshot`).
- Pattern: functions open a connection via `connect()` (reads) or `transaction()` (writes), return plain dicts or the `Position` dataclass.

**Service modules:**
- Purpose: one function per user-level action, shared by REST and LLM.
- Examples: `backend/app/services/trading.py`, `backend/app/services/watchlist.py`.
- Pattern: raise domain errors (`TradeError`, `InvalidTickerError`, `UnknownTickerError`, `PriceUnavailableError`, `NotFoundError`); `main.py` maps them to HTTP 400/404.

**Error mapping:**
- `BAD_REQUEST_ERRORS` (400): `InvalidTickerError`, `UnknownTickerError`, `PriceUnavailableError`, `TradeError`.
- `NotFoundError` (404).
- FastAPI/Pydantic validation (422) is default behavior.
- Body shape is always `{"detail": str}` via `_error_handler`.

## Entry Points

**ASGI application:**
- Location: `backend/app/main.py` (module-level `app = create_app()`).
- Triggers: `uvicorn app.main:app --host 0.0.0.0 --port 8000` (`Dockerfile` CMD), or local `uv run uvicorn app.main:app` from `backend/`.
- Responsibilities: lifespan startup/shutdown, routing, error mapping, optional static files.

**Market demo script:**
- Location: `backend/market_data_demo.py` (not part of the app package; a standalone demo of the market subsystem).

**Health check:**
- Location: `backend/app/routes/health.py`, `GET /api/health`. Used by the `Dockerfile` HEALTHCHECK and `test/docker-compose.test.yml`.

**Container and scripts:**
- `Dockerfile` (two stages; stage 1 depends on the missing `frontend/`).
- `docker-compose.yml`, `scripts/start_mac.sh`, `scripts/stop_mac.sh`, `scripts/start_windows.ps1`, `scripts/stop_windows.ps1`.

## Architectural Constraints

- **Threading:** a single asyncio event loop runs all app logic. The only thread use is `asyncio.to_thread` inside `MassiveDataSource` for the synchronous Massive SDK calls (`backend/app/market/massive_client.py`). The `PriceCache` uses a `threading.Lock` because those calls can run off-loop. SQLite access is synchronous on the loop thread.
- **Global state:** `backend/app/db/connection.py` holds module-level `_db_path`. `backend/app/config.py` and `backend/app/main.py` run side effects at import time (`load_env()`, `logging.basicConfig`, `app = create_app()`). `backend/app/llm/mock.py` reads env at call time.
- **Circular imports:** avoided by design. `market/` takes `is_needed` as a callable instead of importing `app.db`. `db/` does not import `services/` or `market/`. `services/trading.py` imports `services/portfolio.py`, which imports `app.db` and `app.market`.
- **Single-user assumption:** the `user_id` column exists but is hardcoded to `DEFAULT_USER_ID = "default"` (`backend/app/db/schema.py`).
- **Single process:** the in-memory `PriceCache` and the simulator task assume exactly one uvicorn worker. Multiple workers would each run their own market source and cache.
- **Static serving order:** the static mount is added after all API routers so `/api` takes precedence (`backend/app/main.py`).

## Anti-Patterns

### Reading the price cache directly from routes without the tracker

**What happens:** Routes and services read `request.app.state.cache` / `PriceCache` for valuation (`services/portfolio.py`), and only the tracker is allowed to change tracking.
**Why it's wrong:** Mixing tracking changes into valuation code would bypass the "watchlist ∪ positions" policy.
**Do this instead:** Mutate tracking only through `TickerTracker` (`track`, `release`), as `services/watchlist.py` and `services/trading.py` do.

### Blocking SQLite calls inside async handlers

**What happens:** `db.*` functions are synchronous and are called from `async def` routes and services (`routes/portfolio.py`, `llm/service.py`).
**Why it's wrong:** Long queries stall the event loop, including SSE and the simulator.
**Do this instead:** Keep queries short and indexed (`idx_snapshots_user_time`, `idx_chat_user_time` exist in `db/schema.py`). For heavy work, use `asyncio.to_thread` as `massive_client.py` does.

### Snapshot on the request path

**What happens:** `execute_trade` records a snapshot after every trade (`services/trading.py`) in addition to the 30 s task (`services/snapshots.py`).
**Why it's wrong:** It is intentional per `planning/PLAN.md` §7, but it means a trade has two write paths for `portfolio_snapshots`.
**Do this instead:** Keep the snapshot call wrapped in try/except as it is now, so the committed trade is not reported as failed.

## Error Handling

**Strategy:** Domain errors are raised as typed exceptions close to the rule, then converted to HTTP by handlers registered in `create_app()`.

**Patterns:**
- Validation of ticker format: `normalize_ticker()` raises `InvalidTickerError` (`backend/app/market/tickers.py`).
- Trade rules: `TradeError` from `db/repository.py`.
- Source outages: `MarketDataUnavailableError` is converted to `PriceUnavailableError` ("try again") by `TickerTracker.check_exists`.
- LLM failures: broad `except Exception` in `llm/service.py` logs and returns the fallback message; no actions run.
- Background loops (`simulator`, `snapshots`) catch exceptions per iteration so the task survives.

## Cross-Cutting Concerns

**Logging:** stdlib `logging`, configured once with `basicConfig` in `backend/app/main.py`. Modules use `logging.getLogger(__name__)`.

**Validation:** Pydantic models at the route layer (`routes/portfolio.py` `TradeRequest` with `Literal["buy","sell"]` and `Field(gt=0)`; `routes/chat.py` `ChatRequest` strips and rejects empty messages; `llm/schema.py` for LLM output). Ticker rules in `market/tickers.py`.

**Authentication:** None. Single-user, no login (`planning/PLAN.md` §1 and §11 security note).

**Configuration:** Environment variables read in `market/factory.py` (`MASSIVE_API_KEY`, `MASSIVE_POLL_INTERVAL`), `llm/client.py` and `llm/mock.py` (`OPENROUTER_API_KEY`, `LLM_MOCK`), `db/connection.py` (`DB_PATH`), `config.py` (`STATIC_DIR`). Loaded from project-root `.env` via `load_dotenv` (`backend/app/config.py`). Values are not reproduced in these documents.

---

*Architecture analysis: 2026-12-29*
