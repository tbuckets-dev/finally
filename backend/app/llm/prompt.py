"""Prompt construction: system prompt, portfolio context, history (PLAN.md §9)."""

from __future__ import annotations

from app import db
from app.market import PriceCache
from app.services.portfolio import compute_portfolio

HISTORY_LIMIT = 20

SYSTEM_PROMPT = """You are FinAlly, an AI trading assistant inside a simulated trading workstation.
The user trades a virtual portfolio with fake money; market orders fill instantly at the current price.

Your job:
- Analyze portfolio composition, risk concentration and P&L using the context provided.
- Suggest trades with brief, concrete reasoning.
- Execute trades when the user asks for them or agrees to a suggestion, by listing them in "trades".
- Manage the watchlist proactively via "watchlist_changes" (action "add" or "remove").
- Be concise and data-driven: cite prices, quantities, weights and P&L figures.

Rules:
- Always respond with valid JSON matching the schema: {"message": str, "trades": [...], "watchlist_changes": [...]}.
- Use empty lists when no action is needed. Only include actions the user asked for or agreed to.
- Each trade: {"ticker": "AAPL", "side": "buy" | "sell", "quantity": number > 0}.
- Watchlist changes are applied before trades, so you can add a ticker and buy it in one reply.
- Do not buy more than the available cash allows or sell more shares than are held.
- Actions are executed after your message is written, and the user sees their actual results,
  so phrase confirmations as intentions (e.g. "Placing an order for 5 AAPL").
"""


def _fmt_money(v: float) -> str:
    return f"${v:,.2f}"


def build_portfolio_context(cache: PriceCache) -> str:
    """A compact text snapshot of cash, positions, watchlist prices and total value."""
    p = compute_portfolio(cache)
    lines = [
        "Current portfolio state:",
        f"- Cash: {_fmt_money(p['cash_balance'])}",
        f"- Positions value: {_fmt_money(p['positions_value'])}",
        f"- Total value: {_fmt_money(p['total_value'])}",
        f"- Unrealized P&L: {_fmt_money(p['unrealized_pnl'])} ({p['unrealized_pnl_percent']:+.2f}%)",
        "",
        "Positions:",
    ]
    if p["positions"]:
        for pos in p["positions"]:
            lines.append(
                f"- {pos['ticker']}: qty {pos['quantity']:g}, avg cost {_fmt_money(pos['avg_cost'])}, "
                f"price {_fmt_money(pos['current_price'])}, value {_fmt_money(pos['market_value'])}, "
                f"P&L {_fmt_money(pos['unrealized_pnl'])} ({pos['unrealized_pnl_percent']:+.2f}%), "
                f"weight {pos['weight_percent']:.1f}%"
            )
    else:
        lines.append("- (none)")
    lines += ["", "Watchlist (live prices; change % since session open):"]
    tickers = db.watchlist_tickers()
    if tickers:
        for t in tickers:
            u = cache.get(t)
            if u is None:
                lines.append(f"- {t}: price not yet available")
            else:
                lines.append(f"- {t}: {_fmt_money(u.price)} ({u.session_change_percent:+.2f}%)")
    else:
        lines.append("- (empty)")
    return "\n".join(lines)


def _summarize_actions(actions: dict | None) -> str:
    """Append executed-action results to assistant history so the model knows what happened."""
    if not actions:
        return ""
    parts = []
    for w in actions.get("watchlist_changes") or []:
        r = "ok" if w.get("status") == "ok" else f"FAILED: {w.get('error')}"
        parts.append(f"watchlist {w.get('action')} {w.get('ticker')} ({r})")
    for t in actions.get("trades") or []:
        if t.get("status") == "ok":
            parts.append(f"{t.get('side')} {t.get('quantity')} {t.get('ticker')} @ {t.get('price')} (ok)")
        else:
            parts.append(f"{t.get('side')} {t.get('quantity')} {t.get('ticker')} (FAILED: {t.get('error')})")
    return "\n[Action results: " + "; ".join(parts) + "]" if parts else ""


def build_messages(
    cache: PriceCache, history: list[dict], user_message: str
) -> list[dict]:
    """System prompt + portfolio context + prior history (oldest first) + the new message."""
    messages: list[dict] = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "system", "content": build_portfolio_context(cache)},
    ]
    for m in history[-HISTORY_LIMIT:]:
        content = m["content"]
        if m["role"] == "assistant":
            content += _summarize_actions(m.get("actions"))
        messages.append({"role": m["role"], "content": content})
    messages.append({"role": "user", "content": user_message})
    return messages
