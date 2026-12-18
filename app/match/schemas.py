"""Explainable match request and response models."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class MatchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    profile_id: str = Field(pattern=r"^[a-f0-9]{32}$")
    job_id: str = Field(pattern=r"^[a-f0-9]{32}$")


class ProfileEvidence(BaseModel):
    path: str
    value: str
    quote: str
    page: int | None = None


class RequirementResult(BaseModel):
    description: str
    classification: Literal["must", "nice", "unspecified"]
    matched: bool
    keyword_coverage: float = Field(ge=0, le=1)
    supporting_evidence: list[ProfileEvidence]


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
    label: Literal["strong_fit", "tailor", "weak_fit", "skip"]
    score_cap_applied: bool
    breakdown: list[ScoreFactor]
    requirement_results: list[RequirementResult]
    matched_evidence: list[ProfileEvidence]
    gaps: list[str]
    notes: list[str]
