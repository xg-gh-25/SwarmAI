"""PID 1 of a Hive container: start one command, reap every process that ends under it, pass
signals on to the command and exit with its code.

A container's PID 1 is the parent every orphan is given: a process whose parent exits is
reparented to it, and when it ends it stays a zombie until PID 1 waits for it. The Hive's own
processes never do that for processes they did not start (uvicorn in the SSH-machine image,
the supervisor in the Elastic Workers image), so a Hive's container collected thousands of
zombies a day (the agent CLI's shells, git, sleep) and, at the kernel's pid limit, could no
longer start a process. The images run their command under this file instead:

    python3.12 /opt/swarmai/hive/init.py -- <command> [args...]

Why it is shaped this way:

* **Standard library only, in the release package.** Amazon Linux 2023 has no tini or similar
  package, an image build may not reach GitHub, and AgentCore cannot be asked for
  ``docker run --init``; both images install the package at /opt/swarmai.
* **Nothing else starts anything here.** Reaping with ``waitpid(-1)`` takes the exit status of
  every child, so it can only live in a process whose only own child is the command; inside the
  backend or the supervisor it would take the exit codes of their own subprocesses.
* **No handler races.** The forwarded signals and SIGCHLD are blocked before the command starts
  and taken with ``sigwait``: a signal that comes before the command exists waits for it, and a
  SIGCHLD that comes while others are reaped is not lost (each one reaps until nothing is left).
* **The command starts clean** (``posix_spawnp``): no signal blocked, the default action for
  the forwarded signals, SIGCHLD and the two Python ignores (SIGPIPE, SIGXFSZ), as if it had
  been PID 1's command itself. A command that cannot be started is reported here, before
  anything runs: 127 (not found), 126 (cannot be run); no command at all is 2.
* **Its exit code is the command's**, 128 + S when the command was killed by signal S (tini's
  convention), so docker and AgentCore see the backend's or the supervisor's own outcome.
  Processes still running when the command ends are not waited for: PID 1 exiting ends the
  container's pid namespace, as with tini.
* **As PID 1, only a signal from outside the container is passed on**: one sent with kill()
  or tgkill() from an ancestor pid namespace (docker stop, the platform: the kernel gives its
  sender as pid 0, ``si_pid``, with ``si_code`` SI_USER or SI_TKILL) or by the kernel itself (a
  terminal's, SI_KERNEL). A process inside cannot send another one these codes with a pid of
  its choosing (the kernel refuses). One a process inside sends to PID 1 (``kill 1``, a
  ``pkill -f`` whose pattern matches this command line) is dropped with a line on stderr, as
  the kernel drops it for a namespace's init without a handler, and so is a queued one
  (``sigqueue``/``rt_sigqueueinfo``), whose sender writes its own ``si_pid``: a task in the
  container cannot end the Hive through PID 1.
* **Not PID 1** (a platform with its own init above it, or a test): on Linux it makes itself a
  child subreaper, so the orphans of its command still come to it; when that fails it says so
  and goes on. Every signal it gets is passed on, as tini does.
"""
from __future__ import annotations

import os
import signal
import sys

#: signals passed on to the command (SIGKILL and SIGSTOP cannot be caught)
FORWARDED = (signal.SIGTERM, signal.SIGINT, signal.SIGHUP, signal.SIGQUIT,
             signal.SIGUSR1, signal.SIGUSR2, signal.SIGWINCH)
#: what this process blocks and takes with sigwait
WAITED = (signal.SIGCHLD, *FORWARDED)
#: set to their default action in the command: the waited ones, and the two Python ignores
DEFAULTED = (*WAITED, signal.SIGPIPE, signal.SIGXFSZ)
PR_SET_CHILD_SUBREAPER = 36
#: ``si_code`` of a signal sent with kill(), by the kernel, and with tgkill()
#: (<asm-generic/siginfo.h>)
SI_USER = 0
SI_KERNEL = 0x80
SI_TKILL = -6
USAGE = "usage: init.py [--] <command> [args...]"


def _say(text: str) -> None:
    try:
        sys.stderr.write(f"init: {text}\n")
        sys.stderr.flush()
    except (OSError, ValueError):
        pass


def _subreaper() -> None:
    """Orphans of the command come to this process although it is not PID 1 (Linux only)."""
    if os.getpid() == 1 or not sys.platform.startswith("linux"):
        return
    try:
        import ctypes
        libc = ctypes.CDLL(None, use_errno=True)
        if libc.prctl(PR_SET_CHILD_SUBREAPER, 1, 0, 0, 0) != 0:
            raise OSError(ctypes.get_errno(), "prctl(PR_SET_CHILD_SUBREAPER)")
    except (OSError, AttributeError) as e:
        _say(f"not a child subreaper ({e}); orphans go to this pid namespace's init")


def _is_init() -> bool:
    return os.getpid() == 1


def passed_on(sender: int, code: int, init: bool) -> bool:
    """Whether a signal from *sender* (its ``si_pid``), sent as *code* (its ``si_code``), goes
    on to the command: always when this process is not PID 1; as PID 1 only a kill() or
    tgkill() from outside the pid namespace (pid 0, SI_USER / SI_TKILL) or the kernel's own
    (SI_KERNEL)."""
    return not init or (sender == 0 and code in (SI_USER, SI_KERNEL, SI_TKILL))


def exit_code(status: int) -> int:
    """A wait status as an exit code: the code, or 128 + the signal that ended it."""
    code = os.waitstatus_to_exitcode(status)
    return 128 - code if code < 0 else code


def reap(command: int) -> int | None:
    """Wait for every child that has ended; the command's exit code once it is among them."""
    got = None
    while True:
        try:
            pid, status = os.waitpid(-1, os.WNOHANG)
        except ChildProcessError:
            return got
        if pid == 0:
            return got
        if pid == command:
            got = exit_code(status)


def run(argv: list[str]) -> int:
    if argv[:1] == ["--"]:
        argv = argv[1:]
    if not argv:
        _say(USAGE)
        return 2
    # a SIGCHLD ignored by whoever started this would reap the children itself and never
    # reach sigwait: its default action keeps them for waitpid
    signal.signal(signal.SIGCHLD, signal.SIG_DFL)
    signal.pthread_sigmask(signal.SIG_BLOCK, WAITED)
    _subreaper()
    try:
        command = os.posix_spawnp(argv[0], argv, os.environ,
                                  setsigmask=(), setsigdef=DEFAULTED)
    except FileNotFoundError:
        _say(f"{argv[0]}: not found")
        return 127
    except OSError as e:
        _say(f"{argv[0]}: cannot be run ({e.strerror or e})")
        return 126
    init = _is_init()
    while True:
        info = signal.sigwaitinfo(WAITED)
        sig = info.si_signo
        if sig == signal.SIGCHLD:
            code = reap(command)
            if code is not None:
                return code
            continue
        if not passed_on(info.si_pid, info.si_code, init):
            _say(f"{signal.Signals(sig).name} from pid {info.si_pid} (code {info.si_code}) in this "
                 "container not passed on")
            continue
        try:
            os.kill(command, sig)
        except ProcessLookupError:      # it ended; its SIGCHLD is next
            pass


if __name__ == "__main__":
    sys.exit(run(sys.argv[1:]))
