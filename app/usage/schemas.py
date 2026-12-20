"""Schemas for aggregated LLM usage metrics."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel

LLMOperation = Literal[
    "profile_extraction",
    "job_extraction",
    "cv_drafting",
    "match_scoring",
    "claim_verification",
]
UsageOutcome = Literal["success", "error"]


class UsageEventResponse(BaseModel):
    usage_id: int
    operation: LLMOperation
    requested_model: str
    returned_model: str | None
    input_tokens: int | None
    output_tokens: int | None
    input_rate_per_million_usd: float | None
    output_rate_per_million_usd: float | None
    estimated_cost_usd: float | None
    latency_ms: int
    outcome: UsageOutcome
    error_type: str | None
    created_at: datetime


class UsageAggregate(BaseModel):
    operation: LLMOperation
    model: str
    calls: int
    successful_calls: int
    failed_calls: int
    input_tokens: int | None
    output_tokens: int | None
    token_usage_calls: int
    estimated_cost_usd: float | None
    priced_calls: int
    average_latency_ms: float | None


class UsageSummaryResponse(BaseModel):
    since: datetime | None
    until: datetime | None
    calls: int
    successful_calls: int
    failed_calls: int
    input_tokens: int | None
    output_tokens: int | None
    token_usage_calls: int
    estimated_cost_usd: float | None
    priced_calls: int
    average_latency_ms: float | None
    by_operation: list[UsageAggregate]
    recent_calls: list[UsageEventResponse]
