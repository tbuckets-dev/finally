# Market Data Interface

The single Python API FinAlly uses to get stock prices. It uses **Massive** when `MASSIVE_API_KEY` is set and the **simulator** otherwise. Everything downstream (SSE, portfolio valuation, trades, LLM context) reads from one in-memory cache and never knows which source is behind it.

This document describes the design that is already built in `backend/app/market/`, plus the **changes it needs**, which are marked 🔧. Those changes come from `MASSIVE_API.md` (Massive plan limits and a model-field bug) and from `PLAN.md` (session open price). See `MASSIVE_API.md` for API details and `MARKET_SIMULATOR.md` for the simulator.

---

## 1. Shape

```
                 create_market_data_source(cache)        ← reads MASSIVE_API_KEY
                              │
            ┌─────────────────┴──────────────────┐
   SimulatorDataSource                    MassiveDataSource
   (GBM, 500ms ticks)               (REST poll: snapshot or end-of-day)
            └─────────────────┬──────────────────┘
                              │ writes
                          PriceCache  ── version counter
                              │ reads
     ┌──────────────┬─────────┴──────────┬───────────────┐
  SSE stream    portfolio API      trade execution    LLM context
```

**Producer/consumer through a cache.** Sources push prices into the cache on their own schedule. Consumers read the latest price and never call a source to ask for one. That means:

- a fast simulator and a slow poller look the same to consumers
- reads never block on network I/O
- there is one source of truth for "the current price of X"

---

## 2. Public API

```python
from app.market import (
    PriceUpdate, PriceCache, MarketDataSource,
    create_market_data_source, create_stream_router,
)
```

### 2.1 `PriceUpdate`: an immutable price snapshot

```python
@dataclass(frozen=True, slots=True)
class PriceUpdate:
    ticker: str
    price: float                 # rounded to 2 dp
    previous_price: float        # price at the previous update
    timestamp: float             # Unix seconds
    session_open: float | None = None    # 🔧 NEW: first price since tracking began

    change: float                # property: price - previous_price
    change_percent: float        # property: tick-over-tick %, e.g. 0.06 means 0.06%
    direction: str               # property: "up" | "down" | "flat"
    session_change_percent: float  # 🔧 NEW property: (price - session_open) / session_open * 100

    def to_dict(self) -> dict    # exactly the SSE payload shape in PLAN.md §6
```

🔧 `session_open` goes **after** `timestamp` with a default, because existing tests construct `PriceUpdate` positionally. `to_dict()` adds `session_open` and `session_change_percent`.

### 2.2 `PriceCache`: thread-safe store

```python
class PriceCache:
    def update(self, ticker: str, price: float, timestamp: float | None = None) -> PriceUpdate
    def get(self, ticker: str) -> PriceUpdate | None
    def get_price(self, ticker: str) -> float | None
    def get_all(self) -> dict[str, PriceUpdate]     # shallow copy
    def remove(self, ticker: str) -> None
    @property
    def version(self) -> int                         # bumped on every write
```

- `update()` works out `previous_price` from the existing entry. On the first update, `previous_price == price` and the direction is `flat`.
- 🔧 `update()` carries `session_open` forward from the existing entry, or sets it to `price` on the first update.
- 🔧 `remove()` must **bump `version`** too, so SSE clients see the removal on the next check. Today they only see it on the next price write.
- `session_open` is **per tracking period**: `remove()` discards it, and re-adding starts fresh. (Keeping it would give a misleading change % after the simulator re-seeds the ticker.)
- One `threading.Lock`: writers may run in a worker thread (the Massive poll) while readers run on the event loop.

### 2.3 `MarketDataSource`: the abstract interface

```python
class MarketDataSource(ABC):
    async def start(self, tickers: list[str]) -> None   # call once; seeds cache, starts background task
    async def stop(self) -> None                        # idempotent
    async def add_ticker(self, ticker: str) -> None     # no-op if tracked
    async def remove_ticker(self, ticker: str) -> None  # no-op if absent; also cache.remove()
    def get_tickers(self) -> list[str]
    async def validate_ticker(self, ticker: str) -> bool   # 🔧 NEW, see §5
```

Contract:

| Rule | Why |
|---|---|
| Every method is called **from the event loop** (`async def` routes or services) | The simulator's ticker list and Cholesky matrix are not locked. Calling them from a thread-pool route can corrupt them in the middle of a tick |
| Callers pass tickers already **normalised** (uppercased, trimmed, validated against the regex) | Ticker rules live in one place: the API layer (PLAN.md §8) |
| The source decides **when** to write; callers never wait for a price | Keeps the interface the same across 500ms and 15-minute sources |
| Adding a ticker should get a price into the cache as soon as the source can | Simulator: immediately. Massive: next poll (or immediately in end-of-day mode, §4.2) |

### 2.4 `create_market_data_source(cache)`: the factory

```python
def create_market_data_source(price_cache: PriceCache) -> MarketDataSource:
    api_key = os.environ.get("MASSIVE_API_KEY", "").strip()
    if api_key:
        return MassiveDataSource(api_key, price_cache,
                                 poll_interval=float(os.environ.get("MASSIVE_POLL_INTERVAL", "15")))  # 🔧 env-configurable
    return SimulatorDataSource(price_cache)
```

Returns a source that has **not been started**. An empty or whitespace-only key counts as unset.

### 2.5 `create_stream_router(cache)`: SSE

`GET /api/stream/prices`. The first frame is `retry: 1000`. The router then checks `cache.version` every 500ms and sends `data: {ticker: PriceUpdate.to_dict(), ...}` only when it has changed.
🔧 Create the `APIRouter` **inside** the factory. Today it is module-level, so calling the factory twice (one app per test) registers the route twice.

---

## 3. Lifecycle in the app

```python
@asynccontextmanager
async def lifespan(app: FastAPI):
    cache = PriceCache()
    source = create_market_data_source(cache)
    tracked = db.watchlist_tickers() | db.position_tickers()   # PLAN.md §3, §6
    await source.start(sorted(tracked))
    app.state.cache, app.state.source = cache, source
    app.include_router(create_stream_router(cache))
    ...                                    # snapshot task etc.
    yield
    await source.stop()
```

The tracked-ticker rules (PLAN.md §6) belong to a small service that sits **above** the source, not inside it. The source just tracks what it is told to:

```python
async def untrack_if_unused(ticker: str) -> None:
    if ticker not in db.watchlist_tickers() and ticker not in db.position_tickers():
        await source.remove_ticker(ticker)
```

Call it after removing a ticker from the watchlist, after selling a position to zero, and after a **failed** trade that had added tracking (otherwise the ticker leaks into the tracked set).

---

## 4. `MassiveDataSource`

### 4.1 Real-time mode (paid plans): snapshot polling

- Every `poll_interval` seconds: one `get_snapshot_all(tickers=[...])` call, run in `asyncio.to_thread`.
- 🔧 **Price extraction must use the real model fields** (see `MASSIVE_API.md` §4.1). Priority: `last_trade.price` (timestamp `sip_timestamp / 1e9`), then `min.close` (`min.timestamp / 1e3`), then `day.close`, then `prev_day.close`. The current code reads `last_trade.timestamp`, which does not exist, so **every ticker is skipped**.
- Errors are logged and the loop keeps going. One failed poll must not kill the task.

### 4.2 🔧 End-of-day mode (free Basic plan)

Basic has **no snapshot access** (`403 NOT_AUTHORIZED`), only end-of-day bars, at 5 requests/min. So:

```python
class MassiveDataSource(MarketDataSource):
    async def start(self, tickers):
        self._client = RESTClient(api_key=self._api_key)
        self._tickers = list(tickers)
        try:
            await self._poll_snapshot()
            self._mode = "realtime"
        except BadResponse as e:
            if "NOT_AUTHORIZED" not in str(e):
                raise
            logger.warning("Massive plan has no snapshot access; using end-of-day prices")
            self._mode = "eod"
            await self._poll_eod()
        self._task = asyncio.create_task(self._loop())

    async def _poll_eod(self):
        """One grouped-daily call returns every US ticker; keep the whole day in memory."""
        self._eod = await asyncio.to_thread(fetch_eod_all, self._client)   # {ticker: (close, ts)}
        for t in self._tickers:
            if t in self._eod:
                self._cache.update(t, *self._eod[t])

    async def add_ticker(self, ticker):
        if ticker not in self._tickers:
            self._tickers.append(ticker)
            if self._mode == "eod" and ticker in self._eod:      # no API call needed
                self._cache.update(ticker, *self._eod[ticker])
```

| | Real-time mode | End-of-day mode |
|---|---|---|
| Endpoint | Full Market Snapshot | Grouped daily (all tickers, one call) |
| Poll interval | `MASSIVE_POLL_INTERVAL` (default 15s; 2–5s on Advanced) | Fixed at 15 min |
| New ticker gets a price | Next poll | Immediately, from memory |
| Price movement in the UI | Live, or 15-min delayed | None: flat at the last close |

In end-of-day mode the UI shows static prices. That is honest, and it beats a source that silently produces nothing. The README should tell free-tier users that the simulator gives a livelier demo.

### 4.3 Shared settings

- The client already retries 429 and 5xx (3 retries). Don't add a second retry layer.
- `start()` waits for the first poll, so app startup waits on the network. Wrap it in `asyncio.wait_for(..., timeout=10)`. On timeout, log it and let the background loop retry.

---

## 5. 🔧 `validate_ticker()`: resolves the PLAN.md §8 conflict

PLAN.md §8 says Massive mode rejects tickers that return no data, but the interface had no way to check. Each source answers in the cheapest way it can:

| Source | Implementation | Cost |
|---|---|---|
| Simulator | `return True` | none |
| Massive, end-of-day | `return ticker in self._eod` | none (data already in memory) |
| Massive, real-time | `get_snapshot_ticker(STOCKS, ticker)`; `BadResponse` means `False` | 1 request (paid tiers have no request limit) |

`POST /api/watchlist` calls `validate_ticker()` before writing to the DB and returns `400 "Unknown ticker: XYZ"` if it returns `False`. Trades on an untracked ticker go through the same check.

---

## 6. Testing

| Area | Test |
|---|---|
| Cache | `session_open` set on first update, carried forward, reset after `remove()`; `remove()` bumps `version` |
| `PriceUpdate` | `session_change_percent` math; `to_dict()` keys match PLAN.md §6 exactly |
| Factory | Unset, empty or whitespace key gives the simulator; a real key gives Massive; `MASSIVE_POLL_INTERVAL` is respected |
| Massive extraction | Build **real** `TickerSnapshot.from_dict({...})` objects, not `MagicMock`. Cover: with `lastTrade`, without it (Starter), only `prevDay` (pre-market), nanosecond conversion |
| Massive mode switch | A mocked snapshot `BadResponse('{"status":"NOT_AUTHORIZED"...}')` makes the source switch to end-of-day mode and fill the cache from grouped daily |
| `validate_ticker` | Each source/mode against the table in §5 |
| Contract | One parametrised suite runs both sources through start → add → remove → stop and checks the cache after each step |

The existing 73 market tests must stay green. `test_massive.py` needs its `MagicMock` snapshots replaced with real model objects. That's the change that would have caught the field-name bug.

---

## 7. Change list (for the Backend agent)

1. `models.py`: `session_open` field, `session_change_percent` property, `to_dict()` keys.
2. `cache.py`: carry `session_open` forward; `remove()` bumps `version`.
3. `interface.py`: abstract `validate_ticker()`.
4. `simulator.py`: `validate_ticker()` returns `True`.
5. `massive_client.py`: real field extraction (§4.1), end-of-day mode (§4.2), `validate_ticker()`, start-up timeout.
6. `factory.py`: `MASSIVE_POLL_INTERVAL`.
7. `stream.py`: create the router inside the factory.
8. Tests as in §6.
9. Docs: PLAN.md §6 and `MARKET_DATA_SUMMARY.md` should say "free tier: end-of-day prices", not "poll every 15 s".
