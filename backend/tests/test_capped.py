"""scripts/capped: the wall-clock cap ends the whole command, whatever the command does.

Questions answered (each runs the real script in a subprocess, POSIX only):
- the command's own exit code comes back, and a program that cannot start is 127, never 0;
- at the cap the command and a process it started are both ended, and the exit is 124;
- a command that ignores SIGALRM (what defeated an in-process alarm) is still capped;
- processes a command leaves running in its group when it ends are ended and named;
- an ended child it leaves unreaped (a zombie, as under a runner that does not reap) is not;
- a SIGTERM sent to the cap reaches the command's whole group.
"""
from __future__ import annotations

import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(os.name == "nt", reason="process groups: POSIX")

BACKEND = Path(__file__).resolve().parents[1]


def _capped(*args: str, timeout: float = 30) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-m", "scripts.capped", *args], cwd=BACKEND,
                          capture_output=True, text=True, timeout=timeout)


def _alive(pid: int) -> bool:
    """Whether *pid* still runs. An ended process its parent has not reaped yet (a
    zombie) does not: under a child subreaper that does not reap (a task runner, a
    container's init), an ended child stays a zombie, which ``kill(pid, 0)`` still finds."""
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    try:
        stat = Path(f"/proc/{pid}/stat").read_text()
    except OSError:                       # no /proc (macOS): kill(pid, 0) is the answer
        return True
    return stat.rsplit(")", 1)[-1].split()[0] != "Z"


def _gone_soon(pid: int, seconds: float = 5.0) -> bool:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if not _alive(pid):
            return True
        time.sleep(0.05)
    return False


def _pid_from(path: Path, seconds: float = 5.0) -> int:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if path.exists() and path.read_text().strip():
            return int(path.read_text().strip())
        time.sleep(0.05)
    raise AssertionError(f"no pid written to {path}")


def test_the_commands_exit_code_comes_back():
    got = _capped("10", "--", "sh", "-c", "exit 7")
    assert got.returncode == 7, got.stderr
    assert _capped("10", "sh", "-c", "true").returncode == 0        # `--` is optional


def test_a_program_that_cannot_start_is_not_a_pass():
    got = _capped("10", "--", "/nonexistent/program-for-capped")
    assert got.returncode == 127 and "cannot run" in got.stderr


def test_at_the_cap_the_command_and_its_children_end(tmp_path):
    pidfile = tmp_path / "child.pid"
    start = time.monotonic()
    got = _capped("1", "--", "sh", "-c", f"sleep 60 & echo $! > {pidfile}; sleep 60")
    assert got.returncode == 124 and "still running after 1 s" in got.stderr
    assert time.monotonic() - start < 10
    assert _gone_soon(_pid_from(pidfile)), "the command's child outlived the cap"


def test_a_command_that_ignores_sigalrm_is_still_capped():
    code = "import signal, time; signal.signal(signal.SIGALRM, signal.SIG_IGN); time.sleep(60)"
    start = time.monotonic()
    got = _capped("1", "--", sys.executable, "-c", code)
    assert got.returncode == 124 and time.monotonic() - start < 10


def test_what_a_finished_command_left_in_its_group_is_ended(tmp_path):
    pidfile = tmp_path / "left.pid"
    got = _capped("10", "--", "sh", "-c", f"sleep 60 & echo $! > {pidfile}")
    assert got.returncode == 0
    assert "left processes running in its group" in got.stderr
    assert _gone_soon(_pid_from(pidfile))


_UNDER_SUBREAPER = r"""
import ctypes, subprocess, sys
libc = ctypes.CDLL(None, use_errno=True)
if libc.prctl(36, 1, 0, 0, 0) != 0:        # PR_SET_CHILD_SUBREAPER: orphans come to us
    sys.exit(99)
got = subprocess.run([sys.executable, "-m", "scripts.capped", *sys.argv[1:]],
                     capture_output=True, text=True, timeout=30)
sys.stderr.write(got.stderr)                 # the orphan stays a zombie until we exit
sys.exit(got.returncode)
"""


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="child subreaper: Linux")
def test_a_finished_command_that_left_only_a_zombie_names_no_leftovers():
    # the command forks a child that exits, and exits without waiting for it: the ended
    # child, reparented to a subreaper that does not reap (as on a Hive runner), stays a
    # zombie in the command's group. Nothing runs there, so nothing is "left running".
    command = ("import os\n"
               "pid = os.fork()\n"
               "if pid == 0:\n"
               "    os._exit(0)\n"
               "os.waitid(os.P_PID, pid, os.WEXITED | os.WNOWAIT)\n"
               "os._exit(5)\n")
    got = subprocess.run([sys.executable, "-c", _UNDER_SUBREAPER, "10", "--", sys.executable,
                          "-c", command], cwd=BACKEND, capture_output=True, text=True,
                         timeout=60)
    assert got.returncode == 5, got.stderr
    assert "left processes running" not in got.stderr


def test_a_signal_to_the_cap_reaches_the_whole_group(tmp_path):
    pidfile = tmp_path / "child.pid"
    cap = subprocess.Popen([sys.executable, "-m", "scripts.capped", "60", "--", "sh", "-c",
                            f"sleep 60 & echo $! > {pidfile}; sleep 60"], cwd=BACKEND,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    child = _pid_from(pidfile)
    cap.send_signal(signal.SIGTERM)
    assert cap.wait(timeout=15) == 128 + signal.SIGTERM
    assert _gone_soon(child)


def test_a_bad_cap_is_refused():
    for args in (("x", "--", "true"), ("0", "--", "true"), ("10",)):
        assert _capped(*args).returncode == 2, args
