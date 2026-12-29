---
last_mapped_commit: 5a2ad152c49629faaffdda106adfca36d6d66bc5
last_mapped_at: 2026-12-29
---
# Codebase Concerns

**Analysis Date:** 2026-12-29

## Repo State: Frontend Absent

**The frontend is not present in the working tree.** All 24 tracked files under `frontend/` show as deleted (`git status`). The deletion is uncommitted; the files still exist in git HEAD. This document maps the working tree as it is and does not treat HEAD's frontend as present.

What this breaks:
- `Dockerfile` line 13 (`COPY frontend/package.json frontend/package-lock.json* ./`) and line 16 (`COPY frontend/ ./`) fail, so `docker build` cannot complete. `scripts/start_mac.sh` (line 59) and `scripts/start_windows.ps1` (line 53) both build the image when it is missing, so both start scripts fail. `test/docker-compose.test.yml` builds the same image, so the E2E stack cannot start.
- `backend/app/main.py` lines 78-80 mount the static frontend only if `static_dir()` exists. With no frontend, `GET /` returns 404. The API still works.
- The E2E specs under `test/e2e/` have no UI to exercise.
- `README.md` line 13 lists the frontend as "Planned", and line 82 says `frontend/` is "Next.js app (planned)". The README is therefore out of step with the PLAN.md intent that the frontend is part of the build.

## Tech Debt

**Chat-driven trades are not bounded by user confirmation or size limits:**
- Issue: The LLM can auto-execute any trade it emits. `backend/app/llm/schema.py` line 21 declares `quantity: float` with no `gt=0` or upper bound. Validation happens later in `backend/app/services/trading.py` line 38-39.
- Files: `backend/app/llm/schema.py`, `backend/app/llm/executor.py` lines 48-53, `backend/app/services/trading.py`
- Impact: Behaviour is intentional per PLAN.md §9 (no confirmation dialog), but prompt-injected or hallucinated trade sizes execute immediately, bounded only by cash and holdings.
- Fix approach: Add a per-trade maximum or a `gt=0` constraint at the schema level, and keep the same validation path as REST.

**Schema has no migrations:**
- Issue: `backend/app/db/schema.py` uses only `CREATE TABLE IF NOT EXISTS` and `CREATE INDEX IF NOT EXISTS`. There is no schema version and no migration step.
- Files: `backend/app/db/schema.py` lines 7-61, `backend/app/db/connection.py` lines 84-124
- Impact: Any future column or constraint change will not apply to an existing `db/finally.db` volume. Existing users would need to delete the volume.
- Fix approach: Add a `PRAGMA user_version` check and ordered migration steps before the first schema change.

**Synchronous SQLite calls run on the event loop:**
- Issue: Route handlers declared `async def` call the synchronous repository layer directly. Examples: `backend/app/routes/watchlist.py` line 19-20 (`db.watchlist_tickers()`), `backend/app/routes/portfolio.py` line 35-36 (`db.get_snapshots`), and `backend/app/llm/prompt.py` line 59 (`db.watchlist_tickers()` inside `build_portfolio_context`). `backend/app/db/connection.py` uses `sqlite3` with `busy_timeout = 30000` (line 54).
- Files: `backend/app/routes/*.py`, `backend/app/llm/prompt.py`, `backend/app/db/repository.py`
- Impact: A slow or locked read or write blocks the event loop, which also stalls the SSE stream (`backend/app/market/stream.py`) and the price pollers.
- Fix approach: Use `def` route handlers (FastAPI runs them in a thread pool) or wrap repository calls in `asyncio.to_thread`.

**Fresh SQLite connection on every call:**
- Issue: `backend/app/db/connection.py` `_open()` (lines 49-55) creates a new connection and runs two PRAGMAs per read. `compute_portfolio` (`backend/app/services/portfolio.py` lines 14-50) opens several connections per call, and is called on every `GET /api/portfolio`, every chat turn, and every post-trade snapshot.
- Files: `backend/app/db/connection.py`, `backend/app/services/portfolio.py`
- Impact: Overhead grows with request rate. Reads are not a consistent snapshot across the several queries in one valuation.
- Fix approach: Keep a single connection per thread or read the portfolio in one transaction.

**Unbounded snapshot growth:**
- Issue: `backend/app/services/snapshots.py` line 29 records one snapshot every 30 seconds and the repository keeps every row (`backend/app/db/repository.py` lines 196-202). That is roughly 2,880 rows per day, plus one per trade.
- Files: `backend/app/services/snapshots.py`, `backend/app/db/repository.py`
- Impact: The table grows without bound. `GET /api/portfolio/history` is capped at 1000 rows (`backend/app/routes/portfolio.py` line 36), so the query stays fast, but disk use is not limited. This matches PLAN.md §7 ("All rows are kept"), so it is an accepted trade-off, but it should be recorded.
- Fix approach: Add a retention policy if long-running deployments become a goal.

**Price precision is rounded to cents:**
- Issue: `backend/app/market/cache.py` line 27 does `rounded = round(price, 2)` for every update. PLAN.md §7 says prices are returned unrounded.
- Files: `backend/app/market/cache.py` line 27
- Impact: Sub-dollar or fractional-cent Massive prices lose precision. The simulator already rounds to 2 dp (`backend/app/market/simulator.py` line 43), so the problem appears mainly with real data.
- Fix approach: Remove the rounding from `PriceCache.update` and round only for display.

**Redundant API calls per new ticker in Massive mode:**
- Issue: A trade on a new ticker calls `check_exists` (`backend/app/market/tracking.py` line 70) which performs a snapshot request, then `track` → `add_ticker` → `_seed_one` (`backend/app/market/massive_client.py` lines 241-255) performs a second snapshot request for the same ticker.
- Files: `backend/app/market/tracking.py` lines 65-76, `backend/app/market/massive_client.py` lines 154-162, 241-255
- Impact: Realtime (paid) mode only: two requests instead of one per new ticker. End-of-day mode (free plan) validates and seeds from memory, so it is unaffected.
- Fix approach: Reuse the snapshot from `validate_ticker` when seeding.

## Known Bugs

**Fallback message uses the same `TradeError` path for non-trade failures:**
- Symptoms: `backend/app/llm/executor.py` catches all `Exception`s per action and reports them as `status: "failed"`. This includes database errors, which are then shown to the user as trade failures.
- Files: `backend/app/llm/executor.py` lines 41-45 and 65-76
- Trigger: Any unexpected exception during an action.
- Workaround: Check the server log.

## Security Considerations

**No authentication, no rate limiting, no CORS policy:**
- Risk: Anyone who can reach port 8000 can trade and can call `POST /api/chat`, which spends the OpenRouter key. `backend/app/main.py` (lines 22-38) registers no middleware of any kind.
- Files: `backend/app/main.py`, `backend/app/routes/chat.py`
- Current mitigation: PLAN.md §11 documents this as a known limit for public deployments. `docker-compose.yml` binds to all interfaces with `"8000:8000"`.
- Recommendations: Bind to `127.0.0.1` by default in `docker-compose.yml` and the start scripts, and add basic auth or rate limiting before any public deployment.

**Unbounded chat message size:**
- Risk: `ChatRequest.message` (`backend/app/routes/chat.py` line 17) has no `max_length`. The whole message is stored and sent to the LLM, so a very large body becomes a very large prompt and cost.
- Files: `backend/app/routes/chat.py` lines 16-25
- Current mitigation: None beyond the 30-second LLM timeout (`backend/app/llm/client.py` line 11).
- Recommendations: Add `max_length` (for example 2000 characters) to the Pydantic field.

**Prompt injection can drive trades:**
- Risk: The user's message and prior assistant messages go into the prompt (`backend/app/llm/prompt.py` lines 88-101), and the model's output is executed without confirmation (`backend/app/llm/service.py` line 56).
- Files: `backend/app/llm/prompt.py`, `backend/app/llm/service.py`
- Current mitigation: Trades are limited to the simulated cash and holdings. PLAN.md §9 accepts this as the design.
- Recommendations: Keep the design, but cap per-turn trade count and size as in the tech-debt item above.

**Container runs as non-root, but the static mount is unconditional when present:**
- The Dockerfile (`Dockerfile` lines 49-57) creates a non-root user, which is good. No secrets are baked into the image. `.dockerignore` excludes `.env` and `.env.*` but keeps `.env.example` (lines 5-7).

**Config path resolution in the container:**
- Issue: `backend/app/config.py` lines 10-12 derive `PROJECT_ROOT` from `__file__`. In the image the code lives at `/app/app/`, so `PROJECT_ROOT` resolves to `/` and `ENV_FILE` to `/.env`. `backend/app/db/connection.py` line 16 has the same pattern for `DEFAULT_DB_PATH`.
- Impact: Low. The Dockerfile sets `DB_PATH` (line 54), so the wrong default is not used. Local `uv run` resolves correctly.

## Performance Bottlenecks

**Full recompute of portfolio on each SSE-adjacent read:**
- Problem: `GET /api/portfolio` and `build_portfolio_context` each re-query positions, cash, and watchlist tickers and then loop over the cache.
- Files: `backend/app/services/portfolio.py` lines 14-50, `backend/app/llm/prompt.py` lines 36-69
- Cause: No caching; each call opens fresh connections (see tech debt above).
- Improvement path: Compute the snapshot once per request or cache the positions table in memory and invalidate on trade.

**SSE payload is the full ticker map on every change:**
- Problem: `backend/app/market/stream.py` line 56 serializes every cached ticker on each version change, roughly every 0.5 seconds with the simulator (which updates every tick, `backend/app/market/simulator.py` line 273-274).
- Files: `backend/app/market/stream.py` lines 37-60
- Cause: Spec-mandated shape (PLAN.md §6). Each frame carries all tracked tickers.
- Improvement path: Acceptable for 10 to 20 tickers. Revisit if the watchlist grows.

## Fragile Areas

**Mock LLM keyword matching is substring-based:**
- Files: `backend/app/llm/mock.py` lines 8-58
- Why fragile: `"add"` matches inside words such as "address" or "padding", and `"buy"` matches "buyer". `LLM_MOCK=true` is used by the E2E stack (`test/docker-compose.test.yml` line 18), so unrelated test messages can trigger trades.
- Safe modification: Match on whole words with a regex before adding new mock rules.
- Test coverage: `backend/tests/llm/test_schema_and_mock.py` covers the rule order but not false positives.

**Module-level app construction and side effects:**
- Files: `backend/app/main.py` line 30 (`load_env()` at import), line 31 (`logging.basicConfig`), line 41 (`app = create_app()`), `backend/app/db/connection.py` line 19 (`_db_path` global).
- Why fragile: Importing `app.main` loads `.env`, configures logging, and builds the app. The DB path is a process-wide global set by `init_db()`, so tests and multi-app setups share state.
- Safe modification: Keep the global-free factory pattern (`create_app()`) and pass the DB path explicitly.

**`MassiveDataSource` mode switching is one-way:**
- Files: `backend/app/market/massive_client.py` lines 259-268 (`_switch_to_eod`) and lines 213-214
- Why fragile: Once the source falls back to end-of-day mode (`self._mode = "eod"`), it never switches back to realtime, even if the plan is upgraded during the process lifetime.
- Safe modification: Restart the backend after changing plans. A recheck on a timer would need its own call budget.

**`extract_price` depends on the shape of the Massive SDK response:**
- Files: `backend/app/market/massive_client.py` lines 46-63
- Why fragile: It reads `last_trade`, `min`, `day`, and `prev_day` attributes. Several branches are untested against live responses (the code comment at line 41 notes the 404 body is "unconfirmed").
- Safe modification: Keep the fallback chain and add contract tests against recorded responses (`backend/tests/market/test_contract.py` exists).

## Scaling Limits

**Single-process, single-writer SQLite:**
- Current capacity: One uvicorn worker (`Dockerfile` line 64 runs uvicorn without `--workers`), WAL mode (`backend/app/db/connection.py` line 96).
- Limit: Concurrent writers serialize on `BEGIN IMMEDIATE` (`backend/app/db/connection.py` lines 68-81). Multiple workers would need a different lock strategy, and the in-memory `PriceCache` is per process.
- Scaling path: Keep a single worker. Any multi-worker deployment needs the cache and tracker moved to shared storage.

**In-memory price cache is per process:**
- Current capacity: One process.
- Limit: `PriceCache` (`backend/app/market/cache.py`) and `TickerTracker` live in `app.state`. Two workers would each run their own market source.
- Scaling path: Same as above.

## Dependencies at Risk

**`rich` is a runtime dependency used only by the demo script:**
- Risk: `backend/pyproject.toml` line 12 lists `rich` as a main dependency. Only `backend/market_data_demo.py` imports it (lines 15-20), and that file is outside the `app` package.
- Impact: Extra image size and an unnecessary dependency in production.
- Migration plan: Move `rich` to the `dev` extra in `backend/pyproject.toml`.

**`massive` SDK is imported eagerly:**
- Risk: `backend/app/market/factory.py` line 11 imports `MassiveDataSource`, which imports `massive` at module load (`backend/app/market/massive_client.py` lines 19-21), even when the simulator is selected.
- Impact: Startup cost and a hard dependency on the SDK's import behaviour.
- Migration plan: Import `MassiveDataSource` lazily inside `create_market_data_source`.

## Missing Critical Features

**No frontend:**
- Problem: The static frontend is not present (see Repo State above). The only user-facing surface is the API.
- Blocks: The end-to-end user flows in PLAN.md §12, the Docker deployment in §11, and the start scripts.

**No migrations or schema versioning:**
- Problem: See tech debt above.
- Blocks: Any schema change that must preserve existing user data.

## Test Coverage Gaps

**Frontend tests and E2E tests cannot run:**
- What's not tested: Everything in the UI, plus the Docker image build. `test/e2e/*.spec.ts` (six specs) depend on a frontend that is absent.
- Files: `test/e2e/`, `test/docker-compose.test.yml`, `Dockerfile`
- Risk: Breakage in the image build or the UI would go unnoticed until the frontend returns.
- Priority: High once the frontend is restored.

**Chat message size and trade-size limits are untested:**
- What's not tested: No test covers an oversized chat message or a very large LLM-requested quantity.
- Files: `backend/tests/llm/test_routes.py`, `backend/tests/llm/test_service.py`
- Risk: Unbounded prompt size and cost (see Security).
- Priority: Medium.

---

*Concerns audit: 2026-12-29*
