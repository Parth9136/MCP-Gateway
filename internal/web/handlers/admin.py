"""Admin/dashboard data endpoints."""

from __future__ import annotations

import asyncio

from fastapi import APIRouter, Request

from .helpers import username

router = APIRouter()


@router.get("/api/servers")
async def list_servers(request: Request) -> dict:
    servers = request.app.state.gateway.registry.list_servers()
    return {"servers": servers, "count": len(servers)}


@router.get("/api/tools")
async def list_tools(request: Request) -> dict:
    tools = [tool.to_dict() for tool in request.app.state.gateway.registry.list_tools()]
    return {"tools": tools, "count": len(tools)}


@router.get("/api/logs")
async def recent_logs(request: Request) -> dict:
    user = username(request)
    authenticator = request.app.state.auth
    if authenticator is not None:
        logs = await asyncio.to_thread(authenticator.recent_logs, 50, user)
    else:
        logs = request.app.state.logger.recent(50, user)
    return {"logs": logs, "count": len(logs)}


@router.get("/api/stats")
async def stats(request: Request) -> dict:
    user = username(request)
    authenticator = request.app.state.auth
    if authenticator is not None:
        return await asyncio.to_thread(authenticator.get_request_stats, user)
    return request.app.state.logger.stats(user)
