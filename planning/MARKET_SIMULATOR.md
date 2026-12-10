# Market Simulator

How FinAlly makes up realistic live stock prices when no `MASSIVE_API_KEY` is set. It is the default source: no API key, no network, and prices change every 500ms. The code is in `backend/app/market/simulator.py` (engine and data source) and `seed_prices.py` (parameters). It implements the `MarketDataSource` interface in `MARKET_INTERFACE.md`.

---

## 1. Goals

| Goal | How |
|---|---|
| Looks like a real market | Geometric Brownian Motion: prices stay positive, moves scale with price, and each ticker has its own volatility |
| Stocks move together | Correlated random draws via a Cholesky factor of a sector correlation matrix |
| Something to watch | Rare random 2–5% "events" |
| Works for any ticker | Known tickers get realistic seeds and parameters; unknown ones get sensible defaults |
| Cheap | One NumPy draw plus a matrix–vector product per tick; under 1ms for dozens of tickers |

Not goals: order books, bid/ask spreads, volume, market hours, or matching any real price history.

---

## 2. The math

### 2.1 Geometric Brownian Motion

Each tick, every price is multiplied by a log-normal factor:

```
S(t+dt) = S(t) · exp( (μ − σ²/2)·dt + σ·√dt·Z )
```

| Symbol | Meaning | Source |
|---|---|---|
| `μ` | annual drift (expected return) | `TICKER_PARAMS[t]["mu"]` |
| `σ` | annual volatility | `TICKER_PARAMS[t]["sigma"]` |
| `dt` | tick length as a fraction of a **trading** year | `0.5 / (252 × 6.5 × 3600) ≈ 8.48e-8` |
| `Z` | standard normal draw, correlated across tickers | §2.2 |

Why GBM: multiplying can never take a price below zero, and percentage moves don't depend on price level. A $50 stock and an $800 stock both move in proportion to their price. The `−σ²/2` term (the Itô correction) makes the *expected* price grow at rate `μ`.

**How big a move is per tick:** the standard deviation is `σ·√dt`. For AAPL that's `0.22 × 2.9e-4 ≈ 0.0064%`, about **1.2¢ on $190**. Over a wall-clock hour (7,200 ticks) that adds up to about `σ·√(3600/5,896,800) ≈ 0.54%`, which looks like a normal trading hour. Because `dt` is measured in *trading* time, one wall-clock hour of the simulator behaves like one hour of a real trading session.

### 2.2 Correlated moves (Cholesky)

Independent draws would make every ticker wander on its own. Real markets move in sectors. Given a correlation matrix `C`, its Cholesky factor `L` (with `C = L·Lᵀ`) turns independent normals into correlated ones:

```python
z_ind  = np.random.standard_normal(n)
z_corr = L @ z_ind          # Cov(z_corr) = C
```

The correlation for each pair of tickers comes from sector groups in `seed_prices.py`:

| Pair | ρ |
|---|---|
| Both tech (AAPL, GOOGL, MSFT, AMZN, META, NVDA, NFLX) | 0.6 |
| Both finance (JPM, V) | 0.5 |
| TSLA with anything | 0.3 |
| Cross-sector, or any unknown ticker | 0.3 |

Every pair has `ρ` of at least 0.3, which gives a mild market-wide factor: on a strong tick most tickers flash the same colour, as they do in a real market. All the values are moderate and positive, so `C` is always positive-definite and `np.linalg.cholesky` doesn't fail. `L` is rebuilt (O(n²), n < 50) only when tickers are added or removed, never on each tick. With 0 or 1 tickers, `L = None` and the raw draw is used.

### 2.3 Random events

After the GBM step, each ticker has a probability `p = 0.001` per tick of a shock:

```python
if random.random() < event_probability:
    price *= 1 + random.uniform(0.02, 0.05) * random.choice([-1, 1])
```

With 10 tickers at 2 ticks per second, that's about **one event every 50 seconds** somewhere on the watchlist, and about one every 8 minutes for any single ticker. That's enough to keep a demo lively and give the AI something to comment on. Events are not correlated and don't revert; the price just continues from its new level.

---

## 3. Parameters (`seed_prices.py`)

| Ticker | Seed $ | σ | μ | Character |
|---|---|---|---|---|
| AAPL | 190 | 0.22 | 0.05 | steady large-cap |
| GOOGL | 175 | 0.25 | 0.05 | |
| MSFT | 420 | 0.20 | 0.05 | steady |
| AMZN | 185 | 0.28 | 0.05 | |
| TSLA | 250 | **0.50** | 0.03 | very volatile, its own path |
| NVDA | 800 | **0.40** | 0.08 | volatile, strong drift |
| META | 500 | 0.30 | 0.05 | |
| JPM | 195 | 0.18 | 0.04 | calm (bank) |
| V | 280 | 0.17 | 0.04 | calmest (payments) |
| NFLX | 600 | 0.35 | 0.05 | volatile |
| *unknown* | `uniform(50, 300)` | 0.25 | 0.05 | `DEFAULT_PARAMS` |

To make a ticker realistic, add it to `SEED_PRICES`, `TICKER_PARAMS` and, if it fits a sector, `CORRELATION_GROUPS`. No code changes are needed.

---

## 4. Code structure

There are two layers, so the maths can be tested without asyncio:

```
GBMSimulator                     pure, synchronous, no I/O
  __init__(tickers, dt, event_probability)
  step() -> dict[str, float]     advance every ticker one tick; returns prices rounded to 2 dp
  add_ticker(t) / remove_ticker(t)   update state, rebuild Cholesky
  get_price(t) / get_tickers()
  _add_ticker_internal(t)        seed price and params (batch init without rebuild)
  _rebuild_cholesky()
  _pairwise_correlation(t1, t2)  static; sector rules

SimulatorDataSource(MarketDataSource)    async adapter, writes to PriceCache
  start(tickers)   build GBMSimulator, seed the cache with starting prices, launch _run_loop task
  _run_loop()      forever: prices = sim.step(); cache.update(...) each; sleep(0.5)
  add_ticker(t)    sim.add_ticker(t) + cache.update(t, seed) → the price appears at once
  remove_ticker(t) sim.remove_ticker(t) + cache.remove(t)
  stop()           cancel the task, await it
  validate_ticker(t) -> True     🔧 to add (MARKET_INTERFACE.md §5)
```

Design choices:

- **Full-precision prices internally, rounded on output.** `step()` returns 2-dp values, but `_prices` keeps full precision so rounding doesn't build up over thousands of ticks.
- **The loop survives errors.** `_run_loop` catches and logs any exception from a step, then keeps ticking. A bad tick must not stop prices for good.
- **Seeding the cache at `start()` and `add_ticker()`** means SSE has data on the first frame and a new watchlist ticker shows a price in under 500ms (PLAN.md §6).
- **Uses `np.random` and `random` globals.** There is no seed injection, so runs aren't reproducible. Tests check statistical properties, not exact values (§6).

---

## 5. Behaviours to know

| Behaviour | Consequence |
|---|---|
| `remove_ticker` deletes all state | Re-adding a known ticker restarts at its seed price; an unknown ticker gets a **new** random seed. That's why `session_open` resets per tracking period (MARKET_INTERFACE.md §2.2) |
| Prices restart from seed on every backend restart | Positions bought at simulated prices show an immediate gain or loss after a restart. That's acceptable for a demo; persisting the last price is a possible improvement |
| The 2-dp rounding in `PriceCache` | Calm tickers sometimes produce `flat` ticks, so no flash. That's realistic |
| No market hours | Prices move 24/7 |
| Not thread-safe | `step()` and `add_ticker()` share `_tickers` and `_cholesky` with no lock. Every call must run on the event loop (MARKET_INTERFACE.md §2.3) |

---

## 6. Testing

Existing coverage (`tests/market/test_simulator.py`, `test_simulator_source.py`):

- `step()` returns every ticker; prices stay positive over many steps
- unknown tickers get a seed in [50, 300] and the default parameters
- add/remove rebuilds Cholesky; adding a duplicate does nothing; removing the last ticker leaves `L = None`
- pairwise correlation follows the sector rules
- the data source seeds the cache on start/add, clears it on remove, and the loop writes over time

Statistical checks worth adding (use a large `dt` or many steps, and loose tolerances):

- **Log-returns:** the mean is about `(μ − σ²/2)·dt` and the standard deviation about `σ·√dt` over about 10k steps
- **Correlation:** the sample correlation of log-returns for AAPL/MSFT is about 0.6 and for AAPL/JPM about 0.3 (±0.1)
- **Events:** with `event_probability=1.0`, every tick moves at least 2%; with `0.0`, no tick moves more than 6σ

---

## 7. Possible extensions (not in scope)

- **Mean reversion** (Ornstein–Uhlenbeck on log-price) to stop prices drifting far from their seeds over long sessions.
- **A volatility regime** (e.g. GARCH-lite, or a `VIX`-style multiplier) for calm and stormy periods.
- **Seeding from a real close:** if a Massive key with end-of-day access exists, start the simulator from yesterday's real closes instead of fixed seeds.
- **A reproducible mode:** an injectable `numpy.random.Generator` for deterministic E2E runs.
