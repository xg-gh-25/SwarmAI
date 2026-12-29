"""Who owns a claim, by an id that dies with the owner: a pid plus that process's start time.

A claim (a lock file, a lease, an "in progress" marker, a DB row that says "X is doing this")
records ``token()`` of the process that holds it; a reader asks ``alive(token)`` and treats a
claim whose owner is gone as released at once. A pid alone is not enough: after the owner died
the pid can belong to another process, and the claim would look held forever. The start time
tells the two apart. On Linux the start is read in seconds since boot (``/proc/<pid>/stat``)
and the token names the boot (``@<boot id>``): a wall-clock step (NTP at boot, a resumed VM)
moves psutil's epoch start time there, and a token of an earlier boot names an owner that is
gone, whatever runs at its pid now. macOS and Windows record a process's start once (psutil's
epoch start time does not move). A timer next to a claim may guard a hang (an owner alive but stuck); it is
never how a dead owner's claim is given back.

The daemon's boot id (core/boot_id) is the other id that dies with its owner; it fits a claim
that only the backend owning the data dir releases at its start (hive/claims.py). A token fits
everywhere else: any process that counts the same pids can tell whether the owner of a token
still runs. One in another PID namespace (a container, a sandbox) cannot: a pid of there is
another process here, or none (``same_pids``).

Public: ``start_time(pid)``, ``boot()``, ``token(pid=None)``, ``parse(token)``,
``boot_of(token)``, ``alive(token)``, ``same_pids(pid)``.
"""
from __future__ import annotations

import os
import sys
from typing import Optional

#: two start times closer than this are the same process (psutil rounds to whole ticks)
_SAME_START_S = 1.0

_SELF: "dict[str, str]" = {}
_BOOT: "dict[str, str]" = {}

_LINUX = sys.platform.startswith("linux")


def _linux_start(pid: int) -> Optional[float]:
    """Seconds since boot at which *pid* started (field 22 of ``/proc/<pid>/stat``), or None."""
    try:
        with open(f"/proc/{int(pid)}/stat", "rb") as f:
            raw = f.read()
        fields = raw[raw.rindex(b")") + 2:].split()     # after "pid (comm) ": field 3 onwards
        return round(int(fields[19]) / os.sysconf("SC_CLK_TCK"), 2)
    except (OSError, ValueError, IndexError):
        return None


def start_time(pid: int) -> Optional[float]:
    """The start time of process *pid*, two decimals, or None when it is gone or cannot be
    read: seconds since boot on Linux, seconds since the epoch elsewhere (psutil)."""
    if _LINUX:
        return _linux_start(pid)
    try:
        import psutil
    except ImportError:
        return None
    try:
        return round(psutil.Process(pid).create_time(), 2)
    except (psutil.Error, OSError):         # gone or denied: unknown
        return None


def boot() -> str:
    """This boot's id (the first 8 hex digits of the kernel's random boot id), Linux only; ""
    elsewhere and when it cannot be read."""
    if "id" not in _BOOT:
        value = ""
        if _LINUX:
            try:
                with open("/proc/sys/kernel/random/boot_id", encoding="ascii") as f:
                    value = f.read().strip().replace("-", "")[:8]
            except OSError:
                value = ""
        _BOOT["id"] = value
    return _BOOT["id"]


def _format(pid: int, st: Optional[float]) -> str:
    b = boot()
    return f"{pid}:{'' if st is None else st}" + (f"@{b}" if b and st is not None else "")


def token(pid: Optional[int] = None) -> str:
    """``"<pid>:<start time>"`` of *pid* (this process when None), ``@<boot id>`` appended on
    Linux; ``"<pid>:"`` when its start time cannot be read (``alive`` then answers from the
    pid alone)."""
    if pid is None:
        me = os.getpid()
        if _SELF.get("pid") != str(me):     # a fork has its own pid and start time
            _SELF.update(pid=str(me), token=_format(me, start_time(me)))
        return _SELF["token"]
    return _format(pid, start_time(pid))


def boot_of(value: object) -> Optional[str]:
    """The boot id a token names, or None when it names none (macOS, Windows, older tokens)."""
    if not isinstance(value, str) or "@" not in value:
        return None
    return value.rpartition("@")[2] or None


def parse(value: object) -> "tuple[Optional[int], Optional[float]]":
    """``(pid, start)`` of a token; ``(None, None)`` when *value* is not one."""
    if not isinstance(value, str) or ":" not in value:
        return None, None
    pid_s, _, start_s = value.partition(":")
    start_s = start_s.partition("@")[0]
    try:
        pid = int(pid_s)
    except ValueError:
        return None, None
    if pid <= 0:
        return None, None
    try:
        start = float(start_s) if start_s else None
    except ValueError:
        return None, None
    return pid, start


def alive(value: object) -> Optional[bool]:
    """Whether the owner named by token *value* still runs: True, False when it is gone (no
    such pid, or the pid now belongs to a process that started at another time), None when
    *value* is not a token (a record from before owners were recorded: the caller decides)."""
    pid, start = parse(value)
    if pid is None:
        return None
    named = boot_of(value)
    if named is not None and named != boot():
        return False                # an owner of an earlier boot: nothing of it still runs
    now = start_time(pid)
    if now is None:
        try:
            from core.process_compat import probe_pid
            probe_pid(pid)
        except ProcessLookupError:
            return False
        except (OSError, ImportError):      # exists but another user's, or not knowable: alive
            return True
        return True                 # it runs and its start cannot be read: never released
    if start is not None and abs(now - start) >= _SAME_START_S:
        return False                # the pid now belongs to another process
    return not _zombie(pid)         # exited, not yet waited for: gone


def same_pids(pid: int) -> bool:
    """Whether process *pid* counts pids as this one does, so that a pid it names is the same
    process here: always, but on Linux only in the same PID namespace (False also when that
    cannot be read: the process is gone, or not ours to look at)."""
    if not sys.platform.startswith("linux"):
        return True
    try:
        mine = os.readlink("/proc/self/ns/pid")
    except OSError:                         # a system without them: there is one count
        return True
    try:
        return os.readlink(f"/proc/{int(pid)}/ns/pid") == mine
    except OSError:
        return False


def _zombie(pid: int) -> bool:
    try:
        import psutil
    except ImportError:
        return False
    try:
        return psutil.Process(pid).status() == psutil.STATUS_ZOMBIE
    except (psutil.Error, OSError):         # gone meanwhile or unreadable: not one we can see
        return False
