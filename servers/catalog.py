"""Factory that builds each MCP server app by name."""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI

from servers import crypto, documents, github, news, notes, search, url, weather

DEFAULT_PORTS = {
    "weather": 3001,
    "notes": 3002,
    "github": 3003,
    "crypto": 3004,
    "news": 3005,
    "url-tools": 3006,
    "search": 3007,
    "documents": 3008,
}


def create_server_app(name: str, data_dir: Path | None = None) -> FastAPI | None:
    if name == "weather":
        return weather.create_app()
    if name == "notes":
        return notes.create_app(data_dir)
    if name == "github":
        return github.create_app()
    if name == "crypto":
        return crypto.create_app()
    if name == "news":
        return news.create_app()
    if name == "url-tools":
        return url.create_app()
    if name == "search":
        return search.create_app()
    if name == "documents":
        return documents.create_app(data_dir)
    return None
