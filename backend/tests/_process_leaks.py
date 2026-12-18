"""A test must not leave a process running after it ends.

What happened: a test ran a command through ``sh -c``; what the shell started looped
forever. pytest-timeout ended the test and ``subprocess.run(timeout=...)`` killed its direct
child, but the grandchild had been re-parented to init and kept spinning for hours, unseen.
Any test that starts a process tree (``sh -c``, git hooks, the exec shims, the backend
binary) can leave the same orphans, on a developer machine, on a Hive and in CI.

How a test's processes are found:

- every pytest process (a serial run, an xdist controller and each worker) puts
  ``SWARMAI_TEST_PROCESS_OWNER=<pid namespace>:<pid>:<start>`` into its own environment at
  conftest import (``install``), so every descendant that inherits the environment carries
  it, also once its parent died and it was re-parented: a walk of the parent chain alone
  loses such a process. ``<start>`` is clock-independent (``_start_of``), so a reused pid
  never passes for its first owner;
- before a test the pid list is recorded (one read of the process list, about 0.1 ms);
  after the test's whole teardown only the processes that appeared since are looked at. One
  is the test's when its parent chain reaches this process or its marker is this process's
  own value. Zombies, multiprocessing's resource tracker and forkserver, and the processes a
  class/module/package/session fixture started during its setup are not: those, and every
  descendant of theirs a later test's check sees, are the fixture's until it is finalized,
  and are checked then.
- Not found: a descendant that replaced its environment (``env -i ...``) AND lost its parent
  before the test ended. Nothing else ties it to this run safely, and killing a process that
  cannot be tied to the run could hit the person's own work.

What happens to them: a grace of ``GRACE`` seconds for processes that are already exiting
(a teardown that sent SIGTERM and did not wait), then the rest are frozen with SIGSTOP,
every child of a frozen process is frozen too (one read of the process table per round, so
a child forked meanwhile is caught), and all of them get SIGKILL. The test then fails at
teardown, naming each process. Processes are never reaped here: a test's ``Popen`` keeps
its returncode. What is still running at session end (a fixture torn down after the last
test, as ``--maxfail`` and ``-x`` do) is killed the same way and fails the session.

pytest-timeout's thread method dumps the stacks and ``os._exit()``s the process, so no
teardown runs: its timer function is wrapped (``_wrap_timeout_timer``) so every process this
pytest process owns is killed and listed on stderr first. The signal method raises in the
test and the teardown check above runs as usual. A pytest process killed outright (the
``perl -e 'alarm N'`` wall-clock cap, SIGKILL) runs no code at all: the next session start
kills the processes whose marker names an owner that no longer exists, and says so
(``LeakGuard.pytest_sessionstart``). An owner counts as gone only when its pid does not
exist in this pid namespace or now belongs to a process that started at another time; a
marker of another namespace, or an owner that cannot be read, is left alone.

``tests/conftest.py`` calls ``install`` at import and registers ``LeakGuard`` as the plugin
``process_leak_guard``. ``-p no:process_leak_guard`` turns it off for one run (e.g. to
measure its cost): nothing is checked or killed, also not at a timeout; the marker stays,
so what that run leaves behind is still swept by a later session. Guarded by
``tests/test_process_leak_guard.py``.
"""
from __future__ import annotations

import os
import signal
import sys
import time
import traceback
from typing import Callable, Iterable

import psutil
import pytest

ENV = "SWARMAI_TEST_PROCESS_OWNER"
PLUGIN_NAME = "process_leak_guard"
# where an xdist worker puts what was still running at its session end, for the controller
WORKER_KEY = "swarm_process_leaks"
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
    return f"{psutil.Process(pid).create_time():.6f}"


def token_of(pid: int) -> str:
    """The marker value naming the pytest process ``pid``."""
    return f"{pid_namespace()}:{pid}:{_start_of(pid)}"


def install(kill: Callable[[int, int], None] | None = None) -> None:
    """Mark this process's environment for its descendants and wrap pytest-timeout's timer.

    ``kill`` is the unguarded ``os.kill``: conftest's kill guard protects every process under
    the xdist controller that is not a current child of this worker, and an orphan
    re-parented to the controller (or to a subreaper above pytest) would then be refused.
    Attribution here already limits every signal to this process's own descendants."""
    global TOKEN, _SELF, _kill
    _SELF = psutil.Process()
    TOKEN = token_of(_SELF.pid)
    os.environ[ENV] = TOKEN
    if kill is not None:
        _kill = kill
    _wrap_timeout_timer()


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


def _marker(proc: psutil.Process) -> str | None:
    try:
        return proc.environ().get(ENV)
    except (psutil.Error, OSError):
        return None


def _attribute(proc: psutil.Process, me: int, exempt: set[int]) -> tuple[str, int] | None:
    """``("test", 0)`` when ``proc`` is this pytest process's (parent chain or marker),
    ``("fixture", pid)`` when its chain reaches the fixture-owned process ``pid``, else None."""
    cur = proc
    for _ in range(_MAX_DEPTH):
        try:
            ppid = cur.ppid()
        except psutil.Error:
            break
        if ppid in exempt:
            return ("fixture", ppid)
        if ppid == me:
            return ("test", 0)
        if ppid <= 1:
            break
        try:
            cur = psutil.Process(ppid)
        except psutil.Error:
            break
    if TOKEN is not None and _marker(proc) == TOKEN:
        return ("test", 0)
    return None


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


def owned_everywhere() -> list[psutil.Process]:
    """Every running process this pytest process started (fixture-owned and helpers too):
    its descendants by one read of the process table, plus every process carrying its
    marker."""
    if _SELF is None:
        return []
    me = _SELF.pid
    table = _ppid_table()
    children: dict[int, list[int]] = {}
    for pid, ppid in table.items():
        children.setdefault(ppid, []).append(pid)
    found: set[int] = set()
    todo = list(children.get(me, []))
    while todo:
        pid = todo.pop()
        if pid not in found:
            found.add(pid)
            todo.extend(children.get(pid, []))
    for pid in table:
        if pid in found or pid == me:
            continue
        try:
            proc = psutil.Process(pid)
        except psutil.Error:
            continue
        if _marker(proc) == TOKEN:
            found.add(pid)
    out = []
    for pid in found:
        try:
            out.append(psutil.Process(pid))
        except psutil.Error:
            pass
    return out


def describe_leftovers(leftovers: list[dict], what: str) -> str:
    lines = [f"{what} left {len(leftovers)} process(es) running; they were killed:"]
    for d in leftovers:
        lines.append(f"  pid {d['pid']} (parent {d['ppid']}): {d['cmdline']}")
    lines.append("End every process a test starts before the test returns: wait for it, or "
                 "kill it and what it started (tests/_process_leaks.py).")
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
                gone = kill_tree(owned_everywhere())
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
        self._baseline: set[int] | None = None
        # processes a higher-scoped fixture owns, by fixture; pid -> fixture key
        self._by_fixture: dict[int, list[psutil.Process]] = {}
        self._exempt: dict[int, tuple[psutil.Process, int]] = {}
        # processes of a fixture finalized during this item's teardown, checked at its end
        self._released: list[psutil.Process] = []
        # xdist controller: what the workers had still running at their session end
        self._from_workers: list[dict] = []

    # -- per test ----------------------------------------------------------

    @pytest.hookimpl(tryfirst=True)
    def pytest_runtest_setup(self, item):
        if TOKEN is not None:
            os.environ[ENV] = TOKEN   # a test that deleted it without restoring it
        self._baseline = set(psutil.pids())

    @pytest.hookimpl(wrapper=True, tryfirst=True)
    def pytest_runtest_teardown(self, item, nextitem):
        try:
            result = yield
        except BaseException:
            leftovers = self.end_of_test()
            if leftovers:
                item.add_report_section("teardown", "leaked processes",
                                        describe_leftovers(leftovers, item.nodeid))
            raise
        leftovers = self.end_of_test()
        if leftovers:
            pytest.fail(describe_leftovers(leftovers, item.nodeid), pytrace=False)
        return result

    def _exempt_pids(self) -> set[int]:
        for pid, (proc, _) in list(self._exempt.items()):
            if not _running(proc):
                del self._exempt[pid]
        return set(self._exempt)

    def _own(self, proc: psutil.Process, key: int) -> None:
        self._by_fixture.setdefault(key, []).append(proc)
        self._exempt[proc.pid] = (proc, key)

    def _new_owned(self, before: set[int]) -> list[psutil.Process]:
        """Processes that appeared since ``before`` and are this pytest process's; one whose
        chain reaches a fixture's process becomes that fixture's (checked at its end)."""
        me = _SELF.pid if _SELF is not None else os.getpid()
        exempt = self._exempt_pids()
        helpers = _helper_pids()
        owned = []
        for pid in psutil.pids():
            if pid in before or pid == me or pid in exempt or pid in helpers:
                continue
            try:
                proc = psutil.Process(pid)
            except psutil.Error:
                continue
            if not _running(proc):
                continue
            got = _attribute(proc, me, exempt)
            if got is None:
                continue
            if got[0] == "test":
                owned.append(proc)
            else:
                self._own(proc, self._exempt[got[1]][1])
        return owned

    def end_of_test(self) -> list[dict]:
        """Kill what the finished test left running; describe each (empty: nothing left)."""
        before, self._baseline = self._baseline, None
        released, self._released = self._released, []
        if before is None:
            return []
        owned = self._new_owned(before)
        owned += [p for p in released if _running(p)]
        if not owned:
            return []
        survivors = _settle(owned, GRACE)
        return kill_tree(survivors) if survivors else []

    # -- higher-scoped fixtures --------------------------------------------

    @pytest.hookimpl(wrapper=True)
    def pytest_fixture_setup(self, fixturedef, request):
        if fixturedef.scope == "function":
            return (yield)
        before = set(psutil.pids())
        try:
            return (yield)
        finally:
            for p in self._new_owned(before):
                self._own(p, id(fixturedef))

    def pytest_fixture_post_finalizer(self, fixturedef, request):
        if fixturedef.scope == "function":
            return
        procs = self._by_fixture.pop(id(fixturedef), None)
        if not procs:
            return
        for p in procs:
            self._exempt.pop(p.pid, None)
        self._released.extend(procs)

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

    def end_of_session(self) -> list[dict]:
        """Kill what this process still has running once every fixture is torn down (a
        fixture finalized outside any test, as after ``--maxfail``/``-x``; a process started
        outside any test); multiprocessing's helpers stay."""
        helpers = _helper_pids()
        self._released, self._exempt, self._by_fixture = [], {}, {}
        procs = [p for p in owned_everywhere() if p.pid not in helpers and _running(p)]
        survivors = _settle(procs, GRACE) if procs else []
        return kill_tree(survivors) if survivors else []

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
        else:
            found = self.end_of_session()
            workeroutput = getattr(config, "workeroutput", None)
            if found and isinstance(workeroutput, dict):
                workeroutput[WORKER_KEY] = found
                return result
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
