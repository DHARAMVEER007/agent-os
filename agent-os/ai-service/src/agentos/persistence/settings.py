"""Settings persistence for AgentOS sidecar."""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from agentos.integrations.microsoft.filter import EmailFilterSettings

EMAIL_FILTER_KEY = "email_filter"


def get_setting_json(
    connection: sqlite3.Connection,
    key: str,
    default: Any = None,
) -> Any:
    """Load setting value JSON by key."""
    row = connection.execute(
        """
        SELECT value_json
        FROM settings
        WHERE key = ?
        LIMIT 1
        """,
        (key,),
    ).fetchone()
    if row is None:
        return default
    try:
        return json.loads(row["value_json"])
    except (ValueError, TypeError):
        return default


def set_setting_json(
    connection: sqlite3.Connection,
    key: str,
    value: Any,
) -> None:
    """Store setting value JSON by key."""
    payload = json.dumps(value)
    connection.execute(
        """
        INSERT INTO settings (key, value_json, updated_at)
        VALUES (?, ?, datetime('now'))
        ON CONFLICT(key) DO UPDATE SET
            value_json = excluded.value_json,
            updated_at = datetime('now')
        """,
        (key, payload),
    )
    connection.commit()


def get_email_filter_settings(connection: sqlite3.Connection) -> EmailFilterSettings:
    """Load EmailFilterSettings from DB or return defaults."""
    raw = get_setting_json(connection, EMAIL_FILTER_KEY)
    if isinstance(raw, dict):
        return EmailFilterSettings.from_dict(raw)
    return EmailFilterSettings()


def save_email_filter_settings(
    connection: sqlite3.Connection,
    settings: EmailFilterSettings,
) -> None:
    """Save EmailFilterSettings to DB."""
    set_setting_json(connection, EMAIL_FILTER_KEY, settings.to_dict())
