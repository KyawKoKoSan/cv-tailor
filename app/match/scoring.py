"""Pure deterministic match scoring and evidence explanations."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

from app.jobs.schemas import JobExtract, JobRequirement
from app.match.schemas import (
    MatchResponse,
    ProfileEvidence,
    RequirementResult,
    ScoreFactor,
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
    """Score only explicit must/nice requirements plus available location/seniority."""
    facts = _profile_facts(profile)
    requirement_results: list[RequirementResult] = []
    matched_evidence: dict[tuple[str, str], ProfileEvidence] = {}
    gaps: list[str] = []
    must_results: list[RequirementResult] = []
    nice_results: list[RequirementResult] = []

    for requirement in job.requirements:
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
    if not available_points:
        raise ValueError(
            "This job has no must-have, nice-to-have, seniority, or location criteria to score."
        )
    raw_score = round(100 * earned_points / available_points)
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
        label=_label(score),
        score_cap_applied=missing_must and raw_score > 69,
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
                    ),
                    tokens=_keywords(item.value),
                )
            )

    for index, role in enumerate(profile.roles):
        prefix = f"roles[{index}]"
        add(f"{prefix}.title", role.title)
        for bullet_index, bullet in enumerate(role.bullets):
            add(f"{prefix}.bullets[{bullet_index}]", bullet)
    for index, item in enumerate(profile.skills):
        add(f"skills[{index}]", item)
    for index, item in enumerate(profile.education):
        add(f"education[{index}]", item)
    for index, item in enumerate(profile.languages):
        add(f"languages[{index}]", item)
    return facts


def _match_requirement(requirement: JobRequirement, facts: list[_Fact]) -> RequirementResult:
    keywords = _keywords(requirement.description.value)
    if not keywords:
        return RequirementResult(
            description=requirement.description.value,
            classification=requirement.classification,
            matched=False,
            keyword_coverage=0,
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
        keyword_coverage=round(coverage, 3),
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

    target_tokens = _location_tokens(target)
    candidate_tokens = _location_tokens(candidate)
    if not target_tokens:
        return (
            _unscored_factor(
                "location",
                "The job location could not be reduced to comparable place terms.",
            ),
            "Location was not scored because its place could not be compared.",
        )
    is_match = target_tokens <= candidate_tokens
    return (
        ScoreFactor(
            name="location",
            points=10 if is_match else 0,
            available_points=10,
            scored=True,
            explanation=(
                f"Candidate location '{candidate}' "
                f"{'matches' if is_match else 'does not contain'} job location '{target}'."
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


def _keywords(text: str) -> frozenset[str]:
    return frozenset(
        token for token in _TOKEN_PATTERN.findall(text.casefold()) if token not in _STOP_WORDS
    )


def _location_tokens(text: str) -> frozenset[str]:
    return frozenset(
        token
        for token in _TOKEN_PATTERN.findall(text.casefold())
        if token not in _LOCATION_QUALIFIERS
    )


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
