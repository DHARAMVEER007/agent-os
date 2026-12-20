import asyncio
import logging
import sqlite3
from typing import Any

import httpx

from agentos.integrations.microsoft import oauth
from agentos.integrations.microsoft import secrets as outlook_secrets
from agentos.persistence import accounts as accounts_repo

logger = logging.getLogger(__name__)

GRAPH_INBOX_MESSAGES_URL = (
    "https://graph.microsoft.com/v1.0/me/mailFolders/inbox/messages"
)
GRAPH_MESSAGES_URL = "https://graph.microsoft.com/v1.0/me/messages"


async def list_recent_inbox_messages(
    access_token: str,
    *,
    top: int = 25,
) -> list[dict[str, Any]]:
    """Return recent inbox messages (newest first), normalized for filtering and notifications."""
    params = {
        "$top": str(top),
        "$orderby": "receivedDateTime desc",
        "$select": (
            "id,subject,from,bodyPreview,receivedDateTime,isRead,"
            "importance,inferenceClassification,toRecipients,ccRecipients,"
            "internetMessageHeaders,isDraft"
        ),
    }
    async with httpx.AsyncClient(timeout=30.0) as client:
        response = await client.get(
            GRAPH_INBOX_MESSAGES_URL,
            headers={"Authorization": f"Bearer {access_token}"},
            params=params,
        )
        response.raise_for_status()
        payload = response.json()

    messages: list[dict[str, Any]] = []
    for item in payload.get("value") or []:
        if not isinstance(item, dict):
            continue
        message_id = item.get("id")
        if not isinstance(message_id, str) or not message_id:
            continue
        from_block = item.get("from") or {}
        email_address = {}
        if isinstance(from_block, dict):
            email_address = from_block.get("emailAddress") or {}
        sender_name = ""
        sender_address = ""
        if isinstance(email_address, dict):
            sender_name = str(email_address.get("name") or "").strip()
            sender_address = str(email_address.get("address") or "").strip()
        subject = str(item.get("subject") or "(no subject)").strip()
        preview = str(item.get("bodyPreview") or "").strip()

        to_recipients: list[str] = []
        for recipient in item.get("toRecipients") or []:
            if isinstance(recipient, dict):
                addr = recipient.get("emailAddress", {}).get("address")
                if isinstance(addr, str) and addr.strip():
                    to_recipients.append(addr.strip().lower())

        cc_recipients: list[str] = []
        for recipient in item.get("ccRecipients") or []:
            if isinstance(recipient, dict):
                addr = recipient.get("emailAddress", {}).get("address")
                if isinstance(addr, str) and addr.strip():
                    cc_recipients.append(addr.strip().lower())

        headers: dict[str, str] = {}
        for header in item.get("internetMessageHeaders") or []:
            if isinstance(header, dict):
                h_name = header.get("name")
                h_value = header.get("value")
                if isinstance(h_name, str) and isinstance(h_value, str):
                    headers[h_name.strip().lower()] = h_value.strip()

        has_unsubscribe = (
            "list-unsubscribe" in headers
            or "list-unsubscribe-post" in headers
            or "list-id" in headers
        )
        is_auto_submitted = (
            headers.get("auto-submitted", "").lower() in {"auto-generated", "auto-replied"}
            or headers.get("precedence", "").lower() in {"bulk", "list"}
        )

        messages.append(
            {
                "id": message_id,
                "subject": subject,
                "preview": preview,
                "senderName": sender_name,
                "senderAddress": sender_address,
                "receivedDateTime": item.get("receivedDateTime"),
                "isRead": bool(item.get("isRead")),
                "isDraft": bool(item.get("isDraft")),
                "importance": str(item.get("importance") or "normal").lower(),
                "inferenceClassification": str(
                    item.get("inferenceClassification") or "focused"
                ).lower(),
                "toRecipients": to_recipients,
                "ccRecipients": cc_recipients,
                "hasUnsubscribe": has_unsubscribe,
                "isAutoSubmitted": is_auto_submitted,
            }
        )
    return messages


async def mark_graph_message_read(access_token: str, message_id: str) -> bool:
    """Patch Graph message isRead to True."""
    url = f"{GRAPH_MESSAGES_URL}/{message_id}"
    async with httpx.AsyncClient(timeout=15.0) as client:
        try:
            response = await client.patch(
                url,
                headers={
                    "Authorization": f"Bearer {access_token}",
                    "Content-Type": "application/json",
                },
                json={"isRead": True},
            )
            return response.status_code in {200, 204}
        except httpx.HTTPError as error:
            logger.warning("graph patch isRead failed for %s: %s", message_id, error)
            return False


async def sync_outlook_message_read(
    connection: sqlite3.Connection,
    provider_message_id: str,
) -> bool:
    """Sync read status of an Outlook message back to Microsoft Graph."""
    if not provider_message_id.startswith("outlook:"):
        return False

    graph_id = provider_message_id.removeprefix("outlook:").strip()
    if not graph_id:
        return False

    account = accounts_repo.get_account(connection, "outlook")
    if account is None or account.get("status") != "connected":
        return False

    refresh_token = outlook_secrets.load_outlook_refresh_token()
    if not refresh_token:
        logger.warning("cannot sync read to outlook: refresh token missing")
        return False

    try:
        tokens = await oauth.refresh_access_token(refresh_token)
        new_refresh = tokens.get("refresh_token")
        if isinstance(new_refresh, str) and new_refresh:
            outlook_secrets.store_outlook_refresh_token(new_refresh)

        access_token = tokens.get("access_token")
        if not isinstance(access_token, str) or not access_token:
            return False

        success = await mark_graph_message_read(access_token, graph_id)
        if success:
            logger.info("marked message read in outlook: %s", graph_id)
        else:
            logger.warning("failed to mark message read in outlook: %s", graph_id)
        return success
    except Exception as error:  # noqa: BLE001
        logger.warning("sync read to outlook failed for %s: %s", graph_id, error)
        return False


async def sync_multiple_outlook_messages_read(
    connection: sqlite3.Connection,
    provider_message_ids: list[str],
) -> int:
    """Sync read status for multiple Outlook messages back to Microsoft Graph."""
    outlook_ids = [
        pid.removeprefix("outlook:").strip()
        for pid in provider_message_ids
        if pid.startswith("outlook:") and pid.removeprefix("outlook:").strip()
    ]
    if not outlook_ids:
        return 0

    account = accounts_repo.get_account(connection, "outlook")
    if account is None or account.get("status") != "connected":
        return 0

    refresh_token = outlook_secrets.load_outlook_refresh_token()
    if not refresh_token:
        return 0

    try:
        tokens = await oauth.refresh_access_token(refresh_token)
        new_refresh = tokens.get("refresh_token")
        if isinstance(new_refresh, str) and new_refresh:
            outlook_secrets.store_outlook_refresh_token(new_refresh)

        access_token = tokens.get("access_token")
        if not isinstance(access_token, str) or not access_token:
            return 0

        tasks = [
            mark_graph_message_read(access_token, graph_id)
            for graph_id in outlook_ids
        ]
        results = await asyncio.gather(*tasks, return_exceptions=True)
        return sum(1 for res in results if res is True)
    except Exception as error:  # noqa: BLE001
        logger.warning("sync multiple read to outlook failed: %s", error)
        return 0
