"""Keychain-backed OAuth storage for MCP servers.

The MCP SDK's ``OAuthClientProvider`` asks a ``TokenStorage`` for the access
and refresh tokens and for the dynamically registered client. Both are kept in
the OS keychain under one service name per server, never in SQLite.
"""

from __future__ import annotations

import keyring
from keyring.errors import PasswordDeleteError
from mcp.client.auth import TokenStorage
from mcp.shared.auth import OAuthClientInformationFull, OAuthToken

TOKENS_USERNAME = "oauth_tokens"
CLIENT_USERNAME = "oauth_client"


class KeyringTokenStorage(TokenStorage):
    def __init__(self, service_name: str) -> None:
        self.service_name = service_name

    async def get_tokens(self) -> OAuthToken | None:
        raw = keyring.get_password(self.service_name, TOKENS_USERNAME)
        if not raw:
            return None
        try:
            return OAuthToken.model_validate_json(raw)
        except ValueError:
            return None

    async def set_tokens(self, tokens: OAuthToken) -> None:
        keyring.set_password(
            self.service_name, TOKENS_USERNAME, tokens.model_dump_json()
        )

    async def get_client_info(self) -> OAuthClientInformationFull | None:
        raw = keyring.get_password(self.service_name, CLIENT_USERNAME)
        if not raw:
            return None
        try:
            return OAuthClientInformationFull.model_validate_json(raw)
        except ValueError:
            return None

    async def set_client_info(self, client_info: OAuthClientInformationFull) -> None:
        keyring.set_password(
            self.service_name, CLIENT_USERNAME, client_info.model_dump_json()
        )

    def has_tokens(self) -> bool:
        return bool(keyring.get_password(self.service_name, TOKENS_USERNAME))

    def clear_client(self) -> None:
        _delete(self.service_name, CLIENT_USERNAME)

    def clear(self) -> None:
        _delete(self.service_name, TOKENS_USERNAME)
        _delete(self.service_name, CLIENT_USERNAME)


def _delete(service_name: str, username: str) -> None:
    try:
        keyring.delete_password(service_name, username)
    except PasswordDeleteError:
        return
