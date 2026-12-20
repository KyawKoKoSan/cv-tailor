"""Generate and validate a tailored CV draft."""

from __future__ import annotations

import difflib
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
from app.jobs.schemas import JobExtract
from app.match.schemas import MatchResponse
from app.profile.schemas import EvidenceText, ProfileExtract, ProfileVersionResponse
from app.rewrite.schemas import (
    ClaimViolation,
    CvClaim,
    CvDocument,
    CvDraftResponse,
    DraftRequest,
)
from app.rewrite.store import save_draft

PROMPT_VERSION = "draft_cv_v3"
_TOKEN_PATTERN = re.compile(r"\.net|c\+\+|c#|[a-z0-9]+")


async def draft_cv(
    request: DraftRequest,
    profile: ProfileVersionResponse,
    job: JobExtract,
    job_version: int,
    match: MatchResponse,
) -> CvDraftResponse:
    """Generate a claim-linked CV only for an eligible match."""
    if match.label not in {"strong_fit", "tailor"}:
        raise llm.LLMOutputError(
            "Tailored CV drafts are available only for strong_fit or tailor matches."
        )

    messages = _messages(profile.profile, job, match)
    document: CvDocument | None = None
    violations: list[ClaimViolation] = []
    for attempt in range(2):
        try:
            document = await llm.complete(
                messages,
                CvDocument,
                operation="cv_drafting",
            )
            _set_contact_claims(document, profile.profile)
            violations = validate_claims(document, profile.profile)
            if not violations:
                break
        except ValidationError as exc:
            violations = [
                ClaimViolation(path="document", message=str(exc.errors(include_url=False)))
            ]
        if attempt == 1:
            document = None
            break
        messages.append(
            {
                "role": "user",
                "content": (
                    "The proposed CV failed claim validation. Correct the document and return "
                    f"the complete document. Violations: {violations}"
                ),
            }
        )

    if document is None or violations:
        raise llm.LLMOutputError(
            "The model returned claims that could not be verified against the confirmed profile."
        )

    set_claim_origins(document, profile.profile)
    draft_id = uuid.uuid4().hex
    diff = build_diff(profile.profile, document)
    created_at = save_draft(
        draft_id=draft_id,
        profile_id=request.profile_id,
        profile_version=profile.version,
        job_id=request.job_id,
        job_version=job_version,
        match=match,
        document=document,
        diff=diff,
    )
    return CvDraftResponse(
        draft_id=draft_id,
        version=1,
        profile_id=request.profile_id,
        profile_version=profile.version,
        job_id=request.job_id,
        job_version=job_version,
        match_score=match.score,
        match_label=match.label,
        created_at=created_at,
        document=document,
        claim_violations=[],
        diff=diff,
    )


def validate_claims(document: CvDocument, profile: ProfileExtract) -> list[ClaimViolation]:
    """Ensure every claim cites a real profile path and does not add new numeric facts."""
    facts = _profile_facts(profile)
    violations: list[ClaimViolation] = []

    def check(path: str, claim: CvClaim | None) -> None:
        if claim is None:
            return
        unsupported_paths = [source for source in claim.source_paths if source not in facts]
        if unsupported_paths:
            violations.append(
                ClaimViolation(
                    path=path,
                    message=f"Unknown source paths: {', '.join(unsupported_paths)}.",
                )
            )
            return
        source_text = " ".join(facts[source] for source in claim.source_paths)
        source_numbers = set(re.findall(r"\d+(?:[.,]\d+)?", source_text))
        claim_numbers = set(re.findall(r"\d+(?:[.,]\d+)?", claim.text))
        missing_numbers = sorted(claim_numbers - source_numbers)
        if missing_numbers:
            violations.append(
                ClaimViolation(
                    path=path,
                    message=f"Numeric claims are not supported by the cited profile fields: "
                    f"{', '.join(missing_numbers)}.",
                )
            )
        if not _has_source_language(claim.text, source_text):
            violations.append(
                ClaimViolation(
                    path=path,
                    message=(
                        "The claim has insufficient wording overlap with its cited profile fields."
                    ),
                )
            )

    check("full_name", document.full_name)
    check("location", document.location)
    check("summary", document.summary)
    check("email", document.email)
    check("phone", document.phone)
    check("linkedin_url", document.linkedin_url)
    check("github_url", document.github_url)
    check("portfolio_url", document.portfolio_url)
    for index, item in enumerate(document.skills):
        check(f"skills[{index}]", item)
    for index, experience in enumerate(document.experience):
        prefix = f"experience[{index}]"
        check(f"{prefix}.title", experience.title)
        check(f"{prefix}.company", experience.company)
        check(f"{prefix}.start_date", experience.start_date)
        check(f"{prefix}.end_date", experience.end_date)
        for bullet_index, bullet in enumerate(experience.bullets):
            check(f"{prefix}.bullets[{bullet_index}]", bullet)
    for index, item in enumerate(document.education):
        check(f"education[{index}]", item)
    for index, item in enumerate(document.languages):
        check(f"languages[{index}]", item)
    for index, item in enumerate(document.projects):
        check(f"projects[{index}]", item)
    for index, item in enumerate(document.certifications):
        check(f"certifications[{index}]", item)
    for index, item in enumerate(document.awards):
        check(f"awards[{index}]", item)
    for index, item in enumerate(document.publications):
        check(f"publications[{index}]", item)
    return violations


def _messages(
    profile: ProfileExtract,
    job: JobExtract,
    match: MatchResponse,
) -> list[ChatCompletionMessageParam]:
    prompt = (
        files("app.rewrite")
        .joinpath("prompts", f"{PROMPT_VERSION}.txt")
        .read_text(encoding="utf-8")
    )
    system_message: ChatCompletionSystemMessageParam = {"role": "system", "content": prompt}
    profile_for_model = profile.model_copy(
        update={
            "email": None,
            "phone": None,
            "linkedin_url": None,
            "github_url": None,
            "portfolio_url": None,
        }
    )
    user_message: ChatCompletionUserMessageParam = {
        "role": "user",
        "content": (
            f"Confirmed profile:\n{profile_for_model.model_dump_json(indent=2)}\n\n"
            f"Reviewed job:\n{job.model_dump_json(indent=2)}\n\n"
            f"Explainable match:\n{match.model_dump_json(indent=2)}"
        ),
    }
    return [system_message, user_message]


def _profile_facts(profile: ProfileExtract) -> dict[str, str]:
    facts: dict[str, str] = {}

    def add(path: str, item: EvidenceText | None) -> None:
        if item is not None:
            facts[path] = item.value

    add("full_name", profile.full_name)
    add("location", profile.location)
    add("email", profile.email)
    add("phone", profile.phone)
    add("linkedin_url", profile.linkedin_url)
    add("github_url", profile.github_url)
    add("portfolio_url", profile.portfolio_url)
    for index, role in enumerate(profile.roles):
        prefix = f"roles[{index}]"
        add(f"{prefix}.title", role.title)
        add(f"{prefix}.company", role.company)
        add(f"{prefix}.start_date", role.start_date)
        add(f"{prefix}.end_date", role.end_date)
        for bullet_index, bullet in enumerate(role.bullets):
            add(f"{prefix}.bullets[{bullet_index}]", bullet)
    for index, item in enumerate(profile.skills):
        add(f"skills[{index}]", item)
    for index, item in enumerate(profile.education):
        add(f"education[{index}]", item)
    for index, item in enumerate(profile.languages):
        add(f"languages[{index}]", item)
    for index, item in enumerate(profile.projects):
        add(f"projects[{index}]", item)
    for index, item in enumerate(profile.certifications):
        add(f"certifications[{index}]", item)
    for index, item in enumerate(profile.awards):
        add(f"awards[{index}]", item)
    for index, item in enumerate(profile.publications):
        add(f"publications[{index}]", item)
    return facts


def _set_contact_claims(document: CvDocument, profile: ProfileExtract) -> None:
    document.email = _contact_claim(profile.email, "email")
    document.phone = _contact_claim(profile.phone, "phone")
    document.linkedin_url = _contact_claim(profile.linkedin_url, "linkedin_url")
    document.github_url = _contact_claim(profile.github_url, "github_url")
    document.portfolio_url = _contact_claim(profile.portfolio_url, "portfolio_url")


def _contact_claim(item: EvidenceText | None, path: str) -> CvClaim | None:
    if item is None:
        return None
    return CvClaim(text=item.value, source_paths=[path])


def set_claim_origins(document: CvDocument, profile: ProfileExtract) -> None:
    origins = _profile_fact_origins(profile)
    for claim in _document_claims(document):
        cited_origins = {origins[path] for path in claim.source_paths if path in origins}
        if cited_origins == {"cv", "user_confirmed"}:
            claim.source_origin = "mixed"
        elif "user_confirmed" in cited_origins:
            claim.source_origin = "user_confirmed"
        else:
            claim.source_origin = "cv"


def _profile_fact_origins(profile: ProfileExtract) -> dict[str, str]:
    origins: dict[str, str] = {}

    def add(path: str, item: EvidenceText | None) -> None:
        if item is not None:
            origins[path] = item.evidence.source

    add("full_name", profile.full_name)
    add("location", profile.location)
    add("email", profile.email)
    add("phone", profile.phone)
    add("linkedin_url", profile.linkedin_url)
    add("github_url", profile.github_url)
    add("portfolio_url", profile.portfolio_url)
    for index, role in enumerate(profile.roles):
        prefix = f"roles[{index}]"
        add(f"{prefix}.title", role.title)
        add(f"{prefix}.company", role.company)
        add(f"{prefix}.start_date", role.start_date)
        add(f"{prefix}.end_date", role.end_date)
        for bullet_index, bullet in enumerate(role.bullets):
            add(f"{prefix}.bullets[{bullet_index}]", bullet)
    for index, item in enumerate(profile.skills):
        add(f"skills[{index}]", item)
    for index, item in enumerate(profile.education):
        add(f"education[{index}]", item)
    for index, item in enumerate(profile.languages):
        add(f"languages[{index}]", item)
    for index, item in enumerate(profile.projects):
        add(f"projects[{index}]", item)
    for index, item in enumerate(profile.certifications):
        add(f"certifications[{index}]", item)
    for index, item in enumerate(profile.awards):
        add(f"awards[{index}]", item)
    for index, item in enumerate(profile.publications):
        add(f"publications[{index}]", item)
    return origins


def _document_claims(document: CvDocument) -> list[CvClaim]:
    claims = [document.full_name]
    claims.extend(
        claim
        for claim in (
            document.location,
            document.summary,
            document.email,
            document.phone,
            document.linkedin_url,
            document.github_url,
            document.portfolio_url,
        )
        if claim is not None
    )
    claims.extend(document.skills)
    claims.extend(document.education)
    claims.extend(document.languages)
    claims.extend(document.projects)
    claims.extend(document.certifications)
    claims.extend(document.awards)
    claims.extend(document.publications)
    for experience in document.experience:
        claims.extend((experience.title, experience.company))
        if experience.start_date:
            claims.append(experience.start_date)
        if experience.end_date:
            claims.append(experience.end_date)
        claims.extend(experience.bullets)
    return claims


def _has_source_language(claim: str, source: str) -> bool:
    claim_tokens = set(_TOKEN_PATTERN.findall(claim.casefold()))
    source_tokens = set(_TOKEN_PATTERN.findall(source.casefold()))
    meaningful = claim_tokens - {
        "a",
        "an",
        "and",
        "as",
        "at",
        "by",
        "for",
        "in",
        "of",
        "on",
        "the",
        "to",
        "with",
    }
    if not meaningful:
        return True
    return len(meaningful & source_tokens) / len(meaningful) >= 0.25


def build_diff(profile: ProfileExtract, document: CvDocument) -> str:
    before = _plain_profile(profile).splitlines(keepends=True)
    after = _plain_document(document).splitlines(keepends=True)
    return "".join(
        difflib.unified_diff(before, after, fromfile="confirmed-profile", tofile="tailored-cv")
    )


def _plain_profile(profile: ProfileExtract) -> str:
    lines: list[str] = []
    if profile.full_name:
        lines.append(profile.full_name.value)
    if profile.location:
        lines.append(profile.location.value)
    contact = [
        item.value
        for item in (
            profile.email,
            profile.phone,
            profile.linkedin_url,
            profile.github_url,
            profile.portfolio_url,
        )
        if item is not None
    ]
    if contact:
        lines.append("Contact: " + " · ".join(contact))
    for role in profile.roles:
        lines.append(f"{role.title.value} — {role.company.value}")
        for bullet in role.bullets:
            lines.append(f"- {bullet.value}")
        if any(
            item is not None and item.evidence.source == "user_confirmed"
            for item in (role.title, role.company, role.start_date, role.end_date, *role.bullets)
        ):
            lines.append("Source: user-confirmed (not in uploaded CV)")
    if profile.skills:
        lines.append("Skills: " + ", ".join(item.value for item in profile.skills))
    for title, items in (
        ("Projects", profile.projects),
        ("Certifications", profile.certifications),
        ("Awards", profile.awards),
        ("Publications", profile.publications),
        ("Education", profile.education),
        ("Languages", profile.languages),
    ):
        if items:
            lines.append(f"{title}: " + "; ".join(item.value for item in items))
    return "\n".join(lines) + "\n"


def _plain_document(document: CvDocument) -> str:
    lines = [document.full_name.text]
    if document.location:
        lines.append(document.location.text)
    contact = [
        claim.text
        for claim in (
            document.email,
            document.phone,
            document.linkedin_url,
            document.github_url,
            document.portfolio_url,
        )
        if claim is not None
    ]
    if contact:
        lines.append("Contact: " + " · ".join(contact))
    if document.summary:
        lines.extend(("Summary", document.summary.text))
    if document.skills:
        lines.append("Skills: " + ", ".join(item.text for item in document.skills))
    for experience in document.experience:
        lines.append(f"{experience.title.text} — {experience.company.text}")
        for bullet in experience.bullets:
            lines.append(f"- {bullet.text}")
        if any(
            claim.source_origin != "cv"
            for claim in (
                experience.title,
                experience.company,
                *experience.bullets,
            )
        ):
            lines.append("Source: includes user-confirmed profile details")
    if document.education:
        lines.append("Education: " + "; ".join(item.text for item in document.education))
    if document.languages:
        lines.append("Languages: " + ", ".join(item.text for item in document.languages))
    for title, items in (
        ("Projects", document.projects),
        ("Certifications", document.certifications),
        ("Awards", document.awards),
        ("Publications", document.publications),
    ):
        if items:
            lines.append(f"{title}: " + "; ".join(item.text for item in items))
    return "\n".join(lines) + "\n"
