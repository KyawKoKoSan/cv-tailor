"""SQLite persistence for applications and status history."""

from __future__ import annotations

import re
import sqlite3
import uuid
from datetime import UTC, datetime

from pydantic import ValidationError

from app.applications.schemas import (
    ApplicationResponse,
    ApplicationStatus,
    ApplicationStatusEvent,
)
from app.database import database_connection
from app.jobs.schemas import JobExtract
from app.match.schemas import MatchResponse

_APPLICATION_ID = re.compile(r"[a-f0-9]{32}\Z")
_CLOSED_STATUSES = ("skipped", "rejected")


class DuplicateApplication(Exception):
    """An active application already tracks this profile and role."""


def create_application(
    *,
    profile_id: str,
    profile_version: int,
    job_id: str,
    job_version: int,
    status: ApplicationStatus,
    match: MatchResponse,
    cv_draft_id: str | None,
    cv_version: int | None,
    note: str | None,
) -> ApplicationResponse:
    application_id = uuid.uuid4().hex
    now = datetime.now(UTC)
    with database_connection() as connection:
        _initialize(connection)
        connection.execute("BEGIN IMMEDIATE")
        if _has_active_duplicate(
            connection,
            profile_id=profile_id,
            job_id=job_id,
            job_version=job_version,
        ):
            raise DuplicateApplication(
                "An active application already tracks this profile and role."
            )
        connection.execute(
            "INSERT INTO applications "
            "(application_id, profile_id, profile_version, job_id, job_version, status, "
            "match_id, match_score, match_label, cv_draft_id, cv_version, note, created_at, "
            "updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                application_id,
                profile_id,
                profile_version,
                job_id,
                job_version,
                status,
                match.match_id,
                match.score,
                match.label,
                cv_draft_id,
                cv_version,
                note,
                now.isoformat(),
                now.isoformat(),
            ),
        )
        connection.execute(
            "INSERT INTO application_status_events (application_id, status, changed_at) "
            "VALUES (?, ?, ?)",
            (application_id, status, now.isoformat()),
        )
        row = _read_application(connection, application_id)
        if row is None:
            raise RuntimeError("The newly created application could not be loaded.")
        return _to_response(row, connection)


def get_application(application_id: str) -> ApplicationResponse | None:
    if _APPLICATION_ID.fullmatch(application_id) is None:
        return None
    with database_connection() as connection:
        _initialize(connection)
        row = _read_application(connection, application_id)
    return _to_response(row) if row is not None else None


def list_applications(
    profile_id: str | None = None,
    status: ApplicationStatus | None = None,
) -> list[ApplicationResponse]:
    with database_connection() as connection:
        _initialize(connection)
        rows = connection.execute(
            "SELECT * FROM applications "
            "WHERE (? IS NULL OR profile_id = ?) AND (? IS NULL OR status = ?) "
            "ORDER BY updated_at DESC",
            (profile_id, profile_id, status, status),
        ).fetchall()
        return [_to_response(row, connection) for row in rows]


def update_application(
    application_id: str,
    *,
    status: ApplicationStatus | None,
    cv_draft_id: str | None,
    cv_version: int | None,
    update_cv: bool,
    note: str | None,
    update_note: bool,
) -> ApplicationResponse | None:
    if _APPLICATION_ID.fullmatch(application_id) is None:
        return None
    with database_connection() as connection:
        _initialize(connection)
        connection.execute("BEGIN IMMEDIATE")
        current = connection.execute(
            "SELECT * FROM applications WHERE application_id = ?",
            (application_id,),
        ).fetchone()
        if current is None:
            return None
        now = datetime.now(UTC)
        next_status = status or current["status"]
        if (
            current["status"] in _CLOSED_STATUSES
            and next_status not in _CLOSED_STATUSES
            and _has_active_duplicate(
                connection,
                profile_id=current["profile_id"],
                job_id=current["job_id"],
                job_version=current["job_version"],
                exclude_application_id=application_id,
            )
        ):
            raise DuplicateApplication(
                "An active application already tracks this profile and role."
            )
        next_cv_id = cv_draft_id if update_cv else current["cv_draft_id"]
        next_cv_version = cv_version if update_cv else current["cv_version"]
        next_note = note if update_note else current["note"]
        connection.execute(
            "UPDATE applications SET status = ?, cv_draft_id = ?, cv_version = ?, "
            "note = ?, updated_at = ? WHERE application_id = ?",
            (
                next_status,
                next_cv_id,
                next_cv_version,
                next_note,
                now.isoformat(),
                application_id,
            ),
        )
        if next_status != current["status"]:
            connection.execute(
                "INSERT INTO application_status_events (application_id, status, changed_at) "
                "VALUES (?, ?, ?)",
                (application_id, next_status, now.isoformat()),
            )
        row = _read_application(connection, application_id)
    return _to_response(row) if row is not None else None


def has_active_duplicate(*, profile_id: str, job_id: str, job_version: int) -> bool:
    """Return whether this profile already has an active application for the role."""
    with database_connection() as connection:
        _initialize(connection)
        return _has_active_duplicate(
            connection,
            profile_id=profile_id,
            job_id=job_id,
            job_version=job_version,
        )


def _normalize(value: object) -> str:
    if not isinstance(value, str):
        return ""
    return " ".join(value.casefold().split())


def _role_key(
    connection: sqlite3.Connection,
    job_id: str,
    job_version: int,
) -> tuple[str, str] | None:
    table = connection.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'job_versions'"
    ).fetchone()
    if table is None:
        return None
    row = connection.execute(
        "SELECT job_json FROM job_versions WHERE job_id = ? AND version = ?",
        (job_id, job_version),
    ).fetchone()
    if row is None:
        row = connection.execute(
            "SELECT job_json FROM job_versions WHERE job_id = ? AND confirmed = 1 "
            "ORDER BY version DESC LIMIT 1",
            (job_id,),
        ).fetchone()
    if row is None:
        return None
    try:
        job = JobExtract.model_validate_json(row["job_json"])
    except ValidationError:
        return None
    if job.title is None or job.company is None:
        return None
    title_value = _normalize(job.title.value)
    company_value = _normalize(job.company.value)
    if not title_value or not company_value:
        return None
    return title_value, company_value


def _has_active_duplicate(
    connection: sqlite3.Connection,
    *,
    profile_id: str,
    job_id: str,
    job_version: int,
    exclude_application_id: str | None = None,
) -> bool:
    rows = connection.execute(
        "SELECT application_id, job_id, job_version FROM applications "
        "WHERE profile_id = ? AND status NOT IN (?, ?)",
        (profile_id, *_CLOSED_STATUSES),
    ).fetchall()
    requested_role = _role_key(connection, job_id, job_version)
    for row in rows:
        if exclude_application_id is not None and row["application_id"] == exclude_application_id:
            continue
        if row["job_id"] == job_id:
            return True
        if requested_role is None:
            continue
        existing_role = _role_key(connection, row["job_id"], row["job_version"])
        if existing_role == requested_role:
            return True
    return False


def _read_application(connection: sqlite3.Connection, application_id: str) -> sqlite3.Row | None:
    return connection.execute(
        "SELECT * FROM applications WHERE application_id = ?",
        (application_id,),
    ).fetchone()


def _to_response(
    row: sqlite3.Row,
    connection: sqlite3.Connection | None = None,
) -> ApplicationResponse:
    if connection is None:
        with database_connection() as owned_connection:
            _initialize(owned_connection)
            return _to_response(row, owned_connection)
    events = connection.execute(
        "SELECT status, changed_at FROM application_status_events "
        "WHERE application_id = ? ORDER BY event_id",
        (row["application_id"],),
    ).fetchall()
    return ApplicationResponse(
        application_id=row["application_id"],
        profile_id=row["profile_id"],
        profile_version=row["profile_version"],
        job_id=row["job_id"],
        job_version=row["job_version"],
        match_id=row["match_id"],
        status=row["status"],
        match_score=row["match_score"],
        match_label=row["match_label"],
        cv_draft_id=row["cv_draft_id"],
        cv_version=row["cv_version"],
        note=row["note"],
        created_at=datetime.fromisoformat(row["created_at"]),
        updated_at=datetime.fromisoformat(row["updated_at"]),
        status_history=[
            ApplicationStatusEvent(
                status=event["status"],
                changed_at=datetime.fromisoformat(event["changed_at"]),
            )
            for event in events
        ],
    )


def _initialize(connection: sqlite3.Connection) -> None:
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS applications (
            application_id TEXT PRIMARY KEY,
            profile_id TEXT NOT NULL,
            profile_version INTEGER NOT NULL,
            job_id TEXT NOT NULL,
            job_version INTEGER NOT NULL,
            match_id TEXT,
            status TEXT NOT NULL CHECK (
                status IN (
                    'saved', 'skipped', 'tailored', 'applied',
                    'interview', 'rejected', 'offer'
                )
            ),
            match_score INTEGER NOT NULL CHECK (match_score BETWEEN 0 AND 100),
            match_label TEXT NOT NULL,
            cv_draft_id TEXT,
            cv_version INTEGER,
            note TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            CHECK ((cv_draft_id IS NULL) = (cv_version IS NULL))
        )
        """
    )
    columns = {
        row["name"] for row in connection.execute("PRAGMA table_info(applications)").fetchall()
    }
    if "match_id" not in columns:
        connection.execute("ALTER TABLE applications ADD COLUMN match_id TEXT")
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS application_status_events (
            event_id INTEGER PRIMARY KEY AUTOINCREMENT,
            application_id TEXT NOT NULL REFERENCES applications(application_id),
            status TEXT NOT NULL CHECK (
                status IN (
                    'saved', 'skipped', 'tailored', 'applied',
                    'interview', 'rejected', 'offer'
                )
            ),
            changed_at TEXT NOT NULL
        )
        """
    )
