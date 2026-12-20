"""HTTP route for explainable profile-to-job scoring."""

from fastapi import APIRouter, HTTPException, Query
from openai import OpenAIError

from app import llm
from app.jobs.store import get_latest_confirmed_job
from app.match.schemas import MatchHistoryResponse, MatchRequest, MatchResponse
from app.match.service import evaluate_and_save_match
from app.match.store import get_match_record, list_match_records
from app.profile.store import get_latest_confirmed_profile

router = APIRouter(prefix="/matches", tags=["Matches"])


@router.post(
    "",
    response_model=MatchResponse,
    summary="Score a confirmed profile against a reviewed job",
    responses={
        404: {"description": "Profile or job has no confirmed version"},
        502: {"description": "The model provider failed or returned an invalid assessment"},
        503: {"description": "The model provider is not configured"},
    },
)
async def create_match(request: MatchRequest) -> MatchResponse:
    """Assess confirmed profile evidence against the newest reviewed job criteria."""
    profile = get_latest_confirmed_profile(request.profile_id)
    if profile is None:
        raise HTTPException(
            status_code=404,
            detail="No confirmed profile version was found for this profile id.",
        )
    job = get_latest_confirmed_job(request.job_id)
    if job is None:
        raise HTTPException(
            status_code=404,
            detail="No reviewed job version was found for this job id.",
        )
    try:
        return await evaluate_and_save_match(
            profile_id=request.profile_id,
            profile_version=profile.version,
            profile=profile.profile,
            job_id=request.job_id,
            job_version=job.version,
            job=job.job,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except llm.LLMConfigurationError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except llm.LLMOutputError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    except OpenAIError as exc:
        raise HTTPException(
            status_code=502,
            detail="The model provider request failed. Check the provider configuration and retry.",
        ) from exc


@router.get("", response_model=MatchHistoryResponse)
async def read_match_history(
    profile_id: str = Query(pattern=r"^[a-f0-9]{32}$"),
    job_id: str = Query(pattern=r"^[a-f0-9]{32}$"),
) -> MatchHistoryResponse:
    profile = get_latest_confirmed_profile(profile_id)
    if profile is None:
        raise HTTPException(status_code=404, detail="No confirmed profile version was found.")
    job = get_latest_confirmed_job(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="No reviewed job version was found.")
    matches = list_match_records(profile_id, job_id)
    return MatchHistoryResponse(
        matches=[_with_staleness(match, profile.version, job.version) for match in matches]
    )


@router.get("/{match_id}", response_model=MatchResponse)
async def read_match(match_id: str) -> MatchResponse:
    match = get_match_record(match_id)
    if match is None:
        raise HTTPException(status_code=404, detail="Match record not found.")
    profile = get_latest_confirmed_profile(match.profile_id)
    job = get_latest_confirmed_job(match.job_id)
    return _with_staleness(
        match,
        profile.version if profile is not None else None,
        job.version if job is not None else None,
    )


def _with_staleness(
    match: MatchResponse,
    current_profile_version: int | None,
    current_job_version: int | None,
) -> MatchResponse:
    return match.model_copy(
        update={
            "stale": (
                current_profile_version != match.profile_version
                or current_job_version != match.job_version
            )
        }
    )
