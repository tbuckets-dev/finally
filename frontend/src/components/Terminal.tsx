"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { usePriceStream } from "@/hooks/usePriceStream";
import { api } from "@/lib/api";
import { computeLivePortfolio } from "@/lib/portfolio";
import type { Portfolio, Snapshot } from "@/lib/types";
import ChatPanel from "./ChatPanel";
import Header from "./Header";
import Heatmap from "./Heatmap";
import MainChart from "./MainChart";
import PnlChart from "./PnlChart";
import PositionsTable from "./PositionsTable";
import TradeBar from "./TradeBar";
import Watchlist from "./Watchlist";

export default function Terminal() {
  const { prices, history, status } = usePriceStream();
  const [watchlist, setWatchlist] = useState<string[]>([]);
  const [portfolio, setPortfolio] = useState<Portfolio | null>(null);
  const [snapshots, setSnapshots] = useState<Snapshot[]>([]);
  const [picked, setPicked] = useState<string | null>(null);
  const [tradeTicker, setTradeTicker] = useState<string | null>(null); // null = follow the selection
  const [chatOpen, setChatOpen] = useState(true);

  const refreshPortfolio = useCallback(async () => {
    const [p, h] = await Promise.allSettled([api.portfolio(), api.history()]);
    if (p.status === "fulfilled") setPortfolio(p.value);
    if (h.status === "fulfilled") setSnapshots(h.value.snapshots ?? []);
  }, []);

  const refreshWatchlist = useCallback(async () => {
    try {
      const w = await api.watchlist();
      setWatchlist(w.tickers ?? []);
    } catch {
      /* keep the last known list */
    }
  }, []);

  const refreshAll = useCallback(() => {
    void refreshPortfolio();
    void refreshWatchlist();
  }, [refreshPortfolio, refreshWatchlist]);

  // Initial load.
  useEffect(() => {
    Promise.allSettled([api.portfolio(), api.history(), api.watchlist()]).then(([p, h, w]) => {
      if (p.status === "fulfilled") setPortfolio(p.value);
      if (h.status === "fulfilled") setSnapshots(h.value.snapshots ?? []);
      if (w.status === "fulfilled") setWatchlist(w.value.tickers ?? []);
    });
  }, []);

  // The selected ticker defaults to the first watchlist entry, and falls back
  // to it if the picked ticker is no longer tracked anywhere.
  const held = portfolio?.positions.map((p) => p.ticker) ?? [];
  const selected =
    picked && (watchlist.includes(picked) || held.includes(picked) || prices[picked]) ? picked : (watchlist[0] ?? null);

  const select = useCallback((t: string) => {
    setPicked(t);
    setTradeTicker(t);
  }, []);

  const live = useMemo(() => computeLivePortfolio(portfolio, prices), [portfolio, prices]);

  return (
    <div className="flex min-h-screen flex-col lg:h-screen">
      <Header live={live} status={status} chatOpen={chatOpen} onToggleChat={() => setChatOpen((o) => !o)} />

      <div className="flex min-h-0 flex-1 flex-col gap-2 p-2 lg:flex-row">
        <main className="grid min-h-0 min-w-0 flex-1 grid-cols-1 gap-2 md:grid-cols-[300px_minmax(0,1fr)] lg:grid-cols-[320px_minmax(0,1fr)]">
          <div className="h-[420px] min-h-0 md:h-auto">
            <Watchlist
              tickers={watchlist}
              prices={prices}
              history={history}
              selected={selected}
              onSelect={select}
              onChanged={refreshWatchlist}
            />
          </div>

          <div className="grid min-h-0 min-w-0 grid-cols-1 gap-2 md:grid-rows-[minmax(260px,1.35fr)_auto_minmax(200px,1fr)_minmax(160px,0.85fr)]">
            <div className="h-[320px] min-h-0 md:h-auto">
              <MainChart ticker={selected} points={selected ? history[selected] : undefined} update={selected ? prices[selected] : undefined} />
            </div>
            <TradeBar
              ticker={tradeTicker ?? selected ?? ""}
              onTickerChange={setTradeTicker}
              lastPrice={prices[(tradeTicker ?? selected ?? "").trim().toUpperCase()]?.price}
              cash={live?.cash_balance}
              onTraded={refreshPortfolio}
            />
            <div className="grid min-h-0 grid-cols-1 gap-2 md:grid-cols-2">
              <div className="h-[260px] min-h-0 md:h-auto">
                <Heatmap positions={live?.positions ?? []} onSelect={select} />
              </div>
              <div className="h-[260px] min-h-0 md:h-auto">
                <PnlChart snapshots={snapshots} />
              </div>
            </div>
            <div className="h-[240px] min-h-0 md:h-auto">
              <PositionsTable positions={live?.positions ?? []} selected={selected} onSelect={select} />
            </div>
          </div>
        </main>

        <div className={`min-h-0 ${chatOpen ? "h-[520px] lg:h-auto" : ""}`}>
          <ChatPanel open={chatOpen} onToggle={() => setChatOpen((o) => !o)} onActions={refreshAll} />
        </div>
      </div>
    </div>
  );
}
