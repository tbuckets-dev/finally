"""Ticker normalisation shared by the REST API and LLM actions (PLAN.md §8)."""

from __future__ import annotations

import re

TICKER_RE = re.compile(r"^[A-Z.]{1,6}$")


class InvalidTickerError(ValueError):
    """Ticker fails the format rule. API layer maps this to HTTP 400."""


def normalize_ticker(raw: str) -> str:
    """Trim + uppercase, then enforce ^[A-Z.]{1,6}$."""
    ticker = (raw or "").strip().upper()
    if not TICKER_RE.fullmatch(ticker):
        raise InvalidTickerError(f"Invalid ticker: {raw!r}")
    return ticker
