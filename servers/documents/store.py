"""SQLite-backed document knowledge base with simple keyword retrieval."""

from __future__ import annotations

import math
import re
import sqlite3
import threading
from collections import Counter
from pathlib import Path
from typing import Any

_WORD_RE = re.compile(r"[^\W_]+", re.UNICODE)

STOPWORDS = {
    "the", "and", "for", "are", "but", "not", "you", "all", "any", "can", "had",
    "her", "was", "one", "our", "out", "day", "get", "has", "him", "his", "how",
    "man", "new", "now", "old", "see", "two", "way", "who", "boy", "did", "its",
    "let", "put", "say", "she", "too", "use", "that", "with", "have", "this",
    "will", "your", "from", "they", "know", "want", "been", "good", "much",
    "some", "time", "very", "when", "come", "here", "just", "like", "long",
    "make", "many", "more", "only", "over", "such", "take", "than", "them",
    "well", "were", "what", "which", "while", "would", "there", "their", "about",
    "into", "could", "other", "these", "those", "then", "also", "does", "doing",
    "document", "documents", "tell", "according", "please",
}


def tokenize(text: str, *, document: bool = False) -> list[str]:
    words = [word.lower() for word in _WORD_RE.findall(text)]
    if document:
        return [word for word in words if len(word) > 2]
    return [word for word in words if len(word) > 1 and word not in STOPWORDS]


def chunk_text(text: str, size: int = 1200, overlap: int = 200) -> list[str]:
    cleaned = re.sub(r"[ \t]+", " ", text).strip()
    if not cleaned:
        return []
    chunks: list[str] = []
    start = 0
    while start < len(cleaned):
        end = min(start + size, len(cleaned))
        if end < len(cleaned):
            cut = cleaned.rfind(" ", start + size // 2, end)
            if cut != -1:
                end = cut
        chunk = cleaned[start:end].strip()
        if chunk:
            chunks.append(chunk)
        if end >= len(cleaned):
            break
        start = max(end - overlap, start + 1)
    return chunks


class DocumentStore:
    def __init__(self, db_path: str | Path) -> None:
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(str(db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS documents (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL UNIQUE,
                    content TEXT NOT NULL,
                    created_at DATETIME DEFAULT CURRENT_TIMESTAMP
                )
                """
            )
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS chunks (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    document_id INTEGER NOT NULL,
                    chunk_index INTEGER NOT NULL,
                    text TEXT NOT NULL,
                    FOREIGN KEY (document_id) REFERENCES documents (id)
                )
                """
            )
            self._conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_chunks_document ON chunks (document_id)"
            )
            self._conn.commit()

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def document_count(self) -> int:
        with self._lock:
            row = self._conn.execute(
                "SELECT COUNT(*) AS count FROM documents"
            ).fetchone()
        return int(row["count"]) if row else 0

    def add_document(self, name: str, content: str) -> tuple[int, int]:
        name = name.strip()
        if not name:
            raise ValueError("document name required")
        if not content.strip():
            raise ValueError("document content is empty")

        pieces = chunk_text(content)
        with self._lock:
            existing = self._conn.execute(
                "SELECT id FROM documents WHERE name = ? COLLATE NOCASE", (name,)
            ).fetchone()
            if existing:
                document_id = int(existing["id"])
                self._conn.execute(
                    "UPDATE documents SET content = ?, created_at = CURRENT_TIMESTAMP "
                    "WHERE id = ?",
                    (content, document_id),
                )
                self._conn.execute(
                    "DELETE FROM chunks WHERE document_id = ?", (document_id,)
                )
            else:
                cursor = self._conn.execute(
                    "INSERT INTO documents (name, content) VALUES (?, ?)",
                    (name, content),
                )
                document_id = int(cursor.lastrowid or 0)
            self._conn.executemany(
                "INSERT INTO chunks (document_id, chunk_index, text) VALUES (?, ?, ?)",
                [
                    (document_id, index, piece)
                    for index, piece in enumerate(pieces)
                ],
            )
            self._conn.commit()
        return document_id, len(pieces)

    def list_documents(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT d.id, d.name, d.created_at, d.content,
                       COUNT(c.id) AS chunk_count
                FROM documents d
                LEFT JOIN chunks c ON c.document_id = d.id
                GROUP BY d.id
                ORDER BY d.created_at DESC
                """
            ).fetchall()
        return [
            {
                "id": int(row["id"]),
                "name": row["name"],
                "created_at": row["created_at"],
                "chunk_count": int(row["chunk_count"]),
                "characters": len(row["content"] or ""),
            }
            for row in rows
        ]

    def ask(
        self,
        question: str,
        document_name: str | None = None,
        top_k: int = 3,
    ) -> str:
        with self._lock:
            if document_name:
                rows = self._conn.execute(
                    """
                    SELECT d.name, c.text
                    FROM chunks c
                    JOIN documents d ON d.id = c.document_id
                    WHERE d.name = ? COLLATE NOCASE
                    """,
                    (document_name,),
                ).fetchall()
                if not rows:
                    documents = self.list_documents_locked()
                    names = ", ".join(item["name"] for item in documents) or "none"
                    return (
                        f"No document named {document_name!r}. "
                        f"Uploaded documents: {names}"
                    )
            else:
                rows = self._conn.execute(
                    """
                    SELECT d.name, c.text
                    FROM chunks c
                    JOIN documents d ON d.id = c.document_id
                    """
                ).fetchall()

        if not rows:
            return "No documents have been uploaded yet."

        query_terms = tokenize(question)
        if not query_terms:
            return "Please ask a more specific question about the document."

        documents = [dict(row) for row in rows]
        tokenized = [tokenize(item["text"], document=True) for item in documents]

        document_frequency: Counter[str] = Counter()
        for terms in tokenized:
            for term in set(terms):
                document_frequency[term] += 1

        total = len(documents)
        scored: list[tuple[float, dict[str, Any]]] = []
        for item, terms in zip(documents, tokenized):
            if not terms:
                continue
            frequencies = Counter(terms)
            length_norm = 1.0 / (1.0 + math.log(1 + len(terms) / 100))
            score = 0.0
            for term in query_terms:
                frequency = frequencies.get(term, 0)
                if not frequency:
                    continue
                idf = math.log((total + 1) / (document_frequency[term] + 0.5)) + 1
                score += idf * (frequency / (frequency + 1.2)) * length_norm
            if score > 0:
                scored.append((score, item))

        if not scored:
            source = f" in {document_name}" if document_name else ""
            return f"No relevant passages found{source} for that question."

        scored.sort(key=lambda pair: pair[0], reverse=True)
        passages: list[str] = []
        for index, (_, item) in enumerate(scored[:top_k], start=1):
            text = item["text"]
            if len(text) > 900:
                text = text[:900] + "..."
            passages.append(f"[{index}] From {item['name']}:\n{text}")
        return "Relevant passages:\n\n" + "\n\n".join(passages)

    def list_documents_locked(self) -> list[dict[str, Any]]:
        # Caller already holds the lock. Kept separate to avoid re-entrancy.
        rows = self._conn.execute(
            """
            SELECT d.id, d.name, d.created_at, d.content,
                   COUNT(c.id) AS chunk_count
            FROM documents d
            LEFT JOIN chunks c ON c.document_id = d.id
            GROUP BY d.id
            ORDER BY d.created_at DESC
            """
        ).fetchall()
        return [
            {
                "id": int(row["id"]),
                "name": row["name"],
                "created_at": row["created_at"],
                "chunk_count": int(row["chunk_count"]),
            }
            for row in rows
        ]
