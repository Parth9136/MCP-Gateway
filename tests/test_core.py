"""Core unit tests (no network access required)."""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from internal.ai.memory import MemoryEntry, MemoryStore
from internal.ai.planner import Planner
from internal.ai.tool_executor import tool_defs
from internal.common.config import ConfigError, load_config
from internal.common.logger import RequestLogger
from servers.documents.store import DocumentStore
from servers.internal.mcpcommon import create_mcp_app, tool
from servers.notes.store import NotesStore


def _write_config(tmp_path, extra: str = "") -> str:
    path = tmp_path / "config.yaml"
    path.write_text(
        """
gateway:
  port: 8080
  name: "Test Gateway"
mongodb:
  uri: ""
  database: "test"
llm:
  base_url: "https://example.com/v1/chat/completions"
  models:
    - "test-model"
auth:
  jwt_secret: ""
servers:
  - name: "weather"
    url: "http://localhost:3001"
    enabled: true
"""
        + extra,
        encoding="utf-8",
    )
    return str(path)


def _clear_env(monkeypatch) -> None:
    for name in (
        "PORT",
        "MONGO_URI",
        "MONGO_DATABASE",
        "JWT_SECRET",
        "GROQ_API_KEY",
        "LLM_API_KEY",
        "LLM_BASE_URL",
        "GROQ_MODELS",
    ):
        monkeypatch.delenv(name, raising=False)


def test_load_config(tmp_path, monkeypatch):
    _clear_env(monkeypatch)
    cfg = load_config(_write_config(tmp_path))
    assert cfg.gateway.port == 8080
    assert cfg.gateway.name == "Test Gateway"
    assert cfg.llm.models == ["test-model"]
    assert cfg.servers[0].name == "weather"


def test_env_overrides(tmp_path, monkeypatch):
    _clear_env(monkeypatch)
    monkeypatch.setenv("PORT", "9090")
    monkeypatch.setenv("MONGO_URI", "mongodb://localhost:27017")
    monkeypatch.setenv("JWT_SECRET", "secret")
    monkeypatch.setenv("GROQ_MODELS", "a,b")
    cfg = load_config(_write_config(tmp_path))
    assert cfg.gateway.port == 9090
    assert cfg.mongodb.uri == "mongodb://localhost:27017"
    assert cfg.auth.jwt_secret == "secret"
    assert cfg.llm.models == ["a", "b"]


def test_duplicate_server_rejected(tmp_path, monkeypatch):
    _clear_env(monkeypatch)
    path = _write_config(
        tmp_path,
        extra='  - name: "weather"\n    url: "http://localhost:3002"\n',
    )
    with pytest.raises(ConfigError):
        load_config(path)


def test_invalid_server_url_rejected(tmp_path, monkeypatch):
    _clear_env(monkeypatch)
    path = _write_config(
        tmp_path,
        extra='  - name: "bad"\n    url: "not-a-url"\n',
    )
    with pytest.raises(ConfigError):
        load_config(path)


def test_notes_store(tmp_path):
    store = NotesStore(tmp_path / "notes.db")
    note_id = store.add_note("Groceries", "milk and eggs", "shopping", "alice")
    assert note_id > 0
    assert store.count() == 1
    notes = store.list_notes(20, "alice")
    assert notes[0]["title"] == "Groceries"
    assert store.list_notes(20, "bob") == []
    assert len(store.search_notes("milk", "alice")) == 1
    assert store.search_notes("milk", "bob") == []
    store.close()


def test_document_store(tmp_path):
    store = DocumentStore(tmp_path / "documents.db")
    store.add_document(
        "policy.txt",
        "Our refund policy allows returns within 30 days. "
        "Shipping is free for orders over 50 dollars. "
        "Contact support@example.com for help.",
    )
    documents = store.list_documents()
    assert documents[0]["name"] == "policy.txt"
    assert documents[0]["chunk_count"] >= 1

    answer = store.ask("What is the refund policy?")
    assert "refund" in answer.lower()

    missing = store.ask("What is the refund policy?", "nope.txt")
    assert "No document named" in missing
    store.close()


def test_documents_upload_endpoint(tmp_path):
    from servers.documents.server import create_app as create_documents_app

    client = TestClient(create_documents_app(tmp_path))
    response = client.post(
        "/upload?name=refund-policy.txt",
        content=b"Refund policy: returns are accepted within 30 days. Contact support@example.com.",
        headers={"Content-Type": "text/plain"},
    )
    assert response.status_code == 200
    assert response.json()["document"] == "refund-policy.txt"
    assert response.json()["chunks"] >= 1
    assert client.get("/documents").json()["count"] == 1

    broken = client.post(
        "/upload?name=broken.pdf",
        content=b"%PDF-1.4 this is not a real pdf",
        headers={"Content-Type": "application/pdf"},
    )
    assert broken.status_code == 400
    assert broken.json()


def test_mcp_common_app():
    async def echo(args, user):
        return f"hello {args.get('name')} from {user or 'anonymous'}"

    app = create_mcp_app(
        server_name="test-server",
        tools=[tool("echo", "Echo a name", {"name": {"type": "string"}}, ["name"])],
        handlers={"echo": echo},
    )
    client = TestClient(app)

    assert client.get("/health").json()["status"] == "ok"

    initial = client.post(
        "/mcp/message",
        json={"jsonrpc": "2.0", "id": 1, "method": "initialize"},
    ).json()
    assert initial["result"]["serverInfo"]["name"] == "test-server"

    listed = client.post(
        "/mcp/message",
        json={"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
    ).json()
    assert listed["result"]["tools"][0]["name"] == "echo"

    called = client.post(
        "/mcp/message",
        json={
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {
                "name": "echo",
                "arguments": {"name": "Parth"},
                "_user": "alice",
            },
        },
    ).json()
    assert called["result"]["content"][0]["text"] == "hello Parth from alice"
    assert called["result"]["isError"] is False

    unknown = client.post(
        "/mcp/message",
        json={
            "jsonrpc": "2.0",
            "id": 4,
            "method": "tools/call",
            "params": {"name": "nope", "arguments": {}},
        },
    ).json()
    assert unknown["result"]["isError"] is True


def test_planner_and_memory():
    planner = Planner()
    steps = planner.create_plan("What's the weather and the latest news?")
    names = [step.tool_name for step in steps]
    assert "get_weather" in names
    assert "get_top_news" in names
    assert planner.create_plan("hello there") == []

    memory = MemoryStore(10)
    memory.save(MemoryEntry("weather in mumbai", "It is hot", ["get_weather"]))
    memory.save(MemoryEntry("bitcoin price", "It went up", ["get_crypto_price"]))
    results = memory.query_relevant("mumbai weather", 2)
    assert results and "mumbai" in results[0].query


def test_logger_stats():
    logger = RequestLogger(10)
    logger.log("tools/call", "get_weather", "weather", "alice", "success", "", 10.0)
    logger.log("tools/call", "get_weather", "weather", "alice", "error", "boom", 20.0)
    stats = logger.stats("alice")
    assert stats["total_requests"] == 2
    assert stats["success_count"] == 1
    assert stats["error_count"] == 1
    assert stats["requests_by_tool"]["get_weather"] == 2
    assert stats["requests_by_server"]["weather"] == 2
    assert logger.recent(10, "bob") == []


def test_tool_definitions_are_valid():
    defs = tool_defs()
    assert len(defs) == 20
    names = {item["function"]["name"] for item in defs}
    assert {"get_weather", "ask_document", "web_search", "add_note"} <= names
    for item in defs:
        assert item["type"] == "function"
        assert item["function"]["parameters"]["type"] == "object"
        json.dumps(item)  # must be JSON serializable
