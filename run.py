"""Launch PROMETHEUS in the browser.

The server binds to a loopback address only; PROMETHEUS refuses to listen on a
public interface.
"""
from __future__ import annotations

import sys

import uvicorn

from backend.config import LOCAL_HOSTS, load_settings
from backend.main import create_app


def main() -> int:
    settings = load_settings()
    if settings.host not in LOCAL_HOSTS:
        print(
            f"Refusing to bind to {settings.host!r}: PROMETHEUS only serves loopback addresses.",
            file=sys.stderr,
        )
        return 2
    settings.workspace_dir.mkdir(parents=True, exist_ok=True)
    print(f"PROMETHEUS http://{settings.host}:{settings.port}  (Ctrl+C to stop)")
    uvicorn.run(
        create_app(settings),
        host=settings.host,
        port=settings.port,
        log_level="info",
        access_log=False,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
