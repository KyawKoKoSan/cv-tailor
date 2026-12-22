"""Schemas for tailored CV drafts and claim provenance."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

ClaimSourceOrigin = Literal["cv", "user_confirmed", "mixed"]
ClaimVerificationStatus = Literal[
    "pending",
    "supported",
    "uncertain",
    "unsupported",
    "contradicted",
]


class CvClaim(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str = Field(min_length=1, max_length=1_000)
    source_paths: list[str] = Field(min_length=1, max_length=8)
    source_origin: ClaimSourceOrigin = "cv"


class CvExperience(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: CvClaim
    company: CvClaim
    start_date: CvClaim | None = None
    end_date: CvClaim | None = None
    bullets: list[CvClaim] = Field(max_length=12)


class CvDocument(BaseModel):
    model_config = ConfigDict(extra="forbid")

    full_name: CvClaim
    location: CvClaim | None = None
    summary: CvClaim | None = None
    email: CvClaim | None = None
    phone: CvClaim | None = None
    linkedin_url: CvClaim | None = None
    github_url: CvClaim | None = None
    portfolio_url: CvClaim | None = None
    skills: list[CvClaim] = Field(max_length=40)
    experience: list[CvExperience] = Field(max_length=15)
    education: list[CvClaim] = Field(max_length=6)
    languages: list[CvClaim] = Field(max_length=12)
    projects: list[CvClaim] = Field(default_factory=list[CvClaim], max_length=20)
    certifications: list[CvClaim] = Field(default_factory=list[CvClaim], max_length=20)
    awards: list[CvClaim] = Field(default_factory=list[CvClaim], max_length=20)
    publications: list[CvClaim] = Field(default_factory=list[CvClaim], max_length=20)


class DraftRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    profile_id: str = Field(pattern=r"^[a-f0-9]{32}$")
    job_id: str = Field(pattern=r"^[a-f0-9]{32}$")
    match_id: str | None = Field(default=None, pattern=r"^[a-f0-9]{32}$")


class ClaimViolation(BaseModel):
    path: str
    message: str


class ClaimReview(BaseModel):
    path: str
    status: ClaimVerificationStatus
    explanation: str
    evidence_paths: list[str] = Field(default_factory=list)
    user_approved: bool = False


class ClaimApprovalRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    claim_paths: list[str] = Field(min_length=1, max_length=80)


class CvDraftResponse(BaseModel):
    draft_id: str
    version: int
    profile_id: str
    profile_version: int
    job_id: str
    job_version: int
    match_id: str | None = None
    match_score: int
    match_label: str
    created_at: datetime
    document: CvDocument
    claim_reviews: list[ClaimReview] = Field(default_factory=list[ClaimReview])
    claim_violations: list[ClaimViolation]
    diff: str
    prompt_version: str | None = None
    model: str | None = None


class CvDraftVersionsResponse(BaseModel):
    draft_id: str
    current_version: int
    versions: list[CvDraftResponse]
