"""Portfolio valuation from DB holdings and live cached prices (PLAN.md §8)."""

from __future__ import annotations

from app import db
from app.market import PriceCache


def _price(cache: PriceCache, ticker: str, avg_cost: float) -> float:
    price = cache.get_price(ticker)
    return avg_cost if price is None else price


def compute_portfolio(cache: PriceCache) -> dict:
    """The exact GET /api/portfolio response body."""
    cash = db.get_cash()
    rows = []
    positions_value = 0.0
    cost_basis = 0.0
    for p in db.get_positions():
        current = _price(cache, p.ticker, p.avg_cost)
        market_value = p.quantity * current
        cost = p.quantity * p.avg_cost
        positions_value += market_value
        cost_basis += cost
        rows.append(
            {
                "ticker": p.ticker,
                "quantity": p.quantity,
                "avg_cost": p.avg_cost,
                "current_price": current,
                "market_value": market_value,
                "unrealized_pnl": market_value - cost,
                "unrealized_pnl_percent": (
                    (current - p.avg_cost) / p.avg_cost * 100 if p.avg_cost else 0.0
                ),
            }
        )
    total = cash + positions_value
    for row in rows:
        row["weight_percent"] = row["market_value"] / total * 100 if total else 0.0
    unrealized = positions_value - cost_basis
    return {
        "cash_balance": cash,
        "total_value": total,
        "positions_value": positions_value,
        "unrealized_pnl": unrealized,
        "unrealized_pnl_percent": unrealized / cost_basis * 100 if cost_basis else 0.0,
        "positions": rows,
    }


def total_value(cache: PriceCache) -> float:
    """Cash plus the market value of all positions (avg_cost when no price is cached)."""
    return db.get_cash() + sum(
        p.quantity * _price(cache, p.ticker, p.avg_cost) for p in db.get_positions()
    )
