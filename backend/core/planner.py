"""Turns a user message into a conversational reply and at most one proposed action.

Two planners exist by design:

* a deterministic local matcher for the built-in read-only action, which works
  without any AI provider, and
* the cloud model, constrained to a strict JSON protocol and the tool catalog.

Neither planner can execute anything. They only return a proposal that the
security broker must record and the user must approve.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any

from ..tools import tool_catalog
from .brain import Brain, ProviderFailure

DIRECTORY_INTENT = re.compile(
    r"\b(list|show|inspect|enumerate|scan|what(?:'s| is)?\s+in|contents\s+of)\b"
    r"[^.\n]*\b(files?|folder|director(?:y|ies)|dir|workspace)\b",
    re.IGNORECASE,
)
PATH_HINT = re.compile(r"\b(?:in|inside|at|under|of)\s+([^\s,;]+)", re.IGNORECASE)
QUOTED_PATH = re.compile(r"[\"']([^\"']+)[\"']")
STOPWORDS = {
    "the", "a", "an", "my", "this", "that", "these", "those", "your",
    "workspace", "folder", "directory", "dir", "files", "file", "root",
    "prometheus", "current", "here", "now", "please",
}

NOT_CONFIGURED_REPLY = (
    "AI reasoning is unavailable because no provider is configured. Set "
    "PROMETHEUS_API_BASE, PROMETHEUS_API_KEY and PROMETHEUS_MODEL in .env, then "
    "restart PROMETHEUS. The local read-only action still works: type "
    '"list files in the workspace".'
)


@dataclass(frozen=True)
class Plan:
    reply: str
    source: str
    action: dict[str, Any] | None = None
    error: str | None = None


class Planner:
    def __init__(self, brain: Brain) -> None:
        self._brain = brain

    def local_intent(self, message: str) -> Plan | None:
        if not DIRECTORY_INTENT.search(message):
            return None
        path = _extract_path(message)
        return Plan(
            reply=(
                f"Directory inspection is a computer action and needs your approval. "
                f"Review the proposal for \u201c{path}\u201d below, then approve or deny it."
            ),
            source="local",
            action={"tool": "files.list_directory", "params": {"path": path}},
        )

    async def provider_plan(
        self, message: str, history: list[dict[str, Any]]
    ) -> Plan:
        if not self._brain.configured:
            return Plan(
                reply=NOT_CONFIGURED_REPLY,
                source="system",
                error=self._brain.problem or "provider_not_configured",
            )
        try:
            text = await self._brain.reply(self._messages(message, history))
        except ProviderFailure as exc:
            return Plan(reply=f"Provider error: {exc}", source="system", error="provider_error")

        reply, action = _parse_model_reply(text)
        return Plan(reply=reply, source="provider", action=action)

    def _messages(self, message: str, history: list[dict[str, Any]]) -> list[dict[str, str]]:
        messages = [{"role": "system", "content": _system_prompt()}]
        for item in history[-10:]:
            role = item.get("role")
            content = item.get("content")
            if role in ("user", "assistant") and isinstance(content, str):
                messages.append({"role": role, "content": content[:4000]})
        messages.append({"role": "user", "content": message})
        return messages


def _system_prompt() -> str:
    catalog = json.dumps(tool_catalog(), indent=2)
    return (
        "You are PROMETHEUS, a personal intelligence system running locally on the "
        "user's computer. Answer concisely and factually. You cannot act on the "
        "computer directly: you may only propose ONE action per reply, and it runs "
        "only after the user explicitly approves it.\n\n"
        "Respond with a single JSON object and nothing else, using one of these shapes:\n"
        '{"reply": "<answer>", "action": null}\n'
        '{"reply": "<what you propose and why>", "action": {"tool": "<name>", "params": {...}}}\n\n'
        f"Available tools:\n{catalog}\n\n"
        "Rules:\n"
        "- Use only tools from the list. Never invent tool names or parameters.\n"
        "- Paths must be relative to the workspace root. Absolute paths, '..' and '~' are rejected.\n"
        "- Never claim an action has run. It only runs after approval.\n"
        "- If no action is needed, use \"action\": null.\n"
        "- Keep \"reply\" under 120 words unless the user asks for detail."
    )


def _extract_path(message: str) -> str:
    quoted = QUOTED_PATH.search(message)
    if quoted:
        candidate = quoted.group(1).strip()
        if candidate:
            return candidate
    hint = PATH_HINT.search(message)
    if hint:
        candidate = hint.group(1).strip().rstrip(".,;:!?")
        if candidate and candidate.lower() not in STOPWORDS:
            return candidate
    return "."


def _parse_model_reply(text: str) -> tuple[str, dict[str, Any] | None]:
    payload = _extract_json(text)
    if payload is None:
        return text.strip(), None
    reply = payload.get("reply")
    if not isinstance(reply, str) or not reply.strip():
        reply = text.strip()
    action = payload.get("action")
    if not isinstance(action, dict):
        return reply.strip(), None
    tool = action.get("tool")
    params = action.get("params", {})
    if not isinstance(tool, str) or not tool.strip() or not isinstance(params, dict):
        return reply.strip(), None
    return reply.strip(), {"tool": tool.strip(), "params": params}


def _extract_json(text: str) -> dict[str, Any] | None:
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```[A-Za-z0-9_-]*\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    start = cleaned.find("{")
    if start == -1:
        return None
    try:
        value, _ = json.JSONDecoder().raw_decode(cleaned[start:])
    except json.JSONDecodeError:
        return None
    return value if isinstance(value, dict) else None
