"""HTTP routes for tailored CV drafts."""

from fastapi import APIRouter, HTTPException, Response
from openai import OpenAIError

from app import llm
from app.jobs.store import get_latest_confirmed_job
from app.match.service import (
    MatchRecordMismatch,
    MatchRecordNotFound,
    StaleMatchRecord,
    evaluate_and_save_match,
    require_current_match_record,
)
from app.profile.store import get_confirmed_profile_version, get_latest_confirmed_profile
from app.rewrite.draft import build_diff, draft_cv, set_claim_origins, validate_claims
from app.rewrite.export import export_docx, export_pdf
from app.rewrite.schemas import (
    ClaimApprovalRequest,
    CvDocument,
    CvDraftResponse,
    CvDraftVersionsResponse,
    DraftRequest,
)
from app.rewrite.store import get_draft, get_draft_versions, save_edited_draft
from app.rewrite.verification import (
    blocked_claim_reviews,
    validate_claim_sources,
    verify_claims,
)

router = APIRouter(prefix="/cv", tags=["CV drafts"])


@router.post(
    "/drafts",
    response_model=CvDraftResponse,
    summary="Generate a claim-verified tailored CV draft",
    responses={
        404: {"description": "No confirmed profile or reviewed job was found"},
        409: {"description": "The selected match is outdated"},
        422: {"description": "The selected match belongs to different profile or job inputs"},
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
        return await draft_cv(request, profile, job.job, job.version, match)
    except MatchRecordNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except MatchRecordMismatch as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except StaleMatchRecord as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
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


@router.get(
    "/drafts/{draft_id}/versions",
    response_model=CvDraftVersionsResponse,
    responses={404: {"description": "CV draft was not found"}},
)
async def read_cv_draft_versions(draft_id: str) -> CvDraftVersionsResponse:
    """Return all saved versions of a tailored CV draft."""
    versions = get_draft_versions(draft_id)
    if versions is None:
        raise HTTPException(status_code=404, detail="CV draft not found.")
    return versions


@router.put(
    "/drafts/{draft_id}",
    response_model=CvDraftResponse,
    responses={
        404: {"description": "CV draft or its confirmed profile was not found"},
        422: {"description": "Edited CV contains source paths not found in the confirmed profile"},
        502: {"description": "The model provider failed to verify the claims"},
        503: {"description": "The model provider is not configured"},
    },
)
async def edit_cv_draft(draft_id: str, document: CvDocument) -> CvDraftResponse:
    """Save validated user edits as a new immutable CV draft version."""
    current = get_draft(draft_id)
    if current is None:
        raise HTTPException(status_code=404, detail="CV draft not found.")
    profile = get_confirmed_profile_version(current.profile_id, current.profile_version)
    if profile is None:
        raise HTTPException(
            status_code=404,
            detail="The confirmed profile version used by this draft was not found.",
        )
    violations = validate_claims(document, profile.profile)
    if violations:
        raise HTTPException(
            status_code=422,
            detail={
                "message": (
                    "Edited CV contains claims that are not supported by the confirmed profile."
                ),
                "claim_violations": [item.model_dump() for item in violations],
            },
        )
    set_claim_origins(document, profile.profile)
    try:
        reviews = await verify_claims(document, profile.profile)
    except llm.LLMConfigurationError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except llm.LLMOutputError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    except OpenAIError as exc:
        raise HTTPException(
            status_code=502,
            detail="The model provider request failed. Check the provider configuration and retry.",
        ) from exc
    saved = save_edited_draft(
        draft_id,
        document,
        build_diff(profile.profile, document),
        claim_reviews=reviews,
    )
    if saved is None:
        raise HTTPException(status_code=404, detail="CV draft not found.")
    return saved


@router.post(
    "/drafts/{draft_id}/verify",
    response_model=CvDraftResponse,
    responses={
        404: {"description": "CV draft or its confirmed profile was not found"},
        422: {"description": "CV contains unknown source paths"},
        502: {"description": "The model provider failed to verify the claims"},
        503: {"description": "The model provider is not configured"},
    },
)
async def verify_cv_draft(draft_id: str) -> CvDraftResponse:
    """Verify all claims in the latest saved draft in a single model request."""
    current = get_draft(draft_id)
    if current is None:
        raise HTTPException(status_code=404, detail="CV draft not found.")
    profile = get_confirmed_profile_version(current.profile_id, current.profile_version)
    if profile is None:
        raise HTTPException(
            status_code=404,
            detail="The confirmed profile version used by this draft was not found.",
        )
    violations = validate_claim_sources(current.document, profile.profile)
    if violations:
        raise HTTPException(
            status_code=422,
            detail={
                "message": "CV contains source paths not found in the confirmed profile.",
                "claim_violations": [item.model_dump() for item in violations],
            },
        )
    try:
        reviews = await verify_claims(current.document, profile.profile)
    except llm.LLMConfigurationError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except llm.LLMOutputError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    except OpenAIError as exc:
        raise HTTPException(
            status_code=502,
            detail="The model provider request failed. Check the provider configuration and retry.",
        ) from exc
    saved = save_edited_draft(
        draft_id,
        current.document,
        current.diff,
        claim_reviews=reviews,
    )
    if saved is None:
        raise HTTPException(status_code=404, detail="CV draft not found.")
    return saved


@router.post(
    "/drafts/{draft_id}/approve-uncertain",
    response_model=CvDraftResponse,
    responses={
        404: {"description": "CV draft was not found"},
        422: {"description": "Only uncertain claims can be approved"},
    },
)
async def approve_uncertain_claims(
    draft_id: str,
    request: ClaimApprovalRequest,
) -> CvDraftResponse:
    """Record the user's explicit approval for selected uncertain claims."""
    current = get_draft(draft_id)
    if current is None:
        raise HTTPException(status_code=404, detail="CV draft not found.")
    if len(set(request.claim_paths)) != len(request.claim_paths):
        raise HTTPException(status_code=422, detail="Claim paths must not be repeated.")
    reviews = {review.path: review for review in current.claim_reviews}
    for path in request.claim_paths:
        review = reviews.get(path)
        if review is None or review.status != "uncertain":
            raise HTTPException(
                status_code=422,
                detail=f"Claim {path!r} is not marked uncertain and cannot be approved.",
            )
    updated_reviews = [
        review.model_copy(update={"user_approved": True})
        if review.path in request.claim_paths
        else review
        for review in current.claim_reviews
    ]
    if updated_reviews == current.claim_reviews:
        return current
    saved = save_edited_draft(
        draft_id,
        current.document,
        current.diff,
        claim_reviews=updated_reviews,
    )
    if saved is None:
        raise HTTPException(status_code=404, detail="CV draft not found.")
    return saved


@router.get(
    "/drafts/{draft_id}/export.docx",
    responses={
        404: {"description": "CV draft was not found"},
        409: {"description": "Claim verification or user approval is incomplete"},
    },
)
async def download_cv_docx(draft_id: str) -> Response:
    """Download the latest saved CV draft as a Word document."""
    draft = get_draft(draft_id)
    if draft is None:
        raise HTTPException(status_code=404, detail="CV draft not found.")
    _require_exportable_claims(draft)
    return Response(
        content=export_docx(draft.document),
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={
            "Content-Disposition": (
                f'attachment; filename="cv-tailored-{draft_id}-v{draft.version}.docx"'
            )
        },
    )


@router.get(
    "/drafts/{draft_id}/export.pdf",
    responses={
        404: {"description": "CV draft was not found"},
        409: {"description": "Claim verification or user approval is incomplete"},
    },
)
async def download_cv_pdf(draft_id: str) -> Response:
    """Download the latest saved CV draft as a PDF."""
    draft = get_draft(draft_id)
    if draft is None:
        raise HTTPException(status_code=404, detail="CV draft not found.")
    _require_exportable_claims(draft)
    return Response(
        content=export_pdf(draft.document),
        media_type="application/pdf",
        headers={
            "Content-Disposition": (
                f'attachment; filename="cv-tailored-{draft_id}-v{draft.version}.pdf"'
            )
        },
    )


def _require_exportable_claims(draft: CvDraftResponse) -> None:
    blocked = blocked_claim_reviews(draft.claim_reviews)
    if blocked:
        raise HTTPException(
            status_code=409,
            detail={
                "message": (
                    "Resolve unsupported or contradicted claims and explicitly approve "
                    "uncertain claims before exporting this CV."
                ),
                "claim_reviews": [review.model_dump() for review in blocked],
            },
        )
