"""Account connection HTTP routes (Outlook OAuth)."""

from __future__ import annotations

import html
from typing import Any

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import HTMLResponse

from agentos.api.auth import require_session_token
from agentos.integrations.atlassian import auth as atlassian_auth
from agentos.integrations.microsoft import oauth
from agentos.integrations.microsoft.oauth import OAuthConfigError
from agentos.integrations.microsoft import secrets as outlook_secrets
from agentos.persistence import accounts as accounts_repo
from agentos.persistence import work_items as work_repo
from agentos.workers import work_sync

router = APIRouter()

accounts_api = APIRouter(
    prefix="/v1/accounts",
    dependencies=[Depends(require_session_token)],
)


@accounts_api.get("")
def list_accounts(request: Request) -> dict[str, Any]:
    return {"accounts": accounts_repo.list_accounts(request.app.state.db)}


@accounts_api.post("/outlook/connect")
def start_outlook_connect() -> dict[str, Any]:
    try:
        started = oauth.begin_authorization()
    except OAuthConfigError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(error),
        ) from error
    return {
        "authorizeUrl": started["authorizeUrl"],
        "state": started["state"],
        "redirectUri": started["redirectUri"],
    }


@accounts_api.delete("/outlook")
async def disconnect_outlook(request: Request) -> dict[str, Any]:
    deleted = accounts_repo.delete_account(request.app.state.db, "outlook")
    outlook_secrets.clear_outlook_refresh_token()
    await request.app.state.events.broadcast(
        {
            "type": "account.disconnected",
            "provider": "outlook",
        }
    )
    return {"disconnected": deleted}


@accounts_api.post("/jira/connect")
async def start_jira_connect(request: Request) -> dict[str, Any]:
    app = request.app

    async def on_connected(info: atlassian_auth.AtlassianConnection) -> None:
        connection = app.state.db
        work_sync.save_jira_site(connection, info)
        account = accounts_repo.upsert_account(
            connection,
            provider="jira",
            email=info.email,
            status="connected",
        )
        await app.state.events.broadcast(
            {
                "type": "account.connected",
                "provider": "jira",
                "email": account["email"],
            }
        )
        work_sync.schedule_jira_sync(app)

    async def on_failed(message: str) -> None:
        await app.state.events.broadcast(
            {"type": "account.error", "provider": "jira", "message": message}
        )

    try:
        authorize_url = await atlassian_auth.start_connect(on_connected, on_failed)
    except Exception as error:  # noqa: BLE001 - surface a clear message to Settings
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(error) or "Could not start Atlassian sign-in.",
        ) from error
    return {"authorizeUrl": authorize_url}


@accounts_api.delete("/jira")
async def disconnect_jira(request: Request) -> dict[str, Any]:
    connection = request.app.state.db
    atlassian_auth.disconnect()
    deleted = accounts_repo.delete_account(connection, "jira")
    work_repo.clear_source(connection, work_sync.JIRA_SOURCE)
    await request.app.state.events.broadcast(
        {"type": "account.disconnected", "provider": "jira"}
    )
    await request.app.state.events.broadcast(
        {"type": "work.updated", "source": work_sync.JIRA_SOURCE}
    )
    return {"disconnected": deleted}


@router.get(atlassian_auth.CALLBACK_PATH)
async def atlassian_oauth_callback(
    code: str | None = None,
    state: str | None = None,
    iss: str | None = None,
    error: str | None = None,
    error_description: str | None = None,
) -> HTMLResponse:
    accepted = atlassian_auth.complete_sign_in(
        state=state,
        code=code,
        iss=iss,
        error=error_description or error,
    )
    if not accepted:
        return _html_page(
            title="Jira connection failed",
            body="This sign-in link has expired. Try Connect again from Settings.",
            ok=False,
        )
    if error or not code:
        return _html_page(
            title="Jira connection failed",
            body=error_description or error or "Missing authorization code.",
            ok=False,
        )
    return _html_page(
        title="Jira sign-in received",
        body="You can close this tab and return to Rajveer.",
        ok=True,
    )


@router.get("/oauth/microsoft/callback")
async def microsoft_oauth_callback(
    request: Request,
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
    error_description: str | None = None,
) -> HTMLResponse:
    if error:
        return _html_page(
            title="Outlook connection failed",
            body=error_description or error,
            ok=False,
        )

    if not code or not state:
        return _html_page(
            title="Outlook connection failed",
            body="Missing authorization code or state.",
            ok=False,
        )

    pending = oauth.pop_pending(state)
    if pending is None:
        return _html_page(
            title="Outlook connection failed",
            body="Invalid or expired OAuth state. Try Connect again from Settings.",
            ok=False,
        )

    try:
        tokens = await oauth.exchange_code_for_tokens(
            code=code,
            code_verifier=pending.code_verifier,
            redirect_uri=pending.redirect_uri,
        )
        access_token = tokens.get("access_token")
        refresh_token = tokens.get("refresh_token")
        if not access_token or not refresh_token:
            raise RuntimeError("Token response missing access_token or refresh_token")

        email = await oauth.resolve_account_email(tokens)
        outlook_secrets.store_outlook_refresh_token(str(refresh_token))
        account = accounts_repo.upsert_account(
            request.app.state.db,
            provider="outlook",
            email=email,
            status="connected",
        )
        await request.app.state.events.broadcast(
            {
                "type": "account.connected",
                "provider": "outlook",
                "email": account["email"],
            }
        )
    except httpx.HTTPError as error:
        return _html_page(
            title="Outlook connection failed",
            body=f"Microsoft Graph or token request failed: {error}",
            ok=False,
        )
    except Exception as error:  # noqa: BLE001 - show user-facing failure page
        return _html_page(
            title="Outlook connection failed",
            body=str(error),
            ok=False,
        )

    return _html_page(
        title="Outlook connected",
        body="You can close this tab and return to Rajveer.",
        ok=True,
    )


def _html_page(*, title: str, body: str, ok: bool) -> HTMLResponse:
    tone = "#176044" if ok else "#8a1f1f"
    safe_title = html.escape(title)
    safe_body = html.escape(body)
    content = f"""<!doctype html>
<html lang="en">
  <head>
    <meta charset="utf-8" />
    <title>{safe_title}</title>
    <style>
      body {{
        font-family: ui-sans-serif, system-ui, sans-serif;
        margin: 0;
        min-height: 100vh;
        display: grid;
        place-items: center;
        background: #f3f7f5;
        color: #1c2b26;
      }}
      main {{
        max-width: 28rem;
        padding: 1.5rem;
        border-radius: 1rem;
        background: white;
        border: 1px solid #d7e4df;
        box-shadow: 0 12px 40px rgb(18 44 35 / 10%);
      }}
      h1 {{ margin: 0 0 0.5rem; font-size: 1.25rem; color: {tone}; }}
      p {{ margin: 0; line-height: 1.45; color: #4b5a55; }}
    </style>
  </head>
  <body>
    <main>
      <h1>{safe_title}</h1>
      <p>{safe_body}</p>
    </main>
  </body>
</html>
"""
    return HTMLResponse(content=content)


router.include_router(accounts_api)
