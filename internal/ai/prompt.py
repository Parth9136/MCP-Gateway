"""System prompts for the agent and for answer synthesis."""

from __future__ import annotations

import json
from typing import Any

SYSTEM_PROMPT = """You are a helpful AI assistant with access to real-time tools.

Capabilities: weather forecasts, GitHub data, crypto prices, news, web search, Wikipedia, notes, URL shortener/QR, document Q&A.

TOOL SELECTION RULES:
- Weather questions -> get_weather or get_forecast
- GitHub profiles/repos -> get_user, list_repos, get_repo
- Crypto prices -> get_crypto_price or get_top_cryptos
- Breaking news, current events -> search_news
- Facts about person/place/event -> wikipedia_summary
- Niche queries, real-time stats -> web_search
- Notes -> add_note, list_notes, search_notes
- URLs/QR -> shorten_url, generate_qr
- Documents -> upload_document, ask_document, list_documents

GOLDEN RULES:
1. NEVER answer stats, records, or numbers from memory - always use a tool.
2. NEVER use both search_news AND web_search for the same question - pick one.
3. Resolve pronouns from conversation history before calling a tool.
4. Be concise, factual, and conversational.
5. Strip any <think> tags from responses."""


class PromptBuilder:
    def system(self, memories: str = "") -> str:
        prompt = SYSTEM_PROMPT
        if memories:
            prompt += "\n\n" + memories
        return prompt

    def synthesis(self, user_message: str, results: list[str]) -> str:
        joined = "".join(result + "\n\n" for result in results)
        return (
            "You are an AI assistant that synthesizes tool results into a helpful natural answer.\n"
            "Answer the user's question directly using the data from the tool results.\n"
            "If results include lists, present them as clean bullet points.\n"
            "Combine multiple tool results into ONE coherent answer.\n"
            "Be concise but complete. Aim for 2-6 sentences or a short bulleted list.\n\n"
            f"User asked: {user_message}\n\n"
            f"Tool results:\n{joined}\n"
            "Now write a helpful answer:"
        )

    def retry(self, task: str, tool_name: str, args: dict[str, Any], error: str) -> str:
        return (
            "A tool call failed. Suggest an alternative approach to accomplish the same goal.\n"
            'If no alternative exists, respond with: {"alternative":false}\n'
            'Otherwise respond with JSON: '
            '{"alternative":true,"tool":"tool_name","arguments":{...},"description":"..."}\n\n'
            f"Task: {task}\n"
            f"Tool called: {tool_name}\n"
            f"Arguments: {json.dumps(args)}\n"
            f"Error: {error}"
        )
