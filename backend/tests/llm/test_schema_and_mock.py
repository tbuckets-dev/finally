"""Schema parsing and mock-mode rules."""

import json

import pytest
from pydantic import ValidationError

from app.llm.mock import is_mock_enabled, mock_completion
from app.llm.schema import LLMResponse
from app.llm.service import parse_response


class TestSchema:
    def test_message_only(self):
        r = parse_response('{"message": "hi"}')
        assert r.message == "hi" and r.trades == [] and r.watchlist_changes == []
        assert not r.has_actions

    def test_null_lists(self):
        r = parse_response('{"message": "hi", "trades": null, "watchlist_changes": null}')
        assert r.trades == [] and r.watchlist_changes == []

    def test_full(self):
        r = parse_response(json.dumps({
            "message": "ok",
            "trades": [{"ticker": "AAPL", "side": "buy", "quantity": 2.5}],
            "watchlist_changes": [{"ticker": "PYPL", "action": "add"}],
        }))
        assert r.trades[0].quantity == 2.5 and r.watchlist_changes[0].action == "add"
        assert r.has_actions

    def test_case_insensitive_enums(self):
        r = parse_response(json.dumps({
            "message": "ok",
            "trades": [{"ticker": "aapl", "side": "SELL", "quantity": 1}],
            "watchlist_changes": [{"ticker": "x", "action": " Remove "}],
        }))
        assert r.trades[0].side == "sell" and r.watchlist_changes[0].action == "remove"

    @pytest.mark.parametrize("raw", [
        "not json",
        "",
        '{"trades": []}',
        '{"message": "x", "trades": [{"ticker": "AAPL", "side": "hold", "quantity": 1}]}',
        '{"message": "x", "trades": [{"ticker": "AAPL", "side": "buy"}]}',
        '{"message": "x", "watchlist_changes": [{"ticker": "A", "action": "toggle"}]}',
        '{"message": "x", "extra": 1}',
        '[]',
    ])
    def test_malformed_raises(self, raw):
        with pytest.raises(ValidationError):
            parse_response(raw)

    def test_strict_response_format_requires_all_fields(self):
        from litellm.llms.base_llm.base_utils import type_to_response_format_param

        fmt = type_to_response_format_param(LLMResponse)
        schema = fmt["json_schema"]["schema"]
        assert fmt["json_schema"]["strict"] is True
        assert set(schema["required"]) == {"message", "trades", "watchlist_changes"}
        assert schema["additionalProperties"] is False


class TestMock:
    @pytest.mark.parametrize("msg, expected_msg, trades, changes", [
        ("Please BUY something", "Buying 1 share of AAPL.",
         [{"ticker": "AAPL", "side": "buy", "quantity": 1}], []),
        ("sell it", "Selling 1 share of AAPL.",
         [{"ticker": "AAPL", "side": "sell", "quantity": 1}], []),
        ("Add a ticker", "Adding PYPL to your watchlist.",
         [], [{"ticker": "PYPL", "action": "add"}]),
        ("REMOVE it", "Removing PYPL from your watchlist.",
         [], [{"ticker": "PYPL", "action": "remove"}]),
        ("hello", "This is a mock response from FinAlly.", [], []),
        # first match wins: "buy" precedes "sell"/"add"
        ("sell then buy and add", "Buying 1 share of AAPL.",
         [{"ticker": "AAPL", "side": "buy", "quantity": 1}], []),
    ])
    def test_rules(self, msg, expected_msg, trades, changes):
        r = parse_response(mock_completion(msg))
        assert r.message == expected_msg
        assert [t.model_dump() for t in r.trades] == trades
        assert [c.model_dump() for c in r.watchlist_changes] == changes

    def test_enabled_read_at_call_time(self, monkeypatch):
        monkeypatch.setenv("LLM_MOCK", "TRUE")
        assert is_mock_enabled()
        monkeypatch.setenv("LLM_MOCK", "false")
        assert not is_mock_enabled()
        monkeypatch.delenv("LLM_MOCK")
        assert not is_mock_enabled()
