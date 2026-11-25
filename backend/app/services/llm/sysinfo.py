"""Free physical RAM, without extra dependencies. None means "unknown" (callers must not block on unknown)."""

from __future__ import annotations

import ctypes
import sys


class _WinMemory(ctypes.Structure):
    _fields_ = [  # noqa: RUF012
        ("dwLength", ctypes.c_ulong),
        ("dwMemoryLoad", ctypes.c_ulong),
        ("ullTotalPhys", ctypes.c_ulonglong),
        ("ullAvailPhys", ctypes.c_ulonglong),
        ("ullTotalPageFile", ctypes.c_ulonglong),
        ("ullAvailPageFile", ctypes.c_ulonglong),
        ("ullTotalVirtual", ctypes.c_ulonglong),
        ("ullAvailVirtual", ctypes.c_ulonglong),
        ("sullAvailExtendedVirtual", ctypes.c_ulonglong),
    ]


def free_ram_gb() -> float | None:
    try:
        if sys.platform == "win32":
            mem = _WinMemory()
            mem.dwLength = ctypes.sizeof(_WinMemory)
            if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(mem)):  # type: ignore[attr-defined,unused-ignore]
                return None
            return round(float(mem.ullAvailPhys) / 1024**3, 2)
        with open("/proc/meminfo", encoding="ascii") as handle:
            for line in handle:
                if line.startswith("MemAvailable:"):
                    return round(float(int(line.split()[1])) / 1024**2, 2)
    except Exception:
        return None
    return None
