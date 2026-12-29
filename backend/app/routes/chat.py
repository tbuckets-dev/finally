"""POST /api/chat and GET /api/chat (PLAN.md §8–9)."""

from __future__ import annotations

from fastapi import APIRouter, Request
from pydantic import BaseModel, field_validator

from app import db
from app.llm import handle_chat

router = APIRouter()

HISTORY_PAGE = 100


class ChatRequest(BaseModel):
    message: str

    @field_validator("message")
    @classmethod
    def _non_empty(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("message must not be empty")
        return v


@router.post("/api/chat")
async def post_chat(body: ChatRequest, request: Request) -> dict:
    state = request.app.state
    return await handle_chat(state.tracker, state.cache, body.message)


@router.get("/api/chat")
async def get_chat() -> dict:
    return {"messages": db.get_chat_messages(HISTORY_PAGE)}
