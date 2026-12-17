"use client";

import { useEffect, useRef, useState } from "react";
import { formatPercent, formatSignedCurrency } from "@/lib/format";
import { heatmapColor, squarify } from "@/lib/heatmap";
import type { Position } from "@/lib/types";

const GAP = 2;

export default function Heatmap({ positions, onSelect }: { positions: Position[]; onSelect: (t: string) => void }) {
  const boxRef = useRef<HTMLDivElement>(null);
  const [size, setSize] = useState({ w: 0, h: 0 });

  useEffect(() => {
    const el = boxRef.current;
    if (!el) return;
    const ro = new ResizeObserver(([entry]) => {
      const { width, height } = entry.contentRect;
      setSize({ w: Math.floor(width), h: Math.floor(height) });
    });
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  const byTicker = new Map(positions.map((p) => [p.ticker, p]));
  const rects = squarify(
    positions.map((p) => ({ key: p.ticker, value: p.weight_percent })),
    size.w,
    size.h,
  );

  return (
    <section className="panel h-full">
      <div className="panel-title">
        <span>Holdings Heatmap</span>
        <span className="text-[10px] normal-case tracking-normal text-dim">size = weight · colour = P&amp;L ±5%</span>
      </div>
      <div className="relative min-h-0 flex-1 p-1.5">
        <div ref={boxRef} data-testid="heatmap" className="relative h-full w-full">
          {positions.length === 0 && (
            <div className="absolute inset-0 grid place-items-center text-center text-xs text-dim">
              No positions yet.
              <br />
              Buy something to populate the map.
            </div>
          )}
          {rects.map((r) => {
            const p = byTicker.get(r.key)!;
            const w = Math.max(0, r.w - GAP);
            const h = Math.max(0, r.h - GAP);
            const roomy = w > 64 && h > 40;
            return (
              <button
                type="button"
                key={r.key}
                data-testid={`heatmap-cell-${r.key}`}
                data-pnl-percent={p.unrealized_pnl_percent.toFixed(4)}
                onClick={() => onSelect(r.key)}
                title={`${r.key}  ${formatPercent(p.unrealized_pnl_percent)}  ${formatSignedCurrency(p.unrealized_pnl)}  weight ${p.weight_percent.toFixed(1)}%`}
                className="absolute flex flex-col items-start justify-between overflow-hidden rounded-[3px] p-1.5 text-left text-white transition-[filter] hover:brightness-110"
                style={{
                  left: r.x + GAP / 2,
                  top: r.y + GAP / 2,
                  width: w,
                  height: h,
                  backgroundColor: heatmapColor(p.unrealized_pnl_percent),
                }}
              >
                <span className="tabular text-[12px] font-bold leading-none drop-shadow">{r.key}</span>
                {roomy && (
                  <span className="tabular text-[11px] leading-tight opacity-95 drop-shadow">
                    {formatPercent(p.unrealized_pnl_percent)}
                    <br />
                    <span className="opacity-75">{p.weight_percent.toFixed(1)}%</span>
                  </span>
                )}
              </button>
            );
          })}
        </div>
      </div>
    </section>
  );
}
