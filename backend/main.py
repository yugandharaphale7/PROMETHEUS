"""FastAPI application for PROMETHEUS."""
from __future__ import annotations

import asyncio
import json
import re
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, field_validator

from .ai.providers import create_provider
from .config import APP_NAME, APP_VERSION, FRONTEND_DIR, Settings, load_settings
from .core.brain import Brain
from .core.events import EventManager
from .core.orchestrator import Orchestrator
from .memory.database import Database, utc_now
from .security.permissions import (
    ActionRejected,
    ApprovalError,
    ApprovalExpired,
    ApprovalNotFound,
    PermissionBroker,
)

CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data:; connect-src 'self'; font-src 'self'; object-src 'none'; "
    "base-uri 'none'; frame-ancestors 'none'; form-action 'self'"
)


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=4000)
    conversation_id: str | None = Field(default=None, max_length=64)

    @field_validator("message")
    @classmethod
    def _message_not_blank(cls, value: str) -> str:
        text = value.strip()
        if not text:
            raise ValueError("Message must not be empty.")
        return text

    @field_validator("conversation_id")
    @classmethod
    def _conversation_id_shape(cls, value: str | None) -> str | None:
        if value is None:
            return None
        if not re.fullmatch(r"[A-Za-z0-9_-]{8,64}", value):
            raise ValueError("Conversation id must be 8-64 characters of [A-Za-z0-9_-].")
        return value


class PreferenceRequest(BaseModel):
    key: str = Field(min_length=1, max_length=64)
    value: Any

    @field_validator("key")
    @classmethod
    def _key_shape(cls, value: str) -> str:
        if not re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", value):
            raise ValueError("Preference key must match [A-Za-z0-9_.-].")
        return value


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or load_settings()
    settings.workspace_dir.mkdir(parents=True, exist_ok=True)

    db = Database(settings.database_path)
    events = EventManager(db)
    provider, provider_problem = create_provider(settings)
    brain = Brain(
        provider, settings.model, settings.request_timeout_seconds, provider_problem
    )
    broker = PermissionBroker(db, settings.approval_ttl_seconds)
    orchestrator = Orchestrator(settings, db, events, broker, brain)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        await orchestrator.start()
        yield

    app = FastAPI(
        title=APP_NAME,
        version=APP_VERSION,
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    app.state.settings = settings
    app.state.db = db
    app.state.events = events
    app.state.orchestrator = orchestrator

    @app.middleware("http")
    async def guard(request: Request, call_next):
        hostname = _hostname(request.headers.get("host", ""))
        if not _host_allowed(hostname, settings.allowed_hosts):
            return JSONResponse({"detail": "Host not allowed."}, status_code=421)
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Content-Security-Policy"] = CSP
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/api/health")
    async def health() -> dict[str, Any]:
        return {
            "status": "ok",
            "app": APP_NAME,
            "version": APP_VERSION,
            "time": utc_now(),
            "provider_configured": brain.configured,
            "fts_enabled": db.fts_enabled,
        }

    @app.get("/api/status")
    async def status() -> dict[str, Any]:
        return orchestrator.status()

    @app.post("/api/chat")
    async def chat(payload: ChatRequest) -> dict[str, Any]:
        return await orchestrator.handle_message(payload.message, payload.conversation_id)

    @app.post("/api/actions/{action_id}/approve")
    async def approve(action_id: str) -> dict[str, Any]:
        try:
            return await orchestrator.approve(action_id)
        except ApprovalError as exc:
            raise HTTPException(status_code=_status_for(exc), detail=str(exc)) from None

    @app.post("/api/actions/{action_id}/deny")
    async def deny(action_id: str) -> dict[str, Any]:
        try:
            return await orchestrator.deny(action_id)
        except ApprovalError as exc:
            raise HTTPException(status_code=_status_for(exc), detail=str(exc)) from None

    @app.get("/api/approvals")
    async def approvals() -> dict[str, Any]:
        return {"approvals": broker.pending()}

    @app.get("/api/messages")
    async def messages(limit: int = Query(default=50, ge=1, le=200)) -> dict[str, Any]:
        return {"messages": db.recent_messages(limit)}

    @app.get("/api/executions")
    async def executions(limit: int = Query(default=20, ge=1, le=100)) -> dict[str, Any]:
        return {"executions": db.recent_executions(limit)}

    @app.get("/api/events/recent")
    async def recent_events(limit: int = Query(default=30, ge=1, le=200)) -> dict[str, Any]:
        return {"events": db.recent_events(limit)}

    @app.get("/api/memory/search")
    async def memory_search(
        q: str = Query(min_length=1, max_length=200),
        limit: int = Query(default=20, ge=1, le=50),
    ) -> dict[str, Any]:
        return {"query": q, "results": db.search_messages(q, limit)}

    @app.get("/api/preferences")
    async def preferences() -> dict[str, Any]:
        return db.get_preferences()

    @app.put("/api/preferences")
    async def set_preference(payload: PreferenceRequest) -> dict[str, Any]:
        return db.set_preference(payload.key, payload.value)

    @app.get("/api/events")
    async def event_stream(request: Request) -> StreamingResponse:
        async def generate():
            async with events.subscribe() as queue:
                yield "retry: 3000\n\n"
                yield _sse(
                    {
                        "kind": "stream.open",
                        "subsystem": "core",
                        "level": "info",
                        "message": "Event stream connected",
                        "created_at": utc_now(),
                        "payload": {},
                    }
                )
                while True:
                    if await request.is_disconnected():
                        break
                    try:
                        event = await asyncio.wait_for(queue.get(), timeout=15.0)
                    except asyncio.TimeoutError:
                        yield ": heartbeat\n\n"
                        continue
                    yield _sse(event)

        return StreamingResponse(
            generate(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
        )

    if FRONTEND_DIR.is_dir():
        app.mount("/", StaticFiles(directory=FRONTEND_DIR, html=True), name="frontend")

    return app


def _sse(event: dict[str, Any]) -> str:
    return f"data: {json.dumps(event, ensure_ascii=False)}\n\n"


def _status_for(exc: ApprovalError) -> int:
    if isinstance(exc, ApprovalNotFound):
        return 404
    if isinstance(exc, ApprovalExpired):
        return 410
    if isinstance(exc, ActionRejected):
        return 400
    return 409


def _hostname(host_header: str) -> str:
    if host_header.startswith("["):
        end = host_header.find("]")
        return host_header[1:end].lower() if end != -1 else host_header.lower()
    return host_header.split(":", 1)[0].lower()


def _host_allowed(hostname: str, allowed: tuple[str, ...]) -> bool:
    if not hostname:
        return False
    for pattern in allowed:
        if pattern.startswith("*."):
            if hostname.endswith(pattern[1:]):
                return True
        elif hostname == pattern:
            return True
    return False


app = create_app()
