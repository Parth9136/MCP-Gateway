"""Shared JSON-RPC 2.0 helpers for the standalone MCP servers.

Every server exposes the same two endpoints:

* ``GET  /health``        -> ``{"status": "ok"}``
* ``POST /mcp/message``   -> JSON-RPC 2.0 (initialize, tools/list, tools/call)

A tool handler receives ``(arguments, username)`` and returns text. Raising
``ToolError`` marks the result as ``isError`` without failing the HTTP request,
which mirrors the Go implementation.
"""

from __future__ import annotations

import logging
from typing import Any, Awaitable, Callable

from fastapi import FastAPI, Request

log = logging.getLogger(__name__)

PROTOCOL_VERSION = "2024-11-05"

Handler = Callable[[dict[str, Any], str], Awaitable[str]]
HealthExtra = Callable[[], dict[str, Any]]


class ToolError(Exception):
    """Raised by a tool handler to return an MCP tool error."""


def tool(
    name: str,
    description: str,
    properties: dict[str, Any] | None = None,
    required: list[str] | None = None,
) -> dict[str, Any]:
    schema: dict[str, Any] = {"type": "object", "properties": properties or {}}
    if required:
        schema["required"] = required
    return {"name": name, "description": description, "inputSchema": schema}


def _result(request_id: Any, result: Any) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": request_id, "result": result}


def _error(request_id: Any, code: int, message: str) -> dict[str, Any]:
    return {
        "jsonrpc": "2.0",
        "id": request_id,
        "error": {"code": code, "message": message},
    }


def text_result(request_id: Any, text: str, is_error: bool = False) -> dict[str, Any]:
    return _result(
        request_id,
        {"content": [{"type": "text", "text": text}], "isError": is_error},
    )


def create_mcp_app(
    *,
    server_name: str,
    tools: list[dict[str, Any]],
    handlers: dict[str, Handler],
    version: str = "1.0.0",
    health_extra: HealthExtra | None = None,
) -> FastAPI:
    app = FastAPI(
        title=server_name,
        version=version,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )

    @app.get("/health")
    async def health() -> dict[str, Any]:
        data: dict[str, Any] = {"status": "ok"}
        if health_extra is not None:
            try:
                data.update(health_extra())
            except Exception:  # pragma: no cover - health must stay cheap
                pass
        return data

    @app.post("/mcp/message")
    async def mcp_message(request: Request) -> dict[str, Any]:
        try:
            payload = await request.json()
        except Exception:
            return _error(None, -32700, "Parse error")
        if not isinstance(payload, dict):
            return _error(None, -32600, "Invalid Request")

        request_id = payload.get("id")
        method = payload.get("method") or ""

        if method == "initialize":
            return _result(
                request_id,
                {
                    "protocolVersion": PROTOCOL_VERSION,
                    "capabilities": {"tools": {}},
                    "serverInfo": {"name": server_name, "version": version},
                },
            )

        if method == "ping":
            return _result(request_id, {})

        if method == "tools/list":
            return _result(request_id, {"tools": tools})

        if method == "tools/call":
            params = payload.get("params")
            if not isinstance(params, dict):
                return _error(request_id, -32602, "Invalid params")
            name = params.get("name") or ""
            arguments = params.get("arguments") or {}
            if not isinstance(arguments, dict):
                arguments = {}
            user = params.get("_user") or ""
            if not isinstance(user, str):
                user = ""

            handler = handlers.get(name)
            if handler is None:
                return text_result(request_id, f"Unknown tool: {name}", True)
            try:
                text = await handler(arguments, user)
            except ToolError as exc:
                return text_result(request_id, f"Error: {exc}", True)
            except Exception as exc:  # pragma: no cover - defensive
                log.exception("tool %s failed", name)
                return text_result(request_id, f"Error: {exc}", True)
            return text_result(request_id, text)

        return _error(request_id, -32601, "Method not found")

    return app


def string_arg(args: dict[str, Any], key: str) -> str:
    value = args.get(key)
    return value.strip() if isinstance(value, str) else ""
