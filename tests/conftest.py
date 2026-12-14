from __future__ import annotations

import json
import threading
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Iterator

import pytest
from fastapi.testclient import TestClient

from backend.config import Settings
from backend.main import create_app


@pytest.fixture()
def workspace(tmp_path: Path) -> Path:
    path = tmp_path / "workspace"
    path.mkdir()
    (path / "notes.txt").write_text("prometheus test notes", encoding="utf-8")
    (path / "projects").mkdir()
    (path / "projects" / "alpha.md").write_text("alpha", encoding="utf-8")
    return path


def make_settings(tmp_path: Path, workspace: Path, **overrides: Any) -> Settings:
    values = {
        "workspace_dir": workspace,
        "database_path": tmp_path / "prometheus-test.db",
        "allowed_hosts": ("testserver",),
    }
    values.update(overrides)
    return Settings(**values)


@contextmanager
def run_client(settings: Settings) -> Iterator[TestClient]:
    app = create_app(settings)
    with TestClient(app) as client:
        yield client


@pytest.fixture()
def client(tmp_path: Path, workspace: Path) -> Iterator[TestClient]:
    with run_client(make_settings(tmp_path, workspace)) as test_client:
        yield test_client


class _ProviderHandler(BaseHTTPRequestHandler):
    def do_POST(self) -> None:  # noqa: N802 - http.server API
        length = int(self.headers.get("Content-Length", "0"))
        body = self.rfile.read(length)
        self.server.requests.append(  # type: ignore[attr-defined]
            {"path": self.path, "headers": dict(self.headers), "body": body}
        )
        delay = self.server.delay  # type: ignore[attr-defined]
        if delay:
            import time

            time.sleep(delay)
        status = self.server.status  # type: ignore[attr-defined]
        payload = self.server.payload  # type: ignore[attr-defined]
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, *args: Any) -> None:
        pass


class FakeProvider:
    def __init__(self, status: int = 200, payload: bytes = b"{}", delay: float = 0.0) -> None:
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), _ProviderHandler)
        self.server.status = status  # type: ignore[attr-defined]
        self.server.payload = payload  # type: ignore[attr-defined]
        self.server.delay = delay  # type: ignore[attr-defined]
        self.server.requests = []  # type: ignore[attr-defined]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.server.server_port}/v1"

    @property
    def requests(self) -> list[dict[str, Any]]:
        return self.server.requests  # type: ignore[attr-defined]

    def __enter__(self) -> "FakeProvider":
        self.thread.start()
        return self

    def __exit__(self, *exc: Any) -> None:
        self.server.shutdown()
        self.server.server_close()


def chat_payload(reply: str, action: dict[str, Any] | None = None) -> bytes:
    return json.dumps(
        {"choices": [{"message": {"role": "assistant", "content": json.dumps({"reply": reply, "action": action})}}]}
    ).encode()
