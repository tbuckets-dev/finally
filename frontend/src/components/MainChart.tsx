"use client";

import { useEffect, useRef } from "react";
import type { IChartApi, ISeriesApi, UTCTimestamp } from "lightweight-charts";
import { chartOptions } from "@/lib/chartTheme";
import { formatPercent, formatPrice, formatSignedCurrency, signOf } from "@/lib/format";
import { toSecondSeries } from "@/lib/history";
import type { PricePoint, PriceUpdate } from "@/lib/types";

const TONE = { up: "text-up", down: "text-down", flat: "text-muted" } as const;

export default function MainChart({
  ticker,
  points,
  update,
}: {
  ticker: string | null;
  points: PricePoint[] | undefined;
  update: PriceUpdate | undefined;
}) {
  const containerRef = useRef<HTMLDivElement>(null);
  const chartRef = useRef<IChartApi | null>(null);
  const seriesRef = useRef<ISeriesApi<"Area"> | null>(null);
  const shownTicker = useRef<string | null>(null);
  const latest = useRef({ ticker, points });

  useEffect(() => {
    latest.current = { ticker, points };
  });

  // Push data into the chart: a full setData when the ticker changes, an
  // incremental update for new ticks.
  const sync = () => {
    const series = seriesRef.current;
    if (!series) return;
    const { ticker: t, points: pts } = latest.current;
    const data = toSecondSeries(pts ?? []).map((p) => ({ time: p.time as UTCTimestamp, value: p.value }));
    if (t !== shownTicker.current) {
      shownTicker.current = t;
      series.setData(data);
      chartRef.current?.timeScale().fitContent();
      return;
    }
    const last = data[data.length - 1];
    if (last) series.update(last);
  };
  const syncRef = useRef(sync);
  useEffect(() => {
    syncRef.current = sync;
  });

  useEffect(() => {
    let disposed = false;
    import("lightweight-charts").then(({ createChart, AreaSeries }) => {
      if (disposed || !containerRef.current) return;
      const chart = createChart(containerRef.current, chartOptions);
      seriesRef.current = chart.addSeries(AreaSeries, {
        lineColor: "#209dd7",
        lineWidth: 2,
        topColor: "rgba(32, 157, 215, 0.32)",
        bottomColor: "rgba(32, 157, 215, 0.02)",
        priceLineColor: "#ecad0a",
        priceLineStyle: 2,
        crosshairMarkerBackgroundColor: "#ecad0a",
      });
      chartRef.current = chart;
      shownTicker.current = null;
      syncRef.current();
    });
    return () => {
      disposed = true;
      chartRef.current?.remove();
      chartRef.current = null;
      seriesRef.current = null;
    };
  }, []);

  useEffect(() => {
    syncRef.current();
  }, [ticker, points]);

  const sessionChg = update?.session_change_percent;
  const sessionAbs = update ? update.price - update.session_open : undefined;
  return (
    <section className="panel h-full">
      <div className="panel-title">
        <span>Price Chart</span>
        <span className="text-[10px] normal-case tracking-normal text-dim">since page load · live</span>
      </div>
      <div className="flex flex-wrap items-baseline gap-x-4 gap-y-1 px-3 pt-2">
        <span className="tabular text-[20px] font-bold text-accent">{ticker ?? "—"}</span>
        <span className="tabular text-[20px] font-semibold text-fg">{update ? formatPrice(update.price) : "—"}</span>
        <span className={`tabular text-[13px] ${TONE[signOf(sessionChg)]}`}>
          {update ? `${formatSignedCurrency(sessionAbs)} (${formatPercent(sessionChg)})` : ""}
        </span>
        {update && (
          <span className="tabular ml-auto flex gap-4 text-[11px] text-muted">
            <span>
              OPEN <span className="text-fg">{formatPrice(update.session_open)}</span>
            </span>
            <span>
              TICK <span className={TONE[signOf(update.change)]}>{formatPercent(update.change_percent, 3)}</span>
            </span>
          </span>
        )}
      </div>
      <div
        ref={containerRef}
        data-testid="main-chart"
        data-ticker={ticker ?? ""}
        className="relative min-h-0 flex-1 px-1 pb-1"
      />
    </section>
  );
}
