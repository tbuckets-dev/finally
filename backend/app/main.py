"""FastAPI application: lifespan wiring, routers, error handlers and the static frontend."""

from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager, suppress

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from app import db
from app.config import load_env, static_dir
from app.db import TradeError
from app.market import (
    InvalidTickerError,
    PriceCache,
    PriceUnavailableError,
    TickerTracker,
    UnknownTickerError,
    create_market_data_source,
    create_stream_router,
)
from app.routes import health, portfolio, watchlist
from app.routes.chat import router as chat_router
from app.services.errors import NotFoundError
from app.services.snapshots import start_snapshot_task

load_env()
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger(__name__)

BAD_REQUEST_ERRORS = (InvalidTickerError, UnknownTickerError, PriceUnavailableError, TradeError)


def _error_handler(status_code: int):
    async def handler(request: Request, exc: Exception) -> JSONResponse:
        return JSONResponse(status_code=status_code, content={"detail": str(exc)})

    return handler


def create_app() -> FastAPI:
    cache = PriceCache()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        db.init_db()  # 1. schema + seed
        tracked = set(db.watchlist_tickers()) | db.position_tickers()  # 2. tracked set
        source = create_market_data_source(cache)
        await source.start(sorted(tracked))  # 3. market data
        app.state.source = source
        app.state.tracker = TickerTracker(source, cache, is_needed=db.is_ticker_needed)
        snapshots = start_snapshot_task(cache)  # 4. initial snapshot + every 30 s
        logger.info("FinAlly started: db=%s, tracking %d tickers", db.get_db_path(), len(tracked))
        try:
            yield
        finally:
            snapshots.cancel()
            with suppress(asyncio.CancelledError, Exception):
                await snapshots
            await source.stop()

    app = FastAPI(title="FinAlly", lifespan=lifespan)
    app.state.cache = cache

    for exc_type in BAD_REQUEST_ERRORS:
        app.add_exception_handler(exc_type, _error_handler(400))
    app.add_exception_handler(NotFoundError, _error_handler(404))

    app.include_router(health.router)
    app.include_router(portfolio.router)
    app.include_router(watchlist.router)
    app.include_router(chat_router)
    app.include_router(create_stream_router(cache))

    static = static_dir()
    if static.is_dir():  # last, so /api routes take precedence
        app.mount("/", StaticFiles(directory=static, html=True), name="static")
    return app


app = create_app()
