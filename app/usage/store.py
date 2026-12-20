"""SQLite persistence and aggregation for model-call metadata."""

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime

from app.database import database_connection
from app.usage.schemas import (
    LLMOperation,
    UsageAggregate,
    UsageEventResponse,
    UsageOutcome,
    UsageSummaryResponse,
)


def record_usage_event(
    *,
    operation: LLMOperation,
    requested_model: str,
    returned_model: str | None,
    input_tokens: int | None,
    output_tokens: int | None,
    input_rate_per_million_usd: float | None,
    output_rate_per_million_usd: float | None,
    estimated_cost_usd: float | None,
    latency_ms: int,
    outcome: UsageOutcome,
    error_type: str | None,
) -> None:
    """Persist metadata only; prompt and response content are never accepted here."""
    with database_connection() as connection:
        _initialize(connection)
        connection.execute(
            "INSERT INTO llm_usage "
            "(operation, requested_model, returned_model, input_tokens, output_tokens, "
            "input_rate_per_million_usd, output_rate_per_million_usd, estimated_cost_usd, "
            "latency_ms, outcome, error_type, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                operation,
                requested_model,
                returned_model,
                input_tokens,
                output_tokens,
                input_rate_per_million_usd,
                output_rate_per_million_usd,
                estimated_cost_usd,
                latency_ms,
                outcome,
                error_type,
                datetime.now(UTC).isoformat(),
            ),
        )


def get_usage_summary(
    *,
    since: datetime | None,
    until: datetime | None,
    limit: int,
) -> UsageSummaryResponse:
    """Return totals, per-operation breakdowns, and recent metadata-only events."""
    since_value = since.isoformat() if since is not None else None
    until_value = until.isoformat() if until is not None else None
    parameters = [since_value, since_value, until_value, until_value]

    with database_connection() as connection:
        _initialize(connection)
        totals = connection.execute(
            "SELECT COUNT(*) AS calls, "
            "SUM(outcome = 'success') AS successful_calls, "
            "SUM(outcome = 'error') AS failed_calls, "
            "SUM(input_tokens) AS input_tokens, "
            "SUM(output_tokens) AS output_tokens, "
            "SUM(input_tokens IS NOT NULL AND output_tokens IS NOT NULL) "
            "AS token_usage_calls, "
            "SUM(estimated_cost_usd) AS estimated_cost_usd, "
            "SUM(estimated_cost_usd IS NOT NULL) AS priced_calls, "
            "AVG(latency_ms) AS average_latency_ms "
            "FROM llm_usage "
            "WHERE (? IS NULL OR created_at >= ?) AND (? IS NULL OR created_at <= ?)",
            parameters,
        ).fetchone()
        aggregate_rows = connection.execute(
            "SELECT operation, COALESCE(returned_model, requested_model) AS model, "
            "COUNT(*) AS calls, "
            "SUM(outcome = 'success') AS successful_calls, "
            "SUM(outcome = 'error') AS failed_calls, "
            "SUM(input_tokens) AS input_tokens, "
            "SUM(output_tokens) AS output_tokens, "
            "SUM(input_tokens IS NOT NULL AND output_tokens IS NOT NULL) "
            "AS token_usage_calls, "
            "SUM(estimated_cost_usd) AS estimated_cost_usd, "
            "SUM(estimated_cost_usd IS NOT NULL) AS priced_calls, "
            "AVG(latency_ms) AS average_latency_ms "
            "FROM llm_usage "
            "WHERE (? IS NULL OR created_at >= ?) AND (? IS NULL OR created_at <= ?) "
            "GROUP BY operation, COALESCE(returned_model, requested_model) "
            "ORDER BY operation, model",
            parameters,
        ).fetchall()
        event_rows = connection.execute(
            "SELECT usage_id, operation, requested_model, returned_model, input_tokens, "
            "output_tokens, input_rate_per_million_usd, output_rate_per_million_usd, "
            "estimated_cost_usd, latency_ms, outcome, error_type, created_at "
            "FROM llm_usage "
            "WHERE (? IS NULL OR created_at >= ?) AND (? IS NULL OR created_at <= ?) "
            "ORDER BY usage_id DESC LIMIT ?",
            [*parameters, limit],
        ).fetchall()

    calls = int(totals["calls"])
    return UsageSummaryResponse(
        since=since,
        until=until,
        calls=calls,
        successful_calls=int(totals["successful_calls"] or 0),
        failed_calls=int(totals["failed_calls"] or 0),
        input_tokens=totals["input_tokens"],
        output_tokens=totals["output_tokens"],
        token_usage_calls=int(totals["token_usage_calls"] or 0),
        estimated_cost_usd=totals["estimated_cost_usd"],
        priced_calls=int(totals["priced_calls"] or 0),
        average_latency_ms=totals["average_latency_ms"],
        by_operation=[_aggregate_response(row) for row in aggregate_rows],
        recent_calls=[_event_response(row) for row in event_rows],
    )


def _aggregate_response(row: sqlite3.Row) -> UsageAggregate:
    return UsageAggregate(
        operation=row["operation"],
        model=row["model"],
        calls=row["calls"],
        successful_calls=row["successful_calls"],
        failed_calls=row["failed_calls"],
        input_tokens=row["input_tokens"],
        output_tokens=row["output_tokens"],
        token_usage_calls=row["token_usage_calls"],
        estimated_cost_usd=row["estimated_cost_usd"],
        priced_calls=row["priced_calls"],
        average_latency_ms=row["average_latency_ms"],
    )


def _event_response(row: sqlite3.Row) -> UsageEventResponse:
    return UsageEventResponse(
        usage_id=row["usage_id"],
        operation=row["operation"],
        requested_model=row["requested_model"],
        returned_model=row["returned_model"],
        input_tokens=row["input_tokens"],
        output_tokens=row["output_tokens"],
        input_rate_per_million_usd=row["input_rate_per_million_usd"],
        output_rate_per_million_usd=row["output_rate_per_million_usd"],
        estimated_cost_usd=row["estimated_cost_usd"],
        latency_ms=row["latency_ms"],
        outcome=row["outcome"],
        error_type=row["error_type"],
        created_at=datetime.fromisoformat(row["created_at"]),
    )


def _initialize(connection: sqlite3.Connection) -> None:
    connection.execute("BEGIN IMMEDIATE")
    table = connection.execute(
        "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'llm_usage'"
    ).fetchone()
    if table is None:
        _create_usage_table(connection)
    elif "claim_verification" not in table["sql"]:
        _migrate_usage_table(connection)
    connection.execute(
        "CREATE INDEX IF NOT EXISTS llm_usage_created_at_idx ON llm_usage(created_at DESC)"
    )


def _create_usage_table(connection: sqlite3.Connection) -> None:
    connection.execute(
        """
        CREATE TABLE llm_usage (
            usage_id INTEGER PRIMARY KEY AUTOINCREMENT,
            operation TEXT NOT NULL CHECK (
                operation IN (
                    'profile_extraction', 'job_extraction', 'cv_drafting', 'match_scoring',
                    'claim_verification'
                )
            ),
            requested_model TEXT NOT NULL,
            returned_model TEXT,
            input_tokens INTEGER,
            output_tokens INTEGER,
            input_rate_per_million_usd REAL,
            output_rate_per_million_usd REAL,
            estimated_cost_usd REAL,
            latency_ms INTEGER NOT NULL CHECK (latency_ms >= 0),
            outcome TEXT NOT NULL CHECK (outcome IN ('success', 'error')),
            error_type TEXT,
            created_at TEXT NOT NULL
        )
        """
    )


def _migrate_usage_table(connection: sqlite3.Connection) -> None:
    connection.execute("DROP INDEX IF EXISTS llm_usage_created_at_idx")
    connection.execute("ALTER TABLE llm_usage RENAME TO llm_usage_legacy")
    _create_usage_table(connection)
    connection.execute(
        "INSERT INTO llm_usage "
        "(usage_id, operation, requested_model, returned_model, input_tokens, output_tokens, "
        "input_rate_per_million_usd, output_rate_per_million_usd, estimated_cost_usd, "
        "latency_ms, outcome, error_type, created_at) "
        "SELECT usage_id, operation, requested_model, returned_model, input_tokens, "
        "output_tokens, input_rate_per_million_usd, output_rate_per_million_usd, "
        "estimated_cost_usd, latency_ms, outcome, error_type, created_at "
        "FROM llm_usage_legacy"
    )
    connection.execute("DROP TABLE llm_usage_legacy")
