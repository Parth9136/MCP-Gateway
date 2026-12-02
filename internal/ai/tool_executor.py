"""Tool schemas exposed to the LLM (OpenAI function-calling format)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(slots=True)
class ToolCallResult:
    needs_tool: bool
    tool_name: str = ""
    arguments: dict[str, Any] = field(default_factory=dict)
    tool_call_id: str = ""
    direct_answer: str = ""


def _make_tool(
    name: str,
    description: str,
    properties: dict[str, Any],
    required: list[str] | None = None,
) -> dict[str, Any]:
    parameters: dict[str, Any] = {
        "type": "object",
        "properties": properties,
        "additionalProperties": False,
    }
    if required:
        parameters["required"] = required
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": parameters,
        },
    }


def tool_defs() -> list[dict[str, Any]]:
    string = {"type": "string"}
    return [
        _make_tool(
            "get_weather",
            "Get real-time weather for any city",
            {"city": {**string, "description": "City name"}},
            ["city"],
        ),
        _make_tool(
            "get_forecast",
            "Get 3-day weather forecast",
            {"city": {**string, "description": "City name"}},
            ["city"],
        ),
        _make_tool(
            "get_user",
            "Get GitHub user profile",
            {"username": {**string, "description": "GitHub username"}},
            ["username"],
        ),
        _make_tool(
            "list_repos",
            "List GitHub user repos by stars",
            {"username": {**string, "description": "GitHub username"}},
            ["username"],
        ),
        _make_tool(
            "get_repo",
            "Get GitHub repo details",
            {
                "owner": {**string, "description": "Repo owner"},
                "repo": {**string, "description": "Repo name"},
            },
            ["owner", "repo"],
        ),
        _make_tool(
            "add_note",
            "Save a note to the database",
            {
                "title": {**string, "description": "Note title"},
                "content": {**string, "description": "Note content"},
            },
            ["title", "content"],
        ),
        _make_tool("list_notes", "List all saved notes", {}),
        _make_tool(
            "search_notes",
            "Search notes by keyword",
            {"query": {**string, "description": "Search keyword"}},
            ["query"],
        ),
        _make_tool(
            "get_crypto_price",
            "Get live crypto price",
            {"coin": {**string, "description": "Coin ID e.g. bitcoin"}},
            ["coin"],
        ),
        _make_tool("get_top_cryptos", "Get top 10 cryptocurrencies", {}),
        _make_tool(
            "get_top_news",
            "Get top news headlines by topic",
            {
                "topic": {
                    **string,
                    "description": "general, technology, business, sports, science, health",
                }
            },
        ),
        _make_tool(
            "search_news",
            "Search news articles",
            {"query": {**string, "description": "Search keyword"}},
            ["query"],
        ),
        _make_tool(
            "shorten_url",
            "Shorten a URL",
            {"url": {**string, "description": "Full URL to shorten"}},
            ["url"],
        ),
        _make_tool(
            "generate_qr",
            "Generate QR code image URL",
            {"text": {**string, "description": "Text or URL to encode"}},
            ["text"],
        ),
        _make_tool(
            "expand_url",
            "Expand a shortened URL to its full destination",
            {"url": {**string, "description": "Short URL to expand"}},
            ["url"],
        ),
        _make_tool(
            "web_search",
            "Search the internet for real-time info",
            {"query": {**string, "description": "Search query"}},
            ["query"],
        ),
        _make_tool(
            "wikipedia_summary",
            "Get Wikipedia summary",
            {"topic": {**string, "description": "Topic name"}},
            ["topic"],
        ),
        _make_tool(
            "upload_document",
            "Upload document to knowledge base",
            {
                "name": {**string, "description": "Document name"},
                "content": {**string, "description": "Document text"},
            },
            ["name", "content"],
        ),
        _make_tool(
            "ask_document",
            "Ask questions about uploaded documents",
            {
                "question": {**string, "description": "Your question"},
                "document_name": {
                    **string,
                    "description": "Optional specific document",
                },
            },
            ["question"],
        ),
        _make_tool("list_documents", "List all uploaded documents", {}),
    ]
