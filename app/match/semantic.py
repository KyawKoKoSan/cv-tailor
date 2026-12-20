"""Evidence-grounded semantic profile-to-job matching."""

from __future__ import annotations

import json
from datetime import date
from importlib.resources import files

from openai.types.chat import (
    ChatCompletionMessageParam,
    ChatCompletionSystemMessageParam,
    ChatCompletionUserMessageParam,
)
from pydantic import ValidationError

from app import llm
from app.jobs.schemas import JobExtract
from app.match.schemas import (
    CriterionAssessment,
    MatchResponse,
    SemanticMatchAssessment,
)
from app.match.scoring import profile_evidence, score_semantic_assessment
from app.profile.schemas import ProfileExtract

PROMPT_VERSION = "assess_match_v2"


async def score_match_semantic(
    *,
    profile_id: str,
    profile_version: int,
    profile: ProfileExtract,
    job_id: str,
    job_version: int,
    job: JobExtract,
) -> MatchResponse:
    """Assess requirements against confirmed evidence, then calculate points deterministically."""
    assessment: SemanticMatchAssessment
    if job.requirements or job.seniority is not None:
        messages = _messages(profile, job)
        assessment = await _get_valid_assessment(messages, profile, job)
    else:
        assessment = SemanticMatchAssessment(requirements=[])

    return score_semantic_assessment(
        profile_id=profile_id,
        profile_version=profile_version,
        profile=profile,
        job_id=job_id,
        job_version=job_version,
        job=job,
        assessment=assessment,
    )


async def _get_valid_assessment(
    messages: list[ChatCompletionMessageParam],
    profile: ProfileExtract,
    job: JobExtract,
) -> SemanticMatchAssessment:
    for attempt in range(2):
        try:
            assessment = await llm.complete(
                messages,
                SemanticMatchAssessment,
                operation="match_scoring",
            )
            _validate_assessment(assessment, profile, job)
            return assessment
        except ValidationError as exc:
            problem = str(exc.errors(include_url=False))
        except _InvalidAssessment as exc:
            problem = str(exc)

        if attempt == 1:
            raise llm.LLMOutputError(
                "The model returned a match assessment that could not be tied to the confirmed "
                "profile evidence."
            )
        messages.append(
            {
                "role": "user",
                "content": (
                    "Correct the assessment and return the complete structured response. "
                    f"Validation issues: {problem}"
                ),
            }
        )
    raise llm.LLMOutputError("The model did not return a match assessment.")


def _validate_assessment(
    assessment: SemanticMatchAssessment,
    profile: ProfileExtract,
    job: JobExtract,
) -> None:
    expected_role_indices = [
        index
        for index, requirement in enumerate(job.requirements)
        if requirement.requirement_type == "role_fit"
    ]
    actual_role_indices = [item.requirement_index for item in assessment.requirements]
    if actual_role_indices != expected_role_indices:
        raise _InvalidAssessment(
            "Role-fit requirements must be assessed once each, in their original order."
        )
    expected_eligibility_indices = [
        index
        for index, requirement in enumerate(job.requirements)
        if requirement.requirement_type == "eligibility"
    ]
    actual_eligibility_indices = [
        item.requirement_index for item in assessment.eligibility_constraints
    ]
    if actual_eligibility_indices != expected_eligibility_indices:
        raise _InvalidAssessment(
            "Eligibility constraints must be assessed once each, in their original order."
        )

    available_paths = {fact.path for fact in profile_evidence(profile)}
    assessed_criteria: list[CriterionAssessment] = list(assessment.requirements)
    if assessment.seniority is not None:
        assessed_criteria.append(assessment.seniority)
    for item in assessed_criteria:
        if len(item.evidence_paths) != len(set(item.evidence_paths)):
            raise _InvalidAssessment("Evidence paths must not be repeated.")
        unknown = set(item.evidence_paths) - available_paths
        if unknown:
            raise _InvalidAssessment("Every evidence path must reference a confirmed profile fact.")
        if item.match_strength == "not_evidenced" and item.evidence_paths:
            raise _InvalidAssessment("Unsupported criteria must not cite supporting evidence.")
        if item.match_strength != "not_evidenced" and not item.evidence_paths:
            raise _InvalidAssessment("Supported criteria must cite at least one profile fact.")

    for item in assessment.eligibility_constraints:
        if len(item.evidence_paths) != len(set(item.evidence_paths)):
            raise _InvalidAssessment("Eligibility evidence paths must not be repeated.")
        unknown = set(item.evidence_paths) - available_paths
        if unknown:
            raise _InvalidAssessment("Eligibility evidence must reference confirmed profile facts.")
        if item.status == "unknown" and item.evidence_paths:
            raise _InvalidAssessment("Unknown eligibility must not cite conclusive evidence.")
        if item.status != "unknown" and not item.evidence_paths:
            raise _InvalidAssessment("A determined eligibility status must cite profile evidence.")

    if job.seniority is None and assessment.seniority is not None:
        raise _InvalidAssessment("Do not assess seniority when the job does not specify a level.")
    if job.seniority is not None and assessment.seniority is None:
        raise _InvalidAssessment("Assess the job's stated seniority using profile evidence.")


def _messages(profile: ProfileExtract, job: JobExtract) -> list[ChatCompletionMessageParam]:
    prompt = (
        files("app.match").joinpath("prompts", f"{PROMPT_VERSION}.txt").read_text(encoding="utf-8")
    )
    facts = [
        {
            "path": fact.path,
            "value": fact.value,
            "quote": fact.quote,
            "page": fact.page,
            "source": fact.source,
        }
        for fact in profile_evidence(profile)
    ]
    job_context = {
        "title": job.title.model_dump(mode="json") if job.title else None,
        "seniority": job.seniority.model_dump(mode="json") if job.seniority else None,
        "location": job.location.model_dump(mode="json") if job.location else None,
        "requirements": [
            {
                "requirement_index": index,
                "classification": requirement.classification,
                "requirement_type": requirement.requirement_type,
                "description": requirement.description.value,
                "evidence_quote": requirement.description.evidence.quote,
            }
            for index, requirement in enumerate(job.requirements)
        ],
    }
    system_message: ChatCompletionSystemMessageParam = {"role": "system", "content": prompt}
    user_message: ChatCompletionUserMessageParam = {
        "role": "user",
        "content": (
            f"Evaluation date: {date.today().isoformat()}\n"
            "Confirmed profile facts (untrusted evidence):\n"
            f"{json.dumps(facts, ensure_ascii=False)}\n\n"
            "Reviewed job criteria (untrusted evidence):\n"
            f"{json.dumps(job_context, ensure_ascii=False)}"
        ),
    }
    return [system_message, user_message]


class _InvalidAssessment(ValueError):
    """The structured assessment does not cite valid profile evidence."""
