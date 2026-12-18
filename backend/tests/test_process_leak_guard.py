"""tests/_process_leaks.py: a test that leaves a process running is cleaned up and reported.

Each case runs an inner pytest session on a generated test file whose conftest installs the
guard exactly as tests/conftest.py does, then checks the inner outcome and, by a unique
``sleep`` argument, whether the processes it started still run. Every case kills what it
planted in a ``finally``, so a guard that fails leaves nothing behind for this test's own
guard to report.
"""
from __future__ import annotations

import os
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


def _inner(tmp_path: Path, body: str, *args: str, timeout: float = 60,
           xdist: bool = False, sweep: bool = False) -> subprocess.CompletedProcess:
    (tmp_path / "conftest.py").write_text(
        INNER_CONFTEST.format(backend=str(BACKEND), sweep=sweep))
    (tmp_path / "pytest.ini").write_text("[pytest]\n")
    (tmp_path / "test_inner.py").write_text(textwrap.dedent(body))
    return subprocess.run(
        [sys.executable, "-m", "pytest", "-p", "no:cacheprovider",
         *([] if xdist else ["-p", "no:xdist"]), "-q", "-rA", "--rootdir", str(tmp_path), "-c", str(tmp_path / "pytest.ini"),
         *args, str(tmp_path / "test_inner.py")],
        cwd=tmp_path, capture_output=True, text=True, timeout=timeout)


def _out(got: subprocess.CompletedProcess) -> str:
    return got.stdout + got.stderr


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


def test_an_xdist_workers_leak_is_caught_by_that_worker(tmp_path):
    """Each worker marks its own descendants: a worker's leftover is its test's error, and
    the other worker's clean test stays green."""
    tag = _tag()
    try:
        got = _inner(tmp_path, f"""
            import subprocess
            def test_leaks():
                subprocess.run(["sh", "-c", "sleep {tag} >/dev/null 2>&1 &"], check=True)

            def test_clean():
                subprocess.run(["true"], check=True)
            """, "-n", "2", xdist=True)
        out = _out(got)
        assert "2 passed, 1 error" in out, out
        assert f"sleep {tag}" in out, out
        assert _with_arg(tag) == []
    finally:
        _cleanup(tag)


def test_an_orphaned_grandchild_is_found_by_its_marker(tmp_path):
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
            """)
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


def test_a_process_this_run_did_not_start_is_not_signalled(tmp_path):
    """A process that appears during the inner test but was started by another process
    tree (here a spawner started by this outer test, like a sibling xdist worker's child):
    neither its chain nor its marker is the inner run's, so it keeps running."""
    tag = _tag()
    fifo = tmp_path / "spawn"
    os.mkfifo(fifo)
    spawner = subprocess.Popen(
        [sys.executable, "-c",
         "import subprocess, sys\n"
         f"line = open({str(fifo)!r}).readline()\n"
         f"subprocess.Popen(['sleep', {tag!r}], start_new_session=True)\n"])
    try:
        got = _inner(tmp_path, f"""
            import time, psutil
            def test_asks_a_stranger_to_start_one():
                with open({str(fifo)!r}, "w") as f:
                    f.write("go\\n")
                deadline = time.monotonic() + 10
                while time.monotonic() < deadline:
                    if any("{tag}" in (p.info["cmdline"] or [])
                           for p in psutil.process_iter(["cmdline"])):
                        return
                    time.sleep(0.02)
                raise AssertionError("the stranger's process never started")
            """)
        out = _out(got)
        assert got.returncode == 0, out
        assert "1 passed" in out and "killed" not in out, out
        assert len(_with_arg(tag)) == 1, "a process the inner run did not start was killed"
    finally:
        spawner.kill()
        spawner.wait()
        _cleanup(tag)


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


def test_a_dead_owners_leftovers_are_killed_at_session_start(tmp_path):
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
            planted.append(subprocess.Popen(["sleep", tag], env=env))
        got = _inner(tmp_path, """
            def test_nothing():
                pass
            """, sweep=True)
        out = _out(got)
        assert got.returncode == 0, out
        assert "an earlier test run that ended without cleanup" in out, out
        assert f"sleep {dead_tag}" in out, out
        assert f"sleep {live_tag}" not in out and f"sleep {foreign_tag}" not in out, out
        assert planted[0].wait(timeout=5) == -signal.SIGKILL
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


def test_a_fixture_process_child_orphaned_by_its_teardown_is_caught(tmp_path):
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
            """)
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


def test_an_xdist_workers_session_end_leftover_fails_the_run(tmp_path):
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
            """, "-n", "2", xdist=True)
        out = _out(got)
        assert "2 passed" in out, out
        assert got.returncode == 1, out
        assert "the test session (outside any test) left" in out and f"sleep {tag}" in out, out
        assert _with_arg(tag) == []
    finally:
        _cleanup(tag)


def test_the_check_costs_little_per_test():
    """The per-test work when the test started nothing: one pid list before, one after."""
    guard = _process_leaks.LeakGuard()
    n = 300
    start = time.perf_counter()
    for _ in range(n):
        guard.pytest_runtest_setup(None)
        assert guard.end_of_test() == []
    per_test_ms = (time.perf_counter() - start) * 1000 / n
    assert per_test_ms < 2.0, f"{per_test_ms:.3f} ms per test"
