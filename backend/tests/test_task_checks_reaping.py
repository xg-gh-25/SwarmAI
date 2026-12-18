"""task_checks reaps what it adopts while a check runs, not only when the check ends.

Run as a command on Linux, task_checks is a child subreaper: a process a check started
whose parent ended is reparented to it. A killed one then stays a zombie until
task_checks collects it, and ``kill(pid, 0)`` succeeds on a zombie, so a check whose
own test asks whether a process ended (a process-group or cap test) saw it still
running under task_checks and passed everywhere else. The check below asks exactly
that from inside a check, in a process of its own that adopts as the command does.
"""
from __future__ import annotations

import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(not sys.platform.startswith("linux"),
                                reason="child subreapers are Linux only")

BACKEND = Path(__file__).resolve().parents[1]

# a background child of a subshell that ends (so the child is adopted), killed, then
# watched for up to 3 s: exit 0 once it is gone, 1 while it still answers kill -0
CHECK = textwrap.dedent("""\
    (sleep 60 & echo $! > child.pid)
    child=$(cat child.pid)
    kill "$child"
    for _ in $(seq 30); do kill -0 "$child" 2>/dev/null || exit 0; sleep 0.1; done
    exit 1
""")

DRIVER = textwrap.dedent("""\
    import os, sys
    from pathlib import Path
    from scripts import task_checks
    task_checks._adopt_orphans()
    sys.exit(task_checks._run_one(sys.argv[1], Path(sys.argv[2]), dict(os.environ),
                                  Path(sys.argv[2]) / "check.log"))
""")


def test_an_adopted_process_that_was_killed_is_gone_for_the_check(tmp_path):
    got = subprocess.run([sys.executable, "-c", DRIVER, CHECK, str(tmp_path)], cwd=BACKEND,
                         capture_output=True, text=True, timeout=60)
    assert got.returncode == 0, (got.stdout, got.stderr, (tmp_path / "check.log").read_text())


def test_the_check_keeps_its_own_exit_code(tmp_path):
    got = subprocess.run([sys.executable, "-c", DRIVER, "sleep 1; exit 7", str(tmp_path)],
                         cwd=BACKEND, capture_output=True, text=True, timeout=60)
    assert got.returncode == 7, (got.stdout, got.stderr)


KEEP_DRIVER = textwrap.dedent("""\
    import subprocess, sys, time
    from pathlib import Path
    from scripts import task_checks
    task_checks._adopting = True          # as after _adopt_orphans, in a process of its own
    child = subprocess.Popen(["sh", "-c", "exit 7"])
    deadline = time.monotonic() + 5
    while Path(f"/proc/{child.pid}/stat").read_text().rsplit(")", 1)[1].split()[0] != "Z":
        if time.monotonic() > deadline:
            sys.exit(90)                  # never a zombie: the case is not exercised
        time.sleep(0.02)
    task_checks._reap_adopted(child.pid)
    sys.exit(child.wait(timeout=5))
""")


def test_the_check_itself_is_left_to_its_own_wait():
    """The loop collects every other ended child; the check's own exit stays for
    ``Popen.wait`` (collected there first it would read as 0)."""
    got = subprocess.run([sys.executable, "-c", KEEP_DRIVER], cwd=BACKEND,
                         capture_output=True, text=True, timeout=60)
    assert got.returncode == 7, (got.stdout, got.stderr)
