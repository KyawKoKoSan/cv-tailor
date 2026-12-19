"""SQLite persistence for tailored CV drafts."""

from __future__ import annotations

import re
import sqlite3
from datetime import UTC, datetime

from app.database import database_connection
from app.match.schemas import MatchResponse
from app.rewrite.schemas import CvDocument, CvDraftResponse

_DRAFT_ID = re.compile(r"[a-f0-9]{32}\Z")


def save_draft(
    *,
    draft_id: str,
    profile_id: str,
    profile_version: int,
    job_id: str,
    job_version: int,
    match: MatchResponse,
    document: CvDocument,
    diff: str,
) -> datetime:
    if _DRAFT_ID.fullmatch(draft_id) is None:
        raise ValueError("Invalid generated draft id.")
    with database_connection() as connection:
        _initialize(connection)
        version = int(
            connection.execute(
                "SELECT COALESCE(MAX(version), 0) + 1 AS next_version "
                "FROM cv_drafts WHERE draft_id = ?",
                (draft_id,),
            ).fetchone()["next_version"]
        )
        created_at = datetime.now(UTC)
        connection.execute(
            "INSERT INTO cv_drafts "
            "(draft_id, version, created_at, profile_id, profile_version, job_id, job_version, "
            "match_json, document_json, diff) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                draft_id,
                version,
                created_at.isoformat(),
                profile_id,
                profile_version,
                job_id,
                job_version,
                match.model_dump_json(),
                document.model_dump_json(),
                diff,
            ),
        )
    return created_at


def get_draft(draft_id: str) -> CvDraftResponse | None:
    if _DRAFT_ID.fullmatch(draft_id) is None:
        return None
    with database_connection() as connection:
        _initialize(connection)
        row = connection.execute(
            "SELECT version, created_at, profile_id, profile_version, job_id, job_version, "
            "match_json, document_json, diff FROM cv_drafts "
            "WHERE draft_id = ? ORDER BY version DESC LIMIT 1",
            (draft_id,),
        ).fetchone()
    if row is None:
        return None
    match = MatchResponse.model_validate_json(row["match_json"])
    return CvDraftResponse(
        draft_id=draft_id,
        version=row["version"],
        profile_id=row["profile_id"],
        profile_version=row["profile_version"],
        job_id=row["job_id"],
        job_version=row["job_version"],
        match_score=match.score,
        match_label=match.label,
        created_at=datetime.fromisoformat(row["created_at"]),
        document=CvDocument.model_validate_json(row["document_json"]),
        claim_violations=[],
        diff=row["diff"],
    )


def _initialize(connection: sqlite3.Connection) -> None:
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS cv_drafts (
            draft_id TEXT NOT NULL,
            version INTEGER NOT NULL,
            created_at TEXT NOT NULL,
            profile_id TEXT NOT NULL,
            profile_version INTEGER NOT NULL,
            job_id TEXT NOT NULL,
            job_version INTEGER NOT NULL,
            match_json TEXT NOT NULL,
            document_json TEXT NOT NULL,
            diff TEXT NOT NULL,
            PRIMARY KEY (draft_id, version)
        )
        """
    )
