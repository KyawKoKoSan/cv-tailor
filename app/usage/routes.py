"""Read-only API for model usage summaries."""

from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query

from app.usage.schemas import UsageSummaryResponse
from app.usage.store import get_usage_summary

router = APIRouter(prefix="/usage", tags=["LLM usage"])


@router.get(
    "",
    response_model=UsageSummaryResponse,
    summary="Summarize model usage, cost estimates, latency, and outcomes",
)
async def read_usage_summary(
    since: Annotated[
        datetime | None,
        Query(description="Inclusive ISO-8601 timestamp"),
    ] = None,
    until: Annotated[
        datetime | None,
        Query(description="Inclusive ISO-8601 timestamp"),
    ] = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
) -> UsageSummaryResponse:
    """Return usage metadata only; CV, job, prompt, and response text are not included."""
    normalized_since = _normalize_timestamp(since, "since")
    normalized_until = _normalize_timestamp(until, "until")
    if normalized_since is not None and normalized_until is not None:
        if normalized_since > normalized_until:
            raise HTTPException(status_code=422, detail="'since' must be earlier than 'until'.")
    return get_usage_summary(since=normalized_since, until=normalized_until, limit=limit)


def _normalize_timestamp(value: datetime | None, name: str) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None or value.utcoffset() is None:
        raise HTTPException(
            status_code=422,
            detail=f"'{name}' must include a timezone, for example +00:00.",
        )
    return value.astimezone(UTC)
