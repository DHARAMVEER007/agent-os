"""SQLite helpers for the AgentOS sidecar."""

from __future__ import annotations

import os
import sqlite3
from pathlib import Path

_SCHEMA = """
CREATE TABLE IF NOT EXISTS notifications (
    id INTEGER PRIMARY KEY,
    source TEXT NOT NULL,
    severity TEXT NOT NULL,
    action TEXT NOT NULL,
    title TEXT NOT NULL,
    detail TEXT NOT NULL,
    time_label TEXT NOT NULL,
    is_read INTEGER NOT NULL DEFAULT 0,
    reply_draft_json TEXT,
    provider_message_id TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS accounts (
    provider TEXT PRIMARY KEY,
    email TEXT NOT NULL,
    status TEXT NOT NULL,
    connected_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS work_items (
    source TEXT NOT NULL,
    item_key TEXT NOT NULL,
    position INTEGER NOT NULL,
    item_json TEXT NOT NULL,
    synced_at TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (source, item_key)
);

CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value_json TEXT NOT NULL,
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);
"""


def data_dir() -> Path:
    configured = os.environ.get("AGENTOS_DATA_DIR")
    if configured:
        path = Path(configured)
    else:
        path = Path.home() / ".agentos" / "dev-data"
    path.mkdir(parents=True, exist_ok=True)
    return path


def database_path() -> Path:
    return data_dir() / "agentos.sqlite3"


def connect() -> sqlite3.Connection:
    connection = sqlite3.connect(database_path(), check_same_thread=False)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


def initialize_database(connection: sqlite3.Connection) -> None:
    connection.executescript(_SCHEMA)
    _ensure_notification_provider_message_id(connection)
    connection.commit()


def _ensure_notification_provider_message_id(connection: sqlite3.Connection) -> None:
    columns = {
        row["name"]
        for row in connection.execute("PRAGMA table_info(notifications)").fetchall()
    }
    if "provider_message_id" not in columns:
        connection.execute(
            "ALTER TABLE notifications ADD COLUMN provider_message_id TEXT"
        )
    connection.execute(
        """
        CREATE UNIQUE INDEX IF NOT EXISTS idx_notifications_provider_message_id
        ON notifications(provider_message_id)
        WHERE provider_message_id IS NOT NULL
        """
    )
