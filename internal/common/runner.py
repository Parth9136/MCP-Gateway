"""Run an ASGI app on its own port in a background thread.

The Go project starts every MCP server with a goroutine. Python's equivalent is
a daemon thread running one uvicorn server per port, which keeps the single
``python -m cmd.server.main`` startup experience.
"""

from __future__ import annotations

import logging
import threading
import time

import uvicorn
from fastapi import FastAPI

log = logging.getLogger(__name__)


class ThreadedUvicorn:
    def __init__(self, app: FastAPI, port: int, host: str = "0.0.0.0", name: str | None = None) -> None:
        self.port = port
        self._config = uvicorn.Config(
            app,
            host=host,
            port=port,
            log_level="warning",
            access_log=False,
        )
        self._server = uvicorn.Server(self._config)
        self._thread = threading.Thread(
            target=self._server.run,
            name=name or f"uvicorn-{port}",
            daemon=True,
        )

    def start(self, timeout: float = 10.0) -> "ThreadedUvicorn":
        self._thread.start()
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self._server.started:
                return self
            if not self._thread.is_alive():
                break
            time.sleep(0.02)
        if not self._server.started:
            raise RuntimeError(f"server on port {self.port} failed to start")
        return self

    def stop(self) -> None:
        self._server.should_exit = True
        self._thread.join(timeout=5)
