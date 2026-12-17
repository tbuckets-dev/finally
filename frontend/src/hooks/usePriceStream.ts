"use client";

import { useEffect, useReducer, useState } from "react";
import { appendPrices, type HistoryMap } from "@/lib/history";
import type { ConnectionStatus, PriceMap } from "@/lib/types";

interface StreamState {
  prices: PriceMap;
  history: HistoryMap;
}

function reducer(state: StreamState, event: PriceMap): StreamState {
  return {
    prices: { ...state.prices, ...event },
    history: appendPrices(state.history, event),
  };
}

const STREAM_URL = "/api/stream/prices";
const MANUAL_RETRY_MS = 3000;

/**
 * One EventSource for the whole app. The browser reconnects by itself after
 * the server's `retry: 1000`; if the source ends up CLOSED we recreate it.
 */
export function usePriceStream() {
  const [state, dispatch] = useReducer(reducer, { prices: {}, history: {} });
  const [status, setStatus] = useState<ConnectionStatus>("reconnecting");

  useEffect(() => {
    let source: EventSource | null = null;
    let retryTimer: ReturnType<typeof setTimeout> | null = null;
    let disposed = false;

    const connect = () => {
      if (disposed) return;
      source = new EventSource(STREAM_URL);
      source.onopen = () => setStatus("connected");
      source.onmessage = (e: MessageEvent<string>) => {
        try {
          const data = JSON.parse(e.data) as PriceMap;
          if (data && typeof data === "object") dispatch(data);
        } catch {
          // ignore malformed frames
        }
      };
      source.onerror = () => {
        if (!source) return;
        if (source.readyState === EventSource.CONNECTING) {
          setStatus("reconnecting");
        } else if (source.readyState === EventSource.CLOSED) {
          setStatus("disconnected");
          source.close();
          retryTimer = setTimeout(connect, MANUAL_RETRY_MS);
        }
      };
    };

    connect();
    return () => {
      disposed = true;
      if (retryTimer) clearTimeout(retryTimer);
      source?.close();
    };
  }, []);

  return { prices: state.prices, history: state.history, status };
}
