"""A command and everything it starts, run as one unit that can be ended as one.

``NEW_GROUP`` is the ``subprocess.Popen`` keyword that puts the command in a process group of
its own (a new session on POSIX, a new process group on Windows), so every process it starts
shares that group unless it leaves it on purpose. ``kill_group`` ends the whole group: SIGTERM,
a grace period for the command to exit, then SIGKILL (Windows: the process tree). An alarm or a
kill aimed at the command's own pid reaches none of its children, and code inside the command can
cancel an alarm (any SIGALRM handler, pytest-timeout's signal method); a group kill from the
parent reaches them all.

Used by scripts/capped.py (the wall-clock cap for test commands), scripts/mutation_check.py and
core/feature_map/sandbox.py.

Public: ``NEW_GROUP``, ``wait``, ``kill_group``, ``group_alive``.
"""
from __future__ import annotations

import os
import signal
import subprocess
import sys
import time

#: Popen keyword arguments that start the command in a process group of its own
NEW_GROUP: dict = ({"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP}
                   if os.name == "nt" else {"start_new_session": True})


def wait(proc: subprocess.Popen, timeout: float) -> int:
    """``proc.wait(timeout)``; on Windows in short slices, where one long wait runs no Python
    signal handler (Ctrl-C / Ctrl-Break) until it returns."""
    if os.name != "nt":
        return proc.wait(timeout=timeout)
    deadline = time.monotonic() + timeout
    while True:
        try:
            return proc.wait(timeout=max(0.0, min(0.5, deadline - time.monotonic())))
        except subprocess.TimeoutExpired:
            if time.monotonic() >= deadline:
                raise


def group_alive(pgid: int) -> bool:
    """Whether any process of group *pgid* still runs (POSIX; False on Windows)."""
    if os.name == "nt":
        return False
    try:
        os.killpg(pgid, 0)
    except (ProcessLookupError, PermissionError, OSError):
        return False
    return True


def kill_group(proc: subprocess.Popen, grace: float = 3.0) -> None:
    """End *proc* and every process of its group: SIGTERM, up to *grace* seconds for *proc* to
    exit, then SIGKILL (``grace`` 0: SIGKILL at once). Windows: the process tree (the open handle
    keeps the pid from being reused). Never raises for a group already gone."""
    try:
        if sys.platform == "win32":
            if proc.poll() is None:
                subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], check=False,
                               capture_output=True, timeout=30)
                proc.kill()
        else:
            if grace > 0:
                os.killpg(proc.pid, signal.SIGTERM)   # the command's own group, never ours
                try:
                    proc.wait(timeout=grace)
                except subprocess.TimeoutExpired:
                    pass
            os.killpg(proc.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError, OSError, subprocess.SubprocessError):
        pass                                       # already gone
    try:
        proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        pass
