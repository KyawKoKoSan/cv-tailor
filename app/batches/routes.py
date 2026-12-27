"""HTTP routes for submitting and tracking background batches."""

import logging

from fastapi import APIRouter, HTTPException, Response, status
from saq import Job

from app.batches.queue import create_queue, item_timeout_seconds, max_retries
from app.batches.schemas import (
    BatchItemInput,
    BatchOperation,
    BatchResponse,
    CvDraftBatchRequest,
    JobExtractionBatchRequest,
)
from app.batches.store import (
    create_batch,
    get_batch,
    record_enqueue,
    record_enqueue_failure,
)
from app.jobs.store import get_latest_confirmed_job
from app.profile.store import get_latest_confirmed_profile

router = APIRouter(prefix="/batches", tags=["Batches"])
logger = logging.getLogger(__name__)


@router.post(
    "/job-extractions",
    response_model=BatchResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Queue extraction for multiple pasted job descriptions",
    responses={
        503: {"description": "Redis is unavailable or the batch could not be fully enqueued"},
    },
)
async def submit_job_extraction_batch(
    request: JobExtractionBatchRequest,
    response: Response,
) -> BatchResponse:
    """Persist each job description and enqueue only its item identifier."""
    return await _submit_batch(
        response=response,
        operation="job_extraction",
        items=[
            BatchItemInput(position=index, description=description.strip())
            for index, description in enumerate(request.descriptions)
        ],
    )


@router.post(
    "/cv-drafts",
    response_model=BatchResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Queue CV drafts for reviewed jobs",
    responses={
        404: {"description": "The profile or one or more reviewed jobs were not found"},
        422: {"description": "The confirmed profile has no full name"},
        503: {"description": "Redis is unavailable or the batch could not be fully enqueued"},
    },
)
async def submit_cv_draft_batch(
    request: CvDraftBatchRequest,
    response: Response,
) -> BatchResponse:
    """Queue CV drafting for a confirmed profile and reviewed job ids."""
    profile = get_latest_confirmed_profile(request.profile_id)
    if profile is None:
        raise HTTPException(status_code=404, detail="No confirmed profile version was found.")
    if profile.profile.full_name is None:
        raise HTTPException(
            status_code=422,
            detail="Add a full name to the confirmed profile before drafting a CV.",
        )
    missing_jobs = [
        job_id for job_id in request.job_ids if get_latest_confirmed_job(job_id) is None
    ]
    if missing_jobs:
        raise HTTPException(
            status_code=404,
            detail=f"No reviewed job version was found for: {', '.join(missing_jobs)}.",
        )
    return await _submit_batch(
        response=response,
        operation="cv_drafting",
        items=[
            BatchItemInput(position=index, profile_id=request.profile_id, job_id=job_id)
            for index, job_id in enumerate(request.job_ids)
        ],
    )


@router.get(
    "/{batch_id}",
    response_model=BatchResponse,
    responses={404: {"description": "Batch was not found"}},
)
async def read_batch(batch_id: str) -> BatchResponse:
    """Return batch counts and the status of each item."""
    batch = get_batch(batch_id)
    if batch is None:
        raise HTTPException(status_code=404, detail="Batch not found.")
    return batch


async def _submit_batch(
    *,
    response: Response,
    operation: BatchOperation,
    items: list[BatchItemInput],
) -> BatchResponse:
    queue = create_queue()
    try:
        batch_id = create_batch(operation, items)
        batch = get_batch(batch_id)
        if batch is None:
            raise RuntimeError("Persisted batch could not be read.")
        enqueued_item_ids: set[str] = set()
        try:
            for item in batch.items:
                task = Job(
                    function="process_batch_item",
                    kwargs={"item_id": item.item_id},
                    key=item.item_id,
                    timeout=item_timeout_seconds(),
                    # SAQ counts the first run as one of its retries.
                    retries=max_retries() + 1,
                    retry_backoff=True,
                )
                queued = await queue.enqueue(task)
                if queued is None:
                    raise RuntimeError("SAQ declined a new batch item.")
                enqueued_item_ids.add(item.item_id)
                record_enqueue(batch_id, item.item_id, queued.key)
        except Exception as exc:
            logger.exception("Batch enqueue failed for %s", batch_id)
            record_enqueue_failure(
                batch_id,
                [item.item_id for item in batch.items if item.item_id not in enqueued_item_ids],
                "The queue did not accept this batch item.",
            )
            raise HTTPException(
                status_code=503,
                detail=(
                    f"Batch {batch_id} was saved, but some items could not be queued. "
                    "Check its status; already queued items may continue processing."
                ),
            ) from exc
        response.status_code = status.HTTP_202_ACCEPTED
        result = get_batch(batch_id)
        if result is None:
            raise RuntimeError("Persisted batch could not be read after enqueue.")
        return result
    finally:
        try:
            await queue.disconnect()
        except Exception:
            logger.exception("Failed to close batch queue connection")
