"""Raw file upload proxy to the documents server."""

from __future__ import annotations

import logging

import httpx
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import Response

from internal.mcp.registry import RegistryError

router = APIRouter()
log = logging.getLogger(__name__)

MAX_UPLOAD = 25 * 1024 * 1024


@router.post("/api/upload")
async def upload(request: Request):
    gateway = request.app.state.gateway
    try:
        server = gateway.registry.get_server("documents")
    except RegistryError:
        raise HTTPException(502, "documents server not found") from None

    # Reject oversized files before reading them into memory. Browsers send
    # Content-Length for normal file uploads, so this gives a clean 413.
    length = request.headers.get("content-length")
    if length and length.isdigit() and int(length) > MAX_UPLOAD:
        raise HTTPException(413, "file too large (max 25 MB)")

    body = await request.body()
    if len(body) > MAX_UPLOAD:
        raise HTTPException(413, "file too large (max 25 MB)")
    if not body:
        raise HTTPException(400, "empty file")

    url = f"{server.url}/upload"
    if request.url.query:
        url = f"{url}?{request.url.query}"

    headers = {}
    content_type = request.headers.get("content-type")
    if content_type:
        headers["Content-Type"] = content_type

    name = request.query_params.get("name") or "(multipart)"
    log.info("Upload received: %s (%s bytes, %s)", name, len(body), content_type or "?")

    # PDF/DOCX extraction can take a while for large or scanned documents,
    # so allow more time than a normal tool call.
    timeout = httpx.Timeout(180.0, connect=10.0)
    response = None
    for attempt in (1, 2):
        try:
            async with httpx.AsyncClient(timeout=timeout) as client:
                response = await client.post(url, content=body, headers=headers)
            break
        except httpx.TimeoutException:
            log.warning("Upload to documents server timed out for %s", name)
            raise HTTPException(
                504, "documents server timed out while processing the file"
            ) from None
        except httpx.HTTPError as exc:
            # A dropped keep-alive connection is common right after the
            # gateway starts; retry once before declaring the server down.
            if attempt == 1 and isinstance(exc, (httpx.ConnectError, httpx.ReadError, httpx.RemoteProtocolError)):
                log.info("Upload connection dropped (%s); retrying once", exc)
                continue
            log.warning("Upload to documents server failed for %s: %s", name, exc)
            raise HTTPException(502, "documents server unreachable") from None

    if response is None:  # pragma: no cover - defensive
        raise HTTPException(502, "documents server unreachable")

    log.info(
        "Upload finished: %s -> HTTP %s (%s bytes)", name, response.status_code, len(response.content)
    )
    return Response(
        content=response.content,
        status_code=response.status_code,
        media_type=response.headers.get("content-type", "application/json"),
    )
