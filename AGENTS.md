# AGENTS.md — PROMETHEUS repository notes

## Run and test

- Target interpreter: Python 3.13.
- Install: `pip install -r requirements.txt` (pywebview is Windows-only).
- Browser mode: `python run.py` → http://127.0.0.1:8765
- Desktop mode: `python desktop.py` (requires pywebview; degrades cleanly).
- Tests: `python -m pytest -q` (38 tests).
- Config comes from `.env` at the project root; copy `.env.example`.
- Never bind to a non-loopback host; launchers enforce this.

## Architecture facts

- `backend/main.py:create_app(settings)` builds the app; `run.py` and
  `desktop.py` pass the app object to uvicorn. Tests call
  `create_app(Settings(...))` with a temp DB/workspace.
- `Orchestrator` is the only component allowed to execute a tool. It executes
  only the record returned by `PermissionBroker.claim(id)`.
- `PermissionBroker` stores canonical JSON params plus a SHA-256 fingerprint.
  `Database.claim_approval()` atomically transitions pending → used with
  `BEGIN IMMEDIATE`, checking expiry. Do not add a path that executes a tool
  without claiming an approval.
- `Database.list_pending_approvals()` sweeps expired rows to `expired` before
  selecting. `Orchestrator.__init__` calls `_sync_computer()` so a restart with
  a pending approval shows Computer as `waiting`.
- The only tool is `files.list_directory`; paths are confined by
  `resolve_in_workspace()` (rejects absolute, drive, `~`, null, `..`, symlink
  escapes).
- Provider wire details live only in `backend/ai/providers.py` (stdlib urllib).
  `Brain` must raise instead of fabricating replies when unconfigured.
- API keys must never appear in `/api/status`, SSE payloads, or the frontend.

## Frontend facts

- Three.js is vendored at `frontend/vendor/three.module.min.js`; no CDN.
- `frontend/app.js` renders all UI with `textContent`/DOM APIs; no `innerHTML`.
- Globe renders only while the page is visible; status polls every 8 s.
- Approval cards are created by `ensureApprovalCard(action, reveal)`. Do NOT put
  `data-expires` on the card element: the global countdown updater selects
  `[data-expires]` and would replace the card's children with the countdown text.
- `state.sending` suppresses SSE-created cards so the chat response can create
  the card after the assistant message.
- Decided cards hide their buttons and are not re-rendered on reload; pending
  approvals are re-rendered from `/api/status`.

## Style and constraints

- Keep the dependency list minimal; prefer the standard library.
- Do not add placeholder UI or fake subsystem behaviour. Unimplemented
  subsystems stay `unavailable`.
- Preserve the exact color palette defined in `frontend/style.css`.
- Static assets are served with `Cache-Control: no-store`; keep it while
  iterating on the frontend.
- `data/` is gitignored except `data/workspace/.gitkeep`.
