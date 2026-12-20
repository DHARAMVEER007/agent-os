"""OAuth and connections for the Atlassian Rovo MCP server.

The server supports dynamic client registration, so AgentOS needs no app
registration and no Jira API token. Sign-in runs in the user's browser and
redirects to the sidecar's loopback port. Tokens and the registered client are
kept in the OS keychain by ``KeyringTokenStorage``.

Two kinds of provider are built here:

- ``start_connect`` builds an interactive one for Settings → Connect. It hands
  the authorize URL back to the desktop and waits for ``/oauth/atlassian/callback``.
- ``background_provider`` is for the sync worker. It refreshes tokens silently
  and raises ``ReauthRequired`` instead of ever opening a browser.
"""

from __future__ import annotations

import asyncio
import logging
import os
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import parse_qs, urlparse

from mcp import Client
from mcp.client.auth import OAuthClientProvider
from mcp.shared.auth import AuthorizationCodeResult, OAuthClientMetadata

from agentos.integrations.mcp.client import call_json
from agentos.integrations.mcp.token_store import KeyringTokenStorage

logger = logging.getLogger(__name__)

ATLASSIAN_MCP_URL = "https://mcp.atlassian.com/v1/mcp"
KEYCHAIN_SERVICE = "agentos.atlassian"
CALLBACK_PATH = "/oauth/atlassian/callback"
AUTHORIZE_URL_TIMEOUT_SECONDS = 30.0
SIGN_IN_TIMEOUT_SECONDS = 600.0


class ReauthRequired(RuntimeError):
    """Stored Atlassian tokens are missing or can no longer be refreshed."""


@dataclass(frozen=True)
class AtlassianConnection:
    cloud_id: str
    site_url: str
    site_name: str
    email: str


@dataclass
class _PendingSignIn:
    authorize_url: asyncio.Future[str]
    code: asyncio.Future[AuthorizationCodeResult]
    state: str | None = None
    task: asyncio.Task[None] | None = field(default=None, repr=False)


_pending: dict[str, _PendingSignIn] = {}
_tasks: set[asyncio.Task[Any]] = set()


def storage() -> KeyringTokenStorage:
    return KeyringTokenStorage(KEYCHAIN_SERVICE)


def redirect_uri() -> str:
    port = os.environ.get("AGENTOS_PORT", "8741")
    return f"http://127.0.0.1:{port}{CALLBACK_PATH}"


def _client_metadata() -> OAuthClientMetadata:
    return OAuthClientMetadata(
        client_name="AgentOS",
        redirect_uris=[redirect_uri()],
        grant_types=["authorization_code", "refresh_token"],
        response_types=["code"],
        token_endpoint_auth_method="none",
    )


def build_provider(
    *,
    token_store: KeyringTokenStorage,
    redirect_handler: Callable[[str], Awaitable[None]],
    callback_handler: Callable[[], Awaitable[AuthorizationCodeResult]],
) -> OAuthClientProvider:
    """Seam for tests: every Atlassian OAuth provider is built here."""
    return OAuthClientProvider(
        server_url=ATLASSIAN_MCP_URL,
        client_metadata=_client_metadata(),
        storage=token_store,
        redirect_handler=redirect_handler,
        callback_handler=callback_handler,
    )


def open_client(provider: OAuthClientProvider) -> Client:
    """Seam for tests: every Atlassian MCP session is opened here."""
    return Client(ATLASSIAN_MCP_URL, auth=provider)


def background_provider() -> OAuthClientProvider:
    async def refuse_redirect(_url: str) -> None:
        raise ReauthRequired("Atlassian sign-in expired. Connect Jira again.")

    async def refuse_callback() -> AuthorizationCodeResult:
        raise ReauthRequired("Atlassian sign-in expired. Connect Jira again.")

    return build_provider(
        token_store=storage(),
        redirect_handler=refuse_redirect,
        callback_handler=refuse_callback,
    )


def contains_reauth(error: BaseException) -> bool:
    """True if ``ReauthRequired`` is anywhere in an exception group or chain."""
    seen: set[int] = set()
    stack: list[BaseException] = [error]
    while stack:
        current = stack.pop()
        if id(current) in seen:
            continue
        seen.add(id(current))
        if isinstance(current, ReauthRequired):
            return True
        if isinstance(current, BaseExceptionGroup):
            stack.extend(current.exceptions)
        for linked in (current.__cause__, current.__context__):
            if linked is not None:
                stack.append(linked)
    return False


def _first_text(value: Any, *keys: str) -> str:
    if not isinstance(value, dict):
        return ""
    for key in keys:
        item = value.get(key)
        if isinstance(item, str) and item.strip():
            return item.strip()
    return ""


async def describe_connection(client: Any) -> AtlassianConnection:
    """Resolve the Jira site (cloudId) and the signed-in user's email."""
    resources = await call_json(client, "getAccessibleAtlassianResources", {})
    if isinstance(resources, dict):
        resources = resources.get("resources") or resources.get("data") or []
    if not isinstance(resources, list) or not resources:
        raise RuntimeError("This Atlassian account has no accessible Jira sites.")
    site = resources[0]
    cloud_id = _first_text(site, "id", "cloudId")
    if not cloud_id:
        raise RuntimeError("Atlassian did not return a site id.")

    email = ""
    try:
        user = await call_json(client, "atlassianUserInfo", {})
        if isinstance(user, dict) and isinstance(user.get("data"), dict):
            user = user["data"]
        email = _first_text(user, "email", "emailAddress", "name", "displayName")
    except Exception as error:  # noqa: BLE001 - email is display-only
        logger.warning("atlassianUserInfo failed: %s", error)

    return AtlassianConnection(
        cloud_id=cloud_id,
        site_url=_first_text(site, "url").rstrip("/"),
        site_name=_first_text(site, "name") or "Jira",
        email=email or "Atlassian account",
    )


async def start_connect(
    on_connected: Callable[[AtlassianConnection], Awaitable[None]],
    on_failed: Callable[[str], Awaitable[None]],
) -> str:
    """Begin browser sign-in and return the authorize URL for the desktop to open.

    Sign-in finishes in the background: ``on_connected`` runs once tokens are
    stored and the site is resolved, ``on_failed`` with a user-facing message
    otherwise.
    """
    loop = asyncio.get_running_loop()
    pending = _PendingSignIn(
        authorize_url=loop.create_future(),
        code=loop.create_future(),
    )

    # A fresh sign-in registers a fresh client so its redirect URI matches this
    # launch's sidecar port; the old tokens are replaced on success.
    token_store = storage()
    token_store.clear()

    async def redirect_handler(url: str) -> None:
        state = parse_qs(urlparse(url).query).get("state", [None])[0]
        pending.state = state
        if state:
            _pending[state] = pending
        if not pending.authorize_url.done():
            pending.authorize_url.set_result(url)

    async def callback_handler() -> AuthorizationCodeResult:
        return await asyncio.wait_for(pending.code, SIGN_IN_TIMEOUT_SECONDS)

    provider = build_provider(
        token_store=token_store,
        redirect_handler=redirect_handler,
        callback_handler=callback_handler,
    )

    async def run() -> None:
        try:
            async with open_client(provider) as client:
                connection = await describe_connection(client)
            await on_connected(connection)
        except asyncio.CancelledError:
            raise
        except BaseException as error:  # noqa: BLE001 - report every failure to the UI
            logger.warning("Atlassian sign-in failed: %r", error)
            if isinstance(error, TimeoutError) or any(
                isinstance(e, TimeoutError) for e in _flatten(error)
            ):
                message = "Atlassian sign-in timed out. Try Connect again."
            else:
                message = f"Atlassian sign-in failed: {_short_error(error)}"
            if not pending.authorize_url.done():
                pending.authorize_url.set_exception(RuntimeError(message))
            await on_failed(message)
        finally:
            if pending.state:
                _pending.pop(pending.state, None)

    pending.task = asyncio.create_task(run())
    _tasks.add(pending.task)
    pending.task.add_done_callback(_tasks.discard)

    return await asyncio.wait_for(
        asyncio.shield(pending.authorize_url), AUTHORIZE_URL_TIMEOUT_SECONDS
    )


def complete_sign_in(
    *,
    state: str | None,
    code: str | None,
    iss: str | None,
    error: str | None,
) -> bool:
    """Hand the browser callback to the waiting sign-in. False if none matches."""
    if not state:
        return False
    pending = _pending.get(state)
    if pending is None or pending.code.done():
        return False
    if error or not code:
        pending.code.set_exception(RuntimeError(error or "No authorization code"))
        return True
    pending.code.set_result(AuthorizationCodeResult(code=code, state=state, iss=iss))
    return True


def disconnect() -> None:
    for pending in list(_pending.values()):
        if pending.task is not None:
            pending.task.cancel()
    _pending.clear()
    storage().clear()


def _flatten(error: BaseException) -> list[BaseException]:
    if isinstance(error, BaseExceptionGroup):
        flat: list[BaseException] = []
        for inner in error.exceptions:
            flat.extend(_flatten(inner))
        return flat
    return [error]


def _short_error(error: BaseException) -> str:
    leaves = _flatten(error)
    leaf = leaves[0] if leaves else error
    text = str(leaf) or type(leaf).__name__
    return text[:300]
