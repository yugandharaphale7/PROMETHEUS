"""Read-only filesystem actions confined to the PROMETHEUS workspace."""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from .base import (
    PreparedAction,
    Tool,
    ToolExecutionError,
    resolve_in_workspace,
    workspace_relative,
)

MAX_ENTRIES = 400
MAX_OUTPUT_CHARS = 12000


def _target(params: dict[str, Any], workspace: Path) -> tuple[str, Path]:
    raw = params.get("path", ".")
    target = resolve_in_workspace(workspace, raw)
    return workspace_relative(workspace, target), target


def _prepare(params: dict[str, Any], workspace: Path) -> PreparedAction:
    unexpected = set(params) - {"path"}
    if unexpected:
        raise ToolExecutionError(
            f"Unsupported parameter(s): {', '.join(sorted(unexpected))}"
        )
    relative, target = _target(params, workspace)
    if not target.exists():
        raise ToolExecutionError(f"Directory does not exist: {relative}")
    if not target.is_dir():
        raise ToolExecutionError(f"Not a directory: {relative}")
    scope = (
        f"Directory: {relative}",
        f"Resolved path: {target}",
        "Access: read-only directory listing",
        f"Limit: first {MAX_ENTRIES} entries",
    )
    return PreparedAction(
        params={"path": relative},
        summary=f"List directory contents of {relative}",
        scope=scope,
        consequences=(
            "Reads directory entry names, types and sizes. No file contents are read "
            "and nothing is created, modified or deleted."
        ),
    )


def _execute(params: dict[str, Any], workspace: Path) -> str:
    relative, target = _target(params, workspace)
    entries = []
    with os.scandir(target) as iterator:
        for entry in iterator:
            try:
                size = entry.stat(follow_symlinks=False).st_size
            except OSError:
                size = None
            if entry.is_symlink():
                kind = "link"
            elif entry.is_dir(follow_symlinks=False):
                kind = "dir"
            else:
                kind = "file"
            entries.append((kind, entry.name, size))

    entries.sort(key=lambda item: (item[0] != "dir", item[1].lower()))
    shown = entries[:MAX_ENTRIES]
    lines = [
        f"Directory: {relative}",
        f"Entries: {len(entries)}" + (f" (showing {len(shown)})" if len(shown) < len(entries) else ""),
        "",
    ]
    for kind, name, size in shown:
        label = {"dir": "d", "file": "f", "link": "l"}[kind]
        size_text = "" if kind != "file" or size is None else f"{_human_size(size):>10}"
        lines.append(f"{label}  {name + ('/' if kind == 'dir' else ''):<48}{size_text}")
    if not shown:
        lines.append("(empty directory)")
    output = "\n".join(lines)
    if len(output) > MAX_OUTPUT_CHARS:
        output = output[:MAX_OUTPUT_CHARS] + "\n... output truncated"
    return output


def _human_size(size: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024.0
    return f"{size:.1f} GB"


LIST_DIRECTORY = Tool(
    name="files.list_directory",
    subsystem="computer",
    description="List the entries of a directory inside the PROMETHEUS workspace (read-only).",
    risk="read-only",
    parameters={
        "type": "object",
        "properties": {
            "path": {
                "type": "string",
                "description": "Directory path relative to the workspace root. Defaults to '.'.",
            }
        },
        "additionalProperties": False,
    },
    prepare=_prepare,
    execute=_execute,
)
