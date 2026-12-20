"""Explainable match request and response models."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.profile.schemas import EvidenceSource

EligibilityStatus = Literal["met", "not_met", "unknown"]
EligibilitySummaryStatus = Literal["eligible", "not_eligible", "unknown", "not_required"]


class MatchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    profile_id: str = Field(pattern=r"^[a-f0-9]{32}$")
    job_id: str = Field(pattern=r"^[a-f0-9]{32}$")


class ProfileEvidence(BaseModel):
    path: str
    value: str
    quote: str
    page: int | None = None
    source: EvidenceSource = "cv"


MatchStrength = Literal["strong", "partial", "not_evidenced"]


class CriterionAssessment(BaseModel):
    model_config = ConfigDict(extra="forbid")

    match_strength: MatchStrength
    evidence_paths: list[str] = Field(max_length=8)
    explanation: str = Field(min_length=1, max_length=500)


class RequirementAssessment(CriterionAssessment):
    requirement_index: int = Field(ge=0, le=79)


class EligibilityAssessment(BaseModel):
    model_config = ConfigDict(extra="forbid")

    requirement_index: int = Field(ge=0, le=79)
    status: EligibilityStatus
    evidence_paths: list[str] = Field(max_length=8)
    explanation: str = Field(min_length=1, max_length=500)


class SemanticMatchAssessment(BaseModel):
    model_config = ConfigDict(extra="forbid")

    requirements: list[RequirementAssessment] = Field(max_length=80)
    eligibility_constraints: list[EligibilityAssessment] = Field(
        default_factory=list[EligibilityAssessment]
    )
    seniority: CriterionAssessment | None = None


class RequirementResult(BaseModel):
    description: str
    classification: Literal["must", "nice", "unspecified"]
    requirement_type: Literal["role_fit", "eligibility"] = "role_fit"
    matched: bool
    match_strength: MatchStrength
    explanation: str
    supporting_evidence: list[ProfileEvidence]


class EligibilityResult(BaseModel):
    requirement_index: int
    description: str
    status: EligibilityStatus
    explanation: str
    evidence: list[ProfileEvidence]


class ScoreFactor(BaseModel):
    name: str
    points: float = Field(ge=0)
    available_points: float = Field(ge=0)
    scored: bool
    explanation: str


class MatchResponse(BaseModel):
    profile_id: str
    profile_version: int
    job_id: str
    job_version: int
    score: int = Field(ge=0, le=100)
    label: Literal["strong_fit", "tailor", "weak_fit", "skip", "unscored"]
    score_cap_applied: bool
    role_fit_scored: bool = True
    evidence_coverage: int | None = None
    evidence_coverage_supported: int = 0
    evidence_coverage_total: int = 0
    eligibility_status: EligibilitySummaryStatus = "not_required"
    eligibility_results: list[EligibilityResult] = Field(default_factory=list[EligibilityResult])
    breakdown: list[ScoreFactor]
    requirement_results: list[RequirementResult]
    matched_evidence: list[ProfileEvidence]
    gaps: list[str]
    notes: list[str]
    match_id: str | None = None
    created_at: datetime | None = None
    stale: bool = False
    prompt_version: str | None = None
    model: str | None = None
    scoring_version: str | None = None


class MatchHistoryResponse(BaseModel):
    matches: list[MatchResponse]
