"""HTTP routes for profile intake."""

from fastapi import APIRouter, HTTPException, UploadFile
from openai import OpenAIError
from pydantic import BaseModel

from app import llm
from app.profile.errors import IntakeError
from app.profile.extract import extract_profile
from app.profile.intake import intake_cv
from app.profile.schemas import (
    ProfileExtract,
    ProfileExtractionResponse,
    ProfileHistoryResponse,
    ProfileVersionResponse,
)
from app.profile.store import confirm_profile, get_profile_history

router = APIRouter()

_READ_CHUNK = 1024 * 1024
_MAX_BYTES = 15 * 1024 * 1024


class ProfileUpload(BaseModel):
    profile_id: str
    pages: int | None
    text: str


@router.post(
    "/profile/upload",
    summary="Upload a CV and extract its text",
    responses={
        400: {"description": "Empty, encrypted, unreadable, or longer than 4 pages"},
        413: {"description": "File is larger than 15 MB"},
        415: {"description": "File is not a PDF or DOCX"},
    },
)
async def upload_profile(file: UploadFile) -> ProfileUpload:
    """Accept one PDF or DOCX. The type comes from the bytes, not the filename.

    A PDF must be unlocked and 1 to 4 pages. Text is capped at 20,000 characters.
    DOCX responses use `pages: null`.
    """
    data = await _read_limited(file)
    try:
        result = intake_cv(data)
    except IntakeError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc
    return ProfileUpload(profile_id=result.profile_id, pages=result.pages, text=result.text)


@router.get(
    "/profile/{profile_id}",
    response_model=ProfileHistoryResponse,
    responses={404: {"description": "Profile was not found"}},
)
async def get_profile(profile_id: str) -> ProfileHistoryResponse:
    """Return the extracted profile and its complete version history."""
    history = get_profile_history(profile_id)
    if history is None:
        raise HTTPException(status_code=404, detail="Profile not found.")
    return history


@router.put(
    "/profile/{profile_id}/confirm",
    response_model=ProfileVersionResponse,
    responses={404: {"description": "Profile draft was not found"}},
)
async def confirm_profile_edits(profile_id: str, profile: ProfileExtract) -> ProfileVersionResponse:
    """Save user-reviewed profile fields as a new confirmed version."""
    version = confirm_profile(profile_id, profile)
    if version is None:
        raise HTTPException(status_code=404, detail="Profile draft not found.")
    return version


@router.post(
    "/profile/{profile_id}/extract",
    summary="Extract a structured profile from an uploaded CV",
    response_model=ProfileExtractionResponse,
    responses={
        404: {"description": "Uploaded profile was not found"},
        502: {"description": "The model provider failed or returned invalid output"},
        503: {"description": "The model provider is not configured"},
    },
)
async def extract_uploaded_profile(profile_id: str) -> ProfileExtractionResponse:
    """Extract evidence-backed profile fields. The returned profile is an unconfirmed draft."""
    try:
        return await extract_profile(profile_id)
    except IntakeError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc
    except llm.LLMConfigurationError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except llm.LLMOutputError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    except OpenAIError as exc:
        raise HTTPException(
            status_code=502,
            detail="The model provider request failed. Check the provider configuration and retry.",
        ) from exc


async def _read_limited(file: UploadFile) -> bytes:
    if file.size is not None and file.size > _MAX_BYTES:
        raise HTTPException(status_code=413, detail="File is larger than 15 MB.")

    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = await file.read(_READ_CHUNK)
        if not chunk:
            break
        total += len(chunk)
        if total > _MAX_BYTES:
            raise HTTPException(status_code=413, detail="File is larger than 15 MB.")
        chunks.append(chunk)
    await file.close()
    return b"".join(chunks)
