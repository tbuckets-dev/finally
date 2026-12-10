# Market Data Backend — Summary

**Status:** Complete and tested, as specified in `planning/MARKET_DATA_DESIGN.md` (the authoritative design). `MARKET_INTERFACE.md`, `MARKET_SIMULATOR.md` and `MASSIVE_API.md` are background references; `archive/` is historical.

## What Was Built

`backend/app/market/`: live price simulation and real market data behind one interface.

```
MarketDataSource (ABC)
├── SimulatorDataSource  →  GBM simulator (default, no API key needed)
└── MassiveDataSource    →  Massive (Polygon.io) REST: snapshot polling on paid plans,
        │                    end-of-day closes on the free plan (auto-detected)
        ▼
   PriceCache (thread-safe, version counter, session_open)
        ├──→ SSE stream  GET /api/stream/prices
        ├──→ Portfolio valuation / snapshots / LLM context
        └──→ Trade execution (via TickerTracker)
```

| File | Purpose |
|------|---------|
| `models.py` | `PriceUpdate`: frozen dataclass; tick-over-tick and session change; `to_dict()` = PLAN.md §6 payload |
| `cache.py` | `PriceCache`: latest price per ticker; carries `session_open`; `version` bumps on update and remove |
| `interface.py` | `MarketDataSource` ABC (start/stop/add/remove/get_tickers/validate_ticker), `MarketDataUnavailableError` |
| `tickers.py` | `normalize_ticker()`: PLAN.md §8 format rule |
| `seed_prices.py` | Seed prices, per-ticker GBM params, correlation groups |
| `simulator.py` | `GBMSimulator` (Cholesky-correlated GBM + random events) and `SimulatorDataSource` |
| `massive_client.py` | `MassiveDataSource`, `extract_price()`, `fetch_eod_all()`: plan detection, EOD mode, seed-on-add |
| `factory.py` | `create_market_data_source()`: `MASSIVE_API_KEY`, `MASSIVE_POLL_INTERVAL` |
| `stream.py` | `create_stream_router()`: SSE with version-based change detection |
| `tracking.py` | `TickerTracker`: tracked set = watchlist ∪ positions; 400-level errors for routes |

## Fixes Over the Previous Version

- Massive mode produced **no prices**: it read `last_trade.timestamp`, which doesn't exist. It now uses `sip_timestamp` (ns) with fallbacks to the minute, day and previous-day bars.
- The free Massive plan has no snapshot access; it now falls back to end-of-day prices automatically.
- `session_open` / `session_change_percent` added (watchlist change %).
- SSE router built per call (no duplicate routes); removals reach clients, including `{}`.
- `validate_ticker()` added, so "unknown ticker" and "try again" are distinguishable.
- `MASSIVE_POLL_INTERVAL` added, with robust parsing.

## Tests

**131 tests, all passing; ~99% coverage of `app/market`; ruff clean.** Massive tests use real `massive` SDK model objects behind a fake client (no `MagicMock` snapshots). The simulator has statistical checks (log-return moments, sector correlations, event sizes). A shared contract suite runs both sources through the same lifecycle.

```bash
cd backend
uv run --extra dev pytest -v
uv run --extra dev pytest --cov=app
uv run --extra dev ruff check app tests
uv run market_data_demo.py        # live terminal dashboard (simulator)
```

## Usage for Downstream Code

```python
from app.market import PriceCache, TickerTracker, create_market_data_source, create_stream_router

cache = PriceCache()
app.include_router(create_stream_router(cache))          # before the static mount
source = create_market_data_source(cache)                # in the lifespan
await source.start(sorted(watchlist | positions))
tracker = TickerTracker(source, cache, is_needed=db.is_ticker_needed)

price = cache.get_price("AAPL")                          # float | None
fill = await tracker.price_for_trade("PYPL")             # then: await tracker.release("PYPL")
await source.stop()
```

See `MARKET_DATA_DESIGN.md` §14 for the lifespan, watchlist and trade-service sketches.
