# PROMETHEUS

A local personal intelligence system: a Python backend, a persistent SQLite
memory, a provider-independent cloud AI adapter, and an interactive Three.js
neural globe. Every computer action is proposed first and executes only after
you explicitly approve it.

Version 1.0 is a deliberately small milestone. It ships one real read-only
computer action (`files.list_directory`) and marks every unimplemented
subsystem as unavailable instead of faking it.

---

## What works in V1

- FastAPI backend on `127.0.0.1:8765`, server-sent events for live status.
- SQLite persistence for conversations, events, approvals, executions,
  preferences, with FTS5 full-text search when the SQLite build supports it.
- Provider-independent Chat Completions adapter (standard library HTTP client).
- Honest behaviour when no provider is configured: the backend says so and
  still offers the local read-only action.
- Explicit approval workflow: proposal → exact scope and consequences →
  approve or deny → execution → recorded result.
- Interactive 3D globe with nine subsystem nodes, drag rotation, scroll zoom,
  click inspection, hover labels, double-click focus, and real backend states.
- Browser mode (`run.py`) and native desktop mode (`desktop.py`, pywebview).
- 38 automated tests, including the security boundary.

---

## Architecture

```
Browser / pywebview window
        │  HTTP + SSE (loopback only)
        ▼
FastAPI (backend/main.py)
        │
        ├── Orchestrator ── Planner ── Brain ── Provider adapter
        │        │                         (OpenAI-compatible /chat/completions)
        │        ├── PermissionBroker (propose / claim / deny, TTL, single use)
        │        ├── Tool registry (files.list_directory)
        │        └── EventManager (SSE fan-out)
        │
        └── Database (SQLite + FTS5)
```

The model can only return a proposal. `PermissionBroker` stores that proposal
with a fingerprint of its parameters. Approval consumes the stored record by
ID; the client cannot substitute a different tool or different parameters.
The orchestrator re-validates the stored parameters before execution.

### Design choices

- One process, no worker queue, no database server, no local LLM.
- Provider HTTP uses `urllib` from the standard library, not an SDK.
- The frontend polls `/api/status` every 8 seconds and pauses globe rendering
  when the tab is hidden (`visibilitychange`).
- Three.js r160 is vendored at `frontend/vendor/three.module.min.js`; there is
  no CDN dependency and the app works offline apart from the AI provider call.

---

## Project structure

```
PROMETHEUS/
├── backend/
│   ├── main.py                 FastAPI app, routes, SSE, static hosting
│   ├── config.py               env/.env loading and settings
│   ├── ai/providers.py         OpenAI-compatible adapter and error handling
│   ├── core/
│   │   ├── orchestrator.py     conversation + approval + execution flow
│   │   ├── brain.py            provider-independent reply interface
│   │   ├── planner.py          local intent matcher + model JSON protocol
│   │   └── events.py           SSE subscribers and persistence
│   ├── memory/database.py      SQLite schema, FTS5, approvals, executions
│   ├── tools/
│   │   ├── base.py             tool types and workspace path confinement
│   │   ├── files.py            files.list_directory (read-only)
│   │   └── system.py           telemetry (CPU, RSS, platform)
│   └── security/permissions.py proposal broker, fingerprints, TTL, single use
├── frontend/
│   ├── index.html
│   ├── style.css
│   ├── app.js                  API client, SSE, console, approvals, inspector
│   ├── globe.js                Three.js globe, nodes, edges, picking, focus
│   └── vendor/three.module.min.js
├── data/                       created at runtime; gitignored
│   └── workspace/              the only directory computer tools may touch
├── tests/                      38 pytest tests
├── run.py                      browser launcher
├── desktop.py                  pywebview launcher (same backend/frontend)
├── requirements.txt
├── .env.example
└── pytest.ini
```

---

## Requirements

- Python 3.13
- Windows 10/11 for desktop mode (browser mode also runs on Linux/macOS)
- An OpenAI-compatible Chat Completions endpoint if you want AI reasoning
- No GPU requirement; the globe is intentionally light (one canvas, no
  post-processing, capped pixel ratio, rendering paused when hidden)

---

## Windows PowerShell setup

Run these commands from the project folder. Replace the path with yours.

```powershell
Set-Location C:\Projects\PROMETHEUS

# Create and activate a Python 3.13 virtual environment
py -3.13 -m venv .venv
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\.venv\Scripts\Activate.ps1

# Install dependencies (pywebview is installed automatically on Windows)
python -m pip install --upgrade pip
pip install -r requirements.txt

# Create your local configuration
Copy-Item .env.example .env
notepad .env
```

If `py` is not installed, use `python -3.13 -m venv .venv` instead.

### Configure the AI provider

Edit `.env`:

```ini
PROMETHEUS_API_BASE=https://api.openai.com/v1
PROMETHEUS_API_KEY=your-key-here
PROMETHEUS_MODEL=gpt-4o-mini
```

`PROMETHEUS_API_BASE` is the base URL **without** `/chat/completions`. Any
OpenAI-compatible service works (OpenAI, OpenRouter, Together, a hosted
gateway, etc.). If you leave the three values empty, PROMETHEUS starts
normally, reports "Not configured", and still offers the local read-only
action. It never pretends an AI reply was generated.

Optional settings:

| Variable | Default | Purpose |
| --- | --- | --- |
| `PROMETHEUS_HOST` | `127.0.0.1` | Must stay a loopback address |
| `PROMETHEUS_PORT` | `8765` | HTTP port |
| `PROMETHEUS_WORKSPACE` | `./data/workspace` | Only directory tools may access |
| `PROMETHEUS_DB` | `./data/prometheus.db` | SQLite database path |
| `PROMETHEUS_APPROVAL_TTL` | `180` | Seconds before an approval expires |
| `PROMETHEUS_REQUEST_TIMEOUT` | `45` | Provider timeout in seconds |
| `PROMETHEUS_ALLOWED_HOSTS` | loopback hosts | Comma-separated Host header allowlist |

The API key is read only by the backend. It is never included in `/api/status`,
`/api/health`, the frontend, or an SSE event. A test asserts this.

---

## Launch

### Browser mode

```powershell
python run.py
```

Open <http://127.0.0.1:8765>. The server binds to loopback only and refuses to
start on a public interface.

### Desktop mode

```powershell
python desktop.py
```

This starts the same FastAPI app in a background thread and opens the same
frontend in a pywebview window (1440×920, minimum 1024×720). Both modes share
one database, one configuration, and one frontend. If pywebview is missing,
`desktop.py` prints installation instructions and exits; it does not crash.

### Tests

```powershell
python -m pytest -q
```

---

## Using the approval workflow

Type one of these in the command console:

- `list files in the workspace`
- `show the contents of the samples folder`

PROMETHEUS proposes `files.list_directory` and displays:

- the tool name and approval ID,
- the exact scope (relative and resolved path, read-only, entry limit),
- the consequences (names/types/sizes read; nothing written or deleted),
- a live expiry countdown.

`Approve & run` executes the stored action and prints the directory listing.
`Deny` records the decision and executes nothing. Approvals are single-use and
expire after 180 seconds by default. Reusing, tampering with, or substituting
an approval fails with a clear error.

The command console also accepts normal conversation when a provider is
configured. The model may propose the one registered tool, but it cannot run it.

---

## API

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/api/health` | Liveness, version, provider configured, FTS enabled |
| `GET` | `/api/status` | Subsystems, telemetry, pending approvals, last execution |
| `POST` | `/api/chat` | Send a message; may return a proposed action |
| `GET` | `/api/messages` | Recent conversation messages |
| `GET` | `/api/events` | SSE stream (heartbeat every 15 s) |
| `GET` | `/api/events/recent` | Recent persisted events |
| `GET` | `/api/approvals` | Pending approvals |
| `POST` | `/api/actions/{id}/approve` | Consume and execute exactly that action |
| `POST` | `/api/actions/{id}/deny` | Deny a pending action |
| `GET` | `/api/executions` | Execution audit trail |
| `GET` | `/api/memory/search?q=` | FTS5 (or LIKE) conversation search |
| `GET`/`PUT` | `/api/preferences` | Persistent key/value preferences |

---

## Security model

- **Loopback only.** `run.py` and `desktop.py` refuse non-loopback hosts.
  Requests with a Host header outside the allowlist get HTTP 421.
- **No arbitrary execution.** There is no shell tool and no code-execution tool.
  The only computer tool lists a directory, read-only.
- **Workspace confinement.** Absolute paths, drive letters, `~`, null bytes,
  and `..` escapes are rejected. Symlinks are resolved before the containment
  check.
- **Approval binding.** The server stores the tool, canonical parameters, and a
  SHA-256 fingerprint. Approval consumes the row atomically
  (`BEGIN IMMEDIATE`), checks expiry, and verifies the fingerprint before the
  orchestrator re-validates and runs it.
- **Single use + expiry.** A token cannot authorize a second run or a different
  action. Denied and expired tokens fail closed.
- **Audit trail.** Proposals, decisions, executions, errors, durations, and
  events are persisted in SQLite.
- **Response hardening.** CSP, `nosniff`, `DENY` framing, `no-referrer`, and
  `Cache-Control: no-store` on every response. No API key reaches the browser.

### Security limitations (read this)

- PROMETHEUS is a single-user local application. It has no login. Any process
  running as your Windows user could call the loopback API. The approval UI is
  the human control, not an authentication system.
- Path confinement is application-level, not an OS sandbox. A future write or
  command tool would need stronger isolation.
- The provider receives your message text and recent conversation turns. Treat
  the endpoint you configure as trusted.
- `.env` stores the API key in plaintext, protected only by filesystem
  permissions.
- Prompt injection can at most propose the one read-only listing; it cannot
  execute it without your approval. This will need re-review when more
  powerful tools are added.

---

## Test results

Executed in this workspace on 2026-12-14:

```text
$ python -m pytest -q
......................................                                   [100%]
38 passed
```

Covered:

- backend startup, health endpoint, security headers, Host rejection
- frontend and vendored Three.js assets served
- missing provider handled honestly; configured provider replies used
- invalid JSON, HTTP errors, and timeouts reported without fabrication
- action preparation does not execute; denied actions never execute
- approval executes exactly the proposed action; tokens are single-use
- expired, reused, unknown, and tampered approvals fail
- path escapes and extra tool parameters are rejected before approval
- SQLite persistence across restarts; FTS search; preferences; event payloads
- pending approvals survive restart and mark Computer as waiting
- expired approvals leave the pending list and are marked `expired`
- browser launch serves the app; public bind is refused
- desktop launcher refuses public bind and reports missing pywebview

Manual browser verification performed against the running app:

- globe rendered; node selection, focus zoom, and live states worked
- approval card showed exact scope, consequences, and countdown
- `Approve & run` listed `README.txt`, `samples/`, `.gitkeep` in 7–11 ms
- `Deny` produced "Denied. Nothing was executed." and no execution record
- FTS search for `workspace` returned both stored messages
- with no provider: a `SYSTEM` message explained the missing configuration
- with a local mock Chat Completions endpoint: a `PROVIDER` reply appeared and
  the top bar showed the configured model name
- `desktop.py` without pywebview printed install instructions and exited 1

Not verified in this environment (Linux container): an actual pywebview window
on Windows, a real cloud provider call (no key was supplied), touch gestures,
and drag/scroll/double-click via automated pointer input. The handlers are
implemented; they were reviewed and the shared focus path was exercised through
the subsystem navigation.

---

## Known limitations

- Only one computer tool exists: `files.list_directory` (read-only).
- Research, GitHub, Voice, and Automation are visible but explicitly
  `unavailable`; there are no placeholder buttons pretending to work.
- No speech input/output, no GitHub API calls, no scheduler, no web browsing.
- No vector database. Memory retrieval uses SQLite FTS5, falling back to `LIKE`
  when FTS5 is unavailable.
- AI responses are non-streaming. SSE carries system events, not tokens.
- Decided approval cards are not re-rendered after a page reload; the
  conversation text and the execution audit trail persist in SQLite and are
  shown in the inspector. Pending approvals do re-render with full scope.
- The globe uses a fixed nine-node topology. There is no editor for it.
- Single conversation thread is shown in the console; conversation IDs are
  stored and isolated by the API but there is no thread switcher.
- Desktop mode depends on pywebview and the native webview runtime available on
  the machine. Browser mode has no such dependency.

---

## Dependencies

| Package | Purpose |
| --- | --- |
| `fastapi` | HTTP routes, validation, SSE response |
| `uvicorn` | ASGI server used by browser and desktop launchers |
| `pytest` | Test runner |
| `httpx` | Required by FastAPI's `TestClient` |
| `pywebview` | Optional native window; installed only on Windows |
| Three.js r160 | Vendored browser module for the 3D globe; not a pip package |

No React, LangChain, CrewAI, Docker, Redis, vector database, or agent framework
is used.

---

## Troubleshooting

- **`Activate.ps1 cannot be loaded`** — run
  `Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass` in the same
  PowerShell window, then activate again.
- **`Address already in use`** — another instance is on port 8765. Stop it, or
  set `PROMETHEUS_PORT` in `.env`.
- **`AI provider is not configured`** — fill all three provider values in
  `.env` and restart. The read-only local action still works without them.
- **Provider error shown in the console** — the message is the provider's own
  HTTP/network error, truncated and sanitized. Check the base URL, key, model,
  and network.
- **`pywebview is not installed`** — `pip install pywebview` inside the venv,
  or use `python run.py` and a browser.
- **FTS index disabled** — your SQLite build lacks FTS5; search falls back to
  `LIKE` and `/api/health` reports `fts_enabled: false`.
