# FinAlly — the Finance Ally

An AI-powered trading workstation: live-streaming prices, a simulated $10,000 portfolio, and an LLM chat assistant that can analyze your positions and place trades for you. Think Bloomberg terminal with an AI copilot.

Built entirely by coding agents as the capstone project for an agentic AI coding course.

## Status

| Component | State |
|---|---|
| Market data (simulator + Massive/Polygon.io client, SSE stream) | ✅ Complete — see `planning/MARKET_DATA_SUMMARY.md` (design: `planning/MARKET_DATA_DESIGN.md`) |
| Backend API, database, LLM chat | 🚧 Planned |
| Frontend (Next.js) | 🚧 Planned |
| Docker, start scripts, E2E tests | 🚧 Planned |

The full specification is in [`planning/PLAN.md`](planning/PLAN.md).

## Stack

- **Backend:** FastAPI (Python, managed with `uv`), SQLite, Server-Sent Events
- **Frontend:** Next.js + TypeScript (static export), Tailwind, Lightweight Charts
- **AI:** LiteLLM → OpenRouter (Cerebras inference), structured outputs
- **Deployment:** single Docker container on port 8000

## Quick start (planned)

```bash
cp .env.example .env        # add your OPENROUTER_API_KEY
./scripts/start_mac.sh      # or scripts/start_windows.ps1
# open http://localhost:8000
```

## Try what exists today

```bash
cd backend
uv sync --extra dev
uv run market_data_demo.py   # live terminal dashboard of simulated prices
uv run pytest                # market data test suite
```

## Configuration

| Variable | Required | Purpose |
|---|---|---|
| `OPENROUTER_API_KEY` | Yes (for chat) | LLM access via OpenRouter |
| `MASSIVE_API_KEY` | No | Real market data; the built-in simulator is used if unset |
| `MASSIVE_POLL_INTERVAL` | No | Seconds between Massive polls on paid plans (default 15). The free Massive plan only provides static end-of-day prices, so the simulator is the better demo |
| `LLM_MOCK` | No | `true` for deterministic mock chat responses (testing) |
| `DB_PATH` | No | SQLite file location; defaults to `db/finally.db` |

## Project layout

```
backend/    FastAPI app (uv project) — market data lives in app/market/
frontend/   Next.js app (planned)
planning/   Specs and agent coordination docs
scripts/    Start/stop scripts (planned)
test/       Playwright E2E tests (planned)
db/         SQLite volume mount (runtime)
```

## License

MIT — see [LICENSE](LICENSE).
