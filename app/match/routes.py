"""HTTP route for explainable profile-to-job scoring."""

from fastapi import APIRouter, HTTPException

from app.jobs.store import get_latest_confirmed_job
from app.match.schemas import MatchRequest, MatchResponse
from app.match.scoring import score_match
from app.profile.store import get_latest_confirmed_profile

router = APIRouter(prefix="/matches", tags=["Matches"])


@router.post(
    "",
    response_model=MatchResponse,
    summary="Score a confirmed profile against a reviewed job",
    responses={
        404: {"description": "Profile or job has no confirmed version"},
    },
)
async def create_match(request: MatchRequest) -> MatchResponse:
    """Calculate a deterministic score using the newest confirmed versions."""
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
        return score_match(
            profile_id=request.profile_id,
            profile_version=profile.version,
            profile=profile.profile,
            job_id=request.job_id,
            job_version=job.version,
            job=job.job,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
