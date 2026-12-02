"""Registry of MCP servers and the tools they expose."""

from __future__ import annotations

import threading
from dataclasses import dataclass, field, replace
from datetime import datetime
from typing import Any

from internal.common.config import Config
from internal.common.utils import iso_utc, utcnow

STATUS_ONLINE = "online"
STATUS_OFFLINE = "offline"
STATUS_UNKNOWN = "unknown"


class RegistryError(Exception):
    """Raised when a server or tool cannot be found."""


@dataclass(slots=True)
class Tool:
    name: str
    description: str = ""
    server_name: str = ""
    input_schema: dict[str, Any] = field(default_factory=dict)

    def to_dict(self, include_schema: bool = False) -> dict[str, Any]:
        data: dict[str, Any] = {
            "name": self.name,
            "description": self.description,
            "server_name": self.server_name,
        }
        if include_schema:
            # MCP clients expect camelCase; keep the snake_case alias for the
            # dashboard/API consumers that were written against the Go version.
            data["inputSchema"] = self.input_schema
            data["input_schema"] = self.input_schema
        return data


@dataclass(slots=True)
class ConnectedServer:
    name: str
    url: str
    status: str = STATUS_UNKNOWN
    tools: list[Tool] = field(default_factory=list)
    last_check: datetime | None = None
    latency_ms: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "url": self.url,
            "status": self.status,
            "tools": [tool.to_dict() for tool in self.tools],
            "last_check": iso_utc(self.last_check),
            "latency_ms": round(self.latency_ms, 2),
        }


class Registry:
    """Thread-safe server registry, preserving the order from config.yaml."""

    def __init__(self, cfg: Config) -> None:
        self._lock = threading.RLock()
        self._servers: dict[str, ConnectedServer] = {}
        for server_cfg in cfg.servers:
            if not server_cfg.enabled:
                continue
            self._servers[server_cfg.name] = ConnectedServer(
                name=server_cfg.name,
                url=server_cfg.url.rstrip("/"),
            )

    def servers(self) -> list[ConnectedServer]:
        with self._lock:
            return [replace(server, tools=list(server.tools)) for server in self._servers.values()]

    def list_servers(self) -> list[dict[str, Any]]:
        return [server.to_dict() for server in self.servers()]

    def list_tools(self) -> list[Tool]:
        with self._lock:
            tools: list[Tool] = []
            for server in self._servers.values():
                if server.status == STATUS_ONLINE:
                    tools.extend(server.tools)
            return tools

    def find_server_by_tool(self, tool_name: str) -> ConnectedServer:
        with self._lock:
            for server in self._servers.values():
                for tool in server.tools:
                    if tool.name == tool_name:
                        return replace(server, tools=list(server.tools))
        raise RegistryError(f'no server for tool "{tool_name}"')

    def get_server(self, name: str) -> ConnectedServer:
        with self._lock:
            server = self._servers.get(name)
            if server is None:
                raise RegistryError(f'server "{name}" not found')
            return replace(server, tools=list(server.tools))

    def update_status(
        self,
        name: str,
        status: str,
        tools: list[Tool] | None = None,
        latency_ms: float = 0.0,
    ) -> None:
        with self._lock:
            server = self._servers.get(name)
            if server is None:
                return
            server.status = status
            server.latency_ms = latency_ms
            server.last_check = utcnow()
            if tools is not None:
                server.tools = tools

    def tool_count(self) -> int:
        return len(self.list_tools())

    def server_count(self) -> int:
        with self._lock:
            return len(self._servers)
