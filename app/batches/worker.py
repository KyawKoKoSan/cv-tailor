"""SAQ worker tasks for background batch processing."""

from __future__ import annotations

import asyncio

from openai import OpenAIError
from saq.types import Context, SettingsDict

from app import llm
from app.batches.queue import (
    create_queue,
    max_retries,
    worker_concurrency,
)
from app.batches.store import (
    fail_item,
    finish_item,
    get_item,
    start_item,
)
from app.jobs.extract import extract_job
from app.jobs.schemas import JobSubmission
from app.jobs.store import get_job_history, get_latest_confirmed_job
from app.match.service import evaluate_and_save_match
from app.profile.store import get_latest_confirmed_profile
from app.rewrite.draft import draft_cv
from app.rewrite.schemas import DraftRequest
from app.rewrite.store import get_draft


async def process_batch_item(ctx: Context, *, item_id: str) -> None:
    """Run one persisted item; SAQ retries failures according to the job settings."""
    item = get_item(item_id)
    if item is None:
        raise ValueError("Batch item not found.")
    if item["status"] == "completed":
        return

    attempt = start_item(item_id)
    # SAQ's limit is the total number of attempts, including the first run.
    attempt_limit = ctx["job"].retries if "job" in ctx else max_retries() + 1
    try:
        planned_result_id = item["planned_result_id"]
        if item["description"] is not None:
            result_id = await _extract_job(item["description"], planned_result_id)
        else:
            result_id = await _draft_cv(item["profile_id"], item["job_id"], planned_result_id)
        finish_item(item["batch_id"], item_id, result_id=result_id)
    except (Exception, asyncio.CancelledError) as exc:
        fail_item(
            item["batch_id"],
            item_id,
            final=attempt >= attempt_limit,
            error=_public_error(exc),
        )
        raise


async def _extract_job(description: str, planned_result_id: str) -> str:
    if get_job_history(planned_result_id) is not None:
        return planned_result_id
    result = await extract_job(
        JobSubmission(description=description),
        job_id=planned_result_id,
    )
    return result.job_id


async def _draft_cv(profile_id: str, job_id: str, planned_result_id: str) -> str:
    if get_draft(planned_result_id) is not None:
        return planned_result_id
    profile = get_latest_confirmed_profile(profile_id)
    if profile is None:
        raise ValueError("No confirmed profile version was found.")
    job = get_latest_confirmed_job(job_id)
    if job is None:
        raise ValueError("No reviewed job version was found.")
    match = await evaluate_and_save_match(
        profile_id=profile_id,
        profile_version=profile.version,
        profile=profile.profile,
        job_id=job_id,
        job_version=job.version,
        job=job.job,
    )
    request = DraftRequest(profile_id=profile_id, job_id=job_id, match_id=match.match_id)
    result = await draft_cv(
        request,
        profile,
        job.job,
        job.version,
        match,
        draft_id=planned_result_id,
    )
    return result.draft_id


def _public_error(error: BaseException) -> str:
    if isinstance(error, llm.LLMConfigurationError):
        return str(error)[:500]
    if isinstance(error, llm.LLMOutputError):
        return str(error)[:500]
    if isinstance(error, OpenAIError):
        return "The model provider request failed."
    if isinstance(error, asyncio.CancelledError):
        return "Processing was interrupted; the queue will retry if attempts remain."
    if isinstance(error, ValueError):
        return str(error)[:500]
    return f"Unexpected processing error: {type(error).__name__}."


queue = create_queue()
settings: SettingsDict[Context] = {
    "queue": queue,
    "functions": [process_batch_item],
    "concurrency": worker_concurrency(),
}
