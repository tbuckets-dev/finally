# Code & Documentation Review: Changes Since Last Commit (`a64a230`)

## Scope Reviewed

- **Base commit**: `a64a230` (`Merge pull request #1 from tbuckets-dev/plan-review`)
- **Modified tracked files**:
  - `.claude/settings.json`
  - `README.md`
- **New untracked files**:
  - `planning/MARKET_INTERFACE.md`
  - `planning/MARKET_SIMULATOR.md`
  - `planning/MASSIVE_API.md`
  - `planning/REVIEW.md` (this review file)
- **Other working-tree notes**:
  - `.claude/agents/` (empty directory)

---

## Summary

These changes cover three areas:

1. **New market-data planning docs (`planning/MASSIVE_API.md`, `planning/MARKET_INTERFACE.md`, `planning/MARKET_SIMULATOR.md`)**: Thorough, well-structured replacements for the archived docs. The research in `MASSIVE_API.md` is especially valuable—it uncovered a real bug in `backend/app/market/massive_client.py` (`last_trade.timestamp` vs. `last_trade.sip_timestamp` in nanoseconds) and the fact that Massive's free Basic tier cannot access snapshots (`403 NOT_AUTHORIZED`). However, several code snippets and contracts across `MASSIVE_API.md` and `MARKET_INTERFACE.md` contain bugs or contradictions that will trip up the Backend agent if left unfixed, and the repo now has competing copies of these three filenames in `planning/` and `planning/archive/`.
2. **`README.md`**: Clean, accurate rewrite reflecting what actually exists today vs. what is planned, with verified runnable commands. Only minor polish and alignment with the new Massive free-tier guidance remain.
3. **`.claude/settings.json`**: Adds a `Stop` hook to invoke `agy`, but has a CLI quoting bug (`--mode=auto` inside the prompt string) plus missing timeout, diff, and tool-availability guards.

---

## Findings

### High

#### 1. `--mode=auto` is inside the single-quoted prompt string instead of passed as a CLI flag
- **Location**: `.claude/settings.json:14`
- **Issue**:
  ```json
  "command": "agy -p 'Please review all changes since the last commit and write feedback to planning/REVIEW.md --mode=auto'"
  ```
  Because `--mode=auto` is inside the single quotes for `-p`, the shell passes it as literal text at the end of the prompt rather than as an `agy` CLI flag (`--mode=auto`).
- **Fix**: Move `--mode=auto` outside the quotes, before `-p`:
  ```json
  "command": "agy --mode=auto -p 'Please review all changes since the last commit and write feedback to planning/REVIEW.md'"
  ```

#### 2. Bugs and contradictions in the proposed Massive / interface code snippets
The snippets in `planning/MASSIVE_API.md` and `planning/MARKET_INTERFACE.md` are intended as direct implementation guidance for the Backend agent, but four concrete issues will break runtime behavior or existing tests:

- **`fetch_eod` vs. `fetch_eod_all` mismatch** (`planning/MASSIVE_API.md:206–222` vs. `planning/MARKET_INTERFACE.md:181`):
  `MASSIVE_API.md` defines `fetch_eod(client, tickers, ...)` which filters the grouped-daily response down to `wanted = set(tickers)`. `MARKET_INTERFACE.md` calls `fetch_eod_all(self._client)` with no ticker filter so `self._eod` holds the entire US market in memory for zero-cost `add_ticker()` and `validate_ticker()`. If the Backend agent copies `fetch_eod` from `MASSIVE_API.md`, any ticker added later in EOD mode will never exist in `self._eod` and `validate_ticker()` will reject it. Align both docs on `fetch_eod_all(client)` returning all tickers.
- **Missing `None` guard on `sip_timestamp` and `0.0` timestamp fallback** (`planning/MASSIVE_API.md:179–186`):
  Line 180 does `s.last_trade.sip_timestamp / 1e9` with no `None` check (unlike lines 182/184/186). If `sip_timestamp` is `None`, it raises `TypeError` and skips a valid price. Conversely, lines 182/184/186 compute `(None or 0) / 1e3` → `0.0`, relying implicitly on `PriceCache.update()`'s `ts = timestamp or time.time()`. Return `None` explicitly when a timestamp field is missing (`s.last_trade.sip_timestamp / 1e9 if s.last_trade.sip_timestamp else None`).
- **Dropping ticker normalization breaks two existing tests** (`planning/MARKET_INTERFACE.md:99, 186–190` vs. `planning/MARKET_INTERFACE.md:235`):
  Section 6 states *"The existing 73 market tests must stay green."* However, `backend/tests/market/test_massive.py:114–128` explicitly tests `await source.add_ticker("aapl")` and `await source.add_ticker("  AAPL  ")` expecting `"AAPL"` in `get_tickers()`. The snippet on line 187 drops `ticker = ticker.upper().strip()` from `MassiveDataSource.add_ticker()`. Keep defensive `.upper().strip()` in `add_ticker()` / `remove_ticker()` / `validate_ticker()` (or explicitly document updating those tests).
- **`untrack_if_unused()` after a failed trade deadlocks untracked Massive trades** (`planning/MARKET_INTERFACE.md:147, 219` vs. `planning/PLAN.md:393`):
  `PLAN.md §8` says trading an untracked ticker adds it to tracking and, if no price is cached yet (Massive real-time mode before the next poll), returns `400 "Price not yet available for XYZ, try again in a moment"`. If the service immediately calls `untrack_if_unused()` after that failed trade (`MARKET_INTERFACE.md:147`), the ticker is removed before the next poll ever runs, so retrying will fail forever.
  - **Cleanest fix**: In Massive real-time mode, `validate_ticker()` already calls `get_snapshot_ticker()` and receives the live snapshot—either have a `fetch_and_cache` / `add_ticker` path seed `PriceCache` from that snapshot so the trade fills immediately, or exclude the `"Price not yet available"` failure from calling `untrack_if_unused()`.

#### 3. Competing docs in `planning/` vs. `planning/archive/` and stale pointers in `CLAUDE.md` / `MARKET_DATA_SUMMARY.md`
- **Location**: `planning/{MARKET_INTERFACE,MARKET_SIMULATOR,MASSIVE_API}.md`, `planning/archive/{MARKET_INTERFACE,MARKET_SIMULATOR,MASSIVE_API}.md`, `CLAUDE.md:5`, `planning/MARKET_DATA_SUMMARY.md:3`
- **Issue**: Commit `5594a85` archived the original three docs into `planning/archive/`. Re-introducing active rewritten versions with the exact same filenames at `planning/` while leaving `CLAUDE.md` pointing agents to `planning/MARKET_DATA_SUMMARY.md` (*"Complete, tested, reviewed, all issues resolved"*) and `planning/archive/` creates ambiguity over which docs are authoritative—especially since `CLAUDE.md` is loaded into every agent's context.
- **Fix**: Update `CLAUDE.md` (and `planning/MARKET_DATA_SUMMARY.md`, as already noted in `MARKET_INTERFACE.md:249`) to point to the active `planning/MARKET_*.md` / `planning/MASSIVE_API.md` specs and note the pending `🔧` fixes, or consolidate/remove the superseded copies in `planning/archive/`.

---

### Medium

#### 4. Bumping `PriceCache.version` in `remove()` will not update SSE clients when the last ticker is removed
- **Location**: `planning/MARKET_INTERFACE.md:78, 118–119`, `backend/app/market/stream.py:80`
- **Issue**: `MARKET_INTERFACE.md:78` proposes bumping `version` inside `PriceCache.remove()` so SSE clients see removals immediately. However, `backend/app/market/stream.py:80` guards emission with `if prices:`, which is `False` when the last ticker is removed (`prices == {}`). As a result, SSE clients never receive the empty-dict update and continue displaying the removed ticker. Additionally, `remove()` should only bump `self._version` if the ticker was actually present (`if self._prices.pop(ticker, None) is not None: self._version += 1`) to avoid spurious SSE broadcasts on no-op removals.
- **Fix**: Add `stream.py` empty-map emission (or distinguish "never had prices yet" vs. "removed to empty") and conditional version bump to the change list in `MARKET_INTERFACE.md §7`.

#### 5. Edge cases in Massive EOD lookback, plan detection, and `validate_ticker()`
- **Location**: `planning/MASSIVE_API.md:206–233`, `planning/MARKET_INTERFACE.md:164–219`
- **Issues**:
  - **UTC vs. Eastern timezone & weekend quota waste** (`MASSIVE_API.md:209–220`): `date.today()` uses local time (UTC in `python:3.12-slim` Docker containers). Between 7/8 PM ET and midnight ET, UTC is already the next day, wasting one of Basic's 5 req/min calls on a future date. Stepping back 1 day at a time on a Monday before 8:15 PM ET (or Sunday) also hits Saturday and Sunday (3–4 calls out of the 5/min quota on startup). Use `datetime.now(ZoneInfo("America/New_York")).date()` and skip weekends (`while d.weekday() >= 5: d -= timedelta(days=1)`).
  - **Uninitialized `_mode`/`_eod` on empty start or startup timeout** (`MARKET_INTERFACE.md:165–177, 205`): If `start([])` is called with an empty ticker list, or if the first `_poll_snapshot()` hits the 10s `asyncio.wait_for` timeout on a Basic key, `_mode` is never switched to `"eod"` (and `_mode` / `_eod` aren't initialized in `__init__`). Initialize `self._mode = "realtime"` and `self._eod: dict[str, tuple[float, float]] = {}` in `__init__`, and also handle `403 NOT_AUTHORIZED` fallback inside `_loop()` so runtime retries can switch to EOD mode.
  - **`validate_ticker()` masks transient API errors as `"Unknown ticker"`** (`MASSIVE_API.md:227–232`, `MARKET_INTERFACE.md:216–217`): Catching every `BadResponse` and returning `False` treats `401` (bad key), `429` (rate limit), and `5xx` (outage) as `"Unknown ticker: AAPL"`. Check for `404` / `NOT_FOUND` to return `False`, and raise/log other errors. Also note explicitly that `validate_ticker()` must wrap `get_snapshot_ticker()` in `await asyncio.to_thread(...)`, and handle the case where `self._eod` is still empty in EOD mode after a startup timeout.

#### 6. Underspecified `PriceUpdate` edge cases and unguarded `MASSIVE_POLL_INTERVAL` parsing
- **Location**: `planning/MARKET_INTERFACE.md:51–61, 110`
- **Issues**:
  - `session_change_percent` (`line 56`) does not specify what to return when `session_open` is `None` or `0` (important because `session_open` defaults to `None` for backwards compatibility with existing `PriceUpdate(...)` calls), nor its rounding (`round(..., 4)` to match `change_percent` in `models.py:28` and `PLAN.md:234`). Also note that `PriceCache.update()` should set initial `session_open = round(price, 2)` to match `price` so the first tick has `session_change_percent == 0.0`.
  - `float(os.environ.get("MASSIVE_POLL_INTERVAL", "15"))` (`line 110`) raises `ValueError` if `MASSIVE_POLL_INTERVAL=""` (common in `.env` files, just like `MASSIVE_API_KEY=`) and accepts `<= 0` (which would spin-loop). Parse `(os.environ.get("MASSIVE_POLL_INTERVAL", "").strip() or "15")` and validate `> 0`. Also add `MASSIVE_POLL_INTERVAL` to the `PLAN.md §5` / `README.md` env-var docs if introducing it.

#### 7. `Stop` hook runs unconditionally on every turn without timeout, diff, or tool guards
- **Location**: `.claude/settings.json:8–19`
- **Issues**:
  - Triggers at the end of *every* Claude Code assistant turn (even read-only Q&A turns), adding latency, burning quota, and rewriting `planning/REVIEW.md` with no code changes.
  - No `"timeout"` field; Claude Code's default 60s hook timeout can kill an LLM review turn mid-run.
  - Committed in shared `.claude/settings.json`, so contributors without `agy` installed will see hook errors on every turn.
- **Fix**: Move the `hooks` block to `.claude/settings.local.json` (already gitignored globally) if personal, or guard it with `command -v agy`, a `git status` diff check excluding `planning/REVIEW.md`, and an explicit `"timeout": 300`:
  ```json
  {
    "type": "command",
    "timeout": 300,
    "command": "command -v agy >/dev/null 2>&1 || exit 0; [ -n \"$(git status --porcelain -- ':!planning/REVIEW.md')\" ] || exit 0; agy --mode=auto -p 'Please review all changes since the last commit and write feedback to planning/REVIEW.md'"
  }
  ```

---

### Low

#### 8. Minor inaccuracies and omissions in `planning/MASSIVE_API.md`
- **Broken section link (`line 82`)**: References `§5.3` for checking that a ticker exists; section 5 has no subsections—this should be `§4.3`.
- **Missing `GroupedDailyAgg` in model table (`lines 192–197`)**: The table lists `Agg` (`day`, `prev_day`), which has no `ticker` field, while §4.2 accesses `b.ticker` on items returned by `get_grouped_daily_aggs()` (`GroupedDailyAgg`). Adding a row for `GroupedDailyAgg` avoids confusion.
- **API key in query string (`lines 14, 243`)**: Mentioning `?apiKey=` is accurate to Massive's docs, but worth a one-line reminder to prefer the `Authorization: Bearer` header in application code so keys don't leak into HTTP/proxy logs.

#### 9. Minor math and test-spec nits in `planning/MARKET_SIMULATOR.md`
- **Complexity (`line 60`)**: Says Cholesky rebuild is `O(n²)` (matching a comment in `simulator.py:157`); building the correlation matrix is `O(n²)`, while Cholesky factorization itself is `O(n³)` (still negligible for `n < 50`).
- **Statistical test specification (`line 153`)**:
  - *"with `0.0`, no tick moves more than 6σ"* should specify `6·σ·√dt` (per-tick standard deviation), not annualized `σ` (which is 20–50% vs. ~0.006% per tick).
  - *"with `event_probability=1.0`, every tick moves at least 2%"* can occasionally flake at ~1.99% if a negative GBM draw + 2-dp rounding slightly offsets a +2.0% shock; suggest testing with `dt=0` or a slight tolerance (e.g. `>= 1.8%`).

#### 10. Minor `README.md`, formatting, and repo-hygiene polish
- **`README.md:11`**: Convert ``see `planning/MARKET_DATA_SUMMARY.md` `` to a clickable link (`[`planning/MARKET_DATA_SUMMARY.md`](planning/MARKET_DATA_SUMMARY.md)`) to match line 16. Also consider aligning line 11 (`✅ Complete`) and line 47 (`MASSIVE_API_KEY`) with `MARKET_INTERFACE.md:200` by noting that the free Massive tier only provides end-of-day prices and recommending the simulator for live-streaming demos.
- **`README.md:54`**: `FastAPI app (uv project) — market data lives in app/market/` slightly anticipates the planned FastAPI entrypoint (the Status table already clarifies this—optional polish).
- **`.claude/settings.json:7`**: Extra blank line between `"enabledPlugins"` and `"hooks"`.
- **Working-tree hygiene**: Add `planning/REVIEW.md` to `.gitignore` if hook-generated reviews are meant to stay local (preventing accidental commits with `git add .`), and remove the leftover empty `.claude/agents/` directory (`rmdir .claude/agents`).

---

## What Looks Good

- **High-impact API research (`planning/MASSIVE_API.md`)**: Verifying the pinned `massive==2.2.0` SDK source and current Massive plan limits caught a silent production bug (`last_trade.timestamp` → `AttributeError`) and a broken assumption about free-tier polling before the rest of the backend was built on top of it. Calling out unconfirmed items explicitly is great engineering discipline.
- **Clear, accurate simulator reference (`planning/MARKET_SIMULATOR.md`)**: Every parameter, correlation coefficient, `dt` derivation, and per-tick/hourly volatility calculation matches `backend/app/market/simulator.py` and `seed_prices.py`.
- **Well-scoped change list (`planning/MARKET_INTERFACE.md §7`)**: Catching the module-level `APIRouter` bug in `stream.py`, designing the `PriceUpdate` `session_open` extension with backwards-compatible field ordering, and calling out `MagicMock` masking real SDK bugs in `test_massive.py` are all spot-on.
- **Honest, runnable `README.md`**: Replacing the premature Docker quick start with `Status`, `Quick start (planned)`, and verified `uv sync --extra dev` / `uv run` commands gives an accurate picture of the repo today.
