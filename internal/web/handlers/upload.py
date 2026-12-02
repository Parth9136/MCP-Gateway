"""Raw file upload proxy to the documents server."""

from __future__ import annotations

import httpx
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import Response

from internal.mcp.registry import RegistryError

router = APIRouter()

MAX_UPLOAD = 25 * 1024 * 1024


@router.post("/api/upload")
async def upload(request: Request):
    gateway = request.app.state.gateway
    try:
        server = gateway.registry.get_server("documents")
    except RegistryError:
        raise HTTPException(502, "Documents server not found") from None

    body = await request.body()
    if len(body) > MAX_UPLOAD:
        raise HTTPException(413, "file too large")

    url = f"{server.url}/upload"
    if request.url.query:
        url = f"{url}?{request.url.query}"

    headers = {}
    content_type = request.headers.get("content-type")
    if content_type:
        headers["Content-Type"] = content_type

    try:
        async with httpx.AsyncClient(timeout=60.0) as client:
            response = await client.post(url, content=body, headers=headers)
    except httpx.HTTPError:
        raise HTTPException(502, "documents server unreachable") from None

    return Response(
        content=response.content,
        status_code=response.status_code,
        media_type=response.headers.get("content-type", "application/json"),
    )
