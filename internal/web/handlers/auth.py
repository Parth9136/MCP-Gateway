"""Signup and login endpoints."""

from __future__ import annotations

import asyncio

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from internal.auth.auth import AuthError

from .helpers import client_ip

router = APIRouter()


class SignupRequest(BaseModel):
    username: str
    email: str
    password: str


class LoginRequest(BaseModel):
    username: str
    password: str


@router.post("/api/auth/signup", status_code=201)
async def signup(body: SignupRequest, request: Request) -> dict:
    authenticator = request.app.state.auth
    if authenticator is None:
        raise HTTPException(503, "auth not configured")
    if not request.app.state.auth_limiter.allow(client_ip(request)):
        raise HTTPException(429, "too many requests")

    try:
        token = await asyncio.to_thread(
            authenticator.signup, body.username, body.email, body.password
        )
    except AuthError as exc:
        raise HTTPException(409, str(exc)) from exc
    return {"token": token, "username": body.username}


@router.post("/api/auth/login")
async def login(body: LoginRequest, request: Request) -> dict:
    authenticator = request.app.state.auth
    if authenticator is None:
        raise HTTPException(503, "auth not configured")
    if not request.app.state.auth_limiter.allow(client_ip(request)):
        raise HTTPException(429, "too many requests")

    try:
        token = await asyncio.to_thread(authenticator.login, body.username, body.password)
    except AuthError as exc:
        raise HTTPException(401, str(exc)) from exc
    return {"token": token, "username": body.username}
