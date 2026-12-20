"""Tests for Outlook message read status synchronization."""

from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient

from agentos.integrations.microsoft import mail as graph_mail
from agentos.persistence import accounts as accounts_repo
from agentos.persistence import notifications as notifications_repo

TOKEN = "test-session-token"


@pytest.fixture()
def client(monkeypatch: pytest.MonkeyPatch, tmp_path):
    monkeypatch.setenv("AGENTOS_SESSION_TOKEN", TOKEN)
    monkeypatch.setenv("AGENTOS_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("AGENTOS_SIMULATE_INTERVAL_SECONDS", "0")
    monkeypatch.setenv("AGENTOS_OUTLOOK_POLL_SECONDS", "0")

    from agentos.api.app import app

    with TestClient(app) as test_client:
        yield test_client


def _auth() -> dict[str, str]:
    return {"Authorization": f"Bearer {TOKEN}"}


def test_mark_graph_message_read_sends_patch() -> None:
    with patch("httpx.AsyncClient.patch", new_callable=AsyncMock) as mock_patch:
        mock_patch.return_value.status_code = 200

        result = asyncio.run(
            graph_mail.mark_graph_message_read("fake-access-token", "msg-123")
        )
        assert result is True
        mock_patch.assert_called_once_with(
            "https://graph.microsoft.com/v1.0/me/messages/msg-123",
            headers={
                "Authorization": "Bearer fake-access-token",
                "Content-Type": "application/json",
            },
            json={"isRead": True},
        )


def test_sync_outlook_message_read_handles_non_outlook_id(client: TestClient) -> None:
    db = client.app.state.db
    result = asyncio.run(graph_mail.sync_outlook_message_read(db, "github:123"))
    assert result is False


def test_mark_notification_read_triggers_outlook_sync(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db = client.app.state.db
    created = notifications_repo.insert_email_notification(
        db,
        provider_message_id="outlook:msg-abc-999",
        title="Sync Test",
        detail="Sender — Detail",
    )
    assert created is not None

    sync_called = []

    async def fake_sync(_db, provider_id: str):
        sync_called.append(provider_id)
        return True

    monkeypatch.setattr(
        "agentos.api.notifications.sync_outlook_message_read",
        fake_sync,
    )

    response = client.post(f"/v1/notifications/{created['id']}/read", headers=_auth())
    assert response.status_code == 200
    assert response.json()["isRead"] is True

    # Allow background task to execute
    asyncio.run(asyncio.sleep(0.01))
    assert sync_called == ["outlook:msg-abc-999"]
