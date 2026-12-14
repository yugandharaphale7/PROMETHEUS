"""Conversational intelligence.

The Brain owns no provider-specific logic. It delegates to an adapter and
refuses to invent an answer when no provider is configured.
"""
from __future__ import annotations

import asyncio
from typing import Any

from ..ai.providers import OpenAICompatibleProvider, ProviderError


class ProviderNotConfigured(Exception):
    """Raised instead of fabricating a reply when no provider is available."""


class ProviderFailure(Exception):
    """Raised when a configured provider fails; the message is user-safe."""


class Brain:
    def __init__(
        self,
        provider: OpenAICompatibleProvider | None,
        model: str,
        timeout_seconds: float,
        problem: str | None = None,
    ) -> None:
        self._provider = provider
        self._model = model
        self._timeout = timeout_seconds
        self._problem = problem

    @property
    def configured(self) -> bool:
        return self._provider is not None

    @property
    def problem(self) -> str | None:
        return self._problem

    def describe(self) -> dict[str, Any]:
        return {
            "configured": self.configured,
            "model": self._model if self.configured else "",
            "endpoint": self._provider.base_url if self._provider else "",
            "problem": self._problem,
        }

    async def reply(self, messages: list[dict[str, str]]) -> str:
        if self._provider is None:
            raise ProviderNotConfigured(self._problem or "AI provider is not configured.")
        try:
            return await asyncio.to_thread(self._provider.chat, messages, self._timeout)
        except ProviderError as exc:
            raise ProviderFailure(str(exc)) from exc
