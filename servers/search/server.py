"""Search MCP server: DuckDuckGo instant answers and Wikipedia summaries."""

from __future__ import annotations

from typing import Any
from urllib.parse import quote

import httpx

from servers.internal.mcpcommon import ToolError, create_mcp_app, string_arg, tool

TOOLS = [
    tool(
        "web_search",
        "Search the internet for real-time info",
        {"query": {"type": "string", "description": "Search query"}},
        ["query"],
    ),
    tool(
        "wikipedia_summary",
        "Get Wikipedia summary for a topic",
        {"topic": {"type": "string", "description": "Topic name"}},
        ["topic"],
    ),
]


def _flatten_topics(topics: list[Any]) -> list[dict[str, str]]:
    flat: list[dict[str, str]] = []
    for item in topics:
        if not isinstance(item, dict):
            continue
        if item.get("Text"):
            flat.append(
                {
                    "text": str(item.get("Text") or ""),
                    "url": str(item.get("FirstURL") or ""),
                }
            )
        nested = item.get("Topics")
        if isinstance(nested, list):
            flat.extend(_flatten_topics(nested))
    return flat


async def web_search(args: dict[str, Any], _user: str) -> str:
    query = string_arg(args, "query")
    if not query:
        raise ToolError("query required")

    url = (
        "https://api.duckduckgo.com/?q="
        + quote(query)
        + "&format=json&no_html=1&skip_disambig=1"
    )
    try:
        async with httpx.AsyncClient(
            timeout=15.0, headers={"User-Agent": "MCP-Gateway/1.0"}
        ) as client:
            response = await client.get(url)
    except httpx.HTTPError as exc:
        raise ToolError(f"search service unreachable: {exc}") from exc
    if response.status_code != 200:
        raise ToolError(f"search service HTTP {response.status_code}")

    try:
        data = response.json()
    except ValueError as exc:
        raise ToolError("invalid search response") from exc

    answer = str(data.get("Answer") or "")
    abstract = str(data.get("Abstract") or "")
    source = str(data.get("AbstractSource") or "")
    topics = _flatten_topics(data.get("RelatedTopics") or [])

    parts: list[str] = []
    if answer:
        parts.append(f"Answer: {answer}")
    if abstract:
        parts.append(f"Summary: {abstract}")
        if source:
            parts.append(f"Source: {source}")
    if not answer and not abstract and topics:
        parts.append("Related results:")
        for index, topic in enumerate(topics[:5], start=1):
            parts.append(f"  {index}. {topic['text']}")

    if not parts:
        return f"No results for {query!r}"
    return "\n\n".join(parts)


async def wikipedia_summary(args: dict[str, Any], _user: str) -> str:
    topic = string_arg(args, "topic")
    if not topic:
        raise ToolError("topic required")

    slug = quote(topic.replace(" ", "_"), safe="")
    url = f"https://en.wikipedia.org/api/rest_v1/page/summary/{slug}"
    try:
        async with httpx.AsyncClient(
            timeout=15.0, headers={"User-Agent": "MCP-Gateway/1.0"}
        ) as client:
            response = await client.get(url, follow_redirects=True)
    except httpx.HTTPError as exc:
        raise ToolError(f"Wikipedia unreachable: {exc}") from exc
    if response.status_code == 404:
        return f"No Wikipedia article for {topic!r}"
    if response.status_code != 200:
        raise ToolError(f"Wikipedia HTTP {response.status_code}")

    try:
        data = response.json()
    except ValueError as exc:
        raise ToolError("invalid Wikipedia response") from exc

    title = str(data.get("title") or topic)
    description = str(data.get("description") or "")
    extract = str(data.get("extract") or "")
    if len(extract) > 700:
        extract = extract[:700] + "..."

    result = f"Wikipedia: {title}\n"
    if description:
        result += f"Description: {description}\n\n"
    if extract:
        result += extract
    return result.strip()


def create_app():
    return create_mcp_app(
        server_name="search-server",
        tools=TOOLS,
        handlers={
            "web_search": web_search,
            "wikipedia_summary": wikipedia_summary,
        },
    )
