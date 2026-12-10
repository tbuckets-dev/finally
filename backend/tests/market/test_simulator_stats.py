"""Statistical and robustness checks for the GBM simulator."""

import asyncio
import math

import numpy as np
import pytest

from app.market.cache import PriceCache
from app.market.simulator import GBMSimulator, SimulatorDataSource


def _log_returns(sim: GBMSimulator, steps: int) -> dict[str, np.ndarray]:
    tickers = sim.get_tickers()
    prev = {t: sim._prices[t] for t in tickers}
    out = {t: np.empty(steps) for t in tickers}
    for i in range(steps):
        sim.step()
        for t in tickers:
            cur = sim._prices[t]
            out[t][i] = math.log(cur / prev[t])
            prev[t] = cur
    return out


def test_log_return_moments_match_gbm():
    np.random.seed(1)
    dt = 1e-4  # large dt so the signal dominates float noise
    sim = GBMSimulator(["AAPL"], dt=dt, event_probability=0.0)
    r = _log_returns(sim, 20_000)["AAPL"]
    sigma, mu = 0.22, 0.05
    assert r.std() == pytest.approx(sigma * math.sqrt(dt), rel=0.05)
    # mean is tiny vs its standard error; check it's within 4 standard errors
    se = sigma * math.sqrt(dt) / math.sqrt(len(r))
    assert abs(r.mean() - (mu - sigma**2 / 2) * dt) < 4 * se


def test_sector_correlations():
    np.random.seed(2)
    sim = GBMSimulator(["AAPL", "MSFT", "JPM"], dt=1e-4, event_probability=0.0)
    r = _log_returns(sim, 10_000)
    assert np.corrcoef(r["AAPL"], r["MSFT"])[0, 1] == pytest.approx(0.6, abs=0.1)
    assert np.corrcoef(r["AAPL"], r["JPM"])[0, 1] == pytest.approx(0.3, abs=0.1)


def test_no_events_means_no_large_moves():
    np.random.seed(3)
    sim = GBMSimulator(["TSLA"], event_probability=0.0)
    r = _log_returns(sim, 5_000)["TSLA"]
    assert np.abs(r).max() < 6 * 0.50 * math.sqrt(sim._dt)


def test_every_tick_is_an_event_with_probability_one():
    sim = GBMSimulator(["AAPL"], event_probability=1.0)
    r = _log_returns(sim, 200)["AAPL"]
    assert (np.abs(np.expm1(r)) >= 0.018).all()


@pytest.mark.asyncio
async def test_validate_ticker_accepts_anything():
    assert await SimulatorDataSource(PriceCache()).validate_ticker("ZZZZ") is True


@pytest.mark.asyncio
async def test_loop_survives_step_errors():
    cache = PriceCache()
    src = SimulatorDataSource(cache, update_interval=0.01)
    await src.start(["AAPL"])
    real_step = src._sim.step
    calls = {"n": 0}

    def flaky():
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("bad tick")
        return real_step()

    src._sim.step = flaky
    v = cache.version
    await asyncio.sleep(0.1)
    await src.stop()
    assert calls["n"] > 1 and cache.version > v


@pytest.mark.asyncio
async def test_add_remove_normalise():
    cache = PriceCache()
    src = SimulatorDataSource(cache, update_interval=60)
    await src.start([])
    await src.add_ticker(" pypl ")
    assert src.get_tickers() == ["PYPL"] and "PYPL" in cache
    await src.remove_ticker("pypl")
    assert src.get_tickers() == [] and "PYPL" not in cache
    await src.stop()
