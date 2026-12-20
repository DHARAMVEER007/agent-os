"""Settings API tests."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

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


def test_get_default_settings(client: TestClient) -> None:
    response = client.get("/v1/settings", headers=_auth())
    assert response.status_code == 200
    payload = response.json()
    assert "emailFilter" in payload
    ef = payload["emailFilter"]
    assert ef["filterMode"] == "focused_clean"
    assert ef["ignoreNoreply"] is True
    assert ef["ignoreNewsletters"] is True
    assert ef["requireDirectTo"] is False
    assert ef["onlyUnread"] is False
    assert ef["vipSenders"] == []
    assert ef["blockedSenders"] == []


def test_update_settings(client: TestClient) -> None:
    update_data = {
        "emailFilter": {
            "filterMode": "high_signal",
            "ignoreNoreply": True,
            "ignoreNewsletters": True,
            "requireDirectTo": True,
            "onlyUnread": True,
            "vipSenders": ["boss@company.com"],
            "blockedSenders": ["spammer@evil.com"],
        }
    }
    response = client.put("/v1/settings", json=update_data, headers=_auth())
    assert response.status_code == 200
    updated = response.json()
    assert updated["emailFilter"]["filterMode"] == "high_signal"
    assert updated["emailFilter"]["requireDirectTo"] is True
    assert updated["emailFilter"]["onlyUnread"] is True
    assert updated["emailFilter"]["vipSenders"] == ["boss@company.com"]

    # Verify persistent on GET
    fetched = client.get("/v1/settings", headers=_auth()).json()
    assert fetched["emailFilter"]["filterMode"] == "high_signal"
    assert fetched["emailFilter"]["vipSenders"] == ["boss@company.com"]
