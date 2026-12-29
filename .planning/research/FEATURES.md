# Feature Research

**Domain:** Single-page real-time trading terminal with an AI copilot (simulated money, desktop-first)
**Researched:** 2026-12-29
**Confidence:** MEDIUM overall. Behavior forced by the API, PLAN.md, TEAM_CONTRACTS.md and the E2E specs is HIGH (read directly from the repo). UX conventions drawn from other products are MEDIUM or LOW and marked where it matters. Context7 was unavailable, so library facts come from official docs pages fetched directly.

**Source column key:**
- **PLAN** = required by PLAN.md (mostly §10)
- **PROJECT** = required by PROJECT.md Active requirements
- **TEST** = forced by TEAM_CONTRACTS.md or an existing E2E spec, even where PLAN.md does not say it
- **NEW** = suggested by this research; needs a yes/no in requirements

No backend changes are needed for anything below.

## Feature Landscape

### Table Stakes (Users Expect These)

#### Data layer and connection

| Feature | Source | Complexity | Expected behavior |
|---------|--------|------------|-------------------|
| One SSE stream feeding one price store, with per-ticker history | PLAN | LOW | Append for every ticker, not only the selected one. Cap history (about 1,000 points). Drop a ticker's history when it leaves the payload. Handle the empty `{}` frame. |
| Own reconnect when `EventSource` is `CLOSED` | TEST | MEDIUM | Browsers retry only network drops. A non-200 or wrong content type closes the stream for good ([HTML spec](https://html.spec.whatwg.org/multipage/server-sent-events.html)). Spec 06 forces this state and requires recovery. Recreate with short backoff (cap about 5 s). |
| Three-state connection indicator | PLAN | LOW | `connected` green, `reconnecting` yellow, `disconnected` red, in `data-status`. Add a text label: color alone fails [WCAG 1.4.1](https://www.w3.org/WAI/WCAG22/Understanding/use-of-color.html). Do not infer disconnection from silence: Massive end-of-day mode sends nothing for long periods. |
| Keep last values while offline, visibly stale | NEW | LOW | Dim prices, never blank them to `—`. Trade buttons stay enabled; REST may still work and errors show inline. |
| Resync after reconnect | NEW | LOW | Refetch portfolio, watchlist and history once, in case the backend restarted. Not polling. |

#### Header

| Feature | Source | Complexity | Expected behavior |
|---------|--------|------------|-------------------|
| Total value (live), cash, connection status | PLAN | LOW | Total = cash + sum(qty x latest price, falling back to `current_price`). Show `—` until the portfolio loads. `header-cash` and `header-total-value` contain only the value (labels go outside the testid element). |
| Unrealized P&L beside total, signed, with % | NEW | LOW | The number users look for first. Same calculation as above. |

#### Watchlist

| Feature | Source | Complexity | Expected behavior |
|---------|--------|------------|-------------------|
| Row: ticker, price, session change %, sparkline | PLAN | MEDIUM | `—` before first price. Change column uses `session_change_percent`, always signed (`+0.38%`). Tabular figures, right-aligned, fixed column widths so nothing jitters. |
| Flash on price change | PLAN | MEDIUM | About 500 ms fade. Trigger when the price differs from the last one this client saw, not on `direction` alone (unchanged tickers are resent when any ticker changes). Consecutive same-direction ticks must restart the flash. |
| Stable row order | NEW | LOW | `added_at` order from the API. Rows never reorder on price moves; reordering breaks muscle memory, clicking and keyboard position. |
| Selected-row highlight | PROJECT | LOW | Persistent accent bar, visually distinct from the focus ring and from the flash. |
| Add and remove tickers with inline error | PLAN | LOW | Send input as typed and show the API `detail` in `watchlist-error`. No input mask or letter filtering: spec 02 types `BAD123` and expects a rejection. Enter submits. Clear the input on success, clear the error on next edit. |
| Remove control revealed on row hover or focus | NEW | LOW | Reveal with opacity, not `display:none` or `visibility:hidden`, or Playwright cannot click it. Must not also select the row. |

#### Selection ("select anywhere, drive everything")

| Feature | Source | Complexity | Expected behavior |
|---------|--------|------------|-------------------|
| One `selectedTicker` shared by all panels | PROJECT | MEDIUM | Sources: watchlist row, position row, heatmap cell. Effects: chart (`data-ticker`), trade-bar ticker, highlight in watchlist, positions and heatmap. |
| Default to first watchlist ticker | PLAN, TEST | LOW | Never overwrite a trade-ticker field the user has already typed in; a late watchlist response otherwise clobbers input (spec 03 fills it right after load). |
| Trade-bar ticker stays editable | PLAN | LOW | Selection overwrites it. Typing does not change the chart until committed (Enter or a successful trade). |
| Fallback when the selected ticker goes away | NEW | LOW | If removed and not held, select the first watchlist ticker. If still held, keep it selected (it keeps streaming). Empty watchlist and no holdings: chart shows an empty state. |

#### Main chart

| Feature | Source | Complexity | Expected behavior |
|---------|--------|------------|-------------------|
| Live price line for the selected ticker (Lightweight Charts) | PLAN | MEDIUM | Switching is instant because history is already in the store. Bucket to one point per second (same time replaces the point; older times are rejected, [ISeriesApi](https://tradingview.github.io/lightweight-charts/docs/api/interfaces/ISeriesApi)). Fit on ticker change, then follow the live edge. |
| Chart heading: ticker, large price, session change | NEW | LOW | The focal point for live prices; without it the chart is anonymous. |
| Crosshair with price and time readout | NEW | LOW | Library default; style it. |
| "Collecting live data" state | NEW | LOW | No history endpoint exists, so the first seconds are sparse. Show the message until there are 2 or more points, never a blank box. |

#### Tabbed area: positions, heatmap, P&L

| Feature | Source | Complexity | Expected behavior |
|---------|--------|------------|-------------------|
| Tabs with panels kept mounted | PROJECT | MEDIUM | Default tab **Positions**; keeping panels mounted keeps `data-points` readable and chart state intact. With that default, only spec 04 should need tab clicks. Charts must resize correctly when first shown. |
| ARIA tab keyboard behavior | NEW | LOW | Left/Right move and activate, Home/End optional ([APG tabs](https://www.w3.org/WAI/ARIA/apg/patterns/tabs/)). |
| Positions table | PLAN | LOW | Ticker, quantity, avg cost, price, unrealized P&L, % change. Live values, signed, sticky header, internal scroll. Row click selects. Empty: "No positions yet. Buy from the trade bar or ask FinAlly." |
| Heatmap treemap | PLAN, TEST | HIGH | Area by weight, fill on the ±5% scale. `data-pnl-percent` is a raw number. The first shape inside a cell is the fill rect. No gradient, glow or transition on the fill. Disable Recharts entrance and update animation unless verified not to affect fill. No other testid may start with `heatmap-cell-`. |
| Heatmap legibility | NEW | LOW | Label ticker plus signed %. Hide labels in cells too small (keep the cell, add a title). Switch label color by intensity: white on the full green is about 2.3:1, dark text is far better; the reverse holds on gray. |
| P&L chart from `/api/portfolio/history` | PLAN, TEST | MEDIUM | `data-points` = snapshot count. Snapshots have millisecond timestamps and can cluster after multi-trade chat turns; dedupe per second before `setData`. Refetch after trades and chat actions. Empty or 1 point: show a message. |

#### Trade bar

| Feature | Source | Complexity | Expected behavior |
|---------|--------|------------|-------------------|
| Ticker, quantity, Buy, Sell; market order; no confirmation dialog | PLAN | LOW | `inputmode="decimal"`, fractional allowed. Buy and Sell clearly different in color and label (purple is the PLAN submit color; decide whether Sell is an outlined variant). |
| Inline API errors | PLAN | LOW | Show `detail` in `trade-error`. 422 `detail` is a list, so render its messages, not `[object Object]`. Keep inputs after an error. |
| In-flight lock | NEW | LOW | Disable both buttons until the response. Prevents double fills from double-click or held Enter. |
| Success confirmation line | NEW | LOW | "Bought 10 AAPL @ $190.52" in a polite live region. Plain text, not a special fill effect. Without it keyboard users cannot tell the trade happened while another tab is open. |
| Refetch portfolio and history after fill | PLAN | LOW | Cash in the trade response can update the header at once. |

#### AI chat

| Feature | Source | Complexity | Expected behavior |
|---------|--------|------------|-------------------|
| History on load, input, send, scroll | PLAN | MEDIUM | Open by default, collapsible, state kept when collapsed. A late history response must not erase a just-sent message. |
| Optimistic user message and loading indicator | PLAN | LOW | Enter sends, Shift+Enter newline, ignore Enter during IME composition. Send disabled while waiting (up to about 30 s); typing stays possible. |
| Inline action results | PLAN, TEST | MEDIUM | One row per action from `actions`, watchlist changes first (execution order). OK: "Bought 5 PYPL @ $68.20" or "Added PYPL". Failed: distinct color, icon, the word "Failed" and the `error`. Never infer success from message text. Same rendering for history. |
| Refetch after actions | PLAN | LOW | Portfolio, history and watchlist when `actions` is non-null. |
| Request failure state | NEW | LOW | If the HTTP call itself fails, show an inline error and restore the typed text. LLM failures already arrive as a normal 200 message. |
| Auto-scroll only when at bottom | NEW | LOW | Do not yank a user who is reading back. |

#### Layout at 1920x1080

| Feature | Source | Complexity | Expected behavior |
|---------|--------|------------|-------------------|
| Fixed three-column grid, no page scroll | PROJECT | MEDIUM | Suggested: header about 56 px; watchlist about 380 px; chat about 400 px; center the rest, split chart (about half), trade bar (one row), tabs (rest). |
| Design for the real viewport | NEW | LOW | A 1080p browser window is roughly 1920x950. Verify there, and at the E2E size 1600x1000. |
| Legibility floor | PROJECT | LOW | 13 px or more for data, 12 px only for labels; watchlist rows 56 to 64 px (10 rows fit without scrolling); 12 px gutters; tabular figures. |
| Each panel scrolls internally | NEW | LOW | Long watchlist, positions or chat never push the page. |
| Tablet fallback | PLAN | MEDIUM | Below about 1280 px narrow the columns and overlay or collapse chat; below about 1024 px allow page scrolling. Keep chat open at 1600 px (specs expect it). |

### Differentiators (Competitive Advantage)

#### Keyboard control (PROJECT requirement; the key scheme below is NEW)

TradingView moves through its watchlist with Down/Space and Up/Shift+Space and fires market orders on Shift+B / Shift+S ([shortcuts](https://www.tradingview.com/charting-library-docs/latest/configuration/Shortcuts)). CQG documents its global `b`/`s` keys as something to be careful with ([CQG](https://help.cqg.com/cqgic/25/Documents/keyboardkeyspreferences.htm)). Because FinAlly has no confirmation dialog, **use arm-then-Enter: no single keystroke ever trades.**

| Key | Active when | Action |
|-----|-------------|--------|
| Up / Down | Focus on page body or watchlist | Select previous or next ticker (selection follows focus) |
| `B` / `S` | Not in a text field | Arm Buy or Sell: focus quantity, select its text, show "Enter to BUY NVDA" |
| Enter | In quantity field with a side armed | Submit that side |
| Enter | In quantity field, nothing armed | Nothing but a hint to press a button or `B`/`S` |
| Esc | Anywhere | Disarm, close overlay, or leave the field and return to the selected row |
| `/` | Not in a text field | Focus trade-bar ticker (type symbol, Enter selects) |
| `C` | Not in a text field | Expand chat if needed and focus input |
| `1` `2` `3` | Not in a text field | Positions, Heatmap, P&L |
| `?` | Not in a text field | Shortcut help overlay |

Result: Down, Down, `B`, `5`, Enter buys 5 of another ticker without the mouse.

| Feature | Value Proposition | Complexity | Notes |
|---------|-------------------|------------|-------|
| The key map above | Core "effortless to operate" goal | MEDIUM | One central handler, not per-component listeners. |
| Focus and conflict rules | Prevents accidental trades and hijacked typing | MEDIUM | Ignore when focus is in input, textarea, select or contenteditable (except the Enter and Esc rows); when Ctrl, Meta or Alt is held; when `isComposing`; while the overlay is open. Ignore `repeat` for arm and submit. Call `preventDefault` only for keys actually handled (`/`, arrows). Do not bind Space, Tab, F-keys or Ctrl/Alt chords. Leave arrows alone inside chat history, tables and tabs. |
| Disarm on context change | Stops trading the wrong ticker | LOW | Clicking elsewhere or changing selection clears the armed side. |
| Visible focus ring and roving tabindex on watchlist | Keyboard users always know where they are | LOW | One Tab stop for the list. Live updates must never steal or drop focus, so keep stable row keys. |
| Discoverability: `?` overlay, header hint button, small key hints on buttons, tabs and chat | Unseen shortcuts do not exist | LOW | Hints sit outside testid value elements. |
| Toggle to turn single-key shortcuts off (stored locally) | Needed for [WCAG 2.1.4](https://www.w3.org/WAI/WCAG21/Understanding/character-key-shortcuts.html), which requires off, remap, or focus-only for character shortcuts | LOW | Put the switch in the help overlay. Do not build remapping. |

#### Cinematic live prices, charts and heatmap

| Feature | Source | Value Proposition | Complexity | Notes |
|---------|--------|-------------------|------------|-------|
| Changed-digit emphasis | NEW | Eye sees what moved | LOW | Split unchanged prefix and changed suffix into spans; `textContent` stays intact. Do not use rolling-digit odometers or count-up tweens (they corrupt the text the specs read). |
| Flash strength scaled to move size, with a "big move" burst | NEW | Turns the simulator's 2 to 5% events into moments and calms ordinary ticks | MEDIUM | Ordinary ticks subtle; threshold about 1% per tick. Without scaling, 10+ rows flashing twice a second reads as noise. |
| Sparkline with gradient fill, session-open baseline and end dot | NEW | Reads direction at a glance | LOW | Keep the root element an `<svg>`. |
| Baseline or gradient-area main chart around session open | NEW | Green above, red below, with no extra data | LOW | [Baseline series](https://tradingview.github.io/lightweight-charts/docs/series-types). |
| Pulsing last-price dot | NEW | Chart looks alive between moves | LOW | `lastPriceAnimation` ([modes](https://tradingview.github.io/lightweight-charts/docs/api/enumerations/LastPriceAnimationMode)); prefer on-data-update. |
| Average-cost price line on chart for held tickers | NEW | Links chart to portfolio; the most useful single overlay | LOW | `createPriceLine`; remove on ticker change. |
| Live tail on P&L chart, baseline at first visible value | NEW | Chart moves even though snapshots are not polled | LOW | Append current total client-side; exclude from `data-points`. |
| Heatmap ambient effects | PROJECT | Showpiece treemap | MEDIUM | Glow or sheen on an outer layer or outline only; optional smooth resizing of geometry. Fill stays exact. |
| Header total flashes on change | NEW | Portfolio feels live | LOW | Reuse the flash primitive. |
| `prefers-reduced-motion` support | NEW | Comfort; disables glow, pulse and tweens | LOW | Keep color and sign changes. |
| Performance budget | PROJECT | Effects stay smooth | MEDIUM | One state commit per SSE message; animate opacity and transform; no animated box-shadow or blur across many rows. |

#### Small extras (optional)

| Feature | Source | Value Proposition | Complexity | Notes |
|---------|--------|-------------------|------------|-------|
| "You hold 10 AAPL" beside the trade bar | NEW | Sell without opening the Positions tab | LOW | Information only. Close to the declined Max/Sell-all and cost-estimate items, so confirm. |
| Clickable ticker on a chat action row selects it | NEW | Completes "select anywhere" | LOW | Selection behavior only, no other chat extras. |

### Anti-Features (Commonly Requested, Often Problematic)

| Feature | Why Requested | Why Problematic | Alternative |
|---------|---------------|-----------------|-------------|
| One-key instant buy/sell | Speed, pro-terminal feel | No confirmation and no undo; a stray key or auto-repeat trades | Arm with `B`/`S`, submit with Enter |
| Confirmation dialog for trades | Safety | Contradicts PLAN.md (instant fill, no dialog) | In-flight lock and two-step keys |
| Type-anywhere symbol search | TradingView habit | Collides with every letter shortcut | `/` then type |
| Command palette (Ctrl+K) | Modern feel | New surface for few commands; competes with a browser shortcut | `?` overlay and direct keys |
| Re-sorting watchlist by movers | Liveliness | Rows jump under cursor and selection | Fixed order, flash intensity shows movers |
| Every element glowing or animating | "Cinematic" | Kills hierarchy and readability, costs frames | Spend motion on prices, charts, heatmap |
| Toasts for every event | Feedback | Cover data, pile up | Inline messages next to the control |
| Synthetic or back-filled chart history | Charts look full at load | Fabricated data, contradicts PLAN.md | Honest "collecting" state |
| Candlesticks, indicators, timeframe selector | Terminal expectation | No history or volume data exists | Line or baseline since page load |
| Frontend polling for portfolio or history | Freshness | PLAN.md says no polling | SSE-derived live values, refetch on actions |

**Out of scope per PROJECT.md (declined; do not propose as requirements):**
- Resizable or rearrangeable panels (only chat collapses)
- Quick-quantity shortcuts (Max, Sell all) and live cost estimates
- Suggested chat prompts and other chat extras beyond PLAN.md
- Orchestrated page-load entrance and special trade-fill effects
- Accounts, multi-user, limit orders, cloud deployment
- Backend hardening, README/CLAUDE.md refresh, consulting the old frontend

## Feature Dependencies

```
App shell and fixed grid
SSE client + reconnect ──> Price store + history
                              ├──> Connection indicator
                              ├──> Watchlist (flash, sparkline)
                              ├──> Main chart
                              └──> Live portfolio math <── portfolio fetch
                                       ├──> Header totals
                                       ├──> Positions / Heatmap
                                       └──> P&L live tail <── history fetch
Selection store <── watchlist, positions, heatmap
   └──> Main chart, trade-bar ticker
           └──> Keyboard layer <── trade bar, tabs, chat
Trade bar ──> refetch portfolio + history
Chat ──> action results ──> refetch portfolio + history + watchlist
Visual tokens and flash primitive ──enhances──> all live panels
Heatmap glow ──conflicts──> exact fill color (TEST)
Animated number transitions ──conflicts──> exact text assertions (TEST)
```

### Dependency Notes

- **Price store first:** almost every panel reads it; its update granularity decides performance.
- **Selection before keyboard:** keys only drive the selection store and trade bar, so build the keyboard layer after both exist.
- **Keyboard after tabs and chat:** `1`/`2`/`3` and `C` need their targets.
- **Visual tokens early, effects late:** set colors, type and spacing with the shell so polish is not retrofitted; add glow and intensity effects once data is correct.

## MVP Definition

### Launch With (v1)

- [ ] All PLAN and TEST table stakes, including own SSE reconnect
- [ ] Fixed 1920x1080 grid with tabs and legibility floor
- [ ] Shared selection from watchlist, positions and heatmap
- [ ] Keyboard map with focus rules, help overlay and off switch
- [ ] Flash with changed digits and size scaling, baseline chart, avg-cost line, styled heatmap
- [ ] Empty, loading, stale and error states

### Add After Validation (v1.x)

- [ ] Holding readout in trade bar, if selling from the keyboard feels blind
- [ ] P&L live tail and heatmap ambient effects, if frame budget allows
- [ ] Clickable chat action tickers

### Future Consideration (v2+)

- [ ] Price history endpoint and timeframes (needs backend work)

## Feature Prioritization Matrix

| Feature | User Value | Implementation Cost | Priority |
|---------|------------|---------------------|----------|
| Price store, reconnect, watchlist | HIGH | MEDIUM | P1 |
| Fixed layout and legibility | HIGH | MEDIUM | P1 |
| Selection model | HIGH | LOW | P1 |
| Trade bar with states | HIGH | LOW | P1 |
| Keyboard layer | HIGH | MEDIUM | P1 |
| Chat with action results | HIGH | MEDIUM | P1 |
| Heatmap | HIGH | HIGH | P1 |
| Flash polish, chart baseline, avg-cost line | HIGH | LOW | P1 |
| P&L live tail, heatmap ambience | MEDIUM | MEDIUM | P2 |
| Holding readout, chat ticker click | LOW | LOW | P3 |

## Competitor Feature Analysis

| Feature | TradingView | Other terminals | Our Approach |
|---------|-------------|-----------------|--------------|
| Watchlist navigation | Up/Down and Space | FYERS adds Home/End (LOW) | Up/Down; leave Space to buttons |
| Order hotkeys | Shift+B / Shift+S market orders | TWS: user-configurable ([IBKR](https://guides.interactivebrokers.com/tws/usersguidebook/configuretws/hotkeys.htm)); CQG: global `b`/`s` | Arm then Enter |
| Symbol entry | Start typing; Ctrl+K quick search | not researched | `/` |
| Linked panels | not researched | Symbol-linked windows are common (LOW, training knowledge) | One global selection, no configuration |

## Open Questions

- Default tab: Positions (fewest spec changes, recommended) or Heatmap (more cinematic at first load, but empty until a trade and needs more spec clicks).
- Sell button styling against the PLAN.md "purple = submit" rule.
- Lightweight Charts and Recharts behavior here (fractional timestamps, animation flags, resize of hidden tabs) should be checked against the installed versions during the chart phase.

## Sources

- Repo: `planning/PLAN.md`, `planning/TEAM_CONTRACTS.md`, `.planning/PROJECT.md`, `test/e2e/*`, `backend/app/{routes,services,llm,market,db}` (HIGH)
- [WHATWG Server-sent events](https://html.spec.whatwg.org/multipage/server-sent-events.html), [WCAG 2.1.4](https://www.w3.org/WAI/WCAG21/Understanding/character-key-shortcuts.html), [WCAG 1.4.1](https://www.w3.org/WAI/WCAG22/Understanding/use-of-color.html), [ARIA APG tabs](https://www.w3.org/WAI/ARIA/apg/patterns/tabs/)
- Lightweight Charts docs: [ISeriesApi](https://tradingview.github.io/lightweight-charts/docs/api/interfaces/ISeriesApi), [series types](https://tradingview.github.io/lightweight-charts/docs/series-types), [AreaStyleOptions](https://tradingview.github.io/lightweight-charts/docs/api/interfaces/AreaStyleOptions), [LastPriceAnimationMode](https://tradingview.github.io/lightweight-charts/docs/api/enumerations/LastPriceAnimationMode)
- [TradingView shortcuts](https://www.tradingview.com/charting-library-docs/latest/configuration/Shortcuts), [IBKR TWS hotkeys](https://guides.interactivebrokers.com/tws/usersguidebook/configuretws/hotkeys.htm), [CQG keyboard preferences](https://help.cqg.com/cqgic/25/Documents/keyboardkeyspreferences.htm) (MEDIUM to LOW)
- Layout sizes, flash scaling thresholds and legibility numbers are design judgement, not sourced (LOW); validate visually.

---
*Feature research for: AI trading terminal frontend*
*Researched: 2026-12-29*
