"""Secure storage for Outlook OAuth refresh tokens."""

from __future__ import annotations

import keyring

SERVICE_NAME = "agentos.outlook"
REFRESH_USERNAME = "refresh_token"


def store_outlook_refresh_token(token: str) -> None:
    keyring.set_password(SERVICE_NAME, REFRESH_USERNAME, token)


def load_outlook_refresh_token() -> str | None:
    return keyring.get_password(SERVICE_NAME, REFRESH_USERNAME)


def clear_outlook_refresh_token() -> None:
    try:
        keyring.delete_password(SERVICE_NAME, REFRESH_USERNAME)
    except keyring.errors.PasswordDeleteError:
        return
