"""In-memory semantic-ish memory: keyword overlap search over past chats."""

from __future__ import annotations

import re
import threading
from dataclasses import dataclass, field
from datetime import datetime

from internal.common.utils import utcnow

_WORD_RE = re.compile(r"[^\W_]+", re.UNICODE)


@dataclass(slots=True)
class MemoryEntry:
    query: str
    answer: str
    tools_used: list[str] = field(default_factory=list)
    timestamp: datetime = field(default_factory=utcnow)


class MemoryStore:
    def __init__(self, max_size: int = 200) -> None:
        self._entries: list[MemoryEntry] = []
        self._max_size = max_size
        self._lock = threading.Lock()

    def save(self, entry: MemoryEntry) -> None:
        entry.timestamp = utcnow()
        with self._lock:
            self._entries.append(entry)
            if len(self._entries) > self._max_size:
                self._entries = self._entries[-self._max_size :]

    def query_relevant(self, query: str, limit: int) -> list[MemoryEntry]:
        query_words = tokenize(query)
        with self._lock:
            entries = list(self._entries)

        scored: list[tuple[int, MemoryEntry]] = []
        for entry in entries:
            entry_words = set(tokenize(f"{entry.query} {entry.answer}"))
            score = sum(1 for word in query_words if word in entry_words)
            if score:
                scored.append((score, entry))

        scored.sort(key=lambda item: item[0], reverse=True)
        return [entry for _, entry in scored[:limit]]


def tokenize(text: str) -> list[str]:
    return [word for word in _WORD_RE.findall(text.lower()) if len(word) > 2]
