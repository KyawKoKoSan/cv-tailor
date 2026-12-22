"""SQLite persistence for job drafts and reviewed versions."""

from __future__ import annotations

import re
import sqlite3
from datetime import UTC, datetime

from pydantic import BaseModel

from app.database import database_connection
from app.jobs.schemas import (
    JobEvidenceCheck,
    JobExtract,
    JobHistoryResponse,
    JobVersionResponse,
)

_JOB_ID = re.compile(r"[a-f0-9]{32}\Z")


class _JobMetadata(BaseModel):
    prompt_version: str | None = None
    model: str | None = None
    evidence_checks: list[JobEvidenceCheck] | None = None


def save_job_version(
    job_id: str,
    source_text: str,
    job: JobExtract,
    confirmed: bool,
    prompt_version: str | None,
    model: str | None,
    evidence_checks: list[JobEvidenceCheck] | None,
    reuse_existing: bool = False,
) -> datetime:
    """Append one version and return its creation time."""
    if _JOB_ID.fullmatch(job_id) is None:
        raise ValueError("Invalid generated job id.")
    metadata = _JobMetadata(
        prompt_version=prompt_version,
        model=model,
        evidence_checks=evidence_checks,
    )
    with database_connection() as connection:
        _initialize(connection)
        connection.execute("BEGIN IMMEDIATE")
        if reuse_existing:
            existing = connection.execute(
                "SELECT created_at FROM job_versions WHERE job_id = ? ORDER BY version LIMIT 1",
                (job_id,),
            ).fetchone()
            if existing is not None:
                return datetime.fromisoformat(existing["created_at"])
        version = int(
            connection.execute(
                "SELECT COALESCE(MAX(version), 0) + 1 AS next_version "
                "FROM job_versions WHERE job_id = ?",
                (job_id,),
            ).fetchone()["next_version"]
        )
        created_at = datetime.now(UTC)
        connection.execute(
            "INSERT INTO job_versions "
            "(job_id, version, confirmed, created_at, source_text, job_json, metadata_json) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                job_id,
                version,
                int(confirmed),
                created_at.isoformat(),
                source_text,
                job.model_dump_json(),
                metadata.model_dump_json(),
            ),
        )
    return created_at


def get_job_history(job_id: str) -> JobHistoryResponse | None:
    """Read all versions of a job description, oldest first."""
    if _JOB_ID.fullmatch(job_id) is None:
        return None
    with database_connection() as connection:
        _initialize(connection)
        rows = connection.execute(
            "SELECT version, confirmed, created_at, job_json, metadata_json "
            "FROM job_versions WHERE job_id = ? ORDER BY version",
            (job_id,),
        ).fetchall()
    if not rows:
        return None
    versions = [_to_version(job_id, row) for row in rows]
    return JobHistoryResponse(
        job_id=job_id,
        current_version=versions[-1].version,
        versions=versions,
    )


def get_latest_confirmed_job(job_id: str) -> JobVersionResponse | None:
    """Return the newest reviewed version, ignoring any later unconfirmed drafts."""
    if _JOB_ID.fullmatch(job_id) is None:
        return None
    with database_connection() as connection:
        _initialize(connection)
        row = connection.execute(
            "SELECT version, confirmed, created_at, job_json, metadata_json "
            "FROM job_versions WHERE job_id = ? AND confirmed = 1 "
            "ORDER BY version DESC LIMIT 1",
            (job_id,),
        ).fetchone()
    return _to_version(job_id, row) if row is not None else None


def confirm_job(job_id: str, job: JobExtract) -> JobVersionResponse | None:
    """Save user-corrected requirement classifications as a new version."""
    if _JOB_ID.fullmatch(job_id) is None:
        return None
    with database_connection() as connection:
        _initialize(connection)
        connection.execute("BEGIN IMMEDIATE")
        latest = connection.execute(
            "SELECT source_text, metadata_json FROM job_versions "
            "WHERE job_id = ? ORDER BY version DESC LIMIT 1",
            (job_id,),
        ).fetchone()
        if latest is None:
            return None
        metadata = _JobMetadata.model_validate_json(latest["metadata_json"])
        metadata.evidence_checks = None
        version = int(
            connection.execute(
                "SELECT COALESCE(MAX(version), 0) + 1 AS next_version "
                "FROM job_versions WHERE job_id = ?",
                (job_id,),
            ).fetchone()["next_version"]
        )
        created_at = datetime.now(UTC)
        connection.execute(
            "INSERT INTO job_versions "
            "(job_id, version, confirmed, created_at, source_text, job_json, metadata_json) "
            "VALUES (?, ?, 1, ?, ?, ?, ?)",
            (
                job_id,
                version,
                created_at.isoformat(),
                latest["source_text"],
                job.model_dump_json(),
                metadata.model_dump_json(),
            ),
        )
    return JobVersionResponse(
        job_id=job_id,
        version=version,
        confirmed=True,
        created_at=created_at,
        job=job,
        prompt_version=metadata.prompt_version,
        model=metadata.model,
        evidence_checks=None,
    )


def _to_version(job_id: str, row: sqlite3.Row) -> JobVersionResponse:
    metadata = _JobMetadata.model_validate_json(row["metadata_json"])
    return JobVersionResponse(
        job_id=job_id,
        version=row["version"],
        confirmed=bool(row["confirmed"]),
        created_at=datetime.fromisoformat(row["created_at"]),
        job=JobExtract.model_validate_json(row["job_json"]),
        prompt_version=metadata.prompt_version,
        model=metadata.model,
        evidence_checks=metadata.evidence_checks,
    )


def _initialize(connection: sqlite3.Connection) -> None:
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS job_versions (
            job_id TEXT NOT NULL,
            version INTEGER NOT NULL,
            confirmed INTEGER NOT NULL CHECK (confirmed IN (0, 1)),
            created_at TEXT NOT NULL,
            source_text TEXT NOT NULL,
            job_json TEXT NOT NULL,
            metadata_json TEXT NOT NULL,
            PRIMARY KEY (job_id, version)
        )
        """
    )
