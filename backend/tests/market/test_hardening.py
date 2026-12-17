"""Adversarial / integration tests for the market data subsystem.

Covers regressions found while hardening the backend, plus end-to-end behaviour
(real ASGI SSE stream, simulator + tracker flows, concurrency) that the
per-module unit tests don't exercise.
"""

import asyncio
import json
import random
import threading
import time

import numpy as np
import pytest
from fastapi import FastAPI

from app.market import (
    PriceCache,
    PriceUnavailableError,
    TickerTracker,
    create_stream_router,
)
from app.market.interface import MarketDataUnavailableError
from app.market.massive_client import latest_trading_day_candidates
from app.market.seed_prices import SEED_PRICES
from app.market.simulator import GBMSimulator, SimulatorDataSource

from .test_massive import NOT_AUTHORIZED, FakeClient, bar, make, snap

SSE_KEYS = {
    "ticker",
    "price",
    "previous_price",
    "timestamp",
    "change",
    "change_percent",
    "direction",
    "session_open",
    "session_change_percent",
}


def _all_dates(value):
    return {d.isoformat(): value for d in latest_trading_day_candidates()}


# --------------------------------------------------------------------------- regressions


@pytest.mark.asyncio
class TestMassiveValidateFallback:
    async def test_403_then_eod_network_failure_is_unavailable_not_raw_error(self):
        """Regression: a failing EOD load inside the 403 handler used to escape as
        ConnectionError (→ HTTP 500) instead of MarketDataUnavailableError (→ 400)."""
        client = FakeClient(
            single={"PYPL": NOT_AUTHORIZED}, grouped=_all_dates(ConnectionError("down"))
        )
        _, src = make(client)
        with pytest.raises(MarketDataUnavailableError):
            await src.validate_ticker("PYPL")
        assert src.mode == "eod"

    async def test_403_then_eod_loaded_validates_from_memory(self):
        client = FakeClient(
            single={"PYPL": NOT_AUTHORIZED}, grouped=_all_dates([bar("PYPL", 68.0)])
        )
        _, src = make(client)
        assert await src.validate_ticker("PYPL") is True
        assert await src.validate_ticker("NOPE") is False

    async def test_tracker_maps_failure_to_price_unavailable(self):
        client = FakeClient(
            single={"PYPL": NOT_AUTHORIZED}, grouped=_all_dates(ConnectionError("down"))
        )
        cache, src = make(client)
        tracker = TickerTracker(src, cache, lambda t: False)
        with pytest.raises(PriceUnavailableError):
            await tracker.check_exists("PYPL")


@pytest.mark.asyncio
class TestSimulatorStartNormalises:
    async def test_start_uppercases_trims_and_dedupes(self):
        cache = PriceCache()
        src = SimulatorDataSource(cache)
        await src.start(["aapl", " AAPL ", "msft"])
        try:
            assert src.get_tickers() == ["AAPL", "MSFT"]
            assert set(cache.get_all()) == {"AAPL", "MSFT"}
            assert cache.get_price("AAPL") == SEED_PRICES["AAPL"]  # seed price, not random
            v = cache.version
            await src.add_ticker("AAPL")  # already tracked: no new ticker
            assert src.get_tickers() == ["AAPL", "MSFT"]
            assert cache.version >= v
        finally:
            await src.stop()


# --------------------------------------------------------------------------- simulator


class TestSimulatorScale:
    def test_many_mixed_tickers_cholesky_and_positive_prices(self):
        random.seed(7)
        np.random.seed(7)
        names = list(SEED_PRICES) + [f"X{i}" for i in range(60)]
        sim = GBMSimulator(names, event_probability=0.05)  # lots of shocks
        for _ in range(2_000):
            prices = sim.step()
        assert set(prices) == set(names)
        assert all(p > 0 for p in prices.values())

    def test_add_remove_churn_keeps_matrix_consistent(self):
        sim = GBMSimulator(["AAPL"])
        for i in range(30):
            sim.add_ticker(f"T{i}")
            if i % 3 == 0:
                sim.remove_ticker(f"T{i}")
        n = len(sim.get_tickers())
        assert sim._cholesky is not None and sim._cholesky.shape == (n, n)
        assert len(sim.step()) == n

    def test_remove_down_to_one_and_zero(self):
        sim = GBMSimulator(["AAPL", "MSFT"])
        sim.remove_ticker("MSFT")
        assert sim._cholesky is None and list(sim.step()) == ["AAPL"]
        sim.remove_ticker("AAPL")
        assert sim.step() == {}


@pytest.mark.asyncio
async def test_simulator_stop_means_no_more_cache_writes():
    cache = PriceCache()
    src = SimulatorDataSource(cache, update_interval=0.01)
    await src.start(["AAPL"])
    await asyncio.sleep(0.05)
    await src.stop()
    v = cache.version
    await asyncio.sleep(0.05)
    assert cache.version == v
    await src.stop()  # idempotent


# --------------------------------------------------------------------------- tracker flows


@pytest.mark.asyncio
class TestTrackerOnSimulator:
    async def _setup(self, watchlist, positions):
        cache = PriceCache()
        src = SimulatorDataSource(cache, update_interval=60)
        await src.start(sorted(watchlist | positions))
        tracker = TickerTracker(src, cache, lambda t: t in watchlist or t in positions)
        return cache, src, tracker

    async def test_full_lifecycle(self):
        watchlist, positions = {"AAPL"}, set()
        cache, src, tr = await self._setup(watchlist, positions)
        try:
            # buy an untracked ticker → tracked + priced, then held
            price = await tr.price_for_trade("PYPL")
            assert price > 0 and tr.is_tracked("PYPL")
            positions.add("PYPL")
            await tr.release("PYPL")
            assert tr.is_tracked("PYPL")

            # add held ticker to watchlist, then remove it: still tracked (held)
            watchlist.add("PYPL")
            await tr.track("PYPL")
            watchlist.discard("PYPL")
            await tr.release("PYPL")
            assert tr.is_tracked("PYPL") and "PYPL" in cache

            # sell to zero: untracked and gone from the cache
            positions.discard("PYPL")
            await tr.release("PYPL")
            assert not tr.is_tracked("PYPL") and "PYPL" not in cache

            # remove a watchlist ticker with no position
            watchlist.discard("AAPL")
            await tr.release("AAPL")
            assert src.get_tickers() == [] and len(cache) == 0
        finally:
            await src.stop()

    async def test_concurrent_trades_on_same_untracked_ticker(self):
        cache, src, tr = await self._setup(set(), set())
        try:
            prices = await asyncio.gather(*(tr.price_for_trade("ZZZ") for _ in range(5)))
            assert len(set(prices)) == 1 and src.get_tickers() == ["ZZZ"]
        finally:
            await src.stop()


# --------------------------------------------------------------------------- massive races


@pytest.mark.asyncio
async def test_massive_remove_during_inflight_seed_does_not_resurrect():
    gate = threading.Event()

    class Slow(FakeClient):
        def get_snapshot_ticker(self, market_type, ticker, **_):
            gate.wait(2)
            return snap(ticker, trade=(10.0, None))

    cache, src = make(Slow())
    add = asyncio.create_task(src.add_ticker("PYPL"))
    await asyncio.sleep(0.02)
    await src.remove_ticker("PYPL")
    gate.set()
    await add
    assert "PYPL" not in cache and src.get_tickers() == []


@pytest.mark.asyncio
async def test_massive_poll_snapshot_for_removed_ticker_is_ignored():
    client = FakeClient(
        snapshots=[[snap("AAPL", trade=(1.0, None)), snap("GONE", trade=(2.0, None))]]
    )
    cache, src = make(client)
    src._tickers = ["AAPL"]
    await src._poll_once()
    assert set(cache.get_all()) == {"AAPL"}


# --------------------------------------------------------------------------- cache concurrency


def test_cache_thread_safety_and_session_open():
    cache = PriceCache()
    cache.update("AAPL", 100.0)
    n_threads, n_updates = 8, 2_000

    def worker(seed):
        rnd = random.Random(seed)
        for _ in range(n_updates):
            cache.update("AAPL", rnd.uniform(50, 150))
            cache.update(f"T{seed}", rnd.uniform(1, 10))

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(n_threads)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert cache.version == 1 + n_threads * n_updates * 2
    assert cache.get("AAPL").session_open == 100.0
    assert len(cache) == 1 + n_threads


# --------------------------------------------------------------------------- SSE over real ASGI


async def _read_sse(app, n_frames, timeout=3.0):
    """Drive the ASGI app directly; disconnect after n data frames. Returns (start, frames)."""
    disconnect = asyncio.Event()
    start: dict = {}
    body = b""

    async def receive():
        if not start:
            return {"type": "http.request", "body": b"", "more_body": False}
        await disconnect.wait()
        return {"type": "http.disconnect"}

    async def send(msg):
        nonlocal body
        if msg["type"] == "http.response.start":
            start.update(msg)
        elif msg["type"] == "http.response.body":
            body += msg.get("body", b"")
            if body.count(b"data: ") >= n_frames:
                disconnect.set()

    scope = {
        "type": "http",
        "asgi": {"version": "3.0", "spec_version": "2.4"},
        "http_version": "1.1",
        "method": "GET",
        "scheme": "http",
        "path": "/api/stream/prices",
        "raw_path": b"/api/stream/prices",
        "query_string": b"",
        "headers": [(b"host", b"test")],
        "client": ("127.0.0.1", 1234),
        "server": ("test", 80),
    }
    await asyncio.wait_for(app(scope, receive, send), timeout)
    return start, body.decode()


@pytest.mark.asyncio
async def test_sse_end_to_end_with_live_simulator():
    cache = PriceCache()
    src = SimulatorDataSource(cache, update_interval=0.02)
    await src.start(list(SEED_PRICES))
    app = FastAPI()
    app.include_router(create_stream_router(cache, interval=0.02))
    try:
        start, text = await _read_sse(app, n_frames=3)
    finally:
        await src.stop()

    assert start["status"] == 200
    headers = dict(start["headers"])
    assert headers[b"content-type"].startswith(b"text/event-stream")
    assert text.startswith("retry: 1000\n\n")

    frames = [f.removeprefix("data: ") for f in text.split("\n\n") if f.startswith("data: ")]
    assert len(frames) >= 3
    for raw in frames:
        payload = json.loads(raw)  # must be valid JSON (no NaN etc.)
        assert set(payload) == set(SEED_PRICES)
        for ticker, item in payload.items():
            assert set(item) == SSE_KEYS
            assert item["ticker"] == ticker
            assert item["direction"] in {"up", "down", "flat"}
            assert isinstance(item["timestamp"], float) and item["timestamp"] <= time.time() + 1
            assert item["session_open"] == SEED_PRICES[ticker]


@pytest.mark.asyncio
async def test_sse_client_disconnect_ends_generator_promptly():
    cache = PriceCache()
    cache.update("AAPL", 1.0)
    app = FastAPI()
    app.include_router(create_stream_router(cache, interval=0.01))
    t0 = time.monotonic()
    _, text = await _read_sse(app, n_frames=1, timeout=2.0)
    assert time.monotonic() - t0 < 1.0
    assert '"AAPL"' in text
