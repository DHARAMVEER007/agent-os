"""Outlook OAuth and account API tests."""

from __future__ import annotations

import hashlib

import pytest
from fastapi.testclient import TestClient

from agentos.integrations.microsoft import oauth

TOKEN = "test-session-token"
CLIENT_ID = "00000000-0000-0000-0000-000000000001"


@pytest.fixture()
def client(monkeypatch: pytest.MonkeyPatch, tmp_path):
    monkeypatch.setenv("AGENTOS_SESSION_TOKEN", TOKEN)
    monkeypatch.setenv("AGENTOS_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("AGENTOS_SIMULATE_INTERVAL_SECONDS", "0")
    monkeypatch.setenv("AGENTOS_PORT", "8741")
    monkeypatch.delenv("AGENTOS_MS_CLIENT_ID", raising=False)
    oauth._pending.clear()

    from agentos.api.app import app

    with TestClient(app) as test_client:
        yield test_client

    oauth._pending.clear()


def _auth() -> dict[str, str]:
    return {"Authorization": f"Bearer {TOKEN}"}


def test_pkce_pair_is_s256(monkeypatch: pytest.MonkeyPatch) -> None:
    verifier, challenge = oauth.create_pkce_pair()
    assert len(verifier) >= 43
    expected = (
        __import__("base64")
        .urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest())
        .rstrip(b"=")
        .decode("ascii")
    )
    assert challenge == expected


def test_email_from_id_token_reads_preferred_username() -> None:
    import base64
    import json

    payload = (
        base64.urlsafe_b64encode(
            json.dumps({"preferred_username": "you@example.com"}).encode("utf-8")
        )
        .rstrip(b"=")
        .decode("ascii")
    )
    token = f"header.{payload}.sig"
    assert oauth.email_from_id_token(token) == "you@example.com"


def test_email_from_claims_accepts_unique_name() -> None:
    assert (
        oauth.email_from_claims({"unique_name": "you@example.com"}) == "you@example.com"
    )


def test_begin_authorization_requires_client_id(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("AGENTOS_MS_CLIENT_ID", raising=False)
    with pytest.raises(oauth.OAuthConfigError):
        oauth.begin_authorization()


def test_connect_without_client_id_returns_503(client: TestClient) -> None:
    response = client.post("/v1/accounts/outlook/connect", headers=_auth())
    assert response.status_code == 503
    assert "AGENTOS_MS_CLIENT_ID" in response.json()["detail"]


def test_connect_returns_authorize_url(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("AGENTOS_MS_CLIENT_ID", CLIENT_ID)
    response = client.post("/v1/accounts/outlook/connect", headers=_auth())
    assert response.status_code == 200
    payload = response.json()
    assert payload["authorizeUrl"].startswith(
        "https://login.microsoftonline.com/common/oauth2/v2.0/authorize?"
    )
    assert "code_challenge=" in payload["authorizeUrl"]
    assert payload["state"]
    assert payload["redirectUri"].endswith("/oauth/microsoft/callback")
    assert payload["state"] in oauth._pending


def test_callback_rejects_bad_state(client: TestClient) -> None:
    response = client.get(
        "/oauth/microsoft/callback",
        params={"code": "unused", "state": "not-a-real-state"},
    )
    assert response.status_code == 200
    assert "Invalid or expired OAuth state" in response.text


def test_list_accounts_empty(client: TestClient) -> None:
    response = client.get("/v1/accounts", headers=_auth())
    assert response.status_code == 200
    assert response.json() == {"accounts": []}


def test_disconnect_removes_account_row(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cleared: list[bool] = []

    def fake_clear() -> None:
        cleared.append(True)

    monkeypatch.setattr(
        "agentos.api.accounts.outlook_secrets.clear_outlook_refresh_token",
        fake_clear,
    )

    from agentos.persistence import accounts as accounts_repo

    accounts_repo.upsert_account(
        client.app.state.db,
        provider="outlook",
        email="you@example.com",
        status="connected",
    )

    listed = client.get("/v1/accounts", headers=_auth()).json()
    assert len(listed["accounts"]) == 1

    response = client.delete("/v1/accounts/outlook", headers=_auth())
    assert response.status_code == 200
    assert response.json()["disconnected"] is True
    assert cleared == [True]
    assert client.get("/v1/accounts", headers=_auth()).json()["accounts"] == []


def test_accounts_require_auth(client: TestClient) -> None:
    assert client.get("/v1/accounts").status_code == 401
    assert client.post("/v1/accounts/outlook/connect").status_code == 401
