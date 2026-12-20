"""Notification API persistence tests."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

TOKEN = "test-session-token"


@pytest.fixture()
def client(monkeypatch: pytest.MonkeyPatch, tmp_path):
    monkeypatch.setenv("AGENTOS_SESSION_TOKEN", TOKEN)
    monkeypatch.setenv("AGENTOS_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("AGENTOS_SIMULATE_INTERVAL_SECONDS", "0")

    # Import after env is set so lifespan uses the temp database.
    from agentos.api.app import app

    with TestClient(app) as test_client:
        yield test_client


def _auth() -> dict[str, str]:
    return {"Authorization": f"Bearer {TOKEN}"}


def test_list_notifications_returns_seeded_items(client: TestClient) -> None:
    response = client.get("/v1/notifications", headers=_auth())
    assert response.status_code == 200
    payload = response.json()
    assert payload["unreadCount"] == 10
    assert len(payload["notifications"]) == 12
    titles = [item["title"] for item in payload["notifications"]]
    assert titles[0] == "Position restored"
    assert titles[-1] == "Reply ready for review"
    reply_ready = next(item for item in payload["notifications"] if item["id"] == 1)
    assert reply_ready["title"] == "Reply ready for review"
    assert reply_ready["isRead"] is False
    assert reply_ready["replyDraft"]["to"] == "you@company.com"


def test_mark_one_read_updates_unread_count(client: TestClient) -> None:
    response = client.post("/v1/notifications/2/read", headers=_auth())
    assert response.status_code == 200
    assert response.json()["unreadCount"] == 9

    listed = client.get("/v1/notifications", headers=_auth()).json()
    invoice = next(item for item in listed["notifications"] if item["id"] == 2)
    assert invoice["isRead"] is True


def test_mark_all_read_clears_badge(client: TestClient) -> None:
    response = client.post("/v1/notifications/read-all", headers=_auth())
    assert response.status_code == 200
    assert response.json()["unreadCount"] == 0

    listed = client.get("/v1/notifications", headers=_auth()).json()
    assert listed["unreadCount"] == 0
    assert all(item["isRead"] for item in listed["notifications"])


def test_update_reply_draft(client: TestClient) -> None:
    response = client.put(
        "/v1/notifications/1/reply-draft",
        headers=_auth(),
        json={"subject": "Re: Revised", "draftBody": "Updated body"},
    )
    assert response.status_code == 200
    draft = response.json()["notification"]["replyDraft"]
    assert draft["subject"] == "Re: Revised"
    assert draft["draftBody"] == "Updated body"


def test_notifications_require_auth(client: TestClient) -> None:
    assert client.get("/v1/notifications").status_code == 401


def test_clear_read_deletes_read_rows(client: TestClient) -> None:
    client.post("/v1/notifications/read-all", headers=_auth())
    response = client.delete("/v1/notifications/read", headers=_auth())
    assert response.status_code == 200
    assert response.json()["deleted"] == 12
    listed = client.get("/v1/notifications", headers=_auth()).json()
    assert listed["notifications"] == []
    assert listed["unreadCount"] == 0


def test_startup_removes_simulated_alerts(client: TestClient) -> None:
    from agentos.persistence import notifications as repo

    repo.insert_simulated_notification(client.app.state.db, 99)
    removed = repo.delete_simulated_notifications(client.app.state.db)
    assert removed == 1
    titles = [
        item["title"] for item in repo.list_notifications(client.app.state.db)
    ]
    assert all(not title.startswith("Simulated alert") for title in titles)


def test_format_notification_time_uses_received_datetime() -> None:
    from datetime import datetime, timezone

    from agentos.persistence.notifications import format_notification_time

    stamp = datetime(2026, 8, 18, 9, 15, tzinfo=timezone.utc)
    label = format_notification_time(stamp)
    assert "18 Aug 2026" in label
    assert ":" in label
    assert label.endswith("AM") or label.endswith("PM")
