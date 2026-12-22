"""SQLite persistence for background batches and their items."""

from __future__ import annotations

import sqlite3
import uuid
from datetime import UTC, datetime
from typing import Literal

from app.batches.schemas import (
    BatchItemInput,
    BatchItemResponse,
    BatchOperation,
    BatchResponse,
    BatchStatus,
)
from app.database import database_connection

ItemStatus = Literal["queued", "running", "completed", "failed"]


def create_batch(
    operation: BatchOperation,
    items: list[BatchItemInput],
) -> str:
    """Persist all item input before any work is sent to Redis."""
    batch_id = uuid.uuid4().hex
    now = datetime.now(UTC).isoformat()
    with database_connection() as connection:
        _initialize(connection)
        connection.execute("BEGIN IMMEDIATE")
        connection.execute(
            "INSERT INTO batches (batch_id, operation, status, created_at, updated_at) "
            "VALUES (?, ?, 'queued', ?, ?)",
            (batch_id, operation, now, now),
        )
        connection.executemany(
            "INSERT INTO batch_items "
            "(item_id, batch_id, position, description, profile_id, job_id, status, "
            "attempts, planned_result_id, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, 'queued', 0, ?, ?, ?)",
            [
                (
                    uuid.uuid4().hex,
                    batch_id,
                    item.position,
                    item.description,
                    item.profile_id,
                    item.job_id,
                    uuid.uuid4().hex,
                    now,
                    now,
                )
                for item in items
            ],
        )
    return batch_id


def get_batch(batch_id: str) -> BatchResponse | None:
    if not _valid_id(batch_id):
        return None
    with database_connection() as connection:
        _initialize(connection)
        batch = connection.execute(
            "SELECT batch_id, operation, status, created_at, updated_at "
            "FROM batches WHERE batch_id = ?",
            (batch_id,),
        ).fetchone()
        if batch is None:
            return None
        rows = connection.execute(
            "SELECT item_id, position, status, attempts, queue_job_id, result_id, error, "
            "created_at, updated_at FROM batch_items WHERE batch_id = ? ORDER BY position",
            (batch_id,),
        ).fetchall()
    return _batch_response(batch, rows)


def get_item(item_id: str) -> sqlite3.Row | None:
    if not _valid_id(item_id):
        return None
    with database_connection() as connection:
        _initialize(connection)
        return connection.execute(
            "SELECT item_id, batch_id, position, description, profile_id, job_id, status, "
            "attempts, planned_result_id, result_id FROM batch_items WHERE item_id = ?",
            (item_id,),
        ).fetchone()


def record_enqueue(batch_id: str, item_id: str, queue_job_id: str) -> None:
    now = datetime.now(UTC).isoformat()
    with database_connection() as connection:
        _initialize(connection)
        connection.execute(
            "UPDATE batch_items SET queue_job_id = ?, updated_at = ? "
            "WHERE batch_id = ? AND item_id = ?",
            (queue_job_id, now, batch_id, item_id),
        )


def record_enqueue_failure(batch_id: str, item_ids: list[str], error: str) -> None:
    now = datetime.now(UTC).isoformat()
    with database_connection() as connection:
        _initialize(connection)
        connection.execute("BEGIN IMMEDIATE")
        connection.executemany(
            "UPDATE batch_items SET status = 'failed', error = ?, updated_at = ? "
            "WHERE batch_id = ? AND item_id = ? AND status = 'queued'",
            [(error, now, batch_id, item_id) for item_id in item_ids],
        )
        _refresh_batch(connection, batch_id)


def start_item(item_id: str) -> int:
    """Move a queue item to running and return its one-based attempt number."""
    now = datetime.now(UTC).isoformat()
    with database_connection() as connection:
        _initialize(connection)
        connection.execute("BEGIN IMMEDIATE")
        row = connection.execute(
            "SELECT batch_id, status, attempts FROM batch_items WHERE item_id = ?",
            (item_id,),
        ).fetchone()
        if row is None:
            raise ValueError("Batch item not found.")
        if row["status"] == "completed":
            return int(row["attempts"])
        attempts = int(row["attempts"]) + 1
        connection.execute(
            "UPDATE batch_items SET status = 'running', attempts = ?, error = NULL, updated_at = ? "
            "WHERE item_id = ?",
            (attempts, now, item_id),
        )
        _refresh_batch(connection, row["batch_id"])
    return attempts


def finish_item(
    batch_id: str,
    item_id: str,
    *,
    result_id: str,
) -> None:
    _update_item(
        batch_id,
        item_id,
        status="completed",
        result_id=result_id,
        error=None,
    )


def fail_item(
    batch_id: str,
    item_id: str,
    *,
    final: bool,
    error: str,
) -> None:
    _update_item(
        batch_id,
        item_id,
        status="failed" if final else "queued",
        error=error,
    )


def _update_item(
    batch_id: str,
    item_id: str,
    *,
    status: ItemStatus,
    queue_job_id: str | None = None,
    result_id: str | None = None,
    error: str | None = None,
) -> None:
    now = datetime.now(UTC).isoformat()
    with database_connection() as connection:
        _initialize(connection)
        connection.execute("BEGIN IMMEDIATE")
        connection.execute(
            "UPDATE batch_items SET status = ?, "
            "queue_job_id = COALESCE(?, queue_job_id), "
            "result_id = COALESCE(?, result_id), error = ?, updated_at = ? "
            "WHERE batch_id = ? AND item_id = ?",
            (status, queue_job_id, result_id, error, now, batch_id, item_id),
        )
        _refresh_batch(connection, batch_id)


def _refresh_batch(connection: sqlite3.Connection, batch_id: str) -> None:
    counts = connection.execute(
        "SELECT COUNT(*) AS total, "
        "SUM(status = 'queued') AS queued, "
        "SUM(status = 'running') AS running, "
        "SUM(status = 'completed') AS completed, "
        "SUM(status = 'failed') AS failed "
        "FROM batch_items WHERE batch_id = ?",
        (batch_id,),
    ).fetchone()
    total = int(counts["total"])
    running = int(counts["running"] or 0)
    completed = int(counts["completed"] or 0)
    failed = int(counts["failed"] or 0)
    if completed + failed == total:
        status: BatchStatus = (
            "completed" if failed == 0 else "failed" if completed == 0 else "partial_failure"
        )
    elif running:
        status = "running"
    else:
        status = "queued"
    connection.execute(
        "UPDATE batches SET status = ?, updated_at = ? WHERE batch_id = ?",
        (status, datetime.now(UTC).isoformat(), batch_id),
    )


def _batch_response(
    batch: sqlite3.Row,
    rows: list[sqlite3.Row],
) -> BatchResponse:
    counts = {status: 0 for status in ("queued", "running", "completed", "failed")}
    items: list[BatchItemResponse] = []
    for row in rows:
        item_status = row["status"]
        counts[item_status] += 1
        result_id = row["result_id"]
        items.append(
            BatchItemResponse(
                item_id=row["item_id"],
                position=row["position"],
                status=item_status,
                attempts=row["attempts"],
                queue_job_id=row["queue_job_id"],
                job_id=result_id if batch["operation"] == "job_extraction" else None,
                draft_id=result_id if batch["operation"] == "cv_drafting" else None,
                error=row["error"],
                created_at=datetime.fromisoformat(row["created_at"]),
                updated_at=datetime.fromisoformat(row["updated_at"]),
            )
        )
    total = len(items)
    if counts["completed"] + counts["failed"] == total:
        batch_status: BatchStatus = (
            "completed"
            if counts["failed"] == 0
            else "failed"
            if counts["completed"] == 0
            else "partial_failure"
        )
    elif counts["running"]:
        batch_status = "running"
    else:
        batch_status = "queued"
    return BatchResponse(
        batch_id=batch["batch_id"],
        operation=batch["operation"],
        status=batch_status,
        total_items=total,
        queued_items=counts["queued"],
        running_items=counts["running"],
        completed_items=counts["completed"],
        failed_items=counts["failed"],
        created_at=datetime.fromisoformat(batch["created_at"]),
        updated_at=datetime.fromisoformat(batch["updated_at"]),
        items=items,
    )


def _valid_id(value: str) -> bool:
    return len(value) == 32 and all(char in "0123456789abcdef" for char in value)


def _initialize(connection: sqlite3.Connection) -> None:
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS batches (
            batch_id TEXT PRIMARY KEY,
            operation TEXT NOT NULL CHECK (operation IN ('job_extraction', 'cv_drafting')),
            status TEXT NOT NULL CHECK (
                status IN ('queued', 'running', 'completed', 'partial_failure', 'failed')
            ),
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """
    )
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS batch_items (
            item_id TEXT PRIMARY KEY,
            batch_id TEXT NOT NULL REFERENCES batches(batch_id) ON DELETE CASCADE,
            position INTEGER NOT NULL,
            description TEXT,
            profile_id TEXT,
            job_id TEXT,
            status TEXT NOT NULL CHECK (status IN ('queued', 'running', 'completed', 'failed')),
            attempts INTEGER NOT NULL DEFAULT 0,
            queue_job_id TEXT,
            result_id TEXT,
            planned_result_id TEXT,
            error TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            UNIQUE (batch_id, position)
        )
        """
    )
    columns = {
        row["name"] for row in connection.execute("PRAGMA table_info(batch_items)").fetchall()
    }
    if "planned_result_id" not in columns:
        connection.execute("ALTER TABLE batch_items ADD COLUMN planned_result_id TEXT")
    missing = connection.execute(
        "SELECT 1 FROM batch_items WHERE planned_result_id IS NULL LIMIT 1"
    ).fetchone()
    if missing is not None:
        connection.execute(
            "UPDATE batch_items "
            "SET planned_result_id = COALESCE(result_id, lower(hex(randomblob(16)))) "
            "WHERE planned_result_id IS NULL"
        )
        connection.commit()
    if "planned_result_id" not in columns:
        connection.commit()
    connection.execute(
        "CREATE INDEX IF NOT EXISTS batch_items_batch_id_idx ON batch_items(batch_id, position)"
    )
