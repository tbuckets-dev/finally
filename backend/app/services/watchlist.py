"""Watchlist changes, shared by the /api/watchlist routes and LLM chat actions."""

from __future__ import annotations

from app import db
from app.market import TickerTracker, normalize_ticker

from .errors import NotFoundError


async def add_ticker(tracker: TickerTracker, raw_ticker: str) -> tuple[str, bool]:
    """Add a ticker to the watchlist and start tracking it.

    Returns (ticker, created); created is False if it was already on the watchlist.
    Raises InvalidTickerError, UnknownTickerError or PriceUnavailableError.
    """
    ticker = normalize_ticker(raw_ticker)
    await tracker.check_exists(ticker)
    created = db.add_to_watchlist(ticker)
    await tracker.track(ticker)  # no-op if already tracked
    return ticker, created


async def remove_ticker(tracker: TickerTracker, raw_ticker: str) -> str:
    """Remove a ticker from the watchlist; tracking continues if a position is open.

    Raises InvalidTickerError, or NotFoundError if it isn't on the watchlist.
    """
    ticker = normalize_ticker(raw_ticker)
    if not db.remove_from_watchlist(ticker):
        raise NotFoundError(f"{ticker} is not on the watchlist")
    await tracker.release(ticker)
    return ticker
