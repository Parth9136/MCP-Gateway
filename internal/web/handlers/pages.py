"""Dashboard and chat page routes."""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse

router = APIRouter()

TEMPLATES = Path(__file__).parent / "templates"


def _page(name: str) -> str:
    return (TEMPLATES / name).read_text(encoding="utf-8")


@router.get("/", response_class=HTMLResponse, include_in_schema=False)
async def dashboard() -> HTMLResponse:
    return HTMLResponse(_page("dashboard.html"))


@router.get("/chat", response_class=HTMLResponse, include_in_schema=False)
async def chat_page() -> HTMLResponse:
    return HTMLResponse(_page("chatui.html"))


@router.get("/health")
async def health(request: Request) -> dict:
    gateway = request.app.state.gateway
    return {
        "status": "healthy",
        "servers": gateway.registry.server_count(),
        "tools": len(gateway.registry.list_tools()),
        "auth_enabled": request.app.state.auth is not None,
        "ai_enabled": request.app.state.brain is not None,
    }
