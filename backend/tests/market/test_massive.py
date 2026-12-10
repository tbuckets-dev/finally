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
