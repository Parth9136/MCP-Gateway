"""Periodic health checks and tool discovery for every MCP server."""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Any

import httpx

from .registry import STATUS_OFFLINE, STATUS_ONLINE, ConnectedServer, Tool

log = logging.getLogger(__name__)

PROTOCOL_VERSION = "2024-11-05"


class HealthError(Exception):
    pass


async def _send(client: httpx.AsyncClient, url: str, payload: dict[str, Any]) -> dict[str, Any]:
    try:
        response = await client.post(url, json=payload)
    except httpx.HTTPError as exc:
        raise HealthError(f"http: {exc}") from exc
    if response.status_code != 200:
        raise HealthError(f"status {response.status_code}")
    try:
        data = response.json()
    except ValueError as exc:
        raise HealthError("decode error") from exc
    if data.get("error"):
        raise HealthError(f"mcp error: {data['error']}")
    return data


async def check_server(server: ConnectedServer) -> tuple[list[Tool], float]:
    url = f"{server.url}/mcp/message"
    start = time.perf_counter()
    async with httpx.AsyncClient(timeout=5.0) as client:
        await _send(
            client,
            url,
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": PROTOCOL_VERSION,
                    "capabilities": {},
                    "clientInfo": {"name": "mcp-gateway", "version": "1.0.0"},
                },
            },
        )
        data = await _send(
            client,
            url,
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
        )
    latency_ms = (time.perf_counter() - start) * 1000
    return _parse_tools(data, server.name), latency_ms


def _parse_tools(response: dict[str, Any], server_name: str) -> list[Tool]:
    result = response.get("result")
    if not isinstance(result, dict):
        raise HealthError("unexpected result type")

    raw_tools = result.get("tools") or []
    if not isinstance(raw_tools, list):
        return []

    tools: list[Tool] = []
    seen: set[str] = set()
    for raw in raw_tools:
        if not isinstance(raw, dict):
            continue
        name = raw.get("name")
        if not isinstance(name, str) or not name or name in seen:
            continue
        seen.add(name)
        schema = raw.get("inputSchema") or raw.get("input_schema") or {}
        tools.append(
            Tool(
                name=name,
                description=str(raw.get("description") or ""),
                server_name=server_name,
                input_schema=schema if isinstance(schema, dict) else {},
            )
        )
    return tools


async def check_all(gateway) -> None:
    servers = gateway.registry.servers()

    async def _check(server: ConnectedServer) -> None:
        try:
            tools, latency = await check_server(server)
        except HealthError as exc:
            log.warning("  [%s] OFFLINE - %s", server.name, exc)
            gateway.registry.update_status(server.name, STATUS_OFFLINE, None, 0)
            return
        log.info("  [%s] ONLINE - %d tools, %.0fms", server.name, len(tools), latency)
        gateway.registry.update_status(server.name, STATUS_ONLINE, tools, latency)

    await asyncio.gather(*(_check(server) for server in servers))


def start_health_checker(gateway, interval: float = 10.0) -> asyncio.Task:
    async def _run() -> None:
        while True:
            try:
                await check_all(gateway)
            except asyncio.CancelledError:
                raise
            except Exception:  # pragma: no cover - defensive
                log.exception("health check failed")
            await asyncio.sleep(interval)

    task = asyncio.create_task(_run(), name="mcp-health-checker")
    log.info("Health checker started (%.0fs interval)", interval)
    return task
