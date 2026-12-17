"""Service-layer tests: portfolio math, trading, watchlist, snapshots."""

from __future__ import annotations

import asyncio

import pytest

from app import db
from app.db import TradeError
from app.market import InvalidTickerError
from app.services.errors import NotFoundError
from app.services.portfolio import compute_portfolio, total_value
from app.services.snapshots import start_snapshot_task
from app.services.trading import execute_trade
from app.services.watchlist import add_ticker, remove_ticker


async def test_portfolio_math(market):
    cache, _, tracker = market
    cache.update("AAPL", 100.0)
    cache.update("MSFT", 200.0)
    await execute_trade(tracker, cache, "AAPL", "buy", 10)  # 1000
    await execute_trade(tracker, cache, "MSFT", "buy", 5)  # 1000
    cache.update("AAPL", 110.0)  # +100
    cache.update("MSFT", 190.0)  # -50

    p = compute_portfolio(cache)
    assert p["cash_balance"] == pytest.approx(8000.0)
    assert p["positions_value"] == pytest.approx(1100 + 950)
    assert p["total_value"] == pytest.approx(10050.0)
    assert p["unrealized_pnl"] == pytest.approx(50.0)
    assert p["unrealized_pnl_percent"] == pytest.approx(2.5)
    by = {x["ticker"]: x for x in p["positions"]}
    assert by["AAPL"]["unrealized_pnl_percent"] == pytest.approx(10.0)
    assert by["MSFT"]["unrealized_pnl_percent"] == pytest.approx(-5.0)
    assert by["AAPL"]["weight_percent"] == pytest.approx(1100 / 10050 * 100)
    assert total_value(cache) == pytest.approx(10050.0)


async def test_price_falls_back_to_avg_cost(market):
    cache, _, tracker = market
    cache.update("AAPL", 100.0)
    await execute_trade(tracker, cache, "AAPL", "buy", 1)
    cache.remove("AAPL")
    pos = compute_portfolio(cache)["positions"][0]
    assert pos["current_price"] == 100.0
    assert pos["unrealized_pnl"] == 0.0


async def test_weighted_avg_cost_and_sell_keeps_it(market):
    cache, _, tracker = market
    cache.update("AAPL", 100.0)
    await execute_trade(tracker, cache, "AAPL", "buy", 1)
    cache.update("AAPL", 200.0)
    await execute_trade(tracker, cache, "AAPL", "buy", 1)
    assert db.get_positions()[0].avg_cost == pytest.approx(150.0)
    cache.update("AAPL", 50.0)  # selling at a loss
    r = await execute_trade(tracker, cache, "AAPL", "sell", 1)
    assert r["trade"]["price"] == 50.0
    assert db.get_positions()[0].avg_cost == pytest.approx(150.0)
    assert db.get_cash() == pytest.approx(10000 - 300 + 50)


async def test_trade_records_snapshot(market):
    cache, _, tracker = market
    before = len(db.get_snapshots())
    await execute_trade(tracker, cache, "AAPL", "buy", 1)
    assert len(db.get_snapshots()) == before + 1


async def test_failed_trade_records_nothing(market):
    cache, _, tracker = market
    before = len(db.get_snapshots())
    with pytest.raises(TradeError):
        await execute_trade(tracker, cache, "AAPL", "sell", 1)
    assert len(db.get_snapshots()) == before


@pytest.mark.parametrize("side,qty", [("hold", 1), ("buy", 0), ("buy", -2), ("buy", "x")])
async def test_bad_side_or_quantity(market, side, qty):
    cache, _, tracker = market
    with pytest.raises(TradeError):
        await execute_trade(tracker, cache, "AAPL", side, qty)


async def test_invalid_ticker(market):
    cache, _, tracker = market
    with pytest.raises(InvalidTickerError):
        await execute_trade(tracker, cache, "12", "buy", 1)


async def test_untracked_trade_lifecycle(market):
    cache, source, tracker = market
    await execute_trade(tracker, cache, "pypl", "buy", 1)
    assert "PYPL" in source.get_tickers()
    await execute_trade(tracker, cache, "PYPL", "sell", 1)
    assert "PYPL" not in source.get_tickers()


async def test_watchlist_service(market):
    _, source, tracker = market
    assert await add_ticker(tracker, " pypl ") == ("PYPL", True)
    assert await add_ticker(tracker, "PYPL") == ("PYPL", False)
    assert "PYPL" in source.get_tickers()
    assert await remove_ticker(tracker, "pypl") == "PYPL"
    assert "PYPL" not in source.get_tickers()
    with pytest.raises(NotFoundError):
        await remove_ticker(tracker, "PYPL")


async def test_remove_held_watchlist_ticker_keeps_tracking(market):
    cache, source, tracker = market
    await execute_trade(tracker, cache, "AAPL", "buy", 1)
    await remove_ticker(tracker, "AAPL")
    assert "AAPL" in source.get_tickers()


async def test_snapshot_task_initial_and_periodic(market):
    cache, _, _ = market
    before = len(db.get_snapshots())
    task = start_snapshot_task(cache, interval=0.05)
    try:
        assert len(db.get_snapshots()) == before + 1  # immediate
        await asyncio.sleep(0.18)
        assert len(db.get_snapshots()) >= before + 3
    finally:
        task.cancel()


async def test_snapshot_task_survives_errors(market, monkeypatch):
    cache, _, _ = market
    calls = {"n": 0}
    real = db.record_snapshot

    def flaky(v):
        calls["n"] += 1
        if calls["n"] == 2:
            raise RuntimeError("boom")
        real(v)

    monkeypatch.setattr(db, "record_snapshot", flaky)
    task = start_snapshot_task(cache, interval=0.03)
    try:
        await asyncio.sleep(0.15)
        assert calls["n"] >= 4
        assert not task.done()
    finally:
        task.cancel()
