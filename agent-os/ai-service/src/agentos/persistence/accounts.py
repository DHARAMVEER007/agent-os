"""Account metadata persistence (non-secret)."""

from __future__ import annotations

import sqlite3
from typing import Any


def list_accounts(connection: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = connection.execute(
        """
        SELECT provider, email, status, connected_at, updated_at
        FROM accounts
        ORDER BY provider ASC
        """
    ).fetchall()
    return [
        {
            "provider": row["provider"],
            "email": row["email"],
            "status": row["status"],
            "connectedAt": row["connected_at"],
            "updatedAt": row["updated_at"],
        }
        for row in rows
    ]


def get_account(
    connection: sqlite3.Connection,
    provider: str,
) -> dict[str, Any] | None:
    row = connection.execute(
        """
        SELECT provider, email, status, connected_at, updated_at
        FROM accounts
        WHERE provider = ?
        """,
        (provider,),
    ).fetchone()
    if row is None:
        return None
    return {
        "provider": row["provider"],
        "email": row["email"],
        "status": row["status"],
        "connectedAt": row["connected_at"],
        "updatedAt": row["updated_at"],
    }


def upsert_account(
    connection: sqlite3.Connection,
    *,
    provider: str,
    email: str,
    status: str = "connected",
) -> dict[str, Any]:
    connection.execute(
        """
        INSERT INTO accounts (provider, email, status, connected_at, updated_at)
        VALUES (?, ?, ?, datetime('now'), datetime('now'))
        ON CONFLICT(provider) DO UPDATE SET
            email = excluded.email,
            status = excluded.status,
            updated_at = datetime('now')
        """,
        (provider, email, status),
    )
    connection.commit()
    account = get_account(connection, provider)
    assert account is not None
    return account


def delete_account(connection: sqlite3.Connection, provider: str) -> bool:
    cursor = connection.execute(
        "DELETE FROM accounts WHERE provider = ?",
        (provider,),
    )
    connection.commit()
    return cursor.rowcount > 0
