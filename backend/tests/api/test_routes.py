"""API route tests: status codes and response shapes per PLAN.md §8."""

from __future__ import annotations

import pytest

DEFAULT = ["AAPL", "GOOGL", "MSFT", "AMZN", "TSLA", "NVDA", "META", "JPM", "V", "NFLX"]
POSITION_KEYS = {
    "ticker", "quantity", "avg_cost", "current_price", "market_value",
    "unrealized_pnl", "unrealized_pnl_percent", "weight_percent",
}


def tracked(client) -> set[str]:
    return set(client.app.state.source.get_tickers())


def test_health(client):
    r = client.get("/api/health")
    assert r.status_code == 200 and r.json() == {"status": "ok"}


def test_fresh_portfolio(client):
    r = client.get("/api/portfolio")
    assert r.status_code == 200
    body = r.json()
    assert set(body) == {
        "cash_balance", "total_value", "positions_value",
        "unrealized_pnl", "unrealized_pnl_percent", "positions",
    }
    assert body["cash_balance"] == 10000.0
    assert body["total_value"] == 10000.0
    assert body["positions"] == []


def test_startup_snapshot_recorded(client):
    snaps = client.get("/api/portfolio/history").json()["snapshots"]
    assert len(snaps) >= 1
    assert set(snaps[0]) == {"recorded_at", "total_value"}
    assert snaps[0]["total_value"] == 10000.0
    assert snaps[0]["recorded_at"].endswith("Z")


def test_default_watchlist_and_tracking(client):
    assert client.get("/api/watchlist").json() == {"tickers": DEFAULT}
    assert tracked(client) == set(DEFAULT)


def test_buy_then_sell_to_zero(client):
    r = client.post("/api/portfolio/trade", json={"ticker": " aapl ", "side": "buy", "quantity": 2})
    assert r.status_code == 200, r.text
    body = r.json()
    trade = body["trade"]
    assert set(trade) == {"id", "ticker", "side", "quantity", "price", "executed_at"}
    assert trade["ticker"] == "AAPL" and trade["side"] == "buy" and trade["quantity"] == 2
    assert body["cash_balance"] == pytest.approx(round(10000 - 2 * trade["price"], 2))

    p = client.get("/api/portfolio").json()
    assert [x["ticker"] for x in p["positions"]] == ["AAPL"]
    pos = p["positions"][0]
    assert set(pos) == POSITION_KEYS
    assert pos["quantity"] == 2 and pos["avg_cost"] == trade["price"]

    snaps_before = len(client.get("/api/portfolio/history").json()["snapshots"])
    r = client.post("/api/portfolio/trade", json={"ticker": "AAPL", "side": "sell", "quantity": 2})
    assert r.status_code == 200, r.text
    assert client.get("/api/portfolio").json()["positions"] == []
    # a snapshot is recorded after each trade
    assert len(client.get("/api/portfolio/history").json()["snapshots"]) == snaps_before + 1
    assert "AAPL" in tracked(client)  # still on the watchlist


@pytest.mark.parametrize(
    "body",
    [
        {"ticker": "AAPL", "side": "hold", "quantity": 1},
        {"ticker": "AAPL", "side": "buy", "quantity": 0},
        {"ticker": "AAPL", "side": "buy", "quantity": -1},
        {"ticker": "AAPL", "side": "buy"},
        {"side": "buy", "quantity": 1},
    ],
)
def test_trade_validation_422(client, body):
    r = client.post("/api/portfolio/trade", json=body)
    assert r.status_code == 422
    assert isinstance(r.json()["detail"], list)


def test_insufficient_cash_400(client):
    r = client.post("/api/portfolio/trade", json={"ticker": "AAPL", "side": "buy", "quantity": 10000})
    assert r.status_code == 400
    assert r.json()["detail"].startswith("Insufficient cash")
    assert client.get("/api/portfolio").json()["cash_balance"] == 10000.0


def test_insufficient_shares_400(client):
    r = client.post("/api/portfolio/trade", json={"ticker": "AAPL", "side": "sell", "quantity": 1})
    assert r.status_code == 400
    assert isinstance(r.json()["detail"], str)


def test_invalid_ticker_400(client):
    r = client.post("/api/portfolio/trade", json={"ticker": "AB1", "side": "buy", "quantity": 1})
    assert r.status_code == 400
    assert "Invalid ticker" in r.json()["detail"]


def test_untracked_buy_then_sell_untracks(client):
    r = client.post("/api/portfolio/trade", json={"ticker": "PYPL", "side": "buy", "quantity": 1})
    assert r.status_code == 200, r.text
    assert "PYPL" in tracked(client)
    assert "PYPL" not in client.get("/api/watchlist").json()["tickers"]
    r = client.post("/api/portfolio/trade", json={"ticker": "PYPL", "side": "sell", "quantity": 1})
    assert r.status_code == 200
    assert "PYPL" not in tracked(client)


def test_failed_trade_does_not_leak_tracking(client):
    r = client.post("/api/portfolio/trade", json={"ticker": "ZZZ", "side": "sell", "quantity": 1})
    assert r.status_code == 400
    assert "ZZZ" not in tracked(client)


def test_watchlist_add_idempotent_and_remove(client):
    r = client.post("/api/watchlist", json={"ticker": "pypl"})
    assert r.status_code == 201 and r.json() == {"ticker": "PYPL"}
    assert "PYPL" in tracked(client)
    assert client.app.state.cache.get_price("PYPL") is not None
    r = client.post("/api/watchlist", json={"ticker": "PYPL"})
    assert r.status_code == 200 and r.json() == {"ticker": "PYPL"}
    assert client.get("/api/watchlist").json()["tickers"][-1] == "PYPL"

    r = client.delete("/api/watchlist/pypl")
    assert r.status_code == 204 and r.content == b""
    assert "PYPL" not in client.get("/api/watchlist").json()["tickers"]
    assert "PYPL" not in tracked(client)


def test_watchlist_remove_missing_404(client):
    r = client.delete("/api/watchlist/PYPL")
    assert r.status_code == 404
    assert r.json() == {"detail": "PYPL is not on the watchlist"}


def test_watchlist_invalid_400_and_422(client):
    r = client.post("/api/watchlist", json={"ticker": "TOOLONGX"})
    assert r.status_code == 400 and "Invalid ticker" in r.json()["detail"]
    assert client.delete("/api/watchlist/A1").status_code == 400
    assert client.post("/api/watchlist", json={}).status_code == 422


def test_removing_held_ticker_keeps_tracking(client):
    client.post("/api/portfolio/trade", json={"ticker": "TSLA", "side": "buy", "quantity": 1})
    assert client.delete("/api/watchlist/TSLA").status_code == 204
    assert "TSLA" in tracked(client)
    pos = client.get("/api/portfolio").json()["positions"]
    assert pos[0]["ticker"] == "TSLA"
    # selling to zero now untracks it (not on the watchlist)
    client.post("/api/portfolio/trade", json={"ticker": "TSLA", "side": "sell", "quantity": 1})
    assert "TSLA" not in tracked(client)


def test_fractional_quantity(client):
    r = client.post("/api/portfolio/trade", json={"ticker": "MSFT", "side": "buy", "quantity": 0.123456})
    assert r.status_code == 200, r.text
    assert r.json()["trade"]["quantity"] == pytest.approx(0.1235)


def test_static_not_mounted_api_404(client):
    assert client.get("/api/nope").status_code == 404


def test_sse_stream_route_registered(client):
    paths = {getattr(r, "path", None) for r in client.app.routes}
    assert "/api/stream/prices" in paths
