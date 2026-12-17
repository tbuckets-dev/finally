"""POST/GET /api/chat route shapes (mock mode, minimal app with real db + services)."""

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from app.routes.chat import router


@pytest.fixture
async def client(tracker, cache, monkeypatch):
    monkeypatch.setenv("LLM_MOCK", "true")
    app = FastAPI()
    app.include_router(router)
    app.state.tracker = tracker
    app.state.cache = cache
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        yield c


async def test_post_chat_shape(client):
    r = await client.post("/api/chat", json={"message": "buy please"})
    assert r.status_code == 200
    body = r.json()
    assert set(body) == {"id", "role", "content", "created_at", "actions"}
    assert body["role"] == "assistant"
    assert body["created_at"].endswith("Z")
    assert body["actions"] == {
        "watchlist_changes": [],
        "trades": [{"ticker": "AAPL", "side": "buy", "quantity": 1, "status": "ok",
                    "price": 100.0, "error": None}],
    }


async def test_post_chat_failed_action_still_200(client):
    r = await client.post("/api/chat", json={"message": "sell"})  # nothing held
    assert r.status_code == 200
    t = r.json()["actions"]["trades"][0]
    assert t["status"] == "failed" and t["price"] is None and t["error"]


@pytest.mark.parametrize("body", [{}, {"message": ""}, {"message": "   "}, {"message": 5}])
async def test_post_chat_validation(client, body):
    r = await client.post("/api/chat", json=body)
    assert r.status_code == 422


async def test_get_chat_history(client):
    await client.post("/api/chat", json={"message": "hello"})
    await client.post("/api/chat", json={"message": "add one"})
    r = await client.get("/api/chat")
    assert r.status_code == 200
    msgs = r.json()["messages"]
    assert [m["role"] for m in msgs] == ["user", "assistant", "user", "assistant"]
    assert msgs[0]["content"] == "hello" and msgs[0]["actions"] is None
    assert msgs[1]["actions"] is None
    assert msgs[3]["actions"]["watchlist_changes"][0]["ticker"] == "PYPL"
    for m in msgs:
        assert set(m) == {"id", "role", "content", "actions", "created_at"}


async def test_get_chat_limit_100(client):
    from app import db

    for i in range(120):
        db.add_chat_message("user", f"m{i}")
    msgs = (await client.get("/api/chat")).json()["messages"]
    assert len(msgs) == 100
    assert msgs[0]["content"] == "m20" and msgs[-1]["content"] == "m119"
