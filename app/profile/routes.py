"""HTTP routes for profile intake."""

from fastapi import APIRouter, HTTPException, UploadFile
from pydantic import BaseModel

from app.profile.errors import IntakeError
from app.profile.intake import intake_cv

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
