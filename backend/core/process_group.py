"""A command and everything it starts, run as one unit that can be ended as one.

``NEW_GROUP`` is the ``subprocess.Popen`` keyword that puts the command in a process group of
its own (a new session on POSIX, a new process group on Windows), so every process it starts
shares that group unless it leaves it on purpose. ``kill_group`` ends the whole group: SIGTERM,
a grace period for the command to exit, then SIGKILL (Windows: the process tree). An alarm or a
kill aimed at the command's own pid reaches none of its children, and code inside the command can
cancel an alarm (any SIGALRM handler, pytest-timeout's signal method); a group kill from the
parent reaches them all. ``group_alive`` asks whether a process of the group still runs: an
ended process not reaped yet (a zombie) does not.

Used by scripts/capped.py (the wall-clock cap for test commands), scripts/mutation_check.py,
core/feature_map/sandbox.py and hive/host_artifacts.py; ``group_alive`` by capped and
host_artifacts, after the command ended, to end what it left running in its group.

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
    """Whether any process of group *pgid* still runs (POSIX; False on Windows).

    A zombie (a process that ended and waits for its parent to reap it) does not run:
    ``killpg(pgid, 0)`` still finds one, and under a PID 1 or subreaper that does not reap
    (a container's init, a task runner) an ended orphan stays one. So when the probe finds
    the group, the members' states decide: True when one of them is not a zombie. False
    only when two passes in a row (each after the probe found the group again) list the
    same members, all zombies: a member that forked and then ended during the first pass
    forked before it was read as a zombie, so its child is in the second listing. When the
    members cannot all be listed (``_member_states`` None), the listing shows none of them,
    or the passes do not settle, the probe's True stands: a group that may still run is
    never reported as ended. Reads only: it signals nothing but the 0 probe, reaps nothing."""
    if os.name == "nt":
        return False
    previous: "set[int] | None" = None
    for _ in range(_PASSES):
        try:
            os.killpg(pgid, 0)
        except (ProcessLookupError, PermissionError, OSError):
            return False
        members = _member_states(pgid)
        if not members:
            return True
        if any(not state.startswith("Z") for state in members.values()):
            return True
        if previous is not None and set(members) == previous:
            return False
        previous = set(members)
    return True


#: listing passes before a group whose members keep changing counts as alive
_PASSES = 3

#: how long the ``ps`` listing may take before the probe's answer is used instead
_PS_TIMEOUT_S = 5.0


def _member_states(pgid: int) -> "dict[int, str] | None":
    """The members of group *pgid*, pid to process state (``R``, ``S``, ``Z`` …), or None
    when they cannot all be listed. Linux: /proc; any other POSIX: ``ps``."""
    if sys.platform.startswith("linux"):
        return _proc_states(pgid)
    return _ps_states(pgid)


def _proc_states(pgid: int) -> "dict[int, str] | None":
    """Linux: one pass over ``/proc/<pid>/stat`` (state is the field after the command
    name, pgrp the third; the name sits in parentheses and may hold any character, so the
    fields are read after its last ``)``). A pid that ends while it is read is skipped.
    That state is the main thread's: a process whose main thread exited while other
    threads run reads ``Z`` too, so a ``Z`` member's threads decide (``_threads_state``)."""
    if not _proc_lists_all():
        return None
    try:
        names = os.listdir("/proc")
    except OSError:
        return None
    states: dict[int, str] = {}
    for name in names:
        if not name.isdigit():
            continue
        fields = _stat_fields(f"/proc/{name}/stat")
        try:
            if fields is None or int(fields[2]) != pgid:
                continue
        except (ValueError, IndexError):
            continue
        state = fields[0]
        states[int(name)] = _threads_state(name) if state.startswith("Z") else state
    return states


def _stat_fields(path: str) -> "list[str] | None":
    """The fields of a ``stat`` file after the command name, or None when it cannot be
    read (the process or thread ended)."""
    try:
        with open(path, "rb") as f:
            stat = f.read().decode("ascii", "replace")
        return stat[stat.rindex(")") + 1:].split() or None
    except (OSError, ValueError):
        return None


def _threads_state(pid: str) -> str:
    """``Z`` when every thread of *pid* is a zombie, else the state of one that is not
    (``?`` when its threads cannot be listed: it may run)."""
    try:
        tids = os.listdir(f"/proc/{pid}/task")
    except OSError:
        return "?"
    for tid in tids:
        fields = _stat_fields(f"/proc/{pid}/task/{tid}/stat")
        if fields is not None and not fields[0].startswith("Z"):
            return fields[0]
    return "Z"


def _proc_lists_all() -> bool:
    """Whether /proc shows every process this one could signal: it is this pid namespace's
    /proc (``/proc/self`` is this process) and, for a caller that is not root, is not
    mounted with ``hidepid`` (which hides other users' processes)."""
    try:
        if os.readlink("/proc/self") != str(os.getpid()):
            return False
        with open("/proc/mounts", encoding="utf-8", errors="replace") as f:
            mounts = f.read()
    except OSError:
        return False
    return os.geteuid() == 0 or not _hides_pids(mounts)


def _hides_pids(mounts: str) -> bool:
    """Whether the /proc mount in *mounts* (``/proc/mounts`` text) hides processes: the
    last mount on /proc counts (it covers the ones before it), ``hidepid`` other than 0 /
    ``off`` hides."""
    options = ""
    for line in mounts.splitlines():
        parts = line.split()
        if len(parts) >= 4 and parts[1] == "/proc":
            options = parts[3]
    for option in options.split(","):
        if option.startswith("hidepid="):
            return option.split("=", 1)[1] not in ("0", "off")
    return False


def _ps_states(pgid: int) -> "dict[int, str] | None":
    """Any POSIX: ``ps -axo pid=,pgid=,stat=`` (every process of every user). None when
    ps is missing, fails or takes longer than ``_PS_TIMEOUT_S``."""
    try:
        got = subprocess.run(["ps", "-axo", "pid=,pgid=,stat="], capture_output=True,
                             text=True, errors="replace", timeout=_PS_TIMEOUT_S, check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    if got.returncode != 0:
        return None
    states: dict[int, str] = {}
    for line in got.stdout.splitlines():
        parts = line.split()
        if len(parts) < 3:
            continue
        try:
            if int(parts[1]) == pgid:
                states[int(parts[0])] = parts[2]
        except ValueError:
            continue
    return states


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
