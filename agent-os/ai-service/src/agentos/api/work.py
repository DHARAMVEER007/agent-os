"""Work items for the Ask tab (Jira today, GitHub in Phase 2)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Request

from agentos.api.auth import require_session_token
from agentos.persistence import accounts as accounts_repo
from agentos.persistence import work_items as work_repo
from agentos.workers import work_sync

router = APIRouter(
    prefix="/v1/work",
    dependencies=[Depends(require_session_token)],
)


def work_payload(connection) -> dict[str, Any]:
    account = accounts_repo.get_account(connection, "jira")
    site = work_sync.jira_site(connection)
    sync = work_repo.get_sync_state(connection, work_sync.JIRA_SOURCE)
    return {
        "jira": {
            "status": account["status"] if account else "not_connected",
            "account": account["email"] if account else None,
            "site": site.get("url") if site else None,
            "items": work_repo.list_items(connection, work_sync.JIRA_SOURCE)
            if account
            else [],
            "syncedAt": sync["syncedAt"],
            "error": sync["error"],
        }
    }


@router.get("")
def get_work(request: Request) -> dict[str, Any]:
    return work_payload(request.app.state.db)


@router.post("/refresh")
async def refresh_work(request: Request) -> dict[str, Any]:
    await work_sync.sync_jira_once(request.app)
    return work_payload(request.app.state.db)
