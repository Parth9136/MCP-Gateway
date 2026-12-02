"""Gateway facade: owns the registry and forwards tool calls."""

from __future__ import annotations

from typing import Any

from internal.common.config import Config

from .forwarder import ForwardResult, forward_tool_call
from .registry import Registry


class Gateway:
    def __init__(self, cfg: Config) -> None:
        self.registry = Registry(cfg)

    async def forward_tool_call(self, request: dict[str, Any]) -> ForwardResult:
        return await forward_tool_call(self, request)
