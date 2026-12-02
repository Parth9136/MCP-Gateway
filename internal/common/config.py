"""Configuration loading and validation.

The layout of ``config.yaml`` follows the Go reference project, with two small
additions: an ``llm`` section (so any OpenAI-compatible endpoint can be used)
and an ``auth`` section so the JWT secret can also live in YAML locally.

Environment variables always win over YAML.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlparse

import yaml

DEFAULT_MODELS = ["llama-3.3-70b-versatile", "qwen/qwen3-32b"]
DEFAULT_BASE_URL = "https://api.groq.com/openai/v1/chat/completions"


class ConfigError(ValueError):
    """Raised when the configuration file is missing or invalid."""


@dataclass(slots=True)
class ServerConfig:
    name: str
    url: str = ""
    enabled: bool = True


@dataclass(slots=True)
class GatewayConfig:
    port: int = 8080
    name: str = "MCP Gateway"


@dataclass(slots=True)
class MongoConfig:
    uri: str = ""
    database: str = "mcp_gateway"


@dataclass(slots=True)
class LLMConfig:
    api_key: str = ""
    base_url: str = DEFAULT_BASE_URL
    models: list[str] = field(default_factory=lambda: list(DEFAULT_MODELS))


@dataclass(slots=True)
class AuthConfig:
    jwt_secret: str = ""


@dataclass(slots=True)
class Config:
    gateway: GatewayConfig = field(default_factory=GatewayConfig)
    mongodb: MongoConfig = field(default_factory=MongoConfig)
    llm: LLMConfig = field(default_factory=LLMConfig)
    auth: AuthConfig = field(default_factory=AuthConfig)
    servers: list[ServerConfig] = field(default_factory=list)


def load_config(path: str | Path = "config.yaml") -> Config:
    """Load, merge environment overrides, validate and return the config."""
    config_path = Path(path)
    if not config_path.is_file():
        raise ConfigError(f"config file not found: {config_path}")

    try:
        raw = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError as exc:
        raise ConfigError(f"parse config: {exc}") from exc
    if not isinstance(raw, dict):
        raise ConfigError("config root must be a mapping")

    gateway_raw = _mapping(raw, "gateway")
    mongo_raw = _mapping(raw, "mongodb")
    llm_raw = _mapping(raw, "llm")
    auth_raw = _mapping(raw, "auth")

    cfg = Config(
        gateway=GatewayConfig(
            port=_to_int(gateway_raw.get("port", 8080), "gateway.port"),
            name=str(gateway_raw.get("name") or "MCP Gateway"),
        ),
        mongodb=MongoConfig(
            uri=str(mongo_raw.get("uri") or ""),
            database=str(mongo_raw.get("database") or "mcp_gateway"),
        ),
        llm=LLMConfig(
            api_key=str(llm_raw.get("api_key") or ""),
            base_url=str(llm_raw.get("base_url") or DEFAULT_BASE_URL),
        ),
        auth=AuthConfig(jwt_secret=str(auth_raw.get("jwt_secret") or "")),
        servers=_parse_servers(raw.get("servers")),
    )

    models_raw = llm_raw.get("models")
    if models_raw is not None:
        if not isinstance(models_raw, list):
            raise ConfigError("llm.models must be a list")
        models = [str(model).strip() for model in models_raw if str(model).strip()]
        if not models:
            raise ConfigError("llm.models must not be empty")
        cfg.llm.models = models

    _apply_env(cfg)
    _validate(cfg)
    return cfg


def _mapping(raw: dict, key: str) -> dict:
    value = raw.get(key)
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise ConfigError(f"{key} must be a mapping")
    return value


def _parse_servers(raw_servers: object) -> list[ServerConfig]:
    if raw_servers is None:
        return []
    if not isinstance(raw_servers, list):
        raise ConfigError("servers must be a list")

    servers: list[ServerConfig] = []
    for item in raw_servers:
        if not isinstance(item, dict):
            raise ConfigError("each server entry must be a mapping")
        enabled = item.get("enabled", True)
        if not isinstance(enabled, bool):
            raise ConfigError("server 'enabled' must be true or false")
        servers.append(
            ServerConfig(
                name=str(item.get("name") or "").strip(),
                url=str(item.get("url") or "").strip(),
                enabled=enabled,
            )
        )
    return servers


def _to_int(value: object, name: str) -> int:
    try:
        return int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        raise ConfigError(f"{name} must be an integer") from None


def _apply_env(cfg: Config) -> None:
    port = os.getenv("PORT")
    if port and port.strip():
        cfg.gateway.port = _to_int(port, "PORT")

    mongo_uri = os.getenv("MONGO_URI")
    if mongo_uri:
        cfg.mongodb.uri = mongo_uri
    mongo_db = os.getenv("MONGO_DATABASE")
    if mongo_db:
        cfg.mongodb.database = mongo_db

    jwt_secret = os.getenv("JWT_SECRET")
    if jwt_secret:
        cfg.auth.jwt_secret = jwt_secret

    api_key = os.getenv("GROQ_API_KEY") or os.getenv("LLM_API_KEY")
    if api_key:
        cfg.llm.api_key = api_key

    base_url = os.getenv("LLM_BASE_URL")
    if base_url:
        cfg.llm.base_url = base_url

    models = os.getenv("GROQ_MODELS")
    if models:
        parsed = [model.strip() for model in models.split(",") if model.strip()]
        if parsed:
            cfg.llm.models = parsed


def _validate(cfg: Config) -> None:
    if not (1 <= cfg.gateway.port <= 65535):
        raise ConfigError("gateway.port must be between 1 and 65535")
    if not cfg.llm.models:
        raise ConfigError("llm.models must not be empty")

    seen: set[str] = set()
    for server in cfg.servers:
        if not server.name:
            raise ConfigError("server with empty name")
        if server.name in seen:
            raise ConfigError(f'duplicate server "{server.name}"')
        seen.add(server.name)
        if server.enabled and not server.url:
            raise ConfigError(f'server "{server.name}" enabled but no URL')
        if server.url:
            parsed = urlparse(server.url)
            if parsed.scheme not in ("http", "https") or not parsed.netloc:
                raise ConfigError(f'server "{server.name}" invalid URL: {server.url}')
