"""Core dumps never pass unnoticed.

A test whose child process dies of a core-dumping signal fails (tests/_child_signals.py,
wired in tests/conftest.py): a reader child that ended itself with os.abort() left a
core file in backend/ on every Linux BVT run while the suite stayed green. And git
ignores core files, without hiding backend/core/ (the backend package).

No test here crashes a real process: each real core-signal death leaves a core file or
a systemd-coredump entry, which is the noise this guards against. A signal's wait status
goes through the real reaping point instead; real children are used only for endings
that dump no core.
"""
from __future__ import annotations

import asyncio
import io
import os
import signal
import subprocess
import sys
from pathlib import Path

import pytest

from tests import _child_signals as cs

pytestmark = pytest.mark.skipif(os.name != "posix", reason="POSIX signal deaths")

REPO = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize("sig_name", ["SIGABRT", "SIGSEGV", "SIGQUIT"])
def test_a_popen_child_killed_by_a_core_signal_fails_the_test(sig_name):
    sig = getattr(signal, sig_name)
    p = subprocess.Popen([sys.executable, "-c", "pass"])
    p.wait()
    start = cs.mark()
    # the wait status of a child killed by `sig`, through Popen's real reaping point
    subprocess.Popen._handle_exitstatus(p, sig)
    assert p.returncode == -sig
    with pytest.raises(pytest.fail.Exception, match=rf"{sig_name}: \[.*'-c', 'pass'\]"):
        cs.fail_on_deaths_since(start)
    assert cs.deaths[start:] == []          # taken: this test's own guard stays quiet


def test_the_guard_is_wired_into_every_test(request):
    assert "_no_child_died_of_a_core_signal" in request.fixturenames
    assert cs.installed(subprocess.Popen._handle_exitstatus)
    from asyncio import base_subprocess
    assert cs.installed(base_subprocess.BaseSubprocessTransport._process_exited)


def _conftest(request):
    """backend/tests/conftest.py as pytest loaded it."""
    return next(p for p in request.config.pluginmanager.get_plugins()
                if str(getattr(p, "__file__", "")).endswith(os.path.join("tests", "conftest.py")))


def test_the_conftest_fixture_fails_a_test_whose_child_died(request):
    # conftest's autouse fixture itself, driven by hand around a recorded death
    guard = _conftest(request)._no_child_died_of_a_core_signal.__wrapped__()
    next(guard)
    p = subprocess.Popen([sys.executable, "-c", "pass"])
    p.wait()
    subprocess.Popen._handle_exitstatus(p, signal.SIGABRT)
    with pytest.raises(pytest.fail.Exception, match=r"SIGABRT: \[.*'-c', 'pass'\]"):
        next(guard)


def test_an_asyncio_child_killed_by_a_core_signal_is_noted(monkeypatch):
    passed = []
    wrapped = cs._wrap_process_exited(lambda self, rc: passed.append(rc))
    transport = type("T", (), {"_proc": type("P", (), {"args": ["reader", "--x"]})()})()
    start = cs.mark()
    wrapped(transport, -signal.SIGSEGV)
    assert passed == [-signal.SIGSEGV]      # the transport still gets its returncode
    with pytest.raises(pytest.fail.Exception, match=r"SIGSEGV: \['reader', '--x'\]"):
        cs.fail_on_deaths_since(start)

    # and the installed hook is the one a real asyncio child's exit goes through
    seen = []
    real_note = cs.note
    monkeypatch.setattr(cs, "note", lambda argv, sig: (seen.append(sig), real_note(argv, sig)))

    async def run():
        proc = await asyncio.create_subprocess_exec(
            sys.executable, "-c", "import os, signal; os.kill(os.getpid(), signal.SIGKILL)")
        return await proc.wait()

    start = cs.mark()
    assert asyncio.run(run()) == -signal.SIGKILL
    assert seen == [signal.SIGKILL]
    assert cs.deaths[start:] == []          # SIGKILL dumps no core: not a death


def test_children_that_exit_or_are_killed_without_a_core_signal_pass(monkeypatch):
    seen = []
    real_note = cs.note
    monkeypatch.setattr(cs, "note", lambda argv, sig: (seen.append(sig), real_note(argv, sig)))
    start = cs.mark()
    py = sys.executable
    assert subprocess.run([py, "-c", "import sys; sys.exit(3)"]).returncode == 3
    assert subprocess.run(
        [py, "-c", "import os, signal; os.kill(os.getpid(), signal.SIGKILL)"]).returncode == -signal.SIGKILL
    p = subprocess.Popen([py, "-c", "import time; time.sleep(30)"])
    p.terminate()
    assert p.wait() == -signal.SIGTERM
    with pytest.raises(subprocess.TimeoutExpired):          # killed by SIGKILL at the timeout
        subprocess.run([py, "-c", "import time; time.sleep(30)"], timeout=0.5)
    # catches SIGQUIT and exits by itself, as scripts/task_checks.py does
    quits = ("import os, signal, sys; signal.signal(signal.SIGQUIT, lambda *a: sys.exit(131));"
             " os.kill(os.getpid(), signal.SIGQUIT); signal.pause()")
    assert subprocess.run([py, "-c", quits]).returncode == 131
    assert sorted(seen) == sorted([signal.SIGKILL, signal.SIGTERM, signal.SIGKILL])  # the hook saw them
    assert cs.deaths[start:] == []


def test_a_death_outside_any_test_fails_the_session(request, capsys):
    session = type("S", (), {"exitstatus": 0})()
    out = io.StringIO()
    found = [{"signal": "SIGSEGV", "argv": ["server"], "test": None}]
    assert cs.report_unclaimed(session, found, stream=out) is True
    assert session.exitstatus == 1
    assert "SIGSEGV: ['server']" in out.getvalue()
    clean = type("S", (), {"exitstatus": 0})()
    assert cs.report_unclaimed(clean, [], stream=out) is False
    assert clean.exitstatus == 0

    # conftest's pytest_sessionfinish reports what is left in the deaths list
    conftest = _conftest(request)
    start = cs.mark()
    cs.deaths.extend(found)                 # by hand: monkeypatch is undone after the guard
    try:
        session = type("S", (), {"exitstatus": 0})()
        conftest.pytest_sessionfinish(session, 0)
    finally:
        del cs.deaths[start:]
    assert session.exitstatus == 1
    assert "SIGSEGV: ['server']" in capsys.readouterr().err


def test_an_xdist_worker_hands_its_unclaimed_deaths_to_the_controller(request, capsys):
    found = [{"signal": "SIGBUS", "argv": ["fixture-server"], "test": None}]
    output = {}
    worker = type("S", (), {"exitstatus": 0, "config": type("C", (), {"workeroutput": output})()})()
    assert cs.report_unclaimed(worker, found) is True
    assert output[cs.WORKER_KEY] == found
    assert worker.exitstatus == 0           # xdist ignores it; the controller decides

    conftest = _conftest(request)
    start = cs.mark()
    try:
        conftest.pytest_testnodedown(type("N", (), {"workeroutput": output})(), None)
        controller = type("S", (), {"exitstatus": 0})()
        conftest.pytest_sessionfinish(controller, 0)
    finally:
        del cs.deaths[start:]
    assert controller.exitstatus == 1
    assert "SIGBUS: ['fixture-server']" in capsys.readouterr().err


def test_a_recorded_argv_is_text(tmp_path):
    p = subprocess.Popen([sys.executable, "-c", "pass", tmp_path, b"raw"])
    p.wait()
    start = cs.mark()
    subprocess.Popen._handle_exitstatus(p, signal.SIGILL)
    found = cs.deaths[start:]
    del cs.deaths[start:]
    assert found[0]["argv"] == [sys.executable, "-c", "pass", str(tmp_path), "raw"]


def _ignored(paths: list[str], verbose: bool = False) -> list[str]:
    """git's ignore rules alone (--no-index: tracked or not, existing or not)."""
    out = subprocess.run(["git", "-C", str(REPO), "check-ignore", "--no-index", "--stdin"]
                         + (["-v"] if verbose else []),
                         input="\n".join(paths) + "\n", capture_output=True, text=True, timeout=60)
    assert out.returncode in (0, 1), out.stderr       # 1: none ignored
    return out.stdout.splitlines()


def test_core_files_are_ignored_by_git():
    paths = ["core", "backend/core.12345", "desktop/core.1", "backend/core/core"]
    assert sorted(_ignored(paths)) == sorted(paths)


def test_no_tracked_file_or_core_package_is_ignored():
    visible = ["backend/core", "backend/core/new_module.py", "backend/core/sub/x.py",
               "backend/core.py", "backend/tests/test_core.py", "backend/core_x/a.py"]
    assert _ignored(visible) == []
    tracked = subprocess.run(["git", "-C", str(REPO), "ls-files"], capture_output=True,
                             text=True, timeout=60, check=True).stdout.split("\n")
    # "<source>:<line>:<pattern>\t<path>"; files other rules ignore are not this test's
    by_core = [line for line in _ignored([t for t in tracked if t], verbose=True)
               if line.split("\t")[0].split(":", 2)[-1] in ("core", "core.[0-9]*")]
    assert by_core == []
