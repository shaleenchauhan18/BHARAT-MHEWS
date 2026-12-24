import json
import sqlite3
import time
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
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
CREATE TABLE IF NOT EXISTS rain_readings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    zone_id TEXT NOT NULL,
    lat REAL NOT NULL,
    lon REAL NOT NULL,
    rain_mm REAL NOT NULL,
    official INTEGER NOT NULL,
    client_id TEXT UNIQUE,
    observed_at TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS alert_log (
    zone_id TEXT NOT NULL,
    hazard TEXT NOT NULL,
    stage_rank INTEGER NOT NULL,
    first_shown_at TEXT NOT NULL,
    last_shown_at TEXT NOT NULL,
    seen_at TEXT,
    seen_rank INTEGER,
    PRIMARY KEY (zone_id, hazard)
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


def add_rain_reading(
    *,
    zone_id: str,
    lat: float,
    lon: float,
    rain_mm: float,
    official: bool,
    client_id: str | None,
    observed_at: datetime | None,
) -> sqlite3.Row:
    """Store a reading. A repeated client_id returns the reading that is already stored."""
    now = datetime.now(UTC)
    with connect() as connection:
        connection.execute(
            "INSERT INTO rain_readings "
            "(zone_id, lat, lon, rain_mm, official, client_id, observed_at, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT (client_id) DO NOTHING",
            (
                zone_id,
                lat,
                lon,
                rain_mm,
                int(official),
                client_id,
                timestamp(observed_at or now),
                timestamp(now),
            ),
        )
        if client_id:
            return connection.execute(
                "SELECT * FROM rain_readings WHERE client_id = ?", (client_id,)
            ).fetchone()
        return connection.execute(
            "SELECT * FROM rain_readings WHERE id = last_insert_rowid()"
        ).fetchone()


def rain_since(moment: datetime) -> list[sqlite3.Row]:
    with connect() as connection:
        return connection.execute(
            "SELECT * FROM rain_readings WHERE observed_at >= ? ORDER BY observed_at DESC, id DESC",
            (timestamp(moment),),
        ).fetchall()


def log_alerts(
    now: datetime, alerts: list[tuple[str, str, int]]
) -> dict[tuple[str, str], sqlite3.Row]:
    """Record when each live alert was first shown. A gap starts a new, unseen episode."""
    if not alerts:
        return {}
    oldest = timestamp(now - timedelta(hours=config.ALERT_EPISODE_HOURS))
    with connect() as connection:
        connection.execute("BEGIN IMMEDIATE")
        connection.execute("DELETE FROM alert_log WHERE last_shown_at < ?", (oldest,))
        connection.executemany(
            "INSERT INTO alert_log (zone_id, hazard, stage_rank, first_shown_at, last_shown_at) "
            "VALUES (?, ?, ?, ?, ?) ON CONFLICT (zone_id, hazard) DO UPDATE SET "
            "stage_rank = excluded.stage_rank, last_shown_at = excluded.last_shown_at",
            [(*alert, timestamp(now), timestamp(now)) for alert in alerts],
        )
        rows = connection.execute("SELECT * FROM alert_log").fetchall()
    return {(row["zone_id"], row["hazard"]): row for row in rows}


def mark_alert_seen(zone_id: str, hazard: str, now: datetime) -> bool:
    oldest = timestamp(now - timedelta(hours=config.ALERT_EPISODE_HOURS))
    with connect() as connection:
        cursor = connection.execute(
            "UPDATE alert_log SET seen_at = ?, seen_rank = stage_rank "
            "WHERE zone_id = ? AND hazard = ? AND last_shown_at >= ?",
            (timestamp(now), zone_id, hazard, oldest),
        )
        return cursor.rowcount == 1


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
