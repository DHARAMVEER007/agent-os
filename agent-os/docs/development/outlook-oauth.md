# Connecting Microsoft Outlook (OAuth)

AgentOS uses **OAuth 2.0 Authorization Code + PKCE** (public client). No client
secret is embedded in the app. Refresh tokens are stored in the OS keychain via
Python `keyring`; SQLite only stores non-secret account metadata.

## One-time Entra app registration

1. Open [Microsoft Entra admin center](https://entra.microsoft.com/) → **App registrations** → **New registration**.
2. Name: `AgentOS Desktop` (or similar).
3. Supported account types: accounts in any org directory **and** personal Microsoft accounts (or single-tenant if you prefer).
4. Under **Authentication** → **Add a platform** → **Mobile and desktop applications**.
5. Add redirect URI (Mobile and desktop applications):
   - `http://127.0.0.1/oauth/microsoft/callback`
   - Entra treats loopback as special: any local port is accepted at runtime.
   - AgentOS redirects to `http://127.0.0.1:<sidecar-port>/oauth/microsoft/callback`.
6. Enable **Allow public client flows**.
7. **API permissions** (delegated):
   - `openid`, `profile`, `email`, `offline_access`
   - `User.Read` (profile / `/me`)
   - `Mail.ReadWrite` (read mail, mark read sync; send comes later)
8. Copy the **Application (client) ID**.

## Local environment

Export before `pnpm tauri dev`:

```bash
export AGENTOS_MS_CLIENT_ID="<your-application-client-id>"
```

Tauri forwards this into the Python sidecar. If it is missing, Settings → Connect
returns a clear configuration error instead of a fake Connected state.

## Runtime flow

1. Settings → Outlook → Connect → consent sheet → Continue.
2. Desktop calls `POST /v1/accounts/outlook/connect` (Bearer session token).
3. Sidecar returns a Microsoft authorize URL; Tauri opens it in the system browser.
4. After sign-in, Microsoft redirects to
   `http://127.0.0.1:<sidecar-port>/oauth/microsoft/callback`.
5. Sidecar exchanges the code (PKCE), stores the refresh token in Keychain, and
   writes `{ provider: outlook, email, status }` to SQLite.
6. UI learns via WebSocket `account.connected` and/or `GET /v1/accounts`.
7. Disconnect deletes Keychain secrets and the SQLite row.

## Inbox polling

When Outlook is connected, the sidecar polls Graph every
`AGENTOS_OUTLOOK_POLL_SECONDS` (default `60`; `0` disables):

1. Refresh the access token from the Keychain refresh token.
2. `GET /me/mailFolders/inbox/messages` (recent 25).
3. Insert new rows as `Email` notifications (deduped by Graph message id).
4. Broadcast `notification.created` / `unread_count.changed` over the WebSocket.

No AI drafts or sender validation in this step — mail appears as Activity items.

Redirect URI used at runtime includes the ephemeral sidecar port. Register the
path above on a **Mobile and desktop** platform so localhost loopback ports are
accepted.
