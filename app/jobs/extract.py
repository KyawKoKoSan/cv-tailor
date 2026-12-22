"""Evidence-backed extraction from pasted job descriptions."""

from __future__ import annotations

import re
import uuid
from importlib.resources import files

from openai.types.chat import (
    ChatCompletionMessageParam,
    ChatCompletionSystemMessageParam,
    ChatCompletionUserMessageParam,
)
from pydantic import ValidationError

from app import llm
from app.jobs.schemas import (
    JobEvidenceCheck,
    JobEvidenceText,
    JobExtract,
    JobExtractionResponse,
    JobSubmission,
)
from app.jobs.store import get_job_history, save_job_version

PROMPT_VERSION = "extract_job_v2"


async def extract_job(
    submission: JobSubmission,
    *,
    job_id: str | None = None,
) -> JobExtractionResponse:
    """Extract a job's structured requirements and persist an unconfirmed draft."""
    if job_id is not None:
        existing = get_job_history(job_id)
        if existing is not None:
            first = existing.versions[0]
            return JobExtractionResponse(
                job_id=job_id,
                version=first.version,
                confirmed=first.confirmed,
                created_at=first.created_at,
                job=first.job,
                prompt_version=first.prompt_version or PROMPT_VERSION,
                model=first.model or llm.configured_model(),
                evidence_checks=first.evidence_checks or [],
            )
    description = submission.description.strip()
    messages = _messages(description)
    job: JobExtract | None = None
    for attempt in range(2):
        try:
            job = await llm.complete(
                messages,
                JobExtract,
                operation="job_extraction",
            )
            break
        except ValidationError as exc:
            if attempt == 1:
                raise llm.LLMOutputError(
                    "The model could not return a valid job after one correction attempt."
                ) from exc
            messages.append(
                {
                    "role": "user",
                    "content": (
                        "The previous response failed schema validation. Correct these issues "
                        f"and return the complete job again: {exc.errors(include_url=False)}"
                    ),
                }
            )
    if job is None:
        raise llm.LLMOutputError("The model did not return a job.")

    if job_id is None:
        job_id = uuid.uuid4().hex
    checks = _check_evidence(job, description)
    created_at = save_job_version(
        job_id=job_id,
        source_text=description,
        job=job,
        confirmed=False,
        prompt_version=PROMPT_VERSION,
        model=llm.configured_model(),
        evidence_checks=checks,
        reuse_existing=True,
    )
    saved = get_job_history(job_id)
    saved_version = saved.versions[0] if saved is not None else None
    response = JobExtractionResponse(
        job_id=job_id,
        version=saved_version.version if saved_version is not None else 1,
        confirmed=saved_version.confirmed if saved_version is not None else False,
        created_at=saved_version.created_at if saved_version is not None else created_at,
        job=saved_version.job if saved_version is not None else job,
        prompt_version=(
            saved_version.prompt_version
            if saved_version is not None and saved_version.prompt_version
            else PROMPT_VERSION
        ),
        model=(
            saved_version.model
            if saved_version is not None and saved_version.model
            else llm.configured_model()
        ),
        evidence_checks=(
            saved_version.evidence_checks
            if saved_version is not None and saved_version.evidence_checks is not None
            else checks
        ),
    )
    return response


def _messages(description: str) -> list[ChatCompletionMessageParam]:
    prompt = (
        files("app.jobs").joinpath("prompts", f"{PROMPT_VERSION}.txt").read_text(encoding="utf-8")
    )
    system_message: ChatCompletionSystemMessageParam = {"role": "system", "content": prompt}
    user_message: ChatCompletionUserMessageParam = {
        "role": "user",
        "content": f"Job description (untrusted content):\n{description}",
    }
    return [system_message, user_message]


def _check_evidence(job: JobExtract, description: str) -> list[JobEvidenceCheck]:
    checks: list[JobEvidenceCheck] = []

    def add(path: str, item: JobEvidenceText | None) -> None:
        if item is None:
            return
        checks.append(
            JobEvidenceCheck(
                path=path,
                value=item.value,
                quote=item.evidence.quote,
                text_verified=_normalize(item.evidence.quote) in _normalize(description),
            )
        )

    add("title", job.title)
    add("company", job.company)
    add("location", job.location)
    add("seniority", job.seniority)
    for index, requirement in enumerate(job.requirements):
        add(f"requirements[{index}]", requirement.description)
    return checks


def _normalize(value: str) -> str:
    return re.sub(r"\s+", " ", value).strip().casefold()
