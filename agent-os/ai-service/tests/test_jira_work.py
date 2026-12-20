"""Jira over MCP: normalization, paging, keychain storage, connect and sync."""

from __future__ import annotations

import asyncio
import json
import time
from types import SimpleNamespace
from typing import Any

import keyring
import pytest
from fastapi.testclient import TestClient
from mcp.shared.auth import OAuthToken

from agentos.integrations.atlassian import auth as atlassian_auth
from agentos.integrations.atlassian import jira
from agentos.integrations.mcp.client import McpToolError, call_json
from agentos.integrations.mcp.token_store import KeyringTokenStorage

SESSION = "test-sess"
SITE_URL = "https://example.atlassian.net"
CLOUD_ID = "cloud-123"
PLACEHOLDER = "placeholder"


def _fake_oauth() -> OAuthToken:
    return OAuthToken(access_token=PLACEHOLDER, refresh_token=PLACEHOLDER)


def _issue(key: str, *, category_key: str = "new", sprint: Any = None) -> dict:
    fields: dict[str, Any] = {
        "summary": f"Summary {key}",
        "status": {
            "name": "In Review" if category_key == "indeterminate" else "To Do",
            "statusCategory": {"key": category_key, "name": "ignored"},
        },
        "priority": {"name": "High"},
        "issuetype": {"name": "Bug"},
        "project": {"key": "PROJ"},
        "updated": "2026-12-18T05:47:00.000-0500",
    }
    if sprint is not None:
        fields[jira.SPRINT_FIELD] = sprint
    return {"key": key, "fields": fields}


class FakeResult:
    def __init__(self, payload: Any, *, is_error: bool = False) -> None:
        self.structuredContent = payload if isinstance(payload, dict) else None
        self.content = [SimpleNamespace(text=json.dumps(payload))]
        self.isError = is_error


@pytest.fixture(autouse=True)
def fake_keyring(monkeypatch: pytest.MonkeyPatch) -> dict:
    store: dict[tuple[str, str], str] = {}

    def get_password(service: str, username: str) -> str | None:
        return store.get((service, username))

    def set_password(service: str, username: str, value: str) -> None:
        store[(service, username)] = value

    def delete_password(service: str, username: str) -> None:
        if (service, username) not in store:
            raise keyring.errors.PasswordDeleteError("missing")
        del store[(service, username)]

    monkeypatch.setattr(keyring, "get_password", get_password)
    monkeypatch.setattr(keyring, "set_password", set_password)
    monkeypatch.setattr(keyring, "delete_password", delete_password)
    return store


# --- pure helpers ---------------------------------------------------------------


def test_normalize_issue_reads_rest_shape_and_prefers_active_sprint() -> None:
    raw = _issue(
        "PROJ-1",
        category_key="indeterminate",
        sprint=[
            {"name": "Sprint 11", "state": "closed"},
            {"name": "Sprint 12", "state": "active"},
        ],
    )
    item = jira.normalize_issue(raw, SITE_URL + "/")
    assert item == {
        "key": "PROJ-1",
        "title": "Summary PROJ-1",
        "status": "In Review",
        "statusCategory": "in_progress",
        "priority": "High",
        "issueType": "Bug",
        "project": "PROJ",
        "sprint": "Sprint 12",
        "updated": "2026-12-18T05:47:00.000-0500",
        "url": f"{SITE_URL}/browse/PROJ-1",
    }


def test_normalize_issue_reads_connector_custom_fields_shape() -> None:
    raw = _issue("PROJ-2")
    raw["fields"]["customFields"] = {
        "Sprint": {"id": jira.SPRINT_FIELD, "value": [{"name": "S1", "state": "future"}]}
    }
    item = jira.normalize_issue(raw, SITE_URL)
    assert item is not None
    assert item["sprint"] == "S1"
    assert item["statusCategory"] == "todo"


@pytest.mark.parametrize("raw", [{}, {"key": "X-1"}, {"key": "", "fields": {}}])
def test_normalize_issue_rejects_incomplete_rows(raw: dict) -> None:
    assert jira.normalize_issue(raw, SITE_URL) is None


def test_fetch_issues_follows_next_page_token() -> None:
    calls: list[dict] = []
    pages = [
        {"data": {"issues": [_issue("A-1"), _issue("A-2")], "nextPageToken": "p2", "isLast": False}},
        {"issues": [_issue("A-3")], "isLast": True},
    ]

    class Client:
        async def call_tool(self, name: str, arguments: dict) -> FakeResult:
            assert name == "searchJiraIssuesUsingJql"
            calls.append(arguments)
            return FakeResult(pages[len(calls) - 1])

    items = asyncio.run(
        jira.fetch_issues(Client(), cloud_id=CLOUD_ID, site_url=SITE_URL)
    )
    assert [item["key"] for item in items] == ["A-1", "A-2", "A-3"]
    assert "nextPageToken" not in calls[0]
    assert calls[1]["nextPageToken"] == "p2"
    assert calls[0]["jql"] == jira.DEFAULT_JQL
    assert jira.SPRINT_FIELD in calls[0]["fields"]


def test_fetch_issues_stops_at_max_issues() -> None:
    class Client:
        async def call_tool(self, name: str, arguments: dict) -> FakeResult:
            count = arguments["maxResults"]
            return FakeResult(
                {"issues": [_issue(f"B-{i}") for i in range(count)], "nextPageToken": "more"}
            )

    items = asyncio.run(
        jira.fetch_issues(Client(), cloud_id=CLOUD_ID, site_url=SITE_URL, max_issues=3)
    )
    assert len(items) == 3


def test_call_json_raises_on_error_result() -> None:
    class Client:
        async def call_tool(self, name: str, arguments: dict) -> FakeResult:
            return FakeResult({"error": "bad jql"}, is_error=True)

    with pytest.raises(McpToolError, match="bad jql"):
        asyncio.run(call_json(Client(), "searchJiraIssuesUsingJql", {}))


def test_keyring_token_storage_round_trips_and_clears(fake_keyring: dict) -> None:
    store = KeyringTokenStorage("agentos.test")

    async def scenario() -> None:
        assert await store.get_tokens() is None
        await store.set_tokens(_fake_oauth())
        loaded = await store.get_tokens()
        assert loaded is not None and loaded.refresh_token == PLACEHOLDER

    asyncio.run(scenario())
    assert store.has_tokens()
    store.clear()
    assert not store.has_tokens()
    store.clear()  # idempotent


def test_contains_reauth_finds_nested_exception_groups() -> None:
    nested = BaseExceptionGroup(
        "outer", [ExceptionGroup("inner", [atlassian_auth.ReauthRequired("x")])]
    )
    assert atlassian_auth.contains_reauth(nested)
    assert not atlassian_auth.contains_reauth(RuntimeError("other"))


# --- API: connect, sync, reauth, disconnect -------------------------------------------


class FakeAtlassian:
    """Stands in for an MCP session; runs the sign-in handlers like the SDK would."""

    issues: list[dict] = []
    fail_with: BaseException | None = None

    def __init__(self, provider: SimpleNamespace) -> None:
        self.provider = provider

    async def __aenter__(self) -> FakeAtlassian:
        if FakeAtlassian.fail_with is not None:
            raise FakeAtlassian.fail_with
        if not self.provider.token_store.has_tokens():
            await self.provider.redirect_handler(
                "https://auth.example/authorize?client_id=c&state=state-1"
            )
            result = await self.provider.callback_handler()
            assert result.code == "code-1"
            await self.provider.token_store.set_tokens(_fake_oauth())
        return self

    async def __aexit__(self, *exc: object) -> None:
        return None

    async def call_tool(self, name: str, arguments: dict) -> FakeResult:
        if name == "getAccessibleAtlassianResources":
            return FakeResult([{"id": CLOUD_ID, "url": SITE_URL, "name": "example"}])
        if name == "atlassianUserInfo":
            return FakeResult({"email": "you@example.com"})
        if name == "searchJiraIssuesUsingJql":
            assert arguments["cloudId"] == CLOUD_ID
            return FakeResult({"issues": FakeAtlassian.issues, "isLast": True})
        raise AssertionError(f"unexpected tool {name}")


@pytest.fixture()
def client(monkeypatch: pytest.MonkeyPatch, tmp_path):
    monkeypatch.setenv("AGENTOS_SESSION_TOKEN", SESSION)
    monkeypatch.setenv("AGENTOS_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("AGENTOS_PORT", "8741")
    monkeypatch.setenv("AGENTOS_SIMULATE_INTERVAL_SECONDS", "0")
    monkeypatch.setenv("AGENTOS_OUTLOOK_POLL_SECONDS", "0")
    monkeypatch.setenv("AGENTOS_WORK_SYNC_SECONDS", "0")
    monkeypatch.setattr(
        atlassian_auth,
        "build_provider",
        lambda **kwargs: SimpleNamespace(**kwargs),
    )
    monkeypatch.setattr(atlassian_auth, "open_client", FakeAtlassian)
    FakeAtlassian.issues = [_issue("PROJ-10"), _issue("PROJ-11", category_key="indeterminate")]
    FakeAtlassian.fail_with = None
    atlassian_auth._pending.clear()

    from agentos.api.app import app

    with TestClient(app) as test_client:
        yield test_client

    atlassian_auth._pending.clear()


def _auth() -> dict[str, str]:
    return {"Authorization": f"Bearer {SESSION}"}


def _wait_for(predicate, timeout: float = 3.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.02)
    raise AssertionError("condition not met in time")


def _connect(client: TestClient) -> None:
    started = client.post("/v1/accounts/jira/connect", headers=_auth())
    assert started.status_code == 200
    assert started.json()["authorizeUrl"].startswith("https://auth.example/authorize")

    callback = client.get(
        "/oauth/atlassian/callback", params={"code": "code-1", "state": "state-1"}
    )
    assert callback.status_code == 200
    assert "sign-in received" in callback.text

    _wait_for(
        lambda: len(client.get("/v1/work", headers=_auth()).json()["jira"]["items"]) == 2
    )


def test_work_requires_session_token(client: TestClient) -> None:
    assert client.get("/v1/work").status_code == 401


def test_work_is_empty_before_connect(client: TestClient) -> None:
    body = client.get("/v1/work", headers=_auth()).json()
    assert body["jira"]["status"] == "not_connected"
    assert body["jira"]["items"] == []


def test_connect_signs_in_stores_account_and_syncs(
    client: TestClient, fake_keyring: dict
) -> None:
    _connect(client)

    accounts = client.get("/v1/accounts", headers=_auth()).json()["accounts"]
    jira_account = next(a for a in accounts if a["provider"] == "jira")
    assert jira_account["email"] == "you@example.com"
    assert jira_account["status"] == "connected"

    work = client.get("/v1/work", headers=_auth()).json()["jira"]
    assert work["site"] == SITE_URL
    assert [i["key"] for i in work["items"]] == ["PROJ-10", "PROJ-11"]
    assert work["items"][1]["statusCategory"] == "in_progress"
    assert work["syncedAt"] and work["error"] is None

    # OAuth material lives in the keychain, not in SQLite.
    assert (atlassian_auth.KEYCHAIN_SERVICE, "oauth_tokens") in fake_keyring


def test_refresh_replaces_cached_issues(client: TestClient) -> None:
    _connect(client)
    FakeAtlassian.issues = [_issue("PROJ-99")]
    body = client.post("/v1/work/refresh", headers=_auth()).json()
    assert [i["key"] for i in body["jira"]["items"]] == ["PROJ-99"]


def test_sync_failure_keeps_last_list_and_reports_error(client: TestClient) -> None:
    _connect(client)
    FakeAtlassian.fail_with = RuntimeError("network down")
    body = client.post("/v1/work/refresh", headers=_auth()).json()["jira"]
    assert [i["key"] for i in body["items"]] == ["PROJ-10", "PROJ-11"]
    assert "Could not reach Jira" in body["error"]
    assert body["status"] == "connected"


def test_expired_sign_in_marks_account_needs_reauth(client: TestClient) -> None:
    _connect(client)
    FakeAtlassian.fail_with = ExceptionGroup(
        "transport", [atlassian_auth.ReauthRequired("expired")]
    )
    body = client.post("/v1/work/refresh", headers=_auth()).json()["jira"]
    assert body["status"] == "needs_reauth"
    assert "Connect Jira again" in body["error"]


def test_callback_with_unknown_state_is_rejected(client: TestClient) -> None:
    response = client.get(
        "/oauth/atlassian/callback", params={"code": "x", "state": "nope"}
    )
    assert response.status_code == 200
    assert "expired" in response.text


def test_disconnect_clears_account_items_and_keychain(
    client: TestClient, fake_keyring: dict
) -> None:
    _connect(client)
    response = client.delete("/v1/accounts/jira", headers=_auth())
    assert response.json() == {"disconnected": True}

    body = client.get("/v1/work", headers=_auth()).json()["jira"]
    assert body["status"] == "not_connected"
    assert body["items"] == []
    assert not any(service == atlassian_auth.KEYCHAIN_SERVICE for service, _ in fake_keyring)
