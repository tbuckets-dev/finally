"use client";

import { formatCurrency, formatPercent, formatSignedCurrency, signOf } from "@/lib/format";
import type { LivePortfolio } from "@/lib/portfolio";
import type { ConnectionStatus } from "@/lib/types";

const STATUS_STYLE: Record<ConnectionStatus, { color: string; label: string }> = {
  connected: { color: "#22c55e", label: "Live" },
  reconnecting: { color: "#ecad0a", label: "Reconnecting" },
  disconnected: { color: "#ef4444", label: "Disconnected" },
};

const TONE = { up: "text-up", down: "text-down", flat: "text-muted" } as const;

export default function Header({
  live,
  status,
  chatOpen,
  onToggleChat,
}: {
  live: LivePortfolio | null;
  status: ConnectionStatus;
  chatOpen: boolean;
  onToggleChat: () => void;
}) {
  const s = STATUS_STYLE[status];
  const pnlTone = TONE[signOf(live?.unrealized_pnl)];
  return (
    <header className="flex items-center gap-6 border-b border-line bg-panel/80 px-4 py-2 backdrop-blur">
      <div className="flex items-baseline gap-2">
        <span className="text-[19px] font-extrabold tracking-tight">
          Fin<span className="text-accent">Ally</span>
        </span>
        <span className="hidden text-[10px] uppercase tracking-[0.2em] text-dim md:inline">AI Trading Workstation</span>
      </div>

      <div className="ml-auto flex items-center gap-6">
        <Stat label="Portfolio Value">
          <span data-testid="header-total-value" className="tabular text-[17px] font-semibold text-fg">
            {live ? formatCurrency(live.total_value) : "—"}
          </span>
        </Stat>
        <Stat label="Unrealized P&L" className="hidden sm:flex">
          <span className={`tabular text-[13px] font-medium ${pnlTone}`}>
            {live ? `${formatSignedCurrency(live.unrealized_pnl)} (${formatPercent(live.unrealized_pnl_percent)})` : "—"}
          </span>
        </Stat>
        <Stat label="Cash">
          <span data-testid="header-cash" className="tabular text-[13px] font-medium text-fg">
            {live ? formatCurrency(live.cash_balance) : "—"}
          </span>
        </Stat>

        <div
          className="flex items-center gap-2 rounded-full border border-line px-2.5 py-1"
          title={`Price stream: ${s.label}`}
        >
          <span
            data-testid="connection-status"
            data-status={status}
            aria-label={`Connection ${status}`}
            className={`inline-block h-2 w-2 rounded-full ${status === "connected" ? "" : "dot-pulse"}`}
            style={{ backgroundColor: s.color, boxShadow: `0 0 8px ${s.color}` }}
          />
          <span className="text-[10px] font-semibold uppercase tracking-[0.14em] text-muted">{s.label}</span>
        </div>

        <button type="button" onClick={onToggleChat} className="btn btn-ghost !px-2.5" aria-pressed={chatOpen}>
          {chatOpen ? "Hide AI" : "AI Copilot"}
        </button>
      </div>
    </header>
  );
}

function Stat({ label, children, className = "" }: { label: string; children: React.ReactNode; className?: string }) {
  return (
    <div className={`flex flex-col items-end leading-tight ${className}`}>
      <span className="text-[9.5px] uppercase tracking-[0.16em] text-dim">{label}</span>
      {children}
    </div>
  );
}
