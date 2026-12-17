"""Execute LLM-requested actions through the same services as the REST endpoints."""

from __future__ import annotations

import logging

from app.market import PriceCache, TickerTracker
from app.services import trading
from app.services import watchlist as watchlist_service

from .schema import LLMResponse

logger = logging.getLogger(__name__)


def _display_ticker(raw: str) -> str:
    return raw.strip().upper()


async def execute_actions(
    tracker: TickerTracker, cache: PriceCache, response: LLMResponse
) -> dict | None:
    """Watchlist changes first, then trades, each in order and independent.

    Returns the §8 `actions` object, or None when no actions were requested.
    """
    if not response.has_actions:
        return None

    watchlist_results: list[dict] = []
    for change in response.watchlist_changes:
        ticker = _display_ticker(change.ticker)
        try:
            if change.action == "add":
                ticker, _ = await watchlist_service.add_ticker(tracker, change.ticker)
            else:
                ticker = await watchlist_service.remove_ticker(tracker, change.ticker)
            watchlist_results.append(
                {"ticker": ticker, "action": change.action, "status": "ok", "error": None}
            )
        except Exception as e:  # each action is independent
            logger.info("Chat watchlist %s %s failed: %s", change.action, ticker, e)
            watchlist_results.append(
                {"ticker": ticker, "action": change.action, "status": "failed", "error": str(e)}
            )

    trade_results: list[dict] = []
    for req in response.trades:
        ticker = _display_ticker(req.ticker)
        try:
            result = await trading.execute_trade(
                tracker, cache, req.ticker, req.side, req.quantity
            )
            trade = result["trade"]
            trade_results.append(
                {
                    "ticker": trade["ticker"],
                    "side": trade["side"],
                    "quantity": trade["quantity"],
                    "status": "ok",
                    "price": trade["price"],
                    "error": None,
                }
            )
        except Exception as e:
            logger.info("Chat trade %s %s %s failed: %s", req.side, req.quantity, ticker, e)
            trade_results.append(
                {
                    "ticker": ticker,
                    "side": req.side,
                    "quantity": req.quantity,
                    "status": "failed",
                    "price": None,
                    "error": str(e),
                }
            )

    return {"watchlist_changes": watchlist_results, "trades": trade_results}
