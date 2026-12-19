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
from app.jobs.store import save_job_version

PROMPT_VERSION = "extract_job_v1"


async def extract_job(submission: JobSubmission) -> JobExtractionResponse:
    """Extract a job's structured requirements and persist an unconfirmed draft."""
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

    job_id = uuid.uuid4().hex
    checks = _check_evidence(job, description)
    response = JobExtractionResponse(
        job_id=job_id,
        version=1,
        confirmed=False,
        created_at=save_job_version(
            job_id=job_id,
            source_text=description,
            job=job,
            confirmed=False,
            prompt_version=PROMPT_VERSION,
            model=llm.configured_model(),
            evidence_checks=checks,
        ),
        job=job,
        prompt_version=PROMPT_VERSION,
        model=llm.configured_model(),
        evidence_checks=checks,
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
