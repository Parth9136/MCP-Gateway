"""Chat endpoint and session management."""

from __future__ import annotations

import asyncio
import time
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from internal.ai.llm import LLMError
from internal.ai.memory import MemoryEntry
from internal.common.models import ChatMessage
from internal.mcp.forwarder import ForwardError

from .helpers import username

router = APIRouter()

MAX_MESSAGE_LENGTH = 10_000


class ChatRequest(BaseModel):
    message: str
    session_id: str


class CreateSessionRequest(BaseModel):
    title: str = ""


@router.post("/api/chat")
async def chat(body: ChatRequest, request: Request) -> dict:
    state = request.app.state
    brain = state.brain
    if brain is None:
        raise HTTPException(503, "AI not configured (set GROQ_API_KEY)")

    message = body.message
    session_id = body.session_id
    if not message or not session_id:
        raise HTTPException(400, "message and session_id required")
    if len(message) > MAX_MESSAGE_LENGTH:
        raise HTTPException(400, "message too long")

    start = time.perf_counter()
    user = username(request)
    chat_store = state.chat_store
    history: list[dict[str, str]] = []

    if chat_store is not None:
        session = await asyncio.to_thread(chat_store.get_session, session_id, user)
        if session is None:
            raise HTTPException(403, "session not found")
        await asyncio.to_thread(chat_store.add_message, session_id, "user", message, None)

        if session.title == "New Chat":
            title = message[:50] + ("..." if len(message) > 50 else "")
            await asyncio.to_thread(chat_store.update_session_title, session_id, user, title)

        messages = await asyncio.to_thread(chat_store.get_recent_messages, session_id, 10)
        # get_recent_messages already includes the message we just stored.
        if messages and messages[-1].role == "user" and messages[-1].content == message:
            messages = messages[:-1]
        history = [{"role": item.role, "content": item.content} for item in messages]
    else:
        in_memory = state.mem_history.get(session_id, [])
        history = [{"role": item.role, "content": item.content} for item in in_memory]
        in_memory.append(ChatMessage(role="user", content=message))
        state.mem_history[session_id] = in_memory[-20:]

    async def call_tool(tool_name: str, arguments: dict[str, Any]) -> str:
        call_request: dict[str, Any] = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": tool_name, "arguments": arguments},
        }
        if user:
            call_request["params"]["_user"] = user
        try:
            result = await state.gateway.forward_tool_call(call_request)
        except ForwardError as exc:
            raise RuntimeError(str(exc)) from exc
        return _extract_tool_text(result.response)

    try:
        answer, steps = await brain.run_agent(message, history, call_tool)
    except LLMError as exc:
        latency_ms = (time.perf_counter() - start) * 1000
        state.logger.log("chat", "", "", user, "error", str(exc), latency_ms)
        if state.auth is not None:
            await asyncio.to_thread(
                state.auth.log_request, user, "chat", "", "", "error", str(exc), latency_ms
            )
        raise HTTPException(502, f"AI error: {exc}") from exc

    latency_ms = (time.perf_counter() - start) * 1000
    tools_used = [step.tool_name for step in steps]

    for step in steps:
        state.logger.log("agent", step.tool_name, "", user, "success", "", 0.0)
        if state.auth is not None:
            await asyncio.to_thread(
                state.auth.log_request, user, "agent", step.tool_name, "", "success", "", 0.0
            )

    brain.memory.save(
        MemoryEntry(query=message, answer=answer, tools_used=list(tools_used))
    )

    meta = {
        "tools": tools_used,
        "latency": round(latency_ms, 2),
        "steps": [step.to_dict() for step in steps],
    }
    if chat_store is not None:
        await asyncio.to_thread(chat_store.add_message, session_id, "ai", answer, meta)
    else:
        in_memory = state.mem_history.setdefault(session_id, [])
        in_memory.append(ChatMessage(role="assistant", content=answer, meta=meta))
        if len(in_memory) > 20:
            state.mem_history[session_id] = in_memory[-20:]

    state.logger.log("chat", "", "", user, "success", "", latency_ms)
    if state.auth is not None:
        await asyncio.to_thread(
            state.auth.log_request, user, "chat", "", "", "success", "", latency_ms
        )

    return {
        "answer": answer,
        "steps": [step.to_dict() for step in steps],
        "tools_used": tools_used,
        "latency_ms": round(latency_ms, 2),
    }


@router.get("/api/chat/sessions")
async def list_sessions(request: Request) -> dict:
    chat_store = request.app.state.chat_store
    if chat_store is None:
        return {"sessions": [], "count": 0}
    sessions = await asyncio.to_thread(chat_store.list_sessions, username(request))
    return {"sessions": [session.to_dict() for session in sessions], "count": len(sessions)}


@router.post("/api/chat/sessions", status_code=201)
async def create_session(body: CreateSessionRequest, request: Request) -> dict:
    chat_store = request.app.state.chat_store
    title = body.title or "New Chat"
    if chat_store is None:
        return {"id": f"local-{int(time.time() * 1000)}", "title": title}
    session = await asyncio.to_thread(chat_store.create_session, username(request), title)
    return session.to_dict()


@router.delete("/api/chat/sessions/{session_id}")
async def delete_session(session_id: str, request: Request) -> dict:
    chat_store = request.app.state.chat_store
    if chat_store is None:
        return {"status": "deleted"}
    deleted = await asyncio.to_thread(
        chat_store.delete_session, session_id, username(request)
    )
    if not deleted:
        raise HTTPException(404, "session not found")
    return {"status": "deleted"}


@router.get("/api/chat/sessions/{session_id}/messages")
async def get_messages(session_id: str, request: Request) -> dict:
    chat_store = request.app.state.chat_store
    if chat_store is None:
        return {"messages": [], "count": 0}
    user = username(request)
    session = await asyncio.to_thread(chat_store.get_session, session_id, user)
    if session is None:
        raise HTTPException(404, "session not found")
    messages = await asyncio.to_thread(chat_store.get_messages, session_id)
    return {"messages": [message.to_dict() for message in messages], "count": len(messages)}


def _extract_tool_text(response: Any) -> str:
    if not isinstance(response, dict):
        return ""
    result = response.get("result")
    if not isinstance(result, dict):
        return ""
    content = result.get("content")
    if isinstance(content, str):
        return content
    if not isinstance(content, list):
        return ""
    return "".join(
        str(item.get("text") or "")
        for item in content
        if isinstance(item, dict)
    )
