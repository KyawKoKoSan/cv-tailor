"""Structured job description data and API payloads."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class JobEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid")

    quote: str = Field(min_length=1, max_length=500)


class JobEvidenceText(BaseModel):
    model_config = ConfigDict(extra="forbid")

    value: str = Field(min_length=1, max_length=300)
    evidence: JobEvidence


class JobRequirement(BaseModel):
    model_config = ConfigDict(extra="forbid")

    description: JobEvidenceText
    classification: Literal["must", "nice", "unspecified"]
    requirement_type: Literal["role_fit", "eligibility"] = "role_fit"


class JobExtract(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: JobEvidenceText | None
    company: JobEvidenceText | None
    location: JobEvidenceText | None
    seniority: JobEvidenceText | None
    requirements: list[JobRequirement] = Field(max_length=80)


class JobSubmission(BaseModel):
    model_config = ConfigDict(extra="forbid")

    description: str = Field(min_length=20, max_length=40_000)


class JobEvidenceCheck(BaseModel):
    path: str
    value: str
    quote: str
    text_verified: bool


class JobVersionResponse(BaseModel):
    job_id: str
    version: int
    confirmed: bool
    created_at: datetime
    job: JobExtract
    prompt_version: str | None = None
    model: str | None = None
    evidence_checks: list[JobEvidenceCheck] | None = None


class JobHistoryResponse(BaseModel):
    job_id: str
    current_version: int
    versions: list[JobVersionResponse]


class JobExtractionResponse(BaseModel):
    job_id: str
    version: int
    confirmed: bool = False
    created_at: datetime
    job: JobExtract
    prompt_version: str
    model: str
    evidence_checks: list[JobEvidenceCheck]
