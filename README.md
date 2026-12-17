# FinAlly — the Finance Ally

An AI-powered trading workstation: live-streaming prices, a simulated $10,000 portfolio, and an LLM chat assistant that can analyze your positions and place trades for you. Think Bloomberg terminal with an AI copilot.

Built entirely by coding agents as the capstone project for an agentic AI coding course.

## Status

| Component | State |
|---|---|
| Market data (simulator + Massive/Polygon.io client, SSE stream) | ✅ Complete — see `planning/MARKET_DATA_SUMMARY.md` (design: `planning/MARKET_DATA_DESIGN.md`) |
| Backend API, database, LLM chat | 🚧 Planned |
| Frontend (Next.js) | 🚧 Planned |
| Docker image, compose, start/stop scripts | ✅ Complete |
| E2E tests | 🚧 Planned |

The full specification is in [`planning/PLAN.md`](planning/PLAN.md).

## Stack

- **Backend:** FastAPI (Python, managed with `uv`), SQLite, Server-Sent Events
- **Frontend:** Next.js + TypeScript (static export), Tailwind, Lightweight Charts
- **AI:** LiteLLM → OpenRouter (Cerebras inference), structured outputs
- **Deployment:** single Docker container on port 8000

## Quick start

Requires Docker (Docker Desktop on macOS/Windows).

```bash
cp .env.example .env          # add your OPENROUTER_API_KEY (or set LLM_MOCK=true)
./scripts/start_mac.sh        # macOS/Linux; builds the image on first run, opens the browser
# Windows: .\scripts\start_windows.ps1
# open http://localhost:8000
./scripts/stop_mac.sh         # stops the container; your data is kept
```

Script options: `--build` / `-Build` forces an image rebuild, `--no-open` / `-NoOpen` skips the browser. The scripts are safe to re-run; a missing `.env` only produces a warning (chat needs the key).

Or with Compose: `docker compose up --build` (same image, port and `finally-data` volume).

Data lives in the `finally-data` Docker volume (SQLite at `/app/db/finally.db`). To reset to a fresh $10,000 portfolio: `./scripts/stop_mac.sh && docker volume rm finally-data`.

## Local development

```bash
# Backend (http://localhost:8000); loads the project-root .env
cd backend
uv sync --extra dev
uv run uvicorn app.main:app --reload

# Frontend dev server (proxies /api/* to :8000)
cd frontend
npm install
npm run dev
```

## Tests

```bash
cd backend && uv run pytest                       # backend unit tests
cd frontend && npm test                           # frontend unit tests (Vitest)
docker compose -f test/docker-compose.test.yml up --build --abort-on-container-exit   # Playwright E2E
```

The market data demo is still available: `cd backend && uv run market_data_demo.py`.

## Configuration

| Variable | Required | Purpose |
|---|---|---|
| `OPENROUTER_API_KEY` | Yes (for chat) | LLM access via OpenRouter |
| `MASSIVE_API_KEY` | No | Real market data; the built-in simulator is used if unset |
| `MASSIVE_POLL_INTERVAL` | No | Seconds between Massive polls on paid plans (default 15). The free Massive plan only provides static end-of-day prices, so the simulator is the better demo |
| `LLM_MOCK` | No | `true` for deterministic mock chat responses (testing) |
| `DB_PATH` | No | SQLite file location; defaults to `db/finally.db` locally and `/app/db/finally.db` in Docker (leave blank) |

## Project layout

```
backend/    FastAPI app (uv project) — market data lives in app/market/
frontend/   Next.js app (planned)
planning/   Specs and agent coordination docs
scripts/    Start/stop scripts (Docker)
test/       Playwright E2E tests (planned)
db/         SQLite volume mount (runtime)
```

## License

MIT — see [LICENSE](LICENSE).
