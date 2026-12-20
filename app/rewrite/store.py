"""SQLite persistence for tailored CV drafts."""

from __future__ import annotations

import re
import sqlite3
from datetime import UTC, datetime

from app.database import database_connection
from app.match.schemas import MatchResponse
from app.rewrite.schemas import (
    CvDocument,
    CvDraftResponse,
    CvDraftVersionsResponse,
)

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


def get_draft(draft_id: str, version: int | None = None) -> CvDraftResponse | None:
    if _DRAFT_ID.fullmatch(draft_id) is None:
        return None
    with database_connection() as connection:
        _initialize(connection)
        if version is None:
            row = connection.execute(
                "SELECT version, created_at, profile_id, profile_version, job_id, job_version, "
                "match_json, document_json, diff FROM cv_drafts "
                "WHERE draft_id = ? ORDER BY version DESC LIMIT 1",
                (draft_id,),
            ).fetchone()
        else:
            row = connection.execute(
                "SELECT version, created_at, profile_id, profile_version, job_id, job_version, "
                "match_json, document_json, diff FROM cv_drafts "
                "WHERE draft_id = ? AND version = ?",
                (draft_id, version),
            ).fetchone()
    if row is None:
        return None
    return _to_draft_response(draft_id, row)


def get_draft_versions(draft_id: str) -> CvDraftVersionsResponse | None:
    if _DRAFT_ID.fullmatch(draft_id) is None:
        return None
    with database_connection() as connection:
        _initialize(connection)
        rows = connection.execute(
            "SELECT version, created_at, profile_id, profile_version, job_id, job_version, "
            "match_json, document_json, diff FROM cv_drafts "
            "WHERE draft_id = ? ORDER BY version",
            (draft_id,),
        ).fetchall()
    versions = [_to_draft_response(draft_id, row) for row in rows]
    if not versions:
        return None
    return CvDraftVersionsResponse(
        draft_id=draft_id,
        current_version=versions[-1].version,
        versions=versions,
    )


def save_edited_draft(
    draft_id: str,
    document: CvDocument,
    diff: str,
) -> CvDraftResponse | None:
    if _DRAFT_ID.fullmatch(draft_id) is None:
        return None
    with database_connection() as connection:
        _initialize(connection)
        connection.execute("BEGIN IMMEDIATE")
        previous = connection.execute(
            "SELECT version, created_at, profile_id, profile_version, job_id, job_version, "
            "match_json FROM cv_drafts WHERE draft_id = ? ORDER BY version DESC LIMIT 1",
            (draft_id,),
        ).fetchone()
        if previous is None:
            return None
        version = int(previous["version"]) + 1
        created_at = datetime.now(UTC)
        connection.execute(
            "INSERT INTO cv_drafts "
            "(draft_id, version, created_at, profile_id, profile_version, job_id, job_version, "
            "match_json, document_json, diff) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                draft_id,
                version,
                created_at.isoformat(),
                previous["profile_id"],
                previous["profile_version"],
                previous["job_id"],
                previous["job_version"],
                previous["match_json"],
                document.model_dump_json(),
                diff,
            ),
        )
        row = connection.execute(
            "SELECT version, created_at, profile_id, profile_version, job_id, job_version, "
            "match_json, document_json, diff FROM cv_drafts "
            "WHERE draft_id = ? AND version = ?",
            (draft_id, version),
        ).fetchone()
    return _to_draft_response(draft_id, row) if row is not None else None


def _to_draft_response(draft_id: str, row: sqlite3.Row) -> CvDraftResponse:
    match = MatchResponse.model_validate_json(row["match_json"])
    return CvDraftResponse(
        draft_id=draft_id,
        version=row["version"],
        profile_id=row["profile_id"],
        profile_version=row["profile_version"],
        job_id=row["job_id"],
        job_version=row["job_version"],
        match_id=match.match_id,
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
