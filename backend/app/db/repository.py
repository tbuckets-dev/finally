"""Repository functions: watchlist, portfolio/trades, snapshots, chat. All synchronous."""

from __future__ import annotations

import json
from dataclasses import dataclass

from .connection import connect, new_id, now_iso, transaction
from .schema import DEFAULT_USER_ID as USER

MIN_QUANTITY = 0.0001
_EPS = 1e-9


class TradeError(ValueError):
    """A trade violates a business rule (maps to HTTP 400)."""


@dataclass(frozen=True)
class Position:
    ticker: str
    quantity: float
    avg_cost: float
    updated_at: str


def _clean(ticker: str) -> str:
    return ticker.strip().upper()


def _fmt_qty(q: float) -> str:
    """4 dp with trailing zeros stripped: 10 -> '10', 0.5 -> '0.5'."""
    return f"{q:.4f}".rstrip("0").rstrip(".")


def _fmt_money(x: float) -> str:
    return f"${x:,.2f}"


# ---------------------------------------------------------------- watchlist


def watchlist_tickers() -> list[str]:
    with connect() as conn:
        rows = conn.execute(
            "SELECT ticker FROM watchlist WHERE user_id = ? ORDER BY added_at, rowid",
            (USER,),
        ).fetchall()
    return [r["ticker"] for r in rows]


def add_to_watchlist(ticker: str) -> bool:
    with transaction() as conn:
        cur = conn.execute(
            "INSERT OR IGNORE INTO watchlist (id, user_id, ticker, added_at) VALUES (?, ?, ?, ?)",
            (new_id(), USER, _clean(ticker), now_iso()),
        )
        return cur.rowcount == 1


def remove_from_watchlist(ticker: str) -> bool:
    with transaction() as conn:
        cur = conn.execute(
            "DELETE FROM watchlist WHERE user_id = ? AND ticker = ?", (USER, _clean(ticker))
        )
        return cur.rowcount > 0


# ---------------------------------------------------------------- portfolio


def get_cash() -> float:
    with connect() as conn:
        row = conn.execute(
            "SELECT cash_balance FROM users_profile WHERE id = ?", (USER,)
        ).fetchone()
    return float(row["cash_balance"]) if row else 0.0


def get_positions() -> list[Position]:
    with connect() as conn:
        rows = conn.execute(
            "SELECT ticker, quantity, avg_cost, updated_at FROM positions "
            "WHERE user_id = ? ORDER BY ticker",
            (USER,),
        ).fetchall()
    return [Position(r["ticker"], r["quantity"], r["avg_cost"], r["updated_at"]) for r in rows]


def position_tickers() -> set[str]:
    with connect() as conn:
        rows = conn.execute("SELECT ticker FROM positions WHERE user_id = ?", (USER,)).fetchall()
    return {r["ticker"] for r in rows}


def is_ticker_needed(ticker: str) -> bool:
    t = _clean(ticker)
    with connect() as conn:
        row = conn.execute(
            "SELECT EXISTS (SELECT 1 FROM watchlist WHERE user_id = ? AND ticker = ?) "
            "OR EXISTS (SELECT 1 FROM positions WHERE user_id = ? AND ticker = ?)",
            (USER, t, USER, t),
        ).fetchone()
    return bool(row[0])


def apply_trade(ticker: str, side: str, quantity: float, price: float) -> dict:
    """Execute a market order at `price` atomically. Does not record a snapshot."""
    ticker = _clean(ticker)
    side = side.strip().lower() if isinstance(side, str) else side
    if side not in ("buy", "sell"):
        raise TradeError(f"Invalid side: {side!r} (must be 'buy' or 'sell')")
    if price is None or not price > 0:
        raise TradeError(f"Invalid price for {ticker}: {price}")
    qty = round(float(quantity), 4)
    if qty < MIN_QUANTITY:
        raise TradeError(f"Quantity must be at least {MIN_QUANTITY} shares")

    now = now_iso()
    with transaction() as conn:
        row = conn.execute(
            "SELECT cash_balance FROM users_profile WHERE id = ?", (USER,)
        ).fetchone()
        if row is None:
            raise TradeError("User profile not found")
        cash = float(row["cash_balance"])
        pos = conn.execute(
            "SELECT quantity, avg_cost FROM positions WHERE user_id = ? AND ticker = ?",
            (USER, ticker),
        ).fetchone()
        held = float(pos["quantity"]) if pos else 0.0

        if side == "buy":
            cost = qty * price
            if cost > cash + _EPS:
                raise TradeError(
                    f"Insufficient cash: need {_fmt_money(cost)}, have {_fmt_money(cash)}"
                )
            new_cash = round(cash - cost, 2)
            if pos:
                new_qty = round(held + qty, 4)
                new_avg = (held * float(pos["avg_cost"]) + qty * price) / (held + qty)
                conn.execute(
                    "UPDATE positions SET quantity = ?, avg_cost = ?, updated_at = ? "
                    "WHERE user_id = ? AND ticker = ?",
                    (new_qty, new_avg, now, USER, ticker),
                )
            else:
                conn.execute(
                    "INSERT INTO positions (id, user_id, ticker, quantity, avg_cost, updated_at) "
                    "VALUES (?, ?, ?, ?, ?, ?)",
                    (new_id(), USER, ticker, qty, price, now),
                )
        else:
            if qty > held + _EPS:
                raise TradeError(
                    f"Insufficient shares: want {_fmt_qty(qty)}, have {_fmt_qty(held)} {ticker}"
                )
            new_cash = round(cash + qty * price, 2)
            remaining = round(held - qty, 4)
            if remaining < MIN_QUANTITY:
                conn.execute(
                    "DELETE FROM positions WHERE user_id = ? AND ticker = ?", (USER, ticker)
                )
            else:
                conn.execute(
                    "UPDATE positions SET quantity = ?, updated_at = ? "
                    "WHERE user_id = ? AND ticker = ?",
                    (remaining, now, USER, ticker),
                )

        conn.execute("UPDATE users_profile SET cash_balance = ? WHERE id = ?", (new_cash, USER))
        trade_id = new_id()
        conn.execute(
            "INSERT INTO trades (id, user_id, ticker, side, quantity, price, executed_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (trade_id, USER, ticker, side, qty, price, now),
        )

    return {
        "trade": {
            "id": trade_id,
            "ticker": ticker,
            "side": side,
            "quantity": qty,
            "price": price,
            "executed_at": now,
        },
        "cash_balance": new_cash,
    }


# ---------------------------------------------------------------- snapshots


def record_snapshot(total_value: float) -> None:
    with transaction() as conn:
        conn.execute(
            "INSERT INTO portfolio_snapshots (id, user_id, total_value, recorded_at) "
            "VALUES (?, ?, ?, ?)",
            (new_id(), USER, float(total_value), now_iso()),
        )


def get_snapshots(limit: int = 1000) -> list[dict]:
    with connect() as conn:
        rows = conn.execute(
            "SELECT recorded_at, total_value FROM portfolio_snapshots WHERE user_id = ? "
            "ORDER BY recorded_at DESC, rowid DESC LIMIT ?",
            (USER, max(0, int(limit))),
        ).fetchall()
    return [{"recorded_at": r["recorded_at"], "total_value": r["total_value"]} for r in reversed(rows)]


# ---------------------------------------------------------------- chat


def _chat_row(r) -> dict:
    return {
        "id": r["id"],
        "role": r["role"],
        "content": r["content"],
        "actions": json.loads(r["actions"]) if r["actions"] is not None else None,
        "created_at": r["created_at"],
    }


def add_chat_message(role: str, content: str, actions: dict | None = None) -> dict:
    if role not in ("user", "assistant"):
        raise ValueError(f"Invalid chat role: {role!r}")
    msg = {
        "id": new_id(),
        "role": role,
        "content": content,
        "actions": actions,
        "created_at": now_iso(),
    }
    with transaction() as conn:
        conn.execute(
            "INSERT INTO chat_messages (id, user_id, role, content, actions, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (
                msg["id"],
                USER,
                role,
                content,
                json.dumps(actions) if actions is not None else None,
                msg["created_at"],
            ),
        )
    return msg


def get_chat_messages(limit: int = 100) -> list[dict]:
    with connect() as conn:
        rows = conn.execute(
            "SELECT id, role, content, actions, created_at FROM chat_messages WHERE user_id = ? "
            "ORDER BY created_at DESC, rowid DESC LIMIT ?",
            (USER, max(0, int(limit))),
        ).fetchall()
    return [_chat_row(r) for r in reversed(rows)]
