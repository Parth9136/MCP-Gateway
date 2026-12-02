"""URL tools MCP server: shorten, expand and QR codes."""

from __future__ import annotations

from typing import Any
from urllib.parse import quote, urlparse

import httpx

from servers.internal.mcpcommon import ToolError, create_mcp_app, string_arg, tool

TOOLS = [
    tool(
        "shorten_url",
        "Shorten a URL using is.gd",
        {"url": {"type": "string", "description": "Full URL"}},
        ["url"],
    ),
    tool(
        "generate_qr",
        "Generate QR code image URL",
        {"text": {"type": "string", "description": "Text or URL to encode"}},
        ["text"],
    ),
    tool(
        "expand_url",
        "Expand a shortened URL to full destination",
        {"url": {"type": "string", "description": "Shortened URL"}},
        ["url"],
    ),
]


def _is_http_url(value: str) -> bool:
    parsed = urlparse(value)
    return parsed.scheme in ("http", "https") and bool(parsed.netloc)


async def shorten_url(args: dict[str, Any], _user: str) -> str:
    target = string_arg(args, "url")
    if not target:
        raise ToolError("url required")
    if not _is_http_url(target):
        raise ToolError("only http/https URLs supported")

    url = f"https://is.gd/create.php?format=simple&url={quote(target, safe='')}"
    try:
        async with httpx.AsyncClient(
            timeout=15.0, headers={"User-Agent": "MCP-Gateway/1.0"}
        ) as client:
            response = await client.get(url)
    except httpx.HTTPError as exc:
        raise ToolError(f"shortener unreachable: {exc}") from exc

    short = response.text.strip()
    if response.status_code != 200 or not short.startswith("http"):
        raise ToolError("error shortening URL")
    return f"Shortened: {target} -> {short}"


async def generate_qr(args: dict[str, Any], _user: str) -> str:
    text = string_arg(args, "text")
    if not text:
        raise ToolError("text required")
    return (
        "QR Code:\n"
        f"  Content: {text}\n"
        "  Image URL: https://api.qrserver.com/v1/create-qr-code/"
        f"?size=250x250&data={quote(text, safe='')}"
    )


async def expand_url(args: dict[str, Any], _user: str) -> str:
    target = string_arg(args, "url")
    if not target:
        raise ToolError("url required")
    if not _is_http_url(target):
        raise ToolError("only http/https URLs supported")

    try:
        async with httpx.AsyncClient(
            timeout=15.0, follow_redirects=False, headers={"User-Agent": "MCP-Gateway/1.0"}
        ) as client:
            response = await client.head(target)
    except httpx.HTTPError as exc:
        raise ToolError(str(exc)) from exc

    location = response.headers.get("location")
    if location:
        return f"Short: {target}\n  Full: {location}"
    return f"No redirect: {target}"


def create_app():
    return create_mcp_app(
        server_name="url-tools-server",
        tools=TOOLS,
        handlers={
            "shorten_url": shorten_url,
            "generate_qr": generate_qr,
            "expand_url": expand_url,
        },
    )
