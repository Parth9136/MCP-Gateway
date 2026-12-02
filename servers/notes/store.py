"""SQLite-backed note storage for the notes MCP server."""

from __future__ import annotations

import sqlite3
import threading
from pathlib import Path
from typing import Any


class NotesStore:
    def __init__(self, db_path: str | Path) -> None:
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(str(db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS notes (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    title TEXT NOT NULL,
                    content TEXT NOT NULL,
                    tags TEXT DEFAULT '',
                    username TEXT DEFAULT '',
                    created_at DATETIME DEFAULT CURRENT_TIMESTAMP
                )
                """
            )
            self._conn.commit()

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def count(self) -> int:
        with self._lock:
            row = self._conn.execute("SELECT COUNT(*) AS count FROM notes").fetchone()
        return int(row["count"]) if row else 0

    def add_note(self, title: str, content: str, tags: str, username: str) -> int:
        with self._lock:
            cursor = self._conn.execute(
                "INSERT INTO notes (title, content, tags, username) VALUES (?, ?, ?, ?)",
                (title, content, tags, username),
            )
            self._conn.commit()
            return int(cursor.lastrowid or 0)

    def list_notes(self, limit: int, username: str) -> list[dict[str, Any]]:
        limit = max(1, min(limit, 100))
        with self._lock:
            if username:
                rows = self._conn.execute(
                    "SELECT id, title, content, tags, created_at FROM notes "
                    "WHERE username = ? ORDER BY created_at DESC LIMIT ?",
                    (username, limit),
                ).fetchall()
            else:
                rows = self._conn.execute(
                    "SELECT id, title, content, tags, created_at FROM notes "
                    "ORDER BY created_at DESC LIMIT ?",
                    (limit,),
                ).fetchall()
        return [dict(row) for row in rows]

    def search_notes(self, query: str, username: str) -> list[dict[str, Any]]:
        term = f"%{query}%"
        with self._lock:
            if username:
                rows = self._conn.execute(
                    "SELECT id, title, content, tags FROM notes "
                    "WHERE username = ? AND (title LIKE ? OR content LIKE ? OR tags LIKE ?)",
                    (username, term, term, term),
                ).fetchall()
            else:
                rows = self._conn.execute(
                    "SELECT id, title, content, tags FROM notes "
                    "WHERE title LIKE ? OR content LIKE ? OR tags LIKE ?",
                    (term, term, term),
                ).fetchall()
        return [dict(row) for row in rows]
