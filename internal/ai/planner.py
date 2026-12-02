"""Tiny rule-based planner that hints multi-tool questions to the LLM."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(slots=True)
class PlanStep:
    description: str
    tool_name: str
    priority: int = 1


class Planner:
    def __init__(self) -> None:
        self._patterns: dict[str, list[PlanStep]] = {
            "weather+news": [
                PlanStep("Fetch weather data", "get_weather", 1),
                PlanStep("Fetch news headlines", "get_top_news", 2),
            ],
            "github+weather": [
                PlanStep("Fetch GitHub profile", "get_user", 1),
                PlanStep("Fetch weather data", "get_weather", 2),
            ],
        }

    def create_plan(self, user_message: str) -> list[PlanStep]:
        text = user_message.lower()
        has_weather = any(word in text for word in ("weather", "temperature", "forecast"))
        has_news = any(word in text for word in ("news", "headline", "happening"))
        has_github = any(word in text for word in ("github", "git", "repo"))
        has_crypto = any(word in text for word in ("bitcoin", "crypto", "ethereum"))
        has_search = any(word in text for word in ("search", "find", "look up"))
        has_wiki = any(word in text for word in ("wikipedia", "who is", "what is"))

        if has_weather and has_news:
            return self._patterns["weather+news"]
        if has_github and has_weather:
            return self._patterns["github+weather"]
        if has_crypto and has_search:
            return [
                PlanStep("Fetch cryptocurrency price", "get_crypto_price", 1),
                PlanStep("Search for additional context", "web_search", 2),
            ]
        if has_wiki and has_news:
            return [
                PlanStep("Get Wikipedia summary", "wikipedia_summary", 1),
                PlanStep("Fetch related news", "search_news", 2),
            ]
        return []
