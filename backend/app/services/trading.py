"""Market-order execution, shared by POST /api/portfolio/trade and LLM chat actions."""

from __future__ import annotations

import logging

from app import db
from app.db import TradeError
from app.market import PriceCache, TickerTracker, normalize_ticker

from .portfolio import total_value

logger = logging.getLogger(__name__)

SIDES = ("buy", "sell")


async def execute_trade(
    tracker: TickerTracker,
    cache: PriceCache,
    raw_ticker: str,
    side: str,
    quantity: float,
) -> dict:
    """Fill a market order at the cached price and record a portfolio snapshot.

    Returns {"trade": {...}, "cash_balance": float} (PLAN.md §8).
    Raises InvalidTickerError, UnknownTickerError, PriceUnavailableError or TradeError.
    """
    ticker = normalize_ticker(raw_ticker)
    side = str(side).strip().lower()
    if side not in SIDES:
        raise TradeError(f"Invalid side: {side!r} (expected 'buy' or 'sell')")
    try:
        quantity = float(quantity)
    except (TypeError, ValueError):
        raise TradeError(f"Invalid quantity: {quantity!r}") from None
    if not quantity > 0:
        raise TradeError("Quantity must be greater than 0")

    try:
        price = await tracker.price_for_trade(ticker)
        # No await between reading the price and committing: the fill is atomic on the loop.
        result = db.apply_trade(ticker, side, quantity, price)
    finally:
        await tracker.release(ticker)  # untracks after sell-to-zero or a failed trade

    try:
        db.record_snapshot(total_value(cache))
    except Exception:  # the trade is committed; don't report it as failed
        logger.exception("Post-trade snapshot failed")
    return result
