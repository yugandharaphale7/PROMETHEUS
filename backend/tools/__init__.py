"""Registry of computer actions the model is allowed to propose.

A tool only becomes available to the model when it is registered here. Adding a
capability means adding a module, a `Tool` definition and one registry entry;
the orchestrator and security layer do not change.
"""
from __future__ import annotations

from typing import Any

from .base import PreparedAction, Tool, ToolExecutionError
from .files import LIST_DIRECTORY

TOOLS: dict[str, Tool] = {tool.name: tool for tool in (LIST_DIRECTORY,)}


def get_tool(name: str) -> Tool | None:
    return TOOLS.get(name)


def tool_catalog() -> list[dict[str, Any]]:
    return [tool.catalog_entry() for tool in TOOLS.values()]
