"""HTTP routes for pasted job descriptions."""

from typing import Annotated

from fastapi import APIRouter, Form, HTTPException
from openai import OpenAIError

from app import llm
from app.jobs.extract import extract_job
from app.jobs.schemas import (
    JobExtract,
    JobExtractionResponse,
    JobHistoryResponse,
    JobSubmission,
    JobVersionResponse,
)
from app.jobs.store import confirm_job, get_job_history

router = APIRouter(prefix="/jobs", tags=["Jobs"])


@router.post(
    "/extract",
    response_model=JobExtractionResponse,
    summary="Extract an evidence-backed job from pasted text",
    responses={
        422: {"description": "Job description is too short or too long"},
        502: {"description": "The model provider failed or returned invalid output"},
        503: {"description": "The model provider is not configured"},
    },
)
async def extract_pasted_job(submission: JobSubmission) -> JobExtractionResponse:
    """Extract job fields and requirements into an unconfirmed, versioned draft."""
    return await _extract_submission(submission)


@router.post(
    "/extract-form",
    response_model=JobExtractionResponse,
    summary="Extract a job from a pasted text field",
    responses={
        422: {"description": "Job description is too short or too long"},
        502: {"description": "The model provider failed or returned invalid output"},
        503: {"description": "The model provider is not configured"},
    },
)
async def extract_pasted_job_form(
    description: Annotated[
        str,
        Form(
            min_length=20,
            max_length=40_000,
            description="Paste the full job description. Quotes and newlines need no escaping.",
        ),
    ],
) -> JobExtractionResponse:
    """Accept raw pasted text without requiring JSON escaping."""
    return await _extract_submission(JobSubmission(description=description))


async def _extract_submission(submission: JobSubmission) -> JobExtractionResponse:
    try:
        return await extract_job(submission)
    except llm.LLMConfigurationError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except llm.LLMOutputError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    except OpenAIError as exc:
        raise HTTPException(
            status_code=502,
            detail="The model provider request failed. Check the provider configuration and retry.",
        ) from exc


@router.get(
    "/{job_id}",
    response_model=JobHistoryResponse,
    responses={404: {"description": "Job was not found"}},
)
async def get_job(job_id: str) -> JobHistoryResponse:
    """Return a job and its complete version history."""
    history = get_job_history(job_id)
    if history is None:
        raise HTTPException(status_code=404, detail="Job not found.")
    return history


@router.put(
    "/{job_id}/confirm",
    response_model=JobVersionResponse,
    responses={404: {"description": "Job draft was not found"}},
)
async def confirm_job_edits(job_id: str, job: JobExtract) -> JobVersionResponse:
    """Save user-reviewed job fields and requirement classifications."""
    version = confirm_job(job_id, job)
    if version is None:
        raise HTTPException(status_code=404, detail="Job draft not found.")
    return version
