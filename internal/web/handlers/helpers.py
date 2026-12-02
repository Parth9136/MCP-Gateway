"""Shared helpers for request handlers."""

from __future__ import annotations

from fastapi import Request


def username(request: Request) -> str:
    return getattr(request.state, "username", "") or ""


def client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for", "")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"
