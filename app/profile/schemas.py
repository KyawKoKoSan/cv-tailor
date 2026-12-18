"""Structured profile data returned by the extraction model."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class EvidenceQuote(BaseModel):
    model_config = ConfigDict(extra="forbid")

    quote: str = Field(min_length=1, max_length=500)
    page: int | None = Field(ge=1, le=4)


class EvidenceText(BaseModel):
    model_config = ConfigDict(extra="forbid")

    value: str = Field(min_length=1, max_length=300)
    evidence: EvidenceQuote


class RoleExtract(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: EvidenceText
    company: EvidenceText
    start_date: EvidenceText | None
    end_date: EvidenceText | None
    bullets: list[EvidenceText] = Field(max_length=12)


class ProfileExtract(BaseModel):
    model_config = ConfigDict(extra="forbid")

    full_name: EvidenceText | None
    location: EvidenceText | None
    roles: list[RoleExtract] = Field(max_length=15)
    skills: list[EvidenceText] = Field(max_length=40)
    education: list[EvidenceText] = Field(max_length=6)
    languages: list[EvidenceText] = Field(max_length=12)


class EvidenceCheck(BaseModel):
    path: str
    value: str
    quote: str
    page: int | None
    text_verified: bool
    claim_verified: bool


class ProfileExtractionResponse(BaseModel):
    profile_id: str
    confirmed: bool = False
    prompt_version: str
    model: str
    profile: ProfileExtract
    evidence_checks: list[EvidenceCheck]


class ProfileVersionResponse(BaseModel):
    profile_id: str
    version: int
    confirmed: bool
    created_at: datetime
    profile: ProfileExtract
    prompt_version: str | None = None
    model: str | None = None
    evidence_checks: list[EvidenceCheck] | None = None


class ProfileHistoryResponse(BaseModel):
    profile_id: str
    current_version: int
    versions: list[ProfileVersionResponse]
