"""News MCP server: Google News RSS headlines and search."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from typing import Any
from urllib.parse import quote

import httpx

from servers.internal.mcpcommon import ToolError, create_mcp_app, string_arg, tool

TOOLS = [
    tool(
        "get_top_news",
        "Get top news headlines by topic",
        {
            "topic": {
                "type": "string",
                "description": "general, technology, business, sports, science, health",
            }
        },
    ),
    tool(
        "search_news",
        "Search news articles by keyword",
        {"query": {"type": "string", "description": "Search keyword"}},
        ["query"],
    ),
]

FEEDS = {
    "general": "https://news.google.com/rss?hl=en-US&gl=US&ceid=US:en",
    "technology": "https://news.google.com/rss/topics/CAAqJggKIiBDQkFTRWdvSUwyMHZNRGRqTVhZU0FtVnVHZ0pWVXlnQVAB",
    "business": "https://news.google.com/rss/topics/CAAqJggKIiBDQkFTRWdvSUwyMHZNRGx6TVdZU0FtVnVHZ0pWVXlnQVAB",
    "sports": "https://news.google.com/rss/topics/CAAqJggKIiBDQkFTRWdvSUwyMHZNRFp1ZEdvU0FtVnVHZ0pWVXlnQVAB",
    "science": "https://news.google.com/rss/topics/CAAqJggKIiBDQkFTRWdvSUwyMHZNRFp0Y1RjU0FtVnVHZ0pWVXlnQVAB",
    "health": "https://news.google.com/rss/topics/CAAqIQgKIhtDQkFTRGdvSUwyMHZNR3QwTlRFU0FtVnVLQUFQAQ",
}


async def _fetch_rss(feed_url: str) -> list[dict[str, str]]:
    try:
        async with httpx.AsyncClient(
            timeout=15.0,
            follow_redirects=True,
            headers={"User-Agent": "Mozilla/5.0 (compatible; MCP-Gateway/1.0)"},
        ) as client:
            response = await client.get(feed_url)
    except httpx.HTTPError as exc:
        raise ToolError(f"news feed unreachable: {exc}") from exc
    if response.status_code != 200:
        raise ToolError(f"news feed returned HTTP {response.status_code}")

    try:
        root = ET.fromstring(response.content)
    except ET.ParseError as exc:
        raise ToolError("could not parse news feed") from exc

    for element in root.iter():
        if "}" in element.tag:
            element.tag = element.tag.split("}", 1)[1]

    items: list[dict[str, str]] = []
    channel = root.find("channel")
    if channel is None:
        return items
    for item in channel.findall("item"):
        items.append(
            {
                "title": item.findtext("title") or "",
                "link": item.findtext("link") or "",
                "pub_date": item.findtext("pubDate") or "",
                "source": item.findtext("source") or "",
            }
        )
    return items


def _format(items: list[dict[str, str]], heading: str) -> str:
    if not items:
        return "No news found"
    lines = [
        f"  {index}. {item['title']}"
        + (f" — {item['source']}" if item.get("source") else "")
        for index, item in enumerate(items[:8], start=1)
    ]
    return heading + "\n\n" + "\n".join(lines)


async def get_top_news(args: dict[str, Any], _user: str) -> str:
    topic = string_arg(args, "topic").lower() or "general"
    feed = FEEDS.get(topic, FEEDS["general"])
    items = await _fetch_rss(feed)
    return _format(items, f"Top {topic.title()} News:")


async def search_news(args: dict[str, Any], _user: str) -> str:
    query = string_arg(args, "query")
    if not query:
        raise ToolError("query required")
    url = (
        "https://news.google.com/rss/search?q="
        + quote(query)
        + "&hl=en-US&gl=US&ceid=US:en"
    )
    items = await _fetch_rss(url)
    if not items:
        return f"No news for {query!r}"
    return _format(items, f"News about {query!r}:")


def create_app():
    return create_mcp_app(
        server_name="news-server",
        tools=TOOLS,
        handlers={"get_top_news": get_top_news, "search_news": search_news},
    )
