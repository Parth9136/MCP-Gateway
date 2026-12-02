"""Low-level OpenAI-compatible chat completion call."""

from __future__ import annotations

from typing import Any

import httpx


class LLMError(Exception):
    def __init__(self, message: str, retryable: bool = False) -> None:
        super().__init__(message)
        self.retryable = retryable


async def call_model(
    *,
    api_key: str,
    base_url: str,
    model: str,
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]] | None = None,
    timeout: float = 30.0,
) -> dict[str, Any]:
    payload: dict[str, Any] = {"model": model, "messages": messages}
    if tools:
        payload["tools"] = tools

    async with httpx.AsyncClient(timeout=timeout) as client:
        try:
            response = await client.post(
                base_url,
                json=payload,
                headers={
                    "Content-Type": "application/json",
                    "Authorization": f"Bearer {api_key}",
                },
            )
        except httpx.HTTPError as exc:
            raise LLMError(str(exc), retryable=True) from exc

    try:
        data = response.json()
    except ValueError:
        raise LLMError(f"invalid JSON (HTTP {response.status_code})", retryable=True) from None

    if response.status_code == 200 and not data.get("error") and data.get("choices"):
        return data

    message = ""
    error = data.get("error")
    if isinstance(error, dict):
        message = str(error.get("message") or "")
    if not message:
        message = response.text[:300] or f"HTTP {response.status_code}"

    lowered = message.lower()
    model_problem = "model" in lowered and any(
        marker in lowered
        for marker in ("not found", "decommission", "does not exist", "invalid model")
    )
    retryable = (
        response.status_code in (429, 403, 404)
        or response.status_code >= 500
        or model_problem
    )
    raise LLMError(message, retryable=retryable)
