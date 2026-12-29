"use client";

import { useEffect, useRef } from "react";
import type { IChartApi, ISeriesApi, UTCTimestamp } from "lightweight-charts";
import { chartOptions } from "@/lib/chartTheme";
import { formatSignedCurrency, signOf } from "@/lib/format";
import { snapshotSeries } from "@/lib/history";
import type { Snapshot } from "@/lib/types";

const TONE = { up: "text-up", down: "text-down", flat: "text-muted" } as const;

export default function PnlChart({ snapshots }: { snapshots: Snapshot[] }) {
  const containerRef = useRef<HTMLDivElement>(null);
  const chartRef = useRef<IChartApi | null>(null);
  const seriesRef = useRef<ISeriesApi<"Baseline"> | null>(null);
  const latest = useRef(snapshots);

  useEffect(() => {
    latest.current = snapshots;
  });

  const render = () => {
    const series = seriesRef.current;
    if (!series) return;
    const data = snapshotSeries(latest.current);
    const base = data[0]?.value ?? 0;
    series.applyOptions({ baseValue: { type: "price", price: base } });
    series.setData(data.map((p) => ({ time: p.time as UTCTimestamp, value: p.value })));
    chartRef.current?.timeScale().fitContent();
  };
  const renderRef = useRef(render);
  useEffect(() => {
    renderRef.current = render;
  });

  useEffect(() => {
    let disposed = false;
    import("lightweight-charts").then(({ createChart, BaselineSeries }) => {
      if (disposed || !containerRef.current) return;
      const chart = createChart(containerRef.current, {
        ...chartOptions,
        timeScale: { ...chartOptions.timeScale, secondsVisible: false },
      });
      seriesRef.current = chart.addSeries(BaselineSeries, {
        lineWidth: 2,
        topLineColor: "#22c55e",
        topFillColor1: "rgba(34, 197, 94, 0.28)",
        topFillColor2: "rgba(34, 197, 94, 0.02)",
        bottomLineColor: "#ef4444",
        bottomFillColor1: "rgba(239, 68, 68, 0.02)",
        bottomFillColor2: "rgba(239, 68, 68, 0.28)",
        priceFormat: { type: "price", precision: 2, minMove: 0.01 },
      });
      chartRef.current = chart;
      renderRef.current();
    });
    return () => {
      disposed = true;
      chartRef.current?.remove();
      chartRef.current = null;
      seriesRef.current = null;
    };
  }, []);

  useEffect(() => {
    renderRef.current();
  }, [snapshots]);

  const first = snapshots[0]?.total_value;
  const last = snapshots[snapshots.length - 1]?.total_value;
  const delta = first !== undefined && last !== undefined ? last - first : undefined;
  return (
    <section className="panel h-full">
      <div className="panel-title">
        <span>Portfolio Value</span>
        <span className={`tabular text-[10.5px] tracking-normal ${TONE[signOf(delta)]}`}>
          {delta === undefined ? "" : formatSignedCurrency(delta)}
        </span>
      </div>
      <div
        ref={containerRef}
        data-testid="pnl-chart"
        data-points={snapshots.length}
        className="relative min-h-0 flex-1 px-1 pb-1"
      />
    </section>
  );
}
