"""A wall-clock cap for a command that ends the whole command, children included.

    "$SWARM_BACKEND_BIN" py -m scripts.capped <seconds> -- <command> [args ...]

The command runs in a process group of its own (core/process_group). When it is still running
after <seconds>, the whole group gets SIGTERM, a few seconds, then SIGKILL, and this exits 124.
When the command ends by itself but left processes in its group (a test's grandchild, a server
it forgot to stop), they are ended too and named on stderr. A SIGINT, SIGTERM or SIGHUP sent to
this process is passed to the whole group. A program that cannot be started exits 127 (126 when
it is not executable) with the reason, never 0.

Why not an alarm in the command's own process (``perl -e 'alarm N; exec @ARGV'``): code inside
the command can cancel it (any SIGALRM handler, pytest-timeout's signal method: a 5 s cap then
let a test run 41 s), and when it fires it kills that one process, leaving its children running
(a shell's exec loop, orphaned, spun for hours after its test had timed out). This watchdog is a
separate process that waits for the command and ends its group, whatever the command does.

The command keeps this process's stdin, stdout and stderr: redirect them as for the command
itself. It is not in the terminal's foreground group, so a command that reads from the terminal
should not be run through this. Exit code: the command's own, 128 + the signal number when a
signal ended it, 124 at the cap.
"""
from __future__ import annotations

import os
import signal
import subprocess
import sys

from core.process_group import NEW_GROUP, group_alive, kill_group, wait

#: exit code at the cap (the one GNU timeout uses)
TIMED_OUT = 124
#: seconds between SIGTERM and SIGKILL of the group
GRACE_S = 3.0

USAGE = "usage: python -m scripts.capped <seconds> -- <command> [args ...]"


def _parse(argv: list[str]) -> tuple[float, list[str]]:
    if not argv:
        raise ValueError(USAGE)
    try:
        seconds = float(argv[0])
    except ValueError:
        raise ValueError(f"capped: {argv[0]!r} is not a number of seconds\n{USAGE}") from None
    if not seconds > 0:
        raise ValueError(f"capped: the cap must be more than 0 seconds\n{USAGE}")
    rest = argv[1:]
    if rest and rest[0] == "--":
        rest = rest[1:]
    if not rest:
        raise ValueError(f"capped: no command given\n{USAGE}")
    return seconds, rest


def _code(rc: int) -> int:
    return 128 - rc if rc < 0 else rc


def main(argv: "list[str] | None" = None) -> int:
    try:
        seconds, cmd = _parse(list(sys.argv[1:] if argv is None else argv))
    except ValueError as e:
        print(e, file=sys.stderr)
        return 2
    try:
        proc = subprocess.Popen(cmd, **NEW_GROUP)
    except FileNotFoundError as e:
        print(f"capped: cannot run {cmd[0]!r}: {e.strerror or e}", file=sys.stderr)
        return 127
    except PermissionError as e:
        print(f"capped: cannot run {cmd[0]!r}: {e.strerror or e}", file=sys.stderr)
        return 126

    def _pass_on(signum, _frame):
        kill_group(proc, grace=GRACE_S)
        sys.exit(128 + signum)

    for name in ("SIGINT", "SIGTERM", "SIGHUP"):
        if hasattr(signal, name):
            signal.signal(getattr(signal, name), _pass_on)
    try:
        rc = wait(proc, seconds)
    except subprocess.TimeoutExpired:
        print(f"capped: {cmd[0]} was still running after {seconds:g} s: ended it and every "
              "process it started", file=sys.stderr)
        kill_group(proc, grace=GRACE_S)
        return TIMED_OUT
    if group_alive(proc.pid):
        print(f"capped: {cmd[0]} ended but left processes running in its group: ended them",
              file=sys.stderr)
        kill_group(proc, grace=1.0)
    return _code(rc)


if __name__ == "__main__":
    sys.exit(main())
