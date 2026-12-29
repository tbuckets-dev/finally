---
last_mapped_commit: 5a2ad152c49629faaffdda106adfca36d6d66bc5
last_mapped_at: 2026-12-29
---
# External Integrations

**Analysis Date:** 2026-12-29

**Repo state:** The `frontend/` directory is absent from the working tree (uncommitted deletion of 24 tracked files; they still exist in git HEAD). Frontend-side integrations described in `planning/PLAN.md` (browser `EventSource` client, Lightweight Charts, etc.) are not present in the working tree. Only backend-side integration points that exist in code are listed as implemented.

## APIs & External Services

**Massive (formerly Polygon.io) market data REST API - optional:**
- Purpose: real stock prices when `MASSIVE_API_KEY` is set and non-blank.
- Implementation: `backend/app/market/massive_client.py` (`MassiveDataSource`), built by `backend/app/market/factory.py`.
- SDK/Client: `massive` Python package (`RESTClient`, `massive.exceptions.BadResponse`, `massive.rest.models.TickerSnapshot`, `SnapshotMarketType`).
- Auth: `MASSIVE_API_KEY` environment variable (value not recorded here).
- Modes, selected at runtime from plan entitlement:
  - `realtime`: Full Market Snapshot, one request per poll, interval `MASSIVE_POLL_INTERVAL` (default 15 s).
  - `eod`: grouped daily bars (free Basic plan, which has no snapshot access); refreshed about every 15 minutes, prices static.
- Error handling: `BadResponse` is inspected for `NOT_AUTHORIZED` (403, plan lacks data) and `NOT_FOUND` / `NOTFOUND` (404, unknown ticker). Unknown tickers map to a 400 for the user.
- Timezone handling: `America/New_York` via `zoneinfo` for market-session logic.
- Polling only (REST), not WebSocket.

**OpenRouter (LLM gateway) - used for chat:**
- Purpose: LLM responses for `POST /api/chat`, with structured JSON output.
- Implementation: `backend/app/llm/client.py` calls `litellm.acompletion` with model `openrouter/openai/gpt-oss-120b`.
- Provider routing: `extra_body={"provider": {"order": ["cerebras"]}}` pins inference to Cerebras through OpenRouter.
- Request options: `response_format=LLMResponse` (Pydantic model in `backend/app/llm/schema.py`), `reasoning_effort="low"`, timeout 30 s (`asyncio.wait_for` plus LiteLLM `timeout`).
- SDK/Client: `litellm` package (lazy import).
- Auth: `OPENROUTER_API_KEY` environment variable, consumed by LiteLLM; the repo does not read it directly.
- Failure path: any exception, timeout, empty content, or schema validation failure is logged and produces a friendly assistant reply with no actions (`backend/app/llm/service.py`).
- Mock mode: `LLM_MOCK=true` bypasses OpenRouter entirely; deterministic replies come from `backend/app/llm/mock.py` (no network call, no key needed).
- Prompt construction: `backend/app/llm/prompt.py` (portfolio context from `app.services.portfolio`, last 20 messages from `chat_messages`).
- Project skill reference for the call pattern: `.claude/skills/cerebras/SKILL.md`.

**Cerebras inference - indirect:**
- Reached only through OpenRouter's provider routing above; there is no direct Cerebras SDK or key in the repo.

**Not integrated:** No other LLM providers, payment, email, analytics, or messaging services appear in `backend/`, `scripts/`, `Dockerfile`, or `docker-compose.yml`.

## Data Storage

**Databases:**
- SQLite (single file), via Python's built-in `sqlite3`.
  - Location: `DB_PATH`; default `<project root>/db/finally.db` locally; `/app/db/finally.db` in the container.
  - Client: none (no ORM). Connection and transaction helpers in `backend/app/db/connection.py`; DDL in `backend/app/db/schema.py`; repository functions in `backend/app/db/repository.py`.
  - Tables: `users_profile`, `watchlist`, `positions`, `trades`, `portfolio_snapshots`, `chat_messages` (all single-user, `user_id` defaults to `"default"`).
  - Initialization: `init_db()` runs at FastAPI lifespan start; creates schema and seeds the default user and ten watchlist tickers when missing.
  - Pragmas: `foreign_keys = ON`, `busy_timeout = 30000`; writes use `BEGIN IMMEDIATE`.
  - Persistence: Docker named volume `finally-data` mounted at `/app/db` (`docker-compose.yml`, `scripts/start_*`). E2E uses a tmpfs mount (`test/docker-compose.test.yml`).

**File Storage:**
- Local filesystem only. Static frontend files are read from `STATIC_DIR` (default `backend/static`, `/app/static` in the container) when that directory exists.

**Caching:**
- In-process only. `PriceCache` (`backend/app/market/cache.py`) is a thread-safe in-memory store of latest prices, with version-based change detection for SSE. No Redis or external cache.

## Authentication & Identity

**Auth Provider:**
- None. The application has no login or user accounts; all data belongs to the hardcoded user `"default"` (`backend/app/db/schema.py`).
- The OpenRouter and Massive keys are server-side secrets supplied by environment variables only.
- Security note from `planning/PLAN.md`: a public deployment would expose `/api/chat` and spend the OpenRouter key without authentication. No auth or rate-limit layer exists in the code.

## Real-time Streaming

**Server-Sent Events (server to browser):**
- Endpoint: `GET /api/stream/prices`, registered by `create_stream_router` in `backend/app/market/stream.py` with `media_type="text/event-stream"`.
- Protocol: first frame `retry: 1000`, then `data:` frames whenever the cache version changes (checked about every 500 ms).
- Consumer: none in the working tree (the browser `EventSource` client belongs to the absent frontend).

## Monitoring & Observability

**Error Tracking:**
- None. No Sentry or similar SDK is present.

**Logs:**
- Python `logging` configured in `backend/app/main.py` with `logging.basicConfig(level=INFO)` to stderr. LLM failures and market-data source selection are logged.

**Health:**
- `GET /api/health` (`backend/app/routes/health.py`) used by the Dockerfile `HEALTHCHECK` (`python -c urllib.request` against `http://127.0.0.1:8000/api/health`) and by the E2E compose healthcheck.

## CI/CD & Deployment

**Hosting:**
- Not configured in the repo. Local Docker via `scripts/start_mac.sh`, `scripts/start_windows.ps1` (and stop scripts), or `docker compose up --build`.
- `planning/PLAN.md` names AWS App Runner, Render, or any container platform as targets; no config for them exists (no `deploy/` directory, no Terraform).

**Container registry:**
- Base images: `python:3.12-slim`, `node:22-slim` (frontend stage), `ghcr.io/astral-sh/uv:0.12` (uv binary copy), `mcr.microsoft.com/playwright:v1.66.0-noble` (E2E runner only).

**CI Pipeline:**
- GitHub Actions, two workflows in `.github/workflows/`:
  - `claude.yml` - runs `anthropics/claude-code-action@v1` on `@claude` mentions in issues, PR comments, and reviews. Uses secret `CLAUDE_CODE_OAUTH_TOKEN`.
  - `claude-code-review.yml` - runs `anthropics/claude-code-action@v1` with the `code-review` plugin on every PR open, sync, or ready event. Uses secret `CLAUDE_CODE_OAUTH_TOKEN`.
- No test, lint, or build workflow is present; Python and E2E tests are not run in GitHub Actions.

## Environment Configuration

**Required env vars (names only):**
- `OPENROUTER_API_KEY` - needed for real chat (not needed when `LLM_MOCK=true`).

**Optional env vars:**
- `MASSIVE_API_KEY`, `MASSIVE_POLL_INTERVAL`, `LLM_MOCK`, `DB_PATH`, `STATIC_DIR` (see STACK.md Configuration).
- `BASE_URL` for E2E tests.

**Secrets location:**
- `.env` at the project root (gitignored), loaded by `backend/app/config.py` locally or passed to Docker via `--env-file` / compose `env_file:`. `.env.example` is the committed template. Values are not recorded in this document.
- GitHub secret `CLAUDE_CODE_OAUTH_TOKEN` for the workflows above.

## Webhooks & Callbacks

**Incoming:**
- None. No webhook endpoints. The only inbound HTTP routes are under `/api` (`/api/health`, `/api/portfolio*`, `/api/watchlist*`, `/api/chat`, `/api/stream/prices`), all user-driven.

**Outgoing:**
- None from the application code. Outbound calls are limited to the Massive REST API (when configured) and OpenRouter via LiteLLM (when not in mock mode).

---

*Integration audit: 2026-12-29*
