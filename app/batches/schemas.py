"""Request and response schemas for background batches."""

from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, field_validator

BatchOperation = Literal["job_extraction", "cv_drafting"]
BatchStatus = Literal["queued", "running", "completed", "partial_failure", "failed"]
BatchItemStatus = Literal["queued", "running", "completed", "failed"]


def _trim_description(value: object) -> object:
    return value.strip() if isinstance(value, str) else value


class JobExtractionBatchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    descriptions: list[
        Annotated[str, BeforeValidator(_trim_description), Field(min_length=20, max_length=40_000)]
    ] = Field(
        min_length=1,
        max_length=25,
    )


class CvDraftBatchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    profile_id: str = Field(pattern=r"^[a-f0-9]{32}$")
    job_ids: list[str] = Field(min_length=1, max_length=25)

    @field_validator("job_ids")
    @classmethod
    def job_ids_must_be_unique(cls, job_ids: list[str]) -> list[str]:
        if len(job_ids) != len(set(job_ids)):
            raise ValueError("Each job id may appear only once in a batch.")
        if any(
            len(job_id) != 32 or any(char not in "0123456789abcdef" for char in job_id)
            for job_id in job_ids
        ):
            raise ValueError("Each job id must be a 32-character lowercase hexadecimal id.")
        return job_ids


class BatchItemResponse(BaseModel):
    item_id: str
    position: int
    status: BatchItemStatus
    attempts: int
    queue_job_id: str | None
    job_id: str | None
    draft_id: str | None
    error: str | None
    created_at: datetime
    updated_at: datetime


class BatchResponse(BaseModel):
    batch_id: str
    operation: BatchOperation
    status: BatchStatus
    total_items: int
    queued_items: int
    running_items: int
    completed_items: int
    failed_items: int
    created_at: datetime
    updated_at: datetime
    items: list[BatchItemResponse]


class BatchItemInput(BaseModel):
    position: int
    description: str | None = None
    profile_id: str | None = None
    job_id: str | None = None
