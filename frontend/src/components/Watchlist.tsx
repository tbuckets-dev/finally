"use client";

import { useEffect, useRef, useState, type FormEvent } from "react";
import { api } from "@/lib/api";
import { flashDirection } from "@/lib/flash";
import { formatPercent, formatPrice, signOf } from "@/lib/format";
import type { HistoryMap } from "@/lib/history";
import type { PriceMap, PriceUpdate } from "@/lib/types";
import Sparkline from "./Sparkline";

const TONE = { up: "text-up", down: "text-down", flat: "text-muted" } as const;
const FLASH_HOLD_MS = 120;

export default function Watchlist({
  tickers,
  prices,
  history,
  selected,
  onSelect,
  onChanged,
}: {
  tickers: string[];
  prices: PriceMap;
  history: HistoryMap;
  selected: string | null;
  onSelect: (ticker: string) => void;
  onChanged: () => void;
}) {
  const [input, setInput] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function add(e: FormEvent) {
    e.preventDefault();
    const ticker = input.trim().toUpperCase();
    if (!ticker) return;
    setBusy(true);
    setError(null);
    try {
      await api.addTicker(ticker);
      setInput("");
      onChanged();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function remove(ticker: string) {
    setError(null);
    try {
      await api.removeTicker(ticker);
      onChanged();
    } catch (err) {
      setError((err as Error).message);
    }
  }

  return (
    <section className="panel h-full">
      <div className="panel-title">
        <span>Watchlist</span>
        <span className="tabular text-[10px] tracking-normal text-dim">{tickers.length} symbols</span>
      </div>

      <div className="grid grid-cols-[1fr_auto_auto_auto] items-center gap-x-2 border-b border-line px-3 py-1 text-[9.5px] uppercase tracking-[0.14em] text-dim">
        <span>Symbol</span>
        <span className="w-[84px] text-center">Trend</span>
        <span className="w-[74px] text-right">Last</span>
        <span className="w-[62px] text-right">Chg %</span>
      </div>

      <ul className="scroll-thin min-h-0 flex-1 overflow-y-auto">
        {tickers.map((t) => (
          <WatchRow
            key={t}
            ticker={t}
            update={prices[t]}
            history={history}
            active={t === selected}
            onSelect={onSelect}
            onRemove={remove}
          />
        ))}
        {tickers.length === 0 && <li className="px-3 py-6 text-center text-xs text-dim">Your watchlist is empty.</li>}
      </ul>

      <form onSubmit={add} className="flex gap-1.5 border-t border-line p-2">
        <input
          data-testid="watchlist-add-input"
          className="field tabular flex-1 uppercase"
          placeholder="Add symbol, e.g. PYPL"
          value={input}
          maxLength={6}
          onChange={(e) => setInput(e.target.value)}
          aria-label="Ticker to add"
        />
        <button data-testid="watchlist-add-button" type="submit" className="btn btn-purple" disabled={busy}>
          Add
        </button>
      </form>
      {error && (
        <p data-testid="watchlist-error" role="alert" className="px-3 pb-2 text-[11px] text-down">
          {error}
        </p>
      )}
    </section>
  );
}

function WatchRow({
  ticker,
  update,
  history,
  active,
  onSelect,
  onRemove,
}: {
  ticker: string;
  update: PriceUpdate | undefined;
  history: HistoryMap;
  active: boolean;
  onSelect: (t: string) => void;
  onRemove: (t: string) => void;
}) {
  const priceRef = useRef<HTMLSpanElement>(null);
  const lastPrice = useRef<number | undefined>(undefined);
  const price = update?.price;

  // Flash by toggling a class on the DOM node: added instantly, removed after a
  // short hold so the CSS transition fades it out (~500 ms).
  useEffect(() => {
    const el = priceRef.current;
    const dir = flashDirection(lastPrice.current, price);
    lastPrice.current = price;
    if (!el || !dir) return;
    el.classList.remove("flash-up", "flash-down");
    el.classList.add(dir === "up" ? "flash-up" : "flash-down");
    const t = setTimeout(() => el.classList.remove("flash-up", "flash-down"), FLASH_HOLD_MS);
    return () => clearTimeout(t);
  }, [price]);

  const chg = update?.session_change_percent;
  return (
    <li
      data-testid={`watchlist-row-${ticker}`}
      onClick={() => onSelect(ticker)}
      onKeyDown={(e) => (e.key === "Enter" || e.key === " ") && onSelect(ticker)}
      tabIndex={0}
      aria-current={active ? "true" : undefined}
      className={`group relative grid cursor-pointer grid-cols-[1fr_auto_auto_auto] items-center gap-x-2 border-b border-line/60 px-3 py-1.5 outline-none transition-colors hover:bg-panel-2 focus-visible:bg-panel-2 ${
        active ? "bg-panel-2" : ""
      }`}
    >
      {active && <span className="absolute inset-y-0 left-0 w-[2px] bg-accent" />}
      <div className="flex min-w-0 items-center gap-1.5">
        <span className={`tabular text-[12.5px] font-semibold ${active ? "text-accent" : "text-fg"}`}>{ticker}</span>
        <button
          type="button"
          data-testid={`watchlist-remove-${ticker}`}
          aria-label={`Remove ${ticker} from watchlist`}
          title={`Remove ${ticker}`}
          onClick={(e) => {
            e.stopPropagation();
            onRemove(ticker);
          }}
          className="rounded px-1 text-[13px] leading-none text-dim opacity-0 transition-opacity hover:text-down group-hover:opacity-100 focus:opacity-100"
        >
          ×
        </button>
      </div>
      <Sparkline ticker={ticker} points={history[ticker]} />
      <span
        ref={priceRef}
        data-testid={`price-${ticker}`}
        className="flash-cell tabular w-[74px] rounded-sm px-1 text-right text-[12.5px] text-fg"
      >
        {price === undefined ? "—" : formatPrice(price)}
      </span>
      <span
        data-testid={`change-${ticker}`}
        className={`tabular w-[62px] text-right text-[11.5px] ${TONE[signOf(chg)]}`}
      >
        {chg === undefined ? "—" : formatPercent(chg)}
      </span>
    </li>
  );
}
