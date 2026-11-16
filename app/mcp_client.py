"""Synchronous MCP client for remote tools (Work IQ, Dynamics 365 ERP, memo portal), usually via the Citadel gateway.

Each call carries the user's on-behalf-of token (Authorization) and, when configured, the Citadel access-contract
subscription key. Several tool calls can share one MCP session with `batch`.
"""
from __future__ import annotations

import json
from typing import Any

import anyio
from mcp import Client
from mcp.client.streamable_http import create_mcp_http_client, streamable_http_client

from . import config


class McpError(RuntimeError):
    pass


def headers(token: str | None) -> dict[str, str]:
    h = {}
    if token:
        h["Authorization"] = f"Bearer {token}"
    if config.CITADEL_API_KEY:
        h[config.CITADEL_API_KEY_HEADER] = config.CITADEL_API_KEY
    return h


def parse_result(result: Any) -> Any:
    """Return the tool's structured content, else its JSON/text content; raise on tool errors."""
    is_error = getattr(result, "is_error", None)
    if is_error is None:
        is_error = getattr(result, "isError", False)
    texts = [c.text for c in (getattr(result, "content", None) or []) if getattr(c, "type", "") == "text"]
    if is_error:
        raise McpError("; ".join(texts)[:500] or "MCP tool error")
    structured = getattr(result, "structured_content", None)
    if structured is None:
        structured = getattr(result, "structuredContent", None)
    if structured is not None:
        return structured["result"] if isinstance(structured, dict) and set(structured) == {"result"} else structured
    if len(texts) == 1:
        try:
            return json.loads(texts[0])
        except ValueError:
            return texts[0]
    return texts


async def _run(target, hdrs: dict[str, str], calls: list[tuple[str, dict]], timeout: float) -> list[Any]:
    out = []
    if isinstance(target, str):
        async with create_mcp_http_client(headers=hdrs) as http, Client(streamable_http_client(target, http_client=http),
                                                                         read_timeout_seconds=timeout) as client:
            for name, args in calls:
                out.append(parse_result(await client.call_tool(name, args)))
    else:  # an in-process server (tests)
        async with Client(target, read_timeout_seconds=timeout) as client:
            for name, args in calls:
                out.append(parse_result(await client.call_tool(name, args)))
    return out


def batch(target, calls: list[tuple[str, dict]], token: str | None = None, timeout: float = 60) -> list[Any]:
    """Run tool calls in order over one MCP session. `target` is an MCP URL or an in-process server."""
    if not target:
        raise McpError("MCP server URL is not configured.")
    try:
        return anyio.run(_run, target, headers(token), calls, timeout)
    except McpError:
        raise
    except Exception as e:
        # Transport task groups wrap errors; surface the tool error if there is one.
        while isinstance(e, BaseExceptionGroup) and len(e.exceptions) == 1:
            e = e.exceptions[0]
        if isinstance(e, McpError):
            raise e from None
        raise McpError(f"MCP call to {target if isinstance(target, str) else 'server'} failed: {type(e).__name__}: {str(e)[:300]}") from e


def call(target, name: str, args: dict, token: str | None = None, timeout: float = 60) -> Any:
    return batch(target, [(name, args)], token, timeout)[0]
