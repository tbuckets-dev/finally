"""Tracked-ticker policy: the source tracks watchlist ∪ open positions (PLAN.md §6).

Sits above the MarketDataSource so the source itself stays policy-free.
The DB is reached through one callable so this module doesn't import app.db.
"""

from __future__ import annotations

import logging
from collections.abc import Callable

from .cache import PriceCache
from .interface import MarketDataSource, MarketDataUnavailableError

logger = logging.getLogger(__name__)


class UnknownTickerError(Exception):
    """The data source has no such ticker (HTTP 400)."""


class PriceUnavailableError(Exception):
    """No price yet, or the source can't be reached right now (HTTP 400)."""


class TickerTracker:
    def __init__(
        self,
        source: MarketDataSource,
        cache: PriceCache,
        is_needed: Callable[[str], bool],  # True if on the watchlist or held
    ) -> None:
        self._source = source
        self._cache = cache
        self._is_needed = is_needed

    def is_tracked(self, ticker: str) -> bool:
        return ticker in self._source.get_tickers()

    async def check_exists(self, ticker: str) -> None:
        """Raise UnknownTickerError / PriceUnavailableError unless the ticker is usable.

        Already-tracked tickers are known good and cost nothing.
        """
        if self.is_tracked(ticker):
            return
        try:
            ok = await self._source.validate_ticker(ticker)
        except MarketDataUnavailableError as e:
            raise PriceUnavailableError(
                f"Could not verify {ticker} right now, try again in a moment"
            ) from e
        if not ok:
            raise UnknownTickerError(f"Unknown ticker: {ticker}")

    async def track(self, ticker: str) -> None:
        await self._source.add_ticker(ticker)

    async def release(self, ticker: str) -> None:
        """Untrack unless still on the watchlist or held. Call after the DB change is committed."""
        if self.is_tracked(ticker) and not self._is_needed(ticker):
            await self._source.remove_ticker(ticker)
            logger.info("Untracked %s (not on watchlist, no position)", ticker)

    async def price_for_trade(self, ticker: str) -> float:
        """Fill price for a market order; adds tracking for an untracked ticker.

        The caller must call release(ticker) after the trade, whatever the outcome.
        """
        await self.check_exists(ticker)
        await self.track(ticker)  # no-op if tracked
        price = self._cache.get_price(ticker)
        if price is None:
            await self.release(ticker)  # don't leak a ticker we just added
            raise PriceUnavailableError(f"Price not yet available for {ticker}, try again in a moment")
        return price
