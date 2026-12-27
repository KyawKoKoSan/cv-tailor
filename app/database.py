"""Shared SQLite connection setup."""

from __future__ import annotations

import os
import sqlite3
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path

_DEFAULT_DATABASE_URL = "sqlite:///./data/cv-tailor.db"


def database_path() -> Path:
    """Resolve the configured persistent SQLite database path."""
    database_url = os.environ.get("DATABASE_URL", _DEFAULT_DATABASE_URL)
    prefix = "sqlite:///"
    if not database_url.startswith(prefix):
        raise ValueError("DATABASE_URL must be a SQLite URL.")
    raw_path = database_url[len(prefix) :]
    if not raw_path or raw_path == ":memory:":
        raise ValueError("DATABASE_URL must point to a persistent SQLite file.")
    path = Path(raw_path).expanduser()
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


@contextmanager
def database_connection() -> Generator[sqlite3.Connection, None, None]:
    """Open a transactional SQLite connection with named-column access."""
    connection = sqlite3.connect(database_path(), timeout=10)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA journal_mode=WAL")
    connection.execute("PRAGMA busy_timeout=10000")
    try:
        yield connection
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()
