"""Structured profile data returned by the extraction model."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

EvidenceSource = Literal["cv", "user_confirmed"]


class EvidenceQuote(BaseModel):
    model_config = ConfigDict(extra="forbid")

    quote: str = Field(min_length=1, max_length=500)
    page: int | None = Field(ge=1, le=4)
    source: EvidenceSource = "cv"


class EvidenceText(BaseModel):
    model_config = ConfigDict(extra="forbid")

    value: str = Field(min_length=1, max_length=300)
    evidence: EvidenceQuote


class RoleExtract(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source: EvidenceSource = "cv"
    title: EvidenceText
    company: EvidenceText
    start_date: EvidenceText | None
    end_date: EvidenceText | None
    bullets: list[EvidenceText] = Field(max_length=12)

    @model_validator(mode="after")
    def validate_user_confirmed_source(self) -> "RoleExtract":
        if self.source == "user_confirmed":
            evidence = [self.title, self.company, self.start_date, self.end_date, *self.bullets]
            if any(
                item is not None and item.evidence.source != "user_confirmed" for item in evidence
            ):
                raise ValueError(
                    "User-confirmed experience fields must use user-confirmed evidence."
                )
        return self


class ProfileExtract(BaseModel):
    model_config = ConfigDict(extra="forbid")

    full_name: EvidenceText | None
    location: EvidenceText | None
    email: EvidenceText | None = None
    phone: EvidenceText | None = None
    linkedin_url: EvidenceText | None = None
    github_url: EvidenceText | None = None
    portfolio_url: EvidenceText | None = None
    roles: list[RoleExtract] = Field(max_length=15)
    skills: list[EvidenceText] = Field(max_length=40)
    education: list[EvidenceText] = Field(max_length=6)
    languages: list[EvidenceText] = Field(max_length=12)
    projects: list[EvidenceText] = Field(default_factory=list[EvidenceText], max_length=20)
    certifications: list[EvidenceText] = Field(default_factory=list[EvidenceText], max_length=20)
    awards: list[EvidenceText] = Field(default_factory=list[EvidenceText], max_length=20)
    publications: list[EvidenceText] = Field(default_factory=list[EvidenceText], max_length=20)


class EvidenceCheck(BaseModel):
    path: str
    value: str
    quote: str
    page: int | None
    text_verified: bool | None = Field(
        description="Null when the cited PDF page has no text layer to check the quote against."
    )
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
