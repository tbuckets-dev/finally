# Massive API: Stock Prices for Multiple Tickers

Reference for fetching **real-time** and **end-of-day** US stock prices from Massive (formerly Polygon.io), for many tickers at once. It is written for the FinAlly market data layer (see `MARKET_INTERFACE.md`).

**Researched:** 2026-12-10. Sources: the official docs at `massive.com/docs` and knowledge-base articles (linked at the end), plus the source of the `massive` Python package **v2.2.0**, which is the version pinned in `backend/uv.lock`. Anything not confirmed is marked as such.

---

## 1. Key facts

| Topic | Fact |
|---|---|
| Base URL | `https://api.massive.com` |
| Auth | `Authorization: Bearer <key>` header **or** `?apiKey=<key>` query param (both documented) |
| Python package | `massive` (PyPI). It is the renamed `polygon-api-client`, with the same module layout. It reads `MASSIVE_API_KEY` from the environment by default |
| Subscriptions | One per asset class. **Stocks** tiers: Basic (free), Starter, Developer, Advanced, Business |
| Rate limits | **Basic: 5 requests/min** per asset class. Paid tiers: no request limit |
| Over the limit | HTTP `429`, body `{"status":"ERROR","error":"You've exceeded the maximum requests per minute..."}` |
| Not entitled | HTTP `403`, body `{"status":"NOT_AUTHORIZED","message":"Your plan doesn't include this data timeframe..."}` |

### Plan access: this decides which endpoint we can use

| Endpoint | Basic (free) | Starter | Developer | Advanced | Business |
|---|---|---|---|---|---|
| Snapshots (all, single, unified) | **not included** | 15-min delayed | 15-min delayed | real-time | real-time |
| Grouped daily / previous day / custom bars | end-of-day only | 15-min delayed | 15-min delayed | real-time | real-time |
| Last trade | not included | **not included** | 15-min delayed | real-time | Expansion only |
| WebSockets | not included | included | included | included | included |
| History | 2 years | 5 years | 10 years | all | all |

> ⚠️ **The free tier cannot poll live prices.** Basic has no snapshot access and only end-of-day bars. A day's bars become available at **8:15 PM ET**; earlier requests return `403`. The earlier assumption that the free tier can poll snapshots every 15 seconds was wrong. See §6.

Prices: Stocks Advanced is $199/month (20% off billed annually). Prices for the other tiers didn't load on the pricing page and are **not confirmed**. Real-time data also requires exchange agreements signed in the Massive dashboard.

---

## 2. Endpoints for multiple tickers

### 2.1 Full Market Snapshot: the main real-time endpoint

```
GET /v2/snapshot/locale/us/markets/stocks/tickers?tickers=AAPL,MSFT,NVDA
```

| Param | Type | Notes |
|---|---|---|
| `tickers` | string | Comma-separated, **case-sensitive**. Leave it out to get the whole market (10,000+ tickers) |
| `include_otc` | bool | Default `false` |

It returns every requested ticker in **one call**, so one poll costs one request however many tickers there are.

```json
{
  "status": "OK",
  "count": 1,
  "tickers": [
    {
      "ticker": "AAPL",
      "todaysChange": 0.98,
      "todaysChangePerc": 0.82,
      "updated": 1605195918306274000,
      "day":       {"o": 119.62, "h": 120.53, "l": 118.81, "c": 120.42, "v": 28727868, "vw": 119.725},
      "prevDay":   {"o": 117.19, "h": 119.63, "l": 116.44, "c": 119.49, "v": 110597265, "vw": 118.4998},
      "min":       {"o": 120.435, "h": 120.468, "l": 120.37, "c": 120.4167, "v": 270796, "av": 28724441, "t": 1684428600000},
      "lastTrade": {"p": 120.47, "s": 236, "t": 1605195918306274000, "x": 10, "i": "4046", "c": [37]},
      "lastQuote": {"p": 120.46, "s": 8, "P": 120.47, "S": 4, "t": 1605195929997325600}
    }
  ]
}
```

- `lastTrade` is present **only if your plan includes trades** (Developer and up). On **Starter** it is missing, so fall back to `min.c` or `day.c`.
- `lastQuote` is present only if your plan includes quotes.
- Snapshot data is cleared daily and fills in again as exchanges report. Since 2026-12-06 the docs say this happens at 9:00 PM ET, before the overnight session. The v2.2.0 client docstring still says 12am EST. Early in a session, `day` may be empty.

### 2.2 Single Ticker Snapshot

```
GET /v2/snapshot/locale/us/markets/stocks/tickers/{stocksTicker}
```

Same object as above, wrapped as `{"status", "request_id", "ticker": {...}}`. It's useful for checking that one new ticker exists (§5.3), but it costs one request per ticker.

### 2.3 Unified Snapshot (v3): an alternative

```
GET /v3/snapshot?ticker.any_of=AAPL,MSFT&limit=250
```

Supports up to 250 tickers per page via `ticker.any_of`, with pagination through `next_url`. Each result has `last_trade`, `last_minute`, `session` (`open`, `close`, `previous_close`, `change`, `change_percent`, ...) and `market_status`, which is one of `open`, `closed`, `early_trading`, `late_trading` or `overnight_trading`. Plan access is the same as v2. **v2 Full Market Snapshot is simpler for our needs.** Consider v3 only if `market_status` or the session split is wanted later.

### 2.4 Daily Market Summary (grouped daily): end-of-day prices for every ticker

```
GET /v2/aggs/grouped/locale/us/market/stocks/{date}?adjusted=true
```

One call returns the daily bar for **every** US stock on `date` (`YYYY-MM-DD`). You can't filter to a list of tickers, so filter on the client side. **Available on Basic** (end-of-day).

```json
{
  "status": "OK", "adjusted": true, "queryCount": 10985, "resultsCount": 10985,
  "results": [
    {"T": "AAPL", "o": 189.5, "h": 191.2, "l": 188.9, "c": 190.64, "v": 52345123, "vw": 190.1, "n": 612345, "t": 1733778000000}
  ]
}
```

`t` is Unix **milliseconds** (end of window). A weekend or holiday date returns `resultsCount: 0`.

### 2.5 Previous Day Bar: one ticker

```
GET /v2/aggs/ticker/{stocksTicker}/prev?adjusted=true
```

Gives the previous trading day's OHLC for one ticker. Available on all plans, but it costs one request per ticker, so for many tickers use grouped daily instead.

### 2.6 Custom Bars (history)

```
GET /v2/aggs/ticker/{stocksTicker}/range/{multiplier}/{timespan}/{from}/{to}
```

Gives historical OHLC bars, e.g. `/range/1/day/2026-11-01/2026-12-01`. FinAlly does not use this (there's no historical price endpoint), but it is the route if historical charts are added. Since 2026-12-07 a daily bar's `t` is 9:00 PM ET the evening before its date.

### 2.7 Last Trade

```
GET /v2/last/trade/{stocksTicker}
```

One ticker per call, and **not on Basic or Starter**. The snapshot's `lastTrade` gives the same data for many tickers in one call, so we don't use this.

---

## 3. Timestamp units: easy to get wrong

| Field | Unit | Convert to Unix seconds |
|---|---|---|
| Snapshot `updated` | **nanoseconds** | `/ 1e9` |
| Snapshot `lastTrade.t`, `lastQuote.t` | **nanoseconds** | `/ 1e9` |
| Snapshot `min.t` | milliseconds | `/ 1e3` |
| Aggregate bar `t` (grouped, prev, custom) | milliseconds | `/ 1e3` |

---

## 4. Python client (`massive` v2.2.0)

```python
from massive import RESTClient
from massive.rest.models import SnapshotMarketType
from massive.exceptions import AuthError, BadResponse

client = RESTClient()  # reads MASSIVE_API_KEY; or RESTClient(api_key="...")
```

- The client is **synchronous** (urllib3). In FastAPI, call it with `await asyncio.to_thread(...)`.
- It sends the key as a Bearer header. Base URL is `https://api.massive.com`.
- Errors: `AuthError` for a missing key. `BadResponse(body)` for **any non-200**, including 403 and 429. Check the body text to tell them apart.
- It retries **429/5xx automatically** (3 retries, backoff 0.1s → 0.4s). On Basic, each retry of a 429 uses up more of the 5/min budget.

### 4.1 Real-time prices for a list of tickers

```python
def fetch_snapshots(client: RESTClient, tickers: list[str]) -> dict[str, tuple[float, float]]:
    """Return {ticker: (price, unix_seconds)}. One API call for all tickers."""
    snaps = client.get_snapshot_all(market_type=SnapshotMarketType.STOCKS, tickers=tickers)
    out = {}
    for s in snaps:
        price, ts = extract_price(s)
        if price is not None:
            out[s.ticker] = (price, ts)
    return out


def extract_price(s) -> tuple[float | None, float | None]:
    """Best available price from a TickerSnapshot, falling back by plan and time of day."""
    if s.last_trade and s.last_trade.price:                 # Developer+ (has trades)
        return s.last_trade.price, s.last_trade.sip_timestamp / 1e9   # ns -> s
    if s.min and s.min.close:                               # Starter: latest minute bar
        return s.min.close, (s.min.timestamp or 0) / 1e3     # ms -> s
    if s.day and s.day.close:
        return s.day.close, (s.updated or 0) / 1e9
    if s.prev_day and s.prev_day.close:                     # before today's first trade
        return s.prev_day.close, (s.updated or 0) / 1e9
    return None, None
```

Model field names (verified in the package source). Use these, not the raw JSON keys:

| Model | Fields |
|---|---|
| `TickerSnapshot` | `ticker`, `day`, `prev_day`, `min`, `last_trade`, `last_quote`, `todays_change`, `todays_change_percent`, `updated` |
| `LastTrade` | `price`, `size`, `sip_timestamp` (ns), `participant_timestamp`, `trf_timestamp`, `exchange`, `conditions`, `id`. **There is no `timestamp` attribute** |
| `Agg` (`day`, `prev_day`) | `open`, `high`, `low`, `close`, `volume`, `vwap`, `timestamp` (ms) |
| `MinuteSnapshot` (`min`) | `open`, `high`, `low`, `close`, `volume`, `accumulated_volume`, `vwap`, `timestamp` (ms) |

> 🐛 **Bug in the current `backend/app/market/massive_client.py`:** it reads `snap.last_trade.timestamp` and divides by 1000. The real `LastTrade` model has no `timestamp` attribute, so every snapshot raises `AttributeError`, gets logged and skipped, and **Massive mode never produces a price**. The unit tests pass only because they build snapshots with `MagicMock`, which accepts any attribute. The fix is `extract_price()` above. Tests should build real `TickerSnapshot.from_dict({...})` objects instead.

### 4.2 End-of-day prices for a list of tickers

```python
from datetime import date, timedelta

def fetch_eod(client: RESTClient, tickers: list[str], max_lookback_days: int = 7) -> dict[str, tuple[float, float]]:
    """Latest available daily close for each ticker. One call per date tried (usually 1-2)."""
    wanted = set(tickers)
    d = date.today()
    for _ in range(max_lookback_days):
        try:
            bars = client.get_grouped_daily_aggs(date=d.isoformat(), adjusted=True)
        except BadResponse as e:
            if "NOT_AUTHORIZED" in str(e):   # Basic: today not published until 8:15 PM ET
                d -= timedelta(days=1)
                continue
            raise
        if bars:                              # empty on weekends/holidays
            return {b.ticker: (b.close, b.timestamp / 1e3) for b in bars if b.ticker in wanted}
        d -= timedelta(days=1)
    return {}
```

### 4.3 Checking that one ticker exists

```python
def ticker_exists(client: RESTClient, ticker: str) -> bool:
    try:
        client.get_snapshot_ticker(SnapshotMarketType.STOCKS, ticker)
        return True
    except BadResponse:
        return False
```

This costs one request. It needs a paid plan, because snapshots aren't on Basic. On Basic, the free alternative is to look the ticker up in the grouped-daily result you already have.

### 4.4 Raw HTTP (no SDK)

```bash
curl -H "Authorization: Bearer $MASSIVE_API_KEY" \
  "https://api.massive.com/v2/snapshot/locale/us/markets/stocks/tickers?tickers=AAPL,MSFT"

curl "https://api.massive.com/v2/aggs/grouped/locale/us/market/stocks/2026-12-09?adjusted=true&apiKey=$MASSIVE_API_KEY"
```

```python
import httpx

async def snapshot_raw(api_key: str, tickers: list[str]) -> dict:
    async with httpx.AsyncClient(base_url="https://api.massive.com", timeout=10) as c:
        r = await c.get("/v2/snapshot/locale/us/markets/stocks/tickers",
                        params={"tickers": ",".join(tickers)},
                        headers={"Authorization": f"Bearer {api_key}"})
        r.raise_for_status()
        return r.json()
```

---

## 5. Polling strategy by plan

| Plan | Endpoint | Interval | Data freshness |
|---|---|---|---|
| Basic (free) | Grouped daily (§2.4) | Every 15–60 min (the data changes once a day) | Previous close, or today's close after 8:15 PM ET |
| Starter / Developer | Full Market Snapshot | 5–15s (no request limit) | 15-min delayed |
| Advanced / Business | Full Market Snapshot | 2–5s | Real-time |

- **One request per poll** for all tracked tickers, whatever the tier.
- **New tickers:** a snapshot poll picks them up on the next cycle. On Basic they are in the grouped result already held in memory, so no extra call is needed.
- **Outside market hours** the snapshot keeps returning the last trade, so prices stop changing. That's correct behaviour: the UI simply stops flashing.
- **WebSockets** (paid tiers; endpoint URL not researched here) would give true push updates. PLAN.md §6 chooses REST polling for simplicity, so WebSockets are out of scope.

---

## 6. What this means for FinAlly

1. **Detect the plan at runtime:** try a snapshot. On a `403 NOT_AUTHORIZED`, switch the source to end-of-day mode (grouped daily, slow poll). This is designed in `MARKET_INTERFACE.md` §4.
2. **Fix price extraction** (§4.1). Today Massive mode silently produces nothing.
3. **Correct the timestamp units:** nanoseconds for trades, milliseconds for bars.
4. **PLAN.md §8, "Massive mode rejects tickers with no data":** checking costs one call per add, and on Basic it is only possible against the end-of-day set. `MARKET_INTERFACE.md` §5 recommends a cheap `validate_ticker()` that each source implements its own way.
5. **Update the planning docs:** `PLAN.md` §6 and `MARKET_DATA_SUMMARY.md` say "free tier: poll every 15 seconds". On the free tier that gets a `403` on every poll. They should say "free tier: end-of-day prices only".

---

## Sources

- [Full Market Snapshot](https://massive.com/docs/rest/stocks/snapshots/full-market-snapshot)
- [Single Ticker Snapshot](https://massive.com/docs/rest/stocks/snapshots/single-ticker-snapshot)
- [Unified Snapshot](https://massive.com/docs/rest/stocks/snapshots/unified-snapshot)
- [Daily Market Summary (grouped daily)](https://massive.com/docs/rest/stocks/aggregates/daily-market-summary)
- [Previous Day Bar](https://massive.com/docs/rest/stocks/aggregates/previous-day-bar)
- [Custom Bars](https://massive.com/docs/rest/stocks/aggregates/custom-bars)
- [Last Trade](https://massive.com/docs/rest/stocks/trades-quotes/last-trade)
- [REST Quickstart (auth)](https://massive.com/docs/rest/quickstart)
- [KB: request limits](https://massive.com/knowledge-base/article/what-is-the-request-limit-for-massives-restful-apis)
- [KB: subscriptions](https://massive.com/knowledge-base/article/what-are-the-different-massive-subscriptions-i-can-use)
- [KB: Basic plan previous-day data timing](https://massive.com/knowledge-base/article/on-the-free-basic-plan-when-can-i-pull-the-previous-trading-days-data)
- [Pricing](https://massive.com/pricing)
- `massive` 2.2.0 source (PyPI): `rest/snapshot.py`, `rest/aggs.py`, `rest/base.py`, `rest/models/{snapshot,trades,aggs}.py`, `exceptions.py`

**Not confirmed:** prices for Basic, Starter and Developer; whether `api.polygon.io` still works; a full per-plan matrix for WebSockets and quotes.
