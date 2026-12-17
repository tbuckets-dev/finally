# FinAlly E2E tests (Playwright)

End-to-end tests for the scenarios in `planning/PLAN.md` §12. They drive the UI
only through the `data-testid` contract in `planning/TEAM_CONTRACTS.md`, and use
the REST API for setup and verification.

All specs share one backend, one database and one user, so they run serially in
a single worker in file order (`01-` … `06-`). Each test sets up its own
preconditions (e.g. "hold at least 1 NVDA") and asserts deltas, so the suite can
be re-run against the same server. Only `01-fresh-start` needs a freshly seeded
database (10 tickers, $10,000.00, no positions).

| Spec | Covers |
|---|---|
| `01-fresh-start` | default watchlist, $10,000 cash, connected stream, prices change, sparkline SVG, main chart selection |
| `02-watchlist` | add (normalised input) / price appears / persists / remove; invalid ticker error |
| `03-trading` | buy (cash down, position, P&L chart grows), sell (cash up, qty down), sell to zero (row removed), insufficient cash/shares errors |
| `04-portfolio-viz` | heatmap cell per position, colour follows the −5%..0..+5% red/gray/green scale, P&L chart has points, positions table |
| `05-chat` | mock "buy" → inline ok trade + AAPL position; "sell"; failed action shown with error; "add"/"remove" PYPL; no-action reply; history survives reload |
| `06-sse-resilience` | stream dropped (offline + aborted reconnects) → status leaves green → reconnects and prices resume; stream ended by server → reconnects |

The backend must run with `LLM_MOCK=true` (and without `MASSIVE_API_KEY`).

## Run with Docker Compose (recommended)

From the project root:

```bash
docker compose -f test/docker-compose.test.yml up --build --abort-on-container-exit --exit-code-from playwright
docker compose -f test/docker-compose.test.yml down -v
```

or `cd test && npm run test:compose`. The app container gets a fresh tmpfs
database each run; the HTML report is written to `test/playwright-report/`.

## Run locally against a running server

```bash
# 1. Build the frontend
cd frontend && npm install && npm run build

# 2. Start the backend with a throwaway DB (separate terminal)
cd backend
LLM_MOCK=true DB_PATH="$(mktemp -d)/e2e.db" STATIC_DIR="$PWD/../frontend/out" \
  uv run uvicorn app.main:app --port 8000

# 3. Run the tests
cd test
npm install
npx playwright install chromium
npm test                       # BASE_URL defaults to http://localhost:8000
BASE_URL=http://localhost:8001 npm test   # another server
npx playwright test e2e/05-chat.spec.ts   # one file
npm run report                 # open the last HTML report
```

Against a database that is not freshly seeded, set `E2E_ALLOW_DIRTY_DB=1` to
relax the absolute checks in `01-fresh-start` (exact cash, exactly 10 rows,
no positions).
