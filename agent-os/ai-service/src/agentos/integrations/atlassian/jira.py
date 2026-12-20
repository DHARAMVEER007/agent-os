"""Jira issues through the Atlassian MCP ``searchJiraIssuesUsingJql`` tool."""

from __future__ import annotations

from typing import Any

from agentos.integrations.mcp.client import ToolCaller, call_json

DEFAULT_JQL = (
    "assignee = currentUser() AND statusCategory != Done ORDER BY updated DESC"
)
SPRINT_FIELD = "customfield_10020"
SEARCH_FIELDS = (
    "summary",
    "status",
    "priority",
    "issuetype",
    "project",
    "updated",
    SPRINT_FIELD,
)
PAGE_SIZE = 100
MAX_ISSUES = 300

# Jira's fixed status-category keys, mapped to the three buckets the UI shows.
_CATEGORY_BY_KEY = {
    "new": "todo",
    "indeterminate": "in_progress",
    "done": "done",
}
_CATEGORY_BY_NAME = {
    "to do": "todo",
    "in progress": "in_progress",
    "done": "done",
}


def _name(value: Any) -> str:
    if isinstance(value, dict):
        for key in ("name", "displayName", "value"):
            text = value.get(key)
            if isinstance(text, str) and text.strip():
                return text.strip()
    if isinstance(value, str):
        return value.strip()
    return ""


def _status_category(status: Any) -> str:
    category = status.get("statusCategory") if isinstance(status, dict) else None
    if isinstance(category, dict):
        key = str(category.get("key") or "").lower()
        if key in _CATEGORY_BY_KEY:
            return _CATEGORY_BY_KEY[key]
        name = str(category.get("name") or "").lower()
        if name in _CATEGORY_BY_NAME:
            return _CATEGORY_BY_NAME[name]
    return "todo"


def _sprints(fields: dict[str, Any]) -> list[Any]:
    raw = fields.get(SPRINT_FIELD)
    if raw is None:
        # The Claude-hosted connector wraps custom fields by display name.
        custom = fields.get("customFields")
        if isinstance(custom, dict):
            sprint = custom.get("Sprint")
            if isinstance(sprint, dict):
                raw = sprint.get("value")
    if isinstance(raw, list):
        return raw
    if raw:
        return [raw]
    return []


def _sprint_name(fields: dict[str, Any]) -> str | None:
    sprints = [s for s in _sprints(fields) if isinstance(s, dict)]
    if not sprints:
        return None
    active = [s for s in sprints if str(s.get("state") or "").lower() == "active"]
    chosen = active[-1] if active else sprints[-1]
    name = chosen.get("name")
    return str(name) if name else None


def normalize_issue(raw: dict[str, Any], site_url: str) -> dict[str, Any] | None:
    """Turn one Jira REST issue into the work-item shape the desktop renders."""
    key = raw.get("key")
    fields = raw.get("fields")
    if not isinstance(key, str) or not key or not isinstance(fields, dict):
        return None
    status = fields.get("status")
    project = fields.get("project")
    return {
        "key": key,
        "title": str(fields.get("summary") or "(no summary)").strip(),
        "status": _name(status) or "Unknown",
        "statusCategory": _status_category(status),
        "priority": _name(fields.get("priority")) or None,
        "issueType": _name(fields.get("issuetype")) or None,
        "project": (project.get("key") if isinstance(project, dict) else None),
        "sprint": _sprint_name(fields),
        "updated": fields.get("updated"),
        "url": f"{site_url.rstrip('/')}/browse/{key}" if site_url else None,
    }


async def fetch_issues(
    client: ToolCaller,
    *,
    cloud_id: str,
    site_url: str,
    jql: str = DEFAULT_JQL,
    max_issues: int = MAX_ISSUES,
) -> list[dict[str, Any]]:
    """Run a JQL search, following ``nextPageToken`` until done or ``max_issues``."""
    items: list[dict[str, Any]] = []
    next_token: str | None = None
    while len(items) < max_issues:
        arguments: dict[str, Any] = {
            "cloudId": cloud_id,
            "jql": jql,
            "maxResults": min(PAGE_SIZE, max_issues - len(items)),
            "fields": list(SEARCH_FIELDS),
        }
        if next_token:
            arguments["nextPageToken"] = next_token
        payload = await call_json(client, "searchJiraIssuesUsingJql", arguments)
        if isinstance(payload, dict) and isinstance(payload.get("data"), dict):
            payload = payload["data"]
        if not isinstance(payload, dict):
            raise RuntimeError("Unexpected Jira search response")

        for raw in payload.get("issues") or []:
            if isinstance(raw, dict):
                issue = normalize_issue(raw, site_url)
                if issue is not None:
                    items.append(issue)

        next_token = payload.get("nextPageToken")
        if not next_token or payload.get("isLast") is True:
            break
    return items[:max_issues]
