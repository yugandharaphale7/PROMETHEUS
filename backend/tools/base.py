"""Shared types and path rules for PROMETHEUS computer actions."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable


class ToolExecutionError(Exception):
    """A tool refused or failed an action. The message is safe to show to the user."""


@dataclass(frozen=True)
class PreparedAction:
    """A validated action, described precisely enough for a human to approve."""

    params: dict[str, Any]
    summary: str
    scope: tuple[str, ...]
    consequences: str


@dataclass(frozen=True)
class Tool:
    name: str
    subsystem: str
    description: str
    risk: str
    parameters: dict[str, Any]
    prepare: Callable[[dict[str, Any], Path], PreparedAction]
    execute: Callable[[dict[str, Any], Path], str]

    def catalog_entry(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "subsystem": self.subsystem,
            "description": self.description,
            "risk": self.risk,
            "parameters": self.parameters,
        }


def resolve_in_workspace(workspace: Path, raw: Any) -> Path:
    """Resolve a user/model supplied path, refusing anything outside the workspace."""
    if raw is None:
        raw = "."
    if not isinstance(raw, str):
        raise ToolExecutionError("Path must be a string.")
    raw = raw.strip()
    if not raw:
        raw = "."
    if "\x00" in raw:
        raise ToolExecutionError("Path contains a null byte.")
    if raw.startswith("~"):
        raise ToolExecutionError("Home-directory paths are not allowed; use a path inside the workspace.")
    candidate = Path(raw)
    if candidate.is_absolute() or candidate.drive:
        raise ToolExecutionError(
            "Absolute paths are not allowed; use a path relative to the workspace."
        )
    root = workspace.resolve()
    target = (root / candidate).resolve()
    if target != root and not target.is_relative_to(root):
        raise ToolExecutionError("Path escapes the PROMETHEUS workspace.")
    return target


def workspace_relative(workspace: Path, target: Path) -> str:
    relative = target.resolve().relative_to(workspace.resolve())
    text = relative.as_posix()
    return "." if text in ("", ".") else text
