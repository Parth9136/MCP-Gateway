"""Crypto MCP server: live prices and top coins via CoinGecko."""

from __future__ import annotations

from typing import Any
from urllib.parse import quote

import httpx

from servers.internal.mcpcommon import ToolError, create_mcp_app, string_arg, tool

TOOLS = [
    tool(
        "get_crypto_price",
        "Get live crypto price and 24h change",
        {"coin": {"type": "string", "description": "Coin ID e.g. bitcoin"}},
        ["coin"],
    ),
    tool(
        "get_top_cryptos",
        "Get top 10 cryptocurrencies by market cap",
    ),
]

BASE = "https://api.coingecko.com/api/v3"


async def _get_json(url: str) -> Any:
    try:
        async with httpx.AsyncClient(
            timeout=15.0, headers={"User-Agent": "MCP-Gateway/1.0"}
        ) as client:
            response = await client.get(url)
    except httpx.HTTPError as exc:
        raise ToolError(f"CoinGecko unreachable: {exc}") from exc
    if response.status_code == 429:
        raise ToolError("CoinGecko rate limit reached, try again in a minute")
    if response.status_code != 200:
        raise ToolError(f"CoinGecko HTTP {response.status_code}")
    try:
        return response.json()
    except ValueError as exc:
        raise ToolError("invalid CoinGecko response") from exc


async def get_crypto_price(args: dict[str, Any], _user: str) -> str:
    coin = string_arg(args, "coin")
    if not coin:
        raise ToolError("coin required")

    coin_id = coin.lower()
    data = await _get_json(
        f"{BASE}/simple/price?ids={quote(coin_id)}"
        "&vs_currencies=usd,inr&include_24hr_change=true&include_market_cap=true"
    )
    if not isinstance(data, dict) or coin_id not in data:
        raise ToolError(f"coin {coin!r} not found")

    values = data[coin_id]
    if not isinstance(values, dict):
        raise ToolError(f"coin {coin!r} not found")

    change = float(values.get("usd_24h_change") or 0.0)
    direction = "up" if change >= 0 else "down"
    return (
        f"{coin.title()} Price:\n"
        f"  USD: ${float(values.get('usd') or 0):.2f}\n"
        f"  INR: Rs.{float(values.get('inr') or 0):.2f}\n"
        f"  24h: {change:.2f}% ({direction})\n"
        f"  Market Cap: ${float(values.get('usd_market_cap') or 0):,.0f}"
    )


async def get_top_cryptos(_args: dict[str, Any], _user: str) -> str:
    coins = await _get_json(
        f"{BASE}/coins/markets?vs_currency=usd&order=market_cap_desc&per_page=10&page=1"
    )
    if not isinstance(coins, list):
        raise ToolError("unexpected CoinGecko response")

    lines: list[str] = []
    for index, coin in enumerate(coins[:10], start=1):
        if not isinstance(coin, dict):
            continue
        change = float(coin.get("price_change_percentage_24h") or 0.0)
        sign = "+" if change >= 0 else ""
        lines.append(
            f"  {index}. {coin.get('name')} ({str(coin.get('symbol') or '').upper()}) "
            f"— ${float(coin.get('current_price') or 0):.2f} ({sign}{change:.1f}%)"
        )
    return "Top 10 Cryptocurrencies:\n" + "\n".join(lines)


def create_app():
    return create_mcp_app(
        server_name="crypto-server",
        tools=TOOLS,
        handlers={
            "get_crypto_price": get_crypto_price,
            "get_top_cryptos": get_top_cryptos,
        },
    )
