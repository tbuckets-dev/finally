"use client";

import { formatCurrency, formatPercent, formatPrice, formatQuantity, formatSignedCurrency, signOf } from "@/lib/format";
import type { Position } from "@/lib/types";

const TONE = { up: "text-up", down: "text-down", flat: "text-muted" } as const;

export default function PositionsTable({
  positions,
  selected,
  onSelect,
}: {
  positions: Position[];
  selected: string | null;
  onSelect: (t: string) => void;
}) {
  const sorted = [...positions].sort((a, b) => b.market_value - a.market_value);
  return (
    <section className="panel h-full">
      <div className="panel-title">
        <span>Positions</span>
        <span className="tabular text-[10px] tracking-normal text-dim">{positions.length} open</span>
      </div>
      <div className="scroll-thin min-h-0 flex-1 overflow-auto">
        <table data-testid="positions-table" className="tabular w-full border-collapse text-[12px]">
          <thead className="sticky top-0 bg-panel text-[9.5px] uppercase tracking-[0.14em] text-dim">
            <tr>
              <Th align="left">Symbol</Th>
              <Th>Qty</Th>
              <Th>Avg Cost</Th>
              <Th>Last</Th>
              <Th>Mkt Value</Th>
              <Th>Unrl P&amp;L</Th>
              <Th>% Chg</Th>
              <Th>Weight</Th>
            </tr>
          </thead>
          <tbody>
            {sorted.map((p) => {
              const tone = TONE[signOf(p.unrealized_pnl)];
              return (
                <tr
                  key={p.ticker}
                  data-testid={`position-row-${p.ticker}`}
                  onClick={() => onSelect(p.ticker)}
                  className={`cursor-pointer border-b border-line/60 hover:bg-panel-2 ${
                    selected === p.ticker ? "bg-panel-2" : ""
                  }`}
                >
                  <td className="px-3 py-1.5 font-semibold text-fg">{p.ticker}</td>
                  <td data-testid={`position-qty-${p.ticker}`} className="px-3 py-1.5 text-right text-fg">
                    {formatQuantity(p.quantity)}
                  </td>
                  <td className="px-3 py-1.5 text-right text-muted">{formatPrice(p.avg_cost)}</td>
                  <td className="px-3 py-1.5 text-right text-fg">{formatPrice(p.current_price)}</td>
                  <td className="px-3 py-1.5 text-right text-fg">{formatCurrency(p.market_value)}</td>
                  <td className={`px-3 py-1.5 text-right ${tone}`}>{formatSignedCurrency(p.unrealized_pnl)}</td>
                  <td className={`px-3 py-1.5 text-right ${tone}`}>{formatPercent(p.unrealized_pnl_percent)}</td>
                  <td className="px-3 py-1.5 text-right text-muted">{p.weight_percent.toFixed(1)}%</td>
                </tr>
              );
            })}
          </tbody>
        </table>
        {positions.length === 0 && (
          <p className="px-3 py-5 text-center text-xs text-dim">No open positions. Use the trade bar or ask the AI.</p>
        )}
      </div>
    </section>
  );
}

function Th({ children, align = "right" }: { children: React.ReactNode; align?: "left" | "right" }) {
  return <th className={`px-3 py-1.5 font-medium ${align === "left" ? "text-left" : "text-right"}`}>{children}</th>;
}
