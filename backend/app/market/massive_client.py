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
                # Must not raise from inside this except block: an exception here
                # would bypass the handler below and escape as a non-domain error.
                await self._switch_to_eod_safely()  # fall through to the eod check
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
