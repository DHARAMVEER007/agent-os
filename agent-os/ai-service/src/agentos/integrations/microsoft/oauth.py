"""Microsoft identity OAuth 2.0 (auth code + PKCE) for Outlook."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import secrets
import time
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlencode

import httpx

AUTHORIZE_URL = "https://login.microsoftonline.com/common/oauth2/v2.0/authorize"
TOKEN_URL = "https://login.microsoftonline.com/common/oauth2/v2.0/token"
GRAPH_ME_URL = "https://graph.microsoft.com/v1.0/me"

SCOPES = (
    "openid",
    "profile",
    "email",
    "offline_access",
    "User.Read",
    "Mail.ReadWrite",
)

SESSION_TTL_SECONDS = 600


@dataclass
class PendingAuth:
    state: str
    code_verifier: str
    redirect_uri: str
    created_at: float


_pending: dict[str, PendingAuth] = {}


class OAuthConfigError(RuntimeError):
    """Raised when Microsoft client configuration is missing."""


def microsoft_client_id() -> str:
    client_id = os.environ.get("AGENTOS_MS_CLIENT_ID", "").strip()
    if not client_id:
        raise OAuthConfigError(
            "AGENTOS_MS_CLIENT_ID is not set. Register an Entra app and export "
            "the Application (client) ID. See docs/development/outlook-oauth.md."
        )
    return client_id


def sidecar_port() -> int:
    raw = os.environ.get("AGENTOS_PORT", "8741")
    return int(raw)


def redirect_uri_for_port(port: int | None = None) -> str:
    resolved = port if port is not None else sidecar_port()
    return f"http://127.0.0.1:{resolved}/oauth/microsoft/callback"


def _b64url(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def create_pkce_pair() -> tuple[str, str]:
    verifier = _b64url(secrets.token_bytes(32))
    challenge = _b64url(hashlib.sha256(verifier.encode("ascii")).digest())
    return verifier, challenge


def purge_expired_sessions(now: float | None = None) -> None:
    current = time.time() if now is None else now
    expired = [
        state
        for state, session in _pending.items()
        if current - session.created_at > SESSION_TTL_SECONDS
    ]
    for state in expired:
        _pending.pop(state, None)


def begin_authorization() -> dict[str, str]:
    purge_expired_sessions()
    client_id = microsoft_client_id()
    verifier, challenge = create_pkce_pair()
    state = secrets.token_urlsafe(24)
    redirect_uri = redirect_uri_for_port()
    _pending[state] = PendingAuth(
        state=state,
        code_verifier=verifier,
        redirect_uri=redirect_uri,
        created_at=time.time(),
    )
    query = urlencode(
        {
            "client_id": client_id,
            "response_type": "code",
            "redirect_uri": redirect_uri,
            "response_mode": "query",
            "scope": " ".join(SCOPES),
            "state": state,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
        }
    )
    return {
        "authorizeUrl": f"{AUTHORIZE_URL}?{query}",
        "state": state,
        "redirectUri": redirect_uri,
    }


def pop_pending(state: str) -> PendingAuth | None:
    purge_expired_sessions()
    return _pending.pop(state, None)


async def exchange_code_for_tokens(
    *,
    code: str,
    code_verifier: str,
    redirect_uri: str,
) -> dict[str, Any]:
    client_id = microsoft_client_id()
    data = {
        "client_id": client_id,
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": redirect_uri,
        "code_verifier": code_verifier,
        "scope": " ".join(SCOPES),
    }
    async with httpx.AsyncClient(timeout=30.0) as client:
        response = await client.post(TOKEN_URL, data=data)
        response.raise_for_status()
        return response.json()


async def refresh_access_token(refresh_token: str) -> dict[str, Any]:
    """Exchange a refresh token for a new access (and possibly refresh) token."""
    client_id = microsoft_client_id()
    data = {
        "client_id": client_id,
        "grant_type": "refresh_token",
        "refresh_token": refresh_token,
        "scope": " ".join(SCOPES),
    }
    async with httpx.AsyncClient(timeout=30.0) as client:
        response = await client.post(TOKEN_URL, data=data)
        response.raise_for_status()
        return response.json()


async def fetch_profile_email(access_token: str) -> str:
    async with httpx.AsyncClient(timeout=30.0) as client:
        response = await client.get(
            GRAPH_ME_URL,
            headers={"Authorization": f"Bearer {access_token}"},
        )
        response.raise_for_status()
        payload = response.json()
    email = payload.get("mail") or payload.get("userPrincipalName")
    if not email:
        raise RuntimeError("Microsoft Graph profile did not include an email")
    return str(email)


def _claims_from_jwt(token: str | None) -> dict[str, Any]:
    if not token:
        return {}
    try:
        parts = token.split(".")
        if len(parts) < 2:
            return {}
        payload = parts[1]
        padding = "=" * (-len(payload) % 4)
        claims = json.loads(base64.urlsafe_b64decode(payload + padding))
        return claims if isinstance(claims, dict) else {}
    except (ValueError, json.JSONDecodeError):
        return {}


def email_from_claims(claims: dict[str, Any]) -> str | None:
    for key in ("email", "preferred_username", "upn", "unique_name"):
        value = claims.get(key)
        if isinstance(value, str) and value.strip() and "@" in value:
            return value.strip()
    return None


def email_from_id_token(id_token: str | None) -> str | None:
    """Read email/UPN from an ID token payload (no signature verify; TLS-sourced)."""
    return email_from_claims(_claims_from_jwt(id_token))


async def resolve_account_email(tokens: dict[str, Any]) -> str:
    """Resolve mailbox identity without requiring Graph User.Read.

    Some tenants grant Mail.Read but leave User.Read ungated/ungranted,
    which makes GET /me return 403. Prefer ID/access-token claims first.
    """
    id_token = tokens.get("id_token") if isinstance(tokens.get("id_token"), str) else None
    access_token = (
        tokens.get("access_token") if isinstance(tokens.get("access_token"), str) else None
    )

    for claims in (_claims_from_jwt(id_token), _claims_from_jwt(access_token)):
        email = email_from_claims(claims)
        if email:
            return email

    if access_token:
        try:
            return await fetch_profile_email(access_token)
        except httpx.HTTPError:
            # Common when Mail.Read is granted but User.Read is not.
            pass

        try:
            async with httpx.AsyncClient(timeout=30.0) as client:
                response = await client.get(
                    "https://graph.microsoft.com/oidc/userinfo",
                    headers={"Authorization": f"Bearer {access_token}"},
                )
                if response.is_success:
                    payload = response.json()
                    email = (
                        payload.get("email")
                        or payload.get("preferred_username")
                        or payload.get("upn")
                    )
                    if isinstance(email, str) and email.strip():
                        return email.strip()
        except httpx.HTTPError:
            pass

    raise RuntimeError(
        "Could not determine your Microsoft account email from the sign-in "
        "response. Ensure openid/profile/email are requested, then Connect again."
    )
