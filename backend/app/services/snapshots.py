"""Portfolio snapshots: one at startup, then every `interval` seconds (PLAN.md §7)."""

from __future__ import annotations

import asyncio
import logging

from app import db
from app.market import PriceCache

from .portfolio import total_value

logger = logging.getLogger(__name__)


def record_snapshot(cache: PriceCache) -> None:
    db.record_snapshot(total_value(cache))


async def _snapshot_loop(cache: PriceCache, interval: float) -> None:
    while True:
        await asyncio.sleep(interval)
        try:
            record_snapshot(cache)
        except Exception:  # keep the task alive; one failed iteration is not fatal
            logger.exception("Portfolio snapshot failed")


def start_snapshot_task(cache: PriceCache, interval: float = 30.0) -> asyncio.Task:
    """Record a snapshot now, then start the periodic background task.

    Must be called from a running event loop. Cancel the returned task on shutdown.
    """
    try:
        record_snapshot(cache)
    except Exception:
        logger.exception("Initial portfolio snapshot failed")
    return asyncio.create_task(_snapshot_loop(cache, interval), name="portfolio-snapshots")
