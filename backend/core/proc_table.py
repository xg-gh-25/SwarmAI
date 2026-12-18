"""This daemon's process table, as a Hive reports it in ``admission-state`` (``proc_table``).

A Hive that runs out of PIDs fails every task in ways that look like unrelated tool errors
(a fork that fails, a git that cannot start). A container whose PID 1 did not reap orphans
once held 12,568 zombies, growing about 1,900 an hour, on a 32,768 PID limit, and nothing
looked. The Host reads this with every probe it already makes and judges the trend
(core/hive_pids); this module only measures, read-only, from ``/proc`` and the cgroup files:

- ``processes``: the processes this daemon's PID namespace holds (in a container: the
  container's), zombies included; ``zombies``: of them, those in state ``Z`` (ended, not yet
  waited for by their parent);
- ``threads``: the tasks they hold (each thread takes a PID too), at least one per process;
- ``pid_max``: the kernel's PID limit (``/proc/sys/kernel/pid_max``);
- ``pids_max`` and ``pids_current``: the ``pids`` cgroup's limit and use for this daemon's
  cgroup (a container's ``--pids-limit``, a systemd unit's ``TasksMax``), None when no limit
  is set (``max``) or the file is not there.

Linux only: elsewhere (``/proc`` absent) ``current`` returns None and a Hive says nothing.
One read lists ``/proc`` once and reads each process's ``stat``; it is kept CACHE_S, so a
fleet that polls every 30 s scans at most once per window whatever the number of callers.
"""
from __future__ import annotations

import logging
import os
import threading
import time
from typing import Any, Optional

logger = logging.getLogger(__name__)

#: a read is reused for this long (the Host's fleet polls every 30 s; probes come in bursts)
CACHE_S = 20.0

_lock = threading.Lock()
_cached: dict[str, Any] = {"at": None, "value": None, "failing": False}


def _int_file(path: str) -> Optional[int]:
    """A whole number from a one-line file, or None (absent, unreadable, ``max``)."""
    try:
        with open(path, "rb") as f:
            raw = f.read(64).strip()
    except OSError:
        return None
    return int(raw) if raw.isdigit() else None


def _pids_cgroup(proc: str, cgroup_root: str) -> tuple[Optional[int], Optional[int]]:
    """(``pids.max``, ``pids.current``) of this process's ``pids`` cgroup: cgroup v2's unified
    line (``0::<path>``) or v1's ``pids`` controller line; inside a container whose cgroup
    namespace hides the path, the root's own files. (None, None) when none is found."""
    try:
        with open(os.path.join(proc, "self", "cgroup"), encoding="utf-8", errors="replace") as f:
            lines = f.read(8192).splitlines()
    except OSError:
        lines = []
    dirs: list[str] = []
    for line in lines:
        parts = line.split(":", 2)
        if len(parts) != 3:
            continue
        rel = parts[2].strip().lstrip("/")
        if ".." in rel.split("/"):
            continue
        if parts[0] == "0" and parts[1] == "":
            dirs += [os.path.join(cgroup_root, rel), cgroup_root]
        elif "pids" in parts[1].split(","):
            dirs += [os.path.join(cgroup_root, "pids", rel), os.path.join(cgroup_root, "pids")]
    for d in dirs:
        current = _int_file(os.path.join(d, "pids.current"))
        if current is None:
            continue
        return _int_file(os.path.join(d, "pids.max")), current
    return None, None


def read(proc: str = "/proc", cgroup_root: str = "/sys/fs/cgroup") -> Optional[dict[str, int | None]]:
    """One read of the process table (module doc), or None where there is no ``/proc``. A
    process that ends while it is read is skipped; a ``stat`` that cannot be parsed counts as
    a process in an unknown state (never a zombie)."""
    try:
        entries = os.scandir(proc)
    except OSError:
        return None
    processes = zombies = threads = 0
    with entries:
        for e in entries:
            if not e.name.isdigit():
                continue
            try:
                with open(os.path.join(proc, e.name, "stat"), "rb") as f:
                    raw = f.read(1024)
            except OSError:
                continue                       # ended meanwhile
            processes += 1
            # "<pid> (<comm>) <state> ... ": comm may hold spaces and parentheses, so the
            # fields start after its last ")"; num_threads is the 20th field overall
            fields = raw[raw.rfind(b")") + 1:].split()
            if fields[:1] == [b"Z"]:
                zombies += 1
            n = fields[17] if len(fields) > 17 else b""
            threads += max(1, int(n)) if n.isdigit() else 1
    pids_max, pids_current = _pids_cgroup(proc, cgroup_root)
    return {"processes": processes, "zombies": zombies, "threads": threads,
            "pid_max": _int_file(os.path.join(proc, "sys", "kernel", "pid_max")),
            "pids_max": pids_max, "pids_current": pids_current}


def current() -> Optional[dict[str, int | None]]:
    """``read``, reused for CACHE_S. Never raises: a read that fails is None, warned about
    (with its traceback) when it starts failing and only debug-logged while it keeps failing."""
    now = time.monotonic()
    with _lock:
        at = _cached["at"]
        if at is not None and now - at < CACHE_S:
            return _cached["value"]
    failed = False
    try:
        value = read()
    except Exception as e:  # noqa: BLE001 — the probe answers without it
        failed, value = True, None
        if not _cached["failing"]:
            logger.warning("proc_table: the process table could not be read (%s)", type(e).__name__, exc_info=True)
        else:
            logger.debug("proc_table: the process table still cannot be read (%s)", type(e).__name__)
    with _lock:
        _cached.update(at=now, value=value, failing=failed)
    return value
