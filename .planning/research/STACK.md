# Stack Research

**Domain:** Real-time trading terminal frontend (Next.js static export, served by the existing FastAPI backend)
**Researched:** 2026-12-29
**Confidence:** HIGH for versions and compatibility (registry plus a throwaway build), MEDIUM for design-level choices

**Confidence key used below:** HIGH = read from the npm registry or reproduced in a scratch project; MEDIUM = official docs or engineering judgment; LOW = web search or training only. (The GSD classifier rates a single fetched doc page LOW; official vendor docs are rated MEDIUM here.) Context7 was not available in this session, so docs were fetched directly.

## Verdict

Six runtime packages: `next`, `react`, `react-dom`, `lightweight-charts`, `zustand`, `d3-hierarchy`. Tailwind (`tailwindcss`, `@tailwindcss/postcss`, `postcss`) is build-time only. Nothing extra for animation, keyboard, sparklines, tabs, icons or class joining. No Recharts, no motion library.

A scratch project with exactly these pins passed: `npm install` (135 packages, 0 audit vulnerabilities), `next build` static export, `vitest run`, and `npm ci` + build + test inside `node:22-slim`. The existing `Dockerfile` needs no change.

## Recommended Stack

### Core Technologies

| Technology | Version | Purpose | Why Recommended | Confidence |
|------------|---------|---------|-----------------|------------|
| Next.js | `16.5.3` | App Router, `output: 'export'` | Current stable (2026-12-17). Turbopack is the default for dev and build. Fixed by PLAN.md | HIGH |
| React / React DOM | `19.3.1` | UI | Current stable; satisfies Next's `^19.0.0` peer | HIGH |
| TypeScript | `~6.0.3` | Types | Latest is 7.1.2, and Next 16.5 can use it through the `tsc` CLI. But TS 7 lacks the old compiler API and `eslint-config-next` 16.5.3 peers `typescript <6.1.0`. 6.0.3 works with all tooling; type-check speed is irrelevant at this size | HIGH |
| Tailwind CSS | `4.3.5` | Styling, theme tokens | CSS-first `@theme`, no `tailwind.config.js`. Needs Chrome 111+, Safari 16.4+, Firefox 128+ | HIGH |
| Lightweight Charts | `5.4.0` | Main price chart, P&L chart | Fixed by PLAN.md. Canvas, one dependency (`fancy-canvas`), incremental `update()` suits a 500ms stream | HIGH |
| Node.js | `22` (Docker), `24.13` (local) | Build and test | Keep `node:22-slim`; the pins below work on both. Node 22 reaches end of life 2027-04-30, so move to `node:24-slim` at some later point | HIGH |

### Supporting Libraries

| Library | Version | Purpose | When to Use | Confidence |
|---------|---------|---------|-------------|------------|
| `zustand` | `5.1.1` | Price, history, connection, selection and portfolio state | One store. Components subscribe per ticker so a tick re-renders only what changed; charts subscribe outside React | HIGH (version), MEDIUM (choice) |
| `d3-hierarchy` | `3.1.3` (+ `@types/d3-hierarchy` `3.1.7`, dev) | Treemap layout math only; you render the SVG | Heatmap. Zero dependencies | HIGH (version), MEDIUM (choice) |

### Development Tools

| Tool | Version | Purpose | Notes | Confidence |
|------|---------|---------|-------|------------|
| `vitest` | `5.1.2` | Unit tests | Node `^22.12 \|\| ^24 \|\| >=26` | HIGH |
| `vite` | `^8.4.6` | Vitest peer | A peer dependency of Vitest 5, so list it explicitly | HIGH |
| `@vitejs/plugin-react` | `6.4.0` | JSX transform in tests | Peers `vite ^8` | HIGH |
| `jsdom` | `~29.1.1` | Test DOM | **Do not take latest (31.3.0):** jsdom 30+ requires Node `^22.22.2 \|\| ^24.15.0`; this machine has 24.13.0 | HIGH |
| `@testing-library/react` | `16.3.3` | Component rendering | Needs `@testing-library/dom` `10.4.2` alongside it | HIGH |
| `@types/node` | `^22` | Types | Matches the Docker runtime and satisfies Vitest 5 | HIGH |
| `@types/react`, `@types/react-dom` | `^19.3` | Types | | HIGH |

Deliberately omitted: `vite-tsconfig-paths` (Vite 8 has `resolve.tsconfigPaths: true`, verified; the Next.js Vitest guide still lists the plugin), `@testing-library/jest-dom` and `user-event` (unit tests cover pure logic only per PLAN.md §12; Playwright covers UI flows), ESLint.

## Installation

```bash
cd frontend

# Runtime (exact pins)
npm install --save-exact next@16.5.3 react@19.3.1 react-dom@19.3.1 \
  lightweight-charts@5.4.0 zustand@5.1.1 d3-hierarchy@3.1.3

# Build and types
npm install -D typescript@~6.0.3 @types/node@^22 @types/react@^19.3 @types/react-dom@^19.3 \
  @types/d3-hierarchy@3.1.7 tailwindcss@4.3.5 @tailwindcss/postcss@4.3.5 postcss@^8.5

# Tests
npm install -D vitest@5.1.2 vite@^8.4 @vitejs/plugin-react@6.4.0 jsdom@~29.1.1 \
  @testing-library/react@16.3.3 @testing-library/dom@10.4.2
```

Write `package.json` by hand or with these commands. **Do not scaffold with `create-next-app --yes`:** its recommended defaults include ESLint and Cache Components, and Cache Components is not supported with static export.

Commit `package-lock.json`; the Dockerfile uses `npm ci` when it exists.

## Required Configuration

### `next.config.ts`: export in production, proxy in development

`rewrites` is unsupported with `output: 'export'`, so switch on the phase.

```ts
import type { NextConfig } from "next";
import { PHASE_DEVELOPMENT_SERVER } from "next/constants";

export default function config(phase: string): NextConfig {
  const shared: NextConfig = {
    agentRules: false,
    experimental: { agentUpgrade: false },
  };
  if (phase === PHASE_DEVELOPMENT_SERVER) {
    return {
      ...shared,
      compress: false, // without this, SSE is gzip-buffered and no events arrive
      rewrites: async () => [
        { source: "/api/:path*", destination: "http://127.0.0.1:8000/api/:path*" },
      ],
    };
  }
  return { ...shared, output: "export" };
}
```

Both points were reproduced against a fake SSE server (HIGH):
- With default compression, the proxied stream returned `content-encoding: gzip` and delivered zero events in 5 seconds. With `compress: false`, events arrived every 500ms.
- `next dev` writes an `AGENTS.md` (instructions aimed at coding agents) into the project. `agentRules: false` alone is not enough; `experimental.agentUpgrade: false` is also required. With both set, no file was written.

No `NEXT_PUBLIC_API_BASE` and no CORS: all code calls relative `/api/...` paths in both modes. No `images`, `trailingSlash` or `basePath` settings are needed.

### `postcss.config.mjs` and theme

```js
export default { plugins: { "@tailwindcss/postcss": {} } };
```

```css
@import "tailwindcss";
@theme {
  --color-accent: #ecad0a;
  --color-primary: #209dd7;
  --color-secondary: #753991;
  --color-bg: #0d1117;
}
```

### `vitest.config.mts`

```ts
import { defineConfig } from "vitest/config";
import react from "@vitejs/plugin-react";

export default defineConfig({
  plugins: [react()],
  resolve: { tsconfigPaths: true },
  test: { environment: "jsdom" },
});
```

`next build` type-checks everything `tsconfig.json` includes, **test files too**, so a type error in a test fails the Docker build. The first build also edits `tsconfig.json` (adds `allowJs`); commit the result.

## The Open Choices

### Heatmap: custom SVG with `d3-hierarchy`, not Recharts Treemap

- Recharts 3.11.3 brings 10 direct dependencies (including Redux Toolkit and react-redux) plus a `react-is` peer, to draw one treemap.
- Its animation defaults to 1500ms, longer than the 500ms tick.
- The test contract needs `data-testid` and `data-pnl-percent` on each cell with an exact fill. With your own SVG that is one `<g>` and one `<rect fill="rgb(...)">`.
- `treemapResquarify` keeps cell adjacency stable as weights change, so cells do not jump on every tick. Reuse the same root/layout state between renders, or the stability is lost; rebuild only when the set of tickers changes.
- Do not put a CSS `transition` on `fill`. The spec reads the computed fill and compares it with `data-pnl-percent` within 3 per channel; a mid-transition value can fail. Put glow and gradient on a separate overlay (MEDIUM, inferred from the spec).

### Animation: CSS only, no motion library

- Price flash: a `@keyframes` fade on an absolutely positioned overlay, re-mounted with a `key` that changes per price change. No timers or class removal. Keep the `price-{TICKER}` text node itself stable.
- Animate `opacity` and `transform` only. Animating `box-shadow`, `filter` or `backdrop-filter` across 10+ rows every 500ms risks jank.
- Honor `prefers-reduced-motion`.
- `motion` 15 would add weight for effects that are out of scope (no load entrance or trade-fill effects).

### Client state: one Zustand store

- Store: latest quote per ticker, history per ticker (cap 1,000), connection status, selected ticker, portfolio.
- Select primitives or stable references (`s => s.quotes[ticker]`). In v5 a selector returning a new object or array each call can loop; use separate selectors or `useShallow`, and do not `.map()` inside a selector.
- Feed charts with `useStore.subscribe(...)` and `series.update()`, not React re-renders.
- No SWR or TanStack Query: a few `fetch` calls with explicit refetch triggers (PLAN.md §10) are enough.
- SSE: native `EventSource`, no wrapper library. `06-sse-resilience.spec.ts` closes the stream (`readyState === CLOSED`), where the browser does not retry, so **the app must open a new `EventSource` itself** after a delay. Construct it at runtime (not a captured reference) so the spec's override applies.

### Charts: Lightweight Charts v5 specifics

- v5 API: `chart.addSeries(AreaSeries, opts)`; `addAreaSeries` no longer exists. Use `autoSize: true` and call `chart.remove()` in the effect cleanup.
- `setData` once, then `update()` per tick. Do not call `setData` on every tick.
- Times are UTC **seconds** and must be strictly ascending. Ticks arrive twice a second and snapshot timestamps have millisecond precision (a trade can land in the same second as another), so floor to seconds and keep the last value per second. `data-points` on `pnl-chart` still reports the snapshot count.
- Time axis shows UTC by default; add `localization.timeFormatter` and `timeScale.tickMarkFormatter` if local time is wanted.
- Cinematic options available without extra packages: area gradient (`topColor`/`bottomColor`), `lastPriceAnimation`.
- Licence requires TradingView attribution. Leave `layout.attributionLogo` at its default `true`.
- Browser only: create charts inside `useEffect` in a `'use client'` component.

### Sparklines: hand-written inline SVG

One `<svg>` with a `<polyline>`, `preserveAspectRatio="none"` and `vectorEffect="non-scaling-stroke"`. Scale points with a small pure function and unit-test it.

### Keyboard shortcuts: one `keydown` hook, no library

The set is small (move through tickers, trade, jump to chat). One `window` listener in a hook, with the key-to-action mapping as a pure, tested function. Required guards: ignore when the target is an input or textarea (except `Escape`/`Enter`), when `ctrlKey`/`metaKey`/`altKey` is set, when `isComposing` is true, and ignore `repeat` for trade keys so a held key cannot place many orders.

### Fonts and small things

- `next/font/google` self-hosts fonts into the export; the browser makes no request to Google. The build needs network access to fetch them (use `next/font/local` if offline builds matter). Use `tabular-nums` so prices do not shift width.
- Tabs, icons, class joining: hand-written ARIA tabs, inline SVG, template strings.

## Alternatives Considered

| Recommended | Alternative | When to Use Alternative |
|-------------|-------------|-------------------------|
| Custom SVG + `d3-hierarchy` | Recharts `Treemap` `3.11.3` | If Recharts were also used for other charts; it is not. If chosen, set `isAnimationActive={false}`, render cells through `content`, and add `react-is@19.3.1` |
| `d3-hierarchy` | Hand-written squarify (about 50 lines) | If zero dependencies outranks stable resquarify layout |
| `zustand` | `useSyncExternalStore` store (about 25 lines) | If zero dependencies is a hard rule; you then own selector and subscription correctness |
| CSS keyframes | Web Animations API (`element.animate`) | If flashes are driven imperatively from the store subscription |
| `keydown` hook | `react-hotkeys-hook` `5.4.0` | If shortcuts grow into scopes or chords |
| TypeScript `~6.0.3` | TypeScript `^7` | No ESLint ever and you want the newest compiler; Next 16.5 uses it via the `tsc` CLI |
| `jsdom` | `happy-dom` `21.0.4` | If test startup time matters; less complete DOM |

## What NOT to Use

| Avoid | Why | Use Instead |
|-------|-----|-------------|
| `jsdom` latest (31.x) | Engine range excludes local Node 24.13.0 | `jsdom@~29.1.1` |
| `create-next-app --yes` | Enables Cache Components, unsupported with export | Manual setup |
| Route handlers, Server Actions, `proxy.ts`, default `next/image` loader | Not available in a static export | Call FastAPI from client components |
| `next lint` | Removed in Next 16 | No linter, or the ESLint CLI |
| `motion` / `framer-motion` | Not needed for flash and glow | CSS |
| `socket.io`, SSE wrapper libraries | Backend is plain SSE; tests override `window.EventSource` | Native `EventSource` |
| UI kits (Radix, shadcn, MUI), `clsx`, `tailwind-merge`, icon packs | Little to gain on one screen; kits push a generic look | Hand-written components |
| A directory named `lib/` (or `build/`, `dist/`) | The root `.gitignore` (Python section) ignores `lib/` at any depth. Verified: `git check-ignore` matches `frontend/src/lib/x.ts`, so the files would silently never be committed or reach a clean clone | `frontend/src/utils/`, or add a negation to `.gitignore` |

## Version Compatibility

| Package A | Compatible With | Notes |
|-----------|-----------------|-------|
| `next@16.5.3` | `react@19.3.1`, Node `>=20.9` | Build verified on Node 24.13 and in `node:22-slim` |
| `next@16.5.3` | `typescript@6.0.3` or `^7` | 7 only via the CLI checker |
| `eslint-config-next@16.5.3` (if added) | `typescript <6.1.0`, `eslint >=9` | Blocks TS 7 |
| `vitest@5.1.2` | `vite ^6.4 \|\| ^7 \|\| ^8`, Node `^22.12 \|\| ^24` | |
| `@vitejs/plugin-react@6.4.0` | `vite ^8` | |
| `jsdom@29.1.1` | Node `^22.13 \|\| >=24` | |
| `tailwindcss@4.3.5` | `@tailwindcss/postcss@4.3.5` | Keep versions equal |

## Sources

- npm registry (`registry.npmjs.org`), queried 2026-12-29: versions, publish dates, engines, peers, dependencies (HIGH)
- Scratch build with the pins above, including `node:22-slim` in Docker and the SSE proxy test (HIGH)
- https://nextjs.org/docs/app/guides/static-exports (updated 2026-12-02)
- https://nextjs.org/docs/app/getting-started/installation (updated 2026-12-04)
- https://nextjs.org/docs/app/api-reference/config/typescript (updated 2026-12-01)
- https://nextjs.org/docs/app/guides/testing/vitest (updated 2026-11-17)
- https://nextjs.org/docs/app/getting-started/fonts (updated 2026-12-15)
- https://tailwindcss.com/docs/installation/framework-guides/nextjs and https://tailwindcss.com/docs/compatibility
- https://tradingview.github.io/lightweight-charts/docs, `/docs/release-notes`, `/docs/time-zones`, and the 5.4.0 type definitions
- https://recharts.github.io/en-US/api/Treemap/
- https://d3js.org/d3-hierarchy/treemap
- https://vite.dev/config/shared-options
- https://zustand.docs.pmnd.rs/reference/migrations/migrating-to-v5 (web search summary only, LOW)
- https://raw.githubusercontent.com/nodejs/Release/main/schedule.json
- Repo: `Dockerfile`, `.gitignore`, `planning/TEAM_CONTRACTS.md`, `test/e2e/`

---
*Stack research for: FinAlly frontend rebuild*
*Researched: 2026-12-29*
