"""Cached work items (Jira issues, later GitHub PRs) and their sync state."""

from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime
from typing import Any

from agentos.persistence import settings as settings_repo


def _sync_key(source: str) -> str:
    return f"work.{source}.sync"


def replace_items(
    connection: sqlite3.Connection,
    source: str,
    items: list[dict[str, Any]],
) -> None:
    """Swap the whole cached list for a source in one transaction."""
    with connection:
        connection.execute("DELETE FROM work_items WHERE source = ?", (source,))
        connection.executemany(
            """
            INSERT OR REPLACE INTO work_items (source, item_key, position, item_json)
            VALUES (?, ?, ?, ?)
            """,
            [
                (source, str(item["key"]), position, json.dumps(item))
                for position, item in enumerate(items)
            ],
        )


def list_items(connection: sqlite3.Connection, source: str) -> list[dict[str, Any]]:
    rows = connection.execute(
        """
        SELECT item_json FROM work_items
        WHERE source = ?
        ORDER BY position ASC
        """,
        (source,),
    ).fetchall()
    items: list[dict[str, Any]] = []
    for row in rows:
        try:
            items.append(json.loads(row["item_json"]))
        except ValueError:
            continue
    return items


def clear_source(connection: sqlite3.Connection, source: str) -> None:
    with connection:
        connection.execute("DELETE FROM work_items WHERE source = ?", (source,))
        connection.execute(
            "DELETE FROM settings WHERE key = ?",
            (_sync_key(source),),
        )


def record_sync(
    connection: sqlite3.Connection,
    source: str,
    *,
    error: str | None,
    succeeded: bool,
) -> dict[str, Any]:
    """Store when the last attempt ran, the last success, and any error."""
    state = get_sync_state(connection, source)
    now = datetime.now(UTC).isoformat(timespec="seconds")
    state["attemptedAt"] = now
    state["error"] = error
    if succeeded:
        state["syncedAt"] = now
    settings_repo.set_setting_json(connection, _sync_key(source), state)
    return state


def get_sync_state(connection: sqlite3.Connection, source: str) -> dict[str, Any]:
    raw = settings_repo.get_setting_json(connection, _sync_key(source), {})
    state = raw if isinstance(raw, dict) else {}
    return {
        "syncedAt": state.get("syncedAt"),
        "attemptedAt": state.get("attemptedAt"),
        "error": state.get("error"),
    }
