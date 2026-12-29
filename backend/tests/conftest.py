"""Pytest configuration and shared fixtures."""

from __future__ import annotations

import asyncio

import pytest


@pytest.fixture
def event_loop_policy():
    """Use the default event loop policy for all async tests."""
    return asyncio.DefaultEventLoopPolicy()


@pytest.fixture
def app_env(tmp_path, monkeypatch):
    """Isolated environment: temp DB, simulator source, mock LLM, no static dir."""
    db_file = tmp_path / "test.db"
    monkeypatch.setenv("DB_PATH", str(db_file))
    monkeypatch.setenv("MASSIVE_API_KEY", "")
    monkeypatch.setenv("LLM_MOCK", "true")
    monkeypatch.setenv("STATIC_DIR", str(tmp_path / "no-static"))
    return db_file


@pytest.fixture
def fresh_db(app_env):
    """An initialised, seeded temp database."""
    from app import db

    db.init_db(app_env)
    return app_env


@pytest.fixture
def client(app_env):
    """TestClient with the lifespan running (DB init, simulator, snapshot task)."""
    from fastapi.testclient import TestClient

    from app.main import create_app

    with TestClient(create_app()) as c:
        yield c


class StaticSource:
    """A MarketDataSource stand-in whose prices only change when a test sets them.

    Tickers get a fixed price of 100.0 when first tracked, like the simulator's seeding.
    """

    def __init__(self, cache):
        self._cache = cache
        self._tickers: list[str] = []

    async def start(self, tickers):
        for t in tickers:
            await self.add_ticker(t)

    async def stop(self):
        pass

    async def add_ticker(self, ticker):
        if ticker not in self._tickers:
            self._tickers.append(ticker)
            self._cache.update(ticker, 100.0)

    async def remove_ticker(self, ticker):
        if ticker in self._tickers:
            self._tickers.remove(ticker)
        self._cache.remove(ticker)

    def get_tickers(self):
        return list(self._tickers)

    async def validate_ticker(self, ticker):
        return True


@pytest.fixture
async def market(fresh_db):
    """(cache, source, tracker) with a static-price source started with the DB's tracked set."""
    from app import db
    from app.market import PriceCache, TickerTracker

    cache = PriceCache()
    source = StaticSource(cache)
    await source.start(sorted(set(db.watchlist_tickers()) | db.position_tickers()))
    tracker = TickerTracker(source, cache, is_needed=db.is_ticker_needed)
    try:
        yield cache, source, tracker
    finally:
        await source.stop()
