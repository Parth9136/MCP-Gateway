"""Notes MCP server: persistent notes stored in SQLite."""

from __future__ import annotations

import asyncio
import os
from pathlib import Path
from typing import Any

from servers.internal.mcpcommon import (
    ToolError,
    create_mcp_app,
    string_arg,
    tool,
)
from servers.notes.store import NotesStore

TOOLS = [
    tool(
        "add_note",
        "Save a note to the database",
        {
            "title": {"type": "string", "description": "Note title"},
            "content": {"type": "string", "description": "Note content"},
            "tags": {"type": "string", "description": "Optional tags"},
        },
        ["title", "content"],
    ),
    tool(
        "list_notes",
        "List saved notes",
        {"limit": {"type": "number", "description": "Max notes (1-100)"}},
    ),
    tool(
        "search_notes",
        "Search notes by keyword",
        {"query": {"type": "string", "description": "Search keyword"}},
        ["query"],
    ),
]


def create_app(data_dir: Path | None = None):
    if data_dir is not None:
        db_path = Path(data_dir) / "notes.db"
    else:
        db_path = Path(os.getenv("NOTES_DB", "notes.db"))
    db_path.parent.mkdir(parents=True, exist_ok=True)
    store = NotesStore(db_path)

    async def add_note(args: dict[str, Any], user: str) -> str:
        title = string_arg(args, "title")
        content = string_arg(args, "content")
        tags = string_arg(args, "tags")
        if not title or not content:
            raise ToolError("title and content required")
        note_id = await asyncio.to_thread(store.add_note, title, content, tags, user)
        return f"Note saved! ID: {note_id}, Title: {title!r}"

    async def list_notes(args: dict[str, Any], user: str) -> str:
        limit = 20
        raw_limit = args.get("limit")
        if isinstance(raw_limit, bool):
            raw_limit = None
        if isinstance(raw_limit, (int, float)) and raw_limit > 0:
            limit = min(int(raw_limit), 100)
        elif isinstance(raw_limit, str) and raw_limit.isdigit():
            limit = min(int(raw_limit), 100)

        notes = await asyncio.to_thread(store.list_notes, limit, user)
        if not notes:
            return "No notes found. Use add_note to create one!"

        lines: list[str] = []
        for note in notes:
            line = f"#{note['id']} [{note['created_at']}] {note['title']}"
            if note.get("tags"):
                line += f" (tags: {note['tags']})"
            line += f"\n    {note['content']}"
            lines.append(line)
        return f"Found {len(notes)} notes:\n\n" + "\n\n".join(lines)

    async def search_notes(args: dict[str, Any], user: str) -> str:
        query = string_arg(args, "query")
        if not query:
            raise ToolError("query required")
        notes = await asyncio.to_thread(store.search_notes, query, user)
        if not notes:
            return f"No notes matching {query!r}"
        lines = [f"#{note['id']}: {note['title']} — {note['content']}" for note in notes]
        return f"Found {len(notes)} notes matching {query!r}:\n" + "\n".join(lines)

    app = create_mcp_app(
        server_name="notes-server",
        tools=TOOLS,
        handlers={
            "add_note": add_note,
            "list_notes": list_notes,
            "search_notes": search_notes,
        },
        health_extra=lambda: {"notes_count": store.count()},
    )
    app.state.notes_store = store
    return app
