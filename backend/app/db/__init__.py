"""FinAlly persistence layer (SQLite, synchronous). See planning/TEAM_CONTRACTS.md."""

from .connection import get_db_path, init_db
from .repository import (
    Position,
    TradeError,
    add_chat_message,
    add_to_watchlist,
    apply_trade,
    get_cash,
    get_chat_messages,
    get_positions,
    get_snapshots,
    is_ticker_needed,
    position_tickers,
    record_snapshot,
    remove_from_watchlist,
    watchlist_tickers,
)

__all__ = [
    "Position",
    "TradeError",
    "add_chat_message",
    "add_to_watchlist",
    "apply_trade",
    "get_cash",
    "get_chat_messages",
    "get_db_path",
    "get_positions",
    "get_snapshots",
    "init_db",
    "is_ticker_needed",
    "position_tickers",
    "record_snapshot",
    "remove_from_watchlist",
    "watchlist_tickers",
]
