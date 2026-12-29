"""Deterministic mock LLM responses for LLM_MOCK=true (PLAN.md §9)."""

from __future__ import annotations

import json
import os

# (keyword, response) — case-insensitive substring match, first match wins.
_RULES: list[tuple[str, dict]] = [
    (
        "buy",
        {
            "message": "Buying 1 share of AAPL.",
            "trades": [{"ticker": "AAPL", "side": "buy", "quantity": 1}],
            "watchlist_changes": [],
        },
    ),
    (
        "sell",
        {
            "message": "Selling 1 share of AAPL.",
            "trades": [{"ticker": "AAPL", "side": "sell", "quantity": 1}],
            "watchlist_changes": [],
        },
    ),
    (
        "add",
        {
            "message": "Adding PYPL to your watchlist.",
            "trades": [],
            "watchlist_changes": [{"ticker": "PYPL", "action": "add"}],
        },
    ),
    (
        "remove",
        {
            "message": "Removing PYPL from your watchlist.",
            "trades": [],
            "watchlist_changes": [{"ticker": "PYPL", "action": "remove"}],
        },
    ),
]

_DEFAULT = {"message": "This is a mock response from FinAlly.", "trades": [], "watchlist_changes": []}


def is_mock_enabled() -> bool:
    """Read at call time so tests and the environment can toggle it."""
    return os.environ.get("LLM_MOCK", "").strip().lower() == "true"


def mock_completion(user_message: str) -> str:
    """Raw JSON text, as the real LLM would return, so it goes through the same parser."""
    text = user_message.lower()
    for keyword, response in _RULES:
        if keyword in text:
            return json.dumps(response)
    return json.dumps(_DEFAULT)
