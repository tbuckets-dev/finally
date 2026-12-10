"""MassiveDataSource: startup, background loop and runtime plan changes."""

import asyncio
import logging
import time
from unittest.mock import patch

import pytest
from massive.exceptions import BadResponse

from app.market.interface import MarketDataUnavailableError
from app.market.massive_client import (
    MassiveDataSource,
    fetch_eod_all,
    latest_trading_day_candidates,
)

from .test_massive import NOT_AUTHORIZED, FakeClient, bar, make, snap


def _all_dates(value):
    return {d.isoformat(): value for d in latest_trading_day_candidates()}


@pytest.mark.asyncio
class TestStartup:
    async def test_start_creates_client_with_key(self):
        source = MassiveDataSource("secret", price_cache=None, poll_interval=60)  # type: ignore[arg-type]
        with patch("app.market.massive_client.RESTClient") as rest:
            rest.return_value = FakeClient()
            await source.start([])
        rest.assert_called_once_with(api_key="secret")
        await source.stop()

    async def test_start_does_not_hang_on_slow_api(self, monkeypatch):
        class Slow(FakeClient):
            def get_snapshot_all(self, *a, **k):
                time.sleep(0.3)
                return []

        cache, src = make(Slow())
        monkeypatch.setattr(MassiveDataSource, "START_TIMEOUT", 0.05)
        t0 = time.monotonic()
        await src.start(["AAPL"])
        assert time.monotonic() - t0 < 0.25
        assert src._task is not None and not src._task.done()
        await src.stop()


@pytest.mark.asyncio
class TestLoop:
    async def test_loop_keeps_polling(self):
        client = FakeClient(snapshots=[[snap("AAPL", trade=(1.0, 1))], [snap("AAPL", trade=(2.0, 2))]])
        cache, src = make(client, interval=0.01)
        await src.start(["AAPL"])
        await asyncio.sleep(0.1)
        await src.stop()
        assert cache.get_price("AAPL") == 2.0
        assert sum(1 for c in client.calls if c[0] == "all") >= 2

    async def test_poll_403_at_runtime_switches_to_eod(self):
        client = FakeClient(snapshots=[NOT_AUTHORIZED], grouped=_all_dates([bar("AAPL", 190.0)]))
        cache, src = make(client)
        src._tickers = ["AAPL"]
        await src._poll_once()
        assert src.mode == "eod" and cache.get_price("AAPL") == 190.0

    async def test_eod_poll_error_is_logged_not_raised(self, caplog):
        _, src = make(FakeClient(grouped=_all_dates(BadResponse("boom"))))
        src._mode = "eod"
        with caplog.at_level(logging.ERROR):
            await src._poll_once()
        assert "Massive poll failed" in caplog.text

    async def test_eod_switch_failure_is_safe(self, caplog):
        client = FakeClient(snapshots=[NOT_AUTHORIZED], grouped=_all_dates(ConnectionError("down")))
        cache, src = make(client)
        src._tickers = ["AAPL"]
        with caplog.at_level(logging.ERROR):
            await src._poll_once()
        assert src.mode == "eod" and "AAPL" not in cache
        assert "end-of-day load failed" in caplog.text

    async def test_generic_poll_exception_is_logged(self, caplog):
        _, src = make(FakeClient(snapshots=[RuntimeError("max retries")]))
        src._tickers = ["AAPL"]
        with caplog.at_level(logging.ERROR):
            await src._poll_once()
        assert "max retries" in caplog.text

    async def test_snapshot_without_price_is_skipped(self):
        cache, src = make(FakeClient(snapshots=[[snap("AAPL")]]))
        src._tickers = ["AAPL"]
        await src._poll_snapshot()
        assert "AAPL" not in cache

    async def test_eod_without_data_retries_fast_then_slows(self, monkeypatch):
        slept: list[float] = []

        async def fake_sleep(seconds):
            slept.append(seconds)
            if len(slept) >= 2:
                raise asyncio.CancelledError

        cache, src = make(FakeClient(grouped=_all_dates([bar("AAPL", 1.0)])), interval=7)
        src._mode = "eod"
        monkeypatch.setattr("app.market.massive_client.asyncio.sleep", fake_sleep)
        with pytest.raises(asyncio.CancelledError):
            await src._poll_loop()
        assert slept == [7, MassiveDataSource.EOD_REFRESH_INTERVAL]


@pytest.mark.asyncio
class TestAddAndValidateEdgeCases:
    async def test_add_403_switches_to_eod_and_seeds(self):
        client = FakeClient(single={"PYPL": NOT_AUTHORIZED}, grouped=_all_dates([bar("PYPL", 68.0)]))
        cache, src = make(client)
        await src.add_ticker("PYPL")
        assert src.mode == "eod" and cache.get_price("PYPL") == 68.0

    async def test_add_other_bad_response_is_quiet(self):
        cache, src = make(FakeClient(single={"PYPL": BadResponse("500")}))
        await src.add_ticker("PYPL")
        assert src.get_tickers() == ["PYPL"] and "PYPL" not in cache

    async def test_add_duplicate_makes_no_call(self):
        client = FakeClient()
        _, src = make(client)
        src._tickers = ["AAPL"]
        await src.add_ticker("aapl")
        assert client.calls == []

    async def test_validate_network_error_is_unavailable(self):
        _, src = make(FakeClient(single={"AAPL": ConnectionError("down")}))
        with pytest.raises(MarketDataUnavailableError):
            await src.validate_ticker("AAPL")

    async def test_validate_empty_result_is_false(self):
        _, src = make(FakeClient(single={"AAPL": []}))
        assert await src.validate_ticker("AAPL") is False

    async def test_validate_ticker_without_price_is_false(self):
        _, src = make(FakeClient(single={"AAPL": snap("AAPL")}))
        assert await src.validate_ticker("AAPL") is False


def test_fetch_eod_all_returns_empty_when_nothing_published():
    assert fetch_eod_all(FakeClient(grouped=_all_dates([]))) == {}
