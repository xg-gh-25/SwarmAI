"""tests/_process_leaks.py: a test that leaves a process running is cleaned up and reported.

Each case runs an inner pytest session on a generated test file whose conftest installs the
guard exactly as tests/conftest.py does, then checks the inner outcome and, by a unique
``sleep`` argument, whether the processes it started still run. Every case kills what it
planted in a ``finally``, so a guard that fails leaves nothing behind for this test's own
guard to report. Every case holds on macOS and Linux: none relies on reading a platform
binary's environment (macOS shows no environment of /bin/sleep or /bin/sh), and a case that
needs a readable marker plants the test's own interpreter and asserts the outcome that
matches whether its marker can be read here.
"""
from __future__ import annotations

import os
import shlex
import signal
import subprocess
import sys
import textwrap
import time
import uuid
from pathlib import Path

import psutil
import pytest

from tests import _process_leaks

BACKEND = Path(__file__).resolve().parents[1]

# The inner session's sweep of dead owners' leftovers is on only where a case asks for it:
# with every inner session sweeping, cases run at once (xdist) would kill what another
# case planted.
INNER_CONFTEST = """
import sys
sys.path.insert(0, {backend!r})
from tests import _process_leaks
_process_leaks.install()


def pytest_configure(config):
    config.pluginmanager.register(_process_leaks.LeakGuard(sweep_at_start={sweep!r}),
                                  _process_leaks.PLUGIN_NAME)
"""


def _tag() -> str:
    """A unique sleep duration: the processes of one case are found by their argv."""
    return f"300.{uuid.uuid4().int % 10**9:09d}"


def _with_arg(arg: str) -> list[psutil.Process]:
    out = []
    for p in psutil.process_iter(["cmdline", "status"]):
        try:
            if arg in (p.info["cmdline"] or []) and p.info["status"] != psutil.STATUS_ZOMBIE:
                out.append(p)
        except psutil.Error:
            pass
    return out


def _cleanup(arg: str) -> None:
    """Kill every process whose command line holds ``arg`` (a shell around it too), through
    the guard's own kill: an orphan re-parented to a subreaper above pytest (task_checks
    is one) is refused by conftest's kill guard, so ``Popen.kill`` would fail silently."""
    procs = []
    for p in psutil.process_iter(["cmdline"]):
        try:
            if any(arg in a for a in (p.info["cmdline"] or [])):
                procs.append(p)
        except psutil.Error:
            pass
    _process_leaks.kill_tree(procs)


# ``no-environ``: the inner session reads every environment as hidden, as macOS does for a
# platform binary, so Linux runs the macOS path as well
HIDDEN = pytest.mark.parametrize("hidden", [False, True], ids=["environ", "no-environ"])


def _inner_argv(tmp_path: Path, body: str, *args: str, xdist: bool = False,
                sweep: bool = False, hidden: bool = False) -> tuple[list[str], dict]:
    """Write an inner session's files into ``tmp_path``; its argv and Popen keywords."""
    tmp_path.mkdir(parents=True, exist_ok=True)
    (tmp_path / "conftest.py").write_text(
        INNER_CONFTEST.format(backend=str(BACKEND), sweep=sweep))
    (tmp_path / "pytest.ini").write_text("[pytest]\n")
    (tmp_path / "test_inner.py").write_text(textwrap.dedent(body))
    argv = [sys.executable, "-m", "pytest", "-p", "no:cacheprovider",
            *([] if xdist else ["-p", "no:xdist"]), "-q", "-rA", "--rootdir", str(tmp_path),
            "-c", str(tmp_path / "pytest.ini"), *args, str(tmp_path / "test_inner.py")]
    return argv, {"cwd": tmp_path, "text": True,
                  "env": {**os.environ, _process_leaks.HIDE_ENVIRON: "1" if hidden else "0"}}


def _inner(tmp_path: Path, body: str, *args: str, timeout: float = 60,
           xdist: bool = False, sweep: bool = False,
           hidden: bool = False) -> subprocess.CompletedProcess:
    argv, kw = _inner_argv(tmp_path, body, *args, xdist=xdist, sweep=sweep, hidden=hidden)
    return subprocess.run(argv, capture_output=True, timeout=timeout, **kw)


def _out(got: subprocess.CompletedProcess) -> str:
    return got.stdout + got.stderr


def _python_sleep(tag: str, prelude: str = "") -> list[str]:
    """An argv of this interpreter sleeping ``tag`` seconds (a program whose environment
    macOS shows, unlike a platform binary's), after running ``prelude``."""
    return [sys.executable, "-c", f"import os, time; {prelude}time.sleep({tag})"]


def _marker_readable() -> bool:
    """Whether this machine shows the marker of a process running this interpreter."""
    value = "probe:" + uuid.uuid4().hex
    p = subprocess.Popen(_python_sleep("30"), env={**os.environ, _process_leaks.ENV: value})
    try:
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            if _process_leaks._marker(psutil.Process(p.pid)) == value:
                return True
            time.sleep(0.02)
        return False
    finally:
        p.kill()
        p.wait()


def _alive_with(tag: str) -> list[psutil.Process]:
    """Running processes whose command line holds ``tag`` anywhere."""
    out = []
    for p in psutil.process_iter(["cmdline", "status"]):
        try:
            if p.info["status"] != psutil.STATUS_ZOMBIE \
                    and any(tag in a for a in (p.info["cmdline"] or [])):
                out.append(p)
        except psutil.Error:
            pass
    return out


def test_a_leaked_grandchild_is_killed_and_errors_the_test(tmp_path):
    tag = _tag()
    try:
        got = _inner(tmp_path, f"""
            import subprocess
            def test_leaves_a_grandchild():
                # `; :` keeps the shell from exec-ing sleep: sh is the child, sleep its child
                subprocess.Popen(["sh", "-c", "sleep {tag}; :"])
            """)
        out = _out(got)
        assert got.returncode == 1, out
        assert "1 passed, 1 error" in out, out
        assert "ERROR at teardown of test_leaves_a_grandchild" in out, out
        assert f"sleep {tag}" in out and "were killed" in out, out
        assert _with_arg(tag) == []
    finally:
        _cleanup(tag)


@HIDDEN
def test_an_xdist_workers_leak_is_caught_by_that_worker(tmp_path, hidden):
    """Each worker leads a process group of its own: a worker's orphaned sleep (no
    environment read) is its test's error, and the other worker's clean test stays green."""
    tag = _tag()
    try:
        got = _inner(tmp_path, f"""
            import subprocess
            def test_leaks():
                subprocess.run(["sh", "-c", "sleep {tag} >/dev/null 2>&1 &"], check=True)

            def test_clean():
                subprocess.run(["true"], check=True)
            """, "-n", "2", xdist=True, hidden=hidden)
        out = _out(got)
        assert "2 passed, 1 error" in out, out
        assert f"sleep {tag}" in out, out
        assert _with_arg(tag) == []
    finally:
        _cleanup(tag)


@HIDDEN
def test_an_orphaned_grandchild_is_found_by_its_group(tmp_path, hidden):
    """The incident's shape: the shell exits, its sleep is re-parented; it kept pytest's
    process group, which is what finds it (macOS shows no environment of /bin/sleep)."""
    tag = _tag()
    try:
        got = _inner(tmp_path, f"""
            import os, subprocess, time, psutil
            def test_leaves_an_orphan():
                subprocess.run(["sh", "-c", "sleep {tag} >/dev/null 2>&1 &"], check=True)
                # the shell may exit before its child has exec'd sleep
                deadline = time.monotonic() + 10
                orphan = []
                while not orphan and time.monotonic() < deadline:
                    orphan = [p for p in psutil.process_iter(["cmdline"])
                              if "{tag}" in (p.info["cmdline"] or [])]
                    time.sleep(0.01)
                # its shell is gone: the parent chain no longer reaches this process
                assert orphan and orphan[0].ppid() != os.getpid()
            """, hidden=hidden)
        out = _out(got)
        assert "1 passed, 1 error" in out, out
        assert f"sleep {tag}" in out, out
        assert _with_arg(tag) == []
    finally:
        _cleanup(tag)


def test_a_test_whose_processes_ended_reports_nothing(tmp_path):
    tag = _tag()
    got = _inner(tmp_path, f"""
        import subprocess
        def test_waits_for_its_tree():
            subprocess.run(["sh", "-c", "sleep 0.1; echo {tag}"], check=True)

        def test_kills_its_tree():
            p = subprocess.Popen(["sh", "-c", "exec sleep {tag}"])
            p.kill()
            p.wait()

        def test_starts_nothing():
            pass
        """)
    out = _out(got)
    assert got.returncode == 0, out
    assert "3 passed" in out and "error" not in out and "killed" not in out, out


def test_a_forking_leftover_is_killed_with_its_children(tmp_path):
    tag = _tag()
    try:
        got = _inner(tmp_path, f"""
            import subprocess, time
            def test_leaves_a_forker():
                subprocess.Popen(["sh", "-c", "while :; do sleep {tag} & sleep 0.01; done"])
                time.sleep(0.3)
            """)
        out = _out(got)
        assert "1 passed, 1 error" in out, out
        time.sleep(0.2)   # nothing may come back: no forker is left to start one
        assert _with_arg(tag) == []
    finally:
        _cleanup(tag)


def test_a_module_fixture_process_lives_until_the_fixture_ends(tmp_path):
    kept, leaked = _tag(), _tag()
    try:
        got = _inner(tmp_path, f"""
            import subprocess, pytest

            @pytest.fixture(scope="module")
            def server():
                p = subprocess.Popen(["sleep", "{kept}"])
                yield p
                p.kill()
                p.wait()

            @pytest.fixture(scope="module")
            def leaky_server():
                yield subprocess.Popen(["sleep", "{leaked}"])

            def test_one(server):
                assert server.poll() is None

            def test_two(server):
                assert server.poll() is None   # not killed after test_one

            def test_three(leaky_server):
                assert leaky_server.poll() is None
            """)
        out = _out(got)
        # the leaky fixture is finalized in test_three's teardown, which reports its process
        assert "3 passed, 1 error" in out, out
        assert "ERROR at teardown of test_three" in out, out
        assert f"sleep {leaked}" in out and f"sleep {kept}" not in out, out
        assert _with_arg(kept) == [] and _with_arg(leaked) == []
    finally:
        _cleanup(kept)
        _cleanup(leaked)


@HIDDEN
@pytest.mark.parametrize("kind", ["stranger", "peer", "ancestor"])
def test_a_process_this_run_did_not_start_is_not_signalled(tmp_path, kind, hidden):
    """A process that appears during the inner test but was started by a process the inner
    run did not start. ``stranger``: a spawner this outer test started before the inner run
    starts it in a session of its own and exits (a sibling's orphan). ``peer``: the spawner
    is itself an orphan left in pytest's group before the run (a job the shell left) and
    stays, so the process is in pytest's own group, its chain reaches init, and its parent,
    an older member of that group, is not pytest's descendant. ``ancestor``: this outer
    test process, the inner pytest's parent and in its group, starts it (the agent shell's
    own child). None of them is the inner run's."""
    tag = _tag()
    fifo = tmp_path / "spawn"
    os.mkfifo(fifo)
    spawner = thread = None
    started: list = []
    if kind == "ancestor":
        import threading

        def start_on_request():
            with open(fifo) as f:
                f.readline()
            started.append(subprocess.Popen(["sleep", tag]))
        thread = threading.Thread(target=start_on_request, daemon=True)
        thread.start()
    else:
        tail = "" if kind == "stranger" else "p.wait()\n"
        code = ("import subprocess, sys\n"
                f"line = open({str(fifo)!r}).readline()\n"
                f"p = subprocess.Popen(['sleep', {tag!r}], start_new_session={kind == 'stranger'!r})\n"
                + tail)
        if kind == "stranger":
            spawner = subprocess.Popen([sys.executable, "-c", code])
        else:   # orphaned at once: its shell exits, it stays in this group
            background = " ".join(shlex.quote(a) for a in (sys.executable, "-c", code)) \
                + " >/dev/null 2>&1 " + chr(38)
            subprocess.run(["sh", "-c", background], check=True)
    try:
        got = _inner(tmp_path, f"""
            import subprocess, time, psutil
            def test_asks_a_stranger_to_start_one():
                subprocess.run(["true"], check=True)   # a spawn of its own arms the check
                with open({str(fifo)!r}, "w") as f:
                    f.write("go\\n")
                deadline = time.monotonic() + 10
                while time.monotonic() < deadline:
                    if any("{tag}" in (p.info["cmdline"] or [])
                           for p in psutil.process_iter(["cmdline"])):
                        return
                    time.sleep(0.02)
                raise AssertionError("the stranger's process never started")
            """, hidden=hidden)
        out = _out(got)
        assert got.returncode == 0, out
        assert "1 passed" in out and "killed" not in out, out
        assert len(_with_arg(tag)) == 1, "a process the inner run did not start was killed"
    finally:
        _cleanup(tag)
        if spawner is not None:
            spawner.kill()
            spawner.wait()
        if thread is not None:
            thread.join(5)
        for p in started:
            p.wait()


@HIDDEN
def test_a_sibling_that_orphans_a_process_and_exits(tmp_path, hidden):
    """A sibling in pytest's group, not pytest's descendant, starts a process during the
    inner test and exits at once: the process is an orphan in pytest's group. Where its
    environment can be read, its marker (the outer run's) says it is not the inner run's:
    left alone. Where it cannot (macOS, a platform binary; here every read hidden), nothing
    tells it from the run's own: it is taken for the test's, the documented case."""
    readable = not hidden and _marker_readable()
    tag = _tag()
    fifo = tmp_path / "spawn"
    os.mkfifo(fifo)
    code = ("import subprocess\n"
            f"open({str(fifo)!r}).readline()\n"
            f"subprocess.Popen({_python_sleep(tag)!r})\n")
    sibling = subprocess.Popen([sys.executable, "-c", code])
    try:
        sleeper_code = _python_sleep(tag)[2]   # its -c source: an argv element of its own
        got = _inner(tmp_path, f"""
            import subprocess, time, psutil
            def test_meanwhile_a_sibling_starts_one():
                subprocess.run(["true"], check=True)   # a spawn of its own arms the check
                with open({str(fifo)!r}, "w") as f:
                    f.write("go\\n")
                deadline = time.monotonic() + 10
                orphan = None
                while orphan is None and time.monotonic() < deadline:
                    orphan = next((p for p in psutil.process_iter(["cmdline"])
                                   if p.pid != {sibling.pid}
                                   and {sleeper_code!r} in (p.info["cmdline"] or [])), None)
                    time.sleep(0.02)
                assert orphan is not None, "the sibling's process never started"
                while orphan.ppid() == {sibling.pid} and time.monotonic() < deadline:
                    time.sleep(0.02)   # the sibling exits: its process is re-parented
                assert orphan.ppid() != {sibling.pid}, "the sibling never exited"
            """, hidden=hidden)
        sibling.wait(timeout=10)
        out = _out(got)
        if readable:
            assert got.returncode == 0 and "1 passed" in out and tag not in out, out
            assert len(_alive_with(tag)) == 1, "a sibling's orphan was killed"
        else:
            assert "1 passed, 1 error" in out and tag in out, out
            assert _alive_with(tag) == []
    finally:
        _cleanup(tag)
        if sibling.poll() is None:
            sibling.kill()
            sibling.wait()


def test_a_thread_method_timeout_kills_the_tree_before_exit(tmp_path):
    tag = _tag()
    try:
        got = _inner(tmp_path, f"""
            import subprocess, time
            def test_hangs():
                subprocess.Popen(["sh", "-c", "sleep {tag}; :"])
                time.sleep(60)
            """, "--timeout=2", "--timeout-method=thread")
        out = _out(got)
        assert got.returncode != 0, out
        assert "Timeout" in out and "timed out and left" in out, out
        assert f"sleep {tag}" in out, out
        assert _with_arg(tag) == []
    finally:
        _cleanup(tag)


def test_a_blocked_guard_kills_nothing_at_a_timeout(tmp_path):
    """-p no:process_leak_guard turns the guard off, its pytest-timeout path included."""
    tag = _tag()
    # the child carries this outer run's (live) marker: once the inner run is gone, a dead
    # owner's sweep running at the same time (another xdist worker) leaves it alone
    env = {_process_leaks.ENV: _process_leaks.token_of(os.getpid())}
    try:
        got = _inner(tmp_path, f"""
            import os, subprocess, time
            def test_hangs():
                subprocess.Popen(["sh", "-c", "sleep {tag}; :"], env={{**os.environ, **{env!r}}})
                time.sleep(60)
            """, "--timeout=2", "--timeout-method=thread", "-p", "no:process_leak_guard")
        out = _out(got)
        assert "Timeout" in out and "timed out and left" not in out, out
        assert len(_with_arg(tag)) == 1, "the blocked guard killed the timed-out test's child"
    finally:
        _cleanup(tag)


def test_a_signal_method_timeout_still_checks_at_teardown(tmp_path):
    tag = _tag()
    try:
        got = _inner(tmp_path, f"""
            import subprocess, time
            def test_hangs():
                subprocess.Popen(["sh", "-c", "sleep {tag}; :"])
                time.sleep(60)
            """, "--timeout=2", "--timeout-method=signal")
        out = _out(got)
        assert "1 failed, 1 error" in out, out
        assert "Timeout" in out and f"sleep {tag}" in out, out
        assert _with_arg(tag) == []
    finally:
        _cleanup(tag)


@HIDDEN
def test_a_dead_owners_leftovers_are_killed_at_session_start(tmp_path, hidden):
    """The sweep has only the marker: a planted interpreter whose marker names a gone
    owner is killed where its marker can be read, and left alone (fail closed) where it
    cannot; a live owner's and another namespace's are always left alone."""
    readable = not hidden and _marker_readable()
    dead_tag, live_tag, foreign_tag = _tag(), _tag(), _tag()
    gone = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(5)"])
    gone_token = _process_leaks.token_of(gone.pid)
    gone.kill()
    gone.wait()
    live_token = _process_leaks.token_of(os.getpid())   # this outer pytest: alive
    # an owner in another pid namespace (a sandbox): not judged from here
    foreign_token = "1:" + gone_token.split(":", 1)[1]
    planted = []
    try:
        for tag, owner in ((dead_tag, gone_token), (live_tag, live_token),
                           (foreign_tag, foreign_token)):
            env = {**os.environ, _process_leaks.ENV: owner}
            planted.append(subprocess.Popen(_python_sleep(tag), env=env))
        got = _inner(tmp_path, """
            def test_nothing():
                pass
            """, sweep=True, hidden=hidden)
        out = _out(got)
        assert got.returncode == 0, out
        if readable:
            assert "an earlier test run that ended without cleanup" in out, out
            assert dead_tag in out, out
            assert planted[0].wait(timeout=5) == -signal.SIGKILL
        else:
            assert dead_tag not in out, out
            assert planted[0].poll() is None, "killed although its marker cannot be read"
        assert live_tag not in out and foreign_tag not in out, out
        assert planted[1].poll() is None, "a live owner's process was killed"
        assert planted[2].poll() is None, "another namespace's process was killed"
    finally:
        for p in planted:
            p.kill()
            p.wait()


def test_an_owner_is_gone_only_when_its_pid_is_free_or_reused(monkeypatch):
    """Fail closed: an owner that cannot be read, or a value this guard did not write,
    counts as alive; only a missing pid or another start makes it gone."""
    me = _process_leaks.token_of(os.getpid())
    ns, pid, start = me.split(":")
    assert _process_leaks.owner_alive(me)
    assert not _process_leaks.owner_alive(f"{ns}:{pid}:{start}0")   # pid reused
    assert _process_leaks.owner_alive("garbage")
    assert _process_leaks.owner_alive(f"{ns}:x:{start}")

    def unreadable(_pid):
        raise psutil.AccessDenied(_pid)

    monkeypatch.setattr(_process_leaks, "_start_of", unreadable)
    assert _process_leaks.owner_alive(me)

    def missing(_pid):
        raise psutil.NoSuchProcess(_pid)

    monkeypatch.setattr(_process_leaks, "_start_of", missing)
    assert not _process_leaks.owner_alive(me)


def test_an_owner_token_reads_the_same_from_another_process():
    """The sweep compares a marker written by one process with what another reads: the
    start must not depend on when or where it is read (a wall-clock-derived start moved
    with a clock step and took a live run for dead)."""
    code = ("import sys; sys.path.insert(0, %r); from tests import _process_leaks; "
            "print(_process_leaks.token_of(%d))" % (str(BACKEND), os.getpid()))
    other = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                           timeout=30, check=True).stdout.strip()
    assert other == _process_leaks.token_of(os.getpid())


def test_an_owner_token_does_not_move_with_the_clock(monkeypatch):
    """A wall-clock step (NTP, a VM resume) moves the boot time psutil derives create_time
    from; the token must not move with it, or a live owner is taken for dead."""
    before = _process_leaks.token_of(os.getpid())
    real = psutil.boot_time()
    for mod in (psutil, getattr(psutil, "_pslinux", None), getattr(psutil, "_psosx", None)):
        if mod is not None and hasattr(mod, "boot_time"):
            monkeypatch.setattr(mod, "boot_time", lambda: real + 1.0)
    assert _process_leaks.token_of(os.getpid()) == before
    assert _process_leaks.owner_alive(before)


@HIDDEN
def test_a_fixture_process_child_orphaned_by_its_teardown_is_caught(tmp_path, hidden):
    """A module fixture's process starts a child during a test; the fixture's teardown
    kills only its own process, so the child is orphaned: it is checked with the fixture."""
    tag = _tag()
    try:
        got = _inner(tmp_path, f"""
            import subprocess, time, pytest

            @pytest.fixture(scope="module")
            def server():
                p = subprocess.Popen(["sh", "-c", "sleep 0.2; sleep {tag} & wait"])
                yield p
                p.kill()
                p.wait()

            def test_one(server):
                time.sleep(0.8)   # the server starts its child meanwhile

            def test_two(server):
                pass
            """, hidden=hidden)
        out = _out(got)
        assert "2 passed, 1 error" in out, out
        assert "ERROR at teardown of test_two" in out and f"sleep {tag}" in out, out
        assert _with_arg(tag) == []
    finally:
        _cleanup(tag)


def test_what_runs_at_session_end_is_killed_and_fails_the_run(tmp_path):
    """Started outside any test (at collection), or by a fixture torn down after the last
    test: killed at session end, and the run fails although every test passed."""
    tag = _tag()
    try:
        got = _inner(tmp_path, f"""
            import subprocess
            subprocess.Popen(["sleep", "{tag}"])

            def test_passes():
                pass
            """)
        out = _out(got)
        assert "1 passed" in out, out
        assert got.returncode == 1, out
        assert "the test session (outside any test) left" in out and f"sleep {tag}" in out, out
        assert _with_arg(tag) == []
    finally:
        _cleanup(tag)


def test_a_fixture_torn_down_after_maxfail_is_still_checked(tmp_path):
    """-x stops the run: the session fixture is torn down then (in the failing test's
    teardown on pytest 8, at session end on others); its process is reported either way."""
    tag = _tag()
    try:
        got = _inner(tmp_path, f"""
            import subprocess, pytest

            @pytest.fixture(scope="session")
            def leaky():
                yield subprocess.Popen(["sleep", "{tag}"])

            def test_fails(leaky):
                assert False

            def test_never_runs(leaky):
                pass
            """, "-x")
        out = _out(got)
        assert "1 failed" in out, out
        assert f"sleep {tag}" in out and "were killed" in out, out
        assert _with_arg(tag) == []
    finally:
        _cleanup(tag)


@HIDDEN
def test_an_xdist_workers_session_end_leftover_fails_the_run(tmp_path, hidden):
    """A worker's stderr and exit status do not reach the run: it hands its leftovers to
    the controller, which reports them and fails."""
    tag = _tag()
    try:
        got = _inner(tmp_path, f"""
            import subprocess
            subprocess.Popen(["sleep", "{tag}"])   # once per worker, at its collection

            def test_a():
                pass

            def test_b():
                pass
            """, "-n", "2", xdist=True, hidden=hidden)
        out = _out(got)
        assert "2 passed" in out, out
        assert got.returncode == 1, out
        assert "the test session (outside any test) left" in out and f"sleep {tag}" in out, out
        assert _with_arg(tag) == []
    finally:
        _cleanup(tag)


def test_the_check_costs_little_per_test():
    """A test that starts no process: no process list is read, so next to nothing."""
    guard = _process_leaks.LeakGuard()
    n = 300
    start = time.perf_counter()
    for _ in range(n):
        guard.pytest_runtest_setup(None)
        assert guard.end_of_test() == ([], [])
    per_test_ms = (time.perf_counter() - start) * 1000 / n
    assert per_test_ms < 0.5, f"{per_test_ms:.3f} ms per test"


def test_a_test_that_starts_nothing_reads_no_process_list(monkeypatch):
    """The pid list is read only once the test starts a process, right before it starts."""
    guard = _process_leaks.LeakGuard()
    monkeypatch.setattr(_process_leaks, "_GUARD", guard)
    calls = []
    real = psutil.pids
    monkeypatch.setattr(psutil, "pids", lambda: calls.append(1) or real())
    guard.pytest_runtest_setup(None)
    assert guard.end_of_test() == ([], []) and calls == []
    for spawn in (lambda: subprocess.run(["true"], check=True),
                  lambda: os.system("true"),
                  lambda: os.waitpid(os.posix_spawn("/bin/sh", ["sh", "-c", "true"],
                                                    dict(os.environ)), 0)):
        calls.clear()
        guard.pytest_runtest_setup(None)
        spawn()
        assert guard._baseline is not None and len(calls) == 1
        assert guard.end_of_test() == ([], [])


def test_the_verdict_table():
    """The whole decision, without a process. Tree fails. A readable marker decides alone
    (this run's: fail, or warn once it is in a session of its own; another value: never).
    An unreadable orphan fails only while it kept pytest's group and nothing this run did
    not start shares that group. A peer's, or an ancestor's own child, is left alone."""
    v = _process_leaks.verdict
    assert v("tree", "other", False, False, False) == "fail"
    assert v("tree", "ours", False, False, False) == "fail"     # in the tree, even if setsid
    assert v("peer", "ours", True, False, True) is None
    assert v("ancestor", "unreadable", True, False, True) is None   # the agent shell's child
    assert v("ancestor", "ours", True, False, True) == "fail"   # adopted by an in-group subreaper
    assert v("orphan", "ours", False, False, True) == "fail"    # left the group, same session
    assert v("orphan", "ours", False, False, False) == "warn"   # detached into its own session
    assert v("orphan", "other", True, False, True) is None      # another run's, in this group
    assert v("orphan", "unreadable", True, False, True) == "fail"   # macOS: kept the group
    assert v("orphan", "unreadable", True, True, True) is None   # the group is shared
    assert v("orphan", "unreadable", False, False, False) is None   # nothing ties it


@HIDDEN
def test_two_runs_in_one_group_leave_each_others_orphans_alone(tmp_path, hidden):
    """Two pytest sessions in one process group (``make -j``, ``pytest a & pytest b`` in a
    shell without job control): B's test orphans a sleep while A's test runs. A neither
    kills it nor fails for it (B is a live process A did not start in A's group, and with a
    readable environment the orphan's marker is B's); B's own guard catches it."""
    tag = _tag()
    go, ready, done = (tmp_path / n for n in ("go", "ready", "done"))
    background = "sleep " + tag + " >/dev/null 2>&1 " + chr(38)
    b_argv, b_kw = _inner_argv(tmp_path / "b", f"""
        import os, subprocess, time, psutil
        def wait_for(path):
            deadline = time.monotonic() + 30
            while not os.path.exists(path) and time.monotonic() < deadline:
                time.sleep(0.02)
        def test_b_leaves_an_orphan():
            wait_for({str(go)!r})
            subprocess.run(["sh", "-c", {background!r}], check=True)
            deadline = time.monotonic() + 10
            while not any("{tag}" in (p.info["cmdline"] or [])
                          for p in psutil.process_iter(["cmdline"])) \\
                    and time.monotonic() < deadline:
                time.sleep(0.02)
            open({str(ready)!r}, "w").close()
            wait_for({str(done)!r})
        """, hidden=hidden)
    run_b = subprocess.Popen(b_argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, **b_kw)
    try:
        got = _inner(tmp_path / "a", f"""
            import os, subprocess, time
            def test_a_runs_meanwhile():
                subprocess.run(["true"], check=True)   # arms A's check before B's orphan
                open({str(go)!r}, "w").close()
                deadline = time.monotonic() + 30
                while not os.path.exists({str(ready)!r}) and time.monotonic() < deadline:
                    time.sleep(0.02)
                assert os.path.exists({str(ready)!r})
            """, hidden=hidden)
        out = _out(got)
        assert got.returncode == 0 and "1 passed" in out and tag not in out, out
        assert len(_with_arg(tag)) == 1, "run A killed run B's orphan"
        done.touch()
        b_out = run_b.communicate(timeout=60)[0]
        assert "ERROR at teardown of test_b_leaves_an_orphan" in b_out and tag in b_out, b_out
        assert _with_arg(tag) == []
    finally:
        done.touch()
        if run_b.poll() is None:
            run_b.kill()
            run_b.wait()
        _cleanup(tag)


@HIDDEN
def test_a_detached_helper_warns_and_does_not_fail(tmp_path, hidden):
    """A helper that moved itself into a session of its own and lost its parent (a git
    wrapper's telemetry uploader): killed and reported as a warning, the test passes. Where
    this interpreter's marker cannot be read nothing ties it to the run: left alone."""
    readable = not hidden and _marker_readable()
    tag = _tag()
    child = " ".join(shlex.quote(a) for a in _python_sleep(tag, "os.setsid(); "))
    background = child + " >/dev/null 2>&1 " + chr(38)   # run it in the background
    try:
        got = _inner(tmp_path, f"""
            import subprocess, time, psutil
            def test_runs_a_detaching_helper():
                subprocess.run(["sh", "-c", {background!r}], check=True)
                deadline = time.monotonic() + 10
                while time.monotonic() < deadline:
                    if any("{tag}" in " ".join(p.info["cmdline"] or [])
                           for p in psutil.process_iter(["cmdline"])):
                        break
                    time.sleep(0.02)
                time.sleep(0.2)   # it has called setsid by now
            """, hidden=hidden)
        out = _out(got)
        assert got.returncode == 0, out
        assert "1 passed" in out and "error" not in out, out
        if readable:
            assert "detached process(es)" in out and tag in out, out
            assert _alive_with(tag) == []
        else:
            assert tag not in out, out
            assert len(_alive_with(tag)) == 1
    finally:
        _cleanup(tag)


def test_xdist_workers_lead_their_own_group_and_the_controller_stays(tmp_path):
    """A worker is its own process group's leader, so the group key never mixes it with a
    sibling; the controller stays in the group it was started in (the terminal's or the
    agent shell's), which Ctrl-C and a group kill still reach."""
    got = _inner(tmp_path, """
        import os, psutil
        def test_a():
            ctrl = os.getppid()
            assert os.getpgid(0) == os.getpid()
            assert os.getpgid(ctrl) == os.getpgid(psutil.Process(ctrl).ppid())

        def test_b():
            assert os.getpgid(0) == os.getpid()
        """, "-n", "2", xdist=True)
    out = _out(got)
    assert got.returncode == 0 and "2 passed" in out, out


def test_a_job_the_shell_left_before_pytest_is_not_the_runs(tmp_path):
    """An orphan in pytest's process group that is older than pytest (a background job of
    the shell that started it) was not started by the run: neither a test nor the session
    end takes it."""
    tag = _tag()
    background = "sleep " + tag + " >/dev/null 2>&1 " + chr(38)
    try:
        subprocess.run(["sh", "-c", background], check=True)
        deadline = time.monotonic() + 10
        while not _with_arg(tag) and time.monotonic() < deadline:
            time.sleep(0.02)
        assert _with_arg(tag), "the job never started"
        got = _inner(tmp_path, """
            import subprocess
            def test_spawns():
                subprocess.run(["true"], check=True)
            """, hidden=True)
        out = _out(got)
        assert got.returncode == 0 and "1 passed" in out and tag not in out, out
        assert len(_with_arg(tag)) == 1, "the shell's job was killed"
    finally:
        _cleanup(tag)


def test_an_orphan_is_caught_when_pytest_runs_behind_a_pipe(tmp_path):
    """``pytest ... | tail`` from a shell without job control (an agent's Bash tool): the
    pipe's reader shares pytest's group under the shell. It was started with pytest, so it
    does not make the group shared, and the orphaned sleep is still caught with no
    environment read (as on macOS)."""
    tag = _tag()
    try:
        argv, kw = _inner_argv(tmp_path, f"""
            import subprocess, time, psutil
            def test_leaves_an_orphan():
                subprocess.run(["sh", "-c", "sleep {tag} >/dev/null 2>&1 " + chr(38)], check=True)
                deadline = time.monotonic() + 10
                while not any("{tag}" in (p.info["cmdline"] or [])
                              for p in psutil.process_iter(["cmdline"])) \\
                        and time.monotonic() < deadline:
                    time.sleep(0.02)
            """, hidden=True)
        got = subprocess.run(["sh", "-c", shlex.join(argv) + " 2>&1 | cat"],
                             capture_output=True, timeout=60, **kw)
        out = _out(got)
        assert "1 passed, 1 error" in out and f"sleep {tag}" in out, out
        assert _with_arg(tag) == []
    finally:
        _cleanup(tag)


def test_another_pytest_is_recognized_by_its_command_line():
    """The group is shared with another pytest whatever its age or setup (no conftest of
    ours, another TMPDIR): its command line says so, readable for any Python, also on
    macOS. A pipeline reader is not one."""
    is_pytest = _process_leaks._is_pytest
    probes = {
        "module": [sys.executable, "-m", "pytest", "-q", "tests"],
        "script": [str(Path(sys.executable).parent / "pytest"), "-q"],
        "reader": ["tail", "-n", "40"],
        "python": [sys.executable, "-c", "pass"],
    }
    seen = {}
    for name, argv in probes.items():
        class Fake:
            def cmdline(self, argv=argv):
                return argv
        seen[name] = is_pytest(Fake())
    assert seen == {"module": True, "script": True, "reader": False, "python": False}
