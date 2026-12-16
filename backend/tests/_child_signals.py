"""A child process a test starts must not die of a signal that dumps core.

A child that dies of SIGABRT, SIGSEGV, SIGQUIT (and the other signals whose default
action is "core") either crashed or was ended with the wrong signal. Where core dumps
are on, the kernel then writes a core file into the child's working directory (or
hands it to systemd-coredump), while the code under test sees only a non-zero
returncode, which is often the very path the test expects. So the suite stayed green
while every BVT run on a Linux Hive left a core file in backend/: a test's reader
child ended itself with os.abort().

This module records every such death of a direct child that the test process reaps
itself:

- ``subprocess.Popen`` (and ``run`` / ``call`` / ``check_output``, which use it), at
  ``Popen._handle_exitstatus``, the one place a POSIX Popen turns a wait status into
  its returncode;
- asyncio subprocesses, at ``BaseSubprocessTransport._process_exited``, where the
  child watcher hands the returncode over.

Not seen: grandchildren (the test process never reaps them), and children reaped by
``os.waitpid`` / ``os.system`` / multiprocessing directly. The signal number decides,
not the wait status's core-dumped bit, so the result is the same whatever the
machine's core limit or ``core_pattern``. A child killed by SIGKILL or SIGTERM (a
timeout, ``Popen.kill``) or one that catches a signal and exits is not recorded: who
sent a signal cannot be seen, and those endings write no core file.

``tests/conftest.py`` installs the hooks at import, fails the test during which a
death was recorded (an autouse fixture) and fails the session for one recorded
outside any test (``pytest_sessionfinish``; under xdist a worker hands those to the
controller, whose own session then fails). End a child a test means to kill with
SIGKILL or SIGTERM; a child that crashes is a bug to fix.
"""
from __future__ import annotations

import os
import signal
import subprocess
import sys
from typing import Any, Callable

# signals whose default action ends the process with a core dump (signal(7))
CORE_SIGNALS = frozenset(
    getattr(signal, name)
    for name in ("SIGABRT", "SIGSEGV", "SIGQUIT", "SIGBUS", "SIGILL", "SIGFPE",
                 "SIGTRAP", "SIGSYS", "SIGXCPU", "SIGXFSZ")
    if hasattr(signal, name)
)

# every recorded death, oldest first: {"signal", "argv", "test"}; the conftest fixture
# takes the ones recorded during its test, pytest_sessionfinish reports the rest
deaths: list[dict[str, Any]] = []

_MARK = "_swarm_child_signal_guard"
# where an xdist worker puts the deaths no test claimed, for the controller
WORKER_KEY = "swarm_child_core_deaths"


def _argv(args: Any) -> Any:
    """The child's argv as text, so a record can travel from an xdist worker."""
    if isinstance(args, (list, tuple)):
        return [os.fsdecode(a) if isinstance(a, (bytes, os.PathLike)) else str(a) for a in args]
    if isinstance(args, (bytes, os.PathLike)):
        return os.fsdecode(args)
    return None if args is None else str(args)


def note(argv: Any, sig: int) -> None:
    """Record a child that died of ``sig`` when it is a core-dumping signal."""
    if sig not in CORE_SIGNALS:
        return
    try:
        name = signal.Signals(sig).name
    except ValueError:
        name = str(sig)
    deaths.append({"signal": name, "argv": _argv(argv),
                   "test": os.environ.get("PYTEST_CURRENT_TEST")})


def _wrap_handle_exitstatus(real: Callable) -> Callable:
    def _handle_exitstatus(self, sts, *args, **kwargs):
        result = real(self, sts, *args, **kwargs)
        try:
            if os.WIFSIGNALED(sts):
                note(getattr(self, "args", None), os.WTERMSIG(sts))
        except Exception:  # noqa: BLE001 — the guard never changes how a child is reaped
            pass
        return result
    setattr(_handle_exitstatus, _MARK, True)
    return _handle_exitstatus


def _wrap_process_exited(real: Callable) -> Callable:
    def _process_exited(self, returncode):
        try:
            if returncode is not None and returncode < 0:
                proc = getattr(self, "_proc", None)
                note(getattr(proc, "args", None), -returncode)
        except Exception:  # noqa: BLE001 — as above
            pass
        return real(self, returncode)
    setattr(_process_exited, _MARK, True)
    return _process_exited


def installed(func: Any) -> bool:
    """Whether ``func`` is one of this guard's wrappers."""
    return bool(getattr(func, _MARK, False))


def install() -> None:
    """Wrap both reaping points; calling it again changes nothing. On Windows a child
    has no signal death and Popen has no wait status, so only asyncio is wrapped
    there (and records nothing)."""
    real = getattr(subprocess.Popen, "_handle_exitstatus", None)
    if real is not None and not installed(real):
        subprocess.Popen._handle_exitstatus = _wrap_handle_exitstatus(real)
    from asyncio import base_subprocess
    real = base_subprocess.BaseSubprocessTransport._process_exited
    if not installed(real):
        base_subprocess.BaseSubprocessTransport._process_exited = _wrap_process_exited(real)


def describe(found: list[dict[str, Any]]) -> str:
    lines = [f"a child process died of a core-dumping signal ({len(found)}); it crashed, "
             "or was ended with a signal that dumps core (end it with SIGKILL or SIGTERM):"]
    for d in found:
        lines.append(f"  {d['signal']}: {d['argv']!r}"
                     + (f" (during {d['test']})" if d.get("test") else ""))
    return "\n".join(lines)


def mark() -> int:
    return len(deaths)


def fail_on_deaths_since(start: int) -> None:
    """Take the deaths recorded since ``start``; any → fail the current test."""
    found = deaths[start:]
    del deaths[start:]
    if found:
        import pytest
        pytest.fail(describe(found), pytrace=False)


def report_unclaimed(session: Any, found: list[dict[str, Any]] | None = None,
                     stream: Any = None) -> bool:
    """Fail the session for deaths no test claimed (reaped in a module or session
    fixture's teardown, or between tests): print them, set a failing exit status.
    In an xdist worker neither reaches the run (xdist sends its own exit status and
    hides the worker's stderr), so they go into ``workeroutput`` for the controller
    (``take_from_worker``)."""
    found = deaths if found is None else found
    if not found:
        return False
    workeroutput = getattr(getattr(session, "config", None), "workeroutput", None)
    if isinstance(workeroutput, dict):
        workeroutput[WORKER_KEY] = list(found)
        return True
    print("\n" + describe(found), file=stream or sys.stderr)
    if not session.exitstatus:
        session.exitstatus = 1  # pytest.ExitCode.TESTS_FAILED
    return True


def take_from_worker(node: Any) -> None:
    """On the xdist controller: add a finished worker's unclaimed deaths to this
    process's list, which the controller's ``report_unclaimed`` then reports."""
    output = getattr(node, "workeroutput", None)
    if isinstance(output, dict):
        deaths.extend(output.get(WORKER_KEY) or [])
