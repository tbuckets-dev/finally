"""Market data subsystem for FinAlly.

Public API:
    PriceUpdate, PriceCache                  - price model and shared cache
    MarketDataSource, MarketDataUnavailableError
    create_market_data_source                - simulator or Massive, from env
    create_stream_router                     - GET /api/stream/prices (SSE)
    normalize_ticker, InvalidTickerError     - PLAN.md §8 ticker rules
    TickerTracker, UnknownTickerError, PriceUnavailableError - tracked-set policy
"""

from .cache import PriceCache
from .factory import create_market_data_source
from .interface import MarketDataSource, MarketDataUnavailableError
from .models import PriceUpdate
from .stream import create_stream_router
from .tickers import InvalidTickerError, normalize_ticker
from .tracking import PriceUnavailableError, TickerTracker, UnknownTickerError

__all__ = [
    "PriceUpdate",
    "PriceCache",
    "MarketDataSource",
    "MarketDataUnavailableError",
    "create_market_data_source",
    "create_stream_router",
    "normalize_ticker",
    "InvalidTickerError",
    "TickerTracker",
    "UnknownTickerError",
    "PriceUnavailableError",
]
