"""task_check_calls — the detached calls of a work order's checks directory.

A Hive task agent's Bash call has a time limit (the agent also caps each call under
it), and a check run inside that call ends with it: a test suite longer than the limit
could never be recorded. ``scripts/task_checks run --detach`` (and ``setup --detach``)
runs the same code in a worker that is not part of the agent's call, so the check runs
to its end and writes its record the way a foreground run does; the agent follows the
call with ``task_checks wait`` and can end it with ``task_checks stop``. This module is
what such a call leaves in ``Hive/work/<work_id>/checks/calls/`` and the few operations
on it that are shared by task_checks and the order's release (core/hive_workspace
``_remove``, which ends every live call of the order before removing its directories:
a check that hangs is bounded by its task's life, never by a new timeout).

Per call ``<call>``:

- ``<call>.json``: what the call runs (``args``) and when it was made, written by the
  caller before the worker starts.
- ``<call>.lock``: an flock the caller takes before the worker starts and hands to the
  worker as an open descriptor; the worker holds it until it exits (the kernel releases
  it then, also on SIGKILL). Held means the call runs; there is no gap between the
  caller's start and the worker's.
- ``<call>.pid``: the worker's pid, written by the worker once it runs. A hint only:
  the directory is the agent's to write, so ``stop`` finds the worker as the process
  that has the lock file open (``_holders``, on Linux; elsewhere the hint, checked
  against the process's command line), never by trusting this file.
- ``<call>.out``: the worker's output (what a foreground call prints).
- ``<call>.exit``: ``{"exit", "ended_at"}``, written by the worker as it ends. A free lock
  without it means the worker ended without saying how (killed, or it never started):
  its checks then read as started and not ended in the record, as a cut-off foreground
  check does.

POSIX only (fcntl); task_checks runs on a Hive.
"""
from __future__ import annotations

import json
import os
import re
import signal
import time
from pathlib import Path
from typing import Any, Optional

CALLS_DIR = "calls"
#: a call id: when it was made (ns since the epoch, so ids sort by age) and a random part
CALL_RE = re.compile(r"c[0-9]{15,24}-[0-9a-f]{6}")
#: how long ``stop`` waits for a signalled worker to end its check and exit before it
#: kills the worker itself: the end of a check takes milliseconds (task_checks
#: ``_end_group``); this is a hang guard on that, not a limit on any check
STOP_WAIT_S = 20


def calls_dir(cdir: Path) -> Path:
    return Path(cdir) / CALLS_DIR


def new_call_id() -> str:
    return f"c{time.time_ns()}-{os.urandom(3).hex()}"


def path(cdir: Path, call: str, suffix: str) -> Path:
    if not CALL_RE.fullmatch(call or ""):
        raise ValueError(f"not a call id: {call!r}")
    return calls_dir(cdir) / f"{call}{suffix}"


def write_whole(f: Path, data: Any) -> None:
    """Write JSON to *f* through a temporary file, so a reader never sees half of it."""
    tmp = f.with_name(f".{f.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, f)


def read(f: Path) -> Optional[dict[str, Any]]:
    try:
        got = json.loads(Path(f).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return got if isinstance(got, dict) else None


def held(lock: Path) -> bool:
    """True while some process holds the flock of *lock* (a missing file: False)."""
    import fcntl
    try:
        fd = os.open(str(lock), os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    except OSError:
        return False
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return True
        fcntl.flock(fd, fcntl.LOCK_UN)
        return False
    finally:
        os.close(fd)


def calls(cdir: Path) -> list[str]:
    """The order's call ids, oldest first."""
    d = calls_dir(cdir)
    try:
        names = [p.name[:-len(".json")] for p in d.iterdir() if p.name.endswith(".json")]
    except OSError:
        return []
    found = [n for n in names if CALL_RE.fullmatch(n)]
    return sorted(found, key=lambda n: int(n[1:].split("-", 1)[0]))


def running(cdir: Path, call: str) -> bool:
    return held(path(cdir, call, ".lock"))


def _table() -> dict[int, tuple[int, str]]:
    """{pid: (parent pid, command line)} of every process that has not ended: /proc,
    else ``ps``."""
    out: dict[int, tuple[int, str]] = {}
    proc = Path("/proc")
    if (proc / "self" / "stat").exists():
        for d in proc.iterdir():
            if not d.name.isdigit():
                continue
            try:
                stat = (d / "stat").read_text(encoding="utf-8", errors="replace")
                cmd = (d / "cmdline").read_bytes().replace(b"\0", b" ").decode("utf-8", "replace")
            except OSError:
                continue
            rest = stat[stat.rfind(")") + 2:].split()
            if len(rest) >= 2 and rest[1].isdigit() and rest[0] != "Z":
                out[int(d.name)] = (int(rest[1]), cmd)
        return out
    import subprocess
    try:
        got = subprocess.run(["ps", "-A", "-o", "pid=,ppid=,stat=,command="], capture_output=True,  # lifetime: a short system query; starts no children
                             text=True, timeout=PS_WAIT_S).stdout
    except (OSError, subprocess.SubprocessError):
        return out
    for line in got.splitlines():
        parts = line.split(None, 3)
        if len(parts) >= 3 and parts[0].isdigit() and parts[1].isdigit() and not parts[2].startswith("Z"):
            out[int(parts[0])] = (int(parts[1]), parts[3] if len(parts) > 3 else "")
    return out


#: a hang guard on the process listing where it needs ps (it answers in milliseconds)
PS_WAIT_S = 5


def _is_worker(pid: int, call: str, table: Optional[dict[int, tuple[int, str]]] = None) -> bool:
    """Whether *pid* is a task_checks process of *call*: never this process or its
    parent, and its command line runs scripts.task_checks and names the call."""
    if pid <= 1 or pid in (os.getpid(), os.getppid()):
        return False
    row = (table if table is not None else _table()).get(pid)
    return bool(row) and "scripts.task_checks" in row[1] and call in row[1].split()


def _fds_readable() -> bool:
    """Whether each process's open files can be read (/proc/<pid>/fd: Linux)."""
    return Path("/proc/self/fd").is_dir()


def _order_of(cdir: Path) -> Optional[str]:
    """The work id of the order whose checks directory is *cdir*
    (``Hive/work/<work_id>/checks``, core/hive_workspace ``checks_dir``)."""
    name = Path(cdir).parent.name
    return name if re.fullmatch(r"so_[0-9a-f]{12}", name) else None


def _holders(cdir: Path, call: str, table: dict[int, tuple[int, str]],
             work_id: Optional[str]) -> list[int]:
    """The task_checks processes of *call* of the order *work_id* that have its lock file
    open: on Linux read from each process's open files (the kernel's word, not a file
    the agent can write); elsewhere the pid the worker wrote. Either way a process
    counts only when its command line runs this call of this order (``_order_call``):
    neither a pid file nor a link to another order's lock reaches another order."""
    lock = path(cdir, call, ".lock")
    try:
        st = os.stat(lock, follow_symlinks=False)
    except OSError:
        return []
    key = (st.st_dev, st.st_ino)
    found: list[int] = []
    if _fds_readable():
        for pid in table:
            try:
                fds = list((Path("/proc") / str(pid) / "fd").iterdir())
            except OSError:
                continue
            for fd in fds:
                try:
                    f = os.stat(fd)
                except OSError:
                    continue
                if (f.st_dev, f.st_ino) == key:
                    found.append(pid)
                    break
    else:
        got = read(path(cdir, call, ".pid"))
        p = got.get("pid") if got else None
        if isinstance(p, int) and not isinstance(p, bool):
            found.append(p)
    return [p for p in found if work_id and p in table
            and _order_call(table[p][1].split()) == (work_id, call) and _is_worker(p, call, table)]


def _order_call(words: list[str]) -> "tuple[str, str] | None":
    """``(work id, call)`` of a task_checks command line that runs a call of an order
    (``... -m scripts.task_checks run|setup <work_id> ... --as-call <call> ...``), else
    None. The work id is the word in the order's place, never any word of the line."""
    if "scripts.task_checks" not in words or "--as-call" not in words:
        return None
    i = words.index("scripts.task_checks")
    j = words.index("--as-call") + 1
    if i + 2 >= len(words) or words[i + 1] not in ("run", "setup") or j >= len(words) \
            or not CALL_RE.fullmatch(words[j]):
        return None
    return words[i + 2], words[j]


def _by_call(call: str, work_id: Optional[str], table: dict[int, tuple[int, str]]) -> list[int]:
    """The task_checks processes started for *call* of the order *work_id* (the process
    table's word, whatever is left of the call's files). Another order's processes are
    never among them. No work id: none."""
    if not work_id:
        return []
    return [pid for pid, (_ppid, cmd) in table.items()
            if _order_call(cmd.split()) == (work_id, call) and _is_worker(pid, call, table)]


def _calls_running(work_id: str, table: dict[int, tuple[int, str]]) -> list[str]:
    """The calls of *work_id* a task_checks worker runs now, from the process table."""
    out = []
    for pid, (_ppid, cmd) in table.items():
        got = _order_call(cmd.split())
        if got and got[0] == work_id and pid not in (os.getpid(), os.getppid()):
            out.append(got[1])
    return sorted(set(out))


def _below(pids: list[int], table: dict[int, tuple[int, str]]) -> list[int]:
    """Every process below *pids* (not *pids* themselves), parents first (the worker is
    a child subreaper, so what its check left behind is still below it)."""
    kids: dict[int, list[int]] = {}
    for pid, (ppid, _cmd) in table.items():
        kids.setdefault(ppid, []).append(pid)
    out: list[int] = []
    todo = [k for p in pids for k in kids.get(p, [])]
    while todo:
        p = todo.pop(0)
        if p in out or p in pids:
            continue
        out.append(p)
        todo += kids.get(p, [])
    return out


def _states() -> dict[int, tuple[int, str]]:
    """{pid: (parent pid, state letter)} of every process, ended ones included: /proc,
    else ``ps``. Only the process status is read, so one read of the table is quick."""
    out: dict[int, tuple[int, str]] = {}
    proc = Path("/proc")
    if (proc / "self" / "stat").exists():
        for d in proc.iterdir():
            if not d.name.isdigit():
                continue
            try:
                stat = (d / "stat").read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            rest = stat[stat.rfind(")") + 2:].split()
            if len(rest) >= 2 and rest[1].isdigit():
                out[int(d.name)] = (int(rest[1]), rest[0][:1])
        return out
    import subprocess
    try:
        got = subprocess.run(["ps", "-A", "-o", "pid=,ppid=,stat="], capture_output=True,  # lifetime: a short system query; starts no children
                             text=True, timeout=PS_WAIT_S).stdout
    except (OSError, subprocess.SubprocessError):
        return out
    for line in got.splitlines():
        parts = line.split()
        if len(parts) >= 3 and parts[0].isdigit() and parts[1].isdigit():
            out[int(parts[0])] = (int(parts[1]), parts[2][:1])
    return out


def _kill_tree(workers: list[int]) -> bool:
    """SIGKILL everything below *workers*, then the workers. The workers are stopped
    first (SIGSTOP), never killed first: each is the child subreaper of its check, so
    while it exists a process whose parent was just killed is reparented to it and found
    by the next round. Each round reads the process table once, ended processes
    included (a child can still be listed under a parent that is ending), and the
    rounds end after two in a row find nothing left. True when nothing below them was
    left; otherwise they are left stopped, with their tree, and False.

    The bound is for checks that hang or leave processes behind, not for code written
    to escape: a process that keeps forking itself away can outrun any reading of the
    table, as it can from any Bash call of the agent's (core/security_hooks
    ``background_command_guard`` cannot see a fork inside a script either)."""
    me = (os.getpid(), os.getppid())

    def signal_all(pids, sig) -> None:
        for pid in pids:
            if pid not in me:
                try:
                    os.kill(pid, sig)
                except ProcessLookupError:
                    pass
    signal_all(workers, signal.SIGSTOP)
    empty = 0
    for _ in range(END_ROUNDS):
        st = _states()
        left = [p for p in _below([w for w in workers if w in st], st) if st[p][1] not in ("Z", "X")]
        if not left:
            empty += 1
            if empty == 2:
                break
        else:
            empty = 0
            signal_all(left, signal.SIGKILL)            # parents first: none forks after
        time.sleep(0.02)
    else:
        return False
    signal_all(workers, signal.SIGKILL)
    for _ in range(END_ROUNDS):             # gone, and its lock with it, before we say so
        st = _states()
        if not [w for w in workers if w in st and st[w][1] not in ("Z", "X")]:
            return True
        time.sleep(0.02)
    return False                            # a worker that would not die (uninterruptible)


def stop(cdir: Path, call: str, wait_s: Optional[float] = None,
         work_id: Optional[str] = None) -> str:
    """End a running call of the order whose checks directory is *cdir* (and whose id is
    *work_id*, by default the one *cdir* belongs to). Its workers are found by the kernel's and the process table's word
    (``_holders``: the processes holding its lock file open; ``_by_call``: the
    task_checks processes started for this call of this order), never by the files of
    the agent-writable directory alone, and found again on every pass: a worker that
    starts after the first look (the short-lived process between the caller and the
    worker has the lock open too) is still ended. SIGTERM first (a worker ends its
    check with everything the check started and exits); one still there after
    *wait_s* (default ``STOP_WAIT_S``) is stopped and its tree killed (``_kill_tree``).
    The call is ended only when none of its workers is left and its lock is free.
    Returns ``not_running``, ``stopped``, ``killed``, ``alive`` (something of it could
    not be ended) or ``unknown_pid`` (its lock is held, but by no task_checks process
    of the call)."""
    lock = path(cdir, call, ".lock")
    deadline = time.monotonic() + (STOP_WAIT_S if wait_s is None else wait_s)
    work_id = work_id or _order_of(cdir)

    def find() -> list[int]:
        table = _table()
        return sorted(set(_holders(cdir, call, table, work_id)) | set(_by_call(call, work_id, table)))

    def term(pids) -> None:
        for pid in pids:
            try:
                os.kill(pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
    workers = find()
    while not workers:
        if not held(lock):
            return "not_running"
        if time.monotonic() >= deadline:
            return "unknown_pid"
        time.sleep(0.05)                    # a worker that has just started
        workers = find()
    signalled = set(workers)
    term(workers)
    while time.monotonic() < deadline:
        now = find()
        if not now and not held(lock):
            return "stopped"
        term([p for p in now if p not in signalled])    # one that started since
        signalled.update(now)
        time.sleep(0.05)
    workers = sorted(set(find()) | {p for p in signalled if p in _table()})
    if not workers:
        return "stopped" if not held(lock) else "unknown_pid"
    if not _kill_tree(workers):
        return "alive"
    return "killed" if not held(lock) and not find() else "alive"


#: rounds of SIGKILL over a worker's tree (a child forked before its parent died is
#: found in the next round); each round is milliseconds
END_ROUNDS = 50
#: what ``stop`` returns for a call it could not end: the order's release keeps the
#: order then (core/hive_workspace ``ERR_CHECKS``), to try again
NOT_ENDED = ("alive", "unknown_pid")


def end_all(cdir: Path, work_id: Optional[str] = None) -> dict[str, str]:
    """``stop`` every running call of the order: the ones its files name, and with
    *work_id* every one a task_checks worker of that order runs (the process table's
    word: a call whose files were removed is still found). ``{call: what happened}``.
    Never raises: a call it could not end is named as ``NOT_ENDED`` (the caller
    decides)."""
    out: dict[str, str] = {}
    try:
        import fcntl  # noqa: F401 — no flock: no detached calls were made here
    except ImportError:
        return out
    found = [c for c in calls(cdir) if _quiet_running(cdir, c)]
    if work_id:
        found += _calls_running(work_id, _table())
    for call in dict.fromkeys(found):
        try:
            got = stop(cdir, call, work_id=work_id)
        except (OSError, ValueError):
            got = "unknown_pid"
        if got != "not_running":
            out[call] = got
    return out


def _quiet_running(cdir: Path, call: str) -> bool:
    try:
        return running(cdir, call)
    except (OSError, ValueError):
        return True                         # cannot tell: ``stop`` decides
