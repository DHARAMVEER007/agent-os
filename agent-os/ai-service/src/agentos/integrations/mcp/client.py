"""Thin helpers around ``mcp.Client`` for tool calls that return JSON."""

from __future__ import annotations

import json
from typing import Any, Protocol


class McpToolError(RuntimeError):
    """An MCP tool call returned an error result."""

    def __init__(self, tool: str, message: str) -> None:
        super().__init__(f"{tool} failed: {message}")
        self.tool = tool


class ToolCaller(Protocol):
    async def call_tool(self, name: str, arguments: dict[str, Any]) -> Any: ...


def result_payload(result: Any) -> Any:
    """Return a tool result's structured content, else its first text block as JSON."""
    structured = getattr(result, "structuredContent", None) or getattr(
        result, "structured_content", None
    )
    if structured:
        return structured
    for block in getattr(result, "content", None) or []:
        text = getattr(block, "text", None)
        if text:
            try:
                return json.loads(text)
            except ValueError:
                return text
    return None


def _is_error(result: Any) -> bool:
    return bool(getattr(result, "isError", False) or getattr(result, "is_error", False))


async def call_json(client: ToolCaller, tool: str, arguments: dict[str, Any]) -> Any:
    """Call an MCP tool and return its parsed payload, raising on an error result."""
    result = await client.call_tool(tool, arguments)
    payload = result_payload(result)
    if _is_error(result):
        message = payload if isinstance(payload, str) else json.dumps(payload)
        raise McpToolError(tool, str(message)[:500])
    return payload
