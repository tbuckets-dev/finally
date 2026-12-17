"""Structured-output schema for LLM chat responses (PLAN.md §9)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


def _lower(v: object) -> object:
    return v.strip().lower() if isinstance(v, str) else v


class TradeRequest(BaseModel):
    """A market order the LLM wants executed."""

    model_config = ConfigDict(extra="forbid")

    ticker: str = Field(description="Ticker symbol, e.g. AAPL")
    side: Literal["buy", "sell"]
    quantity: float = Field(description="Number of shares, > 0; fractional allowed")

    _normalize_side = field_validator("side", mode="before")(_lower)


class WatchlistChange(BaseModel):
    """A watchlist add or remove the LLM wants applied."""

    model_config = ConfigDict(extra="forbid")

    ticker: str = Field(description="Ticker symbol, e.g. PYPL")
    action: Literal["add", "remove"]

    _normalize_action = field_validator("action", mode="before")(_lower)


class LLMResponse(BaseModel):
    """The JSON object the LLM must return.

    `trades` and `watchlist_changes` are optional when parsing (missing or null → []).
    When sent as a strict response_format, LiteLLM marks every field required, so the
    model always emits both lists (possibly empty).
    """

    model_config = ConfigDict(extra="forbid")

    message: str = Field(description="Conversational reply shown to the user")
    trades: list[TradeRequest] = Field(default_factory=list)
    watchlist_changes: list[WatchlistChange] = Field(default_factory=list)

    @field_validator("trades", "watchlist_changes", mode="before")
    @classmethod
    def _none_to_empty(cls, v: object) -> object:
        return [] if v is None else v

    @property
    def has_actions(self) -> bool:
        return bool(self.trades or self.watchlist_changes)
