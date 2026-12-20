"""Application tracking API models."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

ApplicationStatus = Literal[
    "saved",
    "skipped",
    "tailored",
    "applied",
    "interview",
    "rejected",
    "offer",
]


class ApplicationCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    profile_id: str = Field(pattern=r"^[a-f0-9]{32}$")
    job_id: str = Field(pattern=r"^[a-f0-9]{32}$")
    match_id: str | None = Field(default=None, pattern=r"^[a-f0-9]{32}$")
    status: ApplicationStatus = "saved"
    cv_draft_id: str | None = Field(default=None, pattern=r"^[a-f0-9]{32}$")
    cv_version: int | None = Field(default=None, ge=1)
    note: str | None = Field(default=None, max_length=4_000)


class ApplicationUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: ApplicationStatus | None = None
    cv_draft_id: str | None = Field(default=None, pattern=r"^[a-f0-9]{32}$")
    cv_version: int | None = Field(default=None, ge=1)
    note: str | None = Field(default=None, max_length=4_000)


class ApplicationStatusEvent(BaseModel):
    status: ApplicationStatus
    changed_at: datetime


class ApplicationResponse(BaseModel):
    application_id: str
    profile_id: str
    profile_version: int
    job_id: str
    job_version: int
    match_id: str | None = None
    status: ApplicationStatus
    match_score: int = Field(ge=0, le=100)
    match_label: str
    cv_draft_id: str | None
    cv_version: int | None
    note: str | None
    created_at: datetime
    updated_at: datetime
    status_history: list[ApplicationStatusEvent]


class ApplicationListResponse(BaseModel):
    applications: list[ApplicationResponse]
