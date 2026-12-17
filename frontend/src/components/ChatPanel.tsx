"use client";

import { useEffect, useRef, useState, type FormEvent } from "react";
import { api } from "@/lib/api";
import { formatPrice, formatQuantity } from "@/lib/format";
import { hasActions } from "@/lib/chat";
import type { ChatMessage, TradeAction, WatchlistAction } from "@/lib/types";

const SUGGESTIONS = [
  "How is my portfolio doing?",
  "Where is my risk concentrated?",
  "Buy 5 shares of NVDA",
  "Add PYPL to my watchlist",
];

export default function ChatPanel({
  open,
  onToggle,
  onActions,
}: {
  open: boolean;
  onToggle: () => void;
  onActions: () => void;
}) {
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [input, setInput] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const listRef = useRef<HTMLDivElement>(null);
  const localId = useRef(0);

  useEffect(() => {
    api
      .chatHistory()
      .then((r) => setMessages(r.messages ?? []))
      .catch(() => {
        /* the panel still works without history */
      });
  }, []);

  useEffect(() => {
    const el = listRef.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [messages, loading, open]);

  async function send(text: string) {
    const message = text.trim();
    if (!message || loading) return;
    setError(null);
    setInput("");
    const optimistic: ChatMessage = {
      id: `local-${++localId.current}`,
      role: "user",
      content: message,
      actions: null,
      created_at: new Date().toISOString(),
    };
    setMessages((m) => [...m, optimistic]);
    setLoading(true);
    try {
      const reply = await api.sendChat(message);
      setMessages((m) => [...m, reply]);
      if (hasActions(reply.actions)) onActions();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setLoading(false);
    }
  }

  const onSubmit = (e: FormEvent) => {
    e.preventDefault();
    void send(input);
  };

  if (!open) {
    return (
      <button
        type="button"
        onClick={onToggle}
        className="panel hidden w-9 items-center justify-center gap-3 py-3 text-muted hover:text-accent lg:flex"
        aria-label="Open AI chat"
      >
        <span className="h-2 w-2 rounded-full bg-accent" />
        <span className="text-[10.5px] font-semibold uppercase tracking-[0.2em] [writing-mode:vertical-rl]">
          AI Copilot
        </span>
      </button>
    );
  }

  return (
    <aside data-testid="chat-panel" className="panel h-full w-full lg:w-[360px] lg:shrink-0">
      <div className="panel-title">
        <span>AI Copilot</span>
        <button
          type="button"
          onClick={onToggle}
          className="rounded px-1.5 text-[13px] leading-none text-dim hover:text-fg"
          aria-label="Collapse AI chat"
          title="Collapse"
        >
          »
        </button>
      </div>

      <div ref={listRef} className="scroll-thin min-h-0 flex-1 space-y-3 overflow-y-auto px-3 py-3">
        {messages.length === 0 && !loading && (
          <div className="space-y-3 pt-2">
            <p className="text-[12.5px] leading-relaxed text-muted">
              I&apos;m <span className="font-semibold text-accent">FinAlly</span>, your trading copilot. I can analyse your
              portfolio, suggest ideas, execute trades and manage your watchlist.
            </p>
            <div className="flex flex-wrap gap-1.5">
              {SUGGESTIONS.map((s) => (
                <button
                  key={s}
                  type="button"
                  onClick={() => send(s)}
                  className="rounded-full border border-line-strong px-2.5 py-1 text-[11px] text-muted hover:border-blue hover:text-fg"
                >
                  {s}
                </button>
              ))}
            </div>
          </div>
        )}

        {messages.map((m) => (
          <Message key={m.id} message={m} />
        ))}

        {loading && (
          <div data-testid="chat-loading" className="flex items-center gap-2 text-[11px] text-muted" aria-live="polite">
            <span className="typing" aria-hidden="true">
              <span />
              <span />
              <span />
            </span>
            FinAlly is thinking…
          </div>
        )}
        {error && (
          <p role="alert" className="rounded border border-down/40 bg-down/10 px-2 py-1.5 text-[11.5px] text-down">
            {error}
          </p>
        )}
      </div>

      <form onSubmit={onSubmit} className="flex gap-1.5 border-t border-line p-2">
        <input
          data-testid="chat-input"
          className="field flex-1"
          placeholder="Ask FinAlly… e.g. “buy 10 AAPL”"
          value={input}
          onChange={(e) => setInput(e.target.value)}
          aria-label="Chat message"
        />
        <button data-testid="chat-send" type="submit" className="btn btn-purple" disabled={loading || !input.trim()}>
          Send
        </button>
      </form>
    </aside>
  );
}

function Message({ message }: { message: ChatMessage }) {
  const user = message.role === "user";
  const actions = message.actions;
  return (
    <div data-testid="chat-message" data-role={message.role} className={`flex ${user ? "justify-end" : "justify-start"}`}>
      <div className={`max-w-[88%] ${user ? "items-end" : "items-start"} flex flex-col gap-1.5`}>
        {!user && <span className="text-[9.5px] font-semibold uppercase tracking-[0.16em] text-accent">FinAlly</span>}
        <div
          className={`whitespace-pre-wrap rounded-md px-2.5 py-1.5 text-[12.5px] leading-relaxed ${
            user ? "bg-blue/15 text-fg ring-1 ring-blue/30" : "bg-panel-2 text-fg ring-1 ring-line"
          }`}
        >
          {message.content}
        </div>
        {hasActions(actions) && (
          <div className="flex flex-col gap-1">
            {actions?.watchlist_changes?.map((a, i) => (
              <WatchlistChip key={`w${i}`} action={a} />
            ))}
            {actions?.trades?.map((a, i) => (
              <TradeChip key={`t${i}`} action={a} />
            ))}
          </div>
        )}
      </div>
    </div>
  );
}

function chipClass(ok: boolean) {
  return `tabular flex flex-col rounded border px-2 py-1 text-[11px] ${
    ok ? "border-up/40 bg-up/10 text-up" : "border-down/50 bg-down/10 text-down"
  }`;
}

function TradeChip({ action }: { action: TradeAction }) {
  const ok = action.status === "ok";
  return (
    <div data-testid="chat-action" data-kind="trade" data-status={action.status} className={chipClass(ok)}>
      <span>
        {ok ? "✓" : "✕"} {action.side.toUpperCase()} {formatQuantity(action.quantity)} {action.ticker}
        {ok && action.price !== null ? ` @ ${formatPrice(action.price)}` : ""}
        {!ok && " — failed"}
      </span>
      {!ok && action.error && <span className="text-[10.5px] opacity-90">{action.error}</span>}
    </div>
  );
}

function WatchlistChip({ action }: { action: WatchlistAction }) {
  const ok = action.status === "ok";
  return (
    <div data-testid="chat-action" data-kind="watchlist" data-status={action.status} className={chipClass(ok)}>
      <span>
        {ok ? "✓" : "✕"} {action.action === "add" ? "Added" : "Removed"} {action.ticker}{" "}
        {action.action === "add" ? "to" : "from"} watchlist{!ok && " — failed"}
      </span>
      {!ok && action.error && <span className="text-[10.5px] opacity-90">{action.error}</span>}
    </div>
  );
}
