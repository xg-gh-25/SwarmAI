"""A test must not leave a process running after it ends.

What happened: a test ran a command through ``sh -c``; what the shell started looped
forever. pytest-timeout ended the test and ``subprocess.run(timeout=...)`` killed its direct
child, but the grandchild had been re-parented to init and kept spinning for hours, unseen.
Any test that starts a process tree (``sh -c``, git hooks, the exec shims, the backend
binary) can leave the same orphans, on a developer machine, on a Hive and in CI.

How a test's processes are found (macOS and Linux alike; ``verdict`` is the whole table):

- by the kernel's own relations, which every process can read for every other one: its
  parent chain, and the **process group** it inherited from pytest, which it keeps when its
  parent dies and it is re-parented. A process still in pytest's tree is the test's. An
  orphan (its chain reaches init or a process outside pytest's group without passing
  pytest) is decided by its marker where its environment can be read (Linux, and macOS
  for programs other than platform binaries); where it cannot, it is the test's when it is
  still in pytest's process group and nothing this run did not start is active in that
  group: another pytest (by its command line), or a sibling job that started processes
  after this run started its first (then it is left alone). A pipeline peer started with
  pytest (``pytest | tail``) does not count. A process whose chain passes an older
  member of pytest's group that is neither pytest's descendant nor its ancestor (a
  pipeline peer, a background job) is that member's, not the test's. A chain that reaches
  one of pytest's ancestors in its group (the agent shell that started it) is that
  ancestor's own child or an orphan it adopted as a subreaper: only the marker tells them
  apart (macOS has no subreapers, so there it is always the ancestor's child). An ancestor
  outside the group (task_checks, which starts each check in a group of its own;
  ``systemd --user``) adopts orphans that the group key finds. Each xdist worker
  makes itself the leader of a group of its own (``LeakGuard.pytest_configure``), so its
  group holds only its own tests' processes. pytest itself, and the xdist controller, stay
  in the terminal's group: Ctrl-C and an agent shell's group kill still reach them, the
  controller then tears its workers down, and a worker whose controller died ends itself
  (execnet interrupts it 5 s after losing the connection and exits it 10 s later).
- by an environment marker where the environment can be read: every pytest process puts
  ``SWARMAI_TEST_PROCESS_OWNER=<pid namespace>:<pid>:<start>`` into its own environment at
  conftest import (``install``), and every descendant that keeps the environment carries it.
  Where it can be read it decides alone: this run's marker makes an orphan the test's,
  also one that left pytest's group (``setpgid``, ``setsid``); another value, or none (a
  process that replaced its environment), makes it not the test's. macOS does not show the
  environment of a platform binary (``/bin/sh``, ``/bin/sleep``) even to the same user, so
  there the group key above stands in for it. ``<start>`` is clock-independent
  (``_start_of``), so a reused pid never passes for its first owner.
- A leftover still in the test's tree, in pytest's group, or (by marker) in pytest's session
  fails the test. An orphan that moved itself into a session of its own (``setsid``: a
  daemon, a git wrapper's telemetry uploader) detached on purpose: it is killed and reported
  as a pytest warning, and the test does not fail for it.
- Not found: an orphan whose readable environment no longer holds the marker (``env -i``);
  one whose environment cannot be read and that left pytest's group, or whose group another
  run or an active sibling job shares. Nothing ties it to this run safely, and killing a
  process that cannot be tied to the run could hit the person's own work.
- Taken for the test's although it is not (reported and named, so not silently): on
  macOS, in a shell without job control, a platform-binary orphan (``sleep``, ``sh``) that
  appears during a test in pytest's group from a sibling job other than a pytest started
  together with pytest (``pytest & ./helpers.sh``, a dev server or another test runner
  under ``make -j``), whether that job still runs or has exited. Without the environment
  nothing tells it from this run's own orphan, and counting every such job as sharing the
  group would also count the reader of ``pytest | tail``, the incident's own setting. An
  interactive terminal gives each job a group of its own, and an agent shell runs one
  command line.
- Not looked at: zombies, multiprocessing's resource tracker and forkserver, and the
  processes a class/module/package/session fixture started during its setup: those, and
  every descendant of theirs a later check sees, are the fixture's until it is finalized,
  and are checked then.

When it looks: a test that starts no process costs nothing. The spawn primitives
(``os.fork``, ``os.forkpty``, ``os.posix_spawn``, ``os.posix_spawnp``, ``os.system``,
``_posixsubprocess.fork_exec`` and subprocess's own alias of it, which subprocess, asyncio,
multiprocessing, pty, ``os.spawn*`` and ``os.popen`` all go through) are wrapped
(``_wrap_spawns``): the first process a test starts records the pid list first, and after
the test's whole teardown only the processes that appeared since are examined. A process
started by a C extension's own ``fork`` does not arm the check. While it is still in
pytest's tree it is found at session end and at a timeout; its orphans (re-parented out of
pytest's tree) are found there only when the run also started a process through a wrapped
primitive (those examine every process created after the first one).

What happens to leftovers: a grace of ``GRACE`` seconds for processes already exiting (a
teardown that sent SIGTERM and did not wait), then the rest are frozen with SIGSTOP, every
child of a frozen process is frozen too (one read of the process table per round, so a
child forked meanwhile is caught), and all of them get SIGKILL. Processes are never reaped
here: a test's ``Popen`` keeps its returncode. What is still running at session end (a
fixture torn down after the last test, as ``--maxfail`` and ``-x`` do; a process started at
collection) is killed the same way and fails the session.

pytest-timeout's thread method dumps the stacks and ``os._exit()``s the process, so no
teardown runs: its timer function is wrapped (``_wrap_timeout_timer``) so every process this
pytest process owns is killed and listed on stderr first. The signal method raises in the
test and the teardown check runs as usual. A pytest process killed outright (the
``perl -e 'alarm N'`` wall-clock cap, SIGKILL) runs no code at all: the next session start
kills the processes whose marker names an owner that no longer exists, and says so
(``LeakGuard.pytest_sessionstart``). That sweep has only the marker (a process group whose
leader died cannot be told apart from the person's own detached jobs), so on macOS it does
not see platform binaries. An owner counts as gone only when its pid does not exist in this
pid namespace or now belongs to a process that started at another time; a marker of another
namespace, or an owner that cannot be read, is left alone.

``tests/conftest.py`` calls ``install`` at import and registers ``LeakGuard`` as the plugin
``process_leak_guard``. ``-p no:process_leak_guard`` turns it off for one run (e.g. to
measure its cost): nothing is checked or killed, also not at a timeout, and no worker
changes its process group; the marker stays, so what that run leaves behind is still swept
by a later session. Guarded by ``tests/test_process_leak_guard.py``.
"""
from __future__ import annotations

import functools
import os
import signal
import sys
import time
import traceback
from typing import Callable, Iterable, NamedTuple

import psutil
import pytest

ENV = "SWARMAI_TEST_PROCESS_OWNER"
PLUGIN_NAME = "process_leak_guard"
# where an xdist worker puts what was still running at its session end, for the controller
WORKER_KEY = "swarm_process_leaks"
WORKER_DETACHED_KEY = "swarm_process_leaks_detached"
# seconds a leftover may take to finish exiting before it is killed and reported
GRACE = 1.0
_POLL = 0.02
# seconds to wait for SIGSTOP to take effect before the process table is read again
_STOP_WAIT = 0.5
_MAX_ROUNDS = 50
_MAX_DEPTH = 64
_MARK = "_swarm_process_leak_guard"

TOKEN: str | None = None
_SELF: psutil.Process | None = None
_kill: Callable[[int, int], None] = os.kill
# the registered guard (set in its pytest_configure): armed by a spawn during a test
_GUARD: "LeakGuard | None" = None
# processes this pytest process started through a wrapped primitive (any thread), and the
# wall-clock time of the first one: nothing created before it was started by this process
SPAWNS = 0
FIRST_SPAWN_AT: float | None = None
# a process's recorded start is rounded down to a clock tick (Linux: 10 ms)
_START_SLACK = 0.05


def pid_namespace() -> str:
    """This process's pid namespace (Linux), "0" where there is none to tell apart."""
    try:
        return str(os.stat("/proc/self/ns/pid").st_ino)
    except OSError:
        return "0"


def _start_of(pid: int) -> str:
    """When ``pid`` started, in a form no clock change moves: on Linux the start time in
    clock ticks since boot (``/proc/<pid>/stat``; psutil's create_time adds a boot time
    derived from the wall clock, which a clock step or a VM resume shifts), elsewhere the
    kernel's recorded start (macOS ``p_starttime``). Raises psutil.NoSuchProcess when the
    pid does not exist, another psutil.Error when it cannot be read."""
    if sys.platform.startswith("linux"):
        try:
            with open(f"/proc/{pid}/stat", "rb") as fh:
                data = fh.read()
        except FileNotFoundError:
            raise psutil.NoSuchProcess(pid) from None
        except OSError as exc:
            raise psutil.AccessDenied(pid) from exc
        # fields after the command name, which may itself hold spaces and parentheses;
        # starttime is field 22 of stat(5), the 20th after the name
        return data[data.rindex(b")") + 2:].split()[19].decode()
    proc = psutil.Process(pid)
    # psutil's macOS create_time adds back a boot time derived from the wall clock, so a
    # clock step moves it; its platform layer can return the kernel's recorded start as it
    # is (`monotonic=True`, psutil 7.2). That keyword is not on the public API: where the
    # platform layer lacks it (another psutil, another platform) the public value is used.
    raw = getattr(getattr(proc, "_proc", None), "create_time", None)
    if raw is not None:
        try:
            return f"{raw(monotonic=True):.6f}"
        except TypeError:
            pass
    return f"{proc.create_time():.6f}"


def token_of(pid: int) -> str:
    """The marker value naming the pytest process ``pid``."""
    return f"{pid_namespace()}:{pid}:{_start_of(pid)}"


def install(kill: Callable[[int, int], None] | None = None) -> None:
    """Mark this process's environment for its descendants, wrap the spawn primitives and
    pytest-timeout's timer.

    ``kill`` is the unguarded ``os.kill``: conftest's kill guard protects every process under
    the xdist controller that is not a current child of this worker, and an orphan
    re-parented to the controller (or to a subreaper above pytest) would then be refused.
    Attribution here already limits every signal to this process's own processes."""
    global TOKEN, _SELF, _kill
    _SELF = psutil.Process()
    TOKEN = token_of(_SELF.pid)
    os.environ[ENV] = TOKEN
    if kill is not None:
        _kill = kill
    _wrap_spawns()
    _wrap_timeout_timer()


# ---------------------------------------------------------------------------
# when a test starts a process
# ---------------------------------------------------------------------------

def _before_spawn() -> None:
    global SPAWNS, FIRST_SPAWN_AT
    SPAWNS += 1
    if FIRST_SPAWN_AT is None:
        FIRST_SPAWN_AT = time.time()
    guard = _GUARD
    if guard is not None:
        guard.arm()


def _spawn_wrapper(real: Callable) -> Callable:
    @functools.wraps(real)
    def spawn(*args, **kwargs):
        _before_spawn()
        return real(*args, **kwargs)
    setattr(spawn, _MARK, True)
    return spawn


def _wrap_spawns() -> None:
    """Wrap every primitive Python starts a process through; calling it again changes
    nothing. subprocess binds ``_posixsubprocess.fork_exec`` to its own name at import, so
    both are wrapped (each call goes through exactly one of them)."""
    targets: list[tuple[object, str]] = [
        (os, name) for name in ("fork", "forkpty", "posix_spawn", "posix_spawnp", "system")]
    try:
        import _posixsubprocess
        targets.append((_posixsubprocess, "fork_exec"))
    except ImportError:   # Windows
        pass
    import subprocess
    targets.append((subprocess, "_fork_exec"))
    for mod, name in targets:
        real = getattr(mod, name, None)
        if real is None or getattr(real, _MARK, False):
            continue
        setattr(mod, name, _spawn_wrapper(real))


# ---------------------------------------------------------------------------
# reading processes
# ---------------------------------------------------------------------------

def _running(proc: psutil.Process) -> bool:
    """Alive and not a zombie (a zombie has ended; only its parent's wait is missing)."""
    try:
        return proc.is_running() and proc.status() not in (
            psutil.STATUS_ZOMBIE, psutil.STATUS_DEAD)
    except psutil.Error:
        return False


# Set in a session's own environment, every other process's environment reads as hidden,
# as macOS does for platform binaries: the guard's tests run the macOS path on Linux too.
HIDE_ENVIRON = "SWARMAI_TEST_HIDE_ENVIRON"


def _read_marker(proc: psutil.Process) -> tuple[bool, str | None]:
    """(whether its environment could be read, the marker it holds or None)."""
    if os.environ.get(HIDE_ENVIRON) == "1":
        return False, None
    try:
        env = proc.environ()
    except (psutil.Error, OSError, SystemError):
        # SystemError: on macOS psutil's proc_environ can fail with an exception set but not
        # raised as one (seen for a process that ended or is denied mid-read): unreadable.
        return False, None
    # macOS gives no error for a platform binary's environment (/bin/sh, /bin/sleep): it
    # returns an empty one. A running process always has some environment, so an empty one
    # was not read; taken as read, it says "no marker" and the orphan is never attributed.
    if not env:
        return False, None
    return True, env.get(ENV)


def _marker(proc: psutil.Process) -> str | None:
    """The process's marker, None where its environment cannot be read (on macOS any
    platform binary) or holds none."""
    return _read_marker(proc)[1]


def _pgid(pid: int) -> int | None:
    try:
        return os.getpgid(pid)
    except OSError:
        return None


def _sid(pid: int) -> int | None:
    try:
        return os.getsid(pid)
    except OSError:
        return None


def verdict(chain: str, marker: str, in_group: bool, group_shared: bool,
            in_session: bool) -> str | None:
    """The whole decision for a process this run may have started.

    ``chain``: ``"tree"`` (its parent chain reaches pytest); ``"peer"`` (it passes an older
    member of pytest's group that is neither pytest's descendant nor its ancestor: a
    pipeline peer, a background job); ``"ancestor"`` (it reaches an ancestor of pytest that
    is in pytest's group without passing pytest: that ancestor's own child, or an orphan it
    adopted as a subreaper, which only the marker tells apart; macOS has no subreapers);
    ``"orphan"`` (it reaches init, or an ancestor outside pytest's group such as
    task_checks or ``systemd --user``).
    ``marker``: ``"ours"`` (its readable environment holds this run's marker), ``"other"``
    (readable, without it: another run's process, or one that replaced its environment),
    ``"unreadable"`` (macOS for a platform binary).
    ``group_shared``: something this run did not start is active in pytest's group (another
    pytest under ``make -j``, a sibling job starting processes now), so the group key no
    longer tells this run's orphans from that process's (``_group_shared``).
    Returns ``"fail"`` (the test's leak), ``"warn"`` (the test's, but it detached itself into
    a session of its own) or None (not the test's, or nothing ties it to the test)."""
    if chain == "tree":
        return "fail"
    if chain == "peer":
        return None
    if marker == "ours":
        return "fail" if in_session else "warn"
    if marker == "other":
        return None
    if chain == "orphan" and in_group and not group_shared:
        return "fail"
    return None


class _Ctx(NamedTuple):
    me: int
    pgid: int | None
    sid: int | None
    uid: int
    exempt: set[int]
    is_old: Callable[[psutil.Process], bool]
    # pytest's ancestors: where its orphans are re-parented (a subreaper), never peers
    ancestors: set[int]
    # whether something this run did not start shares pytest's group: read once, on demand
    shared: list


def _context(exempt: set[int], is_old: Callable[[psutil.Process], bool]) -> _Ctx:
    me = _SELF.pid if _SELF is not None else os.getpid()
    return _Ctx(me, _pgid(0), _sid(0), os.getuid(), exempt, is_old, _protected() - {me}, [])


def _chain(proc: psutil.Process, ctx: _Ctx) -> tuple[str, int]:
    """Where its parent chain leads: ``("tree" | "peer" | "ancestor" | "orphan", 0)`` or
    ``("fixture", pid)`` when it reaches the fixture-owned process ``pid``."""
    chain = "orphan"
    peer = False
    cur = proc
    for _ in range(_MAX_DEPTH):
        try:
            ppid = cur.ppid()
        except psutil.Error:
            break
        if ppid in ctx.exempt:
            return ("fixture", ppid)
        if ppid == ctx.me:
            chain = "tree"
            break
        if ppid <= 1:
            break
        if ppid in ctx.ancestors:
            # past pytest's ancestors the walk meets only more of them
            if ctx.pgid is not None and _pgid(ppid) == ctx.pgid:
                chain = "ancestor"
            break
        try:
            cur = psutil.Process(ppid)
        except psutil.Error:
            break
        if not peer and ctx.pgid is not None and ctx.is_old(cur) \
                and _pgid(cur.pid) == ctx.pgid:
            peer = True   # unless the walk still reaches pytest (a forkserver's child)
    if chain != "tree" and peer:
        chain = "peer"
    return (chain, 0)


def _is_pytest(proc: psutil.Process) -> bool:
    """Whether the process runs pytest (``pytest ...``, ``python -m pytest ...``): its
    command line is readable for any Python, also on macOS, and holds no secret of ours."""
    try:
        argv = proc.cmdline()
    except psutil.Error:
        return False
    for i, arg in enumerate(argv[:4]):
        if os.path.basename(arg) in ("pytest", "py.test"):
            return True
        if arg == "-m" and i + 1 < len(argv) and argv[i + 1] in ("pytest", "py.test"):
            return True
    return False


def _group_shared(ctx: _Ctx) -> bool:
    """Whether something this run did not start is active in pytest's group: another
    pytest (``make -j``, ``pytest a & pytest b``; by its command line, whatever its age), a
    process created after this run first started one that hangs under an ancestor or an
    older peer of pytest's (a sibling job starting processes now), or such an orphan whose
    readable environment lacks this run's marker. A pipeline peer started with pytest
    (``pytest | tail`` in an agent shell) is older than that and does not count. Read once
    per check (``ctx.shared``)."""
    if ctx.shared:
        return ctx.shared[0]
    since = FIRST_SPAWN_AT - _START_SLACK if FIRST_SPAWN_AT is not None else None
    shared = False
    for pid in psutil.pids():
        if pid == ctx.me or pid in ctx.ancestors or _pgid(pid) != ctx.pgid:
            continue
        try:
            proc = psutil.Process(pid)
            if proc.uids().real != ctx.uid or not _running(proc):
                continue
        except psutil.Error:
            continue
        kind = _chain(proc, ctx)[0]
        if kind in ("tree", "fixture"):
            continue
        if _is_pytest(proc):
            shared = True
            break
        try:
            if since is None or proc.create_time() < since:
                continue
        except psutil.Error:
            continue
        if kind in ("ancestor", "peer"):
            shared = True
        elif kind == "orphan":
            readable, value = _read_marker(proc)
            shared = readable and value != TOKEN
        if shared:
            break
    ctx.shared.append(shared)
    return shared


def _classify(proc: psutil.Process, ctx: _Ctx) -> tuple[str, int] | None:
    """``("fail" | "warn", 0)``, ``("fixture", pid)`` when its chain reaches the
    fixture-owned process ``pid``, or None (see ``verdict``)."""
    try:
        if proc.uids().real != ctx.uid:
            return None   # another user's: never started (or signalled) by this run
    except psutil.Error:
        return None
    chain, fixture = _chain(proc, ctx)
    if chain == "fixture":
        return ("fixture", fixture)
    marker, in_group, shared, in_session = "unreadable", False, False, False
    if chain in ("orphan", "ancestor"):
        readable, value = _read_marker(proc)
        if readable:
            marker = "ours" if TOKEN is not None and value == TOKEN else "other"
        if marker == "ours":
            in_session = ctx.sid is not None and _sid(proc.pid) == ctx.sid
        elif marker == "unreadable" and chain == "orphan":
            in_group = ctx.pgid is not None and _pgid(proc.pid) == ctx.pgid
            shared = in_group and _group_shared(ctx)
    got = verdict(chain, marker, in_group, shared, in_session)
    return (got, 0) if got else None


def _protected() -> set[int]:
    """This process and its ancestors: never signalled, whatever a marker says."""
    pids = {os.getpid()}
    try:
        pids.update(p.pid for p in psutil.Process().parents())
    except psutil.Error:
        pass
    return pids


def _helper_pids() -> set[int]:
    """multiprocessing's interpreter-lifetime helpers, started on first use and kept on
    purpose (killing one only makes multiprocessing start it again with a warning)."""
    pids: set[int] = set()
    rt = sys.modules.get("multiprocessing.resource_tracker")
    pid = getattr(getattr(rt, "_resource_tracker", None), "_pid", None)
    if isinstance(pid, int):
        pids.add(pid)
    fs = sys.modules.get("multiprocessing.forkserver")
    pid = getattr(getattr(fs, "_forkserver", None), "_forkserver_pid", None)
    if isinstance(pid, int):
        pids.add(pid)
    return pids


def _describe(proc: psutil.Process) -> dict:
    try:
        cmd = " ".join(proc.cmdline()) or proc.name()
    except psutil.Error:
        cmd = "?"
    try:
        ppid = proc.ppid()
    except psutil.Error:
        ppid = None
    if len(cmd) > 300:
        cmd = cmd[:297] + "..."
    return {"pid": proc.pid, "cmdline": cmd, "ppid": ppid}


def _ppid_table() -> dict[int, int]:
    """One read of the process table: pid -> ppid, for processes still running."""
    table: dict[int, int] = {}
    for p in psutil.process_iter(["ppid", "status"]):
        info = p.info
        if info.get("status") in (psutil.STATUS_ZOMBIE, psutil.STATUS_DEAD):
            continue
        if info.get("ppid") is not None:
            table[p.pid] = info["ppid"]
    return table


# ---------------------------------------------------------------------------
# ending processes
# ---------------------------------------------------------------------------

def _signal(proc: psutil.Process, sig: int) -> bool:
    try:
        if not proc.is_running():   # the pid was reused: never signal a stranger
            return False
        _kill(proc.pid, sig)
        return True
    except (psutil.Error, OSError):
        return False


def _wait_stopped(procs: Iterable[psutil.Process]) -> None:
    deadline = time.monotonic() + _STOP_WAIT
    pending = list(procs)
    while pending and time.monotonic() < deadline:
        still = []
        for p in pending:
            try:
                if p.status() not in (psutil.STATUS_STOPPED, psutil.STATUS_TRACING_STOP,
                                      psutil.STATUS_ZOMBIE, psutil.STATUS_DEAD):
                    still.append(p)
            except psutil.Error:
                pass
        pending = still
        if pending:
            time.sleep(0.005)


def kill_tree(procs: Iterable[psutil.Process]) -> list[dict]:
    """Freeze ``procs`` and every descendant, then SIGKILL them all; describe each one.

    Frozen first, round by round, so a process cannot fork a child that escapes between
    the read of the process table and its kill. SIGKILL is sent in a ``finally``: nothing
    is left stopped when the walk is interrupted."""
    protected = _protected()
    described: dict[int, dict] = {}
    stopped: dict[int, psutil.Process] = {}
    try:
        frontier = {p.pid: p for p in procs if p.pid not in protected}
        for _ in range(_MAX_ROUNDS):
            if not frontier:
                break
            for pid, p in frontier.items():
                described.setdefault(pid, _describe(p))
                if _signal(p, signal.SIGSTOP):
                    stopped[pid] = p
            _wait_stopped(frontier.values())
            table = _ppid_table()
            frontier = {}
            for pid, ppid in table.items():
                if ppid in stopped and pid not in stopped and pid not in protected:
                    try:
                        frontier[pid] = psutil.Process(pid)
                    except psutil.Error:
                        pass
    finally:
        for p in stopped.values():
            _signal(p, signal.SIGKILL)
    return [described[pid] for pid in described if pid in stopped]


def _settle(procs: list[psutil.Process], grace: float) -> list[psutil.Process]:
    """The ones still running after ``grace`` seconds (polled, never reaped)."""
    alive = [p for p in procs if _running(p)]
    deadline = time.monotonic() + grace
    while alive and time.monotonic() < deadline:
        time.sleep(_POLL)
        alive = [p for p in alive if _running(p)]
    return alive


def _end(fail: list[psutil.Process], warn: list[psutil.Process]) -> tuple[list[dict], list[dict]]:
    """Give both lists the grace, then kill what is left; describe each list."""
    if not fail and not warn:
        return [], []
    left = set(p.pid for p in _settle(fail + warn, GRACE))
    fail = [p for p in fail if p.pid in left]
    warn = [p for p in warn if p.pid in left]
    return (kill_tree(fail) if fail else []), (kill_tree(warn) if warn else [])


def owned_everywhere() -> list[tuple[psutil.Process, str]]:
    """Every running process this pytest process started, with its verdict (``"fail"`` or
    ``"warn"``), fixture-owned ones and multiprocessing's helpers included. Its descendants
    always; any other process only when it was created after this process first started
    one (``FIRST_SPAWN_AT``): what is older, a pipeline peer started with pytest (``pytest |
    tee``) or a job the shell left, was not started by it, and is a peer for the walk."""
    if _SELF is None:
        return []
    since = FIRST_SPAWN_AT - _START_SLACK if FIRST_SPAWN_AT is not None else None

    def is_old(p: psutil.Process) -> bool:
        try:
            return since is None or p.create_time() < since
        except psutil.Error:
            return False

    ctx = _context(set(), is_old)
    protected = _protected()
    out = []
    for proc in psutil.process_iter():
        if proc.pid in protected or not _running(proc):
            continue
        got = _classify(proc, ctx)
        if not got or got[0] not in ("fail", "warn"):
            continue
        if is_old(proc) and not _in_tree(proc, ctx.me):
            continue
        out.append((proc, got[0]))
    return out


def _in_tree(proc: psutil.Process, me: int) -> bool:
    try:
        return any(p.pid == me for p in proc.parents())
    except psutil.Error:
        return False


def describe_leftovers(leftovers: list[dict], what: str, detached: bool = False) -> str:
    if detached:
        lines = [f"{what} left {len(leftovers)} detached process(es) running (each in a "
                 "session of its own, its parent gone); they were killed, and they do not "
                 "fail the test:"]
    else:
        lines = [f"{what} left {len(leftovers)} process(es) running; they were killed:"]
    for d in leftovers:
        lines.append(f"  pid {d['pid']} (parent {d['ppid']}): {d['cmdline']}")
    if not detached:
        lines.append("End every process a test starts before the test returns: wait for it, "
                     "or kill it and what it started (tests/_process_leaks.py).")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# pytest-timeout: kill before its os._exit
# ---------------------------------------------------------------------------

def _wrap_timeout_timer() -> None:
    try:
        import pytest_timeout
    except ImportError:
        return
    real = getattr(pytest_timeout, "timeout_timer", None)
    if real is None or getattr(real, _MARK, False):
        return

    def timeout_timer(item, settings):
        try:
            # the real timer returns without exiting while a debugger is attached: then
            # the test goes on, and so must its processes
            # and under -p no:process_leak_guard the guard is off for the run
            active = item.config.pluginmanager.get_plugin(PLUGIN_NAME) is not None
            if active and (settings.disable_debugger_detection
                           or not pytest_timeout.is_debugging()):
                gone = kill_tree(p for p, _ in owned_everywhere())
                if gone:
                    sys.stderr.write(describe_leftovers(
                        gone, f"{item.nodeid} timed out and") + "\n")
                    sys.stderr.flush()
        except Exception:  # noqa: BLE001 — the timeout itself must still happen
            traceback.print_exc()
        return real(item, settings)

    setattr(timeout_timer, _MARK, True)
    pytest_timeout.timeout_timer = timeout_timer


# ---------------------------------------------------------------------------
# leftovers of a run that was killed outright
# ---------------------------------------------------------------------------

def owner_alive(value: str) -> bool:
    """Whether the pytest process a marker names may still run. Gone only when its pid does
    not exist in this pid namespace, or belongs to a process with another start: a value
    this module did not write, a marker of another namespace and an owner that cannot be
    read all count as alive, so a live run's processes are never taken for leftovers."""
    parts = value.split(":")
    if len(parts) != 3 or not parts[1].isdigit():
        return True
    ns, pid, start = parts[0], int(parts[1]), parts[2]
    if ns != pid_namespace():
        return True
    try:
        return _start_of(pid) == start
    except psutil.NoSuchProcess:
        return False
    except (psutil.Error, OSError, ValueError, IndexError):
        return True


def orphans_of_dead_owners() -> list[psutil.Process]:
    """Running processes whose marker names a pytest process that no longer exists."""
    protected = _protected()
    alive: dict[str, bool] = {}
    out = []
    for proc in psutil.process_iter():
        if proc.pid in protected:
            continue
        value = _marker(proc)
        if not value or value == TOKEN:
            continue
        if value not in alive:
            alive[value] = owner_alive(value)
        if not alive[value] and _running(proc):
            out.append(proc)
    return out


# ---------------------------------------------------------------------------
# the plugin
# ---------------------------------------------------------------------------

class LeakGuard:
    """Kills and reports what a test left running (see the module docstring).

    ``sweep_at_start=False`` skips the session-start sweep of dead owners' leftovers (an
    inner session in this guard's own tests, whose sweeps would otherwise race each other
    for the processes one case plants)."""

    def __init__(self, sweep_at_start: bool = True) -> None:
        self._sweep_at_start = sweep_at_start
        self._in_test = False
        # the pid list taken right before the test's first process start (None: none yet)
        self._baseline: set[int] | None = None
        # higher-scoped fixtures being set up: [key, pid list before their first spawn]
        self._fx_slots: list[list] = []
        # processes a higher-scoped fixture owns, by fixture; pid -> (proc, fixture key)
        self._by_fixture: dict[int, list[psutil.Process]] = {}
        self._fx_before: dict[int, set[int]] = {}
        self._exempt: dict[int, tuple[psutil.Process, int]] = {}
        # fixtures finalized during this item's teardown: their processes and pid lists
        self._released: list[psutil.Process] = []
        self._released_before: list[set[int]] = []
        # xdist controller: what the workers had still running at their session end
        self._from_workers: list[dict] = []
        self._detached_from_workers: list[dict] = []

    def pytest_configure(self, config):
        global _GUARD
        _GUARD = self
        if hasattr(config, "workerinput"):
            # an xdist worker leads a process group of its own, so the group key separates
            # its tests' orphans from a sibling worker's (the controller stays put)
            try:
                if os.getpgid(0) != os.getpid():
                    os.setpgid(0, 0)
            except OSError:
                pass

    def pytest_unconfigure(self, config):
        global _GUARD
        if _GUARD is self:
            _GUARD = None

    def arm(self) -> None:
        """Called right before this process starts a process."""
        snap = None
        if self._in_test and self._baseline is None:
            snap = set(psutil.pids())
            self._baseline = snap
        for slot in self._fx_slots:
            if slot[1] is None:
                slot[1] = snap if snap is not None else set(psutil.pids())
                snap = slot[1]

    # -- per test ----------------------------------------------------------

    @pytest.hookimpl(tryfirst=True)
    def pytest_runtest_setup(self, item):
        if TOKEN is not None and os.environ.get(ENV) != TOKEN:
            os.environ[ENV] = TOKEN   # a test that deleted it without restoring it
        self._baseline = None
        self._in_test = True

    @pytest.hookimpl(wrapper=True, tryfirst=True)
    def pytest_runtest_teardown(self, item, nextitem):
        try:
            result = yield
        except BaseException:
            fail, warn = self.end_of_test()
            if fail:
                item.add_report_section("teardown", "leaked processes",
                                        describe_leftovers(fail, item.nodeid))
            if warn:
                item.add_report_section("teardown", "detached processes",
                                        describe_leftovers(warn, item.nodeid, detached=True))
            raise
        fail, warn = self.end_of_test()
        if warn:
            item.warn(pytest.PytestWarning(describe_leftovers(warn, item.nodeid, detached=True)))
        if fail:
            pytest.fail(describe_leftovers(fail, item.nodeid), pytrace=False)
        return result

    def _exempt_pids(self) -> set[int]:
        for pid, (proc, _) in list(self._exempt.items()):
            if not _running(proc):
                del self._exempt[pid]
        return set(self._exempt)

    def _own(self, proc: psutil.Process, key: int) -> None:
        self._by_fixture.setdefault(key, []).append(proc)
        self._exempt[proc.pid] = (proc, key)

    def _scan(self, before: set[int]) -> tuple[list[psutil.Process], list[psutil.Process]]:
        """The processes that appeared since ``before`` and are this run's, as (fail, warn);
        one whose chain reaches a fixture's process becomes that fixture's."""
        exempt = self._exempt_pids()
        helpers = _helper_pids()
        ctx = _context(exempt, lambda p: p.pid in before)
        fail, warn = [], []
        for pid in psutil.pids():
            if pid in before or pid == ctx.me or pid in exempt or pid in helpers:
                continue
            try:
                proc = psutil.Process(pid)
            except psutil.Error:
                continue
            if not _running(proc):
                continue
            got = _classify(proc, ctx)
            if got is None:
                continue
            if got[0] == "fixture":
                self._own(proc, self._exempt[got[1]][1])
            elif got[0] == "fail":
                fail.append(proc)
            else:
                warn.append(proc)
        return fail, warn

    def end_of_test(self) -> tuple[list[dict], list[dict]]:
        """Kill what the finished test left running; describe each, as (fail, warn); both
        empty when nothing was left (or the test started no process)."""
        self._in_test = False
        before, self._baseline = self._baseline, None
        released, self._released = self._released, []
        released_before, self._released_before = self._released_before, []
        if before is None and not released:
            return [], []
        # a fixture finalized here: what appeared since its setup is looked at too
        for fx_before in released_before:
            before = fx_before if before is None else before & fx_before
        fail, warn = self._scan(before) if before is not None else ([], [])
        seen = {p.pid for p in fail + warn}
        fail += [p for p in released if p.pid not in seen and _running(p)]
        return _end(fail, warn)

    # -- higher-scoped fixtures --------------------------------------------

    @pytest.hookimpl(wrapper=True)
    def pytest_fixture_setup(self, fixturedef, request):
        if fixturedef.scope == "function":
            return (yield)
        slot = [id(fixturedef), None]
        self._fx_slots.append(slot)
        try:
            return (yield)
        finally:
            self._fx_slots.remove(slot)
            if slot[1] is not None:   # the fixture started a process
                fail, warn = self._scan(slot[1])
                for p in fail + warn:
                    self._own(p, id(fixturedef))
                self._fx_before[id(fixturedef)] = slot[1]

    def pytest_fixture_post_finalizer(self, fixturedef, request):
        if fixturedef.scope == "function":
            return
        key = id(fixturedef)
        procs = self._by_fixture.pop(key, None)
        fx_before = self._fx_before.pop(key, None)
        if not procs:
            return
        for p in procs:
            self._exempt.pop(p.pid, None)
        self._released.extend(procs)
        if fx_before is not None:
            self._released_before.append(fx_before)

    # -- the session -------------------------------------------------------

    def pytest_sessionstart(self, session):
        if not self._sweep_at_start or hasattr(session.config, "workerinput"):
            return   # an xdist worker: the controller sweeps once
        gone = kill_tree(orphans_of_dead_owners())
        if gone:
            text = describe_leftovers(gone, "an earlier test run that ended without cleanup")
            reporter = session.config.pluginmanager.get_plugin("terminalreporter")
            if reporter is not None:
                reporter.write_line(f"WARNING: {text}", yellow=True)
            else:
                print(f"WARNING: {text}", file=sys.stderr)

    def end_of_session(self) -> tuple[list[dict], list[dict]]:
        """Kill what this process still has running once every fixture is torn down (a
        fixture finalized outside any test, as after ``--maxfail``/``-x``; a process started
        outside any test); multiprocessing's helpers stay. As (fail, warn)."""
        helpers = _helper_pids()
        self._released, self._exempt, self._by_fixture = [], {}, {}
        found = [(p, v) for p, v in owned_everywhere() if p.pid not in helpers]
        return _end([p for p, v in found if v == "fail"], [p for p, v in found if v == "warn"])

    @pytest.hookimpl(wrapper=True, trylast=True)
    def pytest_sessionfinish(self, session, exitstatus):
        """After the runner tore the remaining fixtures down (its own sessionfinish). An
        xdist worker hands its leftovers to the controller, whose run then fails (a
        worker's stderr and exit status do not reach the run). trylast: inside xdist's
        own wrapper, which sends ``workeroutput`` to the controller after its yield."""
        result = yield
        config = session.config
        if config.pluginmanager.hasplugin("dsession"):   # the xdist controller
            found, self._from_workers = self._from_workers, []
            detached, self._detached_from_workers = self._detached_from_workers, []
        else:
            found, detached = self.end_of_session()
            workeroutput = getattr(config, "workeroutput", None)
            if isinstance(workeroutput, dict):
                workeroutput[WORKER_KEY] = found
                workeroutput[WORKER_DETACHED_KEY] = detached
                return result
        if detached:
            print("\nWARNING: " + describe_leftovers(
                detached, "the test session (outside any test)", detached=True),
                file=sys.stderr)
        if found:
            print("\n" + describe_leftovers(found, "the test session (outside any test)"),
                  file=sys.stderr)
            if not session.exitstatus:
                session.exitstatus = 1  # pytest.ExitCode.TESTS_FAILED
        return result

    @pytest.hookimpl(optionalhook=True)
    def pytest_testnodedown(self, node, error):
        output = getattr(node, "workeroutput", None)
        if isinstance(output, dict):
            self._from_workers.extend(output.get(WORKER_KEY) or [])
            self._detached_from_workers.extend(output.get(WORKER_DETACHED_KEY) or [])
