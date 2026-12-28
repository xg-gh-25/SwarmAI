"""The Hive artifacts of the Host's own build, made by the Host when nobody published them.

Every Hive follows the Host's build (core/hive_idle for EC2, core/carriers/ssh for an SSH
machine, the Elastic Workers standby round in hive/agentcore_provisioner). A Host on a
released build finds its build's package in the GitHub release and its Elastic image in
the released repository, and nothing here runs. A Host built from a source checkout (a
developer's) runs a build nobody published: this module is the one place that makes its
artifacts, from the source of that build. That is the checkout it came from
(``core.build_identity.source_root``) while the checkout is still at that build. Once the
checkout has moved on (other sessions commit and land there), it is the commit the build
identity records (``core.build_identity.current``), checked out in a temporary worktree of
the checkout and used only when it computes exactly the Host's build id (a build made with
uncommitted changes has no commit that is it).

Making one takes minutes, so it never runs inside the call that asks for it: the first ask
starts it in the background and hears ``Building``; an ask after it ended gets the artifact,
or ``Unavailable`` with the reason. A dispatch's wake, an update and a standby round therefore
never wait on a build (the follows try again: hive_idle after its backoff, the SSH follow and
the standby round at their next look).

- ``package(version, want)`` -> ``(bytes, build info)`` of the Hive package of build *want*,
  when the checkout's ``dist/`` holds it; else a build is started with
  ``hive/release.sh --no-upload --fresh-frontend <version>``: the default seed (never
  ``--with-live-ddd``), the frontend built again from that source, and no S3 upload of its own (the caller uploads it with the account from Settings:
  hive/provisioner._sync_release_to_s3). It runs in the checkout when that is at build *want*;
  else in the build's worktree (below), and the package it made is put in the checkout's
  ``dist/``. ``Unavailable`` when it cannot be made: this Host runs on Windows or has no bash,
  it has no source checkout, the checkout is at build *want* but holds files that are not part
  of it (untracked under the packaged directories), the checkout has moved on and this Host's
  build identity records no commit of build *want*, that commit is not in the checkout, or it
  is another build (the Host was built with uncommitted changes), the data directory's
  temporary area for the worktree lies inside the checkout, the worktree's dependencies could
  not be installed (npm or uv missing or failing), or release.sh failed or did not finish.
- ``image(session, account, region, version, want)`` -> the private repository (no tag) that
  holds the Elastic image ``<version>-b<want>``: ``MANAGED_REPO`` in that account and region,
  created when missing, the image built and pushed there by AWS CodeBuild in that same account
  (hive/elastic_image_build: an arm64 build of the package's own
  ``hive/agentcore/build_image.sh``, from the package of build *want* this Host put in the
  account's Hive bucket, checked against the sha256 its build.json names); every call uses
  *session* (the Settings account's). The Host runs no container build: it uploads the package
  it has and follows the build. ``Building`` while that runs. ``Unavailable`` when it cannot: a
  China region, no package of the build, a permission the account lacks (named, from
  core/aws_permissions.run_image_build_checks), CodeBuild refused or unusable in the region, or
  the build failed (its status and the failing line of its log).
- ``reason(kind, *key)`` / ``package_reason(version, want)`` -> why that target could not be
  made, or None; ``package_expires(version, want)`` -> whether that reason runs out;
  ``building(kind, *key)`` -> whether a build of it is under way.
- ``settle()`` -> waits for every build under way (tests, shutdown).

**The build's worktree.** A package of a build the checkout no longer holds is made in a
detached ``git worktree`` of the checkout at the recorded commit: one slot per target under the
data directory's temporary area (``<data dir>/tmp/host-artifacts/package-<version>-<build>``,
never inside the checkout), with the repository's hooks off. Its dependencies are the
checkout's when the commit holds the same lockfile: ``desktop/node_modules`` a link to the
checkout's (no fresh install) when ``desktop/package-lock.json`` is the same, and the checkout's
``backend/.venv`` first on release.sh's PATH when ``backend/uv.lock`` is; otherwise they are
installed in the slot (``npm ci``, ``uv sync --locked``) and go with it, so a package of the
build is never made with another build's dependencies. The slot is removed (``git worktree
remove --force``, then ``git worktree prune``) when the build ends: made, failed or timed out.
Every command of a build (in the worktree or in the checkout) runs in a process group of its
own, ended whole at ``PACKAGE_TIMEOUT_S``, when it ends, or when this process exits (the build
runs on a daemon thread that nothing at exit waits for); while it runs its group is recorded
beside the slot (``<slot>.group``). Before the next build, a group a killed process left is
ended (when its leader is still the recorded process) and every slot left is removed.

**Once per target.** A target that could not be made keeps its reason (``_FAILED``): for the
life of the process when it is a fact of this Host that no retry changes (Windows, no bash,
no checkout, a build identity that records no commit of the build, a build made with
uncommitted changes, a temporary area inside the checkout, a China region), else for ``RETRY_AFTER_S`` (a failed build, untracked
files, a recorded commit the checkout does not hold yet, a CodeBuild that cannot be used, a
tool installed later), or ``RETRY_SOON_S``
for a permission the account lacks or an account that could not be reached (the person adds
the permission, and a later round goes on by itself; only the permission check runs meanwhile).
Meanwhile nothing is tried again: the follows read ``package_reason`` and leave a Hive at the
Host's version alone, its row saying why (written by the update that met it). A new Host build
is another target.

Every subprocess runs off the event loop (``asyncio.to_thread``, a build's on ``_in_thread``), from an argument list
(no shell), with a wall-clock timeout and without the environment's ``AWS_*`` variables:
nothing here reaches AWS with a local profile or default credentials. A CodeBuild build is
followed by polling (``POLL_S``) until it ends; only one that never ends is given up on
(``HANG_GUARD_S``, longer than CodeBuild's own queue and build timeouts).
"""
from __future__ import annotations

import asyncio
import atexit
import json
import logging
import os
import re
import shutil
import signal
import subprocess
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Optional

from core import process_group as _pg
from hive import elastic_image_build as _eib

from core import process_group

logger = logging.getLogger(__name__)

#: the account's private ECR repository the Elastic image of the Host's build is pushed to, by
#: CodeBuild in that account (core/aws_permissions.ELASTIC_IMAGE_REPO, and the build's role,
#: reach exactly this one)
MANAGED_REPO = "swarmai-hive"
#: hive/release.sh can build the frontend first (npm run build): minutes
PACKAGE_TIMEOUT_S = 30 * 60
#: how often a CodeBuild build of the image is asked whether it ended
POLL_S = 20.0
#: a build not ended this long after it started never ends: CodeBuild itself ends one that
#: queues or runs longer than its project's timeouts (hive/elastic_image_build)
HANG_GUARD_S = (_eib.QUEUED_TIMEOUT_MIN + _eib.BUILD_TIMEOUT_MIN + 15) * 60
GIT_TIMEOUT_S = 60
#: checking out the build's worktree (every file of the repository)
WORKTREE_TIMEOUT_S = 5 * 60
#: under the data directory: the temporary area that holds the build's worktrees
SLOTS_DIR = ("tmp", "host-artifacts")
#: how much of release.sh's output is kept to say why it failed
_OUTPUT_TAIL = 64 * 1024
#: how long a reason that a retry may change is kept before the target is tried again
RETRY_AFTER_S = 6 * 3600
#: and one the person fixes in the account (a permission) or that passes by itself (an account
#: that could not be reached)
RETRY_SOON_S = 10 * 60
#: the directories hive/release.sh packages from the checkout (and the build identity covers)
PACKAGED = ("backend", "hive", "desktop")
_DENIED = ("AccessDenied", "AccessDeniedException", "UnauthorizedOperation", "UnrecognizedClientException")

#: (kind, *key) -> (why it could not be made, when it may be tried again: None = never in
#: this process)
_FAILED: dict[tuple, tuple[str, Optional[float]]] = {}
#: (kind, *key) -> the background build of it (kept referenced until it ends)
_TASKS: dict[tuple, asyncio.Task] = {}
#: ("image", account, region, tag) -> the repository that holds it, once pushed
_DONE: dict[tuple, str] = {}
_LOCKS: dict[str, tuple[Any, asyncio.Lock]] = {}


class Unavailable(RuntimeError):
    """The artifact of the Host's build cannot be made here; the message says why and is
    safe to show (no credential, no address beyond the account's own repository)."""


class Building(Exception):
    """This Host is making the artifact now (in the background): ask again later."""


def _key(kind: str, *key: Any) -> tuple:
    return (kind, *(str(k) for k in key))


def _now() -> float:
    return time.time()


def reason(kind: str, *key: Any) -> Optional[str]:
    """Why that target could not be made, while that is still the answer, else None."""
    k = _key(kind, *key)
    got = _FAILED.get(k)
    if got is None:
        return None
    why, until = got
    if until is not None and _now() >= until:
        _FAILED.pop(k, None)
        return None
    return why


def package_reason(version: str, want: Optional[str]) -> Optional[str]:
    """Why the package of build *want* of *version* could not be made, or None (not tried,
    made, being made, or its reason has run out)."""
    return reason("package", version, want) if want else None


def package_expires(version: str, want: Optional[str]) -> bool:
    """Whether the reason the package of build *want* could not be made runs out (a retry may
    change it: a failed build, untracked files), so a follow that keeps a machine as tried for
    good (the SSH carrier's) must not count this try."""
    got = _FAILED.get(_key("package", version, want)) if want else None
    return got is not None and got[1] is not None


def building(kind: str, *key: Any) -> bool:
    task = _TASKS.get(_key(kind, *key))
    return task is not None and not task.done()


def _fail(key: tuple, why: str, permanent: bool = False,
          retry_after: float = RETRY_AFTER_S) -> Unavailable:
    _FAILED[key] = (why, None if permanent else _now() + retry_after)
    logger.warning("host_artifacts: %s %s cannot be made: %s", key[0], " ".join(key[1:]), why)
    return Unavailable(why)


def _lock(kind: str) -> asyncio.Lock:
    """One build of *kind* at a time, per event loop (a lock is bound to the loop it waits on)."""
    loop = asyncio.get_running_loop()
    held = _LOCKS.get(kind)
    if held is None or held[0] is not loop:
        held = _LOCKS[kind] = (loop, asyncio.Lock())
    return held[1]


def _start(key: tuple, coro) -> None:
    """Run *coro* in the background as the build of *key*; one that raises is recorded as
    that target's reason (never lost silently)."""
    async def guarded():
        try:
            await coro
        except Unavailable:
            pass                                  # already recorded
        except Exception as e:  # noqa: BLE001 — recorded as the reason, tried again later
            _fail(key, f"building it failed ({type(e).__name__})")
    _TASKS[key] = asyncio.ensure_future(guarded())


async def settle() -> None:
    """Wait for every build under way."""
    while any(not t.done() for t in _TASKS.values()):
        await asyncio.gather(*[t for t in _TASKS.values() if not t.done()], return_exceptions=True)


def dist_dirs() -> list[Path]:
    """Where packages hive/release.sh built for this Host are: ``dist/`` of the source
    checkout its build comes from, and of the tree the backend runs from (the same for a
    Host started from source)."""
    from config import _PROJECT_ROOT
    from core import build_identity
    out: list[Path] = []
    for root in (build_identity.source_root(), Path(_PROJECT_ROOT)):
        if root is not None and (root / "dist") not in out:
            out.append(root / "dist")
    return out


def _clean_env(**extra: str) -> dict[str, str]:
    """This process's environment without any ``AWS_*`` variable (no profile, no keys)."""
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("AWS_")}
    env.update(extra)
    return env


#: a container build tool's own words that a step failed: they repeat the step's command and
#: say nothing of why (the why is what the step printed before them)
_STEP_FAILED = ("did not complete successfully", "failed to solve")
#: a build tool's step prefix ("#11 217.2 "): the step and the seconds, not the message
_STEP_PREFIX = re.compile(r"^#\d+ (?:\d+\.\d+ )?")


def _tail(text: str, limit: int = 400) -> str:
    """Why a tool failed, in one line: its last ERROR line that is not the build tool saying
    a step failed, else the last two WARN lines (a step that gave up on a download warns,
    then fails), else the last ERROR line, else the last line."""
    lines = [_STEP_PREFIX.sub("", ln.strip()) for ln in (text or "").splitlines() if ln.strip()]
    errors = [ln for ln in lines if "ERROR" in ln]
    own = [ln for ln in errors if not any(s in ln for s in _STEP_FAILED)]
    warned = [ln for ln in lines if "WARN" in ln and not any(s in ln for s in _STEP_FAILED)]
    picked = own[-1:] or warned[-2:] or errors[-1:] or lines[-1:] or [""]
    return " | ".join(picked)[:limit]


def _no_shell() -> Optional[str]:
    if os.name == "nt":
        return "this Host runs on Windows, where SwarmAI's bash build scripts cannot run"
    if shutil.which("bash") is None:
        return "this Host has no bash to run SwarmAI's build scripts"
    return None


# ── the Hive package ─────────────────────────────────────────────────────────

def _untracked(root: Path) -> tuple[Optional[list[str]], Optional[str]]:
    """(untracked files under the packaged directories, None) or (None, why they could not
    be listed). Blocking."""
    try:
        r = subprocess.run(["git", "-C", str(root), "ls-files", "--others", "--exclude-standard", "-z", "--",  # lifetime: a short local git command; starts no long-lived children
                            *PACKAGED], capture_output=True, text=True, timeout=GIT_TIMEOUT_S,
                           env=_clean_env(LC_ALL="C"), stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError) as e:
        return None, f"git could not list the checkout's files ({type(e).__name__})"
    if r.returncode != 0:
        return None, f"git could not list the checkout's files: {_tail(r.stderr)}"
    return [p for p in r.stdout.split("\0") if p], None


def _git(root: Path, *args: str, timeout: float = GIT_TIMEOUT_S) -> tuple[bool, str]:
    """``git -C <root> <args>`` with the repository's hooks off: (True, what it printed) or
    (False, why not in one line). Blocking."""
    try:
        r = _pg.run(["git", "-C", str(root), "-c", f"core.hooksPath={os.devnull}", *args],
                           capture_output=True, text=True, timeout=timeout,
                           env=_clean_env(LC_ALL="C"), stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError) as e:
        return False, type(e).__name__
    return (True, r.stdout.strip()) if r.returncode == 0 else (False, _tail(r.stderr or r.stdout))


def _slots() -> Path:
    """The data directory's temporary area for the build's worktrees (module doc)."""
    import config
    return config.get_app_data_dir().joinpath(*SLOTS_DIR)


def _slot(version: str, want: str) -> Path:
    """The one worktree slot of the package of build *want* of *version*."""
    safe = lambda v: re.sub(r"[^A-Za-z0-9._-]", "_", str(v))[:64]  # noqa: E731
    return _slots() / f"package-{safe(version)}-{safe(want)}"


def _inside(path: Path, root: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
    except ValueError:
        return False
    return True


def _recorded_commit(root: Path, want: str, got: str) -> tuple[Optional[str], Optional[str], bool]:
    """(the commit this Host's build identity records for build *want*, present in *root*,
    None, _) or (None, why not, whether that stays so for this process). Blocking."""
    from core import build_identity
    moved = f"the checkout {root} is at build {got} now, not this Host's build {want}"
    build = build_identity.current()
    if not build or build.get("id") != want:
        return None, f"{moved}, and this Host's build identity is not build {want}, so no commit of it is known", True
    commit = build.get("commit")
    if not commit:
        return None, (f"{moved}, and this Host's build identity records no commit (it was built "
                      "outside a git checkout), so its build cannot be made again"), True
    ok, err = _git(root, "cat-file", "-e", f"{commit}^{{commit}}")
    if not ok:
        return None, (f"{moved}, and the commit {commit[:12]} this Host's build records is not in "
                      f"the checkout ({err or 'missing'}); fetch it, and the next try builds it"), False
    slots = _slots()
    if _inside(slots, root):
        return None, (f"{moved}, and the temporary area {slots} for a worktree of its commit is "
                      f"inside the checkout"), True
    return commit, None, False


def _checkout_for(want: str) -> tuple[Optional[Path], Optional[str], Optional[str], bool]:
    """(the checkout, the commit to build *want* at in a worktree of it, or None to build in the
    checkout itself, None, _) or (None, None, why not, whether that stays so for this process).
    Blocking (git calls)."""
    why = _no_shell()
    if why:
        return None, None, why, True
    from core import build_identity
    root = build_identity.source_root()
    if root is None:
        return None, None, ("this Host has no source checkout of its build (an installed release "
                            "or a build whose checkout is gone)"), True
    try:
        got = build_identity._tool().compute(root)["id"]
    except Exception as e:  # noqa: BLE001 — named in the reason
        return None, None, f"the build identity of the checkout {root} could not be computed ({type(e).__name__})", False
    if got != want:
        # the checkout moved on: the build is made again from the commit it records
        commit, why, permanent = _recorded_commit(root, want, got)
        return (root, commit, None, False) if commit else (None, None, why, permanent)
    # untracked files would go into the package without changing its build id: a package of
    # "this build" must hold nothing the Host's own build was not checked to be
    files, why = _untracked(root)
    if why:
        return None, None, why, False
    if files:
        shown = ", ".join(files[:3]) + (f" and {len(files) - 3} more" if len(files) > 3 else "")
        return None, None, (f"the checkout {root} holds files that are not part of build {want} "
                            f"(untracked: {shown}); commit or remove them, and the next try builds it"), False
    return root, None, None, False


def _read_tail(fh) -> str:
    fh.seek(0, os.SEEK_END)
    fh.seek(max(0, fh.tell() - _OUTPUT_TAIL))
    return fh.read().decode("utf-8", errors="replace")


#: the commands of a build running now (release.sh, a dependency install), each in a process
#: group of its own: ended whole when this process exits (``_end_live``)
_LIVE: set = set()
#: set when this process exits: no build command is let go after that (``_run``)
_EXITING = [False]


def _end_live() -> None:
    """End every command a build is running now, with all it started. Run when this process
    exits: the build runs on a daemon thread (``_in_thread``) nothing at exit waits for, so
    this runs as soon as the Host's own loop has stopped, never minutes later. The flag is set
    first and ``_run`` looks at it after tracking a command: either this sees that command in
    ``_LIVE`` or ``_run`` sees the flag, so none is let go after this ran."""
    _EXITING[0] = True
    for proc in list(_LIVE):
        _pg.kill_group(proc, grace=0)


atexit.register(_end_live)


async def _in_thread(fn, *args):
    """``fn(*args)`` on a daemon thread of its own, awaited: a build blocks for minutes, and a
    thread of the loop's default executor would hold this process's exit until it ended
    (asyncio.run waits for that executor before any exit hook runs). A build this process
    leaves at exit is ended by ``_end_live`` and its slot removed by the next ``_sweep``."""
    loop = asyncio.get_running_loop()
    done = loop.create_future()

    def settle_in_loop(ok: bool, value) -> None:
        if not done.done():
            (done.set_result if ok else done.set_exception)(value)

    def work() -> None:
        try:
            got, ok = fn(*args), True
        except BaseException as e:  # noqa: BLE001 — handed to the awaiting coroutine
            got, ok = e, False
        try:
            loop.call_soon_threadsafe(settle_in_loop, ok, got)
        except RuntimeError:
            pass                                  # the loop is gone (this process is exiting)
    threading.Thread(target=work, name="host-artifacts-build", daemon=True).start()
    return await done


def _started(pid: int) -> Optional[str]:
    """When process *pid* started (``ps -o lstart=``), or None when it does not run: what tells
    a recorded group's leader from a later process given the same pid."""
    try:
        r = subprocess.run(["ps", "-o", "lstart=", "-p", str(int(pid))], capture_output=True, text=True,  # lifetime: ps prints one line and exits, starts no child
                           timeout=GIT_TIMEOUT_S, env=_clean_env(LC_ALL="C"), stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError, ValueError):
        return None
    return r.stdout.strip() or None


def _note_group(record: Path, proc: subprocess.Popen) -> Optional[str]:
    """Record *proc*'s process group beside its slot, so a build after this process was killed
    can end what it left running (``_end_recorded``). None when recorded, else why not."""
    started = _started(proc.pid)
    if started is None:
        return "its start time could not be read"
    try:
        record.write_text(json.dumps({"pgid": proc.pid, "started": started}), encoding="utf-8")
    except OSError as e:
        return f"{record} could not be written ({type(e).__name__})"
    return None


def _end_recorded(record: Path) -> None:
    """End the process group *record* names when its leader is still the process recorded (same
    pid, same start time), then drop the record. Blocking.

    A group whose recorded leader is gone is left alone, even when processes of that pgid still
    run. The pgid can then name a group that is not ours: once every process of the recorded
    group has ended, the number can be given to an unrelated process that makes its own group
    and exits, leaving its children behind. Killing them would be irreversible harm to work that
    is not ours, while what this leaves running is a build command (npm, vite, uv) that ends on
    its own: never trade the unbounded harm to avoid the bounded one."""
    try:
        got = json.loads(record.read_text(encoding="utf-8"))
        pgid, started = int(got["pgid"]), got.get("started")
    except (OSError, ValueError, KeyError, TypeError):
        pgid, started = None, None
    if pgid and started and _started(pgid) == started:
        logger.info("host_artifacts: ending the process group %s an earlier build left running", pgid)
        try:
            os.killpg(pgid, signal.SIGKILL)
        except OSError:
            pass
    record.unlink(missing_ok=True)


def _run(cmd: list[str], cwd: Path, env: dict[str, str], what: str,
         record: Optional[Path] = None) -> Optional[str]:
    """Run *cmd* in *cwd* in a process group of its own, ended whole when it does not finish
    within ``PACKAGE_TIMEOUT_S``, when it ends (what it left running) or when this process exits
    (``_LIVE``), so nothing it started outlives it into a worktree being removed. *record*: where
    its group is noted while it runs, written before the command starts. None when it
    succeeded, else why. Blocking."""
    try:
        with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
            # held until its group is known (tracked, recorded): one line on stdin lets it go; a
            # process killed before that, one that is exiting, or a record that could not be
            # written closes the pipe instead, so the command never runs untracked or unrecorded
            proc = subprocess.Popen(["bash", "-c", 'read -r _ && exec "$@"', "host-artifacts", *cmd],
                                    cwd=str(cwd), env=env, stdout=out, stderr=err,
                                    stdin=subprocess.PIPE, **_pg.NEW_GROUP)
            _LIVE.add(proc)
            try:
                held = "this process is exiting" if _EXITING[0] else None
                if held is None and record is not None:
                    why = _note_group(record, proc)
                    held = f"its process group could not be recorded: {why}" if why else None
                if held is not None:
                    # never let go: the held bash reads end-of-file and exits without running it
                    proc.stdin.close()
                    _pg.kill_group(proc, grace=0)
                    return f"{what} was not started ({held})"
                try:
                    proc.stdin.write(b"go\n")
                    proc.stdin.close()
                except OSError:
                    pass                          # it ended already: its exit code says why
                try:
                    code = _pg.wait(proc, PACKAGE_TIMEOUT_S)
                except subprocess.TimeoutExpired:
                    _pg.kill_group(proc)
                    return f"{what} did not finish within {PACKAGE_TIMEOUT_S // 60} minutes"
                if _pg.group_alive(proc.pid):
                    _pg.kill_group(proc, grace=0)     # what it left running in its group
            finally:
                _LIVE.discard(proc)
                if record is not None:
                    record.unlink(missing_ok=True)
            if code != 0:
                return f"{what} failed (exit {code}): {_tail(_read_tail(err) or _read_tail(out))}"
    except OSError as e:
        return f"{what} could not be started ({type(e).__name__})"
    return None


def _run_release(root: Path, version: str, extra_env: Optional[dict[str, str]] = None,
                 record: Optional[Path] = None) -> Optional[str]:
    """``hive/release.sh --no-upload --fresh-frontend <version>`` in *root*: no S3 upload of its
    own, and the frontend built again from that source (desktop/dist is ignored by git, so the
    build identity does not cover an older one left there). *extra_env*: what a worktree's
    build adds (``_deps``). Run by ``_run``. None when it succeeded, else why. Blocking."""
    cmd = ["bash", str(root / "hive" / "release.sh"), "--no-upload", "--fresh-frontend", version]
    return _run(cmd, root, _clean_env(**(extra_env or {})), "hive/release.sh", record)


def _local(version: str, want: str):
    from hive.provisioner import _local_package
    return _local_package(version, want)


def _remove_slot(root: Path, slot: Path) -> None:
    """Remove the worktree *slot* of *root* and git's note of it, whatever state it was left in.
    The link to the checkout's node_modules goes first, as a link (never what it points to).
    Blocking."""
    link = slot / "desktop" / "node_modules"
    try:
        if link.is_symlink():
            link.unlink()
    except OSError:
        pass
    if slot.exists():
        _git(root, "worktree", "remove", "--force", str(slot))
    if slot.exists() or slot.is_symlink():
        if slot.is_symlink():
            slot.unlink(missing_ok=True)
        else:
            shutil.rmtree(slot, ignore_errors=True)   # never follows a link it holds
    _git(root, "worktree", "prune")
    if slot.exists():
        logger.warning("host_artifacts: the build's worktree %s could not be removed", slot)


def _sweep(root: Path) -> None:
    """Remove every worktree slot a build left (a process killed while it ran), ending first
    what that build left running. Blocking."""
    slots = _slots()
    try:
        left = sorted(slots.iterdir()) if slots.is_dir() else []
    except OSError:
        left = []
    for record in [p for p in left if p.name.endswith(".group")]:
        _end_recorded(record)
    for slot in [p for p in left if not p.name.endswith(".group")]:
        logger.info("host_artifacts: removing the worktree %s an earlier build left", slot)
        _remove_slot(root, slot)


def _same_file(root: Path, commit: str, rel: str) -> bool:
    """Whether *rel* in the checkout's worktree has the content it has at *commit*. Blocking."""
    ok, at = _git(root, "rev-parse", "--verify", "-q", f"{commit}:{rel}")
    if not ok or not (root / rel).is_file():
        return False
    ok, now = _git(root, "hash-object", "--", rel)
    return ok and bool(at) and at == now


def _deps(root: Path, slot: Path, commit: str, record: Path) -> tuple[dict[str, str], Optional[str]]:
    """The dependencies the build in the worktree *slot* at *commit* runs with: the checkout's
    when they were installed from the same lockfile the commit holds (``desktop/node_modules``
    linked, ``backend/.venv/bin`` first on PATH), else installed in the slot (``npm ci``,
    ``uv sync --locked``) and removed with it. (what release.sh's environment adds, None) or
    ({}, why not). Blocking."""
    env = _clean_env()
    extra: dict[str, str] = {}
    deps = root / "desktop" / "node_modules"
    if deps.is_dir() and _same_file(root, commit, "desktop/package-lock.json"):
        try:
            (slot / "desktop" / "node_modules").symlink_to(deps, target_is_directory=True)
        except OSError as e:
            return {}, f"the frontend's dependencies could not be linked into the build's worktree ({type(e).__name__})"
    else:
        npm = shutil.which("npm", path=env.get("PATH"))
        if npm is None:
            return {}, ("this Host has no npm to install the frontend's dependencies of the commit "
                        "(the checkout's desktop/node_modules is not of its desktop/package-lock.json)")
        why = _run([npm, "ci", "--no-audit", "--no-fund"], slot / "desktop", env,
                   "npm ci in the build's worktree", record)
        if why:
            return {}, f"{why} (the checkout's desktop/node_modules is not of the commit's desktop/package-lock.json)"
    venv_bin = root / "backend" / ".venv" / "bin"
    if venv_bin.is_dir() and _same_file(root, commit, "backend/uv.lock"):
        extra["PATH"] = str(venv_bin) + os.pathsep + env.get("PATH", "")
        return extra, None
    uv = shutil.which("uv", path=env.get("PATH")) or (str(venv_bin / "uv") if (venv_bin / "uv").is_file() else None)
    if uv is None:
        return {}, ("this Host has no uv to install the backend's dependencies of the commit "
                    "(the checkout's backend/.venv is not of its backend/uv.lock)")
    # the venv is the slot's own (backend/.venv in it): never one the environment points at
    sync_env = {k: v for k, v in env.items() if k not in ("VIRTUAL_ENV", "UV_PROJECT_ENVIRONMENT")}
    why = _run([uv, "sync", "--locked"], slot / "backend", sync_env, "uv sync in the build's worktree", record)
    if why:
        return {}, f"{why} (the checkout's backend/.venv is not of the commit's backend/uv.lock)"
    extra["UV"] = uv
    return extra, None


def _bring_back(slot: Path, root: Path, version: str) -> Optional[str]:
    """Put the package release.sh made in *slot* into the checkout's ``dist/`` (where
    ``_local`` finds it), each file replaced whole. None, else why not. Blocking."""
    base = f"swarmai-hive-v{version}-linux-arm64"
    out = root / "dist"
    try:
        out.mkdir(exist_ok=True)
        for name in (f"{base}.tar.gz", f"{base}.build.json"):
            part = out / f"{name}.part"
            shutil.copyfile(slot / "dist" / name, part)
            os.replace(part, out / name)
    except OSError as e:
        return f"the package made in the build's worktree could not be put in {out} ({type(e).__name__})"
    return None


def _release_in_place(root: Path, version: str, want: str) -> Optional[str]:
    """release.sh in the checkout itself (it is at build *want*), its group recorded under the
    temporary area while it runs (not when that area lies inside the checkout), after what an
    earlier build left was ended and removed. None when it succeeded, else why. Blocking."""
    _sweep(root)
    record: Optional[Path] = _slot(version, want).with_name(_slot(version, want).name + ".group")
    try:
        if _inside(record.parent, root):
            record = None
        else:
            record.parent.mkdir(parents=True, exist_ok=True)
    except OSError:
        record = None
    return _run_release(root, version, record=record)


def _release_at(root: Path, commit: str, version: str, want: str) -> tuple[Optional[str], bool]:
    """Make the package of build *want* in a temporary worktree of *root* at *commit* and put it
    in *root*'s ``dist/``: (None, _) when done, else (why, whether that stays so for this
    process). The worktree is removed however it ends (module doc). Blocking."""
    _sweep(root)
    slot = _slot(version, want)
    try:
        try:
            slot.parent.mkdir(parents=True, exist_ok=True)
        except OSError as e:
            return f"the temporary area {slot.parent} for the build's worktree could not be made ({type(e).__name__})", False
        ok, err = _git(root, "worktree", "add", "--detach", str(slot), commit, timeout=WORKTREE_TIMEOUT_S)
        if not ok:
            return f"git could not check out the commit {commit[:12]} of {root} in a worktree: {err}", False
        from core import build_identity
        try:
            got = build_identity._tool().compute(slot)["id"]
        except Exception as e:  # noqa: BLE001 — named in the reason
            return f"the build identity of the commit {commit[:12]} could not be computed ({type(e).__name__})", False
        if got != want:
            return (f"this Host's build {want} is not the commit it records ({commit[:12]} is build {got}): "
                    "the Host was built with uncommitted changes, so no commit is its build (commit them "
                    "and build the Host again)"), True
        record = slot.with_name(slot.name + ".group")
        extra, why = _deps(root, slot, commit, record)
        if why:
            return why, False
        why = _run_release(slot, version, extra, record)
        if why:
            return why, False
        return _bring_back(slot, root, version), False
    finally:
        _remove_slot(root, slot)


async def _build_package(key: tuple, root: Path, commit: Optional[str], version: str, want: str) -> None:
    async with _lock("package"):
        if await asyncio.to_thread(_local, version, want) is not None:
            return                                # built meanwhile
        permanent = False
        if commit is None:
            logger.info("host_artifacts: building the Hive package v%s of this Host's build %s in %s",
                        version, want, root)
            why = await _in_thread(_release_in_place, root, version, want)
            where = root
        else:
            logger.info("host_artifacts: building the Hive package v%s of this Host's build %s from its "
                        "commit %s, in a worktree of %s", version, want, commit[:12], root)
            why, permanent = await _in_thread(_release_at, root, commit, version, want)
            where = f"a worktree of {root} at {commit[:12]}"
        if why is None:
            if await asyncio.to_thread(_local, version, want) is not None:
                logger.info("host_artifacts: built the Hive package v%s of build %s", version, want)
                return
            why = f"hive/release.sh ran in {where}, but {root / 'dist'} holds no package of build {want}"
        raise _fail(key, why, permanent)


async def package(version: str, want: str) -> tuple[bytes, dict]:
    """The Hive package of build *want* (``(bytes, build info)``) when ``dist/`` holds it;
    else ``Building`` (its build was started, or is under way) or ``Unavailable`` (module
    doc). Never waits for a build."""
    key = _key("package", version, want)
    why = reason(*key)
    if why:
        raise Unavailable(why)
    found = await asyncio.to_thread(_local, version, want)
    if found is not None:
        return found
    if not building(*key):
        root, commit, why, permanent = await asyncio.to_thread(_checkout_for, want)
        if why:
            raise _fail(key, why, permanent)
        _start(key, _build_package(key, root, commit, version, want))
    raise Building(f"this Host is building the Hive package v{version} of its build {want}")


async def _package_now(version: str, want: str) -> tuple[bytes, dict]:
    """``package``, waiting for its build (the image's own background build only)."""
    key = _key("package", version, want)
    try:
        return await package(version, want)
    except Building:
        pass
    task = _TASKS.get(key)
    if task is not None:
        await asyncio.gather(task, return_exceptions=True)
    found = await asyncio.to_thread(_local, version, want)
    if found is not None:
        return found
    raise Unavailable(reason(*key) or f"no package of build {want} was made")


# ── the Elastic Workers image ────────────────────────────────────────────────

def _code(exc: BaseException) -> str:
    return str(getattr(exc, "response", {}).get("Error", {}).get("Code", "") or "")


def _ecr_reason(exc: BaseException, doing: str) -> str:
    code = _code(exc)
    if code in _DENIED:
        return (f"the AWS account from Settings may not {doing} ({code}): Elastic Workers keeps "
                f"the released image")
    return f"ECR did not let SwarmAI {doing} ({code or type(exc).__name__})"


def repo_uri(account: str, region: str) -> str:
    return f"{account}.dkr.ecr.{region}.amazonaws.com/{MANAGED_REPO}"


def _ensure_repo(session: Any, account: str, region: str) -> str:
    """The managed repository's URI, created (tagged ``swarmai:managed``) when missing.
    Raises Unavailable when ECR refuses. Blocking."""
    ecr = session.client("ecr", region_name=region)
    try:
        got = ecr.describe_repositories(repositoryNames=[MANAGED_REPO])["repositories"][0]
    except Exception as e:  # noqa: BLE001 — classified
        if _code(e) != "RepositoryNotFoundException":
            raise Unavailable(_ecr_reason(e, f"read its ECR repository {MANAGED_REPO}")) from None
        try:
            got = ecr.create_repository(repositoryName=MANAGED_REPO, imageTagMutability="MUTABLE",
                                        tags=[{"Key": "swarmai:managed", "Value": "true"}])["repository"]
        except Exception as e2:  # noqa: BLE001 — classified
            raise Unavailable(_ecr_reason(e2, f"create the private ECR repository {MANAGED_REPO}")) from None
        logger.info("host_artifacts: created the private ECR repository %s", repo_uri(account, region))
    uri = got.get("repositoryUri")
    if uri != repo_uri(account, region):
        raise Unavailable(f"the ECR repository {MANAGED_REPO} answered another address ({str(uri)[:120]})")
    return uri


def _has_tag(session: Any, region: str, tag: str) -> bool:
    ecr = session.client("ecr", region_name=region)
    try:
        got = ecr.describe_images(repositoryName=MANAGED_REPO, imageIds=[{"imageTag": tag}])
    except Exception:  # noqa: BLE001 — not there (or not readable): not pushed
        return False
    return bool(got.get("imageDetails"))


class _Soon(str):
    """A reason a later round soon changes by itself (a permission the person adds, an account
    that could not be reached): its target is tried again after RETRY_SOON_S."""


def _unreachable(exc: BaseException) -> bool:
    """Credentials that cannot be had now, or an AWS endpoint that does not answer."""
    from core import aws_account
    return aws_account.credentials_unavailable(exc) or aws_account.endpoint_unreachable(exc)


def _aws_reason(exc: BaseException, doing: str) -> str:
    """Why *doing* failed, from its error: a refusal or an unreachable account is ``_Soon``."""
    code = _code(exc)
    if code in _DENIED:
        return _Soon(f"the AWS account from Settings may not {doing} ({code}): add the permission from "
                     "SwarmAI's current permission template (Settings › Account and model › For an "
                     "administrator › Copy template); the next round builds it by itself")
    if _unreachable(exc):
        return _Soon(f"AWS could not be reached to {doing} ({type(exc).__name__})")
    if type(exc) is RuntimeError:                 # SwarmAI's own words (hive/provisioner)
        return f"SwarmAI could not {doing}: {str(exc)[:300]}"
    return f"AWS did not let SwarmAI {doing} ({code or type(exc).__name__})"


def _permission_gap(session: Any, account: str, region: str) -> Optional[str]:
    """Why the account from Settings cannot build the image here, naming each missing
    permission (core/aws_permissions.run_image_build_checks: a simulation, nothing is made),
    or None: everything is allowed, or the check could not tell (the steps' own errors then
    say what failed). Blocking."""
    from core import aws_permissions
    try:
        arn = str(session.client("sts", region_name=region).get_caller_identity().get("Arn") or "")
        verdict = aws_permissions.run_image_build_checks(session, region, account, arn)
    except Exception as e:  # noqa: BLE001 — could not tell: not a reason to refuse
        logger.info("host_artifacts: the image build's permissions were not checked (%s)", type(e).__name__)
        return None
    if verdict.get("status") != "missing":
        if verdict.get("status") == "unknown":
            logger.info("host_artifacts: the image build's permissions are not confirmed: %s", verdict.get("detail"))
        return None
    return _Soon(f"the AWS account from Settings cannot build the Elastic image in {region}: it is missing "
                 f"{', '.join(verdict['missing'])}. Give the account's administrator SwarmAI's current "
                 "permission template (Settings › Account and model › For an administrator › Copy "
                 "template); the next round builds it by itself")


def _db_path() -> Path:
    from database import db
    return Path(db.db_path)


async def _stage(session: Any, account: str, region: str, version: str, want: str) -> tuple[str, str, str]:
    """``(bucket, key, sha256)`` of the Hive package of build *want* in the account's Hive
    bucket: put there by ``hive/provisioner._sync_release_to_s3`` (strict: only a package of
    *want*; when this Host is still making it, it is waited for and staged again), its sha256
    the one the bucket's ``v<version>/build.json`` names for build *want*. Raises Unavailable."""
    from core import build_identity
    from hive.provisioner import (BuildPackageMissing, HiveProvisioner, _parse_build_info,
                                  bucket_owner)
    build = await asyncio.to_thread(build_identity.current)
    if build_identity.reported_id(build) != want:
        raise Unavailable(f"this Host's build is no longer {want}")
    prov = HiveProvisioner(_db_path())
    try:
        bucket = await prov._ensure_s3_bucket(session, region, account)
    except Exception as e:  # noqa: BLE001 — classified
        raise Unavailable(_aws_reason(e, "use its SwarmAI bucket")) from None

    async def sync() -> None:
        await prov._sync_release_to_s3(session, bucket, version, region, account, build=build, strict=True)
    try:
        try:
            await sync()
        except BuildPackageMissing as e:
            if e.final:
                raise Unavailable(package_reason(version, want) or str(e)) from None
            await _package_now(version, want)           # this Host's own build of it, waited for
            try:
                await sync()
            except BuildPackageMissing as e2:
                raise Unavailable(package_reason(version, want) or str(e2)) from None
    except Unavailable as e:
        raise Unavailable(f"no Hive package of this Host's build to build the image from: {e}") from None
    except Exception as e:  # noqa: BLE001 — classified
        raise Unavailable(_aws_reason(e, f"upload the Hive package of build {want} to {bucket}")) from None
    key = f"v{version}/swarmai-hive-v{version}-linux-arm64.tar.gz"

    def read_side() -> Optional[dict]:
        s3 = session.client("s3", region_name=region)
        body = s3.get_object(Bucket=bucket, Key=f"v{version}/build.json", **bucket_owner(bucket, account))["Body"]
        return _parse_build_info(body.read(8192 + 1))
    try:
        side = await asyncio.to_thread(read_side)
    except Exception as e:  # noqa: BLE001 — classified
        raise Unavailable(_aws_reason(e, f"read s3://{bucket}/v{version}/build.json")) from None
    sha = str((side or {}).get("package_sha256") or "")
    if not side or side.get("id") != want or not re.fullmatch(r"[0-9a-f]{64}", sha):
        raise Unavailable(f"s3://{bucket}/v{version}/build.json does not name a package of build {want}")
    return bucket, key, sha


async def _follow(session: Any, region: str, build_id: str) -> Optional[dict]:
    """The build once it ended, or None when it has not ended within ``HANG_GUARD_S`` (longer
    than CodeBuild's own queue and build timeouts: only a build that never ends). A slow build
    is waited for; a poll that cannot reach AWS is tried again at the next poll."""
    deadline = _now() + HANG_GUARD_S
    while True:
        try:
            build = await asyncio.to_thread(_eib.get_build, session, region, build_id)
        except Exception as e:  # noqa: BLE001 — a refusal ends the follow, anything else is polled again
            if _code(e) in _DENIED:
                raise Unavailable(_aws_reason(e, f"read the CodeBuild build {build_id}")) from None
            logger.info("host_artifacts: CodeBuild build %s not read now (%s)", build_id, _code(e) or type(e).__name__)
            build = None
        if build is not None and build.get("buildStatus") not in (None, "IN_PROGRESS"):
            return build
        if _now() >= deadline:
            return None
        await asyncio.sleep(POLL_S)


async def _codebuild(session: Any, account: str, region: str, version: str, want: str, tag: str,
                     uri: str) -> Optional[str]:
    """The image of build *want* built and pushed to *uri* by CodeBuild in the account
    (hive/elastic_image_build); None when the build succeeded, else why (``_Soon`` for a
    permission or an unreachable account)."""
    try:
        bucket, key, sha = await _stage(session, account, region, version, want)
    except Unavailable as e:
        return e.args[0] if e.args and isinstance(e.args[0], _Soon) else str(e)
    try:
        role_arn, fresh = await asyncio.to_thread(_eib.ensure_role, session, account, region, bucket)
    except _eib.BuildRefused as e:
        return str(e)
    except _eib.NeedsBoundary as e:
        return _Soon(str(e))
    except Exception as e:  # noqa: BLE001 — classified
        return _aws_reason(e, f"create or read the IAM role {_eib.role_name(region)}")
    try:
        await asyncio.to_thread(_eib.ensure_project, session, region, role_arn, fresh)
    except _eib.BuildRefused as e:
        return str(e)
    except Exception as e:  # noqa: BLE001 — classified
        return _aws_reason(e, f"create or update the CodeBuild project {_eib.PROJECT_NAME} in {region}")
    try:
        build_id = await asyncio.to_thread(_eib.find_running, session, region, tag, sha)
        if build_id:
            logger.info("host_artifacts: following CodeBuild build %s of %s:%s, already running", build_id, uri, tag)
        else:
            build_id = await asyncio.to_thread(
                _eib.start, session, region, _eib.build_inputs(account, bucket, key, sha, version, tag, uri))
    except Exception as e:  # noqa: BLE001 — classified
        return _aws_reason(e, f"start a build of the CodeBuild project {_eib.PROJECT_NAME}")
    try:
        build = await _follow(session, region, build_id)
    except Unavailable as e:
        return e.args[0] if e.args and isinstance(e.args[0], _Soon) else str(e)
    if build is None:
        return (f"the CodeBuild build {build_id} of the Elastic image did not end within "
                f"{HANG_GUARD_S // 60} minutes")
    status = build.get("buildStatus")
    if status == "SUCCEEDED":
        return None
    log = await asyncio.to_thread(_eib.build_log, session, region, build)
    detail = (_tail(log) if log.strip() else "") or _eib.phase_reason(build) or "its log names no reason"
    why = f"CodeBuild build {build_id} ended {status}: {detail}"
    if fresh and _eib.ROLE_REFUSED in detail:
        # the role was made this round: IAM may not have applied its policy yet when the build
        # used it (seconds), so it is tried again soon, with the role then in place
        return _Soon(f"{why}; its role was new, so the build is tried again soon")
    return why


async def _build_image(key: tuple, session: Any, account: str, region: str, version: str,
                       want: str) -> None:
    from core import build_identity
    tag = build_identity.image_tag(version, want)
    async with _lock("image"):
        pushed = await asyncio.to_thread(_has_tag, session, region, tag)
        if not pushed:
            # what the build needs is checked before anything is made (the repository included)
            why = await asyncio.to_thread(_permission_gap, session, account, region)
            if why:
                raise _fail(key, str(why), retry_after=RETRY_SOON_S)
        try:
            uri = await asyncio.to_thread(_ensure_repo, session, account, region)
        except Unavailable as e:
            raise _fail(key, str(e)) from None
        if not pushed:
            logger.info("host_artifacts: building the Elastic image %s:%s with CodeBuild in the account", uri, tag)
            why = await _codebuild(session, account, region, version, want, tag, uri)
            if why is None and not await asyncio.to_thread(_has_tag, session, region, tag):
                why = f"the CodeBuild build ended, but {uri} holds no image {tag}"
            if why:
                raise _fail(key, str(why), retry_after=RETRY_SOON_S if isinstance(why, _Soon) else RETRY_AFTER_S)
            logger.info("host_artifacts: CodeBuild pushed the Elastic image %s:%s", uri, tag)
        _DONE[key] = uri


async def image(session: Any, account: str, region: str, version: str, want: str) -> str:
    """The managed private repository (no tag) holding the Elastic image of build *want*,
    once it is there; ``Building`` while it is being made (started by the first ask), or
    ``Unavailable`` (module doc). Never waits for a build. *session* is the Settings
    account's (hive.accounts.session_for)."""
    from core import build_identity
    tag = build_identity.image_tag(version, want)
    key = _key("image", account, region, tag)
    if key in _DONE:
        return _DONE[key]
    why = reason(*key)
    if why:
        raise Unavailable(why)
    if not building(*key):
        if str(region).startswith("cn-"):
            raise _fail(key, f"{region} is a China region: SwarmAI builds no Elastic image there; "
                             "Elastic Workers keeps the released image", permanent=True)
        _start(key, _build_image(key, session, str(account), str(region), version, want))
    raise Building(f"this Host is having the Elastic image {tag} built by CodeBuild in its AWS account")
