# Architecture Research

**Domain:** Real-time single-page trading terminal frontend (Next.js static export served by FastAPI)
**Researched:** 2026-12-29
**Confidence:** HIGH for backend behavior and E2E requirements (read from the code and specs). LOW to MEDIUM for third-party library behavior (official doc pages via WebFetch; Context7 and `ctx7` were not available). Nothing was run or built.

## Standard Architecture

### System Overview

```
┌──────────────────────────────────────────────────────────────────────────┐
│ VIEW (React, client only)                                                │
│  Header   Watchlist   MainChart   TradeBar   Tabs[Heatmap|Positions|PnL] │
│  ChatPanel                              KeyboardShortcuts (no UI)        │
├──────────────┬───────────────────────────────────────────┬───────────────┤
│ read by      │ selectors / subscribe                     │ call actions  │
│ selectors    ▼                                           ▼               │
│ STATE (Zustand)                                                          │
│  marketStore        accountStore            uiStore        chatStore     │
│  quotes, history,   portfolio, watchlist,   selected,      messages,     │
│  stream status      snapshots               tradeDraft,    pending       │
│                                             tab, chatOpen                │
├──────▲───────────────────────▲───────────────────────────────▲───────────┤
│ I/O  │                       │                               │           │
│  priceStream              api client (fetch) <───────────────┘           │
│  (one EventSource)           │                                           │
├──────┼───────────────────────┼───────────────────────────────────────────┤
│ DOMAIN (pure TS, no React, no DOM): valuation, history, heat color,      │
│ treemap layout, flash direction, format, shortcuts, selection, series    │
└──────┼───────────────────────┼───────────────────────────────────────────┘
       │ GET /api/stream/prices│ /api/portfolio, /api/watchlist, /api/chat
┌──────┴───────────────────────┴───────────────────────────────────────────┐
│ FastAPI (existing, unchanged) also serves frontend/out at /              │
└──────────────────────────────────────────────────────────────────────────┘
```

Dependencies point downward only: components use stores and domain; stores use the API client and domain; domain imports nothing.

### Component Responsibilities

| Component | Owns | Reads | Writes / calls |
|-----------|------|-------|----------------|
| `priceStream` | The single `EventSource`, reconnect timer | Nothing | `marketStore.applyFrame`, `setStatus` |
| `marketStore` | `quotes[ticker]`, `history[ticker]` (capped), `status` | - | - |
| `accountStore` | Last `/api/portfolio`, watchlist, snapshots; refetch actions | API client | - |
| `uiStore` | `selected`, trade draft (ticker, quantity, error), active tab, chat open | - | - |
| `chatStore` | Messages, pending flag, send/load | API client | `accountStore` refetches |
| API client | Typed fetch, error normalization | - | HTTP only |
| `Header` | Total value, cash, status dot | derived total (number), cash, status | - |
| `Watchlist` | Rows, add/remove, row error | watchlist; each row its own quote and history | `uiStore.select`, API |
| `Sparkline` | SVG polyline | history of one ticker | - |
| `MainChart` | Lightweight Charts instance | `selected`; history via `subscribe` | - |
| `TradeBar` | Form and inline error | trade draft, quote of draft ticker | `accountStore.trade` |
| `TabPanel` | Three always-mounted panels | active tab | `uiStore.setTab` |
| `Heatmap`, `PositionsTable` | Live position views | portfolio + quotes of held tickers | `uiStore.select` |
| `PnlChart` | Lightweight Charts instance | snapshots, live total | - |
| `ChatPanel` | History, input, action chips | `chatStore` | `chatStore.send` |
| `KeyboardShortcuts` | One `window` keydown listener | focus target | store actions |

No component calls `fetch` or creates an `EventSource` directly. Components do not import each other across panels; they communicate only through stores (for example Positions to TradeBar goes through `uiStore.select`).

## Recommended Project Structure

```
frontend/
├── next.config.ts          # export for build, rewrite for dev
├── package.json, package-lock.json   # Dockerfile runs npm ci
├── vitest.config.ts
└── src/
    ├── app/                # layout.tsx, page.tsx, globals.css (theme tokens)
    ├── domain/             # pure functions + colocated *.test.ts
    │   ├── types.ts        # API and SSE shapes
    │   ├── valuation.ts    # positions x live prices
    │   ├── history.ts      # append, bucket, cap, pointsSince
    │   ├── series.ts       # snapshots -> chart points
    │   ├── heat.ts         # P&L color scale
    │   ├── treemap.ts      # squarified layout
    │   ├── format.ts       # money, percent, quantity
    │   ├── shortcuts.ts    # key event -> command
    │   ├── selection.ts    # default, fallback, next/previous
    │   └── stream.ts       # readyState -> status, backoff delay
    ├── data/               # api.ts, priceStream.ts
    ├── stores/             # market, account, ui, chat
    ├── hooks/              # useFlash, useLineChart, useShortcuts, useBootstrap
    └── components/         # header/ watchlist/ chart/ trade/ portfolio/ chat/
```

**Do not create `frontend/src/lib/`.** The root `.gitignore` carries a Python template with an unanchored `lib/` rule; `git check-ignore` confirms `frontend/src/lib/format.ts` is ignored. The files would work locally and be silently missing from commits. `env/`, `ENV/`, `build/`, `dist/`, `var/`, `parts/`, `target/`, `downloads/` are ignored the same way. The layout above avoids all of them. (HIGH)

## Real API Behavior (code, where it differs from or sharpens PLAN.md)

| Behavior | Consequence for the frontend |
|----------|------------------------------|
| SSE: `retry: 1000`, then a frame on every cache version change with all tracked tickers; `{}` when none | A ticker absent from a frame is untracked: drop its quote and history |
| Frames repeat unchanged tickers (Massive mode especially) | Keep the previous quote object when price and timestamp match; append no history; do not flash |
| Prices rounded to 2 dp; `timestamp` is float seconds | Bucket to integer seconds for charts |
| `session_open` carries for the current tracking period, not the process lifetime | Remove then re-add resets change % |
| REST timestamps have millisecond precision (`...SS.mmmZ`) | Several snapshots can share one second |
| `DELETE /api/watchlist/{t}` returns 204 with no body; 404 if absent | Client must not parse JSON on 204 |
| `POST /api/watchlist` returns 201, or 200 if already present | Both are success |
| Errors are `{"detail": string}`; 422 `detail` is a list; a 500 may not be JSON | One `errorMessage()` function handles all three |
| Empty chat message is rejected with 422 | Block blank sends client-side |
| `actions` is `null`, or has both `watchlist_changes` and `trades` arrays | Render watchlist first, then trades |
| Positions are ordered by ticker; `current_price` falls back to `avg_cost` | Live price overrides `current_price` when present |
| `/api/portfolio/history` returns at most the latest 1,000 | `data-points` stops growing after about 8 hours on a persistent DB |
| Dockerfile uses `node:22-slim` (PLAN says 20), runs `npm run build && test -f out/index.html` | Build must emit `out/index.html`; no other Dockerfile change needed |
| No CORS middleware | Dev must proxy; a cross-origin `NEXT_PUBLIC_API_BASE` will not work without a backend change |

## Architectural Patterns

### Pattern 1: One stream controller outside React

**What:** A module with `start()` / `stop()` that owns the only `EventSource`. `page.tsx` starts it in one effect and stops it on cleanup (safe under Strict Mode double effects).

```typescript
// data/priceStream.ts
let es: EventSource | null = null;
let timer: ReturnType<typeof setTimeout> | undefined;
let attempt = 0;

export function start() {
  const source = new EventSource('/api/stream/prices'); // exact URL, no query string
  es = source;
  source.onopen = () => { attempt = 0; market.setStatus('connected'); };
  source.onmessage = (e) => market.applyFrame(JSON.parse(e.data));
  source.onerror = () => {
    if (es !== source) return;                    // ignore replaced instances
    if (source.readyState === EventSource.CONNECTING) {
      market.setStatus('reconnecting');           // browser retries by itself
    } else {
      market.setStatus('disconnected');           // CLOSED is permanent
      timer = setTimeout(start, backoff(attempt++)); // 1s, 2s, 4s, cap 5s
    }
  };
}
export function stop() { clearTimeout(timer); es?.close(); es = null; }
```

The app's own retry is mandatory. Per the EventSource spec, a non-200 status or wrong content type closes the connection for good, and `06-sse-resilience` closes the live source and then requires a new request to the stream. Initial status is `reconnecting`, never `connected`. On reopening after a drop, refetch portfolio, watchlist and history (the backend may have restarted).

**Trade-offs:** A module singleton is less "React" than a provider, but there is exactly one stream per page.

### Pattern 2: Per-ticker subscriptions

**What:** `applyFrame` builds a new `quotes` object but reuses each unchanged entry. Each row subscribes to its own ticker, so a tick renders only what changed. The list component subscribes to the watchlist array only.

```typescript
const quote  = useMarket((s) => s.quotes[ticker]);     // one row
const points = useMarket((s) => s.history[ticker]);    // one sparkline
const total  = useTotalValue();                        // returns a number
const held   = useMarket(useShallow((s) => tickers.map((t) => s.quotes[t]?.price)));
```

**Rules:** Zustand 5 loops if a selector returns a fresh array or object each call; select primitives or existing references, or wrap in `useShallow`. Do not derive objects inside selectors; derive with `useMemo` from selected inputs.

**History:** one point per second per ticker (same second replaces the last point), older timestamps dropped, capped at 1,000 (about 16 minutes). Arrays are replaced, not mutated; 10 to 20 arrays of 1,000 at 2 Hz is cheap.

```typescript
export function appendPoint(h: Point[], p: Point, cap = 1000): Point[] {
  const last = h.at(-1);
  if (last && p.time < last.time) return h;
  const base = last && p.time === last.time ? h.slice(0, -1) : h;
  return base.length >= cap ? [...base.slice(base.length - cap + 1), p] : [...base, p];
}
```

**Flash:** compare the new price with the last price this client rendered (fall back to `direction`), and re-trigger a CSS class on a ref. Keep the `price-{T}` element mounted; do not remount it with a `key`.

### Pattern 3: Live values derived, never stored

**What:** `valuePortfolio(portfolio, quotes)` is pure and returns rows plus totals. Price is `quotes[t]?.price ?? position.current_price`. `total = cash + sum(qty * price)`; `pnl% = (price - avg) / avg * 100`; `weight% = market_value / total * 100`, matching `services/portfolio.py`. Header, positions and heatmap all call this one function, so they cannot disagree. Cash, quantity and average cost change only on a refetch.

### Pattern 4: Shared selection with explicit intent

`select(ticker)` (user click or arrow key) sets `selected` and copies it into the trade draft. `applyDefault(ticker)` (watchlist loaded, or selected ticker removed and not held) sets `selected` and fills the draft only if the user has not typed in it. Never mirror `selected` into the trade input with an effect: a late default would overwrite a typed ticker and trade the wrong symbol. The trade tests type the ticker right after `openApp`, which does not wait for the watchlist.

Selection fallback: first watchlist ticker. A held ticker that is not watched stays selectable from positions and heatmap; it is still in the stream.

### Pattern 5: Bootstrap once, commit together

On mount, run `Promise.allSettled` over portfolio, watchlist, snapshots and chat history, then write all results in one update. This makes `header-cash` appear only after chat history is present. Without it, `05-chat` has a race: it counts assistant messages and action chips right after `openApp`, and a history response arriving later changes the counts. A failure in one request must not block the others.

### Pattern 6: Imperative Lightweight Charts wrapper

**What:** React renders a sized `div`; a hook creates the chart once, `setData` on identity change, `update` on new ticks, `remove()` on cleanup. Ticks never re-render the chart component.

```typescript
useLayoutEffect(() => {
  const chart = createChart(ref.current!, { autoSize: true, ...theme });
  const series = chart.addSeries(AreaSeries, seriesOptions);
  api.current = { chart, series };
  return () => { api.current = null; chart.remove(); };
}, []);

useEffect(() => {
  if (!ticker) return;
  const s = api.current!.series;
  let data = useMarket.getState().history[ticker] ?? [];
  s.setData(data);
  api.current!.chart.timeScale().fitContent();
  return useMarket.subscribe((state) => {
    const next = state.history[ticker];
    if (!next || next === data) return;
    const from = data.at(-1)?.time;
    if (from === undefined) s.setData(next);
    else for (const p of pointsSince(next, from)) s.update(p); // time >= from: last bucket can change
    data = next;
  });
}, [ticker]);
```

**Facts:** `update()` accepts a time greater than or equal to the latest point (equal replaces); `setData` needs ascending order; `autoSize` needs `ResizeObserver` and ignores `width`/`height`. Lightweight Charts shows UTC by default, so add a local-time formatter (training knowledge, LOW; verify).

**Sizing:** the container and every flex/grid ancestor need `min-h-0 min-w-0`, otherwise the chart's canvas holds the parent open and it never shrinks.

**Attributes:** `data-testid="main-chart"` and `data-ticker` go on the React wrapper, not inside the chart.

### Pattern 7: Tabs that stay mounted and keep their size

**What:** All three panels are absolutely stacked in one box; inactive ones get `invisible` (`visibility: hidden`) and `inert`.

```tsx
<div className="relative min-h-0 flex-1">
  {TABS.map(({ id, Panel }) => (
    <div key={id} role="tabpanel" inert={tab !== id}
         className={`absolute inset-0 ${tab === id ? '' : 'invisible'}`}>
      <Panel />
    </div>
  ))}
</div>
```

**Why not the alternatives:** Unmounting breaks specs that read hidden panels (see below) and recreates the chart on every switch. `display: none` gives the chart and treemap a 0x0 box and forces resize handling. With `visibility: hidden` sizes are preserved, `textContent` and attributes stay readable, and Playwright still treats the content as not visible. Do not set `visibility: visible` on any descendant; it would override the hidden parent. Do not use `opacity-0` (Playwright counts it as visible).

### Pattern 8: Heatmap as own DOM on a pure layout

Use a pure squarified `treemap(weights, width, height)` (hand-written, or `d3-hierarchy`), a `ResizeObserver` for the box, and absolutely positioned cells. This is preferred over Recharts `Treemap` because the spec contract is precise:

- Exactly one `heatmap-cell-{T}` per position (no exit animations leaving extra nodes, no second mini map with the same prefix).
- Fill and `data-pnl-percent` come from the same number in the same render.
- **No CSS transition on the fill.** The spec reads the computed color; mid-transition values can be more than 3 per channel off.
- Glow and gradients go on an overlay or `box-shadow`. For HTML cells the fill is the cell's own `background-color`; for SVG the first `rect` in the cell group must be the fill.
- `data-pnl-percent={String(pnl)}`: no `+`, no `%`, no `NaN`.
- Clamp every cell to a non-zero size, including after gap padding, so a tiny position is still visible.
- `heatmap` renders with an empty state when there are no positions.

### Pattern 9: Keyboard commands as data

`resolveShortcut({ key, ctrlKey, metaKey, altKey, repeat }, targetKind)` is pure and returns a command or `null`; one listener dispatches it to store actions.

- Ignore events with Ctrl, Meta or Alt, and `event.isComposing`.
- While an input or textarea has focus, only Escape (blur) and that form's own Enter apply.
- No confirmation dialog exists, so avoid a single global keypress that trades. Recommended: B or S focuses quantity with the side armed, Enter submits; ignore `repeat`; block while a trade is pending.
- Up/Down move through the watchlist; a key focuses chat (opening it if collapsed); number keys switch tabs.
- Focus targets are reached through a small ref registry, not test ids.

Exact key assignments belong to the UI design step.

### Pattern 10: Chat state

`chatStore`: `messages`, `pending`, `error`. On send: append an optimistic user message with a temporary id, set `pending`, POST, append the returned assistant message (the response contains only that message), then, if `actions` is non-null, refetch portfolio, snapshots and watchlist. Disable send while pending. `chat-loading` is unmounted when idle (specs expect count 0) and is not a `chat-message`. Render action results from `actions`, one `chat-action` per entry, with `data-kind`, `data-status` and the `error` text. Do not virtualize (at most 100 history messages). The panel is open by default; when collapsed, keep it mounted.

### Pattern 11: P&L series

`toSeries(snapshots)` converts to seconds, sorts, and keeps the last value per second (a trade snapshot can collide with another). `data-points` is the raw `snapshots.length` from the API, not the deduped count, so it always grows after a trade below the 1,000 cap.

PLAN §10 specifies refetching history only after trades and chat actions, so periodic server snapshots would not appear on an idle page. Recommended: append a client-side sample of the live total every 30 seconds (plus a moving head point) without extra requests. Flag for confirmation in planning.

## Layout: 1920x1080 first, 1600x1000 verified

```
┌────────────────────────── header 56px ───────────────────────────┐
│ watchlist     │ main chart            (about 55%)     │ chat     │
│ 360-400px     │ trade bar             (auto)          │ 360-400px│
│ scrolls       │ tabs: heatmap|positions|pnl (rest)    │ collapses│
└──────────────────────────────────────────────────────────────────┘
```

- Root: `h-dvh overflow-hidden` CSS grid; only lists scroll internally.
- **Playwright runs at 1600x1000, not 1920x1080.** Everything the specs touch must fit and be clickable at that size; size side columns with `clamp()`.
- Below about 1200px, chat becomes an overlay drawer; below about 900px (tablet portrait), stack and allow page scroll. At 1600px chat stays docked.

## Dev Proxy with Static Export

Rewrites are unsupported with `output: 'export'`, and Next documents that using them in `next dev` errors. Apply each only in its phase:

```typescript
import type { NextConfig } from 'next';
import { PHASE_DEVELOPMENT_SERVER } from 'next/constants';

export default function config(phase: string): NextConfig {
  if (phase !== PHASE_DEVELOPMENT_SERVER) return { output: 'export' };
  return {
    compress: false, // avoid gzip buffering SSE through the proxy
    async rewrites() {
      return [{ source: '/api/:path*', destination: 'http://localhost:8000/api/:path*' }];
    },
  };
}
```

**Unverified (LOW):** that SSE streams promptly through the dev rewrite; community reports mention buffering. Check it in the first phase. If it fails, develop against the backend serving `frontend/out` (`STATIC_DIR`), since a cross-origin base URL would need CORS. The E2E suite runs against the export, so this affects only development. Production code always uses relative `/api` paths. Guard all `window` and `EventSource` access inside effects, since pages are prerendered at build.

## Data Flow

### Price tick (about 2 Hz)

```
SSE frame -> priceStream -> marketStore.applyFrame (quotes, history)
   -> row price/change (flash)        -> sparkline (that ticker)
   -> MainChart subscriber: series.update (no React render)
   -> valuePortfolio -> header total, positions, heatmap
```

### Trade

```
click row | position | cell | arrow key -> uiStore.select -> chart + trade draft
TradeBar submit -> POST /api/portfolio/trade
   400 -> trade-error shows detail
   200 -> Promise.all(refetch portfolio, refetch snapshots) -> views update
```

### Chat turn

```
ChatPanel -> chatStore.send -> POST /api/chat -> assistant message + actions
   actions != null -> refetch portfolio, snapshots, watchlist
   (backend tracks new tickers, so their prices arrive on the stream)
```

### Watchlist change

```
add/remove -> POST/DELETE -> refetch watchlist (error -> watchlist-error)
removed ticker was selected and not held -> applyDefault(first ticker)
```

Guard each refetch with a sequence number so an older response cannot overwrite a newer one.

## E2E Impact of the Tabbed Layout

Recommended: **Heatmap is the default tab** (it is the showpiece), all panels mounted, tab buttons `data-testid="tab-heatmap|tab-positions|tab-pnl"` with `role="tab"`, no tab persistence, no automatic tab switching.

| Spec / test | Tab clicks to add | Relies on a hidden panel being mounted |
|-------------|-------------------|----------------------------------------|
| `01-fresh-start` (3 tests) | None | Test 1 asserts zero `position-row-*`; passes either way, but is only meaningful if mounted |
| `02-watchlist` (2) | None | No |
| `03-trading` buy | 1: Positions, before `position-row-MSFT` `toBeVisible()` | **Yes.** Reads `pnl-chart` `data-points` before any visibility step (P&L never opened); polls it again at the end |
| `03-trading` sell | None | **Yes.** Polls `position-qty-MSFT` text with Positions never opened |
| `03-trading` sell to zero | 1: Positions, before `position-row-JPM` `toBeVisible()` | No |
| `03-trading` insufficient cash, oversell | None | No |
| `04-portfolio-viz` heatmap cells | None (default tab) | No |
| `04-portfolio-viz` color sampling | None (default tab) | No |
| `04-portfolio-viz` P&L points | 1: P&L, before `pnl-chart` `toBeVisible()` | No |
| `04-portfolio-viz` positions table | 1: Positions, before `positions-table` `toBeVisible()` | No |
| `05-chat` buy | 1: Positions, before `position-row-AAPL` `toBeVisible()` | No after the click |
| `05-chat` other 5 tests | None | No |
| `06-sse-resilience` (2) | None | No |

Total: **5 click lines** in `03`, `04`, `05`; no assertion changes.

Alternative: Positions as default needs only 3 (both heatmap tests and the P&L test in `04`). Choose it only if minimal spec edits matter more than showing the heatmap on load.

If panels were unmounted instead, `03` buy and sell would need extra tab round trips just to read hidden values. Keep them mounted.

### Other requirements the specs impose

| Requirement | Spec |
|-------------|------|
| `header-cash` contains only the value (`$10,000.00` exact text); put labels outside. Same for `price-{T}` and `position-qty-{T}` | 01, 03, 06 |
| No other test id starting `watchlist-row-`, `position-row-`, `heatmap-cell-` | 01, 04 |
| Remove button may be revealed on hover by `opacity` only, not `display` or `visibility`; it must not also select the row | 02 |
| Do not restrict characters or truncate the add input; `BAD123` must produce `watchlist-error` | 02 |
| `sparkline-{T}` is an `<svg>` with fixed size even with 0 or 1 points | 01 |
| `window.EventSource` looked up at call time; app retries after CLOSED | 06 |
| `data-status` updates immediately, with no debounce | 06 |

## Scaling Considerations

One user per instance, so the limits are render rate and memory, not user count.

| Load | Adjustment |
|------|------------|
| 10-15 tickers at 2 Hz (normal) | Per-ticker subscriptions are enough |
| 50+ tickers | Memoize rows; skip flashes for off-screen rows |
| Hours of uptime | History is capped; the chart's internal series can grow beyond the cap until the ticker is switched, which is acceptable |

**First bottleneck:** paint cost from glow filters and large shadows animating on every tick. Animate only `opacity`, `transform` and short background fades; keep glows static.

## Anti-Patterns

| Anti-pattern | Why it is wrong | Instead |
|--------------|-----------------|---------|
| Prices in React context or `page` state | The whole tree renders every 500 ms | External store with per-ticker selectors |
| Storing derived totals | They drift from holdings and prices | Pure `valuePortfolio` |
| One `EventSource` per component or per ticker | Exhausts HTTP/1.1 connections; status is ambiguous | One controller |
| `setData` on every tick | Redraws everything and resets user zoom | `update` for new points |
| Conditionally rendering tab panels | Spec failures, chart recreation | Stacked, `invisible` |
| Syncing selection to the input via effect | Overwrites typed input | Explicit `select` / `applyDefault` |
| Cache-busting the stream URL | Breaks the `06` route glob | Exact `/api/stream/prices` |
| CSS transition on heatmap fill | Color assertion flakes | Instant fill |
| `frontend/src/lib/` | Git-ignored | `domain/`, `data/` |

## Integration Points

| Boundary | Communication | Notes |
|----------|---------------|-------|
| Frontend to FastAPI REST | Same-origin JSON | See the behavior table above |
| Frontend to SSE | One `EventSource` | Full-state frames, no replay needed |
| Build to runtime | `frontend/out` copied to `/app/static` | Mounted last with `html=True`; `/api` wins |
| App to E2E | `data-testid` contract | New `tab-*` ids are additive |
| Components to each other | Stores only | Keeps panels independently buildable |

## Unit-Test Scope (Vitest, pure logic)

| Module | Cases |
|--------|-------|
| `valuation` | empty portfolio, missing quote, weights, P&L percent, zero cost basis |
| `history` | same second, older point, cap, `pointsSince`, ticker removed |
| flash direction | up, down, unchanged, first price |
| `heat` | -5, 0, +5, clamping, exact endpoint RGB values |
| `treemap` | areas proportional, inside bounds, tiny weight stays non-zero, empty |
| `format` | money, signed percent, fractional quantity, placeholder |
| `series` | unsorted and same-second snapshots |
| `shortcuts` | input focus, modifiers, repeat, each command |
| `selection` | default, removed ticker, held but unwatched, wrap-around, dirty draft |
| `stream` | readyState to status, backoff cap |
| API errors and trade input | string, 422 list, non-JSON; blank, zero, lowercase ticker |

`priceStream` is worth one test with a fake `EventSource` (reconnect after CLOSED, stale instance ignored). Leave layout, charts and flows to E2E.

## Suggested Build Order

Dependencies: types and domain, then stream and API, then stores, then layout, then panels. Selection must exist before chart, trade bar, positions and heatmap. Tabs must exist before the three portfolio views. Chat needs the refetch actions. Shortcuts need selection, trade draft and chat.

| Phase | Contents | Specs that should pass at the end |
|-------|----------|-----------------------------------|
| 1. Live market shell | Scaffold, `next.config`, dev proxy check, theme tokens, fixed grid, domain basics, stream and market store, API client and bootstrap, header, watchlist with sparklines and flashes, main chart, selection; first Docker build | `01`, `02`, `06` |
| 2. Trade and portfolio | Trade bar, valuation, tabs, heatmap, positions, P&L chart, the 4 tab clicks in `03` and `04` | plus `03`, `04` |
| 3. Copilot, keyboard, finish | Chat panel and actions, the tab click in `05`, shortcuts, collapse and tablet behavior, cinematic polish, start/stop scripts, full compose run | all six |

Three phases fit the coarse setting. If four are wanted, split polish and Docker verification into phase 4. Establish visual tokens and the flash/glow performance budget in phase 1 so polish is not a retrofit. Build and serve the export from phase 1 so export-only problems surface early.

**Needs attention during planning:** dev-proxy SSE behavior (phase 1); heatmap color and visibility rules (phase 2); key bindings (phase 3). No phase needs separate deep research.

## Sources

Repository (read directly, HIGH): `.planning/PROJECT.md`, `planning/PLAN.md`, `planning/TEAM_CONTRACTS.md`, `.planning/codebase/ARCHITECTURE.md`, `backend/app/{main,config}.py`, `backend/app/{routes,services,market,llm,db}/`, `Dockerfile`, `.gitignore`, `.dockerignore`, `docker-compose.yml`, `test/`.

External (LOW by the confidence classifier for single WebFetch reads, though official; verify during implementation):
- [Next.js static exports](https://nextjs.org/docs/app/guides/static-exports)
- [Lightweight Charts options](https://tradingview.github.io/lightweight-charts/docs/api/interfaces/ChartOptionsBase), [series API](https://tradingview.github.io/lightweight-charts/docs/api/interfaces/ISeriesApi), [React tutorial](https://tradingview.github.io/lightweight-charts/tutorials/react/advanced)
- [Zustand v5 migration](https://zustand.docs.pmnd.rs/reference/migrations/migrating-to-v5)
- [Playwright actionability](https://playwright.dev/docs/actionability)
- [HTML spec: server-sent events](https://html.spec.whatwg.org/multipage/server-sent-events.html)
- [Next.js discussion on SSE buffering](https://github.com/vercel/next.js/discussions/48427) (community, unconfirmed)

Registry versions seen on 2026-12-29: next 16.5.3, lightweight-charts 5.4.0, zustand 5.1.1.

---
*Architecture research for: real-time trading terminal frontend*
*Researched: 2026-12-29*
