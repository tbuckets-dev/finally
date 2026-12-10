"""Abstract interface for market data sources."""

from __future__ import annotations

from abc import ABC, abstractmethod


class MarketDataUnavailableError(Exception):
    """The source could not answer right now (network error, rate limit, not loaded yet).

    Distinct from "this ticker does not exist": callers turn it into a
    "try again in a moment" message instead of "unknown ticker".
    """


class MarketDataSource(ABC):
    """Contract for market data providers.

    Sources push prices into a shared PriceCache on their own schedule.
    Consumers read the cache; they never ask a source for a price.

    All methods must be called from the event loop (not from a thread pool).

    Lifecycle:
        source = create_market_data_source(cache)
        await source.start(["AAPL", "GOOGL"])
        await source.add_ticker("TSLA")
        await source.remove_ticker("GOOGL")
        await source.stop()
    """

    @abstractmethod
    async def start(self, tickers: list[str]) -> None:
        """Seed the cache (as far as possible) and start the background task. Call once."""

    @abstractmethod
    async def stop(self) -> None:
        """Cancel the background task. Idempotent. No cache writes afterwards."""

    @abstractmethod
    async def add_ticker(self, ticker: str) -> None:
        """Track a ticker. No-op if already tracked.

        Best effort: when this returns, the cache should already hold a price
        if the source can get one cheaply. Never raises for network errors.
        """

    @abstractmethod
    async def remove_ticker(self, ticker: str) -> None:
        """Stop tracking a ticker and remove it from the cache. No-op if absent."""

    @abstractmethod
    def get_tickers(self) -> list[str]:
        """Currently tracked tickers."""

    @abstractmethod
    async def validate_ticker(self, ticker: str) -> bool:
        """True if the source can provide prices for this ticker.

        Returns False for a ticker that does not exist.
        Raises MarketDataUnavailableError if the source cannot tell right now.
        """
