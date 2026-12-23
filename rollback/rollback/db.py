"""Everything saved in SQLite: deployments and incidents. Times are UTC text."""

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime

from rollback.config import settings

TABLES = """
CREATE TABLE IF NOT EXISTS deployments (
    id INTEGER PRIMARY KEY,
    version TEXT NOT NULL,
    slot TEXT NOT NULL CHECK (slot IN ('a', 'b')),
    status TEXT NOT NULL CHECK (
        status IN ('starting', 'watching', 'good', 'replaced', 'rolled_back', 'failed')
    ),
    is_live INTEGER NOT NULL DEFAULT 0,
    live_at TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS only_one_live ON deployments (is_live) WHERE is_live = 1;

CREATE TABLE IF NOT EXISTS incidents (
    id INTEGER PRIMARY KEY,
    deployment_id INTEGER NOT NULL REFERENCES deployments (id),
    status TEXT NOT NULL CHECK (status IN ('needs_owner', 'closed')),
    reason TEXT NOT NULL,
    error TEXT NOT NULL,
    first_error_at TEXT NOT NULL,
    opened_at TEXT NOT NULL,
    rolled_back_at TEXT,
    closed_at TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS only_one_open ON incidents (closed_at IS NULL)
WHERE closed_at IS NULL;
"""

INCIDENTS = """
SELECT incidents.*, deployments.version
FROM incidents JOIN deployments ON deployments.id = incidents.deployment_id
"""


@contextmanager
def connect() -> Iterator[sqlite3.Connection]:
    """One transaction: saved if the block finishes, undone if it fails."""
    conn = sqlite3.connect(settings.db_file, timeout=10)
    conn.row_factory = sqlite3.Row
    try:
        with conn:
            yield conn
    finally:
        conn.close()


def create_tables() -> None:
    with connect() as conn:
        conn.executescript(TABLES)


def _one(query: str, *values) -> dict | None:
    with connect() as conn:
        row = conn.execute(query, values).fetchone()
    return dict(row) if row else None


def get_deployment(deployment_id: int) -> dict | None:
    return _one("SELECT * FROM deployments WHERE id = ?", deployment_id)


def live_deployment() -> dict | None:
    return _one("SELECT * FROM deployments WHERE is_live = 1")


def last_good() -> dict | None:
    """The version we can go back to: a good one, still in the idle slot."""
    return _one("SELECT * FROM deployments WHERE status = 'good' AND is_live = 0")


def start_deployment(version: str) -> dict:
    """Give the idle slot to a new version. Whatever was in that slot is overwritten."""
    live = live_deployment()
    slot = "b" if live and live["slot"] == "a" else "a"
    with connect() as conn:
        conn.execute("UPDATE deployments SET status = 'failed' WHERE status = 'starting'")
        conn.execute(
            "UPDATE deployments SET status = 'replaced' WHERE status = 'good' AND is_live = 0"
        )
        new_id = conn.execute(
            "INSERT INTO deployments (version, slot, status) VALUES (?, ?, 'starting')",
            [version, slot],
        ).lastrowid
    return get_deployment(new_id)


def go_live(deployment_id: int, now: datetime) -> None:
    with connect() as conn:
        conn.execute("UPDATE deployments SET is_live = 0")
        conn.execute(
            "UPDATE deployments SET is_live = 1, live_at = ?, status = 'watching' WHERE id = ?",
            [now.isoformat(), deployment_id],
        )


def mark_good(deployment_id: int) -> None:
    with connect() as conn:
        conn.execute("UPDATE deployments SET status = 'good' WHERE id = ?", [deployment_id])


def open_incident(
    deployment: dict,
    reason: str,
    error: str,
    first_error_at: datetime,
    now: datetime,
    roll_back_to: dict | None = None,
) -> None:
    """Save an incident and, if asked, the rollback. Both are saved, or neither is."""
    with connect() as conn:
        conn.execute(
            """INSERT INTO incidents
            (deployment_id, status, reason, error, first_error_at, opened_at, rolled_back_at)
            VALUES (?, 'needs_owner', ?, ?, ?, ?, ?)""",
            [
                deployment["id"],
                reason,
                error,
                first_error_at.isoformat(),
                now.isoformat(),
                now.isoformat() if roll_back_to else None,
            ],
        )
        if roll_back_to:
            conn.execute(
                "UPDATE deployments SET is_live = 0, status = 'rolled_back' WHERE id = ?",
                [deployment["id"]],
            )
            conn.execute(
                "UPDATE deployments SET is_live = 1, live_at = ? WHERE id = ?",
                [now.isoformat(), roll_back_to["id"]],
            )


def get_open_incident() -> dict | None:
    return _one(INCIDENTS + "WHERE closed_at IS NULL")


def get_incident(incident_id: int) -> dict | None:
    return _one(INCIDENTS + "WHERE incidents.id = ?", incident_id)


def list_incidents() -> list[dict]:
    with connect() as conn:
        return [dict(row) for row in conn.execute(INCIDENTS + "ORDER BY incidents.id DESC")]


def set_reason(incident_id: int, reason: str) -> None:
    with connect() as conn:
        conn.execute("UPDATE incidents SET reason = ? WHERE id = ?", [reason, incident_id])


def close_incident(incident_id: int, now: datetime) -> None:
    with connect() as conn:
        conn.execute(
            "UPDATE incidents SET status = 'closed', closed_at = ? WHERE id = ?",
            [now.isoformat(), incident_id],
        )
