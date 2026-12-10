"""Both sources honour the same MarketDataSource contract."""

import pytest

from app.market.cache import PriceCache
from app.market.massive_client import MassiveDataSource
from app.market.simulator import SimulatorDataSource

from .test_massive import FakeClient, snap


def _sim(cache):
    return SimulatorDataSource(cache, update_interval=60)


def _massive(cache):
    client = FakeClient(
        snapshots=[[snap("AAPL", trade=(190.0, 1)), snap("MSFT", trade=(420.0, 1))]],
        single={"TSLA": snap("TSLA", trade=(250.0, 1))},
    )
    return MassiveDataSource("k", cache, poll_interval=60, client=client)


@pytest.mark.asyncio
@pytest.mark.parametrize("factory", [_sim, _massive], ids=["simulator", "massive"])
async def test_lifecycle(factory):
    cache = PriceCache()
    src = factory(cache)
    await src.start(["AAPL", "MSFT"])
    assert set(src.get_tickers()) == {"AAPL", "MSFT"}
    assert "AAPL" in cache and "MSFT" in cache

    await src.add_ticker("TSLA")
    await src.add_ticker("TSLA")  # no-op
    assert src.get_tickers().count("TSLA") == 1
    assert cache.get_price("TSLA") is not None
    assert await src.validate_ticker("TSLA") is True

    await src.remove_ticker("MSFT")
    await src.remove_ticker("MSFT")  # no-op
    assert "MSFT" not in src.get_tickers() and "MSFT" not in cache

    await src.stop()
    await src.stop()
