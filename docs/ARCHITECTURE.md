# Architecture

This document explains how the Python port is put together, how a request flows through it, and where to extend it. The design intentionally mirrors the Go reference project, with a few additions noted at the end.

---

## 1. Processes and ports

One `python -m gateway.main` process starts:

| Component | Port | Implementation |
| --- | --- | --- |
| Gateway + web UI | 8080 (configurable) | Main uvicorn server |
| weather MCP server | 3001 | Background uvicorn thread |
| notes MCP server | 3002 | Background uvicorn thread |
| github MCP server | 3003 | Background uvicorn thread |
| crypto MCP server | 3004 | Background uvicorn thread |
| news MCP server | 3005 | Background uvicorn thread |
| url-tools MCP server | 3006 | Background uvicorn thread |
| search MCP server | 3007 | Background uvicorn thread |
| documents MCP server | 3008 | Background uvicorn thread |

`internal/common/runner.py` wraps each server app in a `ThreadedUvicorn`:

1. Build a `uvicorn.Config` / `uvicorn.Server` for the app and port.
2. Run `server.run()` in a daemon `threading.Thread`.
3. Poll the server's `started` flag briefly so startup failures surface.
4. `stop()` sets `server.should_exit = True` and joins the thread.

This is the Python analogue of the Go project starting each MCP server in a goroutine. Because the gateway and the tool servers are separate HTTP listeners, the gateway can forward calls to any of them — or to a remote server entirely — using the same protocol.

The gateway's port alone is exposed in Docker; the MCP ports are internal.

---

## 2. Component map

```
gateway/main.py
├─ load_dotenv() + load_config()             internal/common/config.py
├─ _build_auth()                             internal/auth/auth.py, internal/storage/chat.py
├─ AIManager                                 internal/ai/manager.py
├─ _start_servers()                          servers/catalog.py + ThreadedUvicorn
└─ create_app()                              internal/web/server.py
   ├─ pages / auth / admin / mcp / chat / upload routers
   ├─ AuthMiddleware + LoggingMiddleware
   ├─ RequestLogger                          internal/common/logger.py
   ├─ Gateway                                internal/mcp/gateway.py
   │  ├─ Registry                            internal/mcp/registry.py
   │  └─ health checker task                 internal/mcp/health.py
   └─ state: cfg, gateway, logger, brain, auth, chat_store, mem_history
```

### `internal/common`

- `config.py` — dataclasses for gateway, MongoDB, LLM, auth and servers. YAML is parsed with `PyYAML`, then environment variables override it. Validation rejects duplicate server names, malformed URLs, empty model lists and out-of-range ports.
- `models.py` — small shared dataclasses (`ChatMessage`, `ToolStep`, `ServerStatus`, `Tool`).
- `logger.py` — bounded in-memory request log (default 1000 entries) plus per-user stats aggregation.
- `utils.py` — JSON serialisation, truncation and time helpers.
- `runner.py` — threaded uvicorn lifecycle described above.

### `internal/mcp`

- `registry.py` — the live tool map. The health checker populates it by calling `tools/list` on every configured server. It supports lookup by tool name, server name and count, and serialises tools for the API.
- `forwarder.py` — takes a raw JSON-RPC request, looks up the owning server, `POST`s the request to `<server.url>/mcp/message`, and returns the parsed response plus latency. All failures become `ForwardError`.
- `gateway.py` — thin facade holding the config and registry, used by handlers and the AI agent.
- `health.py` — an async loop every 10 seconds: `initialize` + `tools/list` per server, records up to 30 latency samples, marks a server `online`/`offline`, and exposes `last_check`. It also refreshes the registry, so tools appear automatically after startup.

### `internal/ai`

- `llm.py` — async `httpx` client for OpenAI-compatible `POST /chat/completions`. Normalises provider errors into `LLMError` with a `retryable` flag (429/403/404, 5xx, unknown/decommissioned models, network failures).
- `manager.py` — the agent loop:
  1. Build a system prompt, optional memories, history and the user message.
  2. Call the model with the 20 tool schemas.
  3. If the model requests tools, execute **every** tool call in the assistant message, append one `tool` message per call, and loop (max 5 steps).
  4. If the user names a document (`*.pdf`, `*.txt`, …), short-circuit to `ask_document` first.
  5. Strip `<think>…</think>` blocks from reasoning models.
  6. If the step budget runs out, ask for a final summary; if that also fails, concatenate the tool results.
- `planner.py` — lightweight keyword planner that suggests a tool order (e.g. weather + news) and is injected into the system prompt. The model can ignore it.
- `memory.py` — recent-interaction store with keyword-overlap retrieval, capped at 200 entries.
- `prompt.py` — system prompt describing the gateway, tool-use rules and answer style.
- `tool_executor.py` — OpenAI function schemas for all tools. One place to add or change tool descriptions.

### `internal/auth` and `internal/storage`

- `auth.py` — MongoDB-backed users:
  - `signup` validates username/email/password, hashes with bcrypt, stores the user, returns a JWT.
  - `login` verifies the hash with a dummy-hash timing guard (avoids user enumeration), returns a JWT.
  - `verify` decodes and validates the JWT and loads the user.
  - Request logs and stats are stored in MongoDB when available, aggregated with `$group` pipelines.
  - A unique index on `username` prevents races.
- `storage/chat.py` — sessions and messages. Sessions are scoped to a username; messages keep the last N for prompt history.

When MongoDB is not configured, the app sets `auth = None` and `chat_store = None`; chat history lives in `app.state.mem_history` instead.

### `internal/web`

- `server.py` — `create_app()` wires routers, mounts `/static`, installs exception handlers, and adds middleware **in reverse order** so requests flow `CORS → auth → logging → route`.
- `middleware.py`:
  - `AuthMiddleware` — decodes the bearer token when present, puts the username on `request.state.user`, and rejects protected paths with `401` when auth is enabled. Public paths: `/`, `/chat`, `/health`, `/static/*`, `/docs`, `/openapi.json`, `/api/auth/*`.
  - `LoggingMiddleware` — times each `/mcp/message` call, extracts the tool name and records success/error.
- `ratelimit.py` — fixed-window, per-IP limiter used by signup/login (10 attempts / 60 s).
- `handlers/`:
  - `pages.py` — dashboard, chat page, `/health`.
  - `admin.py` — servers, tools, logs, stats.
  - `mcp.py` — raw JSON-RPC proxy; injects `_user` from the token; forwards through `forwarder.py`.
  - `chat.py` — validates input, loads history, runs `AIManager.run_agent`, persists the answer, returns `{answer, tools_used, steps, latency_ms, session_id}`.
  - `upload.py` — streams raw uploads to the documents server (25 MB cap).
  - `auth.py` — signup/login.
  - `templates/dashboard.html`, `templates/chatui.html`, `static/auth.js` — no build step, plain HTML/CSS/JS. The chat composer has a paperclip button plus drag-and-drop; an upload posts the raw file to `/api/upload`, shows an “active document” chip, and appends that filename to follow-up messages so the agent routes them to `ask_document`.

### `servers`

Each server is a small FastAPI app built by `servers/internal/mcpcommon.py`:

- `POST /mcp/message` handles `initialize`, `tools/list` and `tools/call` per the MCP JSON-RPC shape.
- `GET /health` returns `{status, server, tools}`.
- Tool handlers are `async def handler(args, user) -> str`, raising `ToolError` for user-facing errors.
- Tool results are returned as `{"content": [{"type": "text", "text": ...}], "isError": false}`.
- `servers/catalog.py` maps names to factories and default ports, so adding a server is one function + one config entry.

The `documents` server additionally exposes `POST /upload` for raw bodies. It splits text into overlapping chunks, stores them in SQLite, and ranks them with a compact BM25-style scorer. Notes and documents filter by `_user`, so users only see their own data.

---

## 3. Request flows

### A. Direct MCP tool call

```
client → POST /mcp/message
  → LoggingMiddleware starts timer
  → AuthMiddleware attaches user (if token)
  → mcp handler
      → forwarder.forward_tool_call
          → registry.find_server_by_tool
          → POST http://localhost:300X/mcp/message
              → MCP server handler
      ← JSON-RPC result + latency
  → LoggingMiddleware records tool/server/status/latency
← JSON-RPC response
```

### B. Chat

```
chat UI → POST /api/chat {message, session_id}
  → load history (MongoDB or memory)
  → AIManager.run_agent
      → planner suggests tools
      → LLM call with tool schemas
      → for each tool_call:
            gateway forward → MCP server → result
            append tool message
      → repeat until a text answer or 5 steps
  → persist user + assistant messages
← {answer, tools_used, steps, latency_ms}
```

The chat handler is the only place that knows about both the AI and the MCP forwarder; the forwarder itself has no AI dependency.

### C. Dashboard refresh (every 5 s)

```
GET /api/servers  → registry + health checker snapshots
GET /api/tools    → flattened registry tools
GET /api/stats    → RequestLogger (or MongoDB aggregation)
GET /api/logs     → recent RequestLogger entries
```

---

## 4. Data model

### SQLite (local)

`notes.db`

| Column | Type |
| --- | --- |
| `id` | INTEGER PK |
| `title`, `content`, `tags`, `username` | TEXT |
| `created_at` | TEXT |

`documents.db`

| Table | Columns |
| --- | --- |
| `documents` | `id`, `name`, `username`, `chunk_count`, `characters`, `created_at` |
| `chunks` | `id`, `document_id`, `chunk_index`, `content` |

### MongoDB (optional)

| Collection | Purpose |
| --- | --- |
| `users` | `username` (unique), `email`, `password_hash`, `created_at` |
| `request_logs` | tool, server, user, status, error, latency, timestamp |
| `chat_sessions` | `id`, `username`, `title`, `created_at`, `updated_at` |
| `chat_messages` | `session_id`, `role`, `content`, `meta`, `created_at` |

Without MongoDB the gateway is fully functional; only accounts and durable history are unavailable.

---

## 5. Security model

- Passwords are bcrypt-hashed; login uses a constant-time dummy hash when the user does not exist.
- JWTs are HS256, expire after 24 hours, and carry `sub` (username) and `iat`.
- Auth middleware is deny-by-default for `/api/*` except the public list; `/mcp/message` accepts anonymous calls only when auth is disabled.
- Login/signup are rate-limited per IP.
- All dashboard/chat rendering escapes API-provided strings before inserting HTML.
- CORS is restricted to `ALLOWED_ORIGINS` (localhost by default), not `*`.
- Uploads are capped at 25 MB and chat messages at 10,000 characters.
- Starting with MongoDB but no `JWT_SECRET` is a fatal configuration error, so tokens are never signed with an empty key.

---

## 6. Configuration resolution

1. `config.yaml` is loaded and validated.
2. Environment variables override: `PORT`, `MONGO_URI`, `MONGO_DATABASE`, `JWT_SECRET`, `GROQ_API_KEY`/`LLM_API_KEY`, `LLM_BASE_URL`, `GROQ_MODELS`.
3. `gateway/main.py` applies runtime choices:
   - No `MONGO_URI` → no auth, no Mongo chat store.
   - No LLM key → `brain = None`, `/api/chat` returns 503.
   - Each enabled server gets its port from its URL (falling back to `DEFAULT_PORTS`).
4. `DATA_DIR` (or the working directory) determines where SQLite files live.

---

## 7. Concurrency and failure handling

- FastAPI/uvicorn is async; all outbound I/O (`httpx` to MCP servers and the LLM) is awaited.
- Blocking work (bcrypt, MongoDB, SQLite) is pushed to threads with `asyncio.to_thread`.
- Each MCP server has its own event loop in its own thread, so a slow tool cannot block the gateway's loop.
- Forwarder timeouts are 30 s; uploads 60 s.
- Tool errors are converted to `isError: true` results rather than 500s, so the agent can recover.
- The agent wraps each tool call, so one failing tool never aborts the whole answer.
- Model fallback walks `llm.models`; non-retryable errors stop the walk immediately.

---

## 8. Extending it

### Add an MCP tool

1. Add a `tool(...)` entry and an async handler in the relevant `servers/<name>/server.py`.
2. If the AI should choose it, add a matching schema in `internal/ai/tool_executor.py`.
3. Restart. The health checker re-discovers tools within 10 s; no registry edits needed.

### Add a new MCP server

1. Create `servers/myserver/server.py` with `create_app()` using `servers/internal/mcpcommon.py`.
2. Export it from `servers/myserver/__init__.py`.
3. Register the name and default port in `servers/catalog.py`.
4. Add an entry to `config.yaml` with a unique port.
5. Add tool schemas to `tool_executor.py` if the agent should use them.

### Use a different LLM provider

Set `LLM_BASE_URL` to any OpenAI-compatible `/chat/completions` endpoint and `GROQ_MODELS` to that provider's model names. The request/response shape is standard OpenAI function calling.

---

## 9. Intentional differences from the Go reference

| Area | Go reference | This port |
| --- | --- | --- |
| Documents server | Referenced a missing `examples/docs-server/server.py` | Implemented with SQLite + chunk ranking + PDF support |
| Weather/GitHub parsing | Wrong JSON field names in places | Parses the real upstream shapes |
| Chat history | Duplicate user message sent to the LLM | Deduplicated |
| Multiple tool calls | Malformed assistant message | One valid assistant message with all tool calls |
| Chat UI + auth | UI broke when auth was enabled | Token storage, auto headers, 401 login modal |
| HTML rendering | Unescaped API data | Escaped everywhere |
| LLM endpoint | Hard-coded Groq | Configurable OpenAI-compatible base URL |
| MongoDB without secret | Possible unsigned tokens | Fatal startup error |
| CORS | Broad | Localhost by default, env override |
