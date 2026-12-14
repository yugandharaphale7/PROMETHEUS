from __future__ import annotations

import importlib.util
import os
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def _env(tmp_path: Path, port: int) -> dict[str, str]:
    env = os.environ.copy()
    env.update(
        {
            "PROMETHEUS_PORT": str(port),
            "PROMETHEUS_DB": str(tmp_path / "launch.db"),
            "PROMETHEUS_WORKSPACE": str(tmp_path / "workspace"),
            "PROMETHEUS_API_BASE": "",
            "PROMETHEUS_API_KEY": "",
            "PROMETHEUS_MODEL": "",
            "PYTHONPATH": str(ROOT),
        }
    )
    return env


def _wait_for_health(port: int, timeout: float = 25.0) -> str | None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(
                f"http://127.0.0.1:{port}/api/health", timeout=1.0
            ) as response:
                if response.status == 200:
                    return response.read().decode()
        except OSError:
            time.sleep(0.2)
    return None


def _stop(proc: subprocess.Popen) -> None:
    proc.terminate()
    try:
        proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        proc.kill()


def test_browser_launch_serves_health_and_frontend(tmp_path):
    port = _free_port()
    proc = subprocess.Popen(
        [sys.executable, "run.py"],
        cwd=ROOT,
        env=_env(tmp_path, port),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    try:
        health = _wait_for_health(port)
        output = proc.stdout.read() if health is None and proc.stdout else ""
        assert health is not None, output
        assert '"status":"ok"' in health
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=5.0) as response:
            html = response.read().decode()
        assert 'id="globe"' in html
        assert "/app.js" in html
    finally:
        _stop(proc)


def test_public_bind_is_refused(tmp_path):
    env = _env(tmp_path, _free_port())
    env["PROMETHEUS_HOST"] = "0.0.0.0"
    result = subprocess.run(
        [sys.executable, "run.py"],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 2
    assert "Refusing to bind" in result.stderr


def test_desktop_public_bind_is_refused(tmp_path):
    env = _env(tmp_path, _free_port())
    env["PROMETHEUS_HOST"] = "0.0.0.0"
    result = subprocess.run(
        [sys.executable, "desktop.py"],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 2
    assert "Refusing to bind" in result.stderr


@pytest.mark.skipif(
    importlib.util.find_spec("webview") is not None,
    reason="pywebview is installed; the missing-package path does not apply",
)
def test_desktop_reports_missing_pywebview(tmp_path):
    port = _free_port()
    result = subprocess.run(
        [sys.executable, "desktop.py"],
        cwd=ROOT,
        env=_env(tmp_path, port),
        capture_output=True,
        text=True,
        timeout=90,
    )
    output = result.stdout + result.stderr
    assert result.returncode == 1
    assert "pywebview is not installed" in output
