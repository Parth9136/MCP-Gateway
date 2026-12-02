"""Raw JSON-RPC MCP endpoint exposed by the gateway."""

from __future__ import annotations

import asyncio
import json
import time

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse

from internal.ai.llm import LLMError
from internal.mcp.forwarder import ForwardError

from .helpers import username

router = APIRouter()

MAX_BODY = 10 * 1024 * 1024


@router.post("/mcp/message")
async def mcp_message(request: Request):
    start = time.perf_counter()
    raw = await request.body()
    if len(raw) > MAX_BODY:
        raise HTTPException(413, "request body too large")
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise HTTPException(400, f"invalid JSON: {exc}") from exc
    if not isinstance(payload, dict):
        raise HTTPException(400, "invalid JSON-RPC request")

    method = payload.get("method") or ""
    request_id = payload.get("id")
    user = username(request)
    gateway = request.app.state.gateway
    req_logger = request.app.state.logger
    authenticator = request.app.state.auth

    if method == "initialize":
        return {
            "jsonrpc": "2.0",
            "id": request_id,
            "result": {
                "protocolVersion": "2024-11-05",
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "mcp-gateway", "version": "1.0.0"},
            },
        }

    if method == "ping":
        return {"jsonrpc": "2.0", "id": request_id, "result": {}}

    if method == "tools/list":
        tools = [tool.to_dict(include_schema=True) for tool in gateway.registry.list_tools()]
        latency_ms = (time.perf_counter() - start) * 1000
        req_logger.log("tools/list", "", "", user, "success", "", latency_ms)
        if authenticator is not None:
            await asyncio.to_thread(
                authenticator.log_request, user, "tools/list", "", "", "success", "", latency_ms
            )
        return {"jsonrpc": "2.0", "id": request_id, "result": {"tools": tools}}

    if method == "tools/call":
        params = payload.get("params")
        if not isinstance(params, dict):
            raise HTTPException(400, "missing params object")
        if user:
            params["_user"] = user
        tool_name = str(params.get("name") or "")

        try:
            result = await gateway.forward_tool_call(payload)
        except ForwardError as exc:
            latency_ms = (time.perf_counter() - start) * 1000
            req_logger.log("tools/call", tool_name, "", user, "error", str(exc), latency_ms)
            if authenticator is not None:
                await asyncio.to_thread(
                    authenticator.log_request,
                    user,
                    "tools/call",
                    tool_name,
                    "",
                    "error",
                    str(exc),
                    latency_ms,
                )
            return JSONResponse({"error": str(exc)}, status_code=502)

        latency_ms = (time.perf_counter() - start) * 1000
        req_logger.log("tools/call", tool_name, result.server_name, user, "success", "", latency_ms)
        if authenticator is not None:
            await asyncio.to_thread(
                authenticator.log_request,
                user,
                "tools/call",
                tool_name,
                result.server_name,
                "success",
                "",
                latency_ms,
            )
        return JSONResponse(result.response)

    raise HTTPException(400, f"unsupported method: {method}")
