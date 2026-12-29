# Pitfalls Research

**Domain:** Real-time trading terminal frontend (Next.js static export, SSE, canvas charts, heavy visual effects) on an existing FastAPI backend
**Researched:** 2026-12-29
**Confidence:** HIGH for repo-specific findings (read or reproduced here), MEDIUM for library behaviour, LOW where marked

## Assumed phases

The roadmap is not written yet. Mapping below assumes four coarse phases. If there are fewer, merge P3 into P2.

| Phase | Scope |
|-------|-------|
| P1 | Foundation and live data: repo hygiene, scaffold, Docker build, price store, SSE, header, watchlist, main chart |
| P2 | Portfolio, trading and chat: trade bar, tabs, heatmap, positions, P&L chart, chat |
| P3 | Cinematic polish, layout tuning, keyboard control |
| P4 | End-to-end verification: start/stop scripts, all six specs in Docker |

Per-phase work verification is turned off for this project, so each phase's success criteria should include a Docker build and the specs that phase makes passable.

## Fix first: defects already in the repo

These were found by inspecting and probing the repo. They will bite regardless of how the frontend is written.

### Pitfall 1: The old-frontend deletion is uncommitted

**What goes wrong:**
HEAD still contains all 24 old frontend files. Parallel executors using git worktrees start from HEAD and therefore see the old code, which the project forbids consulting. A `git restore .`, `git checkout .` or `git stash pop` mistake also brings it back or mixes it with new files.

**How to avoid:**
Commit the deletion on its own before any plan is executed. Forbid `git restore`/`checkout`/`stash` on `frontend/` in plans.

**Warning signs:**
`git status` shows ` D frontend/...`; new files appear next to `Terminal.tsx` or `usePriceStream.ts`.

**Phase to address:** Before P1.

---

### Pitfall 2: Root `.gitignore` silently ignores `frontend/src/lib/`

**What goes wrong:**
The Python template entries `lib/` (line 17), `build/`, `dist/`, `var/` are unanchored and match at any depth. `git check-ignore` confirms `frontend/src/lib/format.ts` is ignored. Two effects:
1. The files are never committed. The local Docker build works (it copies the working tree), but a fresh clone fails.
2. Tailwind v4 skips gitignored files during class detection, so classes written only in `lib/` (heatmap, flash, status colours) are likely missing locally (MEDIUM; not reproduced). The Docker stage does not copy the root `.gitignore`, so it may look different there.

**How to avoid:**
Anchor or negate the rule (`!frontend/src/**/lib/`) before scaffolding, or do not use those directory names.

**Warning signs:**
`git status` does not list a new file; a class works in the container but not locally.

**Phase to address:** P1, first task.

---

### Pitfall 3: `start_windows.ps1` aborts on a clean machine

**What goes wrong:**
The script sets `$ErrorActionPreference = 'Stop'` and probes with `docker image inspect $Image *> $null`. In Windows PowerShell 5.1, redirecting a native command's stderr under `Stop` raises a terminating `NativeCommandError`. Reproduced here (PS 5.1.26100, Docker 29.10.2) with a non-existent image: the script would stop instead of building. `docker container inspect $Container *> $null` has the same problem when no container exists. `docker info` can also trip it if Docker prints a warning to stderr.

**How to avoid:**
Probe with commands that succeed with empty output (`docker images -q $Image`, `docker ps -aq --filter "name=^/$Container$"`), or set `$ErrorActionPreference = 'Continue'` around probes and check `$LASTEXITCODE`.

**Warning signs:**
First run prints "No such image" as a red error and exits. It passes once an image exists, so it hides on a developer machine.

**Phase to address:** P1 (fix), P4 (verify with no image and no container).

## Critical Pitfalls

### Pitfall 4: EventSource reconnect handled only by the browser

**What goes wrong:**
The browser retries only while `readyState` is `CONNECTING`. A non-200 status, a wrong content type, or `close()` leaves it `CLOSED` forever. The dot stays red and prices freeze until reload. `06-sse-resilience` forces exactly this: it closes the live source, dispatches `error`, then expects new connection attempts and a return to `connected` within 20s.

**How to avoid:**
Own the retry for the `CLOSED` case, one connection per app, guarded by identity:

```ts
const connect = () => {
  const source = new EventSource('/api/stream/prices')   // no query string
  current = source
  source.onopen = () => setStatus('connected')
  source.onmessage = (e) => ingest(JSON.parse(e.data))
  source.onerror = () => {
    if (disposed || source !== current) return
    if (source.readyState === EventSource.CONNECTING) return setStatus('reconnecting')
    setStatus('disconnected')
    source.close()
    clearTimeout(timer)
    timer = window.setTimeout(connect, 2000)
  }
}
// cleanup: disposed = true; clearTimeout(timer); current?.close()
```

Related traps:
- Do not add a "no message for N seconds means dead" watchdog. The server sends frames only when the cache changes and sends no heartbeat. Massive end-of-day mode is silent for 15 minutes.
- Do not stop retrying while `navigator.onLine` is false. The spec counts attempts made while offline.
- Keep the retry delay short and capped (1 to 5s).
- Use native `EventSource` and the exact URL. The spec routes `**/api/stream/prices` and wraps `window.EventSource`; a `fetch` polyfill or cache-buster breaks it.
- A leaked source per tab or HMR reload eats one of the six HTTP/1.1 connections per origin, and REST calls then hang.

**Warning signs:**
Restarting the backend behind a proxy leaves the dot red; two "SSE client connected" log lines per page load.

**Phase to address:** P1. Run `06-sse-resilience` at the end of P1.

---

### Pitfall 5: Treating every SSE frame as a new tick for every ticker

**What goes wrong:**
Each frame carries all tracked tickers. When one changes (ticker added or removed, Massive partial poll), the others repeat with the same `timestamp`, and their `direction` still says `up` or `down`. Code that appends and flashes per frame produces false flashes and duplicate history points.

Frames also contain held tickers that are not on the watchlist. Rendering the watchlist from SSE keys shows extra rows and fails the 10-row check.

**How to avoid:**
- Append and flash only when that ticker's `timestamp` differs from the last one seen.
- Render watchlist rows from `GET /api/watchlist`; use SSE only for values.
- Replace the latest-price map with each frame (do not merge), so removed tickers do not keep stale prices. Drop their history too.
- Accept an empty `{}` frame.
- Flash from tick `direction`; the change % column uses `session_change_percent`.

**Warning signs:**
All rows flash when a ticker is added; history length grows for a ticker whose price has not changed.

**Phase to address:** P1 (unit test the ingest function).

---

### Pitfall 6: Chart time units, duplicate timestamps and dev/prod divergence

**What goes wrong:**
- SSE `timestamp` is Unix **seconds** (float). Snapshot `recorded_at` and chat `created_at` are ISO strings with milliseconds (`2026-11-23T14:30:00.123Z`). Passing milliseconds, or `Date.getTime()` undivided, gives dates thousands of years out.
- Fractional seconds pass through the library unrounded. Flooring to integer seconds then creates duplicates: two ticks per second, or a trade snapshot next to the 30s snapshot.
- In lightweight-charts 5.4.0 the "data must be asc ordered by time" assertion exists only in the **development** bundle. Production accepts bad `setData` input silently and renders wrongly or later throws `Value is null`. E2E runs the production build, so it will not surface the message.
- `series.update()` with a time older than the last bar throws `Cannot update oldest data` in both builds. Typical cause: switching the selected ticker, then calling `update` before `setData`.

**How to avoid:**
- One `toChartPoints()` function: floor to seconds, sort, last value wins per second. Use it for the main chart, P&L chart and sparklines' source.
- On ticker change: `setData(buffer)` first, then `update` only for times at or after the last one.
- `pnl-chart`'s `data-points` must be the **raw snapshot count** from the API, not the deduplicated series length. `03-trading` expects it to grow after a trade, which dedupe can mask.
- The library displays UTC. Format local time with `localization.timeFormatter` and `timeScale.tickMarkFormatter`, not by shifting stored data.

**Warning signs:**
Console assertion in `next dev`; axis shows UTC hours; P&L point count does not move after a trade.

**Phase to address:** P1 (converter and unit test), P2 (P&L).

---

### Pitfall 7: Chart lifecycle, zero-size containers and hidden tabs

**What goes wrong:**
- Effects run setup, cleanup, setup in Strict Mode development. Missing `chart.remove()` leaves two canvases stacked. Keeping a series ref after `remove()` throws on the next tick (removal is irreversible).
- Charts in `display: none` or unmounted tabs have zero size. `autoSize` uses ResizeObserver, so the chart returns with a broken visible range; custom or Recharts treemaps compute NaN or nothing.
- Unmounting tabs also loses chart state and removes elements the specs read (`pnl-chart` `data-points`).
- A canvas inside a grid or flex child without `min-height: 0; min-width: 0` grows and never shrinks, breaking the no-scroll layout.

**How to avoid:**
- Create in `useEffect`, store chart and series in refs, `remove()` and null both refs in cleanup. Feed data in a separate effect.
- Keep all three tab panels mounted, stacked in the same grid cell, inactive ones `visibility: hidden` (not `display: none`). They keep their size, and Playwright still treats them as not visible.
- Give every chart container a definite height plus `min-h-0 min-w-0`; use `autoSize: true`.
- Add new testids for tab buttons. Note that "no position rows" checks pass vacuously if the panel is unmounted, which is another reason to keep it mounted.

**Warning signs:**
Doubled chart in dev; `Object is disposed`; blank chart after switching tabs; page gains a scrollbar after resizing.

**Phase to address:** P1 (main chart pattern), P2 (tabs).

---

### Pitfall 8: Effects that change the heatmap's computed fill

**What goes wrong:**
`04-portfolio-viz` reads `data-pnl-percent` and `getComputedStyle(shape).fill` in one call and requires each channel within 3. It fails when:
- `transition: fill ...` is used: computed style returns the in-between colour while the attribute already holds the new value.
- The fill is a gradient (`url(#...)` is rejected).
- The colour is written as `oklch()`, `hsl` via `color-mix()` or similar that does not compute to `rgb()`. Tailwind v4's palette is `oklch`, and `color-mix(in srgb, ...)` computes to `color(srgb ...)`, which the parser cannot read.
- A glow or border `rect` comes before the fill rect. The helper takes the **first** `rect, path, polygon` in the cell.
- Recharts' default animation (1500ms) restarts on every 500ms tick and never settles; its `content` renderer can also emit a cell for the root node (verify; LOW), breaking the cell count.

**How to avoid:**
- Prefer a small custom SVG treemap. If Recharts is used, set `isAnimationActive={false}` and `isUpdateAnimationActive={false}` and skip the root node.
- Set `fill` as a literal `rgb(r, g, b)` computed from the same number written to `data-pnl-percent`. No transition on `fill`.
- Put shine, glow and pulse on a **later** sibling with `pointer-events: none`, animating opacity only. Note that overlays change what the eye sees even though the test cannot; keep them near the edges.
- Only real cells may use the `heatmap-cell-` prefix (not labels or exit ghosts).
- Normalise `weight_percent` over positions (cash is excluded), and enforce a minimum cell size: a zero-size cell is "not visible" to Playwright.

**Warning signs:**
Spec passes when the market is quiet and fails after a simulator 2 to 5% event.

**Phase to address:** P2; recheck after every P3 visual change.

---

### Pitfall 9: Cinematic effects that break paint performance, clicks or tests

**What goes wrong:**
- Animating `box-shadow`, `filter: blur()/drop-shadow()` or gradients repaints every tick. `backdrop-filter` over a live canvas re-blurs on every chart update. SVG filters on 10+ sparklines multiply the cost. Playwright's container has no GPU, so this shows up there first as timeouts.
- Playwright waits for a click target to be **stable** (same box across frames). Pulsing scale on a button, rows that reorder, or a flash that changes padding or border width cause click timeouts and also make trading feel slippery.
- Decorative overlays (scanlines, vignette, glow layers) intercept clicks without `pointer-events: none`.
- Remove buttons hidden until hover with `display: none` or `visibility: hidden` cannot be clicked by `02-watchlist`; `opacity: 0` counts as visible.

**How to avoid:**
- Animate only `transform` and `opacity`. For glow, paint a static shadow on a pseudo-element and fade its opacity.
- No `backdrop-filter` on anything above live data. No SVG filters on sparklines.
- Flashes change background colour only; never geometry. Use `tabular-nums` so digits do not jitter.
- Keep watchlist order as `added_at`; do not re-sort on live values.
- Reveal remove buttons with opacity (also on keyboard focus), and `stopPropagation` so removing does not select.

**Warning signs:**
DevTools "Paint flashing" covers whole panels each tick; long frames with CPU throttling; Playwright logs "element is not stable" or "intercepts pointer events".

**Phase to address:** P1 (flash and tokens), P3 (effects, with a performance check as exit criterion).

---

### Pitfall 10: Price flash that does not restart, or number effects that corrupt the text

**What goes wrong:**
Adding a class that is already present does nothing, so consecutive upticks show one flash. An earlier `setTimeout` removes the newer flash early. Ticks arrive about every 500ms, the same as the fade, so this is constant.

Odometer or rolling-digit components put all digits 0 to 9 in the DOM, and screen-reader duplicates repeat the value. `textContent` becomes garbage and every numeric assertion fails. The helper also reads any `-` or `(` as negative.

**How to avoid:**
- Restart deterministically: `element.animate()` (cancel the previous one), or alternate between two identical keyframe classes. Avoid remounting via `key`.
- Price, cash and quantity elements contain exactly the formatted value, one copy. Format with `Intl.NumberFormat('en-US', ...)`, never bare `toLocaleString()`.
- Cash shows two decimals (`$10,000.00`); quantity keeps up to four; placeholder is exactly `—`; no compact notation.
- Each testid appears once. A ticker tape or responsive duplicate must not reuse `price-AAPL`.

**Warning signs:**
A run of green ticks flashes once; `textContent` in the console is not the number on screen.

**Phase to address:** P1.

---

### Pitfall 11: Render storms and unbounded memory

**What goes wrong:**
One `setPrices` at the root re-renders the chart, treemap, chat history and trade bar twice a second. Immutable history arrays in state get copied per ticker per tick. Capping your buffer at 1,000 does not cap the chart: `series.update()` keeps appending inside the library. At about 10 tickers this rarely crashes, but it causes input lag and jank once effects are added.

**How to avoid:**
- A small external store (`useSyncExternalStore`, or Zustand) with per-ticker selectors; history in mutable ring buffers outside React state.
- Charts updated imperatively through refs; `memo` for chat messages and static panels.
- Every so often, `setData` the capped buffer back into long-running charts.
- Handle SSE in the message handler, not behind `requestAnimationFrame` queues, which stall in background tabs.
- Guard sparklines for 0 or 1 points and `min == max` (otherwise `NaN` points), and give the `<svg>` a fixed size.

**Warning signs:**
React Profiler shows chat or trade bar rendering on ticks; typing lags; heap climbs steadily over 30 minutes.

**Phase to address:** P1 (store design is expensive to change later).

---

### Pitfall 12: Keyboard shortcuts that trade by accident

**What goes wrong:**
There is no confirmation dialog. Global letter keys fire while typing a ticker or chat message; a held key auto-repeats into many orders; Enter triggers both the focused button and a global handler; Ctrl/Cmd combinations are hijacked. E2E will not catch the typing case: `fill()` sets values without key events.

**How to avoid:**
- One dispatcher that returns early if the target is `input`, `textarea`, `select` or contenteditable, or if `event.repeat`, `isComposing`, or any modifier is set.
- Trade keys should focus or submit the trade bar, never invent a quantity; disable while a request is in flight.
- `Escape` blurs back to navigation; show the bindings on screen; visible focus ring.
- Unit test with real typing (`userEvent.type`): typing "sell my AAPL" in chat places no order.

**Warning signs:**
Selection jumps while typing in chat; two trade rows for one keypress.

**Phase to address:** P3 (dispatcher), with the in-flight guard in P2.

---

### Pitfall 13: Stale or clobbered state after trades and chat

**What goes wrong:**
- Quick trades start overlapping `GET /api/portfolio` calls; a slower older response overwrites the newer one.
- Chat actions change watchlist and portfolio, but only one is refetched.
- Chat history loading after the user sends overwrites the new messages. `sendChat` counts assistant messages right after page load, so late history also breaks the count.
- The trade ticker field is synced to selection in an effect that reruns on ticks, overwriting what the user typed.
- The default selection is reapplied on every watchlist refetch, or the removed selected ticker stays selected.

**How to avoid:**
- Sequence number or `AbortController` per resource: only the latest request writes.
- After any response with non-null `actions`, refetch portfolio, history and watchlist. Render results from `actions`, not the message text.
- Keep chat input disabled until history has loaded (`fill` waits for enabled).
- Write the trade ticker in the selection event handler, not in an effect.
- Live values = server holdings x latest SSE price, falling back to `current_price`; never mutate cash optimistically.
- Do not trim the chat list on the client.

**Warning signs:**
Cash flickers back to the old value; flaky `05-chat` counts.

**Phase to address:** P2.

---

### Pitfall 14: Static export and dev proxy assumptions

**What goes wrong:**
- `rewrites` is unsupported with `output: 'export'`, and Next's docs say using it under `next dev` errors. A config with both fails.
- Pointing `NEXT_PUBLIC_API_BASE` at `:8000` is cross-origin, and the backend has no CORS middleware.
- A dev proxy can compress or buffer `text/event-stream`, so prices arrive in bursts or not at all (MEDIUM-LOW).
- Client components are still prerendered at build: `window`, `localStorage`, `Date.now()` or locale formatting at render time cause build errors or hydration mismatch. `next/dynamic` with `ssr: false` is not allowed in a Server Component.
- `next/font/google` needs network access during the Docker build.
- A trailing slash on an API path (`/api/portfolio/`) falls through to the static mount and 404s.

**How to avoid:**
- Make config phase-aware: `output: 'export'` for production build; `rewrites` and `compress: false` only for dev. Keep all fetches relative.
- Touch browser APIs only in effects; render placeholders on first paint.
- Use local fonts (`next/font/local`).
- Prove SSE through the dev server on day one; if it buffers, test against the built export served by FastAPI (`STATIC_DIR`).

**Warning signs:**
`window is not defined` in `next build`; hydration warnings; status `connected` but no prices in dev only.

**Phase to address:** P1.

---

### Pitfall 15: Docker build and runtime surprises

**What goes wrong:**
- A lockfile generated on Windows can omit Linux native binaries (lightningcss, Tailwind oxide, SWC), so `npm run build` fails in the container with `Cannot find module ...linux-x64-gnu.node` (npm issue 4828).
- Host is Node 24 / npm 11; the image is `node:22-slim` with an older npm. `npm ci` can reject the lockfile (LOW until tried).
- `core.autocrlf=true` and there is no `.gitattributes`: the index is LF but `scripts/*.sh` are CRLF in this working tree, so running them from here under WSL, Linux or macOS fails with `bash\r`.
- Start scripts and compose reuse an existing `finally` image, so an old UI is served after code changes unless `--build`/`-Build` is passed.
- The named volume keeps old data, so manual checks do not start from $10,000.

**How to avoid:**
- Run `docker build` as soon as the scaffold exists. If it fails on the lockfile, regenerate it inside `node:22-slim`.
- Add `.gitattributes` with `*.sh text eol=lf`, then re-check out the scripts.
- Verify with `--build`, and use `test/docker-compose.test.yml` (tmpfs database) for acceptance.

**Warning signs:**
Local build passes, image build fails; UI changes "not showing".

**Phase to address:** P1 (build), P4 (scripts).

---

### Pitfall 16: E2E flakiness and a mismatched viewport

**What goes wrong:**
- Specs run at **1600x1000**, not 1920x1080. With page scrolling disabled, anything clipped cannot be clicked.
- A real 1920x1080 screen gives less than 1080 CSS px of height after browser chrome, and Windows scaling at 125% or 150% gives about 1536 or 1280 px of width.
- A collapsed-by-default chat panel, a mount entrance animation, or a count-up on header cash delays or breaks readiness checks.
- Client-side pre-validation that blocks "insufficient cash/shares" means no request is sent; `03-trading` waits for the 400 and times out.
- `type="number"` with the default `step=1` inside a form blocks `1.5` with native validation, so no request is sent.
- `422` returns `detail` as a list; rendering it directly crashes React.
- All specs share one database; retries run against dirtied state.

**How to avoid:**
- Design with fluid grid tracks; check 1920x950, 1600x1000, 1536x730 and a tablet width. Only internal lists scroll.
- Chat open by default; no count-up on `header-cash`.
- Let the API reject business-rule failures and show `detail` as text. Quantity input: `step="any"`.
- Use web-first assertions; add no timeouts to specs. Only tab clicks may change.

**Warning signs:**
"Element is outside of the viewport"; a spec passing alone but failing in the suite.

**Phase to address:** P2 (inputs), P3 (layout), P4 (full run).

## Accessibility on the dark theme

Contrast ratios computed for this palette against `#0d1117` (`#1a1a2e` is about 10% lower). Text needs 4.5:1; large text and UI shapes need 3:1.

| Colour | Ratio | Guidance |
|--------|-------|----------|
| Yellow `#ecad0a` | 9.5 | Safe as text. White on yellow is 2.0: use dark text |
| Blue `#209dd7` | 6.2 | Safe as text. White on blue is 3.1: use dark text on blue buttons |
| Purple `#753991` | 2.5 | Never as text or thin lines. As a button with white text it is 7.6; add a lighter border or glow so the button edge reads |
| Green `#22c55e` / Red `#ef4444` | 8.3 / 5.0 | Safe as text. White on green is 2.3: use dark labels on strong green cells |
| Gray-500 `#6b7280` | 3.9 | Too dim for small labels; use gray-400 (7.5) |
| Border `#30363d` | 1.6 | Decorative only; inputs need a visible focus ring |

- Always show sign or arrow with green/red; keep the minus sign in money text.
- `prefers-reduced-motion`: remove movement, scaling, pulsing and chart animations (`lastPriceAnimation`, treemap). WCAG does not count colour or opacity changes as motion, so a soft price flash can stay, perhaps dimmer.
- Do not put price cells in an `aria-live` region; announce only trade results and errors.

## Technical Debt Patterns

| Shortcut | Immediate Benefit | Long-term Cost | When Acceptable |
|----------|-------------------|----------------|-----------------|
| All prices in root React state | Fast to write | Store rewrite once effects add jank | Never |
| `display:none` tabs plus manual `resize()` on show | Simple | Zero-size bugs per chart | Never |
| CSS variables or Tailwind colour classes read into charts | One palette | Canvas colour parse failure | Only if variables are hex/rgb |
| Refetch everything after any action | No bookkeeping | Few extra requests | Acceptable at this scale |
| Glow via `box-shadow` on static panels | Cheap look | None while not animated | Acceptable |
| Skipping unit tests for ingest, time and colour functions | Time saved | E2E cannot isolate these bugs | Never |

## Integration Gotchas

| Integration | Common Mistake | Correct Approach |
|-------------|----------------|------------------|
| Lightweight Charts 5 | v4 calls (`addAreaSeries`, `series.setMarkers`) from memory | `addSeries(AreaSeries, ...)`, `createSeriesMarkers` |
| Lightweight Charts colours | `oklch()` or Tailwind tokens: throws `Failed to parse color` | Hex/rgb constants in one module (verified in 5.4.0 source) |
| Tailwind v4 | Building class names from values (`bg-[${c}]`) | Inline styles for computed colours; full class names otherwise |
| Watchlist API | Expecting `201` only; parsing a `204` body | `200` and `201` are success; do not parse `204` |
| Chat API | Short client timeout; assuming success from `200` | Allow over 30s; read each action's `status`; handle network errors |
| Mock LLM | Test messages containing "add", "sell" as substrings | Substring matching triggers trades (see CONCERNS.md) |

## Performance Traps

Thresholds are estimates, not measurements.

| Trap | Symptoms | Prevention | When It Breaks |
|------|----------|------------|----------------|
| Whole-tree re-render per frame | Input lag | Per-ticker selectors | 10+ tickers with a long chat |
| Animated blur/backdrop | Dropped frames, fan noise | Opacity/transform only | Immediately on integrated or no GPU |
| Uncapped series data | Heap growth, slow pan | Periodic `setData` of capped buffer | Hours of uptime |
| Sparkline redraw of 1,000 points per tick per row | Scripting time | Downsample to about 100 points | 20+ tickers |

## Security Mistakes

| Mistake | Risk | Prevention |
|---------|------|------------|
| Rendering LLM or history text as HTML/Markdown without sanitising | Script injection from model output | Render as plain text |
| Putting keys in `NEXT_PUBLIC_*` | Baked into the static bundle | No secrets in the frontend |
| Binding a no-auth app to all interfaces | Anyone on the LAN can trade and spend the key | Out of scope here; see CONCERNS.md |

## UX Pitfalls

| Pitfall | User Impact | Better Approach |
|---------|-------------|-----------------|
| Empty charts and sparklines at load (no history endpoint) | Looks broken | "Collecting data" state |
| P&L chart only refreshes after trades, as the spec's refresh triggers imply | Looks frozen | Append a live trailing point from the computed total (no polling); keep `data-points` as the snapshot count |
| Every effect at full strength | Nothing stands out; cramped feel returns | Spend effects on prices, charts, heatmap only |
| Errors that persist forever | Stale "insufficient cash" after a good trade | Clear on next input or success |

## "Looks Done But Isn't" Checklist

- [ ] **SSE:** restart the backend; status goes yellow or red, then green, with no reload
- [ ] **Watchlist:** add a ticker; no other row flashes
- [ ] **Charts:** `next dev` console is free of ordering assertions after 5 minutes and several ticker switches
- [ ] **Tabs:** trade while each tab is hidden, then open it; charts are sized and current
- [ ] **Heatmap:** passes with one tiny and one huge position, and during a large price move
- [ ] **Keyboard:** typing in every input triggers no shortcut; holding a key places at most one order
- [ ] **Layout:** no page scroll at 1600x1000 and 1920x950
- [ ] **Git:** `git status --ignored frontend` shows nothing unexpected
- [ ] **Scripts:** run from a state with no `finally` image and no container, twice
- [ ] **Docker:** clean `docker build --no-cache` succeeds

## Recovery Strategies

| Pitfall | Recovery Cost | Recovery Steps |
|---------|---------------|----------------|
| Root-state price store | HIGH | Introduce external store, migrate panel by panel |
| Effects scattered in components | MEDIUM | Centralise flash/glow tokens; disable and reintroduce while profiling |
| Ignored `lib/` files | LOW | Fix `.gitignore`, `git add`, rebuild |
| Lockfile missing Linux binaries | LOW | Delete lockfile and `node_modules`, reinstall inside `node:22-slim` |
| Treemap library fighting the fill contract | MEDIUM | Replace with custom SVG treemap |

## Pitfall-to-Phase Mapping

| Pitfall | Prevention Phase | Verification |
|---------|------------------|--------------|
| 1 Uncommitted deletion | Before P1 | `git status` clean of ` D frontend/` |
| 2 Ignored `lib/` | P1 | `git check-ignore` on a sample path returns nothing |
| 3 PowerShell abort | P1, P4 | Clean-state script run |
| 4 SSE reconnect | P1 | `06-sse-resilience` |
| 5 Frame handling | P1 | Unit test; `01`, `02` |
| 6 Chart time | P1, P2 | Unit test; dev console; `03`, `04` |
| 7 Lifecycle and tabs | P1, P2 | `03`, `04` with tab clicks |
| 8 Heatmap fill | P2, P3 | `04` repeated several times |
| 9 Effects | P1, P3 | Paint flashing and CPU-throttle check; no actionability timeouts |
| 10 Flash and text | P1 | `01`; run of same-direction ticks visibly reflashes |
| 11 Renders and memory | P1 | Profiler on one tick; 30-minute heap check |
| 12 Keyboard | P3 | Typing unit test |
| 13 Stale state | P2 | `03`, `05` |
| 14 Static export and proxy | P1 | `next build` clean; prices stream in dev |
| 15 Docker | P1, P4 | `docker build --no-cache` |
| 16 E2E and viewport | P2 to P4 | Full compose run passes twice in a row without retries |

## Sources

Repo evidence (HIGH): `test/e2e/*`, `test/playwright.config.ts`, `backend/app/{market,db,services,llm}`, `scripts/*`, `.gitignore`, `Dockerfile`, `git check-ignore`, `git ls-files --eol`, read-only PowerShell/Docker probe, contrast calculation, `lightweight-charts@5.4.0` package typings and bundles.

Documentation (MEDIUM; Context7 was not available, so official pages were fetched directly):
- https://nextjs.org/docs/app/guides/static-exports
- https://tradingview.github.io/lightweight-charts/docs/api/interfaces/ISeriesApi
- https://tradingview.github.io/lightweight-charts/docs/time-zones
- https://html.spec.whatwg.org/multipage/server-sent-events.html
- https://recharts.github.io/en-US/api/Treemap/
- https://tailwindcss.com/docs/detecting-classes-in-source-files
- https://playwright.dev/docs/actionability
- https://react.dev/reference/react/StrictMode
- https://www.w3.org/WAI/WCAG22/Understanding/animation-from-interactions.html
- https://web.dev/articles/animations-overview
- https://github.com/npm/cli/issues/4828

Web search only (LOW): dev-proxy SSE compression reports (https://github.com/vercel/next.js/discussions/48427). Recharts root-node rendering and Node/npm lockfile mismatch are from prior knowledge and unverified.

---
*Pitfalls research for: real-time trading terminal frontend*
*Researched: 2026-12-29*
