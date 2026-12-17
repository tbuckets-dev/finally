"""LiteLLM → OpenRouter → Cerebras call with structured outputs (see the cerebras skill)."""

from __future__ import annotations

import asyncio

from .schema import LLMResponse

MODEL = "openrouter/openai/gpt-oss-120b"
EXTRA_BODY = {"provider": {"order": ["cerebras"]}}
TIMEOUT_SECONDS = 30.0


async def complete(messages: list[dict], timeout: float = TIMEOUT_SECONDS) -> str:
    """Return the raw JSON text of the model's structured response.

    Raises on any transport error, timeout or empty content; the caller handles fallback.
    """
    from litellm import acompletion  # imported lazily: litellm is slow to import

    response = await asyncio.wait_for(
        acompletion(
            model=MODEL,
            messages=messages,
            response_format=LLMResponse,
            reasoning_effort="low",
            extra_body=EXTRA_BODY,
            timeout=timeout,
        ),
        timeout=timeout,
    )
    content = response.choices[0].message.content
    if not content:
        raise ValueError("LLM returned empty content")
    return content
