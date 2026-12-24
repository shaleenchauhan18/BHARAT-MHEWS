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
REPORT_COLUMNS = {
    "zone_id": "TEXT",
    "severity": "TEXT NOT NULL DEFAULT 'moderate'",
    "reporter_role": "TEXT NOT NULL DEFAULT 'citizen'",
    "client_id": "TEXT",
    "observed_at": "TEXT",
}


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
        existing = {row["name"] for row in connection.execute("PRAGMA table_info(reports)")}
        for name, definition in REPORT_COLUMNS.items():
            if name not in existing:
                connection.execute(f"ALTER TABLE reports ADD COLUMN {name} {definition}")
        connection.execute("UPDATE reports SET observed_at = created_at WHERE observed_at IS NULL")
        connection.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS reports_client_id ON reports (client_id)"
        )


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


def timestamp(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat(timespec="microseconds")


def add_report(
    *,
    hazard: str,
    description: str,
    lat: float,
    lon: float,
    photo_name: str | None,
    zone_id: str,
    severity: str,
    official: bool,
    client_id: str | None,
    observed_at: datetime | None,
) -> sqlite3.Row:
    now = datetime.now(UTC)
    values = {
        "hazard": hazard,
        "description": description,
        "lat": lat,
        "lon": lon,
        "photo_name": photo_name,
        "zone_id": zone_id,
        "severity": severity,
        "reporter_role": "official" if official else "citizen",
        "status": "confirmed" if official else "unverified",
        "client_id": client_id,
        "observed_at": timestamp(observed_at or now),
        "created_at": timestamp(now),
    }
    with connect() as connection:
        cursor = connection.execute(
            f"INSERT INTO reports ({', '.join(values)}) "
            f"VALUES ({', '.join('?' for _ in values)})",
            tuple(values.values()),
        )
        return connection.execute(
            "SELECT * FROM reports WHERE id = ?", (cursor.lastrowid,)
        ).fetchone()


def find_report(client_id: str) -> sqlite3.Row | None:
    with connect() as connection:
        return connection.execute(
            "SELECT * FROM reports WHERE client_id = ?", (client_id,)
        ).fetchone()


def reports_since(moment: datetime) -> list[sqlite3.Row]:
    with connect() as connection:
        return connection.execute(
            "SELECT * FROM reports WHERE observed_at >= ? ORDER BY observed_at DESC",
            (timestamp(moment),),
        ).fetchall()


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
