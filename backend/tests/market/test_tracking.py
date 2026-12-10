"""TickerTracker policy and ticker normalisation."""

import pytest

from app.market import (
    InvalidTickerError,
    PriceCache,
    PriceUnavailableError,
    TickerTracker,
    UnknownTickerError,
    normalize_ticker,
)
from app.market.interface import MarketDataUnavailableError
from app.market.simulator import SimulatorDataSource


@pytest.mark.parametrize("raw,ok", [(" aapl ", "AAPL"), ("BRK.B", "BRK.B")])
def test_normalize_ok(raw, ok):
    assert normalize_ticker(raw) == ok


@pytest.mark.parametrize("raw", ["", "TOOLONGX", "AB1", "A-B", None])
def test_normalize_rejects(raw):
    with pytest.raises(InvalidTickerError):
        normalize_ticker(raw)


@pytest.fixture
async def setup():
    cache = PriceCache()
    src = SimulatorDataSource(cache, update_interval=60)
    await src.start(["AAPL"])
    needed = {"AAPL"}  # stands in for watchlist ∪ positions in the DB
    tracker = TickerTracker(src, cache, is_needed=lambda t: t in needed)
    yield src, cache, tracker, needed
    await src.stop()


@pytest.mark.asyncio
async def test_trade_untracked_then_sell_to_zero(setup):
    src, cache, tracker, needed = setup
    price = await tracker.price_for_trade("PYPL")
    assert price == cache.get_price("PYPL")
    needed.add("PYPL")  # buy committed → position exists
    await tracker.release("PYPL")
    assert "PYPL" in src.get_tickers()
    needed.discard("PYPL")  # sold to zero, not on watchlist
    await tracker.release("PYPL")
    assert "PYPL" not in src.get_tickers() and "PYPL" not in cache


@pytest.mark.asyncio
async def test_failed_trade_does_not_leak(setup):
    src, _, tracker, _ = setup
    await tracker.price_for_trade("PYPL")
    await tracker.release("PYPL")  # e.g. insufficient cash: nothing committed
    assert "PYPL" not in src.get_tickers()


@pytest.mark.asyncio
async def test_watchlist_ticker_with_position_stays(setup):
    src, _, tracker, _ = setup
    await tracker.release("AAPL")
    assert "AAPL" in src.get_tickers()


class _Src(SimulatorDataSource):
    def __init__(self, cache, answer):
        super().__init__(cache)
        self.answer = answer

    async def validate_ticker(self, ticker):
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer

    async def add_ticker(self, ticker):  # Massive-like: no price yet
        pass


@pytest.mark.asyncio
async def test_unknown_and_unavailable():
    cache = PriceCache()
    with pytest.raises(UnknownTickerError):
        await TickerTracker(_Src(cache, False), cache, lambda t: False).check_exists("ZZZ")
    with pytest.raises(PriceUnavailableError):
        await TickerTracker(_Src(cache, MarketDataUnavailableError("x")), cache, lambda t: False).check_exists("ZZZ")
    with pytest.raises(PriceUnavailableError, match="Price not yet available for ZZZ"):
        await TickerTracker(_Src(cache, True), cache, lambda t: False).price_for_trade("ZZZ")


@pytest.mark.asyncio
async def test_check_exists_skips_validation_when_tracked(setup):
    src, _, tracker, _ = setup

    async def boom(_):
        raise AssertionError("validate_ticker should not be called")

    src.validate_ticker = boom
    await tracker.check_exists("AAPL")
