"""PROMETHEUS orchestrator.

Coordinates the conversation flow, the approval broker, tool execution and
persistence. It is the only place that may execute a computer action, and it
executes only the exact action stored in an approved record.
"""
from __future__ import annotations

import asyncio
import json
import time
import uuid
from dataclasses import dataclass
from typing import Any

from ..config import APP_NAME, APP_VERSION, Settings
from ..memory.database import Database, utc_now
from ..security.permissions import (
    ActionRejected,
    PermissionBroker,
    canonical_params,
)
from ..tools import get_tool, tool_catalog
from ..tools.base import ToolExecutionError
from ..tools.system import telemetry
from .brain import Brain
from .events import EventManager
from .planner import Plan, Planner

EXECUTION_TIMEOUT_SECONDS = 30.0


@dataclass(frozen=True)
class Subsystem:
    id: str
    name: str
    role: str
    capabilities: tuple[str, ...]
    connections: tuple[str, ...]


SUBSYSTEMS: tuple[Subsystem, ...] = (
    Subsystem(
        "core",
        "Core",
        "Routes messages, approvals and tool execution.",
        ("message routing", "approval workflow", "event stream"),
        ("memory", "reasoning", "computer", "security", "automation"),
    ),
    Subsystem(
        "memory",
        "Memory",
        "Persistent SQLite history for conversations, events and executions.",
        ("conversation history", "event log", "full-text search", "preferences"),
        ("core", "reasoning"),
    ),
    Subsystem(
        "reasoning",
        "Reasoning",
        "Cloud AI adapter for language understanding and action proposals.",
        ("chat completions", "action proposals", "provider abstraction"),
        ("core", "memory", "computer"),
    ),
    Subsystem(
        "computer",
        "Computer",
        "Approved local actions inside the workspace.",
        ("directory listing (read-only)", "workspace confinement"),
        ("core", "reasoning", "security"),
    ),
    Subsystem(
        "research",
        "Research",
        "Web research tools.",
        (),
        ("core",),
    ),
    Subsystem(
        "github",
        "GitHub",
        "Repository inspection and publishing.",
        (),
        ("core", "computer"),
    ),
    Subsystem(
        "voice",
        "Voice",
        "Speech input and output.",
        (),
        ("core",),
    ),
    Subsystem(
        "automation",
        "Automation",
        "Scheduled tasks and triggers.",
        (),
        ("core", "security"),
    ),
    Subsystem(
        "security",
        "Security",
        "Approval validation, single-use tokens and the execution audit trail.",
        ("approval tokens", "expiry", "execution audit"),
        ("core", "computer", "automation"),
    ),
)

NOT_IMPLEMENTED = ("research", "github", "voice", "automation")


class Orchestrator:
    def __init__(
        self,
        settings: Settings,
        db: Database,
        events: EventManager,
        broker: PermissionBroker,
        brain: Brain,
    ) -> None:
        self.settings = settings
        self.db = db
        self.events = events
        self.broker = broker
        self.brain = brain
        self.planner = Planner(brain)
        self.started_at = time.monotonic()
        self.started_at_iso = utc_now()
        self._states: dict[str, dict[str, str]] = {}
        for subsystem in SUBSYSTEMS:
            if subsystem.id in NOT_IMPLEMENTED:
                self._states[subsystem.id] = {
                    "state": "unavailable",
                    "detail": "Not implemented in V1.",
                }
            elif subsystem.id == "reasoning" and not brain.configured:
                self._states[subsystem.id] = {
                    "state": "unavailable",
                    "detail": brain.problem or "No provider configured.",
                }
            else:
                self._states[subsystem.id] = {"state": "idle", "detail": "Ready."}
        self._sync_computer()

    async def start(self) -> None:
        await self.events.publish(
            "system.ready",
            "core",
            f"PROMETHEUS {APP_VERSION} online on {self.settings.host}:{self.settings.port}",
            payload={"provider_configured": self.brain.configured},
        )

    # -- conversation -----------------------------------------------------
    async def handle_message(
        self, text: str, conversation_id: str | None = None
    ) -> dict[str, Any]:
        conversation_id = conversation_id or uuid.uuid4().hex
        history = self.db.conversation_messages(conversation_id, 10)

        self._set("core", "active", "Processing message")
        self._set("memory", "active", "Writing conversation record")
        self.db.add_message(conversation_id, "user", text)
        await self.events.publish(
            "message.received",
            "core",
            f"User message received ({len(text)} characters)",
            payload={"conversation_id": conversation_id},
        )

        plan = self.planner.local_intent(text)
        if plan is None:
            if self.brain.configured:
                self._set("reasoning", "active", f"Requesting {self.brain.describe()['model']}")
            plan = await self.planner.provider_plan(text, history)
            if plan.error == "provider_error":
                self._set("reasoning", "failed", plan.reply)
                await self.events.publish(
                    "provider.error", "reasoning", plan.reply, "error"
                )
            elif plan.error:
                self._set("reasoning", "unavailable", plan.reply)
            else:
                self._set(
                    "reasoning",
                    "idle",
                    f"Answered via {self.brain.describe()['model']}",
                )

        action = None
        error = plan.error
        if plan.action is not None:
            try:
                action = self._propose(plan.action["tool"], plan.action["params"])
                await self.events.publish(
                    "approval.requested",
                    "security",
                    f"Approval required: {action['summary']}",
                    "warning",
                    payload={"action": action},
                )
                self._set("computer", "waiting", f"Awaiting approval: {action['summary']}")
                self._set("security", "idle", "Approval pending")
            except ActionRejected as exc:
                plan = Plan(
                    reply=f"{plan.reply}\n\nAction rejected: {exc}",
                    source=plan.source,
                    action=None,
                    error="action_rejected",
                )
                error = "action_rejected"
                self._set("computer", "failed", str(exc))
                await self.events.publish(
                    "action.rejected", "security", str(exc), "warning"
                )

        self.db.add_message(
            conversation_id,
            "assistant",
            plan.reply,
            meta={
                "source": plan.source,
                "action_id": action["id"] if action else None,
                "error": error,
            },
        )
        self._set("core", "idle", "Ready")
        self._set("memory", "idle", "History persisted")
        self._sync_computer()
        await self.events.publish(
            "message.replied",
            "reasoning" if plan.source == "provider" else "core",
            f"Reply delivered via {plan.source}",
            "success" if error is None else "warning",
            payload={"conversation_id": conversation_id, "action": bool(action)},
        )

        return {
            "conversation_id": conversation_id,
            "reply": plan.reply,
            "source": plan.source,
            "action": action,
            "error": error,
            "provider": self.brain.describe(),
        }

    def _propose(self, tool_name: str, params: Any) -> dict[str, Any]:
        tool = get_tool(tool_name)
        if tool is None:
            raise ActionRejected(f"Unknown tool '{tool_name}'. Nothing was proposed.")
        if not isinstance(params, dict):
            raise ActionRejected("Action parameters must be an object.")
        try:
            prepared = tool.prepare(params, self.settings.workspace_dir)
        except ToolExecutionError as exc:
            raise ActionRejected(str(exc)) from exc
        return self.broker.propose(
            tool=tool.name,
            params=prepared.params,
            summary=prepared.summary,
            scope=prepared.scope,
            consequences=prepared.consequences,
            risk=tool.risk,
        ).to_dict()

    # -- approvals --------------------------------------------------------
    async def approve(self, approval_id: str) -> dict[str, Any]:
        """Consume the approval and execute exactly the stored action.

        Raises ApprovalError subclasses when the token is unusable.
        """
        row = self.broker.claim(approval_id)
        tool = get_tool(row["tool"])
        if tool is None:
            raise ActionRejected(f"Tool '{row['tool']}' is no longer registered.")

        params = json.loads(row["params"])
        self._set("security", "active", "Validating approved action")
        started_at = utc_now()
        started = time.perf_counter()

        try:
            prepared = tool.prepare(params, self.settings.workspace_dir)
        except ToolExecutionError as exc:
            return self._record_failure(
                approval_id, row, params, str(exc), started_at, started
            )

        self._set("computer", "active", f"Executing {tool.name}")
        await self.events.publish(
            "execution.started",
            "computer",
            f"Executing {prepared.summary}",
            payload={"approval_id": approval_id, "tool": tool.name},
        )

        status = "success"
        output: str | None = None
        error: str | None = None
        try:
            output = await asyncio.wait_for(
                asyncio.to_thread(tool.execute, prepared.params, self.settings.workspace_dir),
                timeout=EXECUTION_TIMEOUT_SECONDS,
            )
        except ToolExecutionError as exc:
            status, error = "failed", str(exc)
        except asyncio.TimeoutError:
            status, error = "failed", f"Action timed out after {EXECUTION_TIMEOUT_SECONDS:.0f} seconds."
        except Exception as exc:  # tool bugs must not take the backend down
            status, error = "failed", f"Tool failure: {exc.__class__.__name__}: {exc}"

        finished_at = utc_now()
        duration_ms = int((time.perf_counter() - started) * 1000)
        execution = self.db.add_execution(
            {
                "approval_id": approval_id,
                "tool": tool.name,
                "params": canonical_params(prepared.params),
                "status": status,
                "output": output,
                "error": error,
                "started_at": started_at,
                "finished_at": finished_at,
                "duration_ms": duration_ms,
            }
        )

        if status == "success":
            self._set("computer", "idle", f"Last action succeeded: {prepared.summary}")
            self._set("security", "idle", "Approval consumed and logged")
            await self.events.publish(
                "execution.succeeded",
                "computer",
                f"{prepared.summary} completed in {duration_ms} ms",
                "success",
                payload={"approval_id": approval_id, "tool": tool.name},
            )
        else:
            self._set("computer", "failed", error or "Action failed")
            self._set("security", "idle", "Execution failed after approval")
            await self.events.publish(
                "execution.failed",
                "computer",
                error or "Action failed",
                "error",
                payload={"approval_id": approval_id, "tool": tool.name},
            )

        return {
            "action_id": approval_id,
            "execution_id": execution["id"],
            "tool": tool.name,
            "summary": prepared.summary,
            "status": status,
            "output": output,
            "error": error,
            "duration_ms": duration_ms,
        }

    def _record_failure(
        self,
        approval_id: str,
        row: dict[str, Any],
        params: dict[str, Any],
        error: str,
        started_at: str,
        started: float,
    ) -> dict[str, Any]:
        finished_at = utc_now()
        duration_ms = int((time.perf_counter() - started) * 1000)
        execution = self.db.add_execution(
            {
                "approval_id": approval_id,
                "tool": row["tool"],
                "params": canonical_params(params),
                "status": "failed",
                "output": None,
                "error": error,
                "started_at": started_at,
                "finished_at": finished_at,
                "duration_ms": duration_ms,
            }
        )
        self._set("computer", "failed", error)
        self._set("security", "idle", "Approval consumed; validation failed")
        return {
            "action_id": approval_id,
            "execution_id": execution["id"],
            "tool": row["tool"],
            "summary": row["summary"],
            "status": "failed",
            "output": None,
            "error": error,
            "duration_ms": duration_ms,
        }

    async def deny(self, approval_id: str) -> dict[str, Any]:
        row = self.broker.deny(approval_id)
        self._sync_computer()
        self._set("security", "idle", "Approval denied by user")
        await self.events.publish(
            "approval.denied",
            "security",
            f"User denied: {row['summary']}",
            "warning",
            payload={"approval_id": approval_id},
        )
        return {"action_id": approval_id, "status": "denied", "summary": row["summary"]}

    # -- status -----------------------------------------------------------
    def status(self) -> dict[str, Any]:
        stats = self.db.stats()
        subsystems = []
        for subsystem in SUBSYSTEMS:
            state = self._states[subsystem.id]
            subsystems.append(
                {
                    "id": subsystem.id,
                    "name": subsystem.name,
                    "role": subsystem.role,
                    "capabilities": list(subsystem.capabilities),
                    "connections": list(subsystem.connections),
                    "state": state["state"],
                    "detail": state["detail"],
                }
            )
        executions = self.db.recent_executions(1)
        return {
            "app": {
                "name": APP_NAME,
                "version": APP_VERSION,
                "status": "online",
                "started_at": self.started_at_iso,
                "uptime_seconds": round(time.monotonic() - self.started_at, 1),
            },
            "provider": self.brain.describe(),
            "workspace": str(self.settings.workspace_dir),
            "database": {"path": str(self.settings.database_path), **stats},
            "telemetry": telemetry(self.started_at, stats),
            "subsystems": subsystems,
            "pending_approvals": self.broker.pending(),
            "last_execution": executions[0] if executions else None,
            "tools": tool_catalog(),
            "approval_ttl_seconds": self.settings.approval_ttl_seconds,
            "event_stream_clients": self.events.subscriber_count,
        }

    def _set(self, subsystem: str, state: str, detail: str) -> None:
        self._states[subsystem] = {"state": state, "detail": detail}

    def _sync_computer(self) -> None:
        pending = self.broker.pending()
        if pending:
            self._set(
                "computer", "waiting", f"{len(pending)} action(s) awaiting approval"
            )
        elif self._states["computer"]["state"] == "waiting":
            self._set("computer", "idle", "Ready")
