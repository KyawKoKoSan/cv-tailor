"""Shared match evaluation and persistence workflow."""

from app import llm
from app.jobs.schemas import JobExtract
from app.match.schemas import MatchResponse
from app.match.semantic import PROMPT_VERSION, score_match_semantic
from app.match.store import get_match_record, save_match_record
from app.profile.schemas import ProfileExtract

SCORING_VERSION = "match_scoring_v2"


class MatchRecordNotFound(ValueError):
    """The selected match record does not exist."""


class MatchRecordMismatch(ValueError):
    """The selected match belongs to different profile or job inputs."""


class StaleMatchRecord(ValueError):
    """The selected match was calculated against older input versions."""


async def evaluate_and_save_match(
    *,
    profile_id: str,
    profile_version: int,
    profile: ProfileExtract,
    job_id: str,
    job_version: int,
    job: JobExtract,
) -> MatchResponse:
    match = await score_match_semantic(
        profile_id=profile_id,
        profile_version=profile_version,
        profile=profile,
        job_id=job_id,
        job_version=job_version,
        job=job,
    )
    return save_match_record(
        match,
        prompt_version=PROMPT_VERSION,
        model=llm.configured_model(),
        scoring_version=SCORING_VERSION,
    )


def require_current_match_record(
    match_id: str,
    *,
    profile_id: str,
    profile_version: int,
    job_id: str,
    job_version: int,
) -> MatchResponse:
    match = get_match_record(match_id)
    if match is None:
        raise MatchRecordNotFound("Match record not found.")
    if match.profile_id != profile_id or match.job_id != job_id:
        raise MatchRecordMismatch("The selected match belongs to a different profile or job.")
    if match.profile_version != profile_version or match.job_version != job_version:
        raise StaleMatchRecord("This match is outdated. Recalculate it before continuing.")
    return match
