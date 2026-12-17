"""Hosted LLM client for schema-constrained extraction."""

from __future__ import annotations

import os
from collections.abc import Iterable

from openai import AsyncOpenAI
from openai.types.chat import ChatCompletionMessageParam
from pydantic import BaseModel


class LLMConfigurationError(RuntimeError):
    """The hosted model is not configured."""


class LLMOutputError(RuntimeError):
    """The hosted model did not return a valid structured response."""


def configured_model() -> str:
    return os.environ.get("LLM_MODEL", "gpt-4.1-mini").strip()


async def complete[T: BaseModel](
    messages: Iterable[ChatCompletionMessageParam], schema: type[T]
) -> T:
    """Call a configured OpenAI-compatible endpoint and parse its structured response."""
    api_key = os.environ.get("LLM_API_KEY", "").strip()
    model = configured_model()
    if not api_key or not model:
        raise LLMConfigurationError("Set LLM_API_KEY and LLM_MODEL before extracting a profile.")

    base_url = os.environ.get("LLM_BASE_URL", "").strip()
    async with AsyncOpenAI(
        api_key=api_key,
        base_url=base_url or None,
        max_retries=0,
        timeout=90.0,
    ) as client:
        response = await client.beta.chat.completions.parse(
            model=model,
            messages=list(messages),
            response_format=schema,
            max_completion_tokens=6000,
        )

    message = response.choices[0].message
    if message.refusal:
        raise LLMOutputError("The model refused to process this document.")
    if message.parsed is None:
        raise LLMOutputError("The model returned no structured profile.")
    return message.parsed
