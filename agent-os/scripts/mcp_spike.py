"""Phase 0 spike: connect to the GitHub and Atlassian MCP servers and list tools.

Throwaway script for docs/development/ask-jira-github-mcp.md. Not part of the
sidecar. Tokens are held in memory only and never printed.

    uv run --python 3.12 --with mcp python scripts/mcp_spike.py github
    uv run --python 3.12 --with mcp python scripts/mcp_spike.py atlassian
"""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlparse

import httpx2
from mcp import Client
from mcp.client.auth import OAuthClientProvider, TokenStorage
from mcp.shared.auth import (
    AuthorizationCodeResult,
    OAuthClientInformationFull,
    OAuthClientMetadata,
    OAuthToken,
)

GITHUB_MCP_URL = "https://api.githubcopilot.com/mcp/"
ATLASSIAN_MCP_URL = "https://mcp.atlassian.com/v1/mcp"
# Set these for your own GitHub account and org before running the spike.
GITHUB_ACCOUNT = os.environ.get("SPIKE_GITHUB_ACCOUNT", "")
GITHUB_ORG = os.environ.get("SPIKE_GITHUB_ORG", "")
JIRA_JQL = 'assignee = currentUser() ORDER BY updated DESC'
CALLBACK_PORT = 53682


def short(value: object, limit: int = 300) -> str:
    text = value if isinstance(value, str) else json.dumps(value, default=str)
    return text if len(text) <= limit else text[:limit] + "…"


def result_payload(result) -> object:
    """Prefer structured content; fall back to parsing the first text block."""
    structured = getattr(result, "structuredContent", None) or getattr(
        result, "structured_content", None
    )
    if structured:
        return structured
    for block in result.content or []:
        text = getattr(block, "text", None)
        if text:
            try:
                return json.loads(text)
            except ValueError:
                return text
    return None


async def print_tools(client: Client) -> dict[str, object]:
    listed = await client.list_tools()
    tools = {tool.name: tool for tool in listed.tools}
    print(f"\n{len(tools)} tools:")
    for name, tool in sorted(tools.items()):
        hints = getattr(tool, "annotations", None)
        read_only = getattr(hints, "readOnlyHint", None) if hints else None
        flag = "RO" if read_only else ("RW" if read_only is False else "? ")
        print(f"  [{flag}] {name}")
    return tools


async def call(client: Client, name: str, args: dict) -> object:
    print(f"\n> {name} {short(args, 200)}")
    result = await client.call_tool(name, args)
    if getattr(result, "isError", False) or getattr(result, "is_error", False):
        print(f"  ERROR: {short(result_payload(result))}")
        return None
    payload = result_payload(result)
    print(f"  ok: {short(payload)}")
    return payload


# --- GitHub -----------------------------------------------------------------


class BearerAuth(httpx2.Auth):
    def __init__(self, token: str) -> None:
        self._token = token

    def auth_flow(self, request):
        request.headers["Authorization"] = f"Bearer {self._token}"
        yield request


def github_token() -> str:
    token = subprocess.run(
        ["gh", "auth", "token", "--user", GITHUB_ACCOUNT],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    if not token:
        raise SystemExit(f"gh has no token for {GITHUB_ACCOUNT}")
    return token


async def spike_github() -> None:
    async with Client(GITHUB_MCP_URL, auth=BearerAuth(github_token())) as client:
        tools = await print_tools(client)

        if "get_me" in tools:
            await call(client, "get_me", {})

        search = "search_pull_requests" if "search_pull_requests" in tools else None
        if search:
            mine = await call(
                client,
                search,
                {"query": f"is:open is:pr author:@me org:{GITHUB_ORG}", "perPage": 5},
            )
            await call(
                client,
                search,
                {"query": f"is:open is:pr review-requested:@me org:{GITHUB_ORG}", "perPage": 5},
            )
            first = None
            if isinstance(mine, dict):
                items = mine.get("items") or []
                first = items[0] if items else None
            if first:
                repo_url = first.get("repository_url", "")
                repo = repo_url.rsplit("/", 1)[-1]
                number = first.get("number")
                if "pull_request_read" in tools:
                    for method in ("get_status", "get_check_runs"):
                        await call(
                            client,
                            "pull_request_read",
                            {"method": method, "owner": GITHUB_ORG, "repo": repo, "pullNumber": number},
                        )
                elif "get_pull_request_status" in tools:
                    await call(
                        client,
                        "get_pull_request_status",
                        {"owner": GITHUB_ORG, "repo": repo, "pullNumber": number},
                    )
        if "list_pull_requests" in tools:
            await call(
                client,
                "list_pull_requests",
                {"owner": GITHUB_ORG, "repo": os.environ.get("SPIKE_GITHUB_REPO", ""), "state": "open", "perPage": 3},
            )


# --- Atlassian ----------------------------------------------------------------


class MemoryStorage(TokenStorage):
    def __init__(self) -> None:
        self.tokens: OAuthToken | None = None
        self.client_info: OAuthClientInformationFull | None = None

    async def get_tokens(self) -> OAuthToken | None:
        return self.tokens

    async def set_tokens(self, tokens: OAuthToken) -> None:
        self.tokens = tokens

    async def get_client_info(self) -> OAuthClientInformationFull | None:
        return self.client_info

    async def set_client_info(self, client_info: OAuthClientInformationFull) -> None:
        self.client_info = client_info


class CallbackServer:
    """One-shot loopback listener for the OAuth redirect."""

    def __init__(self, port: int) -> None:
        self.result: dict[str, str] = {}
        self.done = threading.Event()
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):  # noqa: N802
                query = parse_qs(urlparse(self.path).query)
                outer.result = {key: values[0] for key, values in query.items()}
                ok = "code" in outer.result
                self.send_response(200)
                self.send_header("Content-Type", "text/html")
                self.end_headers()
                message = "Signed in. You can close this tab." if ok else "Sign-in failed."
                self.wfile.write(f"<h3>AgentOS spike: {message}</h3>".encode())
                outer.done.set()

            def log_message(self, *args):
                return

        self.server = HTTPServer(("127.0.0.1", port), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    async def wait(self) -> AuthorizationCodeResult:
        ok = await asyncio.to_thread(self.done.wait, 300)
        self.server.shutdown()
        if not ok:
            raise SystemExit("Timed out waiting for the Atlassian sign-in (5 min)")
        if "code" not in self.result:
            raise SystemExit(f"Sign-in returned no code: {self.result.get('error', 'unknown')}")
        return AuthorizationCodeResult(
            code=self.result["code"],
            state=self.result.get("state"),
            iss=self.result.get("iss"),
        )


async def spike_atlassian() -> None:
    redirect_uri = f"http://127.0.0.1:{CALLBACK_PORT}/callback"
    callback = CallbackServer(CALLBACK_PORT)

    async def open_browser(url: str) -> None:
        print("\nOpening the Atlassian sign-in page in your browser…", flush=True)
        subprocess.run(["open", url], check=False)

    provider = OAuthClientProvider(
        server_url=ATLASSIAN_MCP_URL,
        client_metadata=OAuthClientMetadata(
            client_name="AgentOS (spike)",
            redirect_uris=[redirect_uri],
            grant_types=["authorization_code", "refresh_token"],
            response_types=["code"],
            token_endpoint_auth_method="none",
        ),
        storage=MemoryStorage(),
        redirect_handler=open_browser,
        callback_handler=callback.wait,
    )

    async with Client(ATLASSIAN_MCP_URL, auth=provider) as client:
        tools = await print_tools(client)

        resources = await call(client, "getAccessibleAtlassianResources", {})
        cloud_id = None
        if isinstance(resources, list) and resources:
            cloud_id = resources[0].get("id")
        elif isinstance(resources, dict):
            items = resources.get("resources") or resources.get("value") or []
            cloud_id = items[0].get("id") if items else None
        if not cloud_id:
            print("No cloudId found; stopping.")
            return

        if "searchJiraIssuesUsingJql" in tools:
            await call(
                client,
                "searchJiraIssuesUsingJql",
                {
                    "cloudId": cloud_id,
                    "jql": JIRA_JQL,
                    "maxResults": 5,
                    "fields": ["summary", "status", "priority", "issuetype", "updated", "customfield_10020"],
                },
            )


def main() -> None:
    target = sys.argv[1] if len(sys.argv) > 1 else ""
    if target == "github":
        asyncio.run(spike_github())
    elif target == "atlassian":
        asyncio.run(spike_atlassian())
    else:
        raise SystemExit("usage: mcp_spike.py github|atlassian")


if __name__ == "__main__":
    main()
