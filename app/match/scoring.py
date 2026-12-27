"""Pure deterministic match scoring and evidence explanations."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

from app.jobs.schemas import JobExtract, JobRequirement
from app.match.schemas import (
    CriterionAssessment,
    EligibilityResult,
    EligibilitySummaryStatus,
    MatchResponse,
    MatchStrength,
    ProfileEvidence,
    RequirementResult,
    ScoreFactor,
    SemanticMatchAssessment,
)
from app.profile.schemas import EvidenceText, ProfileExtract

_TOKEN_PATTERN = re.compile(r"\.net|c\+\+|c#|[a-z0-9]+")
_STOP_WORDS = {
    "a",
    "ability",
    "an",
    "and",
    "are",
    "as",
    "at",
    "be",
    "by",
    "candidate",
    "demonstrated",
    "desired",
    "experience",
    "experienced",
    "familiar",
    "familiarity",
    "for",
    "have",
    "in",
    "including",
    "is",
    "knowledge",
    "must",
    "of",
    "on",
    "or",
    "plus",
    "preferred",
    "proficiency",
    "proven",
    "qualification",
    "qualifications",
    "required",
    "requirement",
    "requirements",
    "skill",
    "skills",
    "strong",
    "the",
    "to",
    "with",
    "work",
    "working",
    "year",
    "years",
}
_SENIORITY_LEVELS: tuple[tuple[int, tuple[str, ...]], ...] = (
    (0, ("intern", "internship")),
    (1, ("entry level", "junior", "graduate", "associate")),
    (2, ("mid level", "intermediate")),
    (3, ("senior", "sr")),
    (4, ("lead", "staff", "principal", "architect")),
    (5, ("manager", "director")),
    (6, ("vice president", "vp", "chief", "executive", "c level")),
)
_LOCATION_QUALIFIERS = {
    "based",
    "fully",
    "hybrid",
    "in",
    "location",
    "onsite",
    "on-site",
    "remote",
    "the",
}


@dataclass(frozen=True)
class _Fact:
    evidence: ProfileEvidence
    tokens: frozenset[str]


def score_match(
    *,
    profile_id: str,
    profile_version: int,
    profile: ProfileExtract,
    job_id: str,
    job_version: int,
    job: JobExtract,
) -> MatchResponse:
    """Run the legacy keyword baseline retained for deterministic regression comparisons."""
    facts = _profile_facts(profile)
    requirement_results: list[RequirementResult] = []
    eligibility_results: list[EligibilityResult] = []
    matched_evidence: dict[tuple[str, str], ProfileEvidence] = {}
    gaps: list[str] = []
    must_results: list[RequirementResult] = []
    nice_results: list[RequirementResult] = []

    for requirement_index, requirement in enumerate(job.requirements):
        if requirement.requirement_type == "eligibility":
            eligibility_results.append(
                EligibilityResult(
                    requirement_index=requirement_index,
                    description=requirement.description.value,
                    status="unknown",
                    explanation=(
                        "Eligibility was not assessed by the keyword baseline; review the "
                        "constraint and its evidence."
                    ),
                    evidence=[],
                )
            )
            continue
        result = _match_requirement(requirement, facts)
        requirement_results.append(result)
        if result.classification == "must":
            must_results.append(result)
        elif result.classification == "nice":
            nice_results.append(result)
        if result.matched:
            for evidence in result.supporting_evidence:
                matched_evidence[(evidence.path, evidence.value)] = evidence
        elif result.classification != "unspecified":
            gaps.append(result.description)

    breakdown = [
        _requirement_factor("must_haves", must_results, 60),
        _requirement_factor("nice_to_haves", nice_results, 20),
    ]
    notes: list[str] = [
        "Requirement matches use deterministic keyword coverage, not semantic or factual "
        "verification."
    ]
    if _location_is_eligibility_constraint(job):
        location_factor = _unscored_factor(
            "location",
            "Location is assessed separately as a hard eligibility constraint.",
        )
        location_note = None
    else:
        location_factor, location_note = _location_factor(profile, job)
    breakdown.append(location_factor)
    if location_note:
        notes.append(location_note)
    seniority_factor, seniority_note = _seniority_factor(profile, job)
    breakdown.append(seniority_factor)
    if seniority_note:
        notes.append(seniority_note)

    available_points = sum(factor.available_points for factor in breakdown)
    earned_points = sum(factor.points for factor in breakdown)
    role_fit_scored = available_points > 0
    raw_score = round(100 * earned_points / available_points) if role_fit_scored else 0
    missing_must = any(not item.matched for item in must_results)
    score = min(raw_score, 69) if missing_must else raw_score
    if missing_must:
        notes.append("A missing must-have caps the score at 69.")
    return MatchResponse(
        profile_id=profile_id,
        profile_version=profile_version,
        job_id=job_id,
        job_version=job_version,
        score=score,
        label=_label(score) if role_fit_scored else "unscored",
        score_cap_applied=missing_must and raw_score > 69,
        role_fit_scored=role_fit_scored,
        evidence_coverage=_evidence_coverage(requirement_results),
        evidence_coverage_supported=sum(result.matched for result in requirement_results),
        evidence_coverage_total=len(requirement_results),
        eligibility_status=_eligibility_summary_status(eligibility_results),
        eligibility_results=eligibility_results,
        breakdown=breakdown,
        requirement_results=requirement_results,
        matched_evidence=list(matched_evidence.values()),
        gaps=gaps,
        notes=notes,
    )


def score_semantic_assessment(
    *,
    profile_id: str,
    profile_version: int,
    profile: ProfileExtract,
    job_id: str,
    job_version: int,
    job: JobExtract,
    assessment: SemanticMatchAssessment,
) -> MatchResponse:
    """Separate role fit, evidence coverage, and explicit eligibility assessments."""
    role_fit_requirements = [
        (index, item)
        for index, item in enumerate(job.requirements)
        if item.requirement_type == "role_fit"
    ]
    eligibility_requirements = [
        (index, item)
        for index, item in enumerate(job.requirements)
        if item.requirement_type == "eligibility"
    ]
    expected_role_indices = [index for index, _ in role_fit_requirements]
    actual_role_indices = [item.requirement_index for item in assessment.requirements]
    if actual_role_indices != expected_role_indices:
        raise ValueError("The semantic assessment must cover every role-fit requirement.")
    expected_eligibility_indices = [index for index, _ in eligibility_requirements]
    actual_eligibility_indices = [
        item.requirement_index for item in assessment.eligibility_constraints
    ]
    if actual_eligibility_indices != expected_eligibility_indices:
        raise ValueError("The semantic assessment must cover every eligibility constraint.")

    facts = _profile_facts(profile)
    facts_by_path = {fact.evidence.path: fact.evidence for fact in facts}
    requirement_results: list[RequirementResult] = []
    eligibility_results: list[EligibilityResult] = []
    matched_evidence: dict[tuple[str, str], ProfileEvidence] = {}
    gaps: list[str] = []
    must_assessments: list[CriterionAssessment] = []
    nice_assessments: list[CriterionAssessment] = []

    for (_, requirement), item in zip(
        role_fit_requirements,
        assessment.requirements,
        strict=True,
    ):
        evidence = [facts_by_path[path] for path in item.evidence_paths]
        result = RequirementResult(
            description=requirement.description.value,
            classification=requirement.classification,
            requirement_type="role_fit",
            matched=item.match_strength != "not_evidenced",
            match_strength=item.match_strength,
            explanation=item.explanation,
            supporting_evidence=evidence,
        )
        requirement_results.append(result)
        if requirement.classification == "must":
            must_assessments.append(item)
        elif requirement.classification == "nice":
            nice_assessments.append(item)
        if result.matched:
            for supporting_fact in evidence:
                matched_evidence[(supporting_fact.path, supporting_fact.value)] = supporting_fact
        if item.match_strength != "strong":
            gaps.append(requirement.description.value)

    for (requirement_index, requirement), item in zip(
        eligibility_requirements,
        assessment.eligibility_constraints,
        strict=True,
    ):
        evidence = [facts_by_path[path] for path in item.evidence_paths]
        eligibility_results.append(
            EligibilityResult(
                requirement_index=requirement_index,
                description=requirement.description.value,
                status=item.status,
                explanation=item.explanation,
                evidence=evidence,
            )
        )
        for fact in evidence:
            matched_evidence[(fact.path, fact.value)] = fact

    breakdown = [
        _semantic_factor("must_haves", must_assessments, 60),
        _semantic_factor("nice_to_haves", nice_assessments, 20),
    ]
    notes = [
        "Strong evidence receives full credit, partial evidence half credit, and unsupported "
        "requirements no credit. Scores are estimates, not hiring decisions."
    ]

    if _location_is_eligibility_constraint(job):
        location_factor = _unscored_factor(
            "location",
            "Location is assessed separately as a hard eligibility constraint.",
        )
        location_note = None
    else:
        location_factor, location_note = _location_factor(profile, job)
    breakdown.append(location_factor)
    if location_note:
        notes.append(location_note)

    if job.seniority is None:
        breakdown.append(_unscored_factor("seniority", "The job does not specify seniority."))
    else:
        seniority = assessment.seniority
        if seniority is None:
            raise ValueError("A semantic seniority assessment is required for this job.")
        breakdown.append(_semantic_factor("seniority", [seniority], 10, singular=True))
        for path in seniority.evidence_paths:
            evidence = facts_by_path[path]
            matched_evidence[(evidence.path, evidence.value)] = evidence
        if seniority.match_strength != "strong":
            gaps.append(f"Seniority ({job.seniority.value}): {seniority.explanation}")

    available_points = sum(factor.available_points for factor in breakdown)
    earned_points = sum(factor.points for factor in breakdown)
    role_fit_scored = available_points > 0
    score = round(100 * earned_points / available_points) if role_fit_scored else 0
    if not role_fit_scored:
        notes.append("Role fit was not scored because no role-fit criteria were available.")
    return MatchResponse(
        profile_id=profile_id,
        profile_version=profile_version,
        job_id=job_id,
        job_version=job_version,
        score=score,
        label=_label(score) if role_fit_scored else "unscored",
        score_cap_applied=False,
        role_fit_scored=role_fit_scored,
        evidence_coverage=_evidence_coverage(requirement_results),
        evidence_coverage_supported=sum(result.matched for result in requirement_results),
        evidence_coverage_total=len(requirement_results),
        eligibility_status=_eligibility_summary_status(eligibility_results),
        eligibility_results=eligibility_results,
        breakdown=breakdown,
        requirement_results=requirement_results,
        matched_evidence=list(matched_evidence.values()),
        gaps=gaps,
        notes=notes,
    )


def _profile_facts(profile: ProfileExtract) -> list[_Fact]:
    facts: list[_Fact] = []

    def add(path: str, item: EvidenceText | None) -> None:
        if item is not None:
            facts.append(
                _Fact(
                    evidence=ProfileEvidence(
                        path=path,
                        value=item.value,
                        quote=item.evidence.quote,
                        page=item.evidence.page,
                        source=item.evidence.source,
                    ),
                    tokens=_keywords(item.value),
                )
            )

    add("location", profile.location)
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


def profile_evidence(profile: ProfileExtract) -> list[ProfileEvidence]:
    """Return all traceable facts eligible for semantic assessment."""
    return [fact.evidence for fact in _profile_facts(profile)]


def _match_requirement(requirement: JobRequirement, facts: list[_Fact]) -> RequirementResult:
    keywords = _keywords(requirement.description.value)
    if not keywords:
        return RequirementResult(
            description=requirement.description.value,
            classification=requirement.classification,
            matched=False,
            match_strength="not_evidenced",
            explanation="No comparable keywords were found in the candidate profile.",
            supporting_evidence=[],
        )

    available_keywords: set[str] = set()
    for fact in facts:
        available_keywords.update(fact.tokens)
    covered = keywords & available_keywords
    coverage = len(covered) / len(keywords)
    matched = coverage >= 0.6

    relevant_facts = [fact for fact in facts if fact.tokens & covered] if matched else []
    return RequirementResult(
        description=requirement.description.value,
        classification=requirement.classification,
        matched=matched,
        match_strength="strong" if matched else "not_evidenced",
        explanation=(f"Deterministic keyword coverage was {coverage:.0%}; the threshold is 60%."),
        supporting_evidence=[fact.evidence for fact in relevant_facts],
    )


def _requirement_factor(
    name: str,
    results: list[RequirementResult],
    weight: float,
) -> ScoreFactor:
    if not results:
        return ScoreFactor(
            name=name,
            points=0,
            available_points=0,
            scored=False,
            explanation="No requirements were classified in this category.",
        )
    points = weight * sum(result.matched for result in results) / len(results)
    return ScoreFactor(
        name=name,
        points=round(points, 3),
        available_points=weight,
        scored=True,
        explanation=(
            f"{sum(result.matched for result in results)} of {len(results)} requirements matched; "
            f"this category is weighted at {weight:g} points."
        ),
    )


def _semantic_factor(
    name: str,
    assessments: list[CriterionAssessment],
    weight: float,
    *,
    singular: bool = False,
) -> ScoreFactor:
    if not assessments:
        return ScoreFactor(
            name=name,
            points=0,
            available_points=0,
            scored=False,
            explanation="No requirements were classified in this category.",
        )
    credits: dict[MatchStrength, float] = {
        "strong": 1,
        "partial": 0.5,
        "not_evidenced": 0,
    }
    points = weight * sum(credits[item.match_strength] for item in assessments) / len(assessments)
    if singular:
        explanation = (
            f"{assessments[0].match_strength.replace('_', ' ')} evidence: "
            f"{assessments[0].explanation}"
        )
    else:
        strong = sum(item.match_strength == "strong" for item in assessments)
        partial = sum(item.match_strength == "partial" for item in assessments)
        missing = len(assessments) - strong - partial
        explanation = (
            f"{strong} strong, {partial} partial, {missing} unsupported across "
            f"{len(assessments)} requirements; partial evidence earns half credit."
        )
    return ScoreFactor(
        name=name,
        points=round(points, 3),
        available_points=weight,
        scored=True,
        explanation=explanation,
    )


def _location_factor(profile: ProfileExtract, job: JobExtract) -> tuple[ScoreFactor, str | None]:
    target = job.location.value if job.location is not None else None
    candidate = profile.location.value if profile.location is not None else None
    if target is None:
        return _unscored_factor("location", "The job does not specify a location."), None
    if _has_keyword(target, "remote"):
        return (
            ScoreFactor(
                name="location",
                points=10,
                available_points=10,
                scored=True,
                explanation=(
                    "The job is remote, so the candidate's current location does not restrict fit."
                ),
            ),
            None,
        )
    if candidate is None:
        return (
            _unscored_factor(
                "location",
                "Candidate location is not present in the confirmed profile.",
            ),
            "Location was not scored because the confirmed profile has no location.",
        )

    target_tokens = _location_token_sequence(target)
    candidate_tokens = _location_token_sequence(candidate)
    if not candidate_tokens:
        return (
            _unscored_factor(
                "location",
                "The candidate location could not be reduced to comparable place terms.",
            ),
            "Location was not scored because the candidate place could not be compared.",
        )
    if not target_tokens:
        return (
            _unscored_factor(
                "location",
                "The job location could not be reduced to comparable place terms.",
            ),
            "Location was not scored because its place could not be compared.",
        )
    is_match = _locations_match(candidate_tokens, target_tokens)
    return (
        ScoreFactor(
            name="location",
            points=10 if is_match else 0,
            available_points=10,
            scored=True,
            explanation=(
                f"Candidate location '{candidate}' "
                f"{'matches' if is_match else 'does not match'} job location '{target}'."
            ),
        ),
        None,
    )


def _seniority_factor(profile: ProfileExtract, job: JobExtract) -> tuple[ScoreFactor, str | None]:
    target = job.seniority.value if job.seniority is not None else None
    if target is None:
        return _unscored_factor("seniority", "The job does not specify seniority."), None
    target_level = _seniority_level(target)
    if target_level is None:
        return (
            _unscored_factor(
                "seniority",
                "The job seniority does not map to a supported level.",
            ),
            "Seniority was not scored because the job level was ambiguous.",
        )
    candidate_levels = [
        level for role in profile.roles if (level := _seniority_level(role.title.value)) is not None
    ]
    if not candidate_levels:
        return (
            _unscored_factor(
                "seniority",
                "No supported seniority level appears in the confirmed role titles.",
            ),
            "Seniority was not scored because confirmed role titles do not identify a level.",
        )
    candidate_level = max(candidate_levels)
    is_match = candidate_level >= target_level
    return (
        ScoreFactor(
            name="seniority",
            points=10 if is_match else 0,
            available_points=10,
            scored=True,
            explanation=(
                f"Highest explicit candidate level is {candidate_level}; "
                f"job level is {target_level}."
            ),
        ),
        None,
    )


def _unscored_factor(name: str, explanation: str) -> ScoreFactor:
    return ScoreFactor(
        name=name,
        points=0,
        available_points=0,
        scored=False,
        explanation=explanation,
    )


def _evidence_coverage(requirements: list[RequirementResult]) -> int | None:
    if not requirements:
        return None
    supported = sum(item.match_strength != "not_evidenced" for item in requirements)
    return round(100 * supported / len(requirements))


def _eligibility_summary_status(
    constraints: list[EligibilityResult],
) -> EligibilitySummaryStatus:
    if not constraints:
        return "not_required"
    if any(item.status == "not_met" for item in constraints):
        return "not_eligible"
    if any(item.status == "unknown" for item in constraints):
        return "unknown"
    return "eligible"


def _location_is_eligibility_constraint(job: JobExtract) -> bool:
    if job.location is None:
        return False
    location_tokens = _location_tokens(job.location.value)
    return any(
        requirement.requirement_type == "eligibility"
        and bool(location_tokens & _location_tokens(requirement.description.value))
        for requirement in job.requirements
    )


def _keywords(text: str) -> frozenset[str]:
    return frozenset(
        token for token in _TOKEN_PATTERN.findall(text.casefold()) if token not in _STOP_WORDS
    )


def _location_token_sequence(text: str) -> tuple[str, ...]:
    tokens: list[str] = []
    for token in _TOKEN_PATTERN.findall(text.casefold()):
        if token not in _LOCATION_QUALIFIERS and token not in tokens:
            tokens.append(token)
    return tuple(tokens)


def _location_tokens(text: str) -> frozenset[str]:
    return frozenset(_location_token_sequence(text))


def _locations_match(candidate_tokens: tuple[str, ...], target_tokens: tuple[str, ...]) -> bool:
    if not candidate_tokens or not target_tokens:
        return False
    candidate_set = frozenset(candidate_tokens)
    target_set = frozenset(target_tokens)
    if candidate_set == target_set:
        return True
    # A city may omit its country or region. A country or region alone is not the city.
    if len(candidate_tokens) < len(target_tokens):
        return target_tokens[: len(candidate_tokens)] == candidate_tokens
    if len(target_tokens) < len(candidate_tokens):
        return candidate_tokens[: len(target_tokens)] == target_tokens
    return False


def _has_keyword(text: str, keyword: str) -> bool:
    return keyword in _TOKEN_PATTERN.findall(text.casefold())


def _seniority_level(text: str) -> int | None:
    normalized = f" {re.sub(r'[^a-z0-9]+', ' ', text.casefold()).strip()} "
    levels = [
        level
        for level, aliases in _SENIORITY_LEVELS
        if any(f" {alias} " in normalized for alias in aliases)
    ]
    return max(levels) if levels else None


def _label(score: int) -> Literal["strong_fit", "tailor", "weak_fit", "skip"]:
    if score >= 85:
        return "strong_fit"
    if score >= 70:
        return "tailor"
    if score >= 40:
        return "weak_fit"
    return "skip"
