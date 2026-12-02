"""FastAPI application factory."""

from __future__ import annotations

import asyncio
import contextlib
import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from internal.ai.manager import AIManager
from internal.auth.auth import Auth
from internal.common.config import Config
from internal.common.logger import RequestLogger
from internal.mcp.gateway import Gateway
from internal.mcp.health import start_health_checker
from internal.storage.chat import ChatStore

from .handlers import admin, auth as auth_handlers, chat, mcp as mcp_handlers, pages, upload
from .middleware import AuthMiddleware, LoggingMiddleware
from .ratelimit import RateLimiter

STATIC_DIR = Path(__file__).parent / "static"


def create_app(
    cfg: Config,
    gateway: Gateway,
    logger: RequestLogger,
    brain: AIManager | None,
    authenticator: Auth | None,
    chat_store: ChatStore | None,
) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        task = start_health_checker(gateway, interval=10.0)
        try:
            yield
        finally:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
            if authenticator is not None:
                authenticator.close()

    app = FastAPI(
        title=cfg.gateway.name,
        version="1.0.0",
        description="MCP Gateway with an AI agent, tool routing, auth and a dashboard.",
        lifespan=lifespan,
    )

    app.state.cfg = cfg
    app.state.gateway = gateway
    app.state.logger = logger
    app.state.brain = brain
    app.state.auth = authenticator
    app.state.chat_store = chat_store
    app.state.mem_history = {}
    app.state.auth_limiter = RateLimiter(window_seconds=60.0, max_attempts=10)

    for router in (
        pages.router,
        auth_handlers.router,
        admin.router,
        mcp_handlers.router,
        chat.router,
        upload.router,
    ):
        app.include_router(router)

    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

    @app.exception_handler(HTTPException)
    async def http_error_handler(request: Request, exc: HTTPException) -> JSONResponse:
        return JSONResponse({"error": exc.detail}, status_code=exc.status_code)

    @app.exception_handler(RequestValidationError)
    async def validation_error_handler(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        return JSONResponse({"error": "invalid request body"}, status_code=400)

    # Middleware runs in reverse add order: CORS -> auth -> logging -> routes.
    app.add_middleware(LoggingMiddleware)
    app.add_middleware(AuthMiddleware)

    origins = _allowed_origins()
    app.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    return app


def _allowed_origins() -> list[str]:
    raw = os.getenv("ALLOWED_ORIGINS", "")
    if raw.strip() == "*":
        return ["*"]
    if raw.strip():
        return [origin.strip() for origin in raw.split(",") if origin.strip()]
    return ["http://localhost:8080", "http://127.0.0.1:8080"]
