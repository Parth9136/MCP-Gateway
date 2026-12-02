"""In-memory request log and usage statistics.

Used when MongoDB is not configured. When auth is enabled the same records are
also written to MongoDB by ``internal.auth.Auth``.
"""

from __future__ import annotations

import threading
from collections import deque
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from .utils import iso_utc, utcnow


@dataclass(slots=True)
class RequestLog:
    id: int
    timestamp: datetime
    method: str
    tool_name: str
    server_name: str
    username: str
    latency_ms: float
    status: str
    error: str = ""

    def to_dict(self) -> dict[str, Any]:
        data: dict[str, Any] = {
            "id": self.id,
            "timestamp": iso_utc(self.timestamp),
            "method": self.method,
            "tool_name": self.tool_name,
            "server_name": self.server_name,
            "username": self.username,
            "latency_ms": round(self.latency_ms, 2),
            "status": self.status,
        }
        if self.error:
            data["error"] = self.error
        return data


class RequestLogger:
    """Thread-safe, bounded in-memory logger."""

    def __init__(self, max_logs: int = 1000) -> None:
        self._logs: deque[RequestLog] = deque(maxlen=max_logs)
        self._lock = threading.Lock()
        self._next_id = 1

    def log(
        self,
        method: str,
        tool_name: str = "",
        server_name: str = "",
        username: str = "",
        status: str = "success",
        error: str = "",
        latency_ms: float = 0.0,
    ) -> None:
        with self._lock:
            entry = RequestLog(
                id=self._next_id,
                timestamp=utcnow(),
                method=method,
                tool_name=tool_name,
                server_name=server_name,
                username=username,
                latency_ms=latency_ms,
                status=status,
                error=error,
            )
            self._next_id += 1
            self._logs.append(entry)

    def recent(self, limit: int, username: str = "") -> list[dict[str, Any]]:
        with self._lock:
            entries = list(self._logs)
        result: list[dict[str, Any]] = []
        for entry in reversed(entries):
            if username and entry.username != username:
                continue
            result.append(entry.to_dict())
            if len(result) >= limit:
                break
        return result

    def stats(self, username: str = "") -> dict[str, Any]:
        with self._lock:
            entries = list(self._logs)

        stats: dict[str, Any] = {
            "total_requests": 0,
            "success_count": 0,
            "error_count": 0,
            "avg_latency_ms": 0,
            "requests_by_tool": {},
            "requests_by_server": {},
        }
        total_latency = 0.0
        for entry in entries:
            if username and entry.username != username:
                continue
            stats["total_requests"] += 1
            if entry.status == "success":
                stats["success_count"] += 1
            else:
                stats["error_count"] += 1
            total_latency += entry.latency_ms
            if entry.tool_name:
                by_tool = stats["requests_by_tool"]
                by_tool[entry.tool_name] = by_tool.get(entry.tool_name, 0) + 1
            if entry.server_name:
                by_server = stats["requests_by_server"]
                by_server[entry.server_name] = by_server.get(entry.server_name, 0) + 1

        if stats["total_requests"]:
            stats["avg_latency_ms"] = round(total_latency / stats["total_requests"], 2)
        return stats
