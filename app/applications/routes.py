"""HTTP API for tracking job applications."""

from fastapi import APIRouter, HTTPException, Query
from openai import OpenAIError

from app import llm
from app.applications.schemas import (
    ApplicationCreate,
    ApplicationListResponse,
    ApplicationResponse,
    ApplicationStatus,
    ApplicationUpdate,
)
from app.applications.store import (
    DuplicateApplication,
    create_application,
    get_application,
    has_active_duplicate,
    list_applications,
    update_application,
)
from app.jobs.store import get_latest_confirmed_job
from app.match.service import (
    MatchRecordMismatch,
    MatchRecordNotFound,
    StaleMatchRecord,
    evaluate_and_save_match,
    require_current_match_record,
)
from app.profile.store import get_latest_confirmed_profile
from app.rewrite.store import get_draft

router = APIRouter(prefix="/applications", tags=["Applications"])


@router.post(
    "",
    response_model=ApplicationResponse,
    status_code=201,
    responses={
        409: {"description": "An active application already tracks this profile and role"},
        422: {"description": "A tailored application is missing its CV, or the CV link is invalid"},
    },
)
async def create_tracked_application(request: ApplicationCreate) -> ApplicationResponse:
    """Create an application from the latest confirmed profile/job match."""
    profile = get_latest_confirmed_profile(request.profile_id)
    if profile is None:
        raise HTTPException(status_code=404, detail="No confirmed profile version was found.")
    job = get_latest_confirmed_job(request.job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="No reviewed job version was found.")

    cv_draft_id, cv_version = _resolve_cv_link(
        request.cv_draft_id,
        request.cv_version,
        request.profile_id,
        request.job_id,
        required=request.status == "tailored",
    )
    if has_active_duplicate(
        profile_id=request.profile_id,
        job_id=request.job_id,
        job_version=job.version,
    ):
        raise HTTPException(
            status_code=409,
            detail="An active application already tracks this profile and role.",
        )

    try:
        if request.match_id is not None:
            match = require_current_match_record(
                request.match_id,
                profile_id=request.profile_id,
                profile_version=profile.version,
                job_id=request.job_id,
                job_version=job.version,
            )
        else:
            match = await evaluate_and_save_match(
                profile_id=request.profile_id,
                profile_version=profile.version,
                profile=profile.profile,
                job_id=request.job_id,
                job_version=job.version,
                job=job.job,
            )
    except MatchRecordNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except MatchRecordMismatch as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except StaleMatchRecord as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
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

    try:
        return create_application(
            profile_id=request.profile_id,
            profile_version=profile.version,
            job_id=request.job_id,
            job_version=job.version,
            status=request.status,
            match=match,
            cv_draft_id=cv_draft_id,
            cv_version=cv_version,
            note=request.note,
        )
    except DuplicateApplication as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.get("", response_model=ApplicationListResponse)
async def read_applications(
    profile_id: str | None = Query(default=None, pattern=r"^[a-f0-9]{32}$"),
    status: ApplicationStatus | None = None,
) -> ApplicationListResponse:
    """List tracked applications, optionally filtered by profile or status."""
    return ApplicationListResponse(
        applications=list_applications(profile_id=profile_id, status=status)
    )


@router.get(
    "/{application_id}",
    response_model=ApplicationResponse,
    responses={404: {"description": "Application was not found"}},
)
async def read_application(application_id: str) -> ApplicationResponse:
    application = get_application(application_id)
    if application is None:
        raise HTTPException(status_code=404, detail="Application not found.")
    return application


@router.patch(
    "/{application_id}",
    response_model=ApplicationResponse,
    responses={
        404: {"description": "Application or linked CV draft was not found"},
        409: {"description": "Reopening this application would duplicate an active application"},
        422: {"description": "Invalid CV association or status transition data"},
    },
)
async def edit_application(
    application_id: str,
    update: ApplicationUpdate,
) -> ApplicationResponse:
    current = get_application(application_id)
    if current is None:
        raise HTTPException(status_code=404, detail="Application not found.")
    supplied = update.model_fields_set
    update_cv = "cv_draft_id" in supplied or "cv_version" in supplied
    if update_cv:
        if "cv_draft_id" in supplied and update.cv_draft_id is None:
            if update.cv_version is not None:
                raise HTTPException(
                    status_code=422,
                    detail="cv_version cannot be supplied without cv_draft_id.",
                )
            cv_draft_id, cv_version = None, None
        else:
            draft_id = update.cv_draft_id if "cv_draft_id" in supplied else current.cv_draft_id
            if draft_id is None:
                raise HTTPException(
                    status_code=422,
                    detail="A CV draft id is required when setting a CV version.",
                )
            cv_draft_id, cv_version = _resolve_cv_link(
                draft_id,
                update.cv_version,
                current.profile_id,
                current.job_id,
                required=False,
            )
    else:
        cv_draft_id, cv_version = None, None
    next_status = update.status or current.status
    if next_status == "tailored" and not (
        (update_cv and cv_draft_id is not None) or (not update_cv and current.cv_draft_id)
    ):
        raise HTTPException(
            status_code=422,
            detail="A tailored application must be linked to a CV draft.",
        )
    try:
        application = update_application(
            application_id,
            status=update.status,
            cv_draft_id=cv_draft_id,
            cv_version=cv_version,
            update_cv=update_cv,
            note=update.note,
            update_note="note" in supplied,
        )
    except DuplicateApplication as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if application is None:
        raise HTTPException(status_code=404, detail="Application not found.")
    return application


def _resolve_cv_link(
    draft_id: str | None,
    version: int | None,
    profile_id: str,
    job_id: str,
    *,
    required: bool,
) -> tuple[str | None, int | None]:
    if draft_id is None:
        if required:
            raise HTTPException(
                status_code=422,
                detail="A tailored application must be linked to a CV draft.",
            )
        if version is not None:
            raise HTTPException(
                status_code=422,
                detail="cv_version cannot be supplied without cv_draft_id.",
            )
        return None, None
    draft = get_draft(draft_id, version)
    if draft is None:
        raise HTTPException(status_code=404, detail="Linked CV draft version not found.")
    if draft.profile_id != profile_id or draft.job_id != job_id:
        raise HTTPException(
            status_code=422,
            detail="Linked CV draft must belong to this profile and job.",
        )
    return draft_id, draft.version
