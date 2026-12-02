"""Start the MCP servers, the gateway and the web UI in a single process.

Usage::

    python -m gateway.main
    python -m gateway.main --config config.yaml --host 0.0.0.0

Every MCP server runs on its own port in a background thread (the Python
equivalent of the Go project's goroutines), while the gateway itself listens
on ``gateway.port`` (default 8080).
"""

from __future__ import annotations

import argparse
import logging
import os
import sys
from pathlib import Path
from urllib.parse import urlparse

import uvicorn
from dotenv import load_dotenv

from internal.ai.manager import AIManager
from internal.auth.auth import Auth
from internal.common.config import Config, ConfigError, load_config
from internal.common.logger import RequestLogger
from internal.common.runner import ThreadedUvicorn
from internal.mcp.gateway import Gateway
from internal.storage.chat import ChatStore
from internal.web.server import create_app
from servers.catalog import DEFAULT_PORTS, create_server_app

log = logging.getLogger("mcp_gateway")


def _port_from_url(url: str) -> int | None:
    if not url:
        return None
    parsed = urlparse(url)
    if parsed.port:
        return parsed.port
    if parsed.scheme == "https":
        return 443
    if parsed.scheme == "http":
        return 80
    return None


def _start_servers(cfg: Config, data_dir: Path | None) -> list[ThreadedUvicorn]:
    running: list[ThreadedUvicorn] = []
    for server_cfg in cfg.servers:
        if not server_cfg.enabled:
            continue

        app = create_server_app(server_cfg.name, data_dir)
        if app is None:
            log.warning("Unknown server %r in config; skipping", server_cfg.name)
            continue

        port = _port_from_url(server_cfg.url) or DEFAULT_PORTS.get(server_cfg.name)
        if port is None:
            log.warning("No port for server %r; skipping", server_cfg.name)
            continue

        try:
            server = ThreadedUvicorn(
                app, port, host="0.0.0.0", name=f"mcp-{server_cfg.name}"
            ).start()
        except Exception as exc:
            log.error("Failed to start %s on port %s: %s", server_cfg.name, port, exc)
            continue

        running.append(server)
        log.info("  %-10s -> http://localhost:%s", server_cfg.name, port)
    return running


def _build_auth(cfg: Config) -> tuple[Auth | None, ChatStore | None]:
    if not cfg.mongodb.uri:
        log.info("MONGO_URI not set: auth and persistent chat history disabled")
        return None, None

    if not cfg.auth.jwt_secret:
        log.error(
            "JWT_SECRET is required when MONGO_URI is set. "
            "Set it in .env or disable MongoDB."
        )
        raise SystemExit(1)

    try:
        authenticator = Auth(cfg.mongodb.uri, cfg.mongodb.database, cfg.auth.jwt_secret)
        chat_store = ChatStore(authenticator.db)
    except Exception as exc:
        log.warning("MongoDB unavailable (%s); running without auth", exc)
        return None, None

    log.info("MongoDB connected: auth enabled (db=%s)", cfg.mongodb.database)
    return authenticator, chat_store


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Run the MCP Gateway and all MCP servers.")
    parser.add_argument("--config", default="config.yaml", help="Path to config.yaml")
    parser.add_argument("--host", default="0.0.0.0", help="Gateway bind address")
    parser.add_argument(
        "--log-level",
        default=os.getenv("LOG_LEVEL", "INFO"),
        help="DEBUG, INFO, WARNING, ERROR",
    )
    args = parser.parse_args(argv)

    load_dotenv()
    logging.basicConfig(
        level=getattr(logging, str(args.log_level).upper(), logging.INFO),
        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
        datefmt="%H:%M:%S",
    )

    try:
        cfg = load_config(args.config)
    except ConfigError as exc:
        log.error("Configuration error: %s", exc)
        raise SystemExit(1) from exc

    print("=" * 60)
    print(f"  {cfg.gateway.name} (Python)")
    print("=" * 60)

    authenticator, chat_store = _build_auth(cfg)

    brain: AIManager | None = None
    if cfg.llm.api_key:
        brain = AIManager(cfg.llm.api_key, cfg.llm.models, cfg.llm.base_url)
        log.info("AI enabled (models: %s)", ", ".join(cfg.llm.models))
    else:
        log.warning("GROQ_API_KEY not set: /api/chat is disabled")

    data_dir = os.getenv("DATA_DIR")
    running = _start_servers(cfg, Path(data_dir) if data_dir else None)

    logger = RequestLogger(1000)
    gateway = Gateway(cfg)
    app = create_app(cfg, gateway, logger, brain, authenticator, chat_store)

    print("-" * 60)
    print(f"  Dashboard : http://localhost:{cfg.gateway.port}/")
    print(f"  Chat UI   : http://localhost:{cfg.gateway.port}/chat")
    print(f"  API docs  : http://localhost:{cfg.gateway.port}/docs")
    print(f"  MCP       : POST http://localhost:{cfg.gateway.port}/mcp/message")
    print(f"  Servers   : {len(running)} running")
    print(f"  Auth      : {'enabled' if authenticator else 'disabled'}")
    print(f"  AI        : {'enabled' if brain else 'disabled'}")
    print("=" * 60)

    try:
        uvicorn.run(
            app,
            host=args.host,
            port=cfg.gateway.port,
            log_level=str(args.log_level).lower(),
        )
    finally:
        for server in running:
            server.stop()


if __name__ == "__main__":
    main()
