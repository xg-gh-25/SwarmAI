"""One command on this Hive for its Host (``swarm_out exec``), without a session or a model.

``start`` answers at once; a task of the daemon then

1. makes a worktree of the Host's commit: a work order of core/hive_workspace marked ``exec``
   (the shared mirror, the Host's bundle, the hive-work root, the release: all as a task's),
   detached and never returned;
2. gives it what a task's commands have on this Hive (``_environment``): the order's own
   TMPDIR and cargo target, the exec-time ``git`` / ``rm`` shims and, when a task workspace of
   the same repository is here and its setup succeeded, the PATH entries and variables that
   setup collected and the dependency directories the repository declares (``.swarmai/
   pipeline.toml`` ``[worktree] link``), linked from it. The daemon's credentials are taken out;
3. asks the command policy a task's shell is under (``security_hooks.unattended_refusal``);
4. runs the argv in a process group of its own. No shell reads the argv: the only shell text
   is ``_LAUNCH``, a constant that reads the environment file and ``exec``s its arguments.
   Output goes straight into the log file, so nothing between the command and the log can
   lose a byte, and the command does not depend on any connection;
5. when it ends, or at its cap, a stop, or a log over ``exec_wire.MAX_LOG_BYTES``, ends the
   whole group, copies the files asked for out of the worktree and removes the worktree.

What the Host reads afterwards (state, log, files) is in ``<data>/hive/exec/<id>/``, outside
the workspace, until the Host deletes it (``forget``) or a day after the end.

What this does not promise: the command runs as the Hive's own OS user, like a task's shell
there (core/hive_workspace module doc), so a command the policy lets run can do what a
script of a task can. A process that leaves its group on purpose outlives the command.

- ``start(body)`` / ``view(id)`` / ``output(id, ...)`` / ``stop(id)`` / ``open_file(id, n)``
  / ``forget(id)``; ``recover()`` at the daemon's start: what its death left is ended.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import shlex
import shutil
import stat
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

from core import exec_wire as wire
from core import process_group

logger = logging.getLogger(__name__)

#: commands at once: a bound on what one Host can have running here (placement holds the
#: machine's capacity; a machine named with --hive may go past that)
MAX_RUNNING = 16
#: an ended exec the Host never came back for
KEEP_S = 24 * 3600
#: ``--``: an argv is never read as options of the shell's own ``exec``
_LAUNCH = '[ -z "${CLAUDE_ENV_FILE:-}" ] || . "$CLAUDE_ENV_FILE"; unset CLAUDE_ENV_FILE; exec -- "$@"'
#: names of variables that hold a credential of the daemon: not a command's
_CREDENTIAL_RE = re.compile(r"TOKEN|SECRET|PASS(?:WORD|WD|_HASH|PHRASE)|CREDENTIAL|API_?KEY|ACCESS_KEY|CALLER_KEY"
                            r"|PRIVATE_KEY|^HIVE_|^SWARMAI_AC_|^SWARM_APP_SESSION_ID$", re.I)
_TICK_S = 0.05


class ExecRefused(wire.ExecError):
    """``status``: the HTTP answer; the message is safe to return."""

    def __init__(self, message: str, status: int = 422):
        super().__init__(message)
        self.status = status


@dataclass
class _Exec:
    id: str
    argv: list[str]
    cwd: str
    seconds: int
    fetch: list[str]
    repo: dict[str, Any]
    state: str = "preparing"              # preparing | running | ended
    outcome: Optional[str] = None
    exit_code: Optional[int] = None
    reason: Optional[str] = None          # why exec itself could not run or finish it
    note: Optional[str] = None            # what the command runs without
    ran_s: Optional[float] = None
    files: list[dict[str, Any]] = field(default_factory=list)
    ended_at: Optional[float] = None
    stop: asyncio.Event = field(default_factory=asyncio.Event)

    def row(self) -> dict[str, Any]:
        return {"id": self.id, "state": self.state, "outcome": self.outcome, "exit_code": self.exit_code,
                "reason": self.reason, "note": self.note, "seconds": self.ran_s, "files": self.files,
                "ended_at": self.ended_at}


_LIVE: dict[str, _Exec] = {}
_TASKS: set[asyncio.Task] = set()


def _root() -> Path:
    from core.hive_workspace import _state
    return _state() / "exec"


def _dir(exec_id: str) -> Path:
    if not wire.EXEC_ID_RE.fullmatch(exec_id or ""):
        raise ExecRefused("not an exec id")
    return _root() / exec_id


def _save(e: _Exec) -> None:
    f = _dir(e.id) / "state.json"
    tmp = f.with_name(".state.tmp")
    tmp.write_text(json.dumps({**e.row(), "url": e.repo["url"], "sha": e.repo["sha"]}), encoding="utf-8")
    os.replace(tmp, f)


def _stored(exec_id: str) -> Optional[dict[str, Any]]:
    try:
        d = json.loads((_dir(exec_id) / "state.json").read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else None
    except (OSError, ValueError):
        return None


def _workspace() -> Path:
    from core.project_registry import get_swarmws
    return Path(get_swarmws())


async def start(exec_id: Any, repo: Any, argv: Any, cwd: Any, seconds: Any, fetch: Any) -> dict[str, Any]:
    """Accept the command and answer; ``view`` says what became of it."""
    from core import hive_workspace as hw
    if not isinstance(exec_id, str) or not wire.EXEC_ID_RE.fullmatch(exec_id):
        raise ExecRefused("not an exec id")
    try:
        argv, cwd = wire.check_argv(argv), wire.check_cwd(cwd)
        seconds, fetch = wire.check_seconds(seconds), wire.check_fetch(fetch)
        if not isinstance(repo, dict):
            raise wire.ExecError("no repository was named")
        item = {**{k: repo.get(k) for k in ("name", "url", "ref", "sha")}, "access": "read"}
        if not item["sha"]:
            raise wire.ExecError("no commit was named")
        hw._parse(wire.work_id(exec_id), [item])
    except (wire.ExecError, hw.WorkError) as exc:
        raise ExecRefused(str(exc)) from None
    if len(_LIVE) >= MAX_RUNNING:
        raise ExecRefused(f"{MAX_RUNNING} commands run here already", 429)
    if exec_id in _LIVE:
        raise ExecRefused("this exec was started already", 409)
    e = _Exec(exec_id, argv, cwd, seconds, fetch, item)
    _LIVE[exec_id] = e                    # before anything is awaited: counted, never started twice
    try:
        await asyncio.to_thread(_make_dir, e)
    except FileExistsError:
        _LIVE.pop(exec_id, None)
        raise ExecRefused("this exec was started already", 409) from None
    except BaseException:
        _LIVE.pop(exec_id, None)
        raise
    task = asyncio.create_task(_run(e), name=f"hive-exec-{exec_id}")
    _TASKS.add(task)
    task.add_done_callback(_TASKS.discard)
    return e.row()


def _make_dir(e: _Exec) -> None:
    _prune()
    d = _dir(e.id)
    d.parent.mkdir(parents=True, exist_ok=True)
    d.mkdir(mode=0o700)
    _save(e)


def _prune() -> None:
    """Remove the ended execs the Host never deleted."""
    try:
        names = [n for n in os.listdir(_root()) if wire.EXEC_ID_RE.fullmatch(n) and n not in _LIVE]
    except OSError:
        return
    for n in names:
        at = (_stored(n) or {}).get("ended_at")
        try:
            at = at if isinstance(at, (int, float)) else (_root() / n).stat().st_mtime
        except OSError:
            continue
        if time.time() - at > KEEP_S:
            shutil.rmtree(_root() / n, ignore_errors=True)


async def _run(e: _Exec) -> None:
    ws = _workspace()
    outcome, reason = wire.FAILED, "the command could not be run here"
    try:
        outcome, reason = await _run_in(ws, e)
    except asyncio.CancelledError:
        outcome, reason = wire.INTERRUPTED, "the Hive's SwarmAI stopped while the command ran"
        raise
    except Exception:
        logger.exception("hive_exec: %s failed", e.id)
    finally:
        # shielded: a daemon that stops still writes how it ended
        await asyncio.shield(asyncio.to_thread(_finish, ws, e, outcome, reason))


def _finish(ws: Path, e: _Exec, outcome: str, reason: Optional[str]) -> None:
    try:
        _release(ws, e.id, e.repo["url"], e.repo["sha"])
    finally:
        e.outcome, e.reason, e.ended_at, e.state = outcome, reason, time.time(), "ended"
        try:
            _save(e)
        finally:
            _LIVE.pop(e.id, None)
    logger.info("hive_exec: %s ended (%s, exit %s, %s s)", e.id, outcome, e.exit_code, e.ran_s)


def _release(ws: Path, exec_id: str, url: str, sha: str) -> None:
    from core import hive_workspace as hw
    try:
        hw.release(ws, wire.work_id(exec_id), lambda _s: False)
        hw.forget_incoming(url, sha)
    except Exception as exc:  # noqa: BLE001 -- the retention sweep removes it later
        logger.warning("hive_exec: the worktree of %s was not removed (%s)", exec_id, type(exc).__name__)


async def _run_in(ws: Path, e: _Exec) -> tuple[str, Optional[str]]:
    from core import hive_workspace as hw
    from core.security_hooks import unattended_refusal
    try:
        await asyncio.to_thread(hw.prepare, ws, wire.work_id(e.id), [dict(e.repo)], None, True)
    except hw.WorkError as exc:
        return wire.FAILED, str(exc)
    if e.stop.is_set():
        return wire.STOPPED, None
    root = await asyncio.to_thread(hw.work_path, ws, hw.repo_rel(wire.work_id(e.id), e.repo["name"]))
    cwd = root / e.cwd if root is not None and e.cwd else root
    if cwd is None or not cwd.is_dir() or not Path(os.path.realpath(cwd)).is_relative_to(os.path.realpath(root)):
        return wire.FAILED, f"the commit has no directory {e.cwd!r}"
    env, e.note = await asyncio.to_thread(_environment, ws, e, root)
    from core import exec_shims
    shims: dict[str, Any] = {}
    env = await asyncio.to_thread(exec_shims.agent_env, env, shims)
    # the argv as the one shell line that means exactly it: what the policy reads, never run
    why = await unattended_refusal(shlex.join(e.argv), str(cwd), shims=bool(shims.get(exec_shims.CONTEXT_KEY)))
    if why:
        return wire.REFUSED, why
    log = _dir(e.id) / "output.log"
    proc, began = await asyncio.to_thread(_spawn, e, cwd, env, log)
    outcome = wire.FAILED
    try:
        outcome = await _watch(e, proc, began, log)
    finally:
        # every way out of here ends the group: the command's end, its cap, a stop, a cancel
        await asyncio.shield(asyncio.to_thread(_end, proc, outcome == wire.LOG_LIMIT))
    e.ran_s = round(time.monotonic() - began, 2)
    if outcome == wire.EXITED:
        # a signal's number as a shell reports it
        e.exit_code = proc.returncode if proc.returncode >= 0 else 128 - proc.returncode
    e.files = await asyncio.to_thread(_collect, e, root)
    return outcome, None


def _spawn(e: _Exec, cwd: Path, env: dict[str, str], log: Path) -> tuple[subprocess.Popen, float]:
    with open(log, "ab") as out:
        proc = process_group.spawn(["bash", "-c", _LAUNCH, "swarm-exec", *e.argv], cwd=str(cwd), env=env,
                                   stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT)
    e.state = "running"
    _save(e)
    return proc, time.monotonic()


async def _watch(e: _Exec, proc: subprocess.Popen, began: float, log: Path) -> str:
    while proc.poll() is None:
        if e.stop.is_set():
            return wire.STOPPED
        if time.monotonic() - began >= e.seconds:
            return wire.TIMEOUT
        try:
            if log.stat().st_size > wire.MAX_LOG_BYTES:
                return wire.LOG_LIMIT
        except OSError:
            pass
        try:
            await asyncio.wait_for(e.stop.wait(), _TICK_S)
        except asyncio.TimeoutError:
            pass
    return wire.EXITED


def _end(proc: subprocess.Popen, at_once: bool) -> None:
    """*at_once*: no time to end by itself: it is filling the disk."""
    if proc.poll() is None:
        process_group.kill_group(proc, 0 if at_once else process_group.GRACE_S)
    else:
        process_group.release(proc)       # what it left running in its group


# ── what the command finds there ─────────────────────────────────────────────────────

def _environment(ws: Path, e: _Exec, root: Path) -> tuple[dict[str, str], Optional[str]]:
    """(the command's environment, what it runs without or None). See the module doc, 2."""
    from core import hive_workspace as hw
    from core import run_worktree
    env = {k: v for k, v in os.environ.items() if not _CREDENTIAL_RE.search(k)}
    env.update(hw.task_session_env(ws, None, wire.work_id(e.id)))
    rel = hw.latest_worktree(ws, e.repo["url"], only=lambda wid: _set_up(ws, wid))
    clone = hw.work_path(ws, rel) if rel else None
    if clone is None:
        return env, ("no task workspace of this repository is set up on this machine, so nothing the "
                     "repository installs is there: only what the machine itself has")
    try:
        made = hw.work_path(ws, "/".join((*hw.WORK_ROOT, rel.split("/")[2], hw.CHECKS_DIR, hw.AGENT_ENV_FILE)))
        mine = hw.work_path(ws, "/".join((*hw.WORK_ROOT, wire.work_id(e.id), hw.CHECKS_DIR, hw.AGENT_ENV_FILE)))
        if made is not None and mine is not None and made.is_file():
            shutil.copyfile(made, mine)
        run_worktree._link_dependencies(clone, root)
    except Exception as exc:  # noqa: BLE001 -- the command then fails visibly, with this note
        logger.warning("hive_exec: %s runs without a task's setup (%s)", e.id, type(exc).__name__)
        return env, "what a task's setup installed here could not be linked"
    return env, None


def _set_up(ws: Path, wid: str) -> bool:
    """Whether *wid*'s setup ended well, or it has none (scripts/task_checks ``STATE_FILE``)."""
    from core import hive_workspace as hw
    from scripts.task_checks import STATE_FILE
    if not (((hw.load(ws, wid) or {}).get("checks") or {}).get("setup")):
        return True
    d = hw.work_path(ws, "/".join((*hw.WORK_ROOT, wid, hw.CHECKS_DIR)))
    try:
        got = json.loads((d / STATE_FILE).read_text(encoding="utf-8")) if d is not None else {}
    except (OSError, ValueError):
        return False
    return isinstance(got, dict) and bool(got.get("succeeded"))


# ── the files it leaves ──────────────────────────────────────────────────────────────

def _collect(e: _Exec, root: Path) -> list[dict[str, Any]]:
    """Copy each file asked for out of the worktree: ``{path, bytes}`` or ``{path, error}``."""
    out = []
    for n, rel in enumerate(e.fetch):
        try:
            out.append({"path": rel, "bytes": _copy_out(root, rel, _dir(e.id) / f"file-{n}")})
        except wire.ExecError as exc:
            out.append({"path": rel, "error": str(exc)})
        except OSError as exc:
            out.append({"path": rel, "error": f"could not be read ({exc.strerror})"})
    return out


def _copy_out(root: Path, rel: str, dest: Path) -> int:
    """Copy the regular file ``root/rel``, each directory on the way opened by descriptor
    without following a link, so no swap of a path between a check and the read leads out
    of the worktree."""
    from core import brain_sync
    top = os.open(str(root), brain_sync._DIR_FLAGS)
    try:
        try:
            dfd, name = brain_sync._walk_to(top, rel, create=False)
        except FileNotFoundError:
            raise wire.ExecError("no such file") from None
        except (brain_sync.SyncError, OSError):
            raise wire.ExecError("a link or no directory lies on the way") from None
    finally:
        os.close(top)
    try:
        try:
            fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=dfd)
        except FileNotFoundError:
            raise wire.ExecError("no such file") from None
        except OSError:
            raise wire.ExecError("a link, or not readable") from None
    finally:
        os.close(dfd)
    with os.fdopen(fd, "rb") as src:
        if not stat.S_ISREG(os.fstat(src.fileno()).st_mode):
            raise wire.ExecError("not a regular file")
        size = 0
        try:
            with open(dest, "xb") as dst:
                while chunk := src.read(1 << 20):
                    size += len(chunk)
                    if size > wire.MAX_FETCH_BYTES:
                        raise wire.ExecError(f"larger than {wire.MAX_FETCH_BYTES // (1024 * 1024)} MB")
                    dst.write(chunk)
        except BaseException:
            dest.unlink(missing_ok=True)
            raise
        return size


# ── what the Host asks ───────────────────────────────────────────────────────────────

def running() -> int:
    return len(_LIVE)


async def view(exec_id: str) -> dict[str, Any]:
    _dir(exec_id)
    live = _LIVE.get(exec_id)
    if live is not None:
        return live.row()
    got = await asyncio.to_thread(_stored, exec_id)
    if got is None:
        raise ExecRefused("no such exec", 404)
    if got.get("state") != "ended":       # no task holds it: its daemon died (``recover`` says so on disk)
        got.update(state="ended", outcome=wire.INTERRUPTED, reason="the Hive's SwarmAI stopped while the command ran")
    return {k: got.get(k) for k in ("id", "state", "outcome", "exit_code", "reason", "note", "seconds", "files",
                                    "ended_at")}


async def output(exec_id: str, offset: int, wait_s: float) -> tuple[dict[str, Any], bytes, int]:
    """(``view``, the log past *offset*, the log's size); waits up to *wait_s* for more."""
    row = await view(exec_id)
    data, size = await wire.read_log(_dir(exec_id) / "output.log", max(0, offset), wait_s,
                                     lambda: exec_id not in _LIVE)
    if row["state"] != "ended":
        row = await view(exec_id)         # it may have ended meanwhile: ``size`` says what is left to read
    return row, data, size


async def stop(exec_id: str) -> dict[str, Any]:
    row = await view(exec_id)
    live = _LIVE.get(exec_id)
    if live is not None:
        live.stop.set()
    return row


def open_file(exec_id: str, n: int) -> tuple[int, int]:
    """(descriptor, size) of a collected file; OSError when there is none."""
    fd = os.open(str(_dir(exec_id) / f"file-{int(n)}"), os.O_RDONLY | os.O_NOFOLLOW)
    return fd, os.fstat(fd).st_size


async def forget(exec_id: str) -> bool:
    """The Host has all of it: remove what is kept. False when there is nothing."""
    d = _dir(exec_id)
    if exec_id in _LIVE:
        raise ExecRefused("the command still runs", 409)
    if not d.is_dir():
        return False
    await asyncio.to_thread(shutil.rmtree, d, True)
    return True


def recover() -> int:
    """At the daemon's start: every exec its death left (its group was ended with it,
    core/process_group) is recorded as interrupted and its worktree removed; how many."""
    try:
        names = [n for n in os.listdir(_root()) if wire.EXEC_ID_RE.fullmatch(n)]
    except OSError:
        return 0
    n = 0
    for name in names:
        got = _stored(name)
        if name in _LIVE or got is None or got.get("state") == "ended":
            continue
        e = _Exec(name, [], "", 0, [], {"url": str(got.get("url")), "sha": str(got.get("sha"))})
        _finish(_workspace(), e, wire.INTERRUPTED, "the Hive's SwarmAI stopped while the command ran")
        n += 1
    return n
