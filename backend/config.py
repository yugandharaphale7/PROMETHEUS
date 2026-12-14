"""Runtime configuration for PROMETHEUS.

Every value comes from the environment, optionally seeded from a `.env` file in
the project root. This module performs no network access and never logs secrets.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
FRONTEND_DIR = PROJECT_ROOT / "frontend"
DATA_DIR = PROJECT_ROOT / "data"
DEFAULT_WORKSPACE = DATA_DIR / "workspace"
DEFAULT_DATABASE = DATA_DIR / "prometheus.db"

APP_NAME = "PROMETHEUS"
APP_VERSION = "1.0.0"

LOCAL_HOSTS = ("127.0.0.1", "localhost", "::1")


def load_env_file(path: Path) -> None:
    """Load KEY=VALUE pairs without overriding variables already in the environment."""
    if not path.is_file():
        return
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        if key and key not in os.environ:
            os.environ[key] = value.strip().strip('"').strip("'")


def _env_path(name: str, default: Path) -> Path:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    path = Path(raw).expanduser()
    return path if path.is_absolute() else (PROJECT_ROOT / path)


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, "").strip() or default)
    except ValueError:
        return default


def _env_hosts(name: str, default: tuple[str, ...]) -> tuple[str, ...]:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    return tuple(item.strip() for item in raw.split(",") if item.strip())


@dataclass(frozen=True)
class Settings:
    api_base: str = ""
    api_key: str = ""
    model: str = ""
    host: str = "127.0.0.1"
    port: int = 8765
    workspace_dir: Path = DEFAULT_WORKSPACE
    database_path: Path = DEFAULT_DATABASE
    approval_ttl_seconds: int = 180
    request_timeout_seconds: float = 45.0
    allowed_hosts: tuple[str, ...] = LOCAL_HOSTS

    @property
    def provider_configured(self) -> bool:
        return bool(self.api_base and self.api_key and self.model)


def load_settings() -> Settings:
    load_env_file(PROJECT_ROOT / ".env")
    return Settings(
        api_base=os.environ.get("PROMETHEUS_API_BASE", "").strip(),
        api_key=os.environ.get("PROMETHEUS_API_KEY", "").strip(),
        model=os.environ.get("PROMETHEUS_MODEL", "").strip(),
        host=os.environ.get("PROMETHEUS_HOST", "127.0.0.1").strip() or "127.0.0.1",
        port=_env_int("PROMETHEUS_PORT", 8765),
        workspace_dir=_env_path("PROMETHEUS_WORKSPACE", DEFAULT_WORKSPACE),
        database_path=_env_path("PROMETHEUS_DB", DEFAULT_DATABASE),
        approval_ttl_seconds=_env_int("PROMETHEUS_APPROVAL_TTL", 180),
        request_timeout_seconds=float(_env_int("PROMETHEUS_REQUEST_TIMEOUT", 45)),
        allowed_hosts=_env_hosts("PROMETHEUS_ALLOWED_HOSTS", LOCAL_HOSTS),
    )
