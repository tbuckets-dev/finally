# Team Contracts: Who Owns What and How the Parts Connect

PLAN.md is the specification. This file adds the internal seams that the agent team builds against in parallel. If you need to change a signature here, edit this file **and** message every agent affected.

## Team and File Ownership

| Agent name | Role | Owns (only edit these) |
|---|---|---|
| `db` | Database Engineer | `backend/app/db/**`, `backend/tests/db/**` |
| `backend-api` | Backend API Engineer | `backend/app/main.py`, `backend/app/config.py`, `backend/app/routes/{__init__,health,portfolio,watchlist}.py`, `backend/app/services/**`, `backend/tests/api/**`, `backend/tests/services/**`, `backend/tests/conftest.py` |
| `llm` | LLM Engineer | `backend/app/llm/**`, `backend/app/routes/chat.py`, `backend/tests/llm/**` |
| `frontend` | Frontend Engineer | `frontend/**` |
| `devops` | DevOps Engineer | `Dockerfile`, `.dockerignore`, `docker-compose.yml`, `scripts/**`, `.env.example`, `.gitignore`, `db/.gitkeep` |
| `integration-tester` | Integration Tester | `test/**` (Playwright tests + `test/docker-compose.test.yml`) |

- `backend/app/market/**` is complete. Do not change it; report a needed change to the lead.
- `backend/pyproject.toml` / `uv.lock` already include `litellm`, `python-dotenv` and `pydantic`. If you need another Python dependency, message `backend-api`, who owns those files.
- Nobody commits. The lead reviews and commits.
- Found a bug in someone else's area? Message the owner with a reproduction (agent names above). Don't fix it yourself.

## Backend Module Seams

All DB functions are **synchronous** (stdlib `sqlite3`, one connection per call or a short-lived one). Do not put an `await` between reading the fill price and `db.apply_trade(...)`, so that the fill is atomic on the event loop.

### `app.db` (owner: db)

```python
init_db(path: str | Path | None = None) -> None
    # Resolve the path: arg > env DB_PATH > <project root>/db/finally.db (project root = backend/..).
    # Store it module-level, create the parent dir, the schema (PLAN.md §7) and the seed data if missing.
    # Idempotent. Tests call init_db(tmp_path / "test.db").
get_db_path() -> Path

# Watchlist
watchlist_tickers() -> list[str]                 # ordered by added_at ascending
add_to_watchlist(ticker: str) -> bool            # True if inserted, False if already present
remove_from_watchlist(ticker: str) -> bool       # True if removed, False if it wasn't there

# Portfolio
get_cash() -> float
get_positions() -> list[Position]                # dataclass: ticker, quantity, avg_cost, updated_at
position_tickers() -> set[str]
is_ticker_needed(ticker: str) -> bool            # on the watchlist OR has an open position
apply_trade(ticker: str, side: str, quantity: float, price: float) -> dict
    # One transaction. Quantity rounded to 4 dp; < 0.0001 → TradeError.
    # buy: needs cash >= qty*price, weighted avg_cost.  sell: needs held >= qty, avg_cost unchanged,
    # delete the row if remaining < 0.0001. Cash rounded to 2 dp. Appends a trades row.
    # Returns {"trade": {id, ticker, side, quantity, price, executed_at}, "cash_balance": float}
    # Raises TradeError(ValueError) with messages like:
    #   "Insufficient cash: need $1,905.20, have $1,000.00"
    #   "Insufficient shares: want 10, have 5 AAPL"
    # Does NOT record a snapshot (the service does, since it needs live prices).

# Snapshots
record_snapshot(total_value: float) -> None
get_snapshots(limit: int = 1000) -> list[dict]   # [{"recorded_at", "total_value"}], the most recent `limit`, oldest first

# Chat
add_chat_message(role: str, content: str, actions: dict | None = None) -> dict
    # returns {"id", "role", "content", "actions", "created_at"}  (actions stored as JSON text, returned as dict/None)
get_chat_messages(limit: int = 100) -> list[dict]  # the most recent `limit`, oldest first, same shape

class TradeError(ValueError)
```

All timestamps are ISO 8601 UTC with a `Z` suffix (e.g. `2026-11-23T14:30:00Z`). All queries filter `user_id = 'default'`.

### `app.services` (owner: backend-api)

```python
# app/services/errors.py
class NotFoundError(Exception)        # → 404

# app/services/trading.py
async def execute_trade(tracker, cache, raw_ticker: str, side: str, quantity: float) -> dict
    # normalize_ticker → tracker.price_for_trade → db.apply_trade → db.record_snapshot(total)
    # finally: await tracker.release(ticker).  Returns the db.apply_trade dict (§8 trade response).
    # Raises InvalidTickerError / UnknownTickerError / PriceUnavailableError / TradeError.

# app/services/watchlist.py
async def add_ticker(tracker, raw_ticker: str) -> tuple[str, bool]   # (ticker, created)
async def remove_ticker(tracker, raw_ticker: str) -> str             # raises NotFoundError

# app/services/portfolio.py
def compute_portfolio(cache) -> dict   # exact GET /api/portfolio shape (PLAN.md §8)
def total_value(cache) -> float

# app/services/snapshots.py
def start_snapshot_task(cache, interval: float = 30.0) -> asyncio.Task  # records one immediately
```

`main.py` registers exception handlers: `InvalidTickerError`, `UnknownTickerError`, `PriceUnavailableError` and `TradeError` → 400, `NotFoundError` → 404, all as `{"detail": str(e)}`.

### App wiring (owner: backend-api)

- `app/main.py` exposes `create_app()` and module-level `app = create_app()`; run with `uvicorn app.main:app`.
- `app.state.cache` (`PriceCache`), `app.state.source`, `app.state.tracker` (`TickerTracker`) are set up in the lifespan per PLAN.md §3 and `MARKET_DATA_DESIGN.md` §14.1.
- Loads the project-root `.env` with python-dotenv (`override=False`) when it exists.
- Routers: health, portfolio, watchlist, stream (`create_stream_router(cache)`), and `from app.routes.chat import router as chat_router`.
- Static files: `StaticFiles(directory=STATIC_DIR, html=True)` mounted at `/` **last**, only if the directory exists. `STATIC_DIR` comes from the env, defaulting to `backend/static`.

### Chat (owner: llm)

- `app/routes/chat.py` exports `router = APIRouter()` with `POST /api/chat` and `GET /api/chat` (PLAN.md §8–9). Gets `tracker` / `cache` from `request.app.state`.
- `app/llm/`: structured-output schema (pydantic), prompt building (portfolio context via `services.portfolio.compute_portfolio`, watchlist with live prices, the last 20 messages), the LiteLLM call (see the `cerebras` skill in `.claude/skills/cerebras/SKILL.md`), mock mode (`LLM_MOCK=true`), and action execution through `services.watchlist.add_ticker/remove_ticker` and `services.trading.execute_trade` (watchlist first, then trades, each independent; exceptions become `status: "failed"`).
- 30 s timeout; on any LLM/parse failure: no actions, the friendly fallback message, stored with `actions: null`, still `200`.

## Runtime Layout (owners: devops, backend-api, frontend)

- The frontend builds a static export to `frontend/out/`. In Docker it is copied to `/app/static`; the backend lives at `/app` (so `/app/app/main.py`) with `ENV STATIC_DIR=/app/static DB_PATH=/app/db/finally.db`.
- CMD: `uvicorn app.main:app --host 0.0.0.0 --port 8000` (via the uv venv).
- Local dev: the backend runs on :8000 (`cd backend && uv run uvicorn app.main:app --reload`); the frontend dev server proxies `/api/*` to `http://localhost:8000` (a dev-only rewrite, or `NEXT_PUBLIC_API_BASE`; the production build must use same-origin relative `/api` paths).

## Frontend `data-testid` Contract (owners: frontend, integration-tester)

| Element | `data-testid` | Notes |
|---|---|---|
| Header total value | `header-total-value` | |
| Header cash | `header-cash` | formatted like `$10,000.00` |
| Connection dot | `connection-status` | attribute `data-status="connected|reconnecting|disconnected"` |
| Watchlist row | `watchlist-row-{TICKER}` | clicking it selects the ticker for the main chart |
| Watchlist price | `price-{TICKER}` | `—` until the first price arrives |
| Watchlist change % | `change-{TICKER}` | |
| Sparkline | `sparkline-{TICKER}` | an `<svg>` |
| Add ticker input / button | `watchlist-add-input` / `watchlist-add-button` | |
| Remove ticker | `watchlist-remove-{TICKER}` | |
| Watchlist error | `watchlist-error` | |
| Main chart | `main-chart` | attribute `data-ticker="{TICKER}"` |
| Trade bar | `trade-ticker`, `trade-quantity`, `trade-buy`, `trade-sell`, `trade-error` | |
| Positions table | `positions-table`; rows `position-row-{TICKER}`; qty cell `position-qty-{TICKER}` | |
| Heatmap | `heatmap`; cells `heatmap-cell-{TICKER}` | cell attribute `data-pnl-percent`, fill colour inline/computed |
| P&L chart | `pnl-chart` | attribute `data-points="{n}"` (number of snapshots) |
| Chat panel | `chat-panel`, `chat-input`, `chat-send`, `chat-loading` | |
| Chat message | `chat-message` | attribute `data-role="user|assistant"` |
| Chat action | `chat-action` | attributes `data-status="ok|failed"`, `data-kind="trade|watchlist"` |
