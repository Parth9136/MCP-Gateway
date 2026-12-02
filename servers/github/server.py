"""GitHub MCP server: user profiles, repositories and repo details."""

from __future__ import annotations

import os
from typing import Any
from urllib.parse import quote

import httpx

from servers.internal.mcpcommon import ToolError, create_mcp_app, string_arg, tool

TOOLS = [
    tool(
        "get_user",
        "Get GitHub user profile",
        {"username": {"type": "string", "description": "GitHub username"}},
        ["username"],
    ),
    tool(
        "list_repos",
        "List public repos for a GitHub user by stars",
        {"username": {"type": "string", "description": "GitHub username"}},
        ["username"],
    ),
    tool(
        "get_repo",
        "Get GitHub repo details",
        {
            "owner": {"type": "string", "description": "Repo owner"},
            "repo": {"type": "string", "description": "Repo name"},
        },
        ["owner", "repo"],
    ),
]


async def _github_api(path: str) -> Any:
    headers = {
        "Accept": "application/vnd.github.v3+json",
        "User-Agent": "mcp-gateway",
    }
    token = os.getenv("GITHUB_TOKEN", "")
    if token:
        headers["Authorization"] = f"Bearer {token}"

    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            response = await client.get(f"https://api.github.com{path}", headers=headers)
    except httpx.HTTPError as exc:
        raise ToolError(f"GitHub API unreachable: {exc}") from exc

    if response.status_code == 404:
        raise ToolError("not found")
    if response.status_code == 403:
        raise ToolError("GitHub API rate limit exceeded (set GITHUB_TOKEN to raise it)")
    if response.status_code != 200:
        raise ToolError(f"GitHub API status {response.status_code}")

    try:
        return response.json()
    except ValueError as exc:
        raise ToolError("invalid GitHub API response") from exc


async def get_user(args: dict[str, Any], _user: str) -> str:
    username = string_arg(args, "username")
    if not username:
        raise ToolError("username required")

    user = await _github_api(f"/users/{quote(username, safe='')}")
    if not isinstance(user, dict):
        raise ToolError("unexpected GitHub response")

    return (
        f"GitHub User: {user.get('name') or user.get('login')} (@{user.get('login')})\n"
        f"  Bio: {user.get('bio') or 'N/A'}\n"
        f"  Location: {user.get('location') or 'N/A'}\n"
        f"  Repos: {user.get('public_repos', 0)}\n"
        f"  Followers: {user.get('followers', 0)} | Following: {user.get('following', 0)}"
    )


async def list_repos(args: dict[str, Any], _user: str) -> str:
    username = string_arg(args, "username")
    if not username:
        raise ToolError("username required")

    repos = await _github_api(
        f"/users/{quote(username, safe='')}/repos?sort=stars&per_page=10"
    )
    if not isinstance(repos, list):
        raise ToolError("unexpected GitHub response")

    lines: list[str] = []
    for repo in repos:
        if not isinstance(repo, dict) or repo.get("fork"):
            continue
        description = str(repo.get("description") or "No description")
        if len(description) > 60:
            description = description[:60] + "..."
        lines.append(
            f"  {repo.get('name')} — {description} "
            f"[{repo.get('language') or 'N/A'}, {repo.get('stargazers_count', 0)} stars]"
        )

    if not lines:
        return "No repos found"
    return f"Repos for {username}:\n" + "\n".join(lines)


async def get_repo(args: dict[str, Any], _user: str) -> str:
    owner = string_arg(args, "owner")
    repo = string_arg(args, "repo")
    if not owner or not repo:
        raise ToolError("owner and repo required")

    data = await _github_api(
        f"/repos/{quote(owner, safe='')}/{quote(repo, safe='')}"
    )
    if not isinstance(data, dict):
        raise ToolError("unexpected GitHub response")

    license_info = data.get("license") or {}
    license_name = "None"
    if isinstance(license_info, dict) and license_info.get("name"):
        license_name = str(license_info["name"])

    return (
        f"Repo: {data.get('full_name')}\n"
        f"  Description: {data.get('description') or 'No description'}\n"
        f"  Stars: {data.get('stargazers_count', 0)} | "
        f"Forks: {data.get('forks_count', 0)} | "
        f"Issues: {data.get('open_issues_count', 0)}\n"
        f"  Language: {data.get('language') or 'N/A'}\n"
        f"  License: {license_name}"
    )


def create_app():
    return create_mcp_app(
        server_name="github-server",
        tools=TOOLS,
        handlers={
            "get_user": get_user,
            "list_repos": list_repos,
            "get_repo": get_repo,
        },
    )
