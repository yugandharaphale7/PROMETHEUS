"""Telemetry for the PROMETHEUS process.

These readings describe the application itself. They are not computer actions,
so they are served without an approval step.
"""
from __future__ import annotations

import os
import platform
import time
from typing import Any


def process_rss_bytes() -> int | None:
    if os.name == "nt":
        return _windows_rss_bytes()
    try:
        with open("/proc/self/status", encoding="ascii") as status:
            for line in status:
                if line.startswith("VmRSS:"):
                    return int(line.split()[1]) * 1024
    except (OSError, ValueError):
        return None
    return None


def _windows_rss_bytes() -> int | None:
    try:
        import ctypes
        from ctypes import wintypes

        class ProcessMemoryCounters(ctypes.Structure):
            _fields_ = [
                ("cb", wintypes.DWORD),
                ("PageFaultCount", wintypes.DWORD),
                ("PeakWorkingSetSize", ctypes.c_size_t),
                ("WorkingSetSize", ctypes.c_size_t),
                ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                ("PagefileUsage", ctypes.c_size_t),
                ("PeakPagefileUsage", ctypes.c_size_t),
            ]

        counters = ProcessMemoryCounters()
        counters.cb = ctypes.sizeof(ProcessMemoryCounters)
        process = ctypes.windll.kernel32.GetCurrentProcess()
        ok = ctypes.windll.psapi.GetProcessMemoryInfo(
            process, ctypes.byref(counters), counters.cb
        )
        return int(counters.WorkingSetSize) if ok else None
    except Exception:
        return None


def telemetry(started_at: float, stats: dict[str, Any]) -> dict[str, Any]:
    load = os.getloadavg()[0] if hasattr(os, "getloadavg") else None
    return {
        "uptime_seconds": round(max(0.0, time.monotonic() - started_at), 1),
        "cpu_count": os.cpu_count(),
        "load_1m": round(load, 2) if load is not None else None,
        "rss_bytes": process_rss_bytes(),
        "python_version": platform.python_version(),
        "platform": platform.system(),
        "database_bytes": stats.get("database_bytes", 0),
    }
