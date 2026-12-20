"""Immutable SQLite history for evaluated profile-to-job matches."""

from __future__ import annotations

import re
import sqlite3
import uuid
from datetime import UTC, datetime

from app.database import database_connection
from app.match.schemas import MatchResponse

_MATCH_ID = re.compile(r"[a-f0-9]{32}\Z")


def save_match_record(
    match: MatchResponse,
    *,
    prompt_version: str,
    model: str,
    scoring_version: str,
) -> MatchResponse:
    """Append a match snapshot and return it with its durable identity."""
    match_id = uuid.uuid4().hex
    created_at = datetime.now(UTC)
    saved = match.model_copy(
        update={
            "match_id": match_id,
            "created_at": created_at,
            "stale": False,
            "prompt_version": prompt_version,
            "model": model,
            "scoring_version": scoring_version,
        }
    )
    with database_connection() as connection:
        _initialize(connection)
        connection.execute(
            "INSERT INTO match_records "
            "(match_id, profile_id, profile_version, job_id, job_version, created_at, match_json) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                match_id,
                saved.profile_id,
                saved.profile_version,
                saved.job_id,
                saved.job_version,
                created_at.isoformat(),
                saved.model_dump_json(),
            ),
        )
    return saved


def get_match_record(match_id: str) -> MatchResponse | None:
    if _MATCH_ID.fullmatch(match_id) is None:
        return None
    with database_connection() as connection:
        _initialize(connection)
        row = connection.execute(
            "SELECT match_json FROM match_records WHERE match_id = ?",
            (match_id,),
        ).fetchone()
    return MatchResponse.model_validate_json(row["match_json"]) if row else None


def list_match_records(profile_id: str, job_id: str, limit: int = 50) -> list[MatchResponse]:
    with database_connection() as connection:
        _initialize(connection)
        rows = connection.execute(
            "SELECT match_json FROM match_records "
            "WHERE profile_id = ? AND job_id = ? ORDER BY created_at DESC LIMIT ?",
            (profile_id, job_id, limit),
        ).fetchall()
    return [MatchResponse.model_validate_json(row["match_json"]) for row in rows]


def _initialize(connection: sqlite3.Connection) -> None:
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS match_records (
            match_id TEXT PRIMARY KEY,
            profile_id TEXT NOT NULL,
            profile_version INTEGER NOT NULL,
            job_id TEXT NOT NULL,
            job_version INTEGER NOT NULL,
            created_at TEXT NOT NULL,
            match_json TEXT NOT NULL
        )
        """
    )
    connection.execute(
        "CREATE INDEX IF NOT EXISTS match_records_pair_created "
        "ON match_records (profile_id, job_id, created_at DESC)"
    )
