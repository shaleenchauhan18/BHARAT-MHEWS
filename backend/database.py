import json
import sqlite3
import time
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import Any

from backend import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS api_cache (
    key TEXT PRIMARY KEY,
    payload TEXT NOT NULL,
    fetched_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS reports (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    hazard TEXT NOT NULL,
    description TEXT NOT NULL,
    lat REAL NOT NULL,
    lon REAL NOT NULL,
    photo_name TEXT,
    status TEXT NOT NULL DEFAULT 'unverified',
    created_at TEXT NOT NULL
);
"""


@contextmanager
def connect() -> Iterator[sqlite3.Connection]:
    connection = sqlite3.connect(config.DB_PATH, timeout=10)
    connection.row_factory = sqlite3.Row
    try:
        with connection:
            yield connection
    finally:
        connection.close()


def initialise() -> None:
    config.DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    with connect() as connection:
        connection.executescript(SCHEMA)


def read_cache(key: str) -> tuple[Any, float] | None:
    with connect() as connection:
        row = connection.execute(
            "SELECT payload, fetched_at FROM api_cache WHERE key = ?", (key,)
        ).fetchone()
    return (json.loads(row["payload"]), row["fetched_at"]) if row else None


def write_cache(key: str, payload: Any, fetched_at: float | None = None) -> None:
    with connect() as connection:
        connection.execute(
            "INSERT OR REPLACE INTO api_cache (key, payload, fetched_at) VALUES (?, ?, ?)",
            (key, json.dumps(payload), time.time() if fetched_at is None else fetched_at),
        )


def add_report(
    hazard: str, description: str, lat: float, lon: float, photo_name: str | None
) -> sqlite3.Row:
    with connect() as connection:
        cursor = connection.execute(
            "INSERT INTO reports (hazard, description, lat, lon, photo_name, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (hazard, description, lat, lon, photo_name, datetime.now(UTC).isoformat()),
        )
        return connection.execute(
            "SELECT * FROM reports WHERE id = ?", (cursor.lastrowid,)
        ).fetchone()


def list_reports(hazard: str | None, limit: int) -> list[sqlite3.Row]:
    query = "SELECT * FROM reports"
    values: list[Any] = []
    if hazard:
        query += " WHERE hazard = ?"
        values.append(hazard)
    query += " ORDER BY id DESC LIMIT ?"
    values.append(limit)
    with connect() as connection:
        return connection.execute(query, values).fetchall()
