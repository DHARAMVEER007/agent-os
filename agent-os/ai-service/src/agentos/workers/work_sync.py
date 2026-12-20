"""Keep the Ask tab's work items fresh: Jira now, GitHub in Phase 2."""

from __future__ import annotations

import asyncio
import logging
import os
from typing import TYPE_CHECKING, Any

from agentos.integrations.atlassian import auth as atlassian_auth
from agentos.integrations.atlassian import jira
from agentos.persistence import accounts as accounts_repo
from agentos.persistence import settings as settings_repo
from agentos.persistence import work_items as work_repo

if TYPE_CHECKING:
    from fastapi import FastAPI

logger = logging.getLogger(__name__)

JIRA_SOURCE = "jira"
JIRA_SITE_KEY = "work.jira.site"
JIRA_JQL_KEY = "work.jira.jql"


def work_sync_interval_seconds() -> float:
    raw = os.environ.get("AGENTOS_WORK_SYNC_SECONDS", "300")
    try:
        return max(0.0, float(raw))
    except ValueError:
        return 300.0


def jira_site(connection) -> dict[str, Any] | None:
    site = settings_repo.get_setting_json(connection, JIRA_SITE_KEY)
    if isinstance(site, dict) and site.get("cloudId"):
        return site
    return None


def save_jira_site(connection, connection_info: atlassian_auth.AtlassianConnection) -> None:
    settings_repo.set_setting_json(
        connection,
        JIRA_SITE_KEY,
        {
            "cloudId": connection_info.cloud_id,
            "url": connection_info.site_url,
            "name": connection_info.site_name,
        },
    )


def jira_jql(connection) -> str:
    value = settings_repo.get_setting_json(connection, JIRA_JQL_KEY)
    if isinstance(value, str) and value.strip():
        return value.strip()
    return jira.DEFAULT_JQL


def _lock(app: FastAPI) -> asyncio.Lock:
    lock = getattr(app.state, "work_lock", None)
    if lock is None:
        lock = asyncio.Lock()
        app.state.work_lock = lock
    return lock


async def sync_jira_once(app: FastAPI) -> bool:
    """Refresh cached Jira issues. Returns True when the cache was replaced."""
    connection = app.state.db
    async with _lock(app):
        account = accounts_repo.get_account(connection, "jira")
        if account is None or account.get("status") != "connected":
            return False

        site = jira_site(connection)
        if site is None:
            work_repo.record_sync(
                connection,
                JIRA_SOURCE,
                error="Jira site unknown. Connect Jira again.",
                succeeded=False,
            )
            await _publish(app)
            return False

        try:
            async with atlassian_auth.open_client(
                atlassian_auth.background_provider()
            ) as client:
                items = await jira.fetch_issues(
                    client,
                    cloud_id=str(site["cloudId"]),
                    site_url=str(site.get("url") or ""),
                    jql=jira_jql(connection),
                )
        except asyncio.CancelledError:
            raise
        except BaseException as error:  # noqa: BLE001 - keep the worker alive
            if atlassian_auth.contains_reauth(error):
                logger.warning("jira sync needs re-authentication")
                accounts_repo.upsert_account(
                    connection,
                    provider="jira",
                    email=str(account.get("email") or "unknown"),
                    status="needs_reauth",
                )
                work_repo.record_sync(
                    connection,
                    JIRA_SOURCE,
                    error="Atlassian sign-in expired. Connect Jira again.",
                    succeeded=False,
                )
                await app.state.events.broadcast(
                    {
                        "type": "account.disconnected",
                        "provider": "jira",
                        "reason": "token_refresh_failed",
                    }
                )
            else:
                logger.warning("jira sync failed: %r", error)
                work_repo.record_sync(
                    connection,
                    JIRA_SOURCE,
                    error="Could not reach Jira. Showing the last synced list.",
                    succeeded=False,
                )
            await _publish(app)
            return False

        work_repo.replace_items(connection, JIRA_SOURCE, items)
        work_repo.record_sync(connection, JIRA_SOURCE, error=None, succeeded=True)
        logger.info("jira sync stored %s issue(s)", len(items))
        await _publish(app)
        return True


async def _publish(app: FastAPI) -> None:
    await app.state.events.broadcast({"type": "work.updated", "source": JIRA_SOURCE})


def schedule_jira_sync(app: FastAPI) -> asyncio.Task[bool]:
    """Run a sync soon without blocking the caller (e.g. right after connect)."""
    task = asyncio.create_task(sync_jira_once(app))
    tasks: set[asyncio.Task[Any]] = getattr(app.state, "work_tasks", set())
    app.state.work_tasks = tasks
    tasks.add(task)
    task.add_done_callback(tasks.discard)
    return task


async def run_work_sync(app: FastAPI) -> None:
    interval = work_sync_interval_seconds()
    if interval <= 0:
        logger.info("work sync disabled")
        return

    logger.info("work sync every %.1fs", interval)
    await asyncio.sleep(min(5.0, interval))
    while True:
        try:
            await sync_jira_once(app)
        except Exception:  # noqa: BLE001 - keep the loop alive
            logger.exception("work sync iteration failed")
        await asyncio.sleep(interval)
