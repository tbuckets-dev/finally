"""Portfolio routes (PLAN.md §8)."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from app import db
from app.services.portfolio import compute_portfolio
from app.services.trading import execute_trade

router = APIRouter(prefix="/api/portfolio", tags=["portfolio"])


class TradeRequest(BaseModel):
    ticker: str
    side: Literal["buy", "sell"]
    quantity: float = Field(gt=0)


@router.get("")
async def get_portfolio(request: Request) -> dict:
    return compute_portfolio(request.app.state.cache)


@router.post("/trade")
async def trade(body: TradeRequest, request: Request) -> dict:
    state = request.app.state
    return await execute_trade(state.tracker, state.cache, body.ticker, body.side, body.quantity)


@router.get("/history")
async def history() -> dict:
    return {"snapshots": db.get_snapshots(1000)}
