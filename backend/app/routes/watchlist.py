"""Watchlist routes (PLAN.md §8)."""

from __future__ import annotations

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel

from app import db
from app.services.watchlist import add_ticker, remove_ticker

router = APIRouter(prefix="/api/watchlist", tags=["watchlist"])


class TickerRequest(BaseModel):
    ticker: str


@router.get("")
async def get_watchlist() -> dict:
    return {"tickers": db.watchlist_tickers()}


@router.post("", status_code=201)
async def add_to_watchlist(body: TickerRequest, request: Request, response: Response) -> dict:
    ticker, created = await add_ticker(request.app.state.tracker, body.ticker)
    if not created:
        response.status_code = 200
    return {"ticker": ticker}


@router.delete("/{ticker}", status_code=204)
async def remove_from_watchlist(ticker: str, request: Request) -> Response:
    await remove_ticker(request.app.state.tracker, ticker)
    return Response(status_code=204)
