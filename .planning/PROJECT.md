# FinAlly (Finance Ally)

## What This Is

FinAlly is an AI-powered trading workstation: live streaming prices, a simulated $10,000 portfolio, and an AI copilot that can analyze positions, place trades and manage the watchlist. It is the capstone project for an agentic AI coding course, runs from a single Docker container, and needs no login.

The backend is already built and tested. This project rebuilds the frontend from scratch as a cinematic, easy-to-operate terminal, then proves the whole app works end to end.

## Core Value

A user opens FinAlly and can immediately watch the market move, and trade on it, in an interface that looks stunning and feels effortless to operate.

## Requirements

### Validated

<!-- Inferred from existing code. 280 backend tests passed on 2026-12-29. -->

- ✓ Market data from a simulator (default) or the Massive API behind one interface, with a shared price cache — existing
- ✓ Live price stream over SSE at `/api/stream/prices`, including session open and session change % — existing
- ✓ SQLite persistence with schema and seed data created at startup — existing
- ✓ Portfolio valuation, market-order trading and portfolio value history over REST — existing
- ✓ Watchlist read, add and remove over REST — existing
- ✓ AI chat over REST with structured outputs, auto-executed actions, history and mock mode — existing
- ✓ Backend serves a static frontend export at `/` when one is present — existing

### Active

- [ ] Fresh Next.js static-export frontend covering every UI element in PLAN.md §10
- [ ] Cinematic visual design, strongest in live prices and in the charts and heatmap
- [ ] Fixed, balanced layout tuned for 1920x1080, uncramped, with no page scrolling
- [ ] Heatmap, positions and P&L share a tabbed area; watchlist, main chart, trade bar and chat stay visible
- [ ] Clicking a ticker or position anywhere fills the trade bar and updates the main chart
- [ ] Keyboard control for moving through tickers, trading and jumping to chat
- [ ] Docker image builds and the app runs through the start and stop scripts
- [ ] All six Playwright E2E specs pass against the new UI

### Out of Scope

- Restoring or consulting the old frontend in git history — deleted on purpose; its look and layout were the reason for the rebuild
- Backend hardening from the codebase audit (chat message limits, blocking database calls, etc.) — not selected; change the backend only if end-to-end verification exposes a real defect
- README and CLAUDE.md refresh — not selected for this project
- Resizable or rearrangeable panels — a fixed layout was chosen; only the chat panel collapses
- Quick-quantity shortcuts (Max, Sell all) and live cost estimates — offered, not selected
- Suggested chat prompts and other chat extras beyond PLAN.md — offered, not selected
- Orchestrated page-load entrance and special trade-fill effects — cinematic effort goes to prices, charts and the heatmap
- Accounts, multi-user support, limit orders and cloud deployment — excluded by PLAN.md

## Context

**Current state**
- The backend (`backend/app/`) is complete: market data, database, services, routes and LLM chat. CLAUDE.md understates this.
- All 24 tracked files under `frontend/` are deleted in the working tree. The deletion is intentional and was uncommitted at initialization.
- `Dockerfile`, `docker-compose.yml`, `scripts/` and `test/` exist, but the image cannot build and the E2E tests cannot run until a frontend exists.
- The codebase map is in `.planning/codebase/`.

**What was wrong with the old frontend**
- Look and polish fell short.
- The layout was too cramped and awkward to operate.

**Key references**
- `planning/PLAN.md` — product specification; §6 SSE format, §8 API, §10 frontend design, §12 testing
- `planning/TEAM_CONTRACTS.md` — runtime layout and the `data-testid` contract. Its team ownership rules describe an earlier build

## Constraints

- **Tech stack**: Next.js with TypeScript as a static export, Tailwind CSS, Lightweight Charts for the main and P&L charts, Recharts Treemap or custom SVG for the heatmap, inline SVG sparklines — set by PLAN.md §10
- **Build output**: the export must land in `frontend/out/` and call same-origin `/api/*` paths — the Dockerfile and backend rely on this
- **Visual identity**: dark theme around `#0d1117` / `#1a1a2e`, no pure black; accent yellow `#ecad0a`, blue `#209dd7`, purple `#753991` for submit buttons — PLAN.md §2
- **Test contract**: keep every `data-testid` and data attribute in TEAM_CONTRACTS.md — the existing specs are the acceptance test
- **Spec changes**: only tab clicks may be added to E2E specs, with every assertion unchanged — otherwise the acceptance test loses its value
- **Heatmap colors**: cell fills must follow the linear ±5% scale between `rgb(239,68,68)`, `rgb(75,85,99)` and `rgb(34,197,94)`, within 3 per channel — the specs check it, so glow and gradients must not alter the fill
- **Performance**: prices update about every 500ms across 10 or more tickers — effects must stay smooth
- **Responsive**: tuned for 1920x1080 first, functional down to tablet — PLAN.md §2

## Key Decisions

| Decision | Rationale | Outcome |
|----------|-----------|---------|
| Rebuild the frontend from scratch without consulting the old code | The old look and layout were the problem; avoids inheriting them | — Pending |
| Cinematic showpiece style | Built to impress; effort focused on live prices, charts and the heatmap | — Pending |
| Balanced grid with tabs for heatmap, positions and P&L | Reconciles showing everything with not feeling cramped | — Pending |
| Add tab clicks to the E2E specs | The specs expect all three tabbed views to be visible on load; the roomier layout was preferred | — Pending |
| Fixed layout | One carefully designed arrangement; avoids the scope of customization | — Pending |
| Keep the `data-testid` contract | Six existing specs become the acceptance test | — Pending |
| Leave the backend alone unless verification finds a defect | It is complete and passes its tests | — Pending |

## Evolution

This document evolves at phase transitions and milestone boundaries.

**After each phase transition** (via `/gsd-transition`):
1. Requirements invalidated? → Move to Out of Scope with reason
2. Requirements validated? → Move to Validated with phase reference
3. New requirements emerged? → Add to Active
4. Decisions to log? → Add to Key Decisions
5. "What This Is" still accurate? → Update if drifted

**After each milestone** (via `/gsd-complete-milestone`):
1. Full review of all sections
2. Core Value check — still the right priority?
3. Audit Out of Scope — reasons still valid?
4. Update Context with current state

---
*Last updated: 2026-12-29 after initialization*
