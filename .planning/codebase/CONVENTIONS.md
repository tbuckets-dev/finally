---
last_mapped_commit: 5a2ad152c49629faaffdda106adfca36d6d66bc5
last_mapped_at: 2026-12-29
---
# Coding Conventions

**Analysis Date:** 2026-12-29

## Scope and Current State

- The working tree contains the **backend** (`backend/`), the **E2E tests** (`test/`), Docker/scripts, and planning docs. The **frontend is absent**: all 24 tracked files under `frontend/` are deleted in the working tree (uncommitted deletion; they still exist in git HEAD). There is no `frontend/` directory on disk. Frontend conventions below are therefore not observable; only the `data-testid` contract that the E2E tests depend on is described (see Frontend Contract at the end).
- `Dockerfile` still references `frontend/` (`COPY frontend/...`, `node:22-slim` build stage), so an image build currently fails until the frontend is restored.
- Everything below is verified by reading `backend/app/**`, `backend/tests/**`, and `test/**`.

## Naming Patterns

**Files (Python):**
- `snake_case.py` throughout: `backend/app/market/massive_client.py`, `backend/app/llm/executor.py`, `backend/app/services/snapshots.py`.
- Test files: `test_<subject>.py` under `backend/tests/<area>/`, mirroring the `app/` subpackages (`tests/market`, `tests/db`, `tests/llm`, `tests/api`, `tests/services`).
- Each subpackage has an `__init__.py` (including `backend/tests/*/__init__.py`).

**Files (E2E):**
- Numbered, kebab-case spec files: `test/e2e/01-fresh-start.spec.ts` ... `06-sse-resilience.spec.ts`. Numbering controls run order (the suite is serial, `workers: 1`).
- Shared helpers in `test/e2e/helpers.ts`.

**Functions and variables (Python):**
- `snake_case` functions: `execute_trade` (`backend/app/services/trading.py`), `watchlist_tickers`, `apply_trade` (`backend/app/db/repository.py`).
- Private helpers prefixed with a single underscore: `_clean`, `_fmt_qty`, `_open`, `_resolve_path`, `_chat_row`, `_error_handler`, `_RULES`, `_DEFAULT`, `_db_path`, `_EPS`.
- Module constants: `UPPER_SNAKE_CASE`: `MIN_QUANTITY`, `DEFAULT_CASH`, `SIDES`, `BAD_REQUEST_ERRORS`, `FALLBACK_MESSAGE`, `PROJECT_ROOT`.
- Class-level constants: `DEFAULT_DT` on `GBMSimulator` (`backend/app/market/simulator.py`).

**Types and classes:**
- `PascalCase`: `PriceCache`, `TickerTracker`, `MarketDataSource`, `TradeError`, `NotFoundError`, `LLMResponse`, `Position`.
- Exceptions end in `Error`: `InvalidTickerError`, `UnknownTickerError`, `PriceUnavailableError`, `MarketDataUnavailableError`, `TradeError`.
- Dataclasses are used for value objects: `@dataclass(frozen=True)` for `Position` (`backend/app/db/repository.py`) and `PriceUpdate` (`backend/app/market/models.py`).
- Pydantic `BaseModel` for HTTP request bodies (see Route Layer).

**Identifiers in JSON and the database:**
- JSON keys and DB columns are `snake_case` (`cash_balance`, `avg_cost`, `recorded_at`, `previous_price`), matching PLAN.md §8.
- Tickers are always normalized to uppercase, trimmed (`normalize_ticker` in `backend/app/market/tickers.py`; `_clean` in `repository.py`).

**Frontend / E2E test identifiers:**
- `data-testid` values are kebab-case with a dynamic suffix: `price-AAPL`, `watchlist-row-AAPL`, `position-qty-MSFT`, `chat-message` with `data-role="user|assistant"`, `chat-action` with `data-kind="trade|watchlist"`.

## Code Style

**Python formatting and linting:**
- Tool: `ruff` (declared in `backend/pyproject.toml` under `[project.optional-dependencies] dev`). No formatter other than ruff is configured; there is no black config.
- Settings (`backend/pyproject.toml`):
  - `line-length = 100`, `target-version = "py312"`
  - Lint rules selected: `E`, `F`, `I`, `N`, `W`. `E501` (line length) is ignored, so lines may exceed 100 but should stay close to it.
- Lint command: `uv run --extra dev ruff check app/ tests/` (from `backend/CLAUDE.md`).
- Python `>=3.12` is required. Use `X | None` unions, builtin generics (`list[str]`, `dict[str, float]`), and `datetime.UTC`.

**Module preamble (observed in nearly every module):**
```python
"""One-line module docstring, often citing the PLAN section, e.g. 'Portfolio routes (PLAN.md §8).'"""

from __future__ import annotations

import ...
```
- Every module starts with a docstring and `from __future__ import annotations` (see `backend/app/main.py`, `backend/app/routes/portfolio.py`, `backend/app/db/repository.py`).
- Imports are grouped: stdlib, third-party (`fastapi`, `pydantic`, `dotenv`), then first-party (`from app import db`, `from app.market import ...`), then relative (`from .cache import PriceCache`, `from . import client`). Ruff `I` enforces ordering.

**Frontend style:** Not observable (frontend absent). `frontend/` is documented in PLAN.md as TypeScript + Next.js + Tailwind; the root `frontend/.gitignore`, `eslint.config.mjs`, and `tsconfig.json` exist only in HEAD.

**TypeScript (E2E, `test/`):**
- `test/tsconfig.json` with `typecheck` script `tsc --noEmit` (`test/package.json`).
- Single quotes, semicolons, 2-space indentation, trailing commas in multi-line literals (see `test/e2e/helpers.ts`).
- Exported helpers are plain `export async function` declarations; constants are `export const SCREAMING_CASE`.

## Import Organization

**Order (Python):**
1. `from __future__ import annotations`
2. Standard library
3. Third-party packages
4. First-party `app` imports (absolute, e.g. `from app.market import PriceCache`)
5. Package-relative imports (`from .portfolio import total_value`, `from . import client`)

**Path aliases:** None. Python uses absolute `app.*` imports from the `backend/` root. Package `__init__.py` files re-export public names so callers import from the package: `from app.market import PriceCache, TickerTracker` (`backend/app/market/__init__.py`), `from app.db import TradeError` (`backend/app/db/__init__.py`).

**Module boundary rule:** `app.market` must not import `app.db`. `TickerTracker` receives the DB policy as a callable (`is_needed=db.is_ticker_needed`) so the market package stays policy-free (`backend/app/market/tracking.py`). Wiring happens in `backend/app/main.py`.

## Error Handling

**Layered, typed exceptions mapped to HTTP status in one place.**

- Domain/business exceptions are plain classes, each owned by the layer that raises it:
  - `backend/app/db/repository.py`: `TradeError(ValueError)` for business-rule failures (insufficient cash/shares, invalid side/qty/price).
  - `backend/app/market/tickers.py`: `InvalidTickerError`.
  - `backend/app/market/tracking.py`: `UnknownTickerError`, `PriceUnavailableError`.
  - `backend/app/market/interface.py`: `MarketDataUnavailableError` (transient; "try again").
  - `backend/app/services/errors.py`: `NotFoundError` (HTTP 404).
- Mapping happens only in `backend/app/main.py`:
  ```python
  BAD_REQUEST_ERRORS = (InvalidTickerError, UnknownTickerError, PriceUnavailableError, TradeError)
  for exc_type in BAD_REQUEST_ERRORS:
      app.add_exception_handler(exc_type, _error_handler(400))
  app.add_exception_handler(NotFoundError, _error_handler(404))
  ```
  Handlers return `{"detail": str(exc)}` (PLAN.md §8 error shape). Do not return `JSONResponse` from route code for these cases; raise the exception instead.
- Pydantic/FastAPI validation errors are left to FastAPI and produce `422` with a list `detail`.
- Route handlers do not use `try/except` for business errors; they let exceptions propagate.
- Background/best-effort work catches broadly and logs with `logger.exception(...)`:
  - `backend/app/services/trading.py`: post-trade snapshot failure is logged, not surfaced, because the trade is already committed.
  - `backend/app/llm/service.py`: any LLM failure returns `None` and the caller stores `FALLBACK_MESSAGE`.
- Transactions: `backend/app/db/connection.py::transaction()` wraps `BEGIN IMMEDIATE`, rolls back on any `BaseException`, and commits otherwise. All writes go through it.
- Cleanup pattern: `try: ... finally: await tracker.release(ticker)` in `execute_trade` so tracking never leaks on failure.
- Validate at the boundary, then trust internal values: `normalize_ticker()` in the service layer, `Literal["buy", "sell"]` and `Field(gt=0)` on `TradeRequest` (`backend/app/routes/portfolio.py`).

## Logging

- Standard library `logging` only. Configured once in `backend/app/main.py`:
  ```python
  logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
  logger = logging.getLogger(__name__)
  ```
- Each module creates `logger = logging.getLogger(__name__)`.
- Use `logger.info` for lifecycle events (`"FinAlly started: db=%s, tracking %d tickers"`, `"Untracked %s (not on watchlist, no position)"`), `logger.warning` for expected-but-degraded LLM outcomes, `logger.exception` inside `except` blocks for unexpected errors.
- Use `%s`-style lazy arguments, not f-strings, in log calls.
- Do not log secrets (API keys) or `.env` values.
- `print` is not used in `backend/app/` (only in the demo script `backend/market_data_demo.py`).

## Comments and Docstrings

**When to comment:**
- Docstrings on every module and on every public function/class. They state the contract, including what a function returns or raises (e.g. `execute_trade` lists its raised types; `TickerTracker.release` says "Call after the DB change is committed").
- Inline comments explain ordering and concurrency invariants, e.g. `# No await between reading the price and committing: the fill is atomic on the loop.` (`backend/app/services/trading.py`) and `# 1. schema + seed` steps in `lifespan` (`backend/app/main.py`).
- Cross-references to specs are common: `PLAN.md §8`, `PLAN.md §6`. Keep them when editing those sections.

**Docstring style:** Plain prose, triple double quotes, first line is a sentence fragment or imperative summary, no type repetition (types live in annotations). Google-style `Args:`/`Returns:` sections are not used; contract details are written as prose sentences.

**Type annotations:** Required on all public functions and route signatures (e.g. `async def get_portfolio(request: Request) -> dict:`). Return types are concrete (`dict`, `list[str]`, `tuple[str, bool]`, `LLMResponse | None`).

## Function Design

**Size:** Short functions. Repository functions are one SQL statement or one transaction. The one large function, `apply_trade` in `backend/app/db/repository.py`, is a single atomic transaction and is deliberately not split.

**Parameters:** Positional for required domain values; keyword-only is not used. Dependencies are passed explicitly, not via globals: `execute_trade(tracker, cache, raw_ticker, side, quantity)`. Route handlers obtain shared objects from `request.app.state` (`state.tracker`, `state.cache`, `state.source`).

**Return values:**
- Services return plain `dict` payloads shaped to the API contract (`{"trade": {...}, "cash_balance": ...}`).
- Repository functions return primitives, `dict`, or frozen dataclasses (`Position`).
- Boolean "did it change" results for idempotent writes: `add_to_watchlist(...) -> bool` (via `cur.rowcount == 1`), `remove_from_watchlist(...) -> bool`.

**Idempotency:** Writes are idempotent where the contract requires it: `INSERT OR IGNORE` for watchlist adds, `add_ticker`/`remove_ticker` are no-ops when already in the desired state (`backend/app/market/interface.py` docstrings).

**Async vs sync:**
- All market-data source methods and all routes/services that touch the tracker are `async def` and run on the event loop (documented in `backend/app/market/interface.py`).
- Repository (`app/db`) functions are synchronous `sqlite3` calls; they are called directly from async code, which is safe here because each call is short and autocommit-per-call.
- Thread safety is handled only in `PriceCache` (a `threading.Lock`, `backend/app/market/cache.py`).

## Numeric and Data Rules

- Quantities rounded to 4 dp at the trade boundary: `round(float(quantity), 4)`; minimum `MIN_QUANTITY = 0.0001`.
- Cash rounded to 2 dp after each trade: `round(cash - cost, 2)`.
- Prices and computed values are returned unrounded (PLAN.md §7). Percentages are percent values (0.38 means 0.38%), not fractions.
- Timestamps: ISO 8601 UTC with millisecond precision and `Z` suffix via `format_ts` / `now_iso()` in `backend/app/db/connection.py`. Never write naive datetimes.
- IDs: `str(uuid.uuid4())` via `new_id()`.
- Float comparisons use an epsilon: `_EPS = 1e-9` in `repository.py`.

## Module Design

**Exports:** Each package's `__init__.py` defines an explicit public surface and re-exports names (see `backend/app/market/__init__.py`, `backend/app/db/__init__.py`, `backend/app/llm/__init__.py`). Import from the package, not from private submodules, unless you are inside the package.

**Barrel files:** Used for `app.market`, `app.db`, `app.llm`, `app.routes`, `app.services`. Keep them updated when adding a public name.

**Routers:** One `APIRouter` per resource module in `backend/app/routes/` with an explicit `prefix` and `tags`:
```python
router = APIRouter(prefix="/api/portfolio", tags=["portfolio"])
```
Routers are registered in `create_app()` in `backend/app/main.py`. The static files mount is added last so `/api` routes take precedence.

**Route layer pattern:**
- Routes are thin: validate body (Pydantic), fetch `request.app.state`, call a service, return a dict. Example: `backend/app/routes/watchlist.py`.
- Request bodies are Pydantic `BaseModel` classes defined in the route module (`TradeRequest`, `TickerRequest`). Use `Field(gt=0)` and `Literal[...]` for constraints.
- Status codes are declared on the decorator (`@router.post("", status_code=201)`), and overridden through an injected `Response` when needed (`response.status_code = 200` for idempotent re-add).
- Delete endpoints return `Response(status_code=204)`.

**Service layer:** `backend/app/services/` holds logic shared by REST routes and LLM actions, so both go through identical validation: `execute_trade` and `add_ticker`/`remove_ticker` are called from both `backend/app/routes/*` and `backend/app/llm/executor.py`. Do not duplicate this logic in routes or in the LLM executor.

**Data access:** SQL lives only in `backend/app/db/repository.py`. Use parameterized queries with `?` placeholders and always filter on `user_id = ?` bound to `DEFAULT_USER_ID` (`from .schema import DEFAULT_USER_ID as USER`). Never build SQL with f-strings from user input.

**Market data pattern:** Abstract base class `MarketDataSource` (`backend/app/market/interface.py`) with two implementations, `SimulatorDataSource` and `MassiveDataSource`, chosen by `create_market_data_source` in `backend/app/market/factory.py`. New sources implement the same abstract methods; the rest of the app must not branch on source type.

**Pydantic models for internal data:** `backend/app/market/models.py` uses `@dataclass(frozen=True)` for `PriceUpdate` with `to_dict()` producing the exact SSE payload. Prefer dataclasses for internal immutable values and Pydantic only at I/O boundaries (HTTP bodies, LLM JSON in `backend/app/llm/schema.py`).

## LLM Output Handling

- The LLM response is parsed with `LLMResponse.model_validate_json(raw)` (`backend/app/llm/service.py::parse_response`). Schema failures are caught as `ValidationError` and fall back to `FALLBACK_MESSAGE`.
- Mock responses are emitted as raw JSON text so they go through the same parser (`backend/app/llm/mock.py`).
- Read environment flags at call time, not import time: `is_mock_enabled()` reads `LLM_MOCK` on every call so tests can `monkeypatch.setenv` it.

## Configuration Conventions

- `.env` is loaded once at startup via `load_env()` (`backend/app/config.py`, python-dotenv, `override=False`, so real environment variables win).
- Paths resolved via `pathlib.Path`; `DB_PATH` and `STATIC_DIR` read with `os.environ.get(...)` and a documented fallback.
- Environment variables are read lazily inside functions where tests need to change them (`DB_PATH` in `_resolve_path`, `LLM_MOCK` in `mock.py`).

## Frontend Contract (E2E-facing, frontend currently absent)

The E2E suite (`test/e2e/helpers.ts`) depends on these `data-testid` attributes, documented as the contract in `planning/TEAM_CONTRACTS.md`. Any restored frontend must keep them:

- `connection-status` with `data-status="connected|..."`
- `header-cash`, `pnl-chart` (with `data-points`), `trade-ticker`, `trade-quantity`, `trade-buy`, `trade-sell`, `trade-error`
- `price-<TICKER>`, `watchlist-row-<TICKER>`, `position-row-<TICKER>`, `position-qty-<TICKER>`
- `chat-input`, `chat-send`, `chat-loading`, `chat-message` (`data-role`), `chat-action` (`data-kind`)
- Heatmap cells expose `data-pnl-percent` and a colour-bearing SVG shape or HTML box (`test/e2e/helpers.ts::readHeatmapCell`)

Placeholder for missing prices is `—` (em dash), exported as `PLACEHOLDER` in `test/e2e/helpers.ts`.

## Test Code Conventions

Covered in detail in `.planning/codebase/TESTING.md`. Key points: pytest with `asyncio_mode = "auto"`, fixtures in `conftest.py` files per package, `monkeypatch` for env, `tmp_path` for DB files, and `pytest.approx` for floats.

---

*Convention analysis: 2026-12-29*
