"""When a Linux machine runs out of memory, the command that filled it goes, not the machine.

A command a session runs (a type check, a build, a test run) can grow by gigabytes in seconds.
On a machine without swap the kernel's own answer can come too late to save it: with nothing
left but the pages of running programs, it drops and reads those back again and again, every
process stands still, and the out-of-memory killer sees just enough progress to wait. An
Elastic Workers run went from 325 MB to 14.8 GB between two looks a minute apart and its whole
machine, supervisor included, wrote nothing more until the platform ended it 35 minutes later.
And when the kernel does kill, it takes the largest process, whichever that is.

Two parts, both for any Linux machine a backend runs on:

- **the mark**: ``ENV_LINE`` is in the env file every agent Bash command runs first
  (core/exec_shims), and exports ``MARK_ENV``; every program the command starts inherits it.
  That variable alone says "an agent's command". The line also raises the shell's
  ``oom_score_adj`` by ``OOM_RAISE``, so that the kernel, should it have to kill, prefers a
  command to the backend, the agent CLI and the person's own programs. That is a help to the
  kernel only, never how the guard knows a command: raising it needs no privilege, but the
  value a machine starts its processes with is not ours. In an Elastic Workers microVM every
  process starts at 1000, the most there is: nothing can be raised, lowering is refused, and
  the kernel cannot tell a command from the backend there. Only the guard can.
- **the guard**: a thread of the backend (``start``) reads ``/proc/meminfo`` up to ten times a
  second, the more often the less is left, and below ``low_kb`` of available memory (and of
  swap, when there is any) ends the largest marked process of this user, as the kernel would
  have, before everything stands still, and looks again only once that process is gone and its
  memory with it. Only a marked process of at least ``MIN_VICTIM_KB``: when no command is
  large, ending one would not help. The guard never looks at how much a session or a command
  uses, nor at any process's environment, while the machine has memory left.

``end_largest`` is also what the lifecycle loop's memory pressure relief (the machine over 90%
used, no idle session left) tries before it kills a working session (core/lifecycle_manager
``_check_memory_pressure``).

A backend that is marked itself was started by an agent's command (``./dev.sh``, a replay): it
is part of that command and ends nothing; the backend outside it guards the machine.

The session is told in its next Bash result (``create_notice_hook``): which process, how large,
and that running the same again ends the same. The owner is read from the process's own
environment (``SWARM_APP_SESSION_ID``, else its caller key: a session that adopted a prewarmed
CLI has only that), so a check that runs detached is told too. Every end is
one ``command_memory.ended`` log line, which ``swarm_out diagnose`` reads as an ``oom_kill``.
Whether a backend guards its machine is one line at its start: ``command_memory.started``
with the machine's memory and the line it acts below, or ``command_memory.not_started`` with
the reason.

Not covered: the agent CLI growing by itself (not marked: ending it ends the session), a
process without the mark in the environment it was started with (``/proc/<pid>/environ``
shows no other): one whose command cleared it (``env -i``, a test runner that drops
``SWARM_*`` for its children) or wrote over it, and the command's shell itself, whose
programs have it; a command that takes the last of the memory faster than a tenth of a second, macOS and Windows
(their own swap and pressure handling), and two backends of one user side by side: each may
end a command of the other's, whose session then sees only the exit code 137, as a
``swarm_out exec`` command does (it has no session).

Public: ``MARK_ENV``, ``ENV_LINE``, ``start``, ``stop``, ``end_largest``, ``create_notice_hook``.
"""
from __future__ import annotations

import logging
import os
import select
import signal
import sys
import threading
import time
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

logger = logging.getLogger(__name__)

#: in the environment of every program an agent's command starts: how the guard knows one
MARK_ENV = "SWARM_AGENT_COMMAND"
#: added to the ``oom_score_adj`` of an agent's commands (the most there is is 1000): as if each
#: used half the machine's memory more than it does, so the kernel takes a command before a
#: backend or a CLI that uses less than half of it
OOM_RAISE = 500
#: sh, in the env file each agent Bash command runs first. Raised once: a command of a CLI that
#: a command started is marked already. At 1000 it writes 1000 again, which is never refused;
#: nothing where there is no such file
ENV_LINE = (
    f'if [ -z "${{{MARK_ENV}-}}" ] && [ -w /proc/self/oom_score_adj ]; then '
    "{ read -r _swarm_adj < /proc/self/oom_score_adj && "
    f"echo $((_swarm_adj < {1000 - OOM_RAISE} ? _swarm_adj + {OOM_RAISE} : 1000)) > /proc/self/oom_score_adj; "
    "} 2>/dev/null || :; unset _swarm_adj; fi\n"
    f"export {MARK_ENV}=1\n")
#: the guard acts below this share of the machine's memory, at most LOW_MAX_KB
LOW_SHARE = 0.05
LOW_MAX_KB = 1536 * 1024
#: swap still this free: the machine is not out of memory
SWAP_LOW_SHARE = 0.10
MIN_VICTIM_KB = 256 * 1024
GB_KB = 1024 * 1024
#: the wait between two reads: how long the fastest growth (KB/s) needs to reach the line
FILL_KB_S = 6 * 1024 * 1024
WAIT_MIN_S, WAIT_MAX_S = 0.1, 1.0
#: how long an ended process may take to be gone, its memory given back, before another one is
#: looked for
GONE_WAIT_S = 5.0

_PROC = Path("/proc")
_PAGE_KB = (os.sysconf("SC_PAGE_SIZE") // 1024) if hasattr(os, "sysconf") else 4


@dataclass(frozen=True)
class Ended:
    """One command process ended for memory."""
    pid: int
    name: str
    rss_kb: int
    available_kb: int
    total_kb: int
    session: Optional[str]


#: ended processes their session was not told of yet (the newest; a session that never runs
#: another command is never told)
_untold: deque[Ended] = deque(maxlen=50)
_lock = threading.Lock()                            # _untold and _guard
_ending = threading.Lock()                          # one process is ended at a time
_last: Optional[Ended] = None
_failures: set[str] = set()                         # kinds of failure logged already
_guard: Optional[tuple[threading.Thread, threading.Event]] = None


# ── reading /proc ──────────────────────────────────────────────────────────────

def _meminfo() -> dict[str, int]:
    out = {}
    for line in (_PROC / "meminfo").read_text().splitlines():
        key, _, rest = line.partition(":")
        out[key] = int(rest.split()[0])
    return out


def low_kb(total_kb: int) -> int:
    return min(int(total_kb * LOW_SHARE), LOW_MAX_KB)


def _short(m: dict[str, int]) -> bool:
    """The machine is about to run out: little memory available, and little swap if it has any."""
    if m["MemAvailable"] >= low_kb(m["MemTotal"]):
        return False
    swap = m.get("SwapTotal", 0)
    return swap == 0 or m.get("SwapFree", 0) < swap * SWAP_LOW_SHARE


def _wait_s(m: dict[str, int]) -> float:
    room = m["MemAvailable"] - low_kb(m["MemTotal"])
    return min(WAIT_MAX_S, max(WAIT_MIN_S, room / FILL_KB_S))


def _environ(pid: Any) -> dict[bytes, bytes]:
    """What *pid* was started with; {} when it is gone or not this user's to read."""
    try:
        env = (_PROC / str(pid) / "environ").read_bytes()
    except OSError:
        return {}
    return dict(v.split(b"=", 1) for v in env.split(b"\0") if b"=" in v)


def _marked(env: dict[bytes, bytes]) -> bool:
    return bool(env.get(MARK_ENV.encode()))


def _rss_kb(pid: int) -> int:
    """The memory of *pid* when it is a process of this user, else 0."""
    d = _PROC / str(pid)
    try:
        if d.stat().st_uid != os.getuid():
            return 0
        return int((d / "statm").read_text().split()[1]) * _PAGE_KB
    except (OSError, ValueError, IndexError):
        return 0                                    # gone meanwhile, or not this user's to read


def _largest_command(at_least_kb: int) -> Optional[int]:
    """The largest marked process of *at_least_kb* or more. Largest first, so that few
    environments are read."""
    sizes = ((_rss_kb(int(p)), int(p)) for p in os.listdir(_PROC) if p.isdigit())
    large = sorted((s for s in sizes if s[0] >= at_least_kb), reverse=True)
    return next((pid for _, pid in large if _marked(_environ(pid))), None)


def _session_of(env: dict[bytes, bytes]) -> Optional[str]:
    session = env.get(b"SWARM_APP_SESSION_ID", b"").decode(errors="replace")
    if session:
        return session
    from core import caller_identity
    caller = caller_identity.resolve(env.get(caller_identity.ENV.encode()))
    return caller.id if caller is not None and caller.kind == "agent" else None


# ── ending a command ───────────────────────────────────────────────────────────

def _log_once(what: str, exc: BaseException) -> None:
    """A failure of the guard, once per kind: it looks up to ten times a second."""
    kind = f"{what}:{type(exc).__name__}"
    if kind not in _failures:
        _failures.add(kind)
        logger.warning("command_memory: %s (%s); not logged again", what, type(exc).__name__)


def end_largest(at_least_kb: int = 0, when: Any = None) -> Optional[Ended]:
    """End (SIGKILL) the largest process an agent's command started, when it uses *at_least_kb*
    or more (never one under MIN_VICTIM_KB), and wait until it is gone (GONE_WAIT_S at most);
    what was ended, or None (none that large, *when* does not hold for the memory read then, or
    not Linux). One at a time: a call that waited for another's gets that one's. Blocking."""
    global _last
    if not sys.platform.startswith("linux") or not hasattr(os, "pidfd_open"):
        return None
    before = _last
    with _ending:
        if _last is not before:
            return _last
        try:
            ended = _end_largest(max(at_least_kb, MIN_VICTIM_KB), when)
        except (OSError, ValueError, KeyError) as exc:
            _log_once("no command could be ended", exc)
            return None
        _last = ended or _last
        return ended


def _end_largest(at_least_kb: int, when: Any) -> Optional[Ended]:
    m = _meminfo()
    if (when is not None and not when(m)) or _marked(_environ("self")):
        return None
    pid = _largest_command(at_least_kb)
    if pid is None:
        return None
    try:
        fd = os.pidfd_open(pid)                     # from here on the number cannot become another process
    except ProcessLookupError:
        return None
    try:
        rss, env = _rss_kb(pid), _environ(pid)
        if rss < at_least_kb or not _marked(env):                       # it ended meanwhile, or the number is another's
            return None
        name = " ".join((_PROC / str(pid) / "comm").read_text().split()) or "?"
        ended = Ended(pid, name, rss, m["MemAvailable"], m["MemTotal"], _session_of(env))
        with _lock:
            _untold.append(ended)                   # before the kill: the command's own result can tell it
        try:
            signal.pidfd_send_signal(fd, signal.SIGKILL)
        except OSError:
            with _lock:
                _untold.remove(ended)
            raise
        logger.warning("command_memory.ended pid=%d name=%s rss=%dMB available=%dMB total=%dMB session=%s",
                       pid, name, rss // 1024, ended.available_kb // 1024, ended.total_kb // 1024, ended.session or "-")
        # readable once the whole process is gone. Its memory file reads 0 long before that,
        # with nothing given back yet: a look then would end a second command for one shortage
        gone = select.poll()
        gone.register(fd, select.POLLIN)
        gone.poll(GONE_WAIT_S * 1000)
        return ended
    finally:
        os.close(fd)


def _watch(stopped: threading.Event) -> None:
    wait = WAIT_MAX_S
    while not stopped.wait(wait):
        try:
            m = _meminfo()
            wait = _wait_s(m)
            if _short(m):
                end_largest(when=_short)
        except Exception as exc:  # noqa: BLE001 — the guard outlives one read that failed
            _log_once("a look at the machine's memory failed", exc)
            wait = WAIT_MAX_S


def _not_started(why: str, level: int = logging.WARNING) -> bool:
    logger.log(level, "command_memory.not_started: %s; no command is ended when this machine runs out of memory", why)
    return False


def start() -> bool:
    """Start the guard (one per process); False where there is nothing to guard with. Either
    way one log line says so."""
    global _guard
    if not sys.platform.startswith("linux"):
        return _not_started("not Linux", logging.INFO)
    if not hasattr(os, "pidfd_open"):
        return _not_started("this Python or kernel has no pidfd_open")
    if _marked(_environ("self")):
        return _not_started("an agent's command started this backend, and only a backend outside it can guard the machine",
                            logging.INFO)
    try:
        os.close(os.pidfd_open(os.getpid()))        # a sandbox may refuse the call
    except OSError as exc:
        return _not_started(f"pidfd_open is refused ({type(exc).__name__}: {exc})")
    try:
        m = _meminfo()
        _short(m)
    except (OSError, ValueError, LookupError) as exc:
        return _not_started(f"the machine's memory cannot be read ({type(exc).__name__}: {exc})")
    with _lock:
        if _guard is None or not _guard[0].is_alive():
            stopped = threading.Event()
            thread = threading.Thread(target=_watch, args=(stopped,), name="swarm-command-memory", daemon=True)
            _guard = (thread, stopped)
            thread.start()
            logger.info("command_memory.started: total=%dMB, the largest command is ended below %dMB available",
                        m["MemTotal"] // 1024, low_kb(m["MemTotal"]) // 1024)
    return True


def stop() -> None:
    global _guard
    with _lock:
        if _guard is not None:
            _guard[1].set()
            _guard = None


# ── telling the session ────────────────────────────────────────────────────────

def _take(session: Any) -> list[Ended]:
    with _lock:
        mine = [e for e in _untold if session and e.session == session]
        for e in mine:
            _untold.remove(e)
    return mine


def notice(ended: list[Ended]) -> str:
    what = ", ".join(f"`{e.name}` (pid {e.pid}, {e.rss_kb / GB_KB:.1f} GB)" for e in ended)
    last = ended[-1]
    if sum(e.rss_kb for e in ended) * 4 >= last.total_kb - last.available_kb:
        way_on = ("The same command again ends the same way: run it with less (fewer parallel workers, a smaller "
                  "scope, a heap limit), or find what makes it grow.")
    else:
        way_on = "Other programs hold most of this machine's memory: see which (`ps aux --sort=-rss | head`) before you run it again."
    return (f"[Memory] This machine was running out of memory ({last.available_kb / GB_KB:.1f} of "
            f"{last.total_kb / GB_KB:.0f} GB left), so SwarmAI ended the largest process a command of this session "
            f"had started: {what}. An exit code 137 or \"Killed\" is this, not a fault in the code it ran. {way_on}")


def create_notice_hook(ctx: dict, event: str = "PostToolUse") -> Any:
    """The hook on *event* (PostToolUse, and PostToolUseFailure: how a command that exits
    non-zero arrives) that tells the session, once, which of its processes were ended.
    Inject-only; memory reads only; ``{}`` on any error."""
    async def tell(input_data: Any, tool_use_id: Any, context: Any) -> dict:
        try:
            ended = _take(ctx.get("sdk_session_id")) if _untold else []
            return {"hookSpecificOutput": {"hookEventName": event, "additionalContext": notice(ended)}} if ended else {}
        except Exception:  # noqa: BLE001 — inject-only: an error means no notice
            logger.debug("command_memory notice failed open", exc_info=True)
            return {}
    return tell
