# Market Data Backend — Detailed Design

**Status:** Design ready for implementation. It supersedes `planning/archive/MARKET_DATA_DESIGN.md`.
**Scope:** everything in `backend/app/market/`: the unified API, the GBM simulator, the Massive (Polygon.io) client, SSE streaming, and the tracked-ticker policy that sits on top of them.
**Inputs:** `PLAN.md` §3, §5, §6, §8; `MARKET_INTERFACE.md`; `MARKET_SIMULATOR.md`; `MASSIVE_API.md`; `REVIEW.md`; the existing code in `backend/app/market/`; and the source of the `massive` **2.2.0** SDK pinned in `uv.lock`.

> **Verification.** Every code block marked **(tested)** was put into a copy of `backend/`. There it passes the full suite: **101 tests** (the 60 existing non-Massive tests, plus the new tests in Appendix A), with `ruff check` clean and **94%** coverage of `app/market`. The Massive tests use **real** `massive` model objects (`TickerSnapshot.from_dict`, `GroupedDailyAgg.from_dict`) behind a fake client, so they would have caught the field-name bug described in `MASSIVE_API.md` §4.1. A live check (uvicorn + simulator, `GET /api/stream/prices`) returned `retry: 1000` and then frames in the §6 shape. Snippets marked **(sketch)** show how other modules plug in; they depend on DB code that doesn't exist yet.

---

## Table of contents

1. [Goals and non-goals](#1-goals-and-non-goals)
2. [Architecture](#2-architecture)
3. [File layout and change summary](#3-file-layout-and-change-summary)
4. [Data model: `models.py`](#4-data-model-modelspy)
5. [Price cache: `cache.py`](#5-price-cache-cachepy)
6. [Unified interface: `interface.py`](#6-unified-interface-interfacepy)
7. [Ticker rules: `tickers.py`](#7-ticker-rules-tickerspy)
8. [Simulator: `seed_prices.py`, `simulator.py`](#8-simulator)
9. [Massive client: `massive_client.py`](#9-massive-client-massive_clientpy)
10. [Factory: `factory.py`](#10-factory-factorypy)
11. [SSE stream: `stream.py`](#11-sse-stream-streampy)
12. [Tracked tickers: `tracking.py`](#12-tracked-tickers-trackingpy)
13. [Package exports: `__init__.py`](#13-package-exports-__init__py)
14. [App integration (lifespan, routes, error mapping)](#14-app-integration)
15. [Configuration](#15-configuration)
16. [Behaviours and edge cases](#16-behaviours-and-edge-cases)
17. [Testing strategy](#17-testing-strategy)
18. [Implementation checklist](#18-implementation-checklist)
19. [How the review findings are resolved](#19-how-the-review-findings-are-resolved)
- [Appendix A: test code](#appendix-a-test-code)

---

## 1. Goals and non-goals

| Goal | How |
|---|---|
| One API, two sources | `MarketDataSource` ABC; the factory picks the simulator or Massive from `MASSIVE_API_KEY` |
| Consumers never wait on the network | Sources **push** into `PriceCache`; consumers only **read** it |
| Live, believable prices with zero setup | GBM simulator with correlated sector moves and random events, ticking every 500 ms |
| Real data on any Massive plan | Plan detected at runtime: snapshot polling on paid plans, end-of-day bars on the free plan |
| Matches PLAN.md exactly | SSE payload per §6 (including `session_open`), ticker rules and 400 errors per §8, tracked set = watchlist ∪ positions |
| Robust | No poll error ever kills a background task; startup can't hang on the network; removals reach SSE clients |

**Non-goals:** WebSockets, order books, bid/ask, volume, market hours, historical prices, persistence of simulated prices across restarts.

---

## 2. Architecture

```
                    create_market_data_source(cache)          reads MASSIVE_API_KEY, MASSIVE_POLL_INTERVAL
                                  │
           ┌──────────────────────┴───────────────────────┐
  SimulatorDataSource                             MassiveDataSource
  GBMSimulator.step() every 0.5 s                 mode "realtime": get_snapshot_all every N s
                                                  mode "eod":      get_grouped_daily_aggs every 15 min
           └──────────────────────┬───────────────────────┘
                                  │ cache.update(ticker, price, ts)
                                  ▼
                             PriceCache  ── version counter (bumped on every update/remove)
                                  │ get / get_price / get_all
       ┌───────────────┬──────────┴─────────┬──────────────────┬────────────────┐
  SSE /api/stream   GET /api/portfolio   trade execution    LLM context     snapshot task
                                              │
                                        TickerTracker  ── decides add/remove on the source
                                        (watchlist ∪ positions, via is_needed(ticker) → DB)
```

### 2.1 Responsibilities

| Component | Owns | Does not |
|---|---|---|
| `PriceUpdate` | One immutable price point plus derived fields | Know where prices come from |
| `PriceCache` | The latest price per ticker, `previous_price`, `session_open`, `version` | Fetch anything |
| `MarketDataSource` | *How* and *when* prices are produced for a set of tickers | Decide *which* tickers (policy) |
| `TickerTracker` | *Which* tickers are tracked (PLAN.md §6 rules); validation errors for routes | Talk to the network directly |
| `stream.py` | SSE framing and change detection | Mutate anything |
| `tickers.py` | Format rule `^[A-Z.]{1,6}$` (PLAN.md §8) | Check existence (that's the source) |

### 2.2 Concurrency model

- **Everything runs on the single asyncio event loop.** Every source method and every `TickerTracker` method must be awaited from `async def` code (routes, services, the lifespan). `GBMSimulator` keeps its ticker list and Cholesky factor without a lock; calling it from a thread-pool (`def`) route could corrupt it mid-tick. **Routes that touch market data must be `async def`.**
- **Blocking I/O goes to a thread.** The `massive` client is synchronous (urllib3), so every call is wrapped in `asyncio.to_thread(...)`. Cache writes happen back on the loop after the thread returns.
- **`PriceCache` still uses a `threading.Lock`.** That's cheap insurance in case a future writer runs in a thread, and it makes `get_all()` an atomic snapshot.
- **Trade atomicity comes free.** Reading the fill price, checking cash and writing the DB happen with no `await` in between, so no other coroutine can interleave (see §14.3).

### 2.3 Data-flow timings

| Event | Simulator | Massive realtime | Massive EOD |
|---|---|---|---|
| App start → first price in cache | Immediately (seeded in `start()`) | First snapshot poll (≤ 10 s timeout) | First grouped-daily load (≤ 10 s timeout) |
| Cache → browser | ≤ 500 ms (SSE check interval) | ≤ 500 ms | ≤ 500 ms |
| Price changes | Every 500 ms | Every poll (default 15 s) | Once a day |
| New ticker gets a price | Immediately | Immediately (one single-ticker snapshot), else the next poll | Immediately, from memory |

---

## 3. File layout and change summary

```
backend/app/market/
├── __init__.py        CHANGED  exports the new names
├── models.py          CHANGED  session_open field, session_change_percent, to_dict keys
├── cache.py           CHANGED  carries session_open; remove() bumps version; timestamp=0 respected
├── interface.py       CHANGED  validate_ticker(), MarketDataUnavailableError
├── tickers.py         NEW      normalize_ticker(), InvalidTickerError
├── seed_prices.py     unchanged
├── simulator.py       CHANGED  validate_ticker(); normalises in add/remove
├── massive_client.py  REWRITE  real model fields, plan detection, EOD mode, seed-on-add, validate
├── factory.py         CHANGED  MASSIVE_POLL_INTERVAL (robust parsing)
├── stream.py          CHANGED  router built inside the factory; sends {} after the last removal
└── tracking.py        NEW      TickerTracker + UnknownTickerError / PriceUnavailableError

backend/tests/market/
├── test_massive.py        REWRITE  real SDK models + FakeClient (Appendix A.1)
├── test_session_open.py   NEW      (A.2)
├── test_stream.py         NEW      (A.3)
├── test_tracking.py       NEW      (A.4)
├── test_contract.py       NEW      same lifecycle suite for both sources (A.5)
└── test_models.py, test_cache.py, test_simulator*.py, test_factory.py   unchanged, still green
```

No new dependencies: `zoneinfo` is stdlib, and `massive`, `numpy` and `fastapi` are already in `pyproject.toml`. (Docker note: slim base images may not ship the system tz database. If `ZoneInfo("America/New_York")` raises `ZoneInfoNotFoundError` in the container, add the `tzdata` PyPI package to the dependencies, and `zoneinfo` will pick it up automatically.)

---

## 4. Data model: `models.py`

`PriceUpdate` is a frozen, slotted dataclass. `session_open` goes **after** `timestamp` and has a default, because existing tests and code build `PriceUpdate` positionally with four arguments.

| Field / property | Meaning | Used for |
|---|---|---|
| `price` | Latest price, rounded to 2 dp by the cache | Everything |
| `previous_price` | Price at the previous update (== `price` on the first update) | Flash direction |
| `timestamp` | Unix seconds (float) | Charts |
| `session_open` | First price recorded in this tracking period | Watchlist "change %" baseline |
| `change`, `change_percent`, `direction` | Tick over tick | Green/red flash |
| `session_change_percent` | vs `session_open`; `0.0` if the open is missing or 0 | Watchlist "change %" column |

Percentages are percent values (0.38 means 0.38%), rounded to 4 dp, as PLAN.md §6 requires.

**(tested)**

```python
"""Data models for market data."""

from __future__ import annotations

import time
from dataclasses import dataclass, field


@dataclass(frozen=True, slots=True)
class PriceUpdate:
    """Immutable snapshot of a single ticker's price at a point in time."""

    ticker: str
    price: float
    previous_price: float
    timestamp: float = field(default_factory=time.time)  # Unix seconds
    # First price recorded for this ticker in the current tracking period.
    # Defaults to None so existing positional constructions keep working.
    session_open: float | None = None

    @property
    def change(self) -> float:
        """Absolute tick-over-tick change."""
        return round(self.price - self.previous_price, 4)

    @property
    def change_percent(self) -> float:
        """Tick-over-tick change in percent (0.06 means 0.06%)."""
        if self.previous_price == 0:
            return 0.0
        return round((self.price - self.previous_price) / self.previous_price * 100, 4)

    @property
    def direction(self) -> str:
        """'up', 'down', or 'flat' versus the previous tick."""
        if self.price > self.previous_price:
            return "up"
        if self.price < self.previous_price:
            return "down"
        return "flat"

    @property
    def session_change_percent(self) -> float:
        """Change versus session_open in percent. 0.0 when there is no usable open."""
        if not self.session_open:  # None or 0
            return 0.0
        return round((self.price - self.session_open) / self.session_open * 100, 4)

    def to_dict(self) -> dict:
        """Serialize to exactly the SSE payload shape in PLAN.md §6."""
        return {
            "ticker": self.ticker,
            "price": self.price,
            "previous_price": self.previous_price,
            "timestamp": self.timestamp,
            "change": self.change,
            "change_percent": self.change_percent,
            "direction": self.direction,
            "session_open": self.session_open if self.session_open is not None else self.price,
            "session_change_percent": self.session_change_percent,
        }
```

Example `to_dict()` output (exactly the PLAN.md §6 shape):

```json
{"ticker": "AAPL", "price": 190.52, "previous_price": 190.41, "timestamp": 1764000000.123,
 "change": 0.11, "change_percent": 0.0578, "direction": "up",
 "session_open": 189.8, "session_change_percent": 0.3793}
```

---

## 5. Price cache: `cache.py`

Rules:

1. `update()` derives `previous_price` from the existing entry. The first update is `flat`.
2. `update()` **carries `session_open` forward**, or sets it to the rounded price on the first update, so the first frame has `session_change_percent == 0.0`.
3. `remove()` bumps `version` **only if the ticker existed**. SSE clients see the removal on the next check, and no-op removals don't cause spurious frames.
4. `remove()` discards `session_open`. Re-adding a ticker starts a new tracking period. That's correct for the simulator, which re-seeds a removed ticker, so the old open would give a misleading change %.
5. `timestamp=None` means "now". An explicit `0.0` is kept: the old `timestamp or time.time()` treated 0 as missing.

**(tested)**

```python
"""Thread-safe in-memory price cache."""

from __future__ import annotations

import time
from threading import Lock

from .models import PriceUpdate


class PriceCache:
    """Latest price per ticker. One writer (the active source), many readers."""

    def __init__(self) -> None:
        self._prices: dict[str, PriceUpdate] = {}
        self._lock = Lock()
        self._version: int = 0  # bumped on every change, read by SSE

    def update(self, ticker: str, price: float, timestamp: float | None = None) -> PriceUpdate:
        """Record a new price and return the resulting PriceUpdate.

        - previous_price comes from the existing entry (== price on first update)
        - session_open is carried forward, or set to the price on first update
        """
        with self._lock:
            ts = time.time() if timestamp is None else timestamp
            rounded = round(price, 2)
            prev = self._prices.get(ticker)

            update = PriceUpdate(
                ticker=ticker,
                price=rounded,
                previous_price=prev.price if prev else rounded,
                timestamp=ts,
                session_open=prev.session_open if prev else rounded,
            )
            self._prices[ticker] = update
            self._version += 1
            return update

    def get(self, ticker: str) -> PriceUpdate | None:
        with self._lock:
            return self._prices.get(ticker)

    def get_price(self, ticker: str) -> float | None:
        update = self.get(ticker)
        return update.price if update else None

    def get_all(self) -> dict[str, PriceUpdate]:
        """Shallow copy of all current prices."""
        with self._lock:
            return dict(self._prices)

    def remove(self, ticker: str) -> None:
        """Drop a ticker (and its session_open). Bumps version only if it existed."""
        with self._lock:
            if self._prices.pop(ticker, None) is not None:
                self._version += 1

    @property
    def version(self) -> int:
        return self._version

    def __len__(self) -> int:
        with self._lock:
            return len(self._prices)

    def __contains__(self, ticker: str) -> bool:
        with self._lock:
            return ticker in self._prices
```

Why a version counter: SSE checks every 500 ms. Comparing one integer is O(1). Diffing dicts is O(n) and would still miss "same price written again", which *is* a meaningful event (the flash resets to flat).

---

## 6. Unified interface: `interface.py`

One new method, `validate_ticker()`, and one new exception. Together they resolve the PLAN.md §8 requirement ("Massive mode: adding a ticker that returns no data is rejected with 400"). The old interface had no way to check that.

| Method | Contract |
|---|---|
| `start(tickers)` | Call once. Seeds the cache as far as the source can, then starts the background task. Must not hang (Massive: 10 s timeout) |
| `stop()` | Idempotent; no cache writes afterwards |
| `add_ticker(t)` | No-op if tracked. **Best effort** to have a price in the cache on return. Never raises for network errors |
| `remove_ticker(t)` | No-op if absent; also `cache.remove(t)` |
| `get_tickers()` | Current tracked list |
| `validate_ticker(t)` | `True` if the ticker can be priced, `False` if it does not exist; raises `MarketDataUnavailableError` if the source can't tell right now |

Sources normalise defensively (`.upper().strip()`) in `add/remove/validate`, so existing tests stay green. The *format* rule, though, is enforced once, above the source (§7).

**(tested)**

```python
"""Abstract interface for market data sources."""

from __future__ import annotations

from abc import ABC, abstractmethod


class MarketDataUnavailableError(Exception):
    """The source could not answer right now (network error, rate limit, not loaded yet).

    Distinct from "this ticker does not exist": callers turn it into a
    "try again in a moment" message instead of "unknown ticker".
    """


class MarketDataSource(ABC):
    """Contract for market data providers.

    Sources push prices into a shared PriceCache on their own schedule.
    Consumers read the cache; they never ask a source for a price.

    All methods must be called from the event loop (not from a thread pool).

    Lifecycle:
        source = create_market_data_source(cache)
        await source.start(["AAPL", "GOOGL"])
        await source.add_ticker("TSLA")
        await source.remove_ticker("GOOGL")
        await source.stop()
    """

    @abstractmethod
    async def start(self, tickers: list[str]) -> None:
        """Seed the cache (as far as possible) and start the background task. Call once."""

    @abstractmethod
    async def stop(self) -> None:
        """Cancel the background task. Idempotent. No cache writes afterwards."""

    @abstractmethod
    async def add_ticker(self, ticker: str) -> None:
        """Track a ticker. No-op if already tracked.

        Best effort: when this returns, the cache should already hold a price
        if the source can get one cheaply. Never raises for network errors.
        """

    @abstractmethod
    async def remove_ticker(self, ticker: str) -> None:
        """Stop tracking a ticker and remove it from the cache. No-op if absent."""

    @abstractmethod
    def get_tickers(self) -> list[str]:
        """Currently tracked tickers."""

    @abstractmethod
    async def validate_ticker(self, ticker: str) -> bool:
        """True if the source can provide prices for this ticker.

        Returns False for a ticker that does not exist.
        Raises MarketDataUnavailableError if the source cannot tell right now.
        """
```

---

## 7. Ticker rules: `tickers.py`

PLAN.md §8: trim, uppercase, match `^[A-Z.]{1,6}$`, otherwise 400. This applies to REST routes **and** LLM actions, so it lives in one shared function.

**(tested)**

```python
"""Ticker normalisation shared by the REST API and LLM actions (PLAN.md §8)."""

from __future__ import annotations

import re

TICKER_RE = re.compile(r"^[A-Z.]{1,6}$")


class InvalidTickerError(ValueError):
    """Ticker fails the format rule. API layer maps this to HTTP 400."""


def normalize_ticker(raw: str) -> str:
    """Trim + uppercase, then enforce ^[A-Z.]{1,6}$."""
    ticker = (raw or "").strip().upper()
    if not TICKER_RE.fullmatch(ticker):
        raise InvalidTickerError(f"Invalid ticker: {raw!r}")
    return ticker
```

```python
normalize_ticker(" brk.b ")  # "BRK.B"
normalize_ticker("AB1")      # InvalidTickerError → 400 {"detail": "Invalid ticker: 'AB1'"}
```

---

## 8. Simulator

The full rationale and parameter tables are in `MARKET_SIMULATOR.md`. Summary:

```
S(t+dt) = S(t) · exp((μ − σ²/2)·dt + σ·√dt·Z)        dt = 0.5 / (252 · 6.5 · 3600) ≈ 8.48e-8
Z = L · z,  z ~ N(0, I),  L = cholesky(C)            C from sector groups: tech 0.6, finance 0.5, other 0.3
event: p = 0.001 per tick per ticker → price *= 1 ± U(2%, 5%)
```

- Per-tick standard deviation is `σ·√dt`: for AAPL that's about 0.0064%, roughly 1.2¢. Per wall-clock hour it's about 0.54%, like a real trading hour.
- With 10 tickers at 2 ticks/s there's about one event every 50 s somewhere on the board.
- `L` is rebuilt only on add/remove. Building `C` is O(n²) and factoring it is O(n³), negligible for n < 50. All correlations are positive and ≥ 0.3, so `C` is always positive-definite.
- Full-precision prices are kept internally; only the output is rounded to 2 dp, so rounding never builds up.

### 8.1 `seed_prices.py`: unchanged

```python
"""Seed prices and per-ticker parameters for the market simulator."""

# Realistic starting prices for the default watchlist (as of project creation)
SEED_PRICES: dict[str, float] = {
    "AAPL": 190.00,
    "GOOGL": 175.00,
    "MSFT": 420.00,
    "AMZN": 185.00,
    "TSLA": 250.00,
    "NVDA": 800.00,
    "META": 500.00,
    "JPM": 195.00,
    "V": 280.00,
    "NFLX": 600.00,
}

# Per-ticker GBM parameters
# sigma: annualized volatility (higher = more price movement)
# mu: annualized drift / expected return
TICKER_PARAMS: dict[str, dict[str, float]] = {
    "AAPL": {"sigma": 0.22, "mu": 0.05},
    "GOOGL": {"sigma": 0.25, "mu": 0.05},
    "MSFT": {"sigma": 0.20, "mu": 0.05},
    "AMZN": {"sigma": 0.28, "mu": 0.05},
    "TSLA": {"sigma": 0.50, "mu": 0.03},  # High volatility
    "NVDA": {"sigma": 0.40, "mu": 0.08},  # High volatility, strong drift
    "META": {"sigma": 0.30, "mu": 0.05},
    "JPM": {"sigma": 0.18, "mu": 0.04},  # Low volatility (bank)
    "V": {"sigma": 0.17, "mu": 0.04},  # Low volatility (payments)
    "NFLX": {"sigma": 0.35, "mu": 0.05},
}

# Default parameters for tickers not in the list above (dynamically added)
DEFAULT_PARAMS: dict[str, float] = {"sigma": 0.25, "mu": 0.05}

# Correlation groups for the simulator's Cholesky decomposition
# Tickers in the same group have higher intra-group correlation
CORRELATION_GROUPS: dict[str, set[str]] = {
    "tech": {"AAPL", "GOOGL", "MSFT", "AMZN", "META", "NVDA", "NFLX"},
    "finance": {"JPM", "V"},
}

# Correlation coefficients
INTRA_TECH_CORR = 0.6  # Tech stocks move together
INTRA_FINANCE_CORR = 0.5  # Finance stocks move together
CROSS_GROUP_CORR = 0.3  # Between sectors / unknown tickers
TSLA_CORR = 0.3  # TSLA does its own thing
```

To make a new ticker realistic, add it to `SEED_PRICES`, `TICKER_PARAMS` and, optionally, `CORRELATION_GROUPS`. No code change is needed.

### 8.2 `simulator.py`

Changes from today's file: `validate_ticker()` returns `True` (PLAN.md §8: in simulator mode any well-formed ticker is accepted), and `add_ticker`/`remove_ticker` normalise their argument. **(tested)**

```python
"""GBM-based market simulator."""

from __future__ import annotations

import asyncio
import logging
import math
import random

import numpy as np

from .cache import PriceCache
from .interface import MarketDataSource
from .seed_prices import (
    CORRELATION_GROUPS,
    CROSS_GROUP_CORR,
    DEFAULT_PARAMS,
    INTRA_FINANCE_CORR,
    INTRA_TECH_CORR,
    SEED_PRICES,
    TICKER_PARAMS,
    TSLA_CORR,
)

logger = logging.getLogger(__name__)


class GBMSimulator:
    """Geometric Brownian Motion simulator for correlated stock prices.

    Math:
        S(t+dt) = S(t) * exp((mu - sigma^2/2) * dt + sigma * sqrt(dt) * Z)

    Where:
        S(t)   = current price
        mu     = annualized drift (expected return)
        sigma  = annualized volatility
        dt     = time step as fraction of a trading year
        Z      = correlated standard normal random variable

    The tiny dt (~8.5e-8 for 500ms ticks over 252 trading days * 6.5h/day)
    produces sub-cent moves per tick that accumulate naturally over time.
    """

    # 500ms expressed as a fraction of a trading year
    # 252 trading days * 6.5 hours/day * 3600 seconds/hour = 5,896,800 seconds
    TRADING_SECONDS_PER_YEAR = 252 * 6.5 * 3600  # 5,896,800
    DEFAULT_DT = 0.5 / TRADING_SECONDS_PER_YEAR  # ~8.48e-8

    def __init__(
        self,
        tickers: list[str],
        dt: float = DEFAULT_DT,
        event_probability: float = 0.001,
    ) -> None:
        self._dt = dt
        self._event_prob = event_probability

        # Per-ticker state
        self._tickers: list[str] = []
        self._prices: dict[str, float] = {}
        self._params: dict[str, dict[str, float]] = {}

        # Cholesky decomposition of the correlation matrix (for correlated moves)
        self._cholesky: np.ndarray | None = None

        # Initialize all starting tickers
        for ticker in tickers:
            self._add_ticker_internal(ticker)
        self._rebuild_cholesky()

    # --- Public API ---

    def step(self) -> dict[str, float]:
        """Advance all tickers by one time step. Returns {ticker: new_price}.

        This is the hot path — called every 500ms. Keep it fast.
        """
        n = len(self._tickers)
        if n == 0:
            return {}

        # Generate n independent standard normal draws
        z_independent = np.random.standard_normal(n)

        # Apply Cholesky to get correlated draws
        if self._cholesky is not None:
            z_correlated = self._cholesky @ z_independent
        else:
            z_correlated = z_independent

        result: dict[str, float] = {}
        for i, ticker in enumerate(self._tickers):
            params = self._params[ticker]
            mu = params["mu"]
            sigma = params["sigma"]

            # GBM: S(t+dt) = S(t) * exp((mu - 0.5*sigma^2)*dt + sigma*sqrt(dt)*Z)
            drift = (mu - 0.5 * sigma**2) * self._dt
            diffusion = sigma * math.sqrt(self._dt) * z_correlated[i]
            self._prices[ticker] *= math.exp(drift + diffusion)

            # Random event: ~0.1% chance per tick per ticker
            # With 10 tickers at 2 ticks/sec, expect an event ~every 50 seconds
            if random.random() < self._event_prob:
                shock_magnitude = random.uniform(0.02, 0.05)
                shock_sign = random.choice([-1, 1])
                self._prices[ticker] *= 1 + shock_magnitude * shock_sign
                logger.debug(
                    "Random event on %s: %.1f%% %s",
                    ticker,
                    shock_magnitude * 100,
                    "up" if shock_sign > 0 else "down",
                )

            result[ticker] = round(self._prices[ticker], 2)

        return result

    def add_ticker(self, ticker: str) -> None:
        """Add a ticker to the simulation. Rebuilds the correlation matrix."""
        if ticker in self._prices:
            return
        self._add_ticker_internal(ticker)
        self._rebuild_cholesky()

    def remove_ticker(self, ticker: str) -> None:
        """Remove a ticker from the simulation. Rebuilds the correlation matrix."""
        if ticker not in self._prices:
            return
        self._tickers.remove(ticker)
        del self._prices[ticker]
        del self._params[ticker]
        self._rebuild_cholesky()

    def get_price(self, ticker: str) -> float | None:
        """Current price for a ticker, or None if not tracked."""
        return self._prices.get(ticker)

    def get_tickers(self) -> list[str]:
        """Return the list of currently tracked tickers."""
        return list(self._tickers)

    # --- Internals ---

    def _add_ticker_internal(self, ticker: str) -> None:
        """Add a ticker without rebuilding Cholesky (for batch initialization)."""
        if ticker in self._prices:
            return
        self._tickers.append(ticker)
        self._prices[ticker] = SEED_PRICES.get(ticker, random.uniform(50.0, 300.0))
        self._params[ticker] = TICKER_PARAMS.get(ticker, dict(DEFAULT_PARAMS))

    def _rebuild_cholesky(self) -> None:
        """Rebuild the Cholesky decomposition of the ticker correlation matrix.

        Called whenever tickers are added or removed. O(n^2) but n < 50.
        """
        n = len(self._tickers)
        if n <= 1:
            self._cholesky = None
            return

        # Build the correlation matrix
        corr = np.eye(n)
        for i in range(n):
            for j in range(i + 1, n):
                rho = self._pairwise_correlation(self._tickers[i], self._tickers[j])
                corr[i, j] = rho
                corr[j, i] = rho

        self._cholesky = np.linalg.cholesky(corr)

    @staticmethod
    def _pairwise_correlation(t1: str, t2: str) -> float:
        """Determine correlation between two tickers based on sector grouping.

        Correlation structure:
          - Same tech sector:   0.6
          - Same finance sector: 0.5
          - TSLA with anything: 0.3 (it does its own thing)
          - Cross-sector:       0.3
          - Unknown tickers:    0.3
        """
        tech = CORRELATION_GROUPS["tech"]
        finance = CORRELATION_GROUPS["finance"]

        # TSLA is in tech set but behaves independently
        if t1 == "TSLA" or t2 == "TSLA":
            return TSLA_CORR

        if t1 in tech and t2 in tech:
            return INTRA_TECH_CORR
        if t1 in finance and t2 in finance:
            return INTRA_FINANCE_CORR

        return CROSS_GROUP_CORR


class SimulatorDataSource(MarketDataSource):
    """MarketDataSource backed by the GBM simulator.

    Runs a background asyncio task that calls GBMSimulator.step() every
    `update_interval` seconds and writes results to the PriceCache.
    """

    def __init__(
        self,
        price_cache: PriceCache,
        update_interval: float = 0.5,
        event_probability: float = 0.001,
    ) -> None:
        self._cache = price_cache
        self._interval = update_interval
        self._event_prob = event_probability
        self._sim: GBMSimulator | None = None
        self._task: asyncio.Task | None = None

    async def start(self, tickers: list[str]) -> None:
        self._sim = GBMSimulator(
            tickers=tickers,
            event_probability=self._event_prob,
        )
        # Seed the cache with initial prices so SSE has data immediately
        for ticker in tickers:
            price = self._sim.get_price(ticker)
            if price is not None:
                self._cache.update(ticker=ticker, price=price)
        self._task = asyncio.create_task(self._run_loop(), name="simulator-loop")
        logger.info("Simulator started with %d tickers", len(tickers))

    async def stop(self) -> None:
        if self._task and not self._task.done():
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
        self._task = None
        logger.info("Simulator stopped")

    async def add_ticker(self, ticker: str) -> None:
        ticker = ticker.upper().strip()
        if self._sim:
            self._sim.add_ticker(ticker)
            # Seed cache immediately so the ticker has a price right away
            price = self._sim.get_price(ticker)
            if price is not None:
                self._cache.update(ticker=ticker, price=price)
            logger.info("Simulator: added ticker %s", ticker)

    async def remove_ticker(self, ticker: str) -> None:
        ticker = ticker.upper().strip()
        if self._sim:
            self._sim.remove_ticker(ticker)
        self._cache.remove(ticker)
        logger.info("Simulator: removed ticker %s", ticker)

    def get_tickers(self) -> list[str]:
        return self._sim.get_tickers() if self._sim else []

    async def validate_ticker(self, ticker: str) -> bool:
        """The simulator can price any ticker that passed the format check."""
        return True

    async def _run_loop(self) -> None:
        """Core loop: step the simulation, write to cache, sleep."""
        while True:
            try:
                if self._sim:
                    prices = self._sim.step()
                    for ticker, price in prices.items():
                        self._cache.update(ticker=ticker, price=price)
            except Exception:
                logger.exception("Simulator step failed")
            await asyncio.sleep(self._interval)
```

Usage:

```python
cache = PriceCache()
sim = SimulatorDataSource(cache)              # update_interval=0.5, event_probability=0.001
await sim.start(["AAPL", "MSFT"])
cache.get("AAPL").price                       # 190.0 straight away (seed)
await sim.add_ticker("PYPL")                  # unknown → seed uniform(50, 300); priced at once
await asyncio.sleep(1); cache.get("PYPL")     # moved by ~2 ticks
await sim.stop()
```

---

## 9. Massive client: `massive_client.py`

### 9.1 What the API allows (from `MASSIVE_API.md`)

| Plan | Snapshot access | What we use | Interval | Price behaviour in UI |
|---|---|---|---|---|
| Basic (free, 5 req/min) | **No** (`403 NOT_AUTHORIZED`) | Grouped daily: all US stocks in one call | 15 min | Static: last close |
| Starter / Developer | 15-min delayed | Full Market Snapshot: all tracked tickers in one call | `MASSIVE_POLL_INTERVAL` (default 15 s) | Moves, delayed |
| Advanced / Business | Real-time | Full Market Snapshot | 2–5 s recommended | Live |

So the source has **two modes** and finds out which one applies at runtime: it tries a snapshot, and a `403 NOT_AUTHORIZED` switches it to EOD mode. No configuration is needed.

### 9.2 SDK facts this code relies on (verified in `massive` 2.2.0 source)

| Fact | Consequence |
|---|---|
| `RESTClient` is synchronous (urllib3) | Every call goes through `asyncio.to_thread` |
| Any non-200 → `BadResponse(body_text)`; there's **no status attribute** | Tell errors apart by body text: `NOT_AUTHORIZED` (403), `NOT_FOUND` (404) |
| urllib3 retries 413/429/499/5xx 3× with backoff; once exhausted it raises `urllib3.exceptions.MaxRetryError`, **not** `BadResponse` | Poll and validate code must also catch generic `Exception` |
| A missing result key returns `[]`, not an object | `get_snapshot_ticker` may return `[]`; check `isinstance(snap, TickerSnapshot)` |
| `LastTrade` has `price` and `sip_timestamp` (**ns**); there is **no `timestamp`** | The old code's `last_trade.timestamp` raised on every ticker, so Massive mode produced nothing |
| `MinuteSnapshot.timestamp` and `Agg.timestamp` are **ms**; `TickerSnapshot.updated` is **ns** | See `extract_price()` |
| `GroupedDailyAgg` has `ticker` (from JSON `T`), `close`, `timestamp` (ms) | See `fetch_eod_all()` |

### 9.3 Price extraction

Use the first source that is present. The order follows plan entitlements and time of day:

| Priority | Field | Present when | Timestamp |
|---|---|---|---|
| 1 | `last_trade.price` | Plan includes trades (Developer+) | `sip_timestamp / 1e9` |
| 2 | `min.close` | Starter (no trades); during the session | `min.timestamp / 1e3` |
| 3 | `day.close` | After today's first trade | `updated / 1e9` |
| 4 | `prev_day.close` | Before today's first trade (snapshot is cleared nightly) | `updated / 1e9` |

A missing timestamp gives `None`, and the cache then uses the current time. It never gives `0.0`.

### 9.4 End-of-day loading

- One `get_grouped_daily_aggs(date)` returns **every** US stock, so `_eod` holds the whole market (~11k entries, ~1–2 MB). Adding or validating any ticker in EOD mode then costs **zero** requests.
- The date is computed in **US/Eastern**, not container UTC, and weekends are skipped. Today's bars give `403` on Basic until ~8:15 PM ET, and a holiday gives `[]`. In both cases we step back to the previous weekday, trying at most 4 dates. A typical load costs 1–2 requests.
- Request budget on Basic: startup costs 1 snapshot (403, which urllib3 doesn't retry) plus 1–2 grouped calls, then 1–2 calls every 15 min. That stays well under 5/min.

### 9.5 Error handling matrix

| Situation | Behaviour |
|---|---|
| Poll fails (network, 5xx, 429 retries exhausted, bad JSON) | Logged; the loop retries next interval; the cache keeps its last prices |
| Snapshot returns `403 NOT_AUTHORIZED` (at start, in a poll, on add, or on validate) | Switch to EOD mode once; load grouped daily |
| First poll takes more than 10 s | `start()` returns anyway; the loop retries at the normal interval |
| EOD mode but nothing loaded yet | The loop retries at `poll_interval` (not 15 min) until data arrives; `validate_ticker` raises `MarketDataUnavailableError` |
| Snapshot for a ticker with no usable price | Warning; skipped |
| Ticker removed while a poll is in flight | Its result is discarded, so it doesn't reappear in the cache |
| `validate_ticker` gets `NOT_FOUND`, or an OK response with no price | `False` → 400 "Unknown ticker: XYZ" |
| `validate_ticker` gets any other error | `MarketDataUnavailableError` → 400 "Could not verify XYZ right now, try again in a moment" (it is **not** reported as "unknown ticker") |
| Invalid API key (401) | Every poll logs an error, so the server log makes it obvious. Prices stay empty and positions fall back to `avg_cost` (PLAN.md §8) |

> **Unconfirmed:** the exact body Massive returns for an unknown ticker on the single-ticker snapshot. `_is_not_found()` accepts both `NOT_FOUND` and `NotFound`. A real 404 body with a different status string would surface as "Could not verify… try again", which fails safe. Check this once with a real key and adjust `_is_not_found()` if needed.

### 9.6 Code **(tested)**

```python
"""Massive (formerly Polygon.io) REST client for real market data.

Two modes, picked at runtime from what the API key is entitled to:

- "realtime": Full Market Snapshot, one request per poll for all tickers
  (Starter/Developer: 15-min delayed, Advanced/Business: real-time).
- "eod": grouped daily bars for the whole market (free Basic plan, which
  has no snapshot access). Refreshed every 15 minutes; prices are static.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import date, datetime, timedelta
from typing import Literal
from zoneinfo import ZoneInfo

from massive import RESTClient
from massive.exceptions import BadResponse
from massive.rest.models import SnapshotMarketType, TickerSnapshot

from .cache import PriceCache
from .interface import MarketDataSource, MarketDataUnavailableError

logger = logging.getLogger(__name__)

NY = ZoneInfo("America/New_York")
PriceAndTime = tuple[float, float | None]  # (price, unix seconds or None)


# --------------------------------------------------------------------------- helpers


def _is_not_authorized(err: BadResponse) -> bool:
    """403 'plan does not include this data' (e.g. snapshots on Basic)."""
    return "NOT_AUTHORIZED" in str(err)


def _is_not_found(err: BadResponse) -> bool:
    """404 unknown ticker. Massive's exact body is unconfirmed, so accept both spellings."""
    body = str(err).upper()
    return "NOT_FOUND" in body or "NOTFOUND" in body


def extract_price(snap: TickerSnapshot) -> PriceAndTime | None:
    """Best available price from a snapshot, falling back by plan and time of day.

    Returns (price, unix_seconds) or None. The timestamp may be None, in which
    case PriceCache uses the current time.
    """
    lt = snap.last_trade
    if lt and lt.price:  # Developer+ (plan includes trades)
        return lt.price, (lt.sip_timestamp / 1e9 if lt.sip_timestamp else None)  # ns → s
    m = snap.min
    if m and m.close:  # Starter: latest minute bar
        return m.close, (m.timestamp / 1e3 if m.timestamp else None)  # ms → s
    updated = snap.updated / 1e9 if snap.updated else None  # ns → s
    if snap.day and snap.day.close:
        return snap.day.close, updated
    if snap.prev_day and snap.prev_day.close:  # before today's first trade
        return snap.prev_day.close, updated
    return None


def latest_trading_day_candidates(now: datetime | None = None, count: int = 4) -> list[date]:
    """Most recent weekdays in US/Eastern, newest first (today included if a weekday)."""
    d = (now or datetime.now(NY)).astimezone(NY).date()
    out: list[date] = []
    while len(out) < count:
        if d.weekday() < 5:
            out.append(d)
        d -= timedelta(days=1)
    return out


def fetch_eod_all(client: RESTClient, now: datetime | None = None) -> dict[str, PriceAndTime]:
    """Latest published daily close for EVERY US stock: {ticker: (close, unix_seconds)}.

    Synchronous; run it with asyncio.to_thread. Usually costs 1-2 requests:
    on Basic, today's bars return 403 until ~8:15 PM ET, and holidays return
    an empty list, so we step back over recent weekdays.
    """
    for d in latest_trading_day_candidates(now):
        try:
            bars = client.get_grouped_daily_aggs(date=d.isoformat(), adjusted=True)
        except BadResponse as e:
            if _is_not_authorized(e):  # not published yet for this date
                continue
            raise
        if bars:
            return {
                b.ticker: (b.close, b.timestamp / 1e3 if b.timestamp else None)
                for b in bars
                if b.ticker and b.close
            }
    return {}


# --------------------------------------------------------------------------- source


class MassiveDataSource(MarketDataSource):
    """MarketDataSource backed by the Massive REST API (polling, no WebSockets)."""

    EOD_REFRESH_INTERVAL = 15 * 60.0  # end-of-day data changes once a day
    START_TIMEOUT = 10.0  # don't let a slow API block app startup

    def __init__(
        self,
        api_key: str,
        price_cache: PriceCache,
        poll_interval: float = 15.0,
        client: RESTClient | None = None,  # injectable for tests
    ) -> None:
        self._api_key = api_key
        self._cache = price_cache
        self._interval = poll_interval
        self._client = client
        self._tickers: list[str] = []
        self._task: asyncio.Task | None = None
        self._mode: Literal["realtime", "eod"] = "realtime"
        self._eod: dict[str, PriceAndTime] = {}  # whole market, eod mode only

    @property
    def mode(self) -> str:
        return self._mode

    # ----------------------------------------------------------------- lifecycle

    async def start(self, tickers: list[str]) -> None:
        if self._client is None:
            self._client = RESTClient(api_key=self._api_key)
        self._tickers = list(dict.fromkeys(t.upper().strip() for t in tickers))
        try:
            await asyncio.wait_for(self._poll_once(), timeout=self.START_TIMEOUT)
        except TimeoutError:
            logger.warning("Massive: first poll timed out; the background loop will retry")
        self._task = asyncio.create_task(self._poll_loop(), name="massive-poller")
        logger.info("Massive started: %d tickers, mode=%s", len(self._tickers), self._mode)

    async def stop(self) -> None:
        if self._task and not self._task.done():
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
        self._task = None
        logger.info("Massive stopped")

    # ----------------------------------------------------------------- tickers

    async def add_ticker(self, ticker: str) -> None:
        ticker = ticker.upper().strip()
        if ticker in self._tickers:
            return
        self._tickers.append(ticker)
        if self._mode == "eod":
            self._write_eod([ticker])  # free: already in memory
        else:
            await self._seed_one(ticker)  # 1 request, so a trade can fill right away

    async def remove_ticker(self, ticker: str) -> None:
        ticker = ticker.upper().strip()
        self._tickers = [t for t in self._tickers if t != ticker]
        self._cache.remove(ticker)

    def get_tickers(self) -> list[str]:
        return list(self._tickers)

    async def validate_ticker(self, ticker: str) -> bool:
        ticker = ticker.upper().strip()
        if self._mode == "realtime":
            try:
                snap = await asyncio.to_thread(
                    self._client.get_snapshot_ticker, SnapshotMarketType.STOCKS, ticker
                )
            except BadResponse as e:
                if _is_not_found(e):
                    return False
                if not _is_not_authorized(e):
                    raise MarketDataUnavailableError(f"Massive error: {e}") from e
                await self._switch_to_eod()  # fall through to the eod check
            except Exception as e:  # network, retries exhausted on 429/5xx, ...
                raise MarketDataUnavailableError(f"Massive unreachable: {e}") from e
            else:
                return isinstance(snap, TickerSnapshot) and extract_price(snap) is not None
        if not self._eod:
            raise MarketDataUnavailableError("End-of-day prices not loaded yet")
        return ticker in self._eod

    # ----------------------------------------------------------------- polling

    async def _poll_loop(self) -> None:
        """First poll already ran in start(); keep polling until cancelled."""
        while True:
            # EOD data changes once a day, but retry quickly until we have some.
            slow = self._mode == "eod" and bool(self._eod)
            await asyncio.sleep(self.EOD_REFRESH_INTERVAL if slow else self._interval)
            await self._poll_once()

    async def _poll_once(self) -> None:
        """One cycle. Never raises: a failed poll is logged and retried next cycle."""
        try:
            if self._mode == "realtime":
                await self._poll_snapshot()
            else:
                await self._load_eod()
        except BadResponse as e:
            if self._mode == "realtime" and _is_not_authorized(e):
                await self._switch_to_eod_safely()
            else:
                logger.error("Massive poll failed: %s", e)
        except Exception as e:  # e.g. urllib3 MaxRetryError after repeated 429s
            logger.error("Massive poll failed: %s", e)

    async def _poll_snapshot(self) -> None:
        tickers = list(self._tickers)  # copy: the list may change while we await
        if not tickers:
            return
        snaps = await asyncio.to_thread(
            self._client.get_snapshot_all, market_type=SnapshotMarketType.STOCKS, tickers=tickers
        )
        written = sum(self._write_snapshot(s) for s in snaps)
        logger.debug("Massive poll: %d/%d tickers updated", written, len(tickers))

    def _write_snapshot(self, snap: TickerSnapshot) -> bool:
        # Skip tickers removed while the request was in flight, or they'd reappear.
        if not snap.ticker or snap.ticker not in self._tickers:
            return False
        found = extract_price(snap)
        if found is None:
            logger.warning("Massive: no usable price for %s", snap.ticker)
            return False
        self._cache.update(snap.ticker, found[0], found[1])
        return True

    async def _seed_one(self, ticker: str) -> None:
        """Best-effort immediate price for a newly added ticker (realtime mode)."""
        try:
            snap = await asyncio.to_thread(
                self._client.get_snapshot_ticker, SnapshotMarketType.STOCKS, ticker
            )
            if isinstance(snap, TickerSnapshot):
                self._write_snapshot(snap)
        except BadResponse as e:
            if _is_not_authorized(e):
                await self._switch_to_eod_safely()
            else:
                logger.warning("Massive: could not seed %s now: %s", ticker, e)
        except Exception as e:
            logger.warning("Massive: could not seed %s now: %s", ticker, e)

    # ----------------------------------------------------------------- end-of-day mode

    async def _switch_to_eod(self) -> None:
        if self._mode != "eod":
            logger.warning(
                "Massive plan has no snapshot access; using end-of-day prices "
                "(static). The simulator gives a livelier demo."
            )
            self._mode = "eod"
        await self._load_eod()

    async def _switch_to_eod_safely(self) -> None:
        try:
            await self._switch_to_eod()
        except Exception as e:
            logger.error("Massive end-of-day load failed: %s", e)

    async def _load_eod(self) -> None:
        eod = await asyncio.to_thread(fetch_eod_all, self._client)
        if eod:
            self._eod = eod
        self._write_eod(list(self._tickers))

    def _write_eod(self, tickers: list[str]) -> None:
        for t in tickers:
            if t in self._eod:
                price, ts = self._eod[t]
                self._cache.update(t, price, ts)
```

### 9.7 Usage

```python
cache = PriceCache()
src = MassiveDataSource(api_key=key, price_cache=cache, poll_interval=5.0)
await src.start(["AAPL", "MSFT"])
src.mode                          # "realtime" on paid plans, "eod" on Basic
await src.validate_ticker("PYPL")  # True / False / raises MarketDataUnavailableError
await src.add_ticker("PYPL")       # realtime: 1 request, price cached immediately if possible
await src.stop()
```

---

## 10. Factory: `factory.py`

- `MASSIVE_API_KEY` set and non-blank → `MassiveDataSource`; otherwise → `SimulatorDataSource`.
- `MASSIVE_POLL_INTERVAL` (seconds) is optional. If it's empty, non-numeric or ≤ 0, the default of 15 is used with a warning. An empty value is common in `.env` files (`MASSIVE_POLL_INTERVAL=`), and 0 would make the loop spin.
- The source is returned **unstarted**.

**(tested)**

```python
"""Factory for creating market data sources."""

from __future__ import annotations

import logging
import os

from .cache import PriceCache
from .interface import MarketDataSource
from .massive_client import MassiveDataSource
from .simulator import SimulatorDataSource

logger = logging.getLogger(__name__)

DEFAULT_MASSIVE_POLL_INTERVAL = 15.0


def _poll_interval_from_env() -> float:
    """MASSIVE_POLL_INTERVAL in seconds. Empty/invalid/<=0 falls back to the default."""
    raw = os.environ.get("MASSIVE_POLL_INTERVAL", "").strip()
    if not raw:
        return DEFAULT_MASSIVE_POLL_INTERVAL
    try:
        value = float(raw)
    except ValueError:
        logger.warning("Ignoring invalid MASSIVE_POLL_INTERVAL=%r", raw)
        return DEFAULT_MASSIVE_POLL_INTERVAL
    if value <= 0:
        logger.warning("Ignoring non-positive MASSIVE_POLL_INTERVAL=%r", raw)
        return DEFAULT_MASSIVE_POLL_INTERVAL
    return value


def create_market_data_source(price_cache: PriceCache) -> MarketDataSource:
    """MASSIVE_API_KEY set and non-blank → Massive; otherwise → simulator. Returned unstarted."""
    api_key = os.environ.get("MASSIVE_API_KEY", "").strip()
    if api_key:
        interval = _poll_interval_from_env()
        logger.info("Market data source: Massive API (poll every %.1fs)", interval)
        return MassiveDataSource(api_key=api_key, price_cache=price_cache, poll_interval=interval)
    logger.info("Market data source: GBM simulator")
    return SimulatorDataSource(price_cache=price_cache)
```

---

## 11. SSE stream: `stream.py`

- `create_stream_router(cache)` builds a **new** `APIRouter` on each call. Today's module-level router registered the route twice when the factory was called twice, e.g. once per test app.
- Wire format: the first frame is `retry: 1000`. After that, a `data: {...}` frame (all tracked tickers, keyed by ticker) is sent **only when `cache.version` changed** since the last check. The check runs every 500 ms.
- An **empty object `{}` is sent too**. Previously `if prices:` meant clients never learned that the last ticker had been removed. The frontend must treat each frame as the full current set.
- Disconnects are detected with `request.is_disconnected()`. Cancellation is *not* swallowed; a `finally` handles logging.

**(tested)**

```python
"""SSE streaming endpoint for live price updates."""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import AsyncGenerator

from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse

from .cache import PriceCache

logger = logging.getLogger(__name__)


def create_stream_router(price_cache: PriceCache, interval: float = 0.5) -> APIRouter:
    """Build a fresh router per call (safe to call once per app / per test)."""
    router = APIRouter(prefix="/api/stream", tags=["streaming"])

    @router.get("/prices")
    async def stream_prices(request: Request) -> StreamingResponse:
        return StreamingResponse(
            generate_events(price_cache, request, interval),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            },
        )

    return router


async def generate_events(
    price_cache: PriceCache,
    request: Request,
    interval: float = 0.5,
) -> AsyncGenerator[str, None]:
    """Yield `retry: 1000`, then one `data:` frame each time the cache version changes.

    Every frame carries all tracked tickers. An empty object `{}` is sent too,
    so clients learn when the last ticker has been removed.
    """
    yield "retry: 1000\n\n"
    last_version = -1
    client = request.client.host if request.client else "unknown"
    logger.info("SSE client connected: %s", client)
    try:
        while not await request.is_disconnected():
            version = price_cache.version
            if version != last_version:
                last_version = version
                payload = {t: u.to_dict() for t, u in price_cache.get_all().items()}
                yield f"data: {json.dumps(payload)}\n\n"
            await asyncio.sleep(interval)
    finally:
        logger.info("SSE client disconnected: %s", client)
```

Wire example (captured from the live check):

```
retry: 1000

data: {"AAPL": {"ticker": "AAPL", "price": 190.06, "previous_price": 190.04, "timestamp": 1796932200.29, "change": 0.02, "change_percent": 0.0105, "direction": "up", "session_open": 190.0, "session_change_percent": 0.0316}, "GOOGL": {...}}

```

Frontend side (for reference):

```ts
const es = new EventSource("/api/stream/prices");
es.onopen = () => setStatus("connected");
es.onerror = () => setStatus(es.readyState === EventSource.CONNECTING ? "reconnecting" : "disconnected");
es.onmessage = (e) => applyPrices(JSON.parse(e.data) as Record<string, PriceUpdate>); // full set each time
```

---

## 12. Tracked tickers: `tracking.py`

PLAN.md §6: the source tracks **watchlist ∪ tickers with open positions**. That's policy, so it stays *out* of the sources. `TickerTracker` wraps the source and asks the DB through a single callable, `is_needed(ticker) -> bool`, which is true if the ticker is on the watchlist or held. It also turns source answers into the two 400-level errors the routes need.

The key simplification is **"always call `release()` after the DB change."** `release()` is idempotent and untracks only if the ticker is no longer needed, so one rule covers every case:

| After… | DB state | `release()` does |
|---|---|---|
| Watchlist remove, no position | Not needed | Untrack + `cache.remove` |
| Watchlist remove, position held | Needed | Nothing (PLAN.md §6) |
| Buy of an untracked ticker succeeds | Position exists | Nothing |
| Sell to zero, not on the watchlist | Not needed | Untrack |
| Trade fails (insufficient cash/shares) on a newly tracked ticker | Not needed | Untrack: no leak |
| Trade fails on a watchlist ticker | Needed | Nothing |

`price_for_trade()` fixes the earlier deadlock (`REVIEW.md` #2). In Massive realtime mode, `add_ticker` fetches a single-ticker snapshot immediately, so a trade on a new ticker normally fills at once. If the price still isn't there (network blip), the ticker is untracked again and the user gets "Price not yet available for XYZ, try again in a moment". The retry re-adds it and fetches again; nothing is left in a stuck state.

**(tested)**

```python
"""Tracked-ticker policy: the source tracks watchlist ∪ open positions (PLAN.md §6).

Sits above the MarketDataSource so the source itself stays policy-free.
The DB is reached through one callable so this module doesn't import app.db.
"""

from __future__ import annotations

import logging
from collections.abc import Callable

from .cache import PriceCache
from .interface import MarketDataSource, MarketDataUnavailableError

logger = logging.getLogger(__name__)


class UnknownTickerError(Exception):
    """The data source has no such ticker (HTTP 400)."""


class PriceUnavailableError(Exception):
    """No price yet, or the source can't be reached right now (HTTP 400)."""


class TickerTracker:
    def __init__(
        self,
        source: MarketDataSource,
        cache: PriceCache,
        is_needed: Callable[[str], bool],  # True if on the watchlist or held
    ) -> None:
        self._source = source
        self._cache = cache
        self._is_needed = is_needed

    def is_tracked(self, ticker: str) -> bool:
        return ticker in self._source.get_tickers()

    async def check_exists(self, ticker: str) -> None:
        """Raise UnknownTickerError / PriceUnavailableError unless the ticker is usable.

        Already-tracked tickers are known good and cost nothing.
        """
        if self.is_tracked(ticker):
            return
        try:
            ok = await self._source.validate_ticker(ticker)
        except MarketDataUnavailableError as e:
            raise PriceUnavailableError(
                f"Could not verify {ticker} right now, try again in a moment"
            ) from e
        if not ok:
            raise UnknownTickerError(f"Unknown ticker: {ticker}")

    async def track(self, ticker: str) -> None:
        await self._source.add_ticker(ticker)

    async def release(self, ticker: str) -> None:
        """Untrack unless still on the watchlist or held. Call after the DB change is committed."""
        if self.is_tracked(ticker) and not self._is_needed(ticker):
            await self._source.remove_ticker(ticker)
            logger.info("Untracked %s (not on watchlist, no position)", ticker)

    async def price_for_trade(self, ticker: str) -> float:
        """Fill price for a market order; adds tracking for an untracked ticker.

        The caller must call release(ticker) after the trade, whatever the outcome.
        """
        await self.check_exists(ticker)
        await self.track(ticker)  # no-op if tracked
        price = self._cache.get_price(ticker)
        if price is None:
            await self.release(ticker)  # don't leak a ticker we just added
            raise PriceUnavailableError(f"Price not yet available for {ticker}, try again in a moment")
        return price
```

---

## 13. Package exports: `__init__.py`

**(tested)**

```python
"""Market data subsystem for FinAlly.

Public API:
    PriceUpdate, PriceCache                  - price model and shared cache
    MarketDataSource, MarketDataUnavailableError
    create_market_data_source                - simulator or Massive, from env
    create_stream_router                     - GET /api/stream/prices (SSE)
    normalize_ticker, InvalidTickerError     - PLAN.md §8 ticker rules
    TickerTracker, UnknownTickerError, PriceUnavailableError - tracked-set policy
"""

from .cache import PriceCache
from .factory import create_market_data_source
from .interface import MarketDataSource, MarketDataUnavailableError
from .models import PriceUpdate
from .stream import create_stream_router
from .tickers import InvalidTickerError, normalize_ticker
from .tracking import PriceUnavailableError, TickerTracker, UnknownTickerError

__all__ = [
    "PriceUpdate",
    "PriceCache",
    "MarketDataSource",
    "MarketDataUnavailableError",
    "create_market_data_source",
    "create_stream_router",
    "normalize_ticker",
    "InvalidTickerError",
    "TickerTracker",
    "UnknownTickerError",
    "PriceUnavailableError",
]
```

---

## 14. App integration

### 14.1 Lifespan (PLAN.md §3 startup sequence) **(sketch)**

The cache is created with the app, so the SSE router can be registered **before** the static mount. The source starts inside the lifespan.

```python
# backend/app/main.py
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from app import db
from app.market import PriceCache, TickerTracker, create_market_data_source, create_stream_router


def create_app() -> FastAPI:
    cache = PriceCache()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        db.init_db()                                                         # 1. schema + seed
        tracked = db.watchlist_tickers() | db.position_tickers()             # 2. tracked set
        source = create_market_data_source(cache)
        await source.start(sorted(tracked))                                  # 3. ≤ ~10 s worst case
        app.state.source = source
        app.state.tracker = TickerTracker(source, cache, is_needed=db.is_ticker_needed)
        snapshots = start_snapshot_task(cache)                               # 4. initial + every 30 s
        try:
            yield
        finally:
            snapshots.cancel()
            await source.stop()

    app = FastAPI(lifespan=lifespan)
    app.state.cache = cache
    app.include_router(create_stream_router(cache))       # /api/stream/prices
    # app.include_router(portfolio_router); watchlist_router; chat_router; health_router
    app.mount("/", StaticFiles(directory="static", html=True), name="static")  # last
    return app
```

`db.is_ticker_needed(t)` is one query:

```sql
SELECT EXISTS (SELECT 1 FROM watchlist WHERE user_id='default' AND ticker=?)
    OR EXISTS (SELECT 1 FROM positions WHERE user_id='default' AND ticker=?);
```

### 14.2 Watchlist routes **(sketch)**

```python
@router.post("/api/watchlist", status_code=201)
async def add_watchlist(body: TickerIn, request: Request, response: Response):
    tracker: TickerTracker = request.app.state.tracker
    try:
        ticker = normalize_ticker(body.ticker)
        await tracker.check_exists(ticker)        # free if already tracked; Massive realtime: 1 request
    except (InvalidTickerError, UnknownTickerError, PriceUnavailableError) as e:
        raise HTTPException(status_code=400, detail=str(e))
    if not db.add_to_watchlist(ticker):           # False → already there (idempotent)
        response.status_code = 200
    await tracker.track(ticker)                   # no-op if tracked; simulator prices at once
    return {"ticker": ticker}


@router.delete("/api/watchlist/{ticker}", status_code=204)
async def remove_watchlist(ticker: str, request: Request):
    try:
        ticker = normalize_ticker(ticker)
    except InvalidTickerError as e:
        raise HTTPException(status_code=400, detail=str(e))
    if not db.remove_from_watchlist(ticker):
        raise HTTPException(status_code=404, detail=f"{ticker} is not on the watchlist")
    await request.app.state.tracker.release(ticker)   # keeps tracking if a position is open
```

### 14.3 Trade service, shared by `POST /api/portfolio/trade` and LLM actions **(sketch)**

```python
async def execute_trade(tracker: TickerTracker, raw_ticker: str, side: str, quantity: float) -> dict:
    ticker = normalize_ticker(raw_ticker)                # InvalidTickerError → 400
    try:
        price = await tracker.price_for_trade(ticker)    # UnknownTicker / PriceUnavailable → 400
        # ── no await between here and the commit: the fill is atomic on the event loop ──
        return db.apply_trade(ticker, side, round(quantity, 4), price)  # TradeError → 400
    finally:
        await tracker.release(ticker)                    # sell-to-zero / failed-trade cleanup
```

Chat actions call the same `execute_trade` and the same watchlist helpers. They turn the exceptions into `{"status": "failed", "error": str(e), "price": null}` instead of HTTP errors (PLAN.md §9).

### 14.4 Exception → HTTP mapping

| Exception | Raised by | HTTP | `detail` |
|---|---|---|---|
| `InvalidTickerError` | `normalize_ticker` | 400 | `Invalid ticker: 'AB1'` |
| `UnknownTickerError` | `TickerTracker.check_exists` | 400 | `Unknown ticker: XYZ` |
| `PriceUnavailableError` | `check_exists` / `price_for_trade` | 400 | `Could not verify XYZ right now, try again in a moment` / `Price not yet available for XYZ, try again in a moment` |
| `MarketDataUnavailableError` | sources (wrapped by the tracker) | — | Never reaches a route directly |

A small FastAPI exception handler can map all three to 400 so routes don't each need `try/except`.

### 14.5 Other read-only consumers

```python
price = cache.get_price("AAPL") or position.avg_cost      # GET /api/portfolio fallback (§8)
total = cash + sum(p.quantity * (cache.get_price(p.ticker) or p.avg_cost) for p in positions)  # snapshots
watch = {t: cache.get(t) for t in db.watchlist_tickers()}  # LLM context: price + session_change_percent
```

---

## 15. Configuration

| Variable | Default | Effect |
|---|---|---|
| `MASSIVE_API_KEY` | unset | Blank or whitespace → simulator. Set → Massive (plan auto-detected) |
| `MASSIVE_POLL_INTERVAL` | `15` | Seconds between snapshot polls (realtime mode only). Invalid or ≤ 0 → 15. Use 2–5 on Advanced |

Constants in code: simulator tick `0.5 s`, event probability `0.001`, SSE check `0.5 s`, SSE retry `1000 ms`, Massive start timeout `10 s`, EOD refresh `15 min`, EOD lookback `4 weekdays`.

Add `MASSIVE_POLL_INTERVAL=` to `.env.example` and PLAN.md §5.

---

## 16. Behaviours and edge cases

| Case | Behaviour |
|---|---|
| Empty tracked set at startup | Both sources start fine. Massive defers plan detection to the first `validate_ticker`/`add_ticker` |
| Backend restart (simulator) | Prices restart from seeds, so held positions show an immediate gain or loss vs `avg_cost`. Acceptable for a demo |
| Re-adding a removed ticker | A new tracking period: fresh `session_open`; the simulator re-seeds (unknown tickers get a new random seed) |
| Calm tickers produce `flat` ticks | Expected with 2-dp rounding; no flash |
| Outside US market hours (Massive realtime) | The snapshot keeps returning the last trade; prices stop changing; frames still go out each poll (flat) |
| Free Massive key | EOD mode: real but static prices. The README should recommend the simulator for a live demo |
| Massive key revoked mid-run | Polls log errors; the cache keeps its last prices (stale but usable) |
| Trading a ticker the source doesn't know | `UnknownTickerError` → 400; nothing tracked, nothing written |
| Two quick adds of the same ticker | The second is a no-op (`add_ticker` checks membership; DB insert is idempotent) |
| `PriceCache.remove` on an absent ticker | No version bump, no SSE frame |
| Last tracked ticker removed | SSE sends `data: {}` |

---

## 17. Testing strategy

| Area | Tests (Appendix A) |
|---|---|
| `PriceUpdate` | `session_change_percent` math; None/0 open → 0.0; `to_dict()` keys equal PLAN.md §6 exactly |
| `PriceCache` | `session_open` set, carried and reset after `remove()`; `remove()` bumps version once and not on a no-op; `timestamp=0.0` kept |
| `extract_price` | Last trade (ns), minute bar (ms), day, prev day, missing timestamp, nothing. All built with **`TickerSnapshot.from_dict`** |
| EOD | Eastern-time weekday candidates (UTC Monday 02:00 = ET Sunday); steps over 403 and holidays; other errors propagate |
| Massive realtime | Immediate poll at start with dedupe/normalise; poll errors swallowed; in-flight removal not rewritten; seed on add (success and quiet failure); validate True/False/raises |
| Plan detection | 403 at start → EOD; EOD add/validate cost zero calls; empty start detects the plan on validate; EOD-not-loaded → unavailable |
| SSE | `retry` first; frames only on change; `{}` after the last removal; router factory reusable across apps |
| Tracker | Untracked buy → sell to zero untracks; failed trade doesn't leak; held watchlist ticker stays; unknown/unavailable/no-price errors |
| Contract | One parametrised lifecycle (start → add ×2 → validate → remove ×2 → stop ×2) for **both** sources |

Statistical simulator checks worth adding later (`MARKET_SIMULATOR.md` §6, with the `REVIEW.md` #9 corrections): log-return mean ≈ `(μ − σ²/2)·dt` and sd ≈ `σ·√dt`; AAPL/MSFT correlation ≈ 0.6 ± 0.1; with `event_probability=0` no tick exceeds `6·σ·√dt`; with `1.0` every tick moves ≥ 1.8% (a tolerance for GBM noise plus rounding).

Commands:

```bash
cd backend
uv run --extra dev pytest tests/market -v
uv run --extra dev pytest --cov=app/market
uv run --extra dev ruff check app tests
```

---

## 18. Implementation checklist

For the Backend agent, in order. Each step leaves the suite green.

1. `models.py`: replace with §4.
2. `cache.py`: replace with §5.
3. `interface.py`: replace with §6. (`SimulatorDataSource` and `MassiveDataSource` become abstract-incomplete until steps 5–6.)
4. `tickers.py`: add (§7).
5. `simulator.py`: add `validate_ticker()` and normalisation (§8.2).
6. `massive_client.py`: replace with §9.6. Replace `tests/market/test_massive.py` with A.1 (the old file's `MagicMock` snapshots and `_fetch_snapshots` patching no longer apply).
7. `factory.py`: replace with §10.
8. `stream.py`: replace with §11.
9. `tracking.py`: add (§12). `__init__.py`: replace (§13).
10. Add tests A.2–A.5; run pytest + ruff.
11. Docs: PLAN.md §5 (add `MASSIVE_POLL_INTERVAL`), PLAN.md §6 ("Free tier: end-of-day prices, refreshed every 15 min", not "poll every 15 s"), `.env.example`, `backend/CLAUDE.md` (new exports), `MARKET_DATA_SUMMARY.md` (status + test count), README note for free-tier users.
12. Later, while building `main.py` and the routes: follow §14.

---

## 19. How the review findings are resolved

| `REVIEW.md` finding | Resolution here |
|---|---|
| #2a `fetch_eod` vs `fetch_eod_all` mismatch | A single `fetch_eod_all(client)` returns the **whole market**; `_eod` serves add/validate for free (§9.4) |
| #2b `sip_timestamp` None guard; `0.0` fallback | `extract_price` returns `None` timestamps explicitly; the cache treats only `None` as "now" (§5, §9.3) |
| #2c Normalisation dropped, breaking tests | Sources keep `.upper().strip()` in add/remove/validate (§6) |
| #2d Untrack-after-failed-trade deadlock | Massive `add_ticker` seeds from a single-ticker snapshot; on "no price" the tracker untracks and a retry re-fetches. No stuck state (§12) |
| #4 Version bump on remove; `{}` never sent | Conditional bump in `remove()`; the stream sends `{}` (§5, §11) |
| #5 ET date / weekends; uninitialised `_mode`/`_eod`; runtime 403 fallback; `validate` masking errors; `to_thread` | `latest_trading_day_candidates` in `America/New_York`, weekdays only; state initialised in `__init__`; 403 handled in start, poll, add and validate; `NOT_FOUND` → False, everything else → `MarketDataUnavailableError`; all SDK calls are in `to_thread` (§9) |
| #6 `session_change_percent` None/0 and rounding; `MASSIVE_POLL_INTERVAL` parsing | `0.0` for None/0, `round(…, 4)`, open = rounded first price; robust env parsing (§4, §10) |
| #8 `GroupedDailyAgg` model | Listed in §9.2 and used in `fetch_eod_all` |
| #9 Cholesky complexity, statistical test tolerances | Corrected in §8 and §17 |
| #3 Competing docs in `planning/` vs `archive/` | This file is the single implementation spec for market data. `MARKET_INTERFACE.md`, `MARKET_SIMULATOR.md` and `MASSIVE_API.md` remain as background references; `archive/` is historical |

(#1, #7 and #10 concern `.claude/settings.json` and the README, which are outside market data.)

---

## Appendix A: test code

All files go in `backend/tests/market/`. **(tested)**

### A.1 `test_massive.py` (replaces the existing file)

```python
"""Tests for MassiveDataSource using REAL massive model objects (never MagicMock snapshots)."""

from datetime import datetime

import pytest
from massive.exceptions import BadResponse
from massive.rest.models import GroupedDailyAgg, TickerSnapshot

from app.market.cache import PriceCache
from app.market.interface import MarketDataUnavailableError
from app.market.massive_client import (
    NY,
    MassiveDataSource,
    extract_price,
    fetch_eod_all,
    latest_trading_day_candidates,
)

NOT_AUTHORIZED = BadResponse('{"status":"NOT_AUTHORIZED","message":"Your plan doesn\'t include this data timeframe."}')
NOT_FOUND = BadResponse('{"status":"NOT_FOUND","message":"Ticker not found."}')


def snap(ticker, *, trade=None, minute=None, day=None, prev=None, updated=None) -> TickerSnapshot:
    d = {"ticker": ticker}
    if trade is not None:
        d["lastTrade"] = {"p": trade[0], "t": trade[1]}  # t in ns
    if minute is not None:
        d["min"] = {"c": minute[0], "t": minute[1]}  # t in ms
    if day is not None:
        d["day"] = {"c": day}
    if prev is not None:
        d["prevDay"] = {"c": prev}
    if updated is not None:
        d["updated"] = updated
    return TickerSnapshot.from_dict(d)


def bar(ticker, close, t_ms=1733778000000) -> GroupedDailyAgg:
    return GroupedDailyAgg.from_dict({"T": ticker, "c": close, "t": t_ms})


class FakeClient:
    """Stands in for massive.RESTClient. Each attribute is a list of results or exceptions."""

    def __init__(self, snapshots=None, single=None, grouped=None):
        self.snapshots = snapshots or []  # successive get_snapshot_all results
        self.single = single or {}  # ticker -> TickerSnapshot | Exception
        self.grouped = grouped or {}  # "YYYY-MM-DD" -> list | Exception
        self.calls: list[tuple] = []

    @staticmethod
    def _ret(x):
        if isinstance(x, Exception):
            raise x
        return x

    def get_snapshot_all(self, market_type, tickers=None, **_):
        self.calls.append(("all", tuple(tickers)))
        return self._ret(self.snapshots.pop(0) if self.snapshots else [])

    def get_snapshot_ticker(self, market_type, ticker, **_):
        self.calls.append(("one", ticker))
        return self._ret(self.single.get(ticker, NOT_FOUND))

    def get_grouped_daily_aggs(self, date, adjusted=None, **_):
        self.calls.append(("grouped", date))
        return self._ret(self.grouped.get(date, []))


def make(client, interval=60.0):
    cache = PriceCache()
    return cache, MassiveDataSource("k", cache, poll_interval=interval, client=client)


class TestExtractPrice:
    def test_last_trade_ns(self):
        assert extract_price(snap("AAPL", trade=(190.5, 1_700_000_000_123_000_000))) == (
            190.5,
            pytest.approx(1_700_000_000.123),
        )

    def test_minute_bar_ms_when_no_trade(self):  # Starter plan
        assert extract_price(snap("AAPL", minute=(120.42, 1_684_428_600_000))) == (120.42, 1_684_428_600.0)

    def test_day_then_prev_day(self):
        assert extract_price(snap("AAPL", day=101.0, prev=99.0, updated=2_000_000_000)) == (101.0, 2.0)
        assert extract_price(snap("AAPL", prev=99.0)) == (99.0, None)

    def test_missing_timestamp_is_none(self):
        assert extract_price(snap("AAPL", trade=(190.5, None))) == (190.5, None)

    def test_nothing(self):
        assert extract_price(snap("AAPL")) is None


class TestEod:
    def test_candidates_skip_weekend_in_eastern_time(self):
        # Monday 02:00 UTC is still Sunday evening in New York
        now = datetime.fromisoformat("2026-12-07T02:00:00+00:00")
        assert [d.isoformat() for d in latest_trading_day_candidates(now, 2)] == ["2026-12-04", "2026-12-03"]

    def test_steps_back_over_unpublished_and_holiday(self):
        now = datetime(2026, 12, 10, 12, 0, tzinfo=NY)  # Thursday
        client = FakeClient(grouped={"2026-12-10": NOT_AUTHORIZED, "2026-12-09": [], "2026-12-08": [bar("AAPL", 190.64)]})
        assert fetch_eod_all(client, now) == {"AAPL": (190.64, 1733778000.0)}

    def test_other_errors_raise(self):
        client = FakeClient(grouped={d.isoformat(): BadResponse("boom") for d in latest_trading_day_candidates()})
        with pytest.raises(BadResponse):
            fetch_eod_all(client)


@pytest.mark.asyncio
class TestRealtimeMode:
    async def test_start_polls_immediately(self):
        client = FakeClient(snapshots=[[snap("AAPL", trade=(190.5, 1)), snap("MSFT", minute=(420.1, 1000))]])
        cache, src = make(client)
        await src.start(["aapl", "MSFT", "AAPL"])
        assert src.get_tickers() == ["AAPL", "MSFT"]
        assert cache.get_price("AAPL") == 190.5 and cache.get_price("MSFT") == 420.1
        assert src.mode == "realtime"
        await src.stop()

    async def test_poll_error_is_swallowed(self):
        client = FakeClient(snapshots=[BadResponse("500 oops")])
        cache, src = make(client)
        src._tickers = ["AAPL"]
        await src._poll_once()  # must not raise
        assert cache.get("AAPL") is None and src.mode == "realtime"

    async def test_removed_ticker_not_rewritten(self):
        client = FakeClient(snapshots=[[snap("AAPL", trade=(190.5, 1))]])
        cache, src = make(client)
        src._tickers = []  # AAPL removed while the poll was in flight
        await src._poll_snapshot()
        assert "AAPL" not in cache

    async def test_add_ticker_seeds_immediately(self):
        client = FakeClient(single={"PYPL": snap("PYPL", trade=(68.2, 1))})
        cache, src = make(client)
        await src.add_ticker("pypl")
        assert cache.get_price("PYPL") == 68.2

    async def test_add_ticker_seed_failure_is_quiet(self):
        client = FakeClient(single={"PYPL": ConnectionError("down")})
        cache, src = make(client)
        await src.add_ticker("PYPL")
        assert src.get_tickers() == ["PYPL"] and "PYPL" not in cache

    async def test_remove_ticker(self):
        cache, src = make(FakeClient())
        src._tickers = ["AAPL"]
        cache.update("AAPL", 1.0)
        await src.remove_ticker(" aapl ")
        assert src.get_tickers() == [] and "AAPL" not in cache

    async def test_validate(self):
        client = FakeClient(single={"AAPL": snap("AAPL", trade=(1.0, 1)), "ZZZ": NOT_FOUND, "ERR": BadResponse("429")})
        _, src = make(client)
        assert await src.validate_ticker("AAPL") is True
        assert await src.validate_ticker("ZZZ") is False
        with pytest.raises(MarketDataUnavailableError):
            await src.validate_ticker("ERR")

    async def test_stop_idempotent(self):
        _, src = make(FakeClient())
        await src.stop()
        await src.stop()


@pytest.mark.asyncio
class TestPlanDetection:
    def _basic_client(self):
        grouped = {d.isoformat(): [bar("AAPL", 190.64), bar("PYPL", 68.0)] for d in latest_trading_day_candidates()}
        return FakeClient(snapshots=[NOT_AUTHORIZED], single={"X": NOT_AUTHORIZED}, grouped=grouped)

    async def test_switches_to_eod_on_403(self):
        cache, src = make(self._basic_client())
        await src.start(["AAPL"])
        assert src.mode == "eod"
        assert cache.get_price("AAPL") == 190.64
        await src.stop()

    async def test_eod_add_and_validate_are_free(self):
        client = self._basic_client()
        cache, src = make(client)
        await src.start(["AAPL"])
        n = len(client.calls)
        await src.add_ticker("PYPL")
        assert cache.get_price("PYPL") == 68.0
        assert await src.validate_ticker("PYPL") is True
        assert await src.validate_ticker("NOPE") is False
        assert len(client.calls) == n  # no extra API calls
        await src.stop()

    async def test_empty_start_detects_plan_on_validate(self):
        cache, src = make(self._basic_client())
        await src.start([])
        assert await src.validate_ticker("X") is False  # 403 → switch → eod lookup
        assert src.mode == "eod"
        await src.stop()

    async def test_eod_not_loaded_is_unavailable(self):
        _, src = make(FakeClient())
        src._mode = "eod"
        with pytest.raises(MarketDataUnavailableError):
            await src.validate_ticker("AAPL")
```

### A.2 `test_session_open.py`

```python
"""session_open / session_change_percent and cache version semantics."""

from app.market.cache import PriceCache
from app.market.models import PriceUpdate


def test_session_change_percent():
    u = PriceUpdate("AAPL", 191.0, 190.5, 1.0, session_open=190.0)
    assert u.session_change_percent == 0.5263


def test_session_change_percent_without_open():
    assert PriceUpdate("AAPL", 191.0, 190.5, 1.0).session_change_percent == 0.0
    assert PriceUpdate("AAPL", 191.0, 190.5, 1.0, session_open=0.0).session_change_percent == 0.0


def test_to_dict_keys_match_plan():
    d = PriceUpdate("AAPL", 190.52, 190.41, 1.0, session_open=189.80).to_dict()
    assert set(d) == {
        "ticker", "price", "previous_price", "timestamp", "change",
        "change_percent", "direction", "session_open", "session_change_percent",
    }
    assert d["session_open"] == 189.80 and d["session_change_percent"] == 0.3793


def test_cache_sets_and_carries_session_open():
    c = PriceCache()
    first = c.update("AAPL", 190.004)
    assert first.session_open == 190.0 and first.session_change_percent == 0.0
    c.update("AAPL", 191.0)
    assert c.get("AAPL").session_open == 190.0
    assert c.get("AAPL").previous_price == 190.0


def test_remove_resets_session_open_and_bumps_version_once():
    c = PriceCache()
    c.update("AAPL", 190.0)
    v = c.version
    c.remove("AAPL")
    assert c.version == v + 1
    c.remove("AAPL")  # no-op: no spurious SSE frame
    assert c.version == v + 1
    assert c.update("AAPL", 200.0).session_open == 200.0


def test_zero_timestamp_is_respected():
    assert PriceCache().update("AAPL", 1.0, timestamp=0.0).timestamp == 0.0
```

### A.3 `test_stream.py`

```python
"""SSE generator tests (no server needed)."""

import json

import pytest
from fastapi import FastAPI

from app.market.cache import PriceCache
from app.market.stream import create_stream_router, generate_events


class FakeRequest:
    client = None

    def __init__(self, polls_before_disconnect: int):
        self._left = polls_before_disconnect

    async def is_disconnected(self) -> bool:
        self._left -= 1
        return self._left < 0


@pytest.mark.asyncio
async def test_frames_on_change_only_and_empty_after_last_removal():
    cache = PriceCache()
    cache.update("AAPL", 190.0)
    req = FakeRequest(polls_before_disconnect=4)
    gen = generate_events(cache, req, interval=0)
    assert await gen.__anext__() == "retry: 1000\n\n"
    frame = await gen.__anext__()
    assert json.loads(frame.removeprefix("data: "))["AAPL"]["session_open"] == 190.0
    cache.remove("AAPL")
    frame = await gen.__anext__()  # unchanged polls send nothing; removal sends {}
    assert frame == "data: {}\n\n"
    with pytest.raises(StopAsyncIteration):
        await gen.__anext__()


def test_router_factory_is_reusable():
    cache = PriceCache()
    for _ in range(2):
        app = FastAPI()
        app.include_router(create_stream_router(cache))
        paths = [r.path for r in app.routes if r.path == "/api/stream/prices"]
        assert len(paths) == 1
```

### A.4 `test_tracking.py`

```python
"""TickerTracker policy and ticker normalisation."""

import pytest

from app.market import (
    InvalidTickerError,
    PriceCache,
    PriceUnavailableError,
    TickerTracker,
    UnknownTickerError,
    normalize_ticker,
)
from app.market.interface import MarketDataUnavailableError
from app.market.simulator import SimulatorDataSource


@pytest.mark.parametrize("raw,ok", [(" aapl ", "AAPL"), ("BRK.B", "BRK.B")])
def test_normalize_ok(raw, ok):
    assert normalize_ticker(raw) == ok


@pytest.mark.parametrize("raw", ["", "TOOLONGX", "AB1", "A-B", None])
def test_normalize_rejects(raw):
    with pytest.raises(InvalidTickerError):
        normalize_ticker(raw)


@pytest.fixture
async def setup():
    cache = PriceCache()
    src = SimulatorDataSource(cache, update_interval=60)
    await src.start(["AAPL"])
    needed = {"AAPL"}  # stands in for watchlist ∪ positions in the DB
    tracker = TickerTracker(src, cache, is_needed=lambda t: t in needed)
    yield src, cache, tracker, needed
    await src.stop()


@pytest.mark.asyncio
async def test_trade_untracked_then_sell_to_zero(setup):
    src, cache, tracker, needed = setup
    price = await tracker.price_for_trade("PYPL")
    assert price == cache.get_price("PYPL")
    needed.add("PYPL")  # buy committed → position exists
    await tracker.release("PYPL")
    assert "PYPL" in src.get_tickers()
    needed.discard("PYPL")  # sold to zero, not on watchlist
    await tracker.release("PYPL")
    assert "PYPL" not in src.get_tickers() and "PYPL" not in cache


@pytest.mark.asyncio
async def test_failed_trade_does_not_leak(setup):
    src, _, tracker, _ = setup
    await tracker.price_for_trade("PYPL")
    await tracker.release("PYPL")  # e.g. insufficient cash: nothing committed
    assert "PYPL" not in src.get_tickers()


@pytest.mark.asyncio
async def test_watchlist_ticker_with_position_stays(setup):
    src, _, tracker, _ = setup
    await tracker.release("AAPL")
    assert "AAPL" in src.get_tickers()


class _Src(SimulatorDataSource):
    def __init__(self, cache, answer):
        super().__init__(cache)
        self.answer = answer

    async def validate_ticker(self, ticker):
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer

    async def add_ticker(self, ticker):  # Massive-like: no price yet
        pass


@pytest.mark.asyncio
async def test_unknown_and_unavailable():
    cache = PriceCache()
    with pytest.raises(UnknownTickerError):
        await TickerTracker(_Src(cache, False), cache, lambda t: False).check_exists("ZZZ")
    with pytest.raises(PriceUnavailableError):
        await TickerTracker(_Src(cache, MarketDataUnavailableError("x")), cache, lambda t: False).check_exists("ZZZ")
    with pytest.raises(PriceUnavailableError, match="Price not yet available for ZZZ"):
        await TickerTracker(_Src(cache, True), cache, lambda t: False).price_for_trade("ZZZ")
```

### A.5 `test_contract.py`

```python
"""Both sources honour the same MarketDataSource contract."""

import pytest

from app.market.cache import PriceCache
from app.market.massive_client import MassiveDataSource
from app.market.simulator import SimulatorDataSource

from .test_massive import FakeClient, snap


def _sim(cache):
    return SimulatorDataSource(cache, update_interval=60)


def _massive(cache):
    client = FakeClient(
        snapshots=[[snap("AAPL", trade=(190.0, 1)), snap("MSFT", trade=(420.0, 1))]],
        single={"TSLA": snap("TSLA", trade=(250.0, 1))},
    )
    return MassiveDataSource("k", cache, poll_interval=60, client=client)


@pytest.mark.asyncio
@pytest.mark.parametrize("factory", [_sim, _massive], ids=["simulator", "massive"])
async def test_lifecycle(factory):
    cache = PriceCache()
    src = factory(cache)
    await src.start(["AAPL", "MSFT"])
    assert set(src.get_tickers()) == {"AAPL", "MSFT"}
    assert "AAPL" in cache and "MSFT" in cache

    await src.add_ticker("TSLA")
    await src.add_ticker("TSLA")  # no-op
    assert src.get_tickers().count("TSLA") == 1
    assert cache.get_price("TSLA") is not None
    assert await src.validate_ticker("TSLA") is True

    await src.remove_ticker("MSFT")
    await src.remove_ticker("MSFT")  # no-op
    assert "MSFT" not in src.get_tickers() and "MSFT" not in cache

    await src.stop()
    await src.stop()
```
