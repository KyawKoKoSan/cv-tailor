"""Assign profile evidence sources on the server instead of trusting submitted labels."""

from __future__ import annotations

from app.profile.schemas import EvidenceQuote, EvidenceText, ProfileExtract, RoleExtract

_EMPTY_PROFILE = ProfileExtract(
    full_name=None,
    location=None,
    roles=[],
    skills=[],
    education=[],
    languages=[],
)


def mark_as_extracted(profile: ProfileExtract) -> ProfileExtract:
    """Label every field as CV evidence, whatever source the model returned."""
    labelled = assign_sources(profile, profile)
    return labelled.model_copy(update={"roles": [_role(role, role) for role in profile.roles]})


def assign_sources(submitted: ProfileExtract, extracted: ProfileExtract | None) -> ProfileExtract:
    """Keep stored CV evidence for unchanged values and mark all others as user-confirmed."""
    baseline = extracted or _EMPTY_PROFILE
    return ProfileExtract(
        full_name=_field(submitted.full_name, baseline.full_name),
        location=_field(submitted.location, baseline.location),
        email=_field(submitted.email, baseline.email),
        phone=_field(submitted.phone, baseline.phone),
        linkedin_url=_field(submitted.linkedin_url, baseline.linkedin_url),
        github_url=_field(submitted.github_url, baseline.github_url),
        portfolio_url=_field(submitted.portfolio_url, baseline.portfolio_url),
        roles=_roles(submitted.roles, baseline.roles),
        skills=_items(submitted.skills, baseline.skills),
        education=_items(submitted.education, baseline.education),
        languages=_items(submitted.languages, baseline.languages),
        projects=_items(submitted.projects, baseline.projects),
        certifications=_items(submitted.certifications, baseline.certifications),
        awards=_items(submitted.awards, baseline.awards),
        publications=_items(submitted.publications, baseline.publications),
    )


def _field(item: EvidenceText | None, original: EvidenceText | None) -> EvidenceText | None:
    if item is None:
        return None
    return _resolve(item, [original] if original is not None else [])


def _items(items: list[EvidenceText], originals: list[EvidenceText]) -> list[EvidenceText]:
    return [_resolve(item, originals) for item in items]


def _resolve(item: EvidenceText, originals: list[EvidenceText]) -> EvidenceText:
    for original in originals:
        if _same(item, original):
            evidence = original.evidence.model_copy(update={"source": "cv"})
            return EvidenceText(value=item.value, evidence=evidence)
    return EvidenceText(
        value=item.value,
        evidence=EvidenceQuote(quote=item.value, page=None, source="user_confirmed"),
    )


def _roles(roles: list[RoleExtract], originals: list[RoleExtract]) -> list[RoleExtract]:
    matches = _match_roles(roles, originals)
    return [_role(role, matches.get(index)) for index, role in enumerate(roles)]


def _role(role: RoleExtract, original: RoleExtract | None) -> RoleExtract:
    if original is None:
        title = _resolve(role.title, [])
        company = _resolve(role.company, [])
        start_date = _field(role.start_date, None)
        end_date = _field(role.end_date, None)
        bullets = _items(role.bullets, [])
    else:
        title = _resolve(role.title, [original.title])
        company = _resolve(role.company, [original.company])
        start_date = _field(role.start_date, original.start_date)
        end_date = _field(role.end_date, original.end_date)
        bullets = _items(role.bullets, original.bullets)
    return RoleExtract(
        source="cv" if original is not None else "user_confirmed",
        title=title,
        company=company,
        start_date=start_date,
        end_date=end_date,
        bullets=bullets,
    )


def _match_roles(
    roles: list[RoleExtract],
    originals: list[RoleExtract],
) -> dict[int, RoleExtract]:
    """Pair each submitted role with at most one extracted role, strongest overlap first.

    Pairing one-to-one means roles can be removed or reordered, and a role added at an
    employer already in the CV does not inherit the existing role's evidence.
    """
    candidates = sorted(
        (
            (-score, index, original_index)
            for index, role in enumerate(roles)
            for original_index, original in enumerate(originals)
            if (score := _role_overlap(role, original)) > 0
        ),
    )
    matches: dict[int, RoleExtract] = {}
    used: set[int] = set()
    for _, index, original_index in candidates:
        if index in matches or original_index in used:
            continue
        matches[index] = originals[original_index]
        used.add(original_index)
    return matches


def _role_overlap(role: RoleExtract, original: RoleExtract) -> int:
    score = 3 * _same(role.title, original.title) + 2 * _same(role.company, original.company)
    score += 2 * sum(
        any(_same(bullet, candidate) for candidate in original.bullets) for bullet in role.bullets
    )
    if score == 0:
        # Matching dates alone do not identify a role.
        return 0
    return (
        score
        + _same(role.start_date, original.start_date)
        + _same(role.end_date, original.end_date)
    )


def _same(left: EvidenceText | None, right: EvidenceText | None) -> bool:
    if left is None or right is None:
        return False
    return " ".join(left.value.split()) == " ".join(right.value.split())
