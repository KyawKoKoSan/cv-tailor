"""HTTP routes for tailored CV drafts."""

from fastapi import APIRouter, HTTPException
from openai import OpenAIError

from app import llm
from app.jobs.store import get_latest_confirmed_job
from app.match.scoring import score_match
from app.profile.store import get_latest_confirmed_profile
from app.rewrite.draft import draft_cv
from app.rewrite.schemas import CvDraftResponse, DraftRequest
from app.rewrite.store import get_draft

router = APIRouter(prefix="/cv", tags=["CV drafts"])


@router.post(
    "/drafts",
    response_model=CvDraftResponse,
    summary="Generate a claim-verified tailored CV draft",
    responses={
        404: {"description": "No confirmed profile or reviewed job was found"},
        422: {"description": "The match is not eligible or has no scoreable criteria"},
        502: {"description": "The model provider failed or generated unsupported claims"},
        503: {"description": "The model provider is not configured"},
    },
)
async def create_cv_draft(request: DraftRequest) -> CvDraftResponse:
    """Generate a tailored CV from the newest confirmed inputs."""
    profile = get_latest_confirmed_profile(request.profile_id)
    if profile is None:
        raise HTTPException(status_code=404, detail="No confirmed profile version was found.")
    job = get_latest_confirmed_job(request.job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="No reviewed job version was found.")
    try:
        match = score_match(
            profile_id=request.profile_id,
            profile_version=profile.version,
            profile=profile.profile,
            job_id=request.job_id,
            job_version=job.version,
            job=job.job,
        )
        if match.label not in {"strong_fit", "tailor"}:
            raise HTTPException(
                status_code=422,
                detail="Tailored CV drafts require a strong_fit or tailor match.",
            )
        return await draft_cv(request, profile, job.job, job.version, match)
    except HTTPException:
        raise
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


@router.get(
    "/drafts/{draft_id}",
    response_model=CvDraftResponse,
    responses={404: {"description": "CV draft was not found"}},
)
async def read_cv_draft(draft_id: str) -> CvDraftResponse:
    """Retrieve a saved tailored CV draft and its profile diff."""
    draft = get_draft(draft_id)
    if draft is None:
        raise HTTPException(status_code=404, detail="CV draft not found.")
    return draft
