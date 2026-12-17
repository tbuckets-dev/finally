"""Unit tests for app.db (schema, seed, repositories, trade math)."""

import re
import sqlite3
import time

import pytest

from app import db
from app.db import TradeError
from app.db.connection import DEFAULT_DB_PATH
from app.db.schema import DEFAULT_WATCHLIST

TS_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$")


def _count(path, table):
    with sqlite3.connect(path) as conn:
        return conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]


# ---------------------------------------------------------------- init / path


class TestInit:
    def test_creates_file_and_parent_dir(self, tmp_path):
        path = tmp_path / "nested" / "dir" / "x.db"
        db.init_db(path)
        assert path.exists()
        assert db.get_db_path() == path

    def test_all_tables_exist(self, fresh_db):
        with sqlite3.connect(fresh_db) as conn:
            names = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        assert {
            "users_profile",
            "watchlist",
            "positions",
            "trades",
            "portfolio_snapshots",
            "chat_messages",
        } <= names

    def test_seed(self, fresh_db):
        assert db.get_cash() == 10000.0
        assert db.watchlist_tickers() == list(DEFAULT_WATCHLIST)
        assert db.get_positions() == []
        with sqlite3.connect(fresh_db) as conn:
            added = [r[0] for r in conn.execute("SELECT added_at FROM watchlist ORDER BY rowid")]
            user_ids = {r[0] for r in conn.execute("SELECT user_id FROM watchlist")}
        assert added == sorted(added) and len(set(added)) == len(added)
        assert user_ids == {"default"}

    def test_idempotent(self, fresh_db):
        db.init_db(fresh_db)
        db.init_db(fresh_db)
        assert _count(fresh_db, "users_profile") == 1
        assert _count(fresh_db, "watchlist") == 10

    def test_reinit_preserves_data_and_does_not_reseed(self, fresh_db):
        db.apply_trade("AAPL", "buy", 1, 100.0)
        for t in DEFAULT_WATCHLIST:
            db.remove_from_watchlist(t)
        db.init_db(fresh_db)
        assert db.watchlist_tickers() == []
        assert db.get_cash() == 9900.0

    def test_env_db_path(self, tmp_path, monkeypatch):
        path = tmp_path / "env.db"
        monkeypatch.setenv("DB_PATH", str(path))
        db.init_db()
        assert db.get_db_path() == path
        assert path.exists()

    @pytest.mark.parametrize("blank", ["", "   "])
    def test_blank_env_db_path_means_default(self, monkeypatch, blank):
        from app.db.connection import _resolve_path

        monkeypatch.setenv("DB_PATH", blank)
        assert _resolve_path(None) == DEFAULT_DB_PATH

    def test_arg_beats_env(self, tmp_path, monkeypatch):
        monkeypatch.setenv("DB_PATH", str(tmp_path / "env.db"))
        db.init_db(tmp_path / "arg.db")
        assert db.get_db_path() == tmp_path / "arg.db"

    def test_default_path_is_project_root_db(self):
        assert DEFAULT_DB_PATH.parent.name == "db"
        assert (DEFAULT_DB_PATH.parent.parent / "backend").is_dir()

    def test_unique_constraints(self, fresh_db):
        with sqlite3.connect(fresh_db) as conn, pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO watchlist (id, ticker, added_at) VALUES ('x', 'AAPL', 'now')"
            )


# ---------------------------------------------------------------- watchlist


class TestWatchlist:
    def test_add_appends_in_order(self, fresh_db):
        assert db.add_to_watchlist("PYPL") is True
        assert db.add_to_watchlist("AMD") is True
        assert db.watchlist_tickers()[-2:] == ["PYPL", "AMD"]

    def test_add_duplicate(self, fresh_db):
        assert db.add_to_watchlist("AAPL") is False
        assert db.watchlist_tickers().count("AAPL") == 1

    def test_add_normalizes(self, fresh_db):
        assert db.add_to_watchlist(" pypl ") is True
        assert "PYPL" in db.watchlist_tickers()

    def test_remove(self, fresh_db):
        assert db.remove_from_watchlist("TSLA") is True
        assert "TSLA" not in db.watchlist_tickers()
        assert db.remove_from_watchlist("TSLA") is False

    def test_remove_missing(self, fresh_db):
        assert db.remove_from_watchlist("ZZZ") is False

    def test_readd_goes_to_end(self, fresh_db):
        db.remove_from_watchlist("AAPL")
        db.add_to_watchlist("AAPL")
        assert db.watchlist_tickers()[-1] == "AAPL"


# ---------------------------------------------------------------- trades


class TestBuy:
    def test_buy_creates_position(self, fresh_db):
        res = db.apply_trade("AAPL", "buy", 10, 190.52)
        assert res["cash_balance"] == round(10000 - 1905.2, 2)
        trade = res["trade"]
        assert trade["ticker"] == "AAPL" and trade["side"] == "buy"
        assert trade["quantity"] == 10 and trade["price"] == 190.52
        assert TS_RE.match(trade["executed_at"])
        assert len(trade["id"]) == 36
        [pos] = db.get_positions()
        assert (pos.ticker, pos.quantity, pos.avg_cost) == ("AAPL", 10, 190.52)
        assert db.get_cash() == res["cash_balance"]
        assert _count(fresh_db, "trades") == 1

    def test_weighted_average(self, fresh_db):
        db.apply_trade("AAPL", "buy", 10, 100.0)
        db.apply_trade("AAPL", "buy", 30, 200.0)
        [pos] = db.get_positions()
        assert pos.quantity == 40
        assert pos.avg_cost == pytest.approx(175.0)
        assert db.get_cash() == 10000 - 1000 - 6000

    def test_insufficient_cash(self, fresh_db):
        with pytest.raises(TradeError, match=r"^Insufficient cash: need \$19,052\.00, have \$10,000\.00$"):
            db.apply_trade("AAPL", "buy", 100, 190.52)
        assert db.get_cash() == 10000.0
        assert db.get_positions() == []
        assert _count(fresh_db, "trades") == 0

    def test_buy_exact_cash(self, fresh_db):
        res = db.apply_trade("AAPL", "buy", 100, 100.0)
        assert res["cash_balance"] == 0.0

    def test_trade_error_is_value_error(self):
        assert issubclass(TradeError, ValueError)

    def test_ticker_normalized(self, fresh_db):
        res = db.apply_trade(" aapl ", "buy", 1, 10.0)
        assert res["trade"]["ticker"] == "AAPL"


class TestSell:
    def test_partial_sell_keeps_avg_cost(self, fresh_db):
        db.apply_trade("AAPL", "buy", 10, 100.0)
        res = db.apply_trade("AAPL", "sell", 4, 150.0)
        assert res["cash_balance"] == 10000 - 1000 + 600
        [pos] = db.get_positions()
        assert pos.quantity == 6 and pos.avg_cost == 100.0

    def test_sell_at_loss(self, fresh_db):
        db.apply_trade("AAPL", "buy", 10, 100.0)
        res = db.apply_trade("AAPL", "sell", 10, 80.0)
        assert res["cash_balance"] == 9800.0

    def test_sell_to_zero_deletes_row(self, fresh_db):
        db.apply_trade("AAPL", "buy", 10, 100.0)
        db.apply_trade("AAPL", "sell", 10, 100.0)
        assert db.get_positions() == []
        assert db.position_tickers() == set()
        assert _count(fresh_db, "trades") == 2

    def test_insufficient_shares(self, fresh_db):
        db.apply_trade("AAPL", "buy", 5, 100.0)
        with pytest.raises(TradeError, match=r"^Insufficient shares: want 10, have 5 AAPL$"):
            db.apply_trade("AAPL", "sell", 10, 100.0)
        assert db.get_positions()[0].quantity == 5
        assert db.get_cash() == 9500.0

    def test_sell_without_position(self, fresh_db):
        with pytest.raises(TradeError, match=r"have 0 MSFT"):
            db.apply_trade("MSFT", "sell", 1, 100.0)


class TestRounding:
    def test_quantity_rounded_to_4dp(self, fresh_db):
        res = db.apply_trade("AAPL", "buy", 1.234567, 100.0)
        assert res["trade"]["quantity"] == 1.2346
        assert db.get_positions()[0].quantity == 1.2346
        assert res["cash_balance"] == round(10000 - 123.46, 2)

    def test_cash_rounded_to_2dp(self, fresh_db):
        res = db.apply_trade("AAPL", "buy", 0.3333, 123.456)
        assert res["cash_balance"] == round(10000 - 0.3333 * 123.456, 2)
        assert db.get_cash() == res["cash_balance"]

    def test_minimum_quantity_ok(self, fresh_db):
        res = db.apply_trade("AAPL", "buy", 0.0001, 100.0)
        assert res["trade"]["quantity"] == 0.0001

    @pytest.mark.parametrize("qty", [0, 0.00004, -1])
    def test_below_minimum_rejected(self, fresh_db, qty):
        with pytest.raises(TradeError, match="at least 0.0001"):
            db.apply_trade("AAPL", "buy", qty, 100.0)

    def test_fractional_sell_to_dust_deletes_row(self, fresh_db):
        db.apply_trade("AAPL", "buy", 0.3, 100.0)
        db.apply_trade("AAPL", "buy", 0.1, 100.0)  # 0.30000000000000004-style float noise
        db.apply_trade("AAPL", "sell", 0.4, 100.0)
        assert db.get_positions() == []

    def test_fractional_insufficient_message(self, fresh_db):
        db.apply_trade("AAPL", "buy", 0.5, 100.0)
        with pytest.raises(TradeError, match=r"want 0.75, have 0.5 AAPL"):
            db.apply_trade("AAPL", "sell", 0.75, 100.0)

    def test_invalid_side(self, fresh_db):
        with pytest.raises(TradeError):
            db.apply_trade("AAPL", "hold", 1, 100.0)

    def test_invalid_price(self, fresh_db):
        with pytest.raises(TradeError):
            db.apply_trade("AAPL", "buy", 1, 0)


class TestTickerNeeded:
    def test_watchlist_ticker_needed(self, fresh_db):
        assert db.is_ticker_needed("AAPL") is True
        assert db.is_ticker_needed("PYPL") is False

    def test_position_keeps_ticker_needed(self, fresh_db):
        db.apply_trade("AAPL", "buy", 1, 100.0)
        db.remove_from_watchlist("AAPL")
        assert db.is_ticker_needed("AAPL") is True
        db.apply_trade("AAPL", "sell", 1, 100.0)
        assert db.is_ticker_needed("AAPL") is False

    def test_non_watchlist_position(self, fresh_db):
        db.apply_trade("PYPL", "buy", 1, 60.0)
        assert db.is_ticker_needed("pypl") is True
        assert db.position_tickers() == {"PYPL"}
        db.apply_trade("PYPL", "sell", 1, 60.0)
        assert db.is_ticker_needed("PYPL") is False


# ---------------------------------------------------------------- snapshots


class TestSnapshots:
    def test_empty(self, fresh_db):
        assert db.get_snapshots() == []

    def test_order_and_shape(self, fresh_db):
        for v in (10000.0, 10010.5, 9990.25):
            db.record_snapshot(v)
        snaps = db.get_snapshots()
        assert [s["total_value"] for s in snaps] == [10000.0, 10010.5, 9990.25]
        assert set(snaps[0]) == {"recorded_at", "total_value"}
        assert all(TS_RE.match(s["recorded_at"]) for s in snaps)

    def test_limit_returns_most_recent_oldest_first(self, fresh_db):
        for v in range(10):
            db.record_snapshot(float(v))
        assert [s["total_value"] for s in db.get_snapshots(limit=3)] == [7.0, 8.0, 9.0]

    def test_trade_does_not_record_snapshot(self, fresh_db):
        db.apply_trade("AAPL", "buy", 1, 100.0)
        assert db.get_snapshots() == []


# ---------------------------------------------------------------- chat


class TestChat:
    def test_round_trip_with_actions(self, fresh_db):
        actions = {
            "watchlist_changes": [{"ticker": "PYPL", "action": "add", "status": "ok", "error": None}],
            "trades": [
                {"ticker": "PYPL", "side": "buy", "quantity": 5, "status": "failed",
                 "price": None, "error": "Insufficient cash"}
            ],
        }
        user = db.add_chat_message("user", "buy pypl")
        asst = db.add_chat_message("assistant", "Done.", actions)
        assert user["actions"] is None and user["role"] == "user"
        assert set(asst) == {"id", "role", "content", "actions", "created_at"}
        assert TS_RE.match(asst["created_at"])
        msgs = db.get_chat_messages()
        assert msgs == [user, asst]
        assert msgs[1]["actions"] == actions

    def test_actions_stored_as_json_text(self, fresh_db):
        db.add_chat_message("assistant", "x", {"trades": [], "watchlist_changes": []})
        with sqlite3.connect(fresh_db) as conn:
            raw = conn.execute("SELECT actions FROM chat_messages").fetchone()[0]
        assert isinstance(raw, str) and raw.startswith("{")

    def test_limit_returns_most_recent_oldest_first(self, fresh_db):
        for i in range(8):
            db.add_chat_message("user" if i % 2 == 0 else "assistant", f"m{i}")
        msgs = db.get_chat_messages(limit=3)
        assert [m["content"] for m in msgs] == ["m5", "m6", "m7"]

    def test_default_limit_100(self, fresh_db):
        for i in range(105):
            db.add_chat_message("user", f"m{i}")
        msgs = db.get_chat_messages()
        assert len(msgs) == 100
        assert msgs[0]["content"] == "m5" and msgs[-1]["content"] == "m104"

    def test_invalid_role(self, fresh_db):
        with pytest.raises(ValueError):
            db.add_chat_message("system", "x")

    def test_timestamps_increase(self, fresh_db):
        a = db.add_chat_message("user", "a")
        time.sleep(0.002)
        b = db.add_chat_message("assistant", "b")
        assert a["created_at"] < b["created_at"]
