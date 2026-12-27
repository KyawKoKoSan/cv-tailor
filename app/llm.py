"""Hosted LLM client for schema-constrained extraction."""

from __future__ import annotations

import asyncio
import logging
import os
import sqlite3
import time
from collections.abc import Iterable
from decimal import Decimal, InvalidOperation

from openai import AsyncOpenAI
from openai.types.chat import ChatCompletion, ChatCompletionMessageParam
from pydantic import BaseModel

from app.usage.schemas import LLMOperation, UsageOutcome
from app.usage.store import record_usage_event

logger = logging.getLogger(__name__)


class LLMConfigurationError(RuntimeError):
    """The hosted model is not configured."""


class LLMOutputError(RuntimeError):
    """The hosted model did not return a valid structured response."""


def configured_model() -> str:
    return os.environ.get("LLM_MODEL", "gpt-4.1-mini").strip()


async def complete[T: BaseModel](
    messages: Iterable[ChatCompletionMessageParam],
    schema: type[T],
    *,
    operation: LLMOperation,
) -> T:
    """Call a configured OpenAI-compatible endpoint and parse its structured response."""
    api_key = os.environ.get("LLM_API_KEY", "").strip()
    model = configured_model()
    if not api_key or not model:
        raise LLMConfigurationError(
            "Set LLM_API_KEY and LLM_MODEL before using model-powered features."
        )
    input_rate = _configured_cost_rate("LLM_INPUT_COST_PER_1M_TOKENS_USD")
    output_rate = _configured_cost_rate("LLM_OUTPUT_COST_PER_1M_TOKENS_USD")

    base_url = os.environ.get("LLM_BASE_URL", "").strip()
    response: ChatCompletion | None = None
    outcome: UsageOutcome = "error"
    error_type: str | None = None
    started = time.perf_counter()
    try:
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
        outcome = "success"
        return message.parsed
    except asyncio.CancelledError:
        error_type = "CancelledError"
        raise
    except Exception as exc:
        error_type = type(exc).__name__[:100]
        raise
    finally:
        usage = response.usage if response is not None else None
        input_tokens = usage.prompt_tokens if usage is not None else None
        output_tokens = usage.completion_tokens if usage is not None else None
        estimated_cost = None
        if (
            input_tokens is not None
            and output_tokens is not None
            and input_rate is not None
            and output_rate is not None
        ):
            estimated_cost = float(
                (Decimal(input_tokens) * input_rate + Decimal(output_tokens) * output_rate)
                / Decimal(1_000_000)
            )
        try:
            record_usage_event(
                operation=operation,
                requested_model=model,
                returned_model=response.model if response is not None else None,
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                input_rate_per_million_usd=float(input_rate) if input_rate is not None else None,
                output_rate_per_million_usd=(
                    float(output_rate) if output_rate is not None else None
                ),
                estimated_cost_usd=estimated_cost,
                latency_ms=round((time.perf_counter() - started) * 1000),
                outcome=outcome,
                error_type=error_type,
            )
        except sqlite3.Error:
            logger.exception("Could not persist LLM usage event")


def _configured_cost_rate(name: str) -> Decimal | None:
    value = os.environ.get(name, "").strip()
    if not value:
        return None
    try:
        rate = Decimal(value)
    except InvalidOperation:
        logger.warning("%s is not a valid USD rate; cost estimates are unavailable.", name)
        return None
    if not rate.is_finite() or rate < 0:
        logger.warning("%s is not a valid USD rate; cost estimates are unavailable.", name)
        return None
    return rate
