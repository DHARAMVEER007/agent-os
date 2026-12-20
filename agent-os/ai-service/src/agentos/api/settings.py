"""Settings HTTP routes."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field

from agentos.api.auth import require_session_token
from agentos.integrations.microsoft.filter import EmailFilterSettings
from agentos.persistence import settings as settings_repo

router = APIRouter(
    prefix="/v1/settings",
    dependencies=[Depends(require_session_token)],
)


class EmailFilterSettingsPayload(BaseModel):
    filterMode: str = Field(default="focused_clean")
    ignoreNoreply: bool = Field(default=True)
    ignoreNewsletters: bool = Field(default=True)
    requireDirectTo: bool = Field(default=False)
    onlyUnread: bool = Field(default=False)
    vipSenders: list[str] = Field(default_factory=list)
    blockedSenders: list[str] = Field(default_factory=list)


class SettingsPayload(BaseModel):
    emailFilter: EmailFilterSettingsPayload = Field(
        default_factory=EmailFilterSettingsPayload
    )


@router.get("")
def get_settings(request: Request) -> dict[str, Any]:
    filter_settings = settings_repo.get_email_filter_settings(request.app.state.db)
    return {
        "emailFilter": filter_settings.to_dict(),
    }


@router.put("")
async def update_settings(
    payload: SettingsPayload,
    request: Request,
) -> dict[str, Any]:
    filter_settings = EmailFilterSettings.from_dict(payload.emailFilter.model_dump())
    settings_repo.save_email_filter_settings(request.app.state.db, filter_settings)

    await request.app.state.events.broadcast(
        {
            "type": "settings.updated",
            "emailFilter": filter_settings.to_dict(),
        }
    )

    return {
        "emailFilter": filter_settings.to_dict(),
    }
