"use client";

import { useState, type FormEvent } from "react";
import { api } from "@/lib/api";
import { formatCurrency, formatPrice, formatQuantity } from "@/lib/format";
import type { Side } from "@/lib/types";

export default function TradeBar({
  ticker,
  onTickerChange,
  lastPrice,
  cash,
  onTraded,
}: {
  ticker: string;
  onTickerChange: (t: string) => void;
  lastPrice: number | undefined;
  cash: number | undefined;
  onTraded: () => void;
}) {
  const [quantity, setQuantity] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<string | null>(null);
  const [busy, setBusy] = useState<Side | null>(null);

  const qty = Number(quantity);
  const estimate = lastPrice !== undefined && qty > 0 ? qty * lastPrice : undefined;

  async function submit(side: Side) {
    setError(null);
    setResult(null);
    const t = ticker.trim().toUpperCase();
    if (!t) return setError("Enter a ticker");
    if (!(qty > 0)) return setError("Enter a quantity greater than 0");
    setBusy(side);
    try {
      const res = await api.trade(t, side, qty);
      setResult(
        `${side === "buy" ? "Bought" : "Sold"} ${formatQuantity(res.trade.quantity)} ${res.trade.ticker} @ ${formatPrice(
          res.trade.price,
        )}`,
      );
      onTraded();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(null);
    }
  }

  const onSubmit = (e: FormEvent) => {
    e.preventDefault();
    void submit("buy");
  };

  return (
    <section className="panel">
      <form onSubmit={onSubmit} className="flex flex-wrap items-center gap-2 px-3 py-2">
        <span className="text-[10.5px] font-semibold uppercase tracking-[0.14em] text-muted">Order</span>
        <input
          data-testid="trade-ticker"
          className="field tabular w-[92px] uppercase"
          placeholder="Ticker"
          value={ticker}
          maxLength={6}
          onChange={(e) => onTickerChange(e.target.value.toUpperCase())}
          aria-label="Trade ticker"
        />
        <input
          data-testid="trade-quantity"
          className="field tabular w-[96px]"
          placeholder="Qty"
          type="number"
          min="0"
          step="any"
          inputMode="decimal"
          value={quantity}
          onChange={(e) => setQuantity(e.target.value)}
          aria-label="Trade quantity"
        />
        <button
          data-testid="trade-buy"
          type="button"
          className="btn btn-buy"
          disabled={busy !== null}
          onClick={() => submit("buy")}
        >
          {busy === "buy" ? "…" : "Buy"}
        </button>
        <button
          data-testid="trade-sell"
          type="button"
          className="btn btn-sell"
          disabled={busy !== null}
          onClick={() => submit("sell")}
        >
          {busy === "sell" ? "…" : "Sell"}
        </button>
        <span className="tabular text-[11px] text-dim">
          MKT · est. <span className="text-muted">{estimate === undefined ? "—" : formatCurrency(estimate)}</span>
          {cash !== undefined && (
            <>
              {" "}
              · buying power <span className="text-muted">{formatCurrency(cash)}</span>
            </>
          )}
        </span>
        <span className="ml-auto min-w-0 text-[11.5px]">
          {error && (
            <span data-testid="trade-error" role="alert" className="text-down">
              {error}
            </span>
          )}
          {!error && result && (
            <span data-testid="trade-result" className="text-up">
              ✓ {result}
            </span>
          )}
        </span>
      </form>
    </section>
  );
}
