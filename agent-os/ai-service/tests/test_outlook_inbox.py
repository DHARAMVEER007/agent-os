"""Outlook inbox polling tests."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from agentos.persistence import accounts as accounts_repo
from agentos.persistence import notifications as notifications_repo
from agentos.workers import outlook_inbox

TOKEN = "test-session-token"


@pytest.fixture()
def client(monkeypatch: pytest.MonkeyPatch, tmp_path):
    monkeypatch.setenv("AGENTOS_SESSION_TOKEN", TOKEN)
    monkeypatch.setenv("AGENTOS_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("AGENTOS_SIMULATE_INTERVAL_SECONDS", "0")
    monkeypatch.setenv("AGENTOS_OUTLOOK_POLL_SECONDS", "0")
    monkeypatch.setenv("AGENTOS_MS_CLIENT_ID", "00000000-0000-0000-0000-000000000001")

    from agentos.api.app import app

    with TestClient(app) as test_client:
        yield test_client


def test_insert_email_notification_dedupes(client: TestClient) -> None:
    db = client.app.state.db
    first = notifications_repo.insert_email_notification(
        db,
        provider_message_id="outlook:msg-1",
        title="Hello",
        detail="Ada — hi",
        received_at="2026-08-18T09:15:00Z",
    )
    updated = notifications_repo.update_email_notification_time(
        db,
        provider_message_id="outlook:msg-1",
        received_at="2026-08-18T11:40:00Z",
    )
    second = notifications_repo.insert_email_notification(
        db,
        provider_message_id="outlook:msg-1",
        title="Hello again",
        detail="Ada — hi again",
    )
    refreshed = notifications_repo.get_notification(db, first["id"])
    assert first is not None
    assert updated is True
    assert refreshed is not None
    assert refreshed["time"] == notifications_repo.format_notification_time(
        "2026-08-18T11:40:00Z"
    )
    assert second is None


def test_poll_skips_without_outlook_account(client: TestClient) -> None:
    created = asyncio.run(outlook_inbox.poll_outlook_inbox_once(client.app))
    assert created == 0


def test_poll_inserts_graph_messages(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db = client.app.state.db
    accounts_repo.upsert_account(
        db,
        provider="outlook",
        email="you@example.com",
        status="connected",
    )

    monkeypatch.setattr(
        outlook_inbox.outlook_secrets,
        "load_outlook_refresh_token",
        lambda: "refresh-token",
    )

    async def fake_refresh(_token: str):
        return {"access_token": "access-token"}

    async def fake_list(_access_token: str, *, top: int = 25):
        return [
            {
                "id": "aaa",
                "subject": "Real inbox mail",
                "preview": "Body preview",
                "senderName": "Maya",
                "senderAddress": "maya@company.com",
                "receivedDateTime": "2026-08-18T10:05:00Z",
                "isRead": False,
            },
            {
                "id": "bbb",
                "subject": "Already seen",
                "preview": "x",
                "senderName": "Sam",
                "senderAddress": "sam@company.com",
                "receivedDateTime": "2026-08-17T08:00:00Z",
                "isRead": True,
            },
        ]

    monkeypatch.setattr(outlook_inbox.oauth, "refresh_access_token", fake_refresh)
    monkeypatch.setattr(
        outlook_inbox.graph_mail,
        "list_recent_inbox_messages",
        fake_list,
    )

    events: list[dict] = []

    async def capture(event: dict) -> None:
        events.append(event)

    client.app.state.events = SimpleNamespace(broadcast=capture)

    created = asyncio.run(outlook_inbox.poll_outlook_inbox_once(client.app))
    assert created == 2
    assert any(event["type"] == "notification.created" for event in events)

    created_again = asyncio.run(outlook_inbox.poll_outlook_inbox_once(client.app))
    assert created_again == 0

    listed = notifications_repo.list_notifications(db)
    titles = [item["title"] for item in listed]
    assert titles[0] == "Real inbox mail"
    newest = listed[0]
    assert newest["time"] == notifications_repo.format_notification_time(
        "2026-08-18T10:05:00Z"
    )
    older = next(item for item in listed if item["title"] == "Already seen")
    assert older["time"] == notifications_repo.format_notification_time(
        "2026-08-17T08:00:00Z"
    )


def test_poll_filters_unwanted_messages(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db = client.app.state.db
    accounts_repo.upsert_account(
        db,
        provider="outlook",
        email="you@example.com",
        status="connected",
    )

    monkeypatch.setattr(
        outlook_inbox.outlook_secrets,
        "load_outlook_refresh_token",
        lambda: "refresh-token",
    )

    async def fake_refresh(_token: str):
        return {"access_token": "access-token"}

    # Mixed messages: 1 no-reply, 1 newsletter, 1 other-inbox, 1 valid focused email
    async def fake_list(_access_token: str, *, top: int = 25):
        return [
            {
                "id": "msg-valid",
                "subject": "Important Project Update",
                "preview": "Can we meet tomorrow at 10am?",
                "senderName": "Maya",
                "senderAddress": "maya@company.com",
                "receivedDateTime": "2026-08-18T10:05:00Z",
                "isRead": False,
                "inferenceClassification": "focused",
                "toRecipients": ["you@example.com"],
            },
            {
                "id": "msg-noreply",
                "subject": "Password reset or build alert",
                "preview": "Automated alert from CI",
                "senderName": "GitHub",
                "senderAddress": "no-reply@github.com",
                "receivedDateTime": "2026-08-18T10:04:00Z",
                "isRead": False,
                "inferenceClassification": "focused",
            },
            {
                "id": "msg-newsletter",
                "subject": "Weekly Newsletter Issue 42",
                "preview": "Read this week's top stories",
                "senderName": "Tech News",
                "senderAddress": "news@techweekly.com",
                "receivedDateTime": "2026-08-18T10:03:00Z",
                "isRead": False,
                "inferenceClassification": "focused",
                "hasUnsubscribe": True,
            },
            {
                "id": "msg-other",
                "subject": "50% off pizza today",
                "preview": "Order now with coupon",
                "senderName": "Pizza Deals",
                "senderAddress": "deals@pizza.com",
                "receivedDateTime": "2026-08-18T10:02:00Z",
                "isRead": False,
                "inferenceClassification": "other",
            },
        ]

    monkeypatch.setattr(outlook_inbox.oauth, "refresh_access_token", fake_refresh)
    monkeypatch.setattr(
        outlook_inbox.graph_mail,
        "list_recent_inbox_messages",
        fake_list,
    )

    client.app.state.events = SimpleNamespace(broadcast=lambda _: asyncio.sleep(0))

    created = asyncio.run(outlook_inbox.poll_outlook_inbox_once(client.app))
    # Only msg-valid should be inserted! The other 3 should be filtered out.
    assert created == 1

    listed = notifications_repo.list_notifications(db)
    email_items = [item for item in listed if item["source"] == "Email"]
    assert any(item["title"] == "Important Project Update" for item in email_items)
    assert not any(item["title"] == "Password reset or build alert" for item in email_items)
    assert not any(item["title"] == "Weekly Newsletter Issue 42" for item in email_items)
    assert not any(item["title"] == "50% off pizza today" for item in email_items)

