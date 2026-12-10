"""SSE generator tests (no server needed)."""

import json

import pytest
from fastapi import FastAPI

from app.market.cache import PriceCache
from app.market.stream import create_stream_router, generate_events


class FakeRequest:
    client = None

    def __init__(self, polls_before_disconnect: int):
        self._left = polls_before_disconnect

    async def is_disconnected(self) -> bool:
        self._left -= 1
        return self._left < 0


@pytest.mark.asyncio
async def test_frames_on_change_only_and_empty_after_last_removal():
    cache = PriceCache()
    cache.update("AAPL", 190.0)
    req = FakeRequest(polls_before_disconnect=4)
    gen = generate_events(cache, req, interval=0)
    assert await gen.__anext__() == "retry: 1000\n\n"
    frame = await gen.__anext__()
    assert json.loads(frame.removeprefix("data: "))["AAPL"]["session_open"] == 190.0
    cache.remove("AAPL")
    frame = await gen.__anext__()  # unchanged polls send nothing; removal sends {}
    assert frame == "data: {}\n\n"
    with pytest.raises(StopAsyncIteration):
        await gen.__anext__()


def test_router_factory_is_reusable():
    cache = PriceCache()
    for _ in range(2):
        app = FastAPI()
        app.include_router(create_stream_router(cache))
        paths = [r.path for r in app.routes if r.path == "/api/stream/prices"]
        assert len(paths) == 1


class _Req(FakeRequest):
    def __init__(self):
        super().__init__(polls_before_disconnect=0)


@pytest.mark.asyncio
async def test_endpoint_returns_event_stream():
    router = create_stream_router(PriceCache())
    endpoint = next(r.endpoint for r in router.routes if r.path == "/api/stream/prices")
    response = await endpoint(_Req())
    assert response.media_type == "text/event-stream"
    assert response.headers["cache-control"] == "no-cache"
    assert response.headers["x-accel-buffering"] == "no"
