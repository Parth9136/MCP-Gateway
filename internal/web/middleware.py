"""HTTP middleware: request logging, JWT auth and CORS."""

from __future__ import annotations

import logging
import time

from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.responses import Response

from internal.auth.auth import AuthError

log = logging.getLogger("mcp_gateway.http")

PUBLIC_PATHS = {
    "/",
    "/chat",
    "/health",
    "/api/auth/signup",
    "/api/auth/login",
    "/docs",
    "/openapi.json",
    "/redoc",
    "/favicon.ico",
}


class LoggingMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        start = time.perf_counter()
        log.info("-> %s %s", request.method, request.url.path)
        response = await call_next(request)
        elapsed_ms = (time.perf_counter() - start) * 1000
        log.info("<- %s %s (%.1fms)", request.method, request.url.path, elapsed_ms)
        return response


class AuthMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        if request.method == "OPTIONS":
            return await call_next(request)

        path = request.url.path
        if path in PUBLIC_PATHS or path.startswith("/static"):
            return await call_next(request)

        authenticator = request.app.state.auth
        if authenticator is None:
            return await call_next(request)

        header = request.headers.get("authorization", "")
        if not header.startswith("Bearer ") or len(header) <= 7:
            return JSONResponse({"error": "missing or invalid token"}, status_code=401)

        try:
            username = authenticator.validate_token(header[7:])
        except AuthError:
            return JSONResponse({"error": "invalid or expired token"}, status_code=401)

        request.state.username = username
        return await call_next(request)
