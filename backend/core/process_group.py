"""A command and everything it starts, run as one unit that can be ended as one.

``NEW_GROUP`` is the ``subprocess.Popen`` keyword that puts the command in a process group of
its own (a new session on POSIX, a new process group on Windows), so every process it starts
shares that group unless it leaves it on purpose. ``kill_group`` ends the whole group: SIGTERM,
a grace period for the command to exit, then SIGKILL (Windows: the process tree). An alarm or a
kill aimed at the command's own pid reaches none of its children, and code inside the command can
cancel an alarm (any SIGALRM handler, pytest-timeout's signal method); a group kill from the
parent reaches them all. ``group_alive`` asks whether a process of the group still runs: an
ended process not reaped yet (a zombie) does not.

The rule (backend/scripts/lint_process_lifetime.py checks it in CI): a child that runs a command
whose length is not bounded by itself, or that can start children of its own, starts here and
is ended as a group on every exit path. The helpers do that for their callers:

- ``run`` is ``subprocess.run`` in a group of its own: at its timeout, on any exception in the
  caller (KeyboardInterrupt included) the whole group is ended; after a normal end whatever the
  command left running in its group is ended too, also when it holds the command's stdout /
  stderr open (the call does not wait for it).
- ``spawn`` starts a long-lived ``Popen`` in its own group; its owner ends it with ``kill_group``,
  or, when it ended on its own, ``release`` ends what it left in its group and forgets it.
- ``exec_async`` / ``run_async`` / ``kill_group_async`` are the same for asyncio: a cancelled
  caller ends the group (SIGTERM is sent before the first await, SIGKILL in a ``finally``).
- Every group started through these helpers is registered while it runs, so the owner's
  shutdown ends them all with ``end_all``; so does the interpreter's exit, and a SIGTERM or
  SIGHUP the process does not handle itself (the default would kill it and leave its groups
  running: they are outside the group its own caller ends). A process that registers a
  ledger (``enable_ledger``: the daemon does) also records each live group on disk under its
  own owner id (core/owner_id token) and marks the commands it starts with that id
  (``SWARMAI_PROCESS_GROUP`` in their environment); the next start ``sweep_ledgers`` ends the
  groups of an owner that died without ending them (a crash, a SIGKILL), never a group of an
  owner still alive, of an earlier boot, or one it cannot prove is the one it started.

Windows has no process groups: a group kill is ``taskkill /T`` of the command's tree, and what a
command left running after it ended normally cannot be found from its pid (it is not looked for).

Used by scripts/capped.py (the wall-clock cap for test commands), scripts/mutation_check.py,
core/feature_map/sandbox.py and every backend site the lint lists as going through it.

Public: ``NEW_GROUP``, ``wait``, ``kill_group``, ``group_alive``, ``run``, ``spawn``, ``release``,
``release_async``,
``exec_async``, ``run_async``, ``kill_group_async``, ``end_all``,
``enable_ledger``, ``sweep_ledgers``.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any, Optional

logger = logging.getLogger(__name__)

#: Popen keyword arguments that start the command in a process group of its own
NEW_GROUP: dict = ({"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP}
                   if os.name == "nt" else {"start_new_session": True})

#: seconds between SIGTERM and SIGKILL when a helper ends a group
GRACE_S = 3.0


# ── the groups this process started and has not ended yet ──────────────────────────────────

_LIVE: "dict[int, Any]" = {}          # leader pid (== pgid on POSIX) -> Popen / asyncio Process
_STARTS: "dict[int, Optional[float]]" = {}   # leader pid -> its start time
_LIVE_LOCK = threading.RLock()
_LEDGER: "dict[str, Any]" = {"path": None, "owner": None}

#: environment variable naming the ledger owner (its token) in every command it starts
MARK = "SWARMAI_PROCESS_GROUP"


def _forget_in_child() -> None:
    """A forked child owns none of its parent's groups and writes no ledger of the parent's."""
    global _LIVE_LOCK
    _LIVE_LOCK = threading.RLock()
    _LIVE.clear()
    _STARTS.clear()
    _LEDGER.update(path=None, owner=None)
    _LEDGER.pop("token", None)


if hasattr(os, "register_at_fork"):
    os.register_at_fork(after_in_child=_forget_in_child)


_ARMED: "dict[str, bool]" = {}


def _on_terminate(signum: int, frame: Any) -> None:
    """SIGTERM / SIGHUP the process does not handle itself: end its groups (they are outside
    the group its caller ends), then die of the signal as the default would."""
    try:
        end_all(grace=1.0)
    finally:
        signal.signal(signum, signal.SIG_DFL)
        os.kill(os.getpid(), signum)


def _arm() -> None:
    """Once, from the main thread: end the live groups at the interpreter's exit and on a
    SIGTERM / SIGHUP whose handler is still the default."""
    if _ARMED.get("pid") == os.getpid() or os.name == "nt":
        return
    if threading.current_thread() is not threading.main_thread():
        return
    _ARMED["pid"] = os.getpid()
    if not _ARMED.get("atexit"):            # inherited by a forked child: registered once
        import atexit
        atexit.register(end_all)
        _ARMED["atexit"] = True
    for sig in (signal.SIGTERM, signal.SIGHUP):
        try:
            if signal.getsignal(sig) is signal.SIG_DFL:
                signal.signal(sig, _on_terminate)
        except (ValueError, OSError):
            pass


def _marked(kwargs: "dict[str, Any]") -> "dict[str, Any]":
    """*kwargs* with this ledger owner's mark in the command's environment (when a ledger runs)."""
    owner = _LEDGER.get("token")
    if owner:
        base = kwargs.get("env")
        kwargs = {**kwargs, "env": {**(os.environ if base is None else base), MARK: owner}}
    return kwargs


def _register(proc: Any) -> None:
    start = _start_time(proc.pid)        # read while the leader surely runs: _ours compares it
    with _LIVE_LOCK:
        _LIVE[proc.pid] = proc
        _STARTS[proc.pid] = start
        _write_ledger()


def _unregister(proc: Any) -> None:
    with _LIVE_LOCK:
        if _LIVE.get(proc.pid) is proc:
            del _LIVE[proc.pid]
            _STARTS.pop(proc.pid, None)
            _write_ledger()


def _signal_group(pid: int, sig: int) -> None:
    try:
        os.killpg(pid, sig)               # the command's own group, never ours
    except (ProcessLookupError, PermissionError, OSError):
        pass                              # already gone


def _ours(proc: Any) -> bool:
    """Whether *proc*'s group may be signalled: the group is still the one started here. While
    a process runs at the leader's pid it must have the start time read at the start (an
    asyncio leader is reaped by a watcher thread before ``returncode`` is set: in that window
    the pid is free). Once it was waited for, the group is ours only while its members remain
    (a pid that is some group's id is never given to a new process) and no new process took
    the pid."""
    pid = proc.pid
    waited = getattr(proc, "returncode", None) is not None
    if waited and not group_alive(pid):
        return False
    started = _STARTS.get(pid)
    now = _start_time(pid)
    if now is None:
        return True                       # the leader is gone, members of its group remain
    if started is None:
        return not waited                 # no start read: only a leader not yet waited for
    return abs(now - started) < 1.0


def _signal(proc: Any, sig: int) -> None:
    """``killpg`` of *proc*'s group, only while it is the group started here (``_ours``)."""
    if _ours(proc):
        _signal_group(proc.pid, sig)


def _taskkill(pid: int) -> None:
    subprocess.run(  # lifetime: taskkill ends by itself; it is how a Windows group is ended
        ["taskkill", "/T", "/F", "/PID", str(pid)], check=False, capture_output=True,
        timeout=30)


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
        got = subprocess.run(["ps", "-axo", "pid=,pgid=,stat="], capture_output=True,  # lifetime: ps lists and exits, starts no child, _PS_TIMEOUT_S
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


def kill_group(proc: subprocess.Popen, grace: float = GRACE_S) -> None:
    """End *proc* and every process of its group: SIGTERM, up to *grace* seconds for *proc* to
    exit, then SIGKILL (``grace`` 0: SIGKILL at once). Windows: the process tree (the open handle
    keeps the pid from being reused). Never raises for a group already gone."""
    try:
        if sys.platform == "win32":
            if proc.poll() is None:
                _taskkill(proc.pid)
                proc.kill()
        else:
            try:
                if grace > 0:
                    _signal(proc, signal.SIGTERM)     # the command's own group, never ours
                    try:
                        proc.wait(timeout=grace)
                    except subprocess.TimeoutExpired:
                        pass
            finally:
                _signal(proc, signal.SIGKILL)         # also when a second Ctrl-C cut the wait
    except (ProcessLookupError, PermissionError, OSError, subprocess.SubprocessError):
        pass                                       # already gone
    try:
        proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        pass
    _unregister(proc)


def _end_leftovers(proc: Any, grace: float = 1.0) -> bool:
    """After the leader *proc* ended normally: end what it left running in its group (POSIX),
    only while that is still the group started here (``_ours``). True when something was left."""
    pid = proc.pid
    if not group_alive(pid) or not _ours(proc):
        return False
    _signal(proc, signal.SIGTERM)
    deadline = time.monotonic() + grace
    while time.monotonic() < deadline and group_alive(pid):
        time.sleep(0.05)
    _signal(proc, signal.SIGKILL)
    logger.info("process_group: a command (pid %d) ended but left processes in its group: "
                "ended them", pid)
    return True


def _exited(proc: Any) -> bool:
    poll = getattr(proc, "poll", None)
    if callable(poll):
        return poll() is not None
    return getattr(proc, "returncode", None) is not None


def release(proc: Any) -> None:
    """After a group started here ended on its own (its leader exited and was waited for): end
    what it left running in its group (POSIX) and forget it."""
    try:
        if os.name != "nt" and _exited(proc):
            _end_leftovers(proc)
    finally:
        _unregister(proc)


# ── sync helpers ────────────────────────────────────────────────────────────────────────────

def spawn(args: Any, **kwargs: Any) -> subprocess.Popen:
    """``subprocess.Popen(args, **kwargs)`` in a process group of its own, registered until
    ``kill_group`` ends it (the owner's shutdown ends it through ``end_all`` otherwise)."""
    _arm()
    proc = subprocess.Popen(args, **NEW_GROUP, **_marked(kwargs))
    _register(proc)
    return proc


def run(args: Any, *, input: Any = None, timeout: Optional[float] = None,
        check: bool = False, capture_output: bool = False, grace: float = GRACE_S,
        **kwargs: Any) -> subprocess.CompletedProcess:
    """``subprocess.run`` with the same arguments and results, the command in a group of its
    own: at *timeout* the whole group is ended (SIGTERM, *grace*, SIGKILL) and
    ``TimeoutExpired`` raised as ``subprocess.run`` does; any exception while it runs
    (KeyboardInterrupt, SystemExit) ends the group before it propagates; after a normal end
    what the command left running in its group is ended."""
    if input is not None:
        if kwargs.get("stdin") is not None:
            raise ValueError("stdin and input arguments may not both be used.")
        kwargs["stdin"] = subprocess.PIPE
    if capture_output:
        if kwargs.get("stdout") is not None or kwargs.get("stderr") is not None:
            raise ValueError("stdout and stderr arguments may not be used with capture_output.")
        kwargs["stdout"] = subprocess.PIPE
        kwargs["stderr"] = subprocess.PIPE
    proc = spawn(args, **kwargs)
    try:
        with proc:
            try:
                stdout, stderr = _communicate(proc, input, timeout)
            except subprocess.TimeoutExpired as exc:
                kill_group(proc, grace)
                if os.name == "nt":
                    exc.stdout, exc.stderr = proc.communicate()
                raise
            except BaseException:
                kill_group(proc, grace)
                raise
            retcode = proc.poll()
            if os.name != "nt":
                _end_leftovers(proc)
    finally:
        _unregister(proc)
    if check and retcode:
        raise subprocess.CalledProcessError(retcode, proc.args, output=stdout, stderr=stderr)
    return subprocess.CompletedProcess(proc.args, retcode, stdout, stderr)


#: how often a call waiting on a command's pipes looks whether the command itself ended
_PIPE_POLL_S = 0.25

#: after a command's leftovers were ended, how long its pipes may take to close
_DRAIN_S = 2.0


def _feed(proc: subprocess.Popen, input: Any) -> None:
    """Write *input* to the command from a thread of its own and close its stdin. A call to
    ``communicate`` that ends at its timeout never sends the rest of the input when it is
    called again (only what the pipe held arrived), and ``_communicate`` calls it many times:
    a command that did not read a large input at once then waited for it until the timeout."""
    stdin, proc.stdin = proc.stdin, None

    def write() -> None:
        try:
            with stdin:
                stdin.write(input)
        except (OSError, ValueError):     # it ended, or closed its stdin, without reading it all
            pass
    threading.Thread(target=write, name="process-group-stdin", daemon=True).start()


def _communicate(proc: subprocess.Popen, input: Any, timeout: Optional[float]) -> Any:
    """``proc.communicate(input, timeout)``, except that a process the command left running
    with its stdout / stderr open (a backgrounded child) does not hold the call: once the
    command itself has exited, what it left in its group is ended and the pipes close."""
    if os.name == "nt" or (getattr(proc, "stdout", None) is None
                           and getattr(proc, "stderr", None) is None):
        return proc.communicate(input, timeout=timeout)
    deadline = None if timeout is None else time.monotonic() + timeout
    ended = False
    if input is not None:
        _feed(proc, input)
    while True:
        left = None if deadline is None else max(0.0, deadline - time.monotonic())
        if ended:
            # what it left is ended: the pipes close by themselves. The ending took up to its
            # grace from the budget; a command that exited in time is not reported timed out
            step = None if left is None else max(left, _DRAIN_S)
        else:
            step = _PIPE_POLL_S if left is None else min(_PIPE_POLL_S, left)
        try:
            return proc.communicate(timeout=step)
        except subprocess.TimeoutExpired as exc:
            if ended or (deadline is not None and time.monotonic() >= deadline):
                exc.timeout = timeout
                raise
            if not ended and proc.poll() is not None:
                ended = True
                _end_leftovers(proc)


# ── asyncio helpers ─────────────────────────────────────────────────────────────────────────

async def exec_async(program: str, *args: str, **kwargs: Any) -> "asyncio.subprocess.Process":
    """``asyncio.create_subprocess_exec`` in a process group of its own, registered until
    ``kill_group_async`` ends it."""
    _arm()
    proc = await asyncio.create_subprocess_exec(program, *args, **NEW_GROUP, **_marked(kwargs))
    # a start-time read and a ledger write: off the loop. A caller cancelled meanwhile ends
    # the command at once; the registration, which still finishes in its thread, is undone.
    registering = asyncio.ensure_future(asyncio.to_thread(_register, proc))
    try:
        await asyncio.shield(registering)
    except BaseException:
        if sys.platform == "win32":
            try:
                proc.kill()
            except ProcessLookupError:
                pass
        else:
            _signal(proc, signal.SIGKILL)
        registering.add_done_callback(lambda _f: _unregister(proc))
        raise
    return proc


async def kill_group_async(proc: "asyncio.subprocess.Process", grace: float = GRACE_S) -> None:
    """End *proc* and its whole group from asyncio: SIGTERM is sent before the first await, up
    to *grace* seconds for *proc* to exit, then SIGKILL, also when the caller is cancelled while
    it waits. Never raises for a group already gone."""
    try:
        if sys.platform == "win32":
            if proc.returncode is None:
                try:
                    await asyncio.to_thread(_taskkill, proc.pid)
                except (OSError, subprocess.SubprocessError):
                    pass
                try:
                    proc.kill()
                except ProcessLookupError:
                    pass
        else:
            _signal(proc, signal.SIGTERM if grace > 0 else signal.SIGKILL)
            if grace > 0 and proc.returncode is None:
                try:
                    await asyncio.wait_for(proc.wait(), grace)
                except asyncio.TimeoutError:
                    pass
    finally:
        if sys.platform != "win32":
            _signal(proc, signal.SIGKILL)
        _unregister(proc)
    try:
        await asyncio.wait_for(proc.wait(), 10)
    except (asyncio.TimeoutError, ProcessLookupError):
        pass


async def run_async(program: str, *args: str, input: Optional[bytes] = None,
                    timeout: Optional[float] = None, grace: float = GRACE_S,
                    **kwargs: Any) -> "tuple[int, Any, Any]":
    """Run a command to its end from asyncio, in a group of its own: ``(returncode, stdout,
    stderr)`` as ``communicate`` gives them. At *timeout* the group is ended and
    ``asyncio.TimeoutError`` raised; a cancelled caller ends the group before
    ``CancelledError`` propagates; after a normal end what it left in its group is ended."""
    proc = await exec_async(program, *args, **kwargs)
    try:
        if timeout is None:
            out, err = await _communicate_async(proc, input)
        else:
            out, err = await asyncio.wait_for(_communicate_async(proc, input), timeout)
    except BaseException:
        await kill_group_async(proc, grace)
        raise
    await release_async(proc)
    return proc.returncode, out, err


async def _communicate_async(proc: "asyncio.subprocess.Process", input: Optional[bytes]) -> Any:
    """``proc.communicate(input)``; once the command itself has exited, what it left running in
    its group (holding its pipes open) is ended, so the pipes close (``_communicate``)."""
    talk = asyncio.ensure_future(proc.communicate(input))
    try:
        if os.name == "nt" or (getattr(proc, "stdout", None) is None
                               and getattr(proc, "stderr", None) is None):
            return await talk
        ended = False
        while True:
            done, _ = await asyncio.wait({talk}, timeout=None if ended else _PIPE_POLL_S)
            if done:
                return talk.result()
            if proc.returncode is not None:
                ended = True
                await asyncio.to_thread(_end_leftovers, proc)
    finally:
        if not talk.done():
            talk.cancel()


async def release_async(proc: Any) -> None:
    """``release`` from asyncio: what an exited leader left in its group gets its grace period
    off the event loop."""
    await asyncio.to_thread(release, proc)


# ── the owner's shutdown ────────────────────────────────────────────────────────────────────

def end_all(grace: float = GRACE_S) -> int:
    """End every group this process started through these helpers and has not ended: SIGTERM to
    each, up to *grace* seconds for them to go, then SIGKILL (Windows: ``taskkill /T``). The
    owner's shutdown calls it, and so do the interpreter's exit and an unhandled SIGTERM. A
    group whose leader already exited (its owner never called ``release``) is ended too while
    its members remain and it is still the group started here (``_ours``). Returns how many
    groups it signalled."""
    with _LIVE_LOCK:
        everything = list(_LIVE.values())
    procs = everything
    if sys.platform == "win32":
        procs = [p for p in procs if getattr(p, "returncode", None) is None]
        for p in procs:
            try:
                _taskkill(p.pid)
            except (OSError, subprocess.SubprocessError):
                pass
    else:
        procs = [p for p in procs if _ours(p) and (not _exited(p) or group_alive(p.pid))]
        for p in procs:
            _signal(p, signal.SIGTERM)
        deadline = time.monotonic() + grace
        while procs and time.monotonic() < deadline:
            for p in procs:
                if callable(getattr(p, "poll", None)):
                    p.poll()                  # reap a leader that went: a zombie keeps its group
            if not any(group_alive(p.pid) for p in procs):
                break
            time.sleep(0.05)
        for p in procs:
            _signal(p, signal.SIGKILL)
    with _LIVE_LOCK:
        for p in everything:              # a group started meanwhile stays registered
            if _LIVE.get(p.pid) is p:
                del _LIVE[p.pid]
                _STARTS.pop(p.pid, None)
        _write_ledger()
    if procs:
        logger.info("process_group: ended %d group(s) at shutdown", len(procs))
    return len(procs)


# ── the ledger: groups an owner that died without ending them left behind ──────────────────

def _start_time(pid: int) -> Optional[float]:
    """The start time of process *pid*, or None when it is gone or unreadable (core/owner_id)."""
    from core.owner_id import start_time
    return start_time(pid)


def _owner_token(owner: Any) -> Optional[str]:
    """The core/owner_id token of a ledger's owner record, or None when it names none."""
    from core import owner_id
    if not isinstance(owner, dict):
        return None
    tok = owner.get("token")
    if not isinstance(tok, str):
        pid, start = owner.get("pid"), owner.get("start")
        if not isinstance(pid, int) or isinstance(pid, bool):
            return None
        tok = f"{pid}:{'' if start is None else start}"
    return tok if owner_id.parse(tok)[0] is not None else None   # malformed: names nobody


def _owner_alive(owner: Any) -> bool:
    """Whether the ledger's owner still runs (core/owner_id; unknown counts as alive)."""
    from core.owner_id import alive
    tok = _owner_token(owner)
    return tok is not None and alive(tok) is not False


def _earlier_boot(owner: Any) -> bool:
    """Whether the ledger's owner ran before this boot: every process it knew is gone then,
    and its pids may be anyone's now (the boot id in its token; on macOS a start before the
    boot time)."""
    from core import owner_id
    tok = _owner_token(owner)
    named = owner_id.boot_of(tok)
    if named is not None:
        return named != owner_id.boot()
    _, start = owner_id.parse(tok)
    if start is None or sys.platform.startswith("linux"):
        return False
    try:
        import psutil
    except ImportError:
        return False                      # not known
    return start < psutil.boot_time() - 1.0


def _write_ledger() -> None:
    """Rewrite this owner's ledger file (called with ``_LIVE_LOCK`` held). Best effort: a
    ledger that cannot be written leaves the shutdown path (``end_all``) as it is."""
    path = _LEDGER["path"]
    if path is None:
        return
    groups = [{"pgid": pid, "start": _STARTS.get(pid)} for pid in sorted(_LIVE)]
    # (the owner record carries its token: the sweep compares boot and start from it)
    try:
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"owner": _LEDGER["owner"], "groups": groups}),
                       encoding="utf-8")
        os.replace(tmp, path)
    except OSError as exc:
        logger.debug("process_group: ledger %s not written: %s", path, exc)


def enable_ledger(directory: "str | os.PathLike[str]") -> Optional[Path]:
    """Record this process's live groups in ``<directory>/<pid>-<start>.json`` from now on, the
    owner named by its pid and start time (an id that dies with it). POSIX only (a Windows group
    is a tree that cannot be found again from a pid). Returns the file, or None when off."""
    if os.name == "nt":
        return None
    from core import owner_id
    start = _start_time(os.getpid())
    if start is None:
        return None
    d = Path(directory)
    try:
        d.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        logger.warning("process_group: no ledger (%s): %s", d, exc)
        return None
    with _LIVE_LOCK:
        _LEDGER["token"] = owner_id.token()
        _LEDGER["owner"] = {"pid": os.getpid(), "start": start, "token": _LEDGER["token"]}
        _LEDGER["path"] = d / f"{os.getpid()}-{start}.json"
        for pid in _LIVE:
            _STARTS.setdefault(pid, _start_time(pid))
        _write_ledger()
    return _LEDGER["path"]


def disable_ledger() -> None:
    """Stop recording and remove this owner's ledger file (a clean shutdown, after ``end_all``)."""
    with _LIVE_LOCK:
        path, _LEDGER["path"], _LEDGER["owner"] = _LEDGER["path"], None, None
        _LEDGER.pop("token", None)
    if path is not None:
        try:
            path.unlink()
        except OSError:
            pass


def _marked_member(pgid: int, owner: str) -> bool:
    """Whether a process of group *pgid* carries *owner*'s mark (``MARK``) in its environment."""
    try:
        import psutil
    except ImportError:
        return False
    for p in psutil.process_iter():
        try:
            if os.getpgid(p.pid) == pgid and p.environ().get(MARK) == owner:
                return True
        except (psutil.Error, OSError):
            continue
    return False


def _group_is_ours(entry: Any, owner: Optional[str] = None) -> bool:
    """Whether the group in a dead owner's *entry* still runs and is the one it started. A
    process at the leader's pid must have the recorded start time (another one took the pid:
    the original group is empty then, a pid that is still some group's id is never reused).
    With the leader gone, a member must carry the owner's mark: the group id could otherwise
    be a later group whose own leader took the pid and left."""
    if not isinstance(entry, dict):
        return False
    pgid = entry.get("pgid")
    if not isinstance(pgid, int) or isinstance(pgid, bool) or pgid <= 1 or not group_alive(pgid):
        return False
    now = _start_time(pgid)
    if now is None:
        return owner is not None and _marked_member(pgid, owner)
    started = entry.get("start")
    try:
        return started is not None and abs(now - float(started)) < 1.0
    except (TypeError, ValueError):
        return False


def sweep_ledgers(directory: "str | os.PathLike[str]", grace: float = GRACE_S) -> int:
    """End the groups recorded by owners that are gone, and remove their ledgers. An owner still
    alive (another backend during a restart overlap) is left alone. Returns how many groups it
    ended. Blocking: call it off the event loop."""
    if os.name == "nt":
        return 0
    d = Path(directory)
    if not d.is_dir():
        return 0
    mine = _LEDGER["path"]
    targets: "list[int]" = []
    dead_files: "list[Path]" = []
    for f in sorted(d.glob("*.json")):
        if mine is not None and f == mine:
            continue
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = None
        if not isinstance(data, dict):
            dead_files.append(f)          # unreadable: nothing in it can be ended safely
            continue
        owner = data.get("owner")
        if _earlier_boot(owner):
            dead_files.append(f)          # a reboot ended all of it; its pgids are anyone's now
            continue
        if _owner_alive(owner):
            continue
        dead_files.append(f)
        groups = data.get("groups")
        token = _owner_token(owner) if isinstance(owner, dict) and "token" in owner else None
        targets.extend(e["pgid"] for e in (groups if isinstance(groups, list) else [])
                       if _group_is_ours(e, token))
    for pgid in targets:
        _signal_group(pgid, signal.SIGTERM)
    deadline = time.monotonic() + grace
    while targets and time.monotonic() < deadline and any(group_alive(g) for g in targets):
        time.sleep(0.05)
    for pgid in targets:
        _signal_group(pgid, signal.SIGKILL)
    for f in dead_files:
        try:
            f.unlink()
        except OSError:
            pass
    if targets:
        logger.warning("process_group: ended %d group(s) a stopped owner left running: %s",
                       len(targets), targets)
    return len(targets)

