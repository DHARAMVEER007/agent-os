# Plan: Jira and GitHub in the Ask tab, through MCP

**Status:** Phase 0 spike done (2026-12-20); findings in §10. Phase 1 (Jira in Ask) built and passing automated checks (2026-12-20); not yet tried against a live Atlassian sign-in. Phases 2–4 not started.
**Replaces:** two local dashboard scripts (a Jira dashboard server and a PR dashboard page) that read API tokens directly

## 1. Goal

Today the Ask tab is a placeholder (`AgentPanel.tsx`, the `activeTab === "ask"`
block). This plan turns it into the place where Rajveer shows your work and
answers questions about it:

1. **Work view.** Cards that are always up to date, with no LLM involved:
   - Jira: issues assigned to you (the JQL from the old Jira dashboard), grouped by status,
     with sprint and fix version.
   - GitHub: open PRs in the tracked repos (the repo list from
     the old PR dashboard), split into *mine* and *review requested*, each with
     CI status (passing / failing / pending).
2. **Ask chat.** Questions such as "what's blocking PROJ-1234?", "which of my
   PRs have failing CI?" or "summarize what changed in <repo> this
   week". Claude answers by calling the same Jira and GitHub MCP tools.
3. **Activity notifications.** A new review request, a PR whose CI turns red,
   or a newly assigned ticket becomes an Activity item. The `GitHub` and
   `Jira` notification sources already exist in `mockNotifications.ts`.

Both scripts stop being needed. Neither the Jira API token nor the GitHub
token lives in a file or in browser `localStorage` any more.

## 2. Key decision: the Python sidecar is the MCP client

```
React Ask tab ──REST/WS──▶ Python sidecar ──MCP (streamable HTTP)──▶ Atlassian Rovo MCP server ──▶ <site>.atlassian.net
                               │                              └─────▶ GitHub MCP server ──▶ github.com (<org>/*)
                               ├─ OS keychain: MCP OAuth tokens, Anthropic API key
                               ├─ SQLite: work_items cache, tracked repos, JQL
                               └─ Claude API (Ask chat only), MCP tools bridged as Claude tools
```

Why the sidecar is the MCP client:

- It matches the architecture rule already in place: provider credentials and
  calls stay out of React and Rust. Outlook works the same way.
- The work view calls MCP tools **directly** (`session.call_tool(...)`), so it
  is deterministic, fast and free. Only the chat uses an LLM.
- Tokens stay on this machine, in the keychain.

Alternatives considered:

| Option | Verdict |
|---|---|
| Claude API **MCP connector** (`mcp_servers` on the request, Anthropic connects to the remote servers) | Not for the work view: every refresh would need an LLM call, and your Jira and GitHub OAuth tokens would be sent to Anthropic on every request. Could be used for chat later, but one code path is simpler. |
| **Claude Managed Agents** (Anthropic hosts the agent loop and sandbox, with MCP servers and vault credentials) | The default for hosted agents, but here the agent is a short, read-only Q&A that runs next to locally held tokens. It is beta and bills session runtime. Revisit if Ask grows long-running or scheduled tasks. |
| Keep calling the REST APIs directly (like the current scripts) | It works, but you asked for MCP. MCP also hands the chat a ready-made, documented tool set. |

## 3. Authentication per server

MCP doesn't remove authentication; it changes who holds the credential. The
Jira API token goes away entirely. GitHub still needs a token, but it moves
into the keychain and is never typed into a page.

| Server | Endpoint (confirm in the Phase 0 spike) | Auth | Stored as |
|---|---|---|---|
| Atlassian Rovo MCP | `https://mcp.atlassian.com/v1/mcp` (streamable HTTP; `/v1/sse` is the older transport) | OAuth 2.1 with dynamic client registration and PKCE. Sign in in the browser, callback to the sidecar's loopback port (same pattern as Outlook). No API token. | `agentos.atlassian` in the keychain (access + refresh token, client registration) |
| GitHub MCP (remote) | `https://api.githubcopilot.com/mcp/` | `Authorization: Bearer <token>`. Option A (preferred): GitHub OAuth **device flow** from a GitHub OAuth App you register (no client secret needed). Option B (fallback): a fine-grained PAT pasted once into Settings. | `agentos.github` in the keychain |
| GitHub MCP (local, fallback) | `github-mcp-server stdio` (official binary) | Same token, passed through the environment of the child process | same |

The Python `mcp` SDK's `OAuthClientProvider` handles Atlassian discovery,
dynamic client registration, PKCE and refresh. We supply a `TokenStorage`
implementation backed by `keyring`, so tokens never touch SQLite.

**GitHub risk to check first:** a work GitHub account may be an
Enterprise Managed User. EMU organisations often block OAuth apps and remote
MCP access until an admin approves them. If the device flow is blocked, use
Option B with a fine-grained PAT that the org has approved.

## 4. Backend changes (`ai-service/src/agentos/`)

New modules, following the existing layout:

```
integrations/mcp/
    client.py        # McpConnection: opens a streamablehttp_client + ClientSession,
                     # reconnects, caches list_tools(), exposes call_tool()
    token_store.py   # keyring-backed TokenStorage for OAuthClientProvider
integrations/atlassian/
    jira.py          # cloudId lookup (getAccessibleAtlassianResources), my_issues(jql)
                     # -> normalized WorkItem dicts
integrations/github/
    auth.py          # device flow (start, poll) + PAT save/validate
    pulls.py         # my_prs(repos), review_requested(repos), ci_status(pr)
workers/work_sync.py # every N minutes: refresh Jira + GitHub, diff against SQLite,
                     # create Activity notifications for new review requests / red CI
api/work.py          # GET /v1/work, POST /v1/work/refresh
api/ask.py           # POST /v1/ask  (starts a turn; answer streams over /v1/events)
api/accounts.py      # + /v1/accounts/jira/connect, /v1/accounts/github/{device,pat}, disconnects
```

Persistence (new tables in `persistence/__init__.py`):

- `work_items(source, key, title, status, url, meta_json, updated_at, PRIMARY KEY(source, key))`
- `settings` rows: `work.github_repos` (seeded from the old PR
  dashboard), `work.jira_jql` (seeded from the old Jira dashboard), `work.sync_minutes`
  (default 5).
- `ask_messages(id, conversation_id, role, content_json, created_at)` for chat history.

New WebSocket events: `work.updated`, `ask.delta`, `ask.done`, `ask.error`.

Dependencies: `mcp`, plus `anthropic[mcp]` (from Phase 3 on).

### Tool mapping (names to confirm with `list_tools()` in Phase 0)

| Need | MCP tool | Replaces |
|---|---|---|
| Atlassian site id | `getAccessibleAtlassianResources` | hard-coded site URL |
| My issues | `searchJiraIssuesUsingJql` (same JQL and fields, including `customfield_10020` for sprint) | `POST /rest/api/3/search` in the old dashboard |
| Issue detail (chat) | `getJiraIssue` | n/a |
| My PRs / review requested | `search_pull_requests` with `is:open author:@me` / `review-requested:@me`, scoped to the tracked repos | `GET /repos/{o}/{r}/pulls` loop |
| CI status | the PR status/checks tool (`pull_request_read` with a status method, or `get_pull_request_status`, depending on server version) | `GET /commits/{sha}/check-runs` |

Tool names have changed between GitHub MCP server releases, so
`pulls.py` should map tools at connect time from `list_tools()` and degrade
gracefully (for example, hide CI status) if one is missing.

## 5. Ask chat (Claude)

- Model `claude-opus-5-5`, adaptive thinking (the default), `effort: "low"`
  for chat latency (raise it if answers are shallow), streamed to the UI.
  Server-side refusal fallback enabled (`fallbacks: "default"`).
- MCP tools are bridged to Claude with the SDK helper
  `anthropic.lib.tools.mcp.async_mcp_tool(tool, session)` and run in
  `client.beta.messages.tool_runner(...)`. We don't write our own tool loop.
- **Read-only allowlist.** Only search/get/list tools are passed to Claude in
  this milestone. Anything that writes (Jira comments or transitions, PR
  comments or approvals) is left out. If it comes later, it goes through the
  existing `ApprovalScreen` pattern ("AI proposes, the user decides").
- Ticket and PR text is untrusted data. The system prompt says so, and
  because the tools are read-only, a hostile ticket can't make Rajveer act.
- The Anthropic credential is stored in the keychain (`agentos.anthropic`)
  and set in Settings. Without one, the work view still works and the chat
  shows "connect Claude to ask questions".

## 6. Desktop changes (`desktop/src/`)

- `lib/api/work.ts`, `lib/api/ask.ts`: REST and WebSocket clients, same
  `serviceFetch` pattern as `notifications.ts`.
- `features/ask/`: `WorkSummary` (Jira and PR sections with counts, CI
  badges, links opened through `open_external_url`) and `AskChat` (message
  list and composer, streamed deltas). `AgentPanel` renders these instead of
  the placeholder.
- `settingsModel.ts`: Jira and GitHub move from `comingSoon` to `available`.
  `SettingsPanel` gets connect cards (Jira: browser sign-in; GitHub: device
  code shown in the panel, PAT fallback), a tracked-repos editor and a JQL
  field.
- Fall back to mock work items in browser preview, like `mockNotifications`.

## 7. Phases

| Phase | Scope | Done when |
|---|---|---|
| **0. Spike** (half a day) | Script that connects to both MCP servers with real auth, prints `list_tools()`, and runs the JQL and PR queries | Endpoints, tool names and the EMU/OAuth question are answered; this doc is updated |
| **1. Jira read** | MCP client core, keychain token store, Jira connect/disconnect, `work_sync` for Jira, `GET /v1/work`, Jira section of Ask | Your assigned issues appear in Ask; the old Jira dashboard is no longer needed |
| **2. GitHub read** | Device flow or PAT, PR sync with CI status, tracked-repo settings, GitHub section of Ask | PR view matches the old PR dashboard, which is no longer needed |
| **3. Ask chat** | Anthropic credential, `/v1/ask`, tool runner with read-only MCP tools, streaming UI, chat history | The example questions in §1 are answered correctly with links |
| **4. Notifications** | Diff-based Activity items for new review requests, red CI and new assignments | Each change raises exactly one notification, including after a restart |

Each phase ends with pytest and vitest coverage (MCP sessions faked at the
`McpConnection` boundary) and a manual check against real data.

## 8. Open questions and risks

1. **GitHub org policy (EMU):** device flow vs PAT, and whether the remote
   GitHub MCP server is allowed for the org. Phase 0 decides this.
2. **Atlassian MCP access:** your claude.ai session already uses the
   Atlassian MCP, so the site allows it. The desktop app is a new OAuth
   client, which an admin may need to approve.
3. **Rate limits:** a 5-minute sync across 9 repos plus one JQL search is
   small. Back off on 429s and show "last synced" in the UI.
4. **Tool-name drift** in the MCP servers: handled by mapping at connect time
   (§4).
5. **SQLite concurrency:** a second background worker sharing one
   connection across tasks needs a lock or a connection per worker.
6. **LLM cost:** the chat is the only billed part. Low effort plus a
   per-turn `max_tokens` keeps it small.

## 9. Security clean-up for the old scripts

Once each phase works, revoke the API tokens the old dashboards used and
delete them from those scripts and from browser storage.

## 10. Phase 0 spike findings (2026-12-20)

Script: `scripts/mcp_spike.py` (`uv run --python 3.12 --with mcp python scripts/mcp_spike.py github|atlassian`).

### Python MCP SDK

- The current `mcp` package is **2.4.0**, and its API differs from most
  examples online. Use `mcp.Client(url, auth=<httpx2.Auth>)`. The old
  `streamablehttp_client` is now `streamable_http_client`, and it takes an
  `httpx2.AsyncClient` (HTTP goes through `httpx2`, not `httpx`).
- `OAuthClientProvider(server_url, client_metadata, storage, redirect_handler,
  callback_handler)` handled Atlassian end to end: discovery, dynamic client
  registration, PKCE, loopback callback. `TokenStorage` has four async
  methods (`get/set_tokens`, `get/set_client_info`), which is easy to back
  with `keyring`. `callback_handler` returns
  `AuthorizationCodeResult(code, state, iss)`.

### Atlassian (works)

- Endpoint `https://mcp.atlassian.com/v1/mcp` confirmed. OAuth metadata at
  `/.well-known/oauth-authorization-server`, with dynamic registration
  (`/v1/register`), S256 PKCE and refresh tokens. **No app registration and no
  API token needed.** The work Atlassian account was allowed to authorize a
  new client.
- 32 tools. The ones Ask needs: `getAccessibleAtlassianResources` (returns the
  cloudId and site URL), `searchJiraIssuesUsingJql`,
  `getJiraIssue`, `atlassianUserInfo`, `getVisibleJiraProjects`, `search`.
  Write tools (`editJiraIssue`, `transitionJiraIssue`, `addCommentToJiraIssue`,
  `createJiraIssue`, the Confluence writes) stay out of the chat allowlist.
- `assignee = currentUser()` works, so no email needs to be hard-coded. It returned the full assigned list.
- Sprint (`customfield_10020`) comes back with name, state, start and end
  dates (for the active sprint). Paging uses
  `nextPageToken` / `isLast`, up to 100 per page.
- The response is the plain Jira REST shape (`issues[].fields...`). The
  Claude connector wraps custom fields as `customFields.Sprint`, so
  `jira.py` should read both shapes defensively.

### GitHub (works, with a caveat about the token)

- Endpoint `https://api.githubcopilot.com/mcp/` confirmed. Its auth server is
  `https://github.com/login/oauth`, which has **no dynamic client
  registration**. A sign-in flow therefore needs a GitHub OAuth App we
  register (device flow, §3 Option A), or an existing token.
- The spike used your existing GitHub CLI login (`gh auth token` for the
  work account, scopes `repo read:org gist workflow`). It worked
  against the remote MCP server and could read the private org repos, so
  **the enterprise-managed account and the org do not block the remote MCP
  server**. Whether a new OAuth App is allowed in the org is still unknown.
- 47 tools. **None carry `readOnlyHint` annotations**, so the read-only
  allowlist must be an explicit list of names: `get_me`,
  `search_pull_requests`, `list_pull_requests`, `pull_request_read`,
  `search_issues`, `issue_read`, `list_commits`, `get_commit`,
  `get_file_contents`, `search_code`.
- My PRs and review requests: `search_pull_requests` with
  `is:open is:pr author:@me org:<org>` / `review-requested:@me`. One query
  per list instead of 9 per-repo loops. Both queries returned the expected PRs.
- CI status: use `pull_request_read` with `method: "get_check_runs"`. It
  returns the same check runs the dashboard used (SonarCloud, Cursor Bugbot,
  …). Don't use `get_status`: it reads the legacy commit-status API, which is
  empty in these repos, so it wrongly reports `pending`.

### Decisions for Phase 1 and 2

1. Atlassian: OAuth with dynamic registration through
   `OAuthClientProvider`, with a keyring `TokenStorage`. Same loopback
   callback pattern as Outlook, but on the sidecar port.
2. GitHub: v1 offers **"Use GitHub CLI login"** (reads `gh auth token` when
   `gh` is installed) and **"Paste a fine-grained PAT"**, both stored in
   `agentos.github`. A device flow through our own OAuth App is a later
   nicety, pending org approval.
3. Both read-only allowlists are explicit name lists (above). Writes go
   through the approval screen in a later milestone.
4. The tracked-repo list becomes an optional filter. The default view is
   org-wide `author:@me` / `review-requested:@me` search.

### Clean-up

- The spike registered an Atlassian OAuth client called "AgentOS (spike)".
  Its tokens were held in memory only and are gone. You can remove it under
  Atlassian account settings → Connected apps.
