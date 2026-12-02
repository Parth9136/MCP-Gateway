"""Forward a JSON-RPC tool call to the MCP server that owns the tool."""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any

import httpx

from .registry import RegistryError


class ForwardError(Exception):
    """Raised when a tool call cannot be routed or the server fails."""


@dataclass(slots=True)
class ForwardResult:
    server_name: str
    response: Any
    latency_ms: float


async def forward_tool_call(gateway, request: dict[str, Any]) -> ForwardResult:
    params = request.get("params")
    if not isinstance(params, dict):
        raise ForwardError("missing params object")

    tool_name = params.get("name")
    if not isinstance(tool_name, str) or not tool_name:
        raise ForwardError("missing tool name")

    try:
        server = gateway.registry.find_server_by_tool(tool_name)
    except RegistryError as exc:
        raise ForwardError(f'route to tool "{tool_name}": {exc}') from exc

    start = time.perf_counter()
    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.post(f"{server.url}/mcp/message", json=request)
    except httpx.HTTPError as exc:
        raise ForwardError(f"forward to {server.name}: {exc}") from exc
    latency_ms = (time.perf_counter() - start) * 1000

    if response.status_code != 200:
        raise ForwardError(
            f"forward to {server.name}: status {response.status_code}: {response.text[:500]}"
        )

    try:
        data = response.json()
    except ValueError as exc:
        raise ForwardError(f"forward to {server.name}: invalid JSON response") from exc

    return ForwardResult(server_name=server.name, response=data, latency_ms=latency_ms)
