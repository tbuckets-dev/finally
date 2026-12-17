"""Chat orchestration: store, prompt, call (or mock), parse, execute, store (PLAN.md §9)."""

from __future__ import annotations

import logging

from pydantic import ValidationError

from app import db
from app.market import PriceCache, TickerTracker

from . import client
from .executor import execute_actions
from .mock import is_mock_enabled, mock_completion
from .prompt import HISTORY_LIMIT, build_messages
from .schema import LLMResponse

logger = logging.getLogger(__name__)

FALLBACK_MESSAGE = "Sorry, I couldn't process that request. Please try again."


def parse_response(raw: str) -> LLMResponse:
    """Validate the model's JSON text. Raises ValidationError on bad JSON or schema."""
    return LLMResponse.model_validate_json(raw)


async def get_llm_response(cache: PriceCache, user_message: str, history: list[dict]) -> LLMResponse | None:
    """The parsed response, or None on any LLM/timeout/parse failure (logged)."""
    try:
        if is_mock_enabled():
            raw = mock_completion(user_message)
        else:
            raw = await client.complete(build_messages(cache, history, user_message))
        return parse_response(raw)
    except ValidationError as e:
        logger.warning("LLM response failed schema validation: %s", e)
    except TimeoutError:
        logger.warning("LLM call timed out after %ss", client.TIMEOUT_SECONDS)
    except Exception:
        logger.exception("LLM call failed")
    return None


async def handle_chat(tracker: TickerTracker, cache: PriceCache, user_message: str) -> dict:
    """Run one chat turn; always returns the stored assistant message dict."""
    stored_user = db.add_chat_message("user", user_message)
    history = [
        m for m in db.get_chat_messages(HISTORY_LIMIT + 1) if m["id"] != stored_user["id"]
    ][-HISTORY_LIMIT:]

    parsed = await get_llm_response(cache, user_message, history)
    if parsed is None:
        return db.add_chat_message("assistant", FALLBACK_MESSAGE, None)

    actions = await execute_actions(tracker, cache, parsed)
    return db.add_chat_message("assistant", parsed.message, actions)
