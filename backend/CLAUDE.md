# Backend — Developer Guide

## Project Setup

```bash
cd backend
uv sync --extra dev   # Install all dependencies including test/lint tools
```

## Market Data API

The market data subsystem lives in `app/market/`. Full design: `planning/MARKET_DATA_DESIGN.md`.

```python
from app.market import (
    PriceUpdate, PriceCache, MarketDataSource, MarketDataUnavailableError,
    create_market_data_source, create_stream_router,
    normalize_ticker, InvalidTickerError,
    TickerTracker, UnknownTickerError, PriceUnavailableError,
)
```

### Core Types

- **`PriceUpdate`**: immutable dataclass with `ticker`, `price`, `previous_price`, `timestamp`, `session_open`, plus the properties `change`, `change_percent`, `direction` ("up"/"down"/"flat") and `session_change_percent`. `to_dict()` gives the exact SSE payload from PLAN.md §6.
- **`PriceCache`**: thread-safe store. `update(ticker, price, timestamp=None)`, `get()`, `get_price()`, `get_all()`, `remove()`, and a `version` property that is bumped on every update and on every removal of a present ticker. `session_open` is the first price in the current tracking period.
- **`MarketDataSource`**: the abstract interface implemented by `SimulatorDataSource` and `MassiveDataSource`: `start(tickers)`, `stop()`, `add_ticker()`, `remove_ticker()`, `get_tickers()`, `validate_ticker()`. `validate_ticker()` returns True/False, or raises `MarketDataUnavailableError` if the source can't tell right now. **Call every method from the event loop (`async def` routes only).**
- **`create_market_data_source(cache)`**: returns `MassiveDataSource` if `MASSIVE_API_KEY` is set, otherwise `SimulatorDataSource`. It reads `MASSIVE_POLL_INTERVAL`. The source is returned unstarted.
- **`MassiveDataSource`** detects the plan at runtime: `mode == "realtime"` (snapshot polling) on paid plans, `"eod"` (static end-of-day closes) on the free plan.
- **`normalize_ticker(raw)`**: trim, uppercase, enforce `^[A-Z.]{1,6}$`; raises `InvalidTickerError` (→ 400).
- **`TickerTracker(source, cache, is_needed)`**: tracked set = watchlist ∪ positions. Use `check_exists()` before adding to the watchlist, `track()` after, `price_for_trade()` to get a fill price, and **always `release(ticker)` after the DB change**: on watchlist remove, and after every trade whatever the outcome. `UnknownTickerError` and `PriceUnavailableError` both map to HTTP 400.

### SSE Streaming

```python
router = create_stream_router(price_cache)  # a new APIRouter on each call
# GET /api/stream/prices: "retry: 1000", then a data frame on every cache change
# (all tickers; {} once the last ticker is removed)
```

### Seed Data

Default tickers: AAPL, GOOGL, MSFT, AMZN, TSLA, NVDA, META, JPM, V, NFLX. Seed prices and per-ticker volatility/drift params are in `app/market/seed_prices.py`.

## Running Tests

```bash
uv run --extra dev pytest -v              # All tests
uv run --extra dev pytest --cov=app       # With coverage
uv run --extra dev ruff check app/ tests/ # Lint
```

## Demo

```bash
uv run market_data_demo.py   # Live terminal dashboard with simulated prices
```
