# MCP Gateway (Python)

A single process that runs **eight MCP tool servers**, a **gateway** that routes tool calls to them, an **AI agent** that decides which tools to use, and a **web dashboard + chat UI** on top.

This is a Python port of the Go project [`Varun7sept/mcp-gateway-refactored`](https://github.com/Varun7sept/mcp-gateway-refactored). It keeps the same architecture, ports, routes, tools and behaviour, and fixes a handful of bugs in the original (details below).

---

## What is this, in plain terms?

[MCP (Model Context Protocol)](https://modelcontextprotocol.io) is a standard way for AI models to call external tools. Instead of hard-coding APIs into one chatbot, each capability lives in its own small **MCP server**:

| Server | Port | What it does |
| --- | --- | --- |
| `weather` | 3001 | Current weather + 3-day forecast (wttr.in) |
| `notes` | 3002 | Save, list and search personal notes (SQLite) |
| `github` | 3003 | GitHub profiles, repositories and repo details |
| `crypto` | 3004 | Live crypto prices and top coins (CoinGecko) |
| `news` | 3005 | Headlines and news search (Google News RSS) |
| `url-tools` | 3006 | Shorten/expand URLs, generate QR codes |
| `search` | 3007 | Web search (DuckDuckGo) and Wikipedia summaries |
| `documents` | 3008 | Upload documents and ask questions about them (SQLite) |

The **gateway** (port 8080) does four jobs:

1. Acts as a single MCP endpoint: clients `POST /mcp/message` and the gateway forwards each JSON-RPC call to the right tool server.
2. Runs an **AI agent** that receives a normal-language question, calls the tools it needs through the gateway, and returns an answer.
3. Serves a **dashboard** showing server health, tools, requests and latency, plus a **chat page**.
4. Optionally handles **user accounts** (JWT) and **saved chat history** (MongoDB).

```
Browser (dashboard / chat)
        │
        ▼
┌───────────────────────────────┐
│ Gateway  :8080                │
│  FastAPI app                  │
│  ├─ AI agent (Groq/OpenAI)    │
│  ├─ MCP forwarder             │
│  ├─ health checker            │
│  ├─ auth + chat history       │
│  └─ dashboard / chat UI       │
└───────┬───────────────────────┘
        │ JSON-RPC over HTTP
        ▼
weather :3001   notes :3002   github :3003   crypto :3004
news :3005      url-tools :3006   search :3007   documents :3008
```

All eight servers are started as background uvicorn threads inside the gateway process — the Python equivalent of the Go version's goroutines. You run one command, not nine.

---

## Features

- **20 MCP tools** across 8 servers, all reachable through one gateway.
- **AI tool-calling agent** with multi-step tool use, model fallback, and a document shortcut for uploads.
- **MCP-compatible API** (`initialize`, `tools/list`, `tools/call`) over `POST /mcp/message`.
- **Dashboard** with live server status, tool list, request stats and recent request logs.
- **Chat UI** with tool chips, latency, expandable tool details, sessions and suggestions.
- **Document upload from the chat page** — paperclip button, drag-and-drop, or the “Upload a document” card — then ask questions about the uploaded file.
- **Optional auth**: email/password signup + login, bcrypt hashing, JWT bearer tokens, per-user data isolation.
- **Optional persistence**: MongoDB for users, aggregated stats and chat history; SQLite for notes and documents.
- **Per-user rate limiting** on auth endpoints.
- **Works without any external service** except the specific tool APIs you call; chat works as soon as an LLM key is set.
- **Docker Compose** with MongoDB included.

---

## Quick start

### Requirements

- Python 3.10+ (tested on 3.11)
- Optional: MongoDB, Docker
- Optional: a [Groq](https://console.groq.com) API key (or any OpenAI-compatible endpoint) for chat

### 1. Install

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

On macOS/Linux:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### 2. Configure

```powershell
Copy-Item .env.example .env
```

Open `.env` and set at least:

```ini
GROQ_API_KEY=your_key_here
```

Everything else is optional. With no key the gateway still runs; only `/api/chat` returns `503`.

### 3. Run

```powershell
python -m gateway.main
# or: python run.py
# or: .\start.ps1   (creates the venv, installs deps, copies .env, starts)
```

You should see:

```
============================================================
  MCP Gateway (Python)
============================================================
  weather     -> http://localhost:3001
  ...
  Dashboard : http://localhost:8080/
  Chat UI   : http://localhost:8080/chat
  API docs  : http://localhost:8080/docs
  MCP       : POST http://localhost:8080/mcp/message
============================================================
```

Open <http://localhost:8080/>. The dashboard should show **8 / 8 servers online** within ~10 seconds.

### Docker

```bash
JWT_SECRET="a-long-random-string" docker compose up --build
```

Compose starts MongoDB and the gateway with auth/persistent history enabled.

---

## Configuration

Settings come from `config.yaml`, and **environment variables always win**.

| Variable | Default | Purpose |
| --- | --- | --- |
| `PORT` | `8080` | Gateway port |
| `GROQ_API_KEY` | — | LLM API key. `/api/chat` is disabled without it |
| `LLM_API_KEY` | — | Alias for `GROQ_API_KEY` |
| `LLM_BASE_URL` | Groq chat completions | Any OpenAI-compatible `/chat/completions` URL |
| `GROQ_MODELS` | `openai/gpt-oss-120b,qwen/qwen3.8-27b` | Comma-separated model fallback list |
| `MONGO_URI` | empty | MongoDB connection string. Empty = auth/history disabled |
| `MONGO_DATABASE` | `mcp_gateway` | MongoDB database name |
| `JWT_SECRET` | empty | Signs JWTs. **Required** when `MONGO_URI` is set |
| `GITHUB_TOKEN` | empty | Raises GitHub API limit from 60 to 5000 req/hour |
| `ALLOWED_ORIGINS` | localhost:8080 | Comma-separated CORS origins, or `*` |
| `LOG_LEVEL` | `INFO` | `DEBUG`, `INFO`, `WARNING`, `ERROR` |
| `NOTES_DB` | `notes.db` | SQLite file for the notes server |
| `DOCUMENTS_DB` | `documents.db` | SQLite file for the documents server |
| `DATA_DIR` | project root | Where SQLite files are created |

`config.yaml` controls the gateway name/port, MongoDB, the LLM base URL and models, the JWT secret (prefer the env var), and the list of MCP servers with their URLs and `enabled` flags.

> **Auth behaviour:** no `MONGO_URI` → auth and persistent chat history are off; chat still works with an in-memory history. `MONGO_URI` set but no `JWT_SECRET` → the process exits with an error instead of issuing unsigned tokens.

---

## HTTP API

Full interactive docs: <http://localhost:8080/docs>.

| Method | Path | Description |
| --- | --- | --- |
| `GET` | `/` | Dashboard |
| `GET` | `/chat` | Chat UI |
| `GET` | `/health` | Gateway health + `auth_enabled` / `ai_enabled` |
| `POST` | `/api/auth/signup` | `{username, email, password}` → `{token, username}` (201) |
| `POST` | `/api/auth/login` | `{username, password}` → `{token, username}` |
| `GET` | `/api/servers` | Server status, latency and discovered tools |
| `GET` | `/api/tools` | Flat list of every tool |
| `GET` | `/api/logs` | Recent requests (latest 50) |
| `GET` | `/api/stats` | Totals, success/error counts, average latency |
| `POST` | `/mcp/message` | Raw JSON-RPC gateway endpoint |
| `POST` | `/api/chat` | `{message, session_id}` → `{answer, tools_used, steps, latency_ms, ...}` |
| `GET` | `/api/chat/sessions` | List sessions (auth required when enabled) |
| `POST` | `/api/chat/sessions` | Create session `{title}` |
| `DELETE` | `/api/chat/sessions/{id}` | Delete a session |
| `GET` | `/api/chat/sessions/{id}/messages` | Session messages |
| `POST` | `/api/upload?name=file.pdf` | Raw upload proxied to the documents server (max 25 MB) |

When auth is enabled, protected endpoints require `Authorization: Bearer <token>`. The dashboard and chat page surface a sign-in modal and attach the token automatically.

### Calling a tool directly

```bash
curl -s http://localhost:8080/mcp/message \
  -H "Content-Type: application/json" \
  -d '{
    "jsonrpc": "2.0",
    "id": 1,
    "method": "tools/call",
    "params": {
      "name": "get_weather",
      "arguments": {"city": "Mumbai"}
    }
  }'
```

MCP handshake methods are supported too:

```json
{"jsonrpc":"2.0","id":1,"method":"initialize"}
{"jsonrpc":"2.0","id":2,"method":"tools/list"}
```

Authenticated calls can include `"params": {"_user": "alice"}`; the gateway fills this in from the JWT for chat and HTTP calls.

---

## Tools

| Server | Tools |
| --- | --- |
| weather | `get_weather`, `get_forecast` |
| notes | `add_note`, `list_notes`, `search_notes` |
| github | `get_user`, `list_repos`, `get_repo` |
| crypto | `get_crypto_price`, `get_top_cryptos` |
| news | `get_top_news`, `search_news` |
| url-tools | `shorten_url`, `expand_url`, `generate_qr` |
| search | `web_search`, `wikipedia_summary` |
| documents | `upload_document`, `ask_document`, `list_documents` |

Notes and documents are scoped to the authenticated user when auth is enabled. The documents server chunks text, stores it in SQLite, and ranks chunks with a small BM25-style keyword scorer; PDF (`pypdf`) and DOCX/text uploads are supported.

---

## Project layout

```
gateway/main.py            Entry point: config, auth, servers, gateway, web app
internal/
  ai/                      LLM client, agent loop, planner, memory, tool schemas
  auth/                    bcrypt + JWT users, logs, stats (MongoDB)
  common/                  Config, models, utils, logger, threaded uvicorn runner
  mcp/                     Tool registry, JSON-RPC forwarder, health checker, gateway
  storage/                 MongoDB chat sessions and messages
  web/                     FastAPI app, middleware, rate limiter, handlers, UI
servers/
  catalog.py               Name → app factory + default ports
  internal/mcpcommon.py    Shared MCP JSON-RPC app factory
  weather/ notes/ github/ crypto/ news/ url/ search/ documents/
tests/test_core.py         Config, stores, MCP protocol, planner, logger
config.yaml                Default configuration
```

For a deeper walkthrough see [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md).

---

## Tests

```bash
python -m pytest -q
```

The suite runs without network access and covers config merging/validation, the notes and documents stores, the MCP JSON-RPC protocol (`initialize`, `tools/list`, `tools/call`, errors), planner/memory, request logging/stats and tool schema validity.

---

## Differences from the Go version

The port is behaviour-compatible but deliberately fixes issues in the original:

- **Working `documents` server.** The Go project referenced a missing `examples/docs-server/server.py`; this version implements it properly with SQLite, chunking, keyword ranking and PDF text extraction.
- **Correct upstream JSON parsing.** wttr.in and GitHub responses are parsed from their real field names instead of the wrong shapes.
- **No duplicate user message** in LLM history.
- **Well-formed multi-tool assistant messages**, so parallel tool calls work with OpenAI-compatible APIs.
- **Chat UI works with auth enabled** (tokens are stored and sent, 401 opens the login modal).
- **XSS fixed** in the dashboard/chat by escaping all API data before inserting HTML.
- **Configurable LLM endpoint** via `llm.base_url` / `LLM_BASE_URL`, and a shorter, current model fallback list.
- **Safer defaults:** CORS restricted to localhost, auth rate limiting, 25 MB upload cap, 10k character chat messages, and a fatal error when MongoDB is configured without `JWT_SECRET`.

---

## Troubleshooting

| Symptom | Fix |
| --- | --- |
| Dashboard shows 0 servers | Wait ~10s for the first health check; make sure ports 3001–3008 are free |
| `/api/chat` returns 503 | Set `GROQ_API_KEY` in `.env` and restart |
| `JWT_SECRET is required` on startup | Set `JWT_SECRET`, or clear `MONGO_URI` to run without auth |
| GitHub tools rate-limited | Set `GITHUB_TOKEN` |
| Chat error says a model does not exist | Providers retire models. List the current ones with `curl https://api.groq.com/openai/v1/models -H "Authorization: Bearer $GROQ_API_KEY"` and update `GROQ_MODELS` |
| Port already in use | Change `PORT` or stop the other process |
| Chat says **“Gateway is offline”** | The server process stopped. Start it with `python -m gateway.main` or F5, keep that terminal open, then reload the page. |
| Auth modal keeps appearing | Enable cookies/localStorage, or clear the stored token and sign in again |
| Upload says **“Failed to fetch”** | The browser could not reach the gateway. Make sure `python -m gateway.main` is still running (press F5 again if it stopped), then retry. The gateway log now prints every upload with its size and result. |
| Upload says **“PDF has no extractable text”** | The PDF is a scan (images only). Upload a text-based PDF, a `.docx`, or paste the text into a `.txt` file. |
| Upload says **“file too large”** | The limit is 25 MB per file. |

---

## License

Provided as-is for learning and internal use, matching the reference project's intent. Review the upstream repository for its original licensing terms.
