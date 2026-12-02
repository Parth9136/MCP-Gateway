"""AI manager: plans, calls the LLM, executes tools and synthesizes answers."""

from __future__ import annotations

import json
import logging
import re
from typing import Any, Awaitable, Callable

from internal.common.config import DEFAULT_BASE_URL, DEFAULT_MODELS
from internal.common.models import ToolStep
from internal.common.utils import truncate

from .llm import LLMError, call_model
from .memory import MemoryEntry, MemoryStore
from .planner import Planner
from .prompt import PromptBuilder
from .tool_executor import ToolCallResult, tool_defs

log = logging.getLogger(__name__)

ToolCaller = Callable[[str, dict[str, Any]], Awaitable[str]]

_DOC_PATTERN = re.compile(r"([a-z0-9_().-]+\.(?:pdf|txt|md|csv|json|docx))", re.IGNORECASE)
_THINK_PATTERN = re.compile(r"<think>.*?</think>\s*", re.DOTALL)


class AIManager:
    def __init__(
        self,
        api_key: str,
        models: list[str] | None = None,
        base_url: str = DEFAULT_BASE_URL,
    ) -> None:
        self._api_key = api_key
        self._models = list(models or DEFAULT_MODELS)
        self._base_url = base_url
        self.memory = MemoryStore(200)
        self._prompt = PromptBuilder()
        self._planner = Planner()

    # ------------------------------------------------------------------ LLM
    async def _call_llm(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        failures: list[str] = []
        for model in self._models:
            try:
                return await call_model(
                    api_key=self._api_key,
                    base_url=self._base_url,
                    model=model,
                    messages=messages,
                    tools=tools,
                )
            except LLMError as exc:
                failures.append(f"{model}: {exc}")
                if exc.retryable:
                    continue
                raise
        raise LLMError("all models failed: " + "; ".join(failures), retryable=False)

    def strip_think(self, text: str) -> str:
        return _THINK_PATTERN.sub("", text or "").strip()

    # ------------------------------------------------------------- one-shot
    async def decide_action(
        self,
        user_message: str,
        history: list[dict[str, str]],
    ) -> ToolCallResult:
        memories = ""
        entries = self.memory.query_relevant(user_message, 3)
        if entries:
            parts = []
            for index, entry in enumerate(entries, start=1):
                parts.append(
                    f"Past interaction {index}:\n"
                    f"  User asked: {entry.query}\n"
                    f"  I answered: {truncate(entry.answer, 200)}\n"
                    f"  Tools used: {', '.join(entry.tools_used)}"
                )
            memories = "Here are relevant past conversations for context:\n\n" + "\n\n".join(parts)

        messages: list[dict[str, Any]] = [
            {"role": "system", "content": self._prompt.system(memories)}
        ]
        messages.extend(_history_messages(history))
        messages.append({"role": "user", "content": user_message})

        data = await self._call_llm(messages, tool_defs())
        message = data["choices"][0].get("message", {})
        tool_calls = message.get("tool_calls") or []
        if tool_calls:
            call = tool_calls[0]
            function = call.get("function") or {}
            return ToolCallResult(
                needs_tool=True,
                tool_name=str(function.get("name") or ""),
                arguments=_parse_arguments(function.get("arguments")),
                tool_call_id=str(call.get("id") or ""),
            )
        return ToolCallResult(
            needs_tool=False,
            direct_answer=self.strip_think(message.get("content") or ""),
        )

    async def synthesize_answer(
        self,
        user_message: str,
        tool_name: str,
        tool_call_id: str,
        tool_result: str,
    ) -> str:
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": self._prompt.system()},
            {"role": "user", "content": user_message},
            {
                "role": "assistant",
                "tool_calls": [
                    {
                        "id": tool_call_id,
                        "type": "function",
                        "function": {"name": tool_name, "arguments": "{}"},
                    }
                ],
            },
            {"role": "tool", "tool_call_id": tool_call_id, "content": tool_result},
        ]
        try:
            data = await self._call_llm(messages)
        except LLMError:
            return tool_result
        return self.strip_think(data["choices"][0].get("message", {}).get("content") or "")

    # ------------------------------------------------------------ agent loop
    async def run_agent(
        self,
        user_message: str,
        history: list[dict[str, str]],
        call_tool: ToolCaller,
        max_steps: int = 5,
    ) -> tuple[str, list[ToolStep]]:
        plan = self._planner.create_plan(user_message)
        plan_guide = ""
        if plan:
            lines = [
                f"  {index}. {step.description} (use tool: {step.tool_name})"
                for index, step in enumerate(plan, start=1)
            ]
            plan_guide = (
                "Suggested execution plan:\n"
                + "\n".join(lines)
                + "\nFollow this plan unless the user requests something different.\n"
            )

        messages: list[dict[str, Any]] = [
            {"role": "system", "content": self._prompt.system(plan_guide)}
        ]
        messages.extend(_history_messages(history))
        messages.append({"role": "user", "content": user_message})

        steps: list[ToolStep] = []

        # If the user clearly names a document, skip the guessing step.
        doc_match = _DOC_PATTERN.search(user_message)
        if doc_match:
            args = {"question": user_message, "document_name": doc_match.group(1)}
            result = await _safe_call_tool(call_tool, "ask_document", args)
            steps.append(ToolStep("ask_document", args, result))
            messages.extend(
                [
                    {
                        "role": "assistant",
                        "tool_calls": [
                            {
                                "id": "forced_doc",
                                "type": "function",
                                "function": {"name": "ask_document", "arguments": "{}"},
                            }
                        ],
                    },
                    {"role": "tool", "tool_call_id": "forced_doc", "content": result},
                    {
                        "role": "system",
                        "content": "Answer using only the retrieved passages above.",
                    },
                ]
            )

        for step_index in range(max_steps):
            data = await self._call_llm(messages, tool_defs())
            message = data["choices"][0].get("message", {})
            tool_calls = message.get("tool_calls") or []

            if not tool_calls:
                answer = self.strip_think(message.get("content") or "")
                if steps and not answer.strip():
                    answer = steps[-1].result
                return answer, steps

            # One assistant message can contain several tool calls.
            messages.append(
                {
                    "role": "assistant",
                    "content": message.get("content") or "",
                    "tool_calls": tool_calls,
                }
            )
            for call in tool_calls:
                function = call.get("function") or {}
                name = str(function.get("name") or "")
                args = _parse_arguments(function.get("arguments"))
                result = await _safe_call_tool(call_tool, name, args)
                steps.append(ToolStep(name, args, result))
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": str(call.get("id") or ""),
                        "content": result,
                    }
                )

        # Ran out of steps: ask for a final summary.
        messages.append(
            {
                "role": "user",
                "content": "Summarize all gathered information into a final answer.",
            }
        )
        try:
            data = await self._call_llm(messages)
            answer = self.strip_think(data["choices"][0].get("message", {}).get("content") or "")
        except LLMError:
            answer = "\n".join(step.result for step in steps)
        return answer, steps


def _history_messages(history: list[dict[str, str]]) -> list[dict[str, Any]]:
    messages: list[dict[str, Any]] = []
    for item in history:
        role = item.get("role") or "user"
        if role == "ai":
            role = "assistant"
        messages.append({"role": role, "content": item.get("content") or ""})
    return messages


def _parse_arguments(raw: Any) -> dict[str, Any]:
    if isinstance(raw, dict):
        return raw
    if not isinstance(raw, str) or not raw.strip():
        return {}
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError:
        return {}
    return parsed if isinstance(parsed, dict) else {}


async def _safe_call_tool(call_tool: ToolCaller, name: str, args: dict[str, Any]) -> str:
    try:
        return await call_tool(name, args)
    except Exception as exc:  # tools must never crash the agent
        return f"Error calling tool: {exc}"
