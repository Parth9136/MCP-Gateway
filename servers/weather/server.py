"""Weather MCP server: current conditions and a 3-day forecast via wttr.in."""

from __future__ import annotations

from typing import Any
from urllib.parse import quote

import httpx

from servers.internal.mcpcommon import ToolError, create_mcp_app, string_arg, tool

TOOLS = [
    tool(
        "get_weather",
        "Get current real-time weather for any city",
        {"city": {"type": "string", "description": "City name"}},
        ["city"],
    ),
    tool(
        "get_forecast",
        "Get 3-day weather forecast",
        {"city": {"type": "string", "description": "City name"}},
        ["city"],
    ),
]


async def _fetch(city: str) -> dict[str, Any]:
    url = f"https://wttr.in/{quote(city)}?format=j1"
    try:
        async with httpx.AsyncClient(
            timeout=15.0, headers={"User-Agent": "MCP-Gateway/1.0"}
        ) as client:
            response = await client.get(url)
    except httpx.HTTPError as exc:
        raise ToolError(f"weather service unreachable: {exc}") from exc
    if response.status_code != 200:
        raise ToolError(f"weather service returned HTTP {response.status_code}")
    try:
        data = response.json()
    except ValueError as exc:
        raise ToolError(f"no data for {city!r}") from exc
    if not isinstance(data, dict):
        raise ToolError(f"no data for {city!r}")
    return data


async def get_weather(args: dict[str, Any], _user: str) -> str:
    city = string_arg(args, "city")
    if not city:
        raise ToolError("city required")

    data = await _fetch(city)
    current = data.get("current_condition") or []
    if not current:
        raise ToolError(f"no data for {city!r}")

    condition = current[0]
    descriptions = condition.get("weatherDesc") or []
    desc = "Unknown"
    if descriptions and isinstance(descriptions[0], dict):
        desc = str(descriptions[0].get("value") or "Unknown")

    return (
        f"Weather in {city}:\n"
        f"  Temp: {condition.get('temp_C', '?')}°C "
        f"(feels like {condition.get('FeelsLikeC', '?')}°C)\n"
        f"  Condition: {desc}\n"
        f"  Humidity: {condition.get('humidity', '?')}%\n"
        f"  Wind: {condition.get('windspeedKmph', '?')} km/h"
    )


async def get_forecast(args: dict[str, Any], _user: str) -> str:
    city = string_arg(args, "city")
    if not city:
        raise ToolError("city required")

    data = await _fetch(city)
    days = data.get("weather") or []
    if not days:
        raise ToolError(f"no forecast for {city!r}")

    lines = [f"3-Day Forecast for {city}:"]
    for day in days[:3]:
        hourly = day.get("hourly") or []
        desc = "Unknown"
        if len(hourly) > 4 and isinstance(hourly[4], dict):
            descriptions = hourly[4].get("weatherDesc") or []
            if descriptions and isinstance(descriptions[0], dict):
                desc = str(descriptions[0].get("value") or "Unknown")
        lines.append(
            f"  {day.get('date', '?')}: "
            f"{day.get('mintempC', '?')}°C to {day.get('maxtempC', '?')}°C — {desc}"
        )
    return "\n".join(lines)


def create_app():
    return create_mcp_app(
        server_name="weather-server",
        tools=TOOLS,
        handlers={"get_weather": get_weather, "get_forecast": get_forecast},
    )
