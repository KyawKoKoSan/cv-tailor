"""SQLite persistence for profile drafts and confirmed versions."""

from __future__ import annotations

import re
import sqlite3
from datetime import UTC, datetime

from pydantic import BaseModel

from app.database import database_connection
from app.profile.intake import upload_root
from app.profile.provenance import assign_sources
from app.profile.schemas import (
    EvidenceCheck,
    ProfileExtract,
    ProfileExtractionResponse,
    ProfileHistoryResponse,
    ProfileVersionResponse,
)

_PROFILE_ID = re.compile(r"[a-f0-9]{32}\Z")


class _ProfileMetadata(BaseModel):
    prompt_version: str | None = None
    model: str | None = None
    evidence_checks: list[EvidenceCheck] | None = None


def save_draft(response: ProfileExtractionResponse) -> None:
    """Append a model-extracted draft as a new, unconfirmed profile version."""
    metadata = _ProfileMetadata(
        prompt_version=response.prompt_version,
        model=response.model,
        evidence_checks=response.evidence_checks,
    )
    _append_version(response.profile_id, response.profile, False, metadata)


def confirm_profile(profile_id: str, profile: ProfileExtract) -> ProfileVersionResponse | None:
    """Append user-confirmed profile data, preserving all earlier versions."""
    _import_legacy_draft(profile_id)
    if not _valid_profile_id(profile_id):
        return None

    with database_connection() as connection:
        _initialize(connection)
        connection.execute("BEGIN IMMEDIATE")
        latest = connection.execute(
            "SELECT metadata_json FROM profile_versions "
            "WHERE profile_id = ? ORDER BY version DESC LIMIT 1",
            (profile_id,),
        ).fetchone()
        if latest is None:
            return None
        metadata = _ProfileMetadata.model_validate_json(latest["metadata_json"])
        metadata.evidence_checks = None
        extracted = connection.execute(
            "SELECT profile_json FROM profile_versions "
            "WHERE profile_id = ? AND confirmed = 0 ORDER BY version DESC LIMIT 1",
            (profile_id,),
        ).fetchone()
        profile = assign_sources(
            profile,
            ProfileExtract.model_validate_json(extracted["profile_json"])
            if extracted is not None
            else None,
        )
        return _insert_version(connection, profile_id, profile, True, metadata)


def get_profile_history(profile_id: str) -> ProfileHistoryResponse | None:
    """Return all versions for a profile, oldest first."""
    _import_legacy_draft(profile_id)
    if not _valid_profile_id(profile_id):
        return None

    with database_connection() as connection:
        _initialize(connection)
        rows = connection.execute(
            "SELECT version, confirmed, created_at, profile_json, metadata_json "
            "FROM profile_versions WHERE profile_id = ? ORDER BY version",
            (profile_id,),
        ).fetchall()
    if not rows:
        return None

    versions = [_to_version(profile_id, row) for row in rows]
    return ProfileHistoryResponse(
        profile_id=profile_id,
        current_version=versions[-1].version,
        versions=versions,
    )


def get_latest_confirmed_profile(profile_id: str) -> ProfileVersionResponse | None:
    """Return the newest confirmed version, ignoring any later unconfirmed drafts."""
    if not _valid_profile_id(profile_id):
        return None
    with database_connection() as connection:
        _initialize(connection)
        row = connection.execute(
            "SELECT version, confirmed, created_at, profile_json, metadata_json "
            "FROM profile_versions WHERE profile_id = ? AND confirmed = 1 "
            "ORDER BY version DESC LIMIT 1",
            (profile_id,),
        ).fetchone()
    return _to_version(profile_id, row) if row is not None else None


def get_confirmed_profile_version(profile_id: str, version: int) -> ProfileVersionResponse | None:
    """Return one exact confirmed profile version."""
    if not _valid_profile_id(profile_id):
        return None
    with database_connection() as connection:
        _initialize(connection)
        row = connection.execute(
            "SELECT version, confirmed, created_at, profile_json, metadata_json "
            "FROM profile_versions WHERE profile_id = ? AND version = ? AND confirmed = 1",
            (profile_id, version),
        ).fetchone()
    return _to_version(profile_id, row) if row is not None else None


def _append_version(
    profile_id: str,
    profile: ProfileExtract,
    confirmed: bool,
    metadata: _ProfileMetadata,
) -> ProfileVersionResponse:
    if not _valid_profile_id(profile_id):
        raise ValueError("Invalid generated profile id.")
    with database_connection() as connection:
        _initialize(connection)
        connection.execute("BEGIN IMMEDIATE")
        return _insert_version(connection, profile_id, profile, confirmed, metadata)


def _insert_version(
    connection: sqlite3.Connection,
    profile_id: str,
    profile: ProfileExtract,
    confirmed: bool,
    metadata: _ProfileMetadata,
) -> ProfileVersionResponse:
    row = connection.execute(
        "SELECT COALESCE(MAX(version), 0) + 1 AS next_version "
        "FROM profile_versions WHERE profile_id = ?",
        (profile_id,),
    ).fetchone()
    version = int(row["next_version"])
    created_at = datetime.now(UTC)
    connection.execute(
        "INSERT INTO profile_versions "
        "(profile_id, version, confirmed, created_at, profile_json, metadata_json) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (
            profile_id,
            version,
            int(confirmed),
            created_at.isoformat(),
            profile.model_dump_json(),
            metadata.model_dump_json(),
        ),
    )
    return ProfileVersionResponse(
        profile_id=profile_id,
        version=version,
        confirmed=confirmed,
        created_at=created_at,
        profile=profile,
        prompt_version=metadata.prompt_version,
        model=metadata.model,
        evidence_checks=metadata.evidence_checks,
    )


def _to_version(profile_id: str, row: sqlite3.Row) -> ProfileVersionResponse:
    metadata = _ProfileMetadata.model_validate_json(row["metadata_json"])
    return ProfileVersionResponse(
        profile_id=profile_id,
        version=row["version"],
        confirmed=bool(row["confirmed"]),
        created_at=datetime.fromisoformat(row["created_at"]),
        profile=ProfileExtract.model_validate_json(row["profile_json"]),
        prompt_version=metadata.prompt_version,
        model=metadata.model,
        evidence_checks=metadata.evidence_checks,
    )


def _import_legacy_draft(profile_id: str) -> None:
    """Import a Phase 3 JSON draft once when its database has no version yet."""
    if not _valid_profile_id(profile_id):
        return
    with database_connection() as connection:
        _initialize(connection)
        exists = connection.execute(
            "SELECT 1 FROM profile_versions WHERE profile_id = ? LIMIT 1",
            (profile_id,),
        ).fetchone()
    if exists is not None:
        return

    path = upload_root() / profile_id / "profile_draft.json"
    if not path.is_file():
        return
    draft = ProfileExtractionResponse.model_validate_json(path.read_text(encoding="utf-8"))
    metadata = _ProfileMetadata(
        prompt_version=draft.prompt_version,
        model=draft.model,
        evidence_checks=draft.evidence_checks,
    )
    with database_connection() as connection:
        _initialize(connection)
        connection.execute("BEGIN IMMEDIATE")
        exists = connection.execute(
            "SELECT 1 FROM profile_versions WHERE profile_id = ? LIMIT 1",
            (profile_id,),
        ).fetchone()
        if exists is None:
            _insert_version(connection, profile_id, draft.profile, False, metadata)


def _valid_profile_id(profile_id: str) -> bool:
    return _PROFILE_ID.fullmatch(profile_id) is not None


def _initialize(connection: sqlite3.Connection) -> None:
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS profile_versions (
            profile_id TEXT NOT NULL,
            version INTEGER NOT NULL,
            confirmed INTEGER NOT NULL CHECK (confirmed IN (0, 1)),
            created_at TEXT NOT NULL,
            profile_json TEXT NOT NULL,
            metadata_json TEXT NOT NULL,
            PRIMARY KEY (profile_id, version)
        )
        """
    )
