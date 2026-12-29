---
last_mapped_commit: 5a2ad152c49629faaffdda106adfca36d6d66bc5
last_mapped_at: 2026-12-29
---
# Testing Patterns

**Analysis Date:** 2026-12-29

## Scope and Current State

- **Backend unit/integration tests (pytest)** exist and are substantial: `backend/tests/` (about 245 test functions across 11 files in `market/`, plus `api/`, `db/`, `llm/`, `services/`).
- **E2E tests (Playwright)** exist in `test/e2e/` (6 spec files). They drive a running app through the `data-testid` contract. They cannot pass against the current tree because the frontend is absent (see below).
- **Frontend unit tests (Vitest + React Testing Library)** are not present in the working tree. `frontend/vitest.config.ts`, `frontend/vitest.setup.ts`, and `frontend/src/components/__tests__/Sparkline.test.tsx` are deleted in the working tree (uncommitted; present only in git HEAD). Do not restore them as part of mapping. Describe them as absent.
- CI does not run tests: `.github/workflows/claude.yml` and `.github/workflows/claude-code-review.yml` only run Claude Code actions. No workflow runs pytest, ruff, or Playwright.

## Test Framework

**Backend:**
- Runner: `pytest>=8.3.0` with `pytest-asyncio>=0.24.0`, `pytest-cov>=5.0.0`, `httpx>=0.27.0` (for `AsyncClient`/`ASGITransport`), declared in `backend/pyproject.toml` under `[project.optional-dependencies] dev`.
- Config: `[tool.pytest.ini_options]` in `backend/pyproject.toml`:
  ```toml
  testpaths = ["tests"]
  python_files = ["test_*.py"]
  python_classes = ["Test*"]
  python_functions = ["test_*"]
  asyncio_mode = "auto"
  asyncio_default_fixture_loop_scope = "function"
  ```
- Coverage config: `[tool.coverage.run] source = ["app"]`, `omit = ["tests/*"]`, with standard `exclude_lines` (`pragma: no cover`, `if __name__ == .__main__.:`, `if TYPE_CHECKING:`).
- Assertion library: pytest's plain `assert` plus `pytest.approx` for floats and `pytest.raises` for exceptions.
- Lint for tests: `ruff check app/ tests/` (same rules as app code; see CONVENTIONS.md).

**E2E:**
- Runner: `@playwright/test` `1.66.0` (`test/package.json`), TypeScript, Chromium only.
- Config: `test/playwright.config.ts`:
  - `testDir: './e2e'`, `fullyParallel: false`, `workers: 1` (shared backend DB, one user)
  - `timeout: 60_000`, `expect.timeout: 10_000`, `retries: process.env.CI ? 1 : 0`
  - `reporter: [['list'], ['html', { open: 'never' }]]`, `outputDir: 'test-results'`
  - `use.baseURL` from `BASE_URL` env, default `http://localhost:8000`; viewport `1600x1000`; `trace: 'retain-on-failure'`, `screenshot: 'only-on-failure'`, `video: 'off'`
  - Single project: `chromium` using `devices['Desktop Chrome']`.

**Run Commands:**
```bash
# Backend
cd backend
uv sync --extra dev                         # install deps incl. test tools
uv run --extra dev pytest -v                # all tests
uv run --extra dev pytest --cov=app         # with coverage
uv run --extra dev pytest tests/market -v   # one area
uv run --extra dev ruff check app/ tests/   # lint

# E2E (needs a running app with LLM_MOCK=true and a built frontend; see test/README.md)
cd test
npm install
npx playwright install chromium
npm test                                    # all specs, BASE_URL default http://localhost:8000
npx playwright test e2e/05-chat.spec.ts     # one spec
npm run report                              # open last HTML report
npm run typecheck                           # tsc --noEmit
npm run test:compose                        # docker compose run of the full E2E stack, then down -v
```

## Test File Organization

**Backend location:** Separate `backend/tests/` tree mirroring `backend/app/`, not co-located:
```
backend/tests/
├── conftest.py              # app_env, fresh_db, client, StaticSource, market fixtures
├── api/test_routes.py       # full-app HTTP tests via TestClient
├── db/
│   ├── conftest.py          # fresh_db (seeded DB at tmp_path)
│   └── test_db.py
├── llm/
│   ├── conftest.py          # autouse fresh_db, FakeSource, cache, source, tracker
│   ├── test_routes.py       # chat routes on a minimal FastAPI app
│   ├── test_schema_and_mock.py
│   └── test_service.py
├── market/                  # 11 files: simulator, cache, models, stream, factory, massive, tracking, contract, hardening, session_open
└── services/test_services.py
```
Each subdirectory has an empty `__init__.py`.

**Backend naming:** `test_<subject>.py`; functions `test_<behavior_in_words>` (`test_buy_then_sell_to_zero`, `test_insufficient_cash_400`, `test_failed_trade_does_not_leak_tracking`). Encode the expected status code or outcome in the name when it matters.

**E2E location:** `test/e2e/` with numbered specs; shared helpers in `test/e2e/helpers.ts`. Spec-to-scenario mapping is in `test/README.md` (01-fresh-start, 02-watchlist, 03-trading, 04-portfolio-viz, 05-chat, 06-sse-resilience) and mirrors PLAN.md §12.

**E2E naming:** `test.describe('<area>', ...)` containing `test('<action>: <expected outcome>', ...)`.

## Test Structure

**Backend: plain functions with pytest-asyncio auto mode.** Most async tests are bare `async def test_...` with no decorator, relying on `asyncio_mode = "auto"`:
```python
# backend/tests/services/test_services.py
async def test_weighted_avg_cost_and_sell_keeps_it(market):
    cache, _, tracker = market
    cache.update("AAPL", 100.0)
    await execute_trade(tracker, cache, "AAPL", "buy", 1)
    ...
    assert db.get_cash() == pytest.approx(10000 - 300 + 50)
```
Some market tests use explicit `@pytest.mark.asyncio` (e.g. `backend/tests/market/test_contract.py`, `test_hardening.py`); both styles are accepted. Prefer no decorator in new files.

**Backend: class-based grouping** is used in some market tests (`backend/tests/market/test_simulator.py` uses `class TestGBMSimulator:` with docstrings on every method). Both plain functions and `Test*` classes are collected (`python_classes = ["Test*"]`). Follow the surrounding file's style.

**Parametrization:** `@pytest.mark.parametrize` for input-validation matrices (`test_trade_validation_422`, `test_bad_side_or_quantity`), each case being a dict or tuple body.

**Assertions:**
- Exact shape checks use set equality on keys: `assert set(body) == {"id", "role", "content", "created_at", "actions"}` (`backend/tests/llm/test_routes.py`). Use this for any new response shape.
- Floats: `pytest.approx(...)`.
- Status and error text: `assert r.status_code == 400` plus `r.json()["detail"].startswith("Insufficient cash")` or `"Invalid ticker" in ...`.
- Timestamps: `assert body["created_at"].endswith("Z")`.

**E2E structure:** Each test sets its own preconditions via the REST API (`ensureHolding`, `ensureFlat`, `ensureWatched` in `test/e2e/helpers.ts`), then acts through the UI, then asserts deltas (not absolute values) so the suite is re-runnable:
```ts
test('sell shares: cash increases and the position shrinks', async ({ page, request }) => {
  await ensureHolding(request, BUY_SELL, 2);
  await openApp(page);
  await waitForPrice(page, BUY_SELL);
  ...
  await expect.poll(() => headerCash(page)).toBeCloseTo(body.cash_balance, 2);
});
```
- Use `expect.poll(...)` for values that update asynchronously (SSE/refetch).
- Tickers are reserved per spec (`BUY_SELL = 'MSFT'`, `TO_ZERO = 'JPM'` in `03-trading.spec.ts`) to avoid cross-spec interference.
- `01-fresh-start` is the only spec that requires a pristine DB; set `E2E_ALLOW_DIRTY_DB=1` to relax absolute checks.

## Fixtures and Factories

**Backend fixture hierarchy:**

| Fixture | Defined in | Provides |
|---|---|---|
| `app_env` | `backend/tests/conftest.py` | monkeypatched env: `DB_PATH` (tmp), `MASSIVE_API_KEY=""`, `LLM_MOCK=true`, `STATIC_DIR` (nonexistent) |
| `fresh_db` | `backend/tests/conftest.py` (uses `app_env`) and `backend/tests/db/conftest.py` (tmp path only) | seeded SQLite DB via `db.init_db(path)` |
| `client` | `backend/tests/conftest.py` | `TestClient(create_app())` with lifespan running; uses `StaticSource`-free real app with simulator |
| `market` | `backend/tests/conftest.py` (async) | `(cache, StaticSource, TickerTracker)` seeded from DB tracked set |
| `fresh_db` (autouse) | `backend/tests/llm/conftest.py` | `db.init_db(tmp_path/"test.db")`, deletes `LLM_MOCK` |
| `source` / `tracker` / `cache` | `backend/tests/llm/conftest.py` | `FakeSource` with fixed `PRICES` dict (includes PYPL=70), `PriceCache`, `TickerTracker` |

**Test doubles (hand-written, not `unittest.mock`):**
- `StaticSource` in `backend/tests/conftest.py`: a `MarketDataSource` stand-in whose tickers get a fixed price of `100.0` when first tracked; `remove_ticker` removes it from the cache.
- `FakeSource` in `backend/tests/llm/conftest.py`: fixed `prices` dict; `validate_ticker` returns `ticker in self.prices`, so unknown tickers raise `UnknownTickerError` through the real `TickerTracker`.
- Both implement the same async method set as `MarketDataSource` (`start`, `stop`, `add_ticker`, `remove_ticker`, `get_tickers`, `validate_ticker`). When the ABC changes, update both doubles.

**Test data:** Default tickers and balances are inline constants in each test module (`DEFAULT = ["AAPL", ...]` in `backend/tests/api/test_routes.py`; `PRICES = {...}` in `backend/tests/llm/conftest.py`). There is no factory library and no shared JSON fixture files.

**E2E helpers** (`test/e2e/helpers.ts`):
- Navigation/wait: `openApp(page)` waits for `connection-status` `data-status="connected"` and a cash value.
- Data-testid wrappers: `tid(page, id)`, `watchlistRows`, `chatMessages(page, role)`, `chatActions(page, kind)`.
- UI actions: `sendChat`, `tradeViaUi`.
- API setup/verification via Playwright `request` fixture: `apiPortfolio`, `apiQty`, `apiTrade` (retries on "not yet available"), `apiWatchlist`, `ensureHolding`, `ensureFlat`, `ensureNotWatched`, `ensureWatched`.
- Parsing: `parseNumber` (handles `$`, commas, minus signs), `readMoney`, `parseColor`, `readHeatmapCell`.

**Location:** Backend fixtures in `conftest.py` files at the top of each test package. E2E helpers in `test/e2e/helpers.ts`.

## Mocking

**Backend LLM:** Mocked by configuration, not by patching. Setting `LLM_MOCK=true` makes `app/llm/mock.py` return deterministic JSON through the real parser and executor. Tests toggle it with `monkeypatch.setenv("LLM_MOCK", "true")` (`backend/tests/llm/test_routes.py`) or `monkeypatch.delenv(...)` (llm autouse fixture). Mock keyword rules: "buy", "sell", "add", "remove", else default (see PLAN.md §9).

**Backend market data:** Replaced by `StaticSource` / `FakeSource` (above). The real `GBMSimulator` is tested directly (`backend/tests/market/test_simulator*.py`). Massive REST is exercised with `httpx` mocks and the `massive` client stubs in `backend/tests/market/test_massive.py` and `test_massive_runtime.py`.

**Backend time and randomness:** Simulator tests assert statistical properties and invariants (positive prices, rounding, correlation constants like `== 0.6`) rather than exact random values.

**Monkeypatching repository functions:** Used when a failure path must be forced:
```python
# backend/tests/services/test_services.py
def flaky(v):
    calls["n"] += 1
    if calls["n"] == 2:
        raise RuntimeError("boom")
    real(v)
monkeypatch.setattr(db, "record_snapshot", flaky)
```

**Async timing:** Background-task tests use short real intervals (`start_snapshot_task(cache, interval=0.05)` followed by `asyncio.sleep(0.18)`) and assert counts with `>=` bounds to tolerate scheduling jitter.

**E2E mocking:** No browser-level network mocking is used. The backend runs with `LLM_MOCK=true` so chat is deterministic. SSE resilience (`06-sse-resilience.spec.ts`) uses Playwright's offline/abort routing to simulate drops.

**What to Mock:**
- External market-data APIs (Massive) and the LLM provider. Both have an in-tree substitute already.
- The market data source at the `MarketDataSource` interface boundary, using the hand-written doubles above.

**What NOT to Mock:**
- The SQLite layer. Backend tests use real SQLite files in `tmp_path` (`db.init_db(path)`) so schema, constraints, and `BEGIN IMMEDIATE` transactions are exercised.
- `TickerTracker`, `execute_trade`, `compute_portfolio`. Tests run the real services against the doubles.
- The FastAPI app. Route tests use `fastapi.testclient.TestClient` or `httpx.AsyncClient(transport=ASGITransport(app=...))` against real routers.

## Coverage

**Requirements:** None enforced. No `--cov-fail-under` in `pyproject.toml`, no coverage gate in CI.

**View Coverage:**
```bash
cd backend
uv run --extra dev pytest --cov=app --cov-report=term-missing
```

**Frontend coverage:** Not measurable (no frontend in tree).

## Test Types

**Unit Tests (backend):**
- Pure logic: GBM math and correlation (`test_simulator*.py`), `PriceCache` versioning (`test_cache.py`), `PriceUpdate` properties (`test_models.py`), `normalize_ticker` (`test_hardening.py`), mock rules and schema (`test_schema_and_mock.py`), `compute_portfolio` math (`test_services.py::test_portfolio_math`).

**Integration Tests (backend):**
- Real SQLite plus real services: `backend/tests/db/test_db.py`, `backend/tests/services/test_services.py`, and `backend/tests/llm/test_service.py` (executor/ordering/partial failure against the real DB).
- Full HTTP stack via `TestClient` with lifespan: `backend/tests/api/test_routes.py`.
- SSE streaming: `backend/tests/market/test_stream.py`.

**E2E Tests (Playwright):**
- Scenario coverage per `test/README.md`:
  - `01-fresh-start`: default watchlist, $10,000, connected stream, prices change, sparkline, main chart.
  - `02-watchlist`: add/remove, invalid ticker.
  - `03-trading`: buy, sell, sell-to-zero, insufficient cash/shares.
  - `04-portfolio-viz`: heatmap colours on the −5%..+5% scale, P&L chart points, positions table.
  - `05-chat`: mock "buy"/"sell"/"add"/"remove", failed action rendering, history after reload.
  - `06-sse-resilience`: offline/aborted stream reconnects.
- Status: **cannot run in the current tree** (no frontend, and the Dockerfile's frontend build stage has no source).

**Frontend unit tests (Vitest + RTL):** Planned in PLAN.md §12 (portfolio math, flash logic, heatmap colour scale, formatting). Not present in the working tree.

## Common Patterns

**Async backend tests with real app state:**
```python
# backend/tests/api/test_routes.py
def test_watchlist_add_idempotent_and_remove(client):
    r = client.post("/api/watchlist", json={"ticker": "pypl"})
    assert r.status_code == 201 and r.json() == {"ticker": "PYPL"}
    assert client.app.state.cache.get_price("PYPL") is not None
    r = client.post("/api/watchlist", json={"ticker": "PYPL"})
    assert r.status_code == 200
```
`client` (sync `TestClient`) is used for HTTP tests even where the app is async; use `httpx.AsyncClient` with `ASGITransport` for tests that are themselves `async def` (see `backend/tests/llm/test_routes.py`).

**Error and edge-case testing:**
```python
@pytest.mark.parametrize("body", [
    {"ticker": "AAPL", "side": "hold", "quantity": 1},
    {"ticker": "AAPL", "side": "buy", "quantity": 0},
    {"ticker": "AAPL", "side": "buy", "quantity": -1},
    {"ticker": "AAPL", "side": "buy"},
    {"side": "buy", "quantity": 1},
])
def test_trade_validation_422(client, body): ...
```
Business-rule errors use `pytest.raises(TradeError)` at the service layer and `status_code == 400` at the route layer. Test both layers when adding a rule.

**Invariant tests for side effects:** After failures, assert nothing changed: `test_failed_trade_records_nothing`, `test_failed_trade_does_not_leak_tracking`, `test_insufficient_cash_400` (cash still 10000.0).

**E2E polling for async UI updates:**
```ts
await expect.poll(async () => parseNumber(await tid(page, `position-qty-${BUY_SELL}`).textContent()))
  .toBeCloseTo(qtyBefore + 2, 4);
```

**Concurrency-sensitive tests:** Use `asyncio.sleep` with generous bounds and `>=` comparisons (see `test_snapshot_task_initial_and_periodic`). Avoid exact tick counts.

## Gaps and Notes for New Tests

- No test runs ruff, pytest, or Playwright in CI. Adding a workflow is a known gap.
- `backend/tests/conftest.py` defines an `event_loop_policy` fixture; `asyncio_default_fixture_loop_scope = "function"` is set. Keep async fixtures function-scoped unless there is a reason.
- The `client` fixture in `backend/tests/conftest.py` starts the real lifespan, including the simulator and the 30-second snapshot task. Tests that depend on exact snapshot counts should use the `market` fixture or `fresh_db` plus direct calls, as `test_services.py` does.
- The `app_env` fixture sets `STATIC_DIR` to a nonexistent path so `StaticFiles` is not mounted in tests.
- E2E tests assume a live backend on `BASE_URL`; there is no Playwright `webServer` block. The backend must be started separately (or via `test/docker-compose.test.yml`).

---

*Testing analysis: 2026-12-29*
