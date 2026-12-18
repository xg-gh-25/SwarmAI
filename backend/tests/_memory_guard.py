"""How much memory the machine has left for a test run, and whether it is short.

The test session's memory checks (``conftest``: the start refusal, the xdist worker count
and the watchdog's system check every few tests) all read these two functions, so the
answer is the same everywhere.

Linux and Windows: psutil's ``available`` (``MemAvailable`` on Linux), short below the
caller's floor.

macOS: psutil's ``available`` counts only free and inactive pages and leaves out what macOS
gives back on demand (purgeable, file-backed and compressible pages), so it reads far below
what the system can hand out: on a 36 GB Mac it said 11.1 GB while the kernel reported 60%
free, and on a 7 GB CI runner it fell under the 3 GB floor five tests into a healthy run and
aborted it. macOS states both figures itself:
- ``kern.memorystatus_level``: the percent of memory available (what ``memory_pressure``
  prints as "System-wide memory free percentage"); available = total x that percent.
- ``kern.memorystatus_vm_pressure_level``: 1 normal, 2 warn, 4 critical, the level jetsam
  acts on when it kills processes. Memory is short at critical, and at warn when the
  available figure is under the caller's floor: a busy Mac sits at warn with many GB still
  free (measured: warn at 37% of 36 GB free), and refusing every run there would stop normal
  work for no danger, while a small machine at warn has little room left.
When a sysctl cannot be read, the psutil figure and the floor decide, as on Linux.
"""
from __future__ import annotations

import ctypes
import sys
from typing import Optional

try:
    import psutil
except ImportError:  # pragma: no cover - psutil is a dev dependency
    psutil = None

PRESSURE_WARN = 2
PRESSURE_CRITICAL = 4

# Fixed at import: the watchdog checks run while a test may still patch ``sys.platform``
# (a simulated Windows or Linux), and a Mac must not then be judged by psutil's figure.
_LIBC = None
if sys.platform == "darwin":
    try:
        _LIBC = ctypes.CDLL(None)
    except OSError:  # pragma: no cover
        _LIBC = None


def _sysctl_int(name: str) -> Optional[int]:
    """A macOS integer sysctl, or None when it cannot be read (or this is not macOS)."""
    if _LIBC is None:
        return None
    libc = _LIBC
    try:
        value = ctypes.c_int(0)
        size = ctypes.c_size_t(ctypes.sizeof(value))
        rc = libc.sysctlbyname(name.encode(), ctypes.byref(value), ctypes.byref(size), None, 0)
    except (OSError, AttributeError):
        return None
    return value.value if rc == 0 else None


def _psutil_memory():
    if psutil is None:
        return None
    try:
        return psutil.virtual_memory()
    except Exception:  # noqa: BLE001 - an unreadable figure is "unknown", never a crash
        return None


# The readers are bound as default arguments when the functions are defined, never looked
# up at call time: the session's watchdog calls ``short`` while a test may still patch this
# module (a test of this guard did, and the watchdog then read its fake pressure and ended
# the whole run). A test passes its own readers instead.
def available_bytes(sysctl=_sysctl_int, memory=_psutil_memory) -> int:
    """Bytes the system can still give a test run; 0 when it cannot be told."""
    mem = memory()
    if mem is None:
        return 0
    percent = sysctl("kern.memorystatus_level")
    if percent is not None and 0 < percent <= 100:
        return int(mem.total * percent / 100)
    return int(mem.available)


def short(floor: int, sysctl=_sysctl_int, memory=_psutil_memory) -> tuple[bool, str]:
    """(whether memory is short, what says so). On macOS the kernel's pressure level
    decides; elsewhere, or when it cannot be read, available bytes under *floor*."""
    level = sysctl("kern.memorystatus_vm_pressure_level")
    avail = available_bytes(sysctl, memory)
    if level is not None:
        if level >= PRESSURE_CRITICAL:
            return True, "macOS memory pressure is critical"
        if level >= PRESSURE_WARN and 0 < avail < floor:
            return True, (f"macOS memory pressure is warn with {avail / 1024**3:.1f}GB available "
                          f"(need >= {floor / 1024**3:.0f}GB)")
        return False, f"macOS memory pressure is {'warn' if level >= PRESSURE_WARN else 'normal'}"
    if 0 < avail < floor:
        return True, f"{avail / 1024**3:.1f}GB available (need >= {floor / 1024**3:.0f}GB)"
    return False, f"{avail / 1024**3:.1f}GB available"
