"""Chat orchestration, action execution, fallback, and prompt building (real db + services)."""

import asyncio
import json

import pytest

from app import db
from app.llm import client
from app.llm import service as svc
from app.llm.executor import execute_actions
from app.llm.prompt import SYSTEM_PROMPT, build_messages, build_portfolio_context
from app.llm.schema import LLMResponse


def fake_llm(monkeypatch, raw: str | Exception, captured: list | None = None):
    async def _complete(messages, timeout=client.TIMEOUT_SECONDS):
        if captured is not None:
            captured.append(messages)
        if isinstance(raw, Exception):
            raise raw
        return raw

    monkeypatch.setattr(client, "complete", _complete)


def resp(**kw) -> LLMResponse:
    return LLMResponse.model_validate({"message": "m", **kw})


class TestExecutor:
    async def test_no_actions_returns_none(self, tracker, cache):
        assert await execute_actions(tracker, cache, resp()) is None

    async def test_watchlist_before_trades(self, tracker, cache):
        # PYPL is not on the watchlist; the trade only gets a price/tracking once added,
        # and the add must happen first so the watchlist add is a "created" insert.
        r = resp(
            trades=[{"ticker": "pypl", "side": "buy", "quantity": 2}],
            watchlist_changes=[{"ticker": "pypl", "action": "add"}],
        )
        actions = await execute_actions(tracker, cache, r)
        assert actions == {
            "watchlist_changes": [
                {"ticker": "PYPL", "action": "add", "status": "ok", "error": None}
            ],
            "trades": [
                {"ticker": "PYPL", "side": "buy", "quantity": 2, "status": "ok",
                 "price": 70.0, "error": None}
            ],
        }
        assert "PYPL" in db.watchlist_tickers()
        assert db.get_cash() == pytest.approx(10000 - 140)

    async def test_watchlist_ops_order(self, tracker, cache):
        # remove then add of the same ticker, in listed order → ends on the watchlist
        r = resp(watchlist_changes=[
            {"ticker": "AAPL", "action": "remove"},
            {"ticker": "AAPL", "action": "add"},
        ])
        actions = await execute_actions(tracker, cache, r)
        assert [w["status"] for w in actions["watchlist_changes"]] == ["ok", "ok"]
        assert db.watchlist_tickers()[-1] == "AAPL"

    async def test_partial_failure_and_cash_carryover(self, tracker, cache):
        # 90 * 100 = 9000 ok; then 20 * 100 = 2000 > 1000 left → fails; then 5 * 100 ok
        r = resp(trades=[
            {"ticker": "AAPL", "side": "buy", "quantity": 90},
            {"ticker": "AAPL", "side": "buy", "quantity": 20},
            {"ticker": "BAD!", "side": "buy", "quantity": 1},
            {"ticker": "AAPL", "side": "sell", "quantity": 1000},
            {"ticker": "AAPL", "side": "buy", "quantity": 5},
        ])
        actions = await execute_actions(tracker, cache, r)
        statuses = [t["status"] for t in actions["trades"]]
        assert statuses == ["ok", "failed", "failed", "failed", "ok"]
        failed = actions["trades"][1]
        assert failed["price"] is None and "Insufficient cash" in failed["error"]
        assert actions["trades"][2]["error"]
        assert "Insufficient shares" in actions["trades"][3]["error"]
        assert actions["watchlist_changes"] == []
        assert db.get_cash() == pytest.approx(10000 - 9500)
        assert db.get_positions()[0].quantity == 95

    async def test_watchlist_failures(self, tracker, cache):
        r = resp(watchlist_changes=[
            {"ticker": "PYPL", "action": "remove"},   # not on watchlist → NotFound
            {"ticker": "ZZZZ", "action": "add"},      # unknown to source
            {"ticker": "toolong1", "action": "add"},  # invalid format
            {"ticker": "PYPL", "action": "add"},
        ])
        actions = await execute_actions(tracker, cache, r)
        w = actions["watchlist_changes"]
        assert [x["status"] for x in w] == ["failed", "failed", "failed", "ok"]
        assert all(x["error"] for x in w[:3]) and w[3]["error"] is None
        assert w[2]["ticker"] == "TOOLONG1"

    async def test_zero_quantity_fails_only_that_trade(self, tracker, cache):
        r = resp(trades=[
            {"ticker": "AAPL", "side": "buy", "quantity": 0},
            {"ticker": "AAPL", "side": "buy", "quantity": 1},
        ])
        actions = await execute_actions(tracker, cache, r)
        assert [t["status"] for t in actions["trades"]] == ["failed", "ok"]


class TestHandleChat:
    async def test_mock_buy_end_to_end(self, tracker, cache, monkeypatch):
        monkeypatch.setenv("LLM_MOCK", "true")
        out = await svc.handle_chat(tracker, cache, "buy something")
        assert out["role"] == "assistant" and out["content"] == "Buying 1 share of AAPL."
        assert set(out) == {"id", "role", "content", "actions", "created_at"}
        assert out["actions"]["trades"][0]["status"] == "ok"
        assert db.get_positions()[0].ticker == "AAPL"
        msgs = db.get_chat_messages()
        assert [m["role"] for m in msgs] == ["user", "assistant"]
        assert msgs[0]["actions"] is None and msgs[1]["actions"] == out["actions"]

    async def test_mock_plain_has_null_actions(self, tracker, cache, monkeypatch):
        monkeypatch.setenv("LLM_MOCK", "true")
        out = await svc.handle_chat(tracker, cache, "hello")
        assert out["actions"] is None

    @pytest.mark.parametrize("raw", [
        "not json at all",
        '{"message": "x", "trades": [{"ticker": "AAPL", "side": "yolo", "quantity": 1}]}',
        RuntimeError("boom"),
        TimeoutError(),
    ])
    async def test_failure_fallback_no_actions(self, tracker, cache, monkeypatch, raw):
        fake_llm(monkeypatch, raw)
        out = await svc.handle_chat(tracker, cache, "buy 1 AAPL")
        assert out["content"] == svc.FALLBACK_MESSAGE and out["actions"] is None
        assert db.get_positions() == []
        assert db.get_cash() == 10000
        assert db.get_chat_messages()[-1]["content"] == svc.FALLBACK_MESSAGE

    async def test_real_timeout_path(self, tracker, cache, monkeypatch):
        async def slow(**kwargs):
            await asyncio.sleep(5)

        import litellm
        monkeypatch.setattr(litellm, "acompletion", slow)
        with pytest.raises(TimeoutError):
            await client.complete([{"role": "user", "content": "x"}], timeout=0.05)

    async def test_llm_actions_executed(self, tracker, cache, monkeypatch):
        fake_llm(monkeypatch, json.dumps({
            "message": "Adding and buying PYPL.",
            "trades": [{"ticker": "PYPL", "side": "buy", "quantity": 5}],
            "watchlist_changes": [{"ticker": "PYPL", "action": "add"}],
        }))
        out = await svc.handle_chat(tracker, cache, "add PYPL and buy 5")
        assert out["actions"]["trades"][0]["price"] == 70.0
        assert out["actions"]["watchlist_changes"][0]["status"] == "ok"

    async def test_history_and_context_in_prompt(self, tracker, cache, monkeypatch):
        for i in range(30):
            db.add_chat_message("user" if i % 2 == 0 else "assistant", f"old {i}")
        captured: list = []
        fake_llm(monkeypatch, '{"message": "ok"}', captured)
        await svc.handle_chat(tracker, cache, "newest question")
        msgs = captured[0]
        assert msgs[0] == {"role": "system", "content": SYSTEM_PROMPT}
        assert "Cash: $10,000.00" in msgs[1]["content"]
        history = msgs[2:-1]
        assert len(history) == 20
        assert history[0]["content"] == "old 10" and history[-1]["content"] == "old 29"
        assert msgs[-1] == {"role": "user", "content": "newest question"}
        assert all(m["content"] != "newest question" for m in history)


class TestPrompt:
    async def test_context_includes_positions_and_watchlist(self, tracker, cache):
        db.apply_trade("AAPL", "buy", 10, 90.0)
        cache.update("AAPL", 99.0)
        ctx = build_portfolio_context(cache)
        assert "AAPL: qty 10" in ctx and "avg cost $90.00" in ctx
        assert "AAPL: $99.00" in ctx  # watchlist price
        assert "GOOGL: $150.00 (+0.00%)" in ctx

    async def test_action_results_appended_to_assistant_history(self, cache, source):
        history = [{"role": "assistant", "content": "Done.", "actions": {
            "watchlist_changes": [],
            "trades": [{"ticker": "AAPL", "side": "buy", "quantity": 1, "status": "failed",
                        "price": None, "error": "Insufficient cash"}],
        }}]
        msgs = build_messages(cache, history, "q")
        assert "FAILED: Insufficient cash" in msgs[2]["content"]
