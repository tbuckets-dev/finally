# Code Review: Changes Since Last Commit (`f30c30e`)

## Scope Reviewed

- **Base commit**: `f30c30e` (`Merge pull request #3 from tbuckets-dev/claude/nice-pasteur-l2vxme`)
- **Modified tracked files**:
  - `backend/app/market/factory.py`
  - `backend/app/market/massive_client.py`
  - `backend/app/market/simulator.py`
  - `backend/pyproject.toml`
  - `backend/uv.lock`
  - `backend/tests/market/test_factory.py`
- **New untracked files**:
  - `backend/tests/market/test_hardening.py`
- **Verification**:
  - `pytest --cov=app`: **147 passed** in 2.12s (99% coverage across `app/market`)
  - `ruff check app/ tests/`: **All checks passed**

---

## Summary

These changes fix three real hardening bugs found in the market data backend and add a comprehensive adversarial/integration test module (`backend/tests/market/test_hardening.py`):

1. **`factory.py` + `test_factory.py`**: Rejects `nan` / `inf` / `-inf` in `MASSIVE_POLL_INTERVAL` via `math.isfinite()`. Solid fix and regression test.
2. **`massive_client.py`**: Switches `validate_ticker()`'s 403 fallback from `_switch_to_eod()` to `_switch_to_eod_safely()` so an EOD fetch error no longer escapes the `BadResponse` handler as a raw non-domain exception (HTTP 500) instead of `MarketDataUnavailableError`. Solid fix.
3. **`simulator.py`**: Normalizes and deduplicates tickers in `SimulatorDataSource.start()` to match `MassiveDataSource.start()`.
4. **`pyproject.toml` / `uv.lock` & `test_hardening.py`**: Good end-to-end, concurrency, and race tests—but `httpx` was added to dev dependencies without being used anywhere, and a duplicate-ticker `add_ticker()` side effect in `SimulatorDataSource` is masked by a tautological assertion in `test_hardening.py`.

No **High**-severity issues were found.

---

## Findings

### Medium

#### 1. Unused `httpx` dev dependency in `pyproject.toml` and `uv.lock`
- **Location**: `backend/pyproject.toml:17`, `backend/uv.lock` (`+31/-1` lines, also bumping lockfile `revision` from `3` to `5`)
- **Issue**: `"httpx>=0.27.0"` was added under `[project.optional-dependencies].dev`, pulling `httpx` and `httpcore` into `uv.lock`, but neither `httpx` nor Starlette's `TestClient` is imported anywhere in `backend/app/` or `backend/tests/`. The new SSE tests in `backend/tests/market/test_hardening.py` drive the FastAPI ASGI callable directly via `_read_sse()`.
- **Fix**: Remove `"httpx>=0.27.0"` from `backend/pyproject.toml` and restore/re-lock `backend/uv.lock` until tests actually use `httpx` or `TestClient` (or refactor `_read_sse()` to use `httpx.AsyncClient` if that was the intent).

#### 2. `SimulatorDataSource.add_ticker()` still updates `PriceCache` for already-tracked tickers, and `test_hardening.py` masks it with a tautology
- **Location**: `backend/app/market/simulator.py:243-251`, `backend/tests/market/test_hardening.py:92-95`
- **Issue**:
  - In `SimulatorDataSource.add_ticker()`:
    ```python
    async def add_ticker(self, ticker: str) -> None:
        ticker = ticker.upper().strip()
        if self._sim:
            self._sim.add_ticker(ticker)
            # Seed cache immediately so the ticker has a price right away
            price = self._sim.get_price(ticker)
            if price is not None:
                self._cache.update(ticker=ticker, price=price)
            logger.info("Simulator: added ticker %s", ticker)
    ```
    When `ticker` is already tracked, `self._sim.add_ticker(ticker)` is a no-op, **but `SimulatorDataSource.add_ticker()` still calls `self._cache.update(ticker=ticker, price=price)`**. That bumps `cache.version` (triggering a spurious SSE broadcast), logs `"Simulator: added ticker ..."`, and overwrites `previous_price = price` (resetting `change` to `0.0` and `direction` to `"flat"`). Because `TickerTracker.price_for_trade()` calls `await self.track(ticker)` on every trade (`backend/app/market/tracking.py:71`), trading an already-tracked ticker on the simulator clobbers its tick direction/change. This also diverges from `MassiveDataSource.add_ticker()` (`backend/app/market/massive_client.py:156-157`), which returns early when already tracked.
  - Meanwhile, `test_start_uppercases_trims_and_dedupes` (`backend/tests/market/test_hardening.py:92-95`) writes:
    ```python
    v = cache.version
    await src.add_ticker("AAPL")  # already tracked: no new ticker
    assert src.get_tickers() == ["AAPL", "MSFT"]
    assert cache.version >= v
    ```
    Because `PriceCache.version` is monotonically non-decreasing, `assert cache.version >= v` can never fail—it silently passes even though `add_ticker("AAPL")` incremented `cache.version` from `2` to `3`.
- **Fix**:
  - Guard `SimulatorDataSource.add_ticker()` with an early return when already tracked:
    ```python
    async def add_ticker(self, ticker: str) -> None:
        ticker = ticker.upper().strip()
        if self._sim and self._sim.get_price(ticker) is None:
            self._sim.add_ticker(ticker)
            price = self._sim.get_price(ticker)
            if price is not None:
                self._cache.update(ticker=ticker, price=price)
            logger.info("Simulator: added ticker %s", ticker)
    ```
  - In `test_start_uppercases_trims_and_dedupes`, construct `SimulatorDataSource(cache, update_interval=60)` so the background task cannot race with the check, and tighten the assertion to `assert cache.version == v`.

---

### Low

#### 3. Fold `_switch_to_eod()` into `_switch_to_eod_safely()` in `massive_client.py`
- **Location**: `backend/app/market/massive_client.py:186, 214, 251, 259-272`
- **Issue**: Every caller (`validate_ticker`, `_poll_once`, `_seed_one`) now calls `_switch_to_eod_safely()`; nothing calls `_switch_to_eod()` directly anymore. Leaving the unguarded `_switch_to_eod()` method around invites future callers to repeat the exact exception-escape bug that was just fixed.
- **Fix**: Merge the `try/except` directly into `_switch_to_eod()` and drop the `_safely` wrapper.

#### 4. Filter blank strings in `start()` ticker normalization
- **Location**: `backend/app/market/simulator.py:220` (and pre-existing `backend/app/market/massive_client.py:134`)
- **Issue**: `list(dict.fromkeys(t.upper().strip() for t in tickers))` keeps `""` if an empty or whitespace-only string is passed in `tickers`, creating a blank-key entry in `self._tickers` and `PriceCache`.
- **Fix**: Skip empty entries with `list(dict.fromkeys(s for t in tickers if (s := t.upper().strip())))` in both `SimulatorDataSource.start()` and `MassiveDataSource.start()`.

#### 5. Minor test-hygiene and precision improvements in `backend/tests/market/test_hardening.py`
- **Global RNG mutation (`lines 105–106`)**: `test_many_mixed_tickers_cholesky_and_positive_prices` calls `random.seed(7)` and `np.random.seed(7)` without restoring global RNG state, which can bleed determinism into later tests in the same pytest process. Save and restore `random.getstate()` / `np.random.get_state()` in a `try/finally` block (or fixture).
- **Misleading docstring (`line 256`)**: `_read_sse` says `Returns (start, frames)`, but it returns `(start, body.decode())` (the raw decoded SSE stream text, not parsed frames).
- **Synchronization hardening (`lines 201–214`)**: In `test_massive_remove_during_inflight_seed_does_not_resurrect`, wrapping `gate.set()` in `try/finally` avoids a 2-second thread stall if anything raises before `gate.set()`, and waiting on an `entered = threading.Event()` instead of `await asyncio.sleep(0.02)` removes timing assumptions.
- **Sequential execution in concurrency test (`lines 187–193`)**: `test_concurrent_trades_on_same_untracked_ticker` runs on `SimulatorDataSource`, where `validate_ticker()` and `add_ticker()` contain no `await` points, so the 5 `asyncio.gather()` calls run sequentially without interleaving. It is fine as a smoke test, but exercising concurrent `price_for_trade()` against `MassiveDataSource` (where `asyncio.to_thread()` yields) would test actual interleaving.

---

## What Looks Good

- **All three production bug fixes are real, minimal, and targeted**: Catching `nan`/`inf` in `_poll_interval_from_env()`, preventing raw exceptions from escaping `validate_ticker()`'s 403-to-EOD fallback, and normalizing/deduping `SimulatorDataSource.start()` inputs all address concrete failure modes cleanly.
- **High-signal adversarial tests (`test_hardening.py`)**:
  - `test_sse_end_to_end_with_live_simulator` and `test_sse_client_disconnect_ends_generator_promptly` exercise the real FastAPI + Starlette ASGI streaming path, verifying SSE headers, `retry: 1000`, valid JSON, exact payload schema, and clean disconnect termination.
  - `test_massive_poll_snapshot_for_removed_ticker_is_ignored` genuinely exercises `_write_snapshot()`'s removed-ticker guard (notably catching a gap in the earlier `tests/market/test_massive.py:131–136`, where `src._tickers = []` returns early before calling `get_snapshot_all`).
  - `TestSimulatorScale` (70 tickers / 2,000 steps / add-remove churn) and `test_cache_thread_safety_and_session_open` (8 threads × 2,000 updates) validate Cholesky positive-definiteness and `PriceCache` lock integrity under load.
