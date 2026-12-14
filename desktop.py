"""Launch PROMETHEUS in a native desktop window via pywebview.

Runs the same FastAPI application and frontend as browser mode; only the shell
differs. Requires the optional pywebview package.
"""
from __future__ import annotations

import sys
import threading
import time
import urllib.error
import urllib.request

import uvicorn

from backend.config import LOCAL_HOSTS, load_settings
from backend.main import create_app

WINDOW_WIDTH = 1440
WINDOW_HEIGHT = 920


def _wait_until_ready(url: str, timeout: float = 15.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(f"{url}/api/health", timeout=1.0) as response:
                if response.status == 200:
                    return True
        except (urllib.error.URLError, OSError):
            time.sleep(0.2)
    return False


def main() -> int:
    settings = load_settings()
    if settings.host not in LOCAL_HOSTS:
        print(
            f"Refusing to bind to {settings.host!r}: PROMETHEUS only serves loopback addresses.",
            file=sys.stderr,
        )
        return 2
    settings.workspace_dir.mkdir(parents=True, exist_ok=True)

    url = f"http://{settings.host}:{settings.port}"
    server = uvicorn.Server(
        uvicorn.Config(create_app(settings), host=settings.host, port=settings.port, log_level="warning")
    )
    thread = threading.Thread(target=server.run, name="prometheus-uvicorn", daemon=True)
    thread.start()

    if not _wait_until_ready(url):
        print(f"PROMETHEUS backend did not start on {url}.", file=sys.stderr)
        server.should_exit = True
        return 1

    try:
        import webview
    except ImportError:
        print(
            "pywebview is not installed. Install it with: pip install pywebview\n"
            f"Or open {url} in a browser.",
            file=sys.stderr,
        )
        server.should_exit = True
        return 1

    print(f"PROMETHEUS desktop window {url}")
    webview.create_window(
        "PROMETHEUS",
        url,
        width=WINDOW_WIDTH,
        height=WINDOW_HEIGHT,
        min_size=(1024, 720),
        background_color="#080B10",
    )
    webview.start()
    server.should_exit = True
    thread.join(timeout=5.0)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
