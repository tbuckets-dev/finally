"""Fixtures: a fresh DB, a deterministic price source, and a tracker wired to the real db."""

from __future__ import annotations

import pytest

from app import db
from app.market import PriceCache, TickerTracker

PRICES = {
    "AAPL": 100.0, "GOOGL": 150.0, "MSFT": 400.0, "AMZN": 180.0, "TSLA": 250.0,
    "NVDA": 120.0, "META": 500.0, "JPM": 200.0, "V": 280.0, "NFLX": 600.0,
    "PYPL": 70.0,
}


class FakeSource:
    """Duck-typed MarketDataSource with fixed prices; unknown tickers are invalid."""

    def __init__(self, cache: PriceCache, prices: dict[str, float]):
        self.cache = cache
        self.prices = dict(prices)
        self.tickers: list[str] = []

    async def start(self, tickers):
        for t in tickers:
            await self.add_ticker(t)

    async def stop(self):
        pass

    async def add_ticker(self, ticker):
        if ticker not in self.tickers:
            self.tickers.append(ticker)
            if ticker in self.prices:
                self.cache.update(ticker, self.prices[ticker])

    async def remove_ticker(self, ticker):
        if ticker in self.tickers:
            self.tickers.remove(ticker)
            self.cache.remove(ticker)

    def get_tickers(self):
        return list(self.tickers)

    async def validate_ticker(self, ticker):
        return ticker in self.prices


@pytest.fixture(autouse=True)
def fresh_db(tmp_path, monkeypatch):
    monkeypatch.delenv("LLM_MOCK", raising=False)
    db.init_db(tmp_path / "test.db")
    yield


@pytest.fixture
def cache():
    return PriceCache()


@pytest.fixture
async def source(cache):
    src = FakeSource(cache, PRICES)
    await src.start(db.watchlist_tickers())
    return src


@pytest.fixture
def tracker(source, cache):
    return TickerTracker(source, cache, db.is_ticker_needed)
