"""AI provider adapters.

All provider-specific wire details live in this module. Adding another backend
means adding a class with the same `chat(messages, timeout)` contract and a
branch in `create_provider`; nothing else in PROMETHEUS has to change.
"""
from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass

from ..config import APP_VERSION, Settings

MAX_RESPONSE_BYTES = 1_000_000
MAX_ERROR_DETAIL = 300


class ProviderError(Exception):
    """A provider failure whose message is safe to show to the user."""


class ProviderTimeout(ProviderError):
    pass


class ProviderUnreachable(ProviderError):
    pass


class ProviderHTTPError(ProviderError):
    pass


class ProviderInvalidResponse(ProviderError):
    pass


@dataclass(frozen=True)
class OpenAICompatibleProvider:
    """Chat Completions adapter using only the standard library."""

    base_url: str
    api_key: str
    model: str

    def endpoint(self) -> str:
        return self.base_url.rstrip("/") + "/chat/completions"

    def chat(self, messages: list[dict[str, str]], timeout: float) -> str:
        payload = {
            "model": self.model,
            "messages": messages,
            "temperature": 0.2,
            "stream": False,
        }
        request = urllib.request.Request(
            self.endpoint(),
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Accept": "application/json",
                "Authorization": f"Bearer {self.api_key}",
                "User-Agent": f"PROMETHEUS/{APP_VERSION}",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                body = response.read(MAX_RESPONSE_BYTES)
        except urllib.error.HTTPError as exc:
            raise ProviderHTTPError(
                f"Provider returned HTTP {exc.code}: {_error_detail(exc)}"
            ) from None
        except urllib.error.URLError as exc:
            if isinstance(exc.reason, TimeoutError):
                raise ProviderTimeout(
                    f"Provider did not respond within {timeout:.0f} seconds."
                ) from None
            raise ProviderUnreachable(f"Cannot reach the provider: {exc.reason}") from None
        except TimeoutError:
            raise ProviderTimeout(
                f"Provider did not respond within {timeout:.0f} seconds."
            ) from None
        except OSError as exc:
            raise ProviderUnreachable(f"Network error while contacting the provider: {exc}") from None

        return _parse_chat_completion(body)


def _parse_chat_completion(body: bytes) -> str:
    try:
        data = json.loads(body.decode("utf-8", errors="replace"))
    except json.JSONDecodeError:
        raise ProviderInvalidResponse("Provider returned a non-JSON response.") from None
    if not isinstance(data, dict):
        raise ProviderInvalidResponse("Provider returned an unexpected JSON payload.")
    choices = data.get("choices")
    if not isinstance(choices, list) or not choices:
        raise ProviderInvalidResponse("Provider response contained no choices.")
    first = choices[0]
    message = first.get("message") if isinstance(first, dict) else None
    content = message.get("content") if isinstance(message, dict) else None
    if not isinstance(content, str) or not content.strip():
        raise ProviderInvalidResponse("Provider response contained no message content.")
    return content.strip()


def _error_detail(exc: urllib.error.HTTPError) -> str:
    try:
        raw = exc.read(MAX_ERROR_DETAIL).decode("utf-8", errors="replace")
    except Exception:
        return exc.reason or "no detail"
    try:
        parsed = json.loads(raw)
        message = parsed.get("error", {}).get("message") if isinstance(parsed, dict) else None
        if isinstance(message, str) and message:
            raw = message
    except json.JSONDecodeError:
        pass
    return " ".join(raw.split())[:MAX_ERROR_DETAIL] or "no detail"


def create_provider(settings: Settings) -> tuple[OpenAICompatibleProvider | None, str | None]:
    """Build the configured provider, or explain why it is unavailable."""
    if not settings.provider_configured:
        return None, (
            "AI provider is not configured. Set PROMETHEUS_API_BASE, "
            "PROMETHEUS_API_KEY and PROMETHEUS_MODEL in .env and restart PROMETHEUS."
        )
    base = settings.api_base.strip()
    parsed = urllib.parse.urlparse(base)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return None, "PROMETHEUS_API_BASE must be a valid http:// or https:// URL."
    return OpenAICompatibleProvider(
        base_url=base, api_key=settings.api_key, model=settings.model
    ), None
