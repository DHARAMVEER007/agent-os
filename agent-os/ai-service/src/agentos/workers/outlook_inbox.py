"""Poll Microsoft Graph inbox and create Email notifications."""

from __future__ import annotations

import asyncio
import logging
import os
from typing import TYPE_CHECKING

import httpx

from agentos.integrations.microsoft import mail as graph_mail
from agentos.integrations.microsoft import oauth
from agentos.integrations.microsoft import secrets as outlook_secrets
from agentos.integrations.microsoft.filter import evaluate_email
from agentos.integrations.microsoft.oauth import OAuthConfigError
from agentos.persistence import accounts as accounts_repo
from agentos.persistence import notifications as notifications_repo
from agentos.persistence import settings as settings_repo

if TYPE_CHECKING:
    from fastapi import FastAPI

logger = logging.getLogger(__name__)


def outlook_poll_interval_seconds() -> float:
    raw = os.environ.get("AGENTOS_OUTLOOK_POLL_SECONDS", "60")
    try:
        return max(0.0, float(raw))
    except ValueError:
        return 60.0


def _format_detail(message: dict) -> str:
    sender = message.get("senderName") or message.get("senderAddress") or "Unknown sender"
    preview = str(message.get("preview") or "").strip()
    if preview:
        return f"{sender} — {preview}"
    address = message.get("senderAddress")
    if address and address != sender:
        return f"{sender} <{address}>"
    return str(sender)


async def poll_outlook_inbox_once(app: FastAPI) -> int:
    """Fetch recent inbox mail and insert unseen notifications. Returns insert count."""
    connection = app.state.db
    account = accounts_repo.get_account(connection, "outlook")
    if account is None or account.get("status") != "connected":
        return 0

    refresh_token = outlook_secrets.load_outlook_refresh_token()
    if not refresh_token:
        logger.warning("outlook connected in SQLite but refresh token missing")
        return 0

    try:
        tokens = await oauth.refresh_access_token(refresh_token)
    except OAuthConfigError as error:
        logger.warning("outlook poll skipped: %s", error)
        return 0
    except httpx.HTTPStatusError as error:
        status = error.response.status_code
        logger.warning("outlook token refresh failed (%s): %s", status, error)
        if status in {400, 401}:
            accounts_repo.upsert_account(
                connection,
                provider="outlook",
                email=str(account.get("email") or "unknown"),
                status="needs_reauth",
            )
            await app.state.events.broadcast(
                {
                    "type": "account.disconnected",
                    "provider": "outlook",
                    "reason": "token_refresh_failed",
                }
            )
        return 0

    new_refresh = tokens.get("refresh_token")
    if isinstance(new_refresh, str) and new_refresh:
        outlook_secrets.store_outlook_refresh_token(new_refresh)

    access_token = tokens.get("access_token")
    if not isinstance(access_token, str) or not access_token:
        logger.warning("outlook refresh response missing access_token")
        return 0

    try:
        messages = await graph_mail.list_recent_inbox_messages(access_token, top=25)
    except httpx.HTTPError as error:
        logger.warning("outlook inbox fetch failed: %s", error)
        return 0

    created_count = 0
    updated_existing = False
    filter_settings = settings_repo.get_email_filter_settings(connection)
    user_email = str(account.get("email") or "").strip() or None

    for message in reversed(messages):
        provider_id = f"outlook:{message['id']}"
        received_at = message.get("receivedDateTime")

        eval_result = evaluate_email(message, filter_settings, user_email=user_email)
        if not eval_result.accepted:
            logger.debug(
                "outlook message skipped (%s): %s — %s",
                eval_result.reason,
                message.get("senderAddress"),
                message.get("subject"),
            )
            continue

        severity = "warning" if eval_result.priority == "high" else "normal"
        created = notifications_repo.insert_email_notification(
            connection,
            provider_message_id=provider_id,
            title=str(message["subject"]),
            detail=_format_detail(message),
            severity=severity,
            is_read=bool(message.get("isRead")),
            received_at=received_at,
        )
        if created is None:
            if notifications_repo.update_email_notification_time(
                connection,
                provider_message_id=provider_id,
                received_at=received_at,
            ):
                updated_existing = True
            continue
        created_count += 1
        await app.state.events.broadcast(
            {
                "type": "notification.created",
                "notificationId": created["id"],
                "title": created["title"],
            }
        )

    if created_count:
        unread = notifications_repo.count_unread(connection)
        await app.state.events.broadcast(
            {
                "type": "unread_count.changed",
                "unreadCount": unread,
            }
        )
        logger.info("outlook poll inserted %s notification(s)", created_count)
    elif updated_existing:
        await app.state.events.broadcast(
            {
                "type": "notification.updated",
                "scope": "outlook-times",
            }
        )

    return created_count


async def run_outlook_inbox_poller(app: FastAPI) -> None:
    interval = outlook_poll_interval_seconds()
    if interval <= 0:
        logger.info("outlook inbox poller disabled")
        return

    logger.info("outlook inbox poller every %.1fs", interval)
    # Short initial delay so startup/health settles, then poll promptly.
    await asyncio.sleep(min(5.0, interval))
    while True:
        try:
            await poll_outlook_inbox_once(app)
        except Exception:  # noqa: BLE001 - keep poller alive
            logger.exception("outlook inbox poller iteration failed")
        await asyncio.sleep(interval)
