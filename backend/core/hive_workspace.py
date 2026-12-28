"""A dispatched task's workspace on a Hive, prepared by the Hive's backend before the
session starts (design docs/design/2026-10-30-run-spec.md §4.3 and its r4.2 notes, Hive
side).

The Host writes a work order (core/task_spec): which repositories, at which commit,
read-only or writable. Before the session starts the Host calls ``POST /api/hive/work``
(routers/hive_brains); this module makes the order real, or says why it cannot, and
nothing starts then:

    <data>/hive/mirrors/<host>/<path>.git  a bare mirror per repository: the only place
                                           the daemon's git fetches into (also the
                                           Host's bundle, core/hive_repo_inbox)
    <data>/hive/orders/<work_id>.json      the order as prepared (``load``), and its
                                           ``.claim`` once a session takes it
    Hive/work/<work_id>/repos/<name>/      this task's own clone of each repository
    Outputs/<work_id>/                     deliverables that do not go into a repository

``<data>`` is the daemon's data directory, outside the workspace the agent works in.

**Where an order's directory really is** (design
docs/design/2026-12-14-build-workspace-on-ssh-hives.md §6). A Hive's workspace lies in its
app data dir, a hidden folder, and some tools skip every file of a repository whose real
path has a hidden folder on it. So when the hive-work root is in effect
(core/worktree_base ``hive_root``: ``<worktree base>/hive-work``), ``Hive/work/<work_id>``
is a link to ``<hive root>/<work_id>``, which holds the clones, the checks directory and
the base clones scripts/task_checks makes there. The name the Host and the Hive exchange
stays ``Hive/work/<work_id>/repos/<name>``. An order made without that root, or before
it existed, is a real directory in the workspace and stays one until it is released.
``order_dir`` decides which, and is the one place that accepts the link: only one whose
text is the directory the order records as its ``home`` (where ``prepare`` made it, so a
pointer changed later does not move it), named ``<base>/hive-work/<work_id>`` in a root
SwarmAI made, resolving to itself (``_sound_home``); anything else (the agent re-pointed
it, a link below it) is no order directory, and nothing here follows it.
``work_path`` gives the real path of a workspace-relative name, ``wire_rel`` the name of a
real path.
A task's clone is made from the mirror (``--reference``: the objects are shared, its
``.git`` is its own) and checked out by the daemon before the session starts, so its
config is the one the daemon just wrote. A ``read`` repository's clone is detached at
the commit and is never bundled (core/hive_bundle), so a commit made in it never comes
back; a ``write`` one is on the branch ``hive/<work_id>`` made at the commit, and its
commits come back counted from where the branch leaves that commit, or the upstream's newer
ones it was brought onto (core/task_repos ``run_base``). The agent runs no clone or checkout,
and one fetch: core/task_upstream's, of the task's own upstream branch, before the commits go
back. The order says this Hive has that command (``upstream_command``), so a Host never tells
a task of an older Hive to run it.

**What this guarantees, and what it does not** (design run-spec r4.2, XG's choice A).
On a Hive the agent runs as the same OS user as the daemon and can run any command, so
no file the daemon reads is out of its reach: this module is not a boundary against an
agent that sets out to attack it (that needs the agent under its own OS user, a
separate design). What it does guarantee:
- **no daemon secret reaches a command git starts**: every git command here (and the
  turn-end ones in core/task_repos and core/hive_bundle, through ``git_env``) runs with
  a minimal environment;
- **content a repository carries never runs**: hooks off, the global, system and
  attributes/ignore files off, the config keys that start a command fixed on the command
  line (credential helper, askpass, ssh command, proxy, upload-pack, alternate refs,
  fsmonitor, a log's signature check), and only the https, ssh and file transports allowed (no remote helper);
- **a tampered mirror is not trusted**: its config is rewritten from the URL before each
  fetch, and one with a ``commondir``, ``gitdir`` or ``alternates`` file, or a link, is
  refused; a task's clone is made and checked out in the daemon's staging directory and
  moved into the workspace only when done; the Host's bundle is copied out of the
  workspace before git opens it.
One file lock per mirror serializes its fetches and the clones made from it.

Every failure is one of the fixed ``ERR_*`` texts, after the repository's name when it
is about one; a half-made workspace is removed (only ``Hive/work/<work_id>/`` and the
directory its link names, ``Outputs/<work_id>/`` and the order's files).

- ``prepare(workspace, work_id, repos, checks)`` — the order (with the task's checks
                                         when sent); raises WorkError. Blocking (git).
- ``checks_record(workspace, work_id)``  — the lines scripts/task_checks recorded.
- ``claim(work_id)``                     — the one session start an order takes.
- ``bind(workspace, work_id, session_id)`` — record the session that runs the order.
- ``mark_start_failed(workspace, work_id, reason)`` — the start that claimed the order
                                         failed before it named a session
                                         (``start_refusal`` words the reason).
- ``task_session_env(workspace, session_id, work_id)`` — the CLI environment of the
                                         order's session: its Bash commands run with
                                         what scripts/task_checks setup collected.
- ``load(workspace, work_id)``           — the order, or None.
- ``order_dir(workspace, work_id)`` / ``work_path(workspace, rel)`` / ``wire_rel(workspace, path)``
                                         — where an order's files really are (above).
- ``latest_worktree(workspace, url)``    — the newest order's clone of a repository.
- ``forget_incoming(url, sha)``           — drop the mirror's ref to one command's commit.
- ``release(workspace, work_id, busy, end_runs)`` — end the session's pipeline runs, then
                                         remove the workspace (logged, with how many files
                                         its outputs directory held), then the Hive's
                                         scratch when it was the last order
                                         (``clear_scratch``); WorkError while ``busy`` or
                                         when a run could not be ended.
- ``order_of_session(workspace, session_id)`` — the order a session runs, or None.
- ``outputs_files(workspace, work_id)``  — the regular files of ``Outputs/<work_id>/``,
                                         never through a link (core/hive_files returns them).
- ``sweep(workspace, busy, end_runs=)``  — release orders idle for RETENTION_DAYS.
- ``clear_scratch(workspace)`` / ``clear_scratch_soon(workspace)`` — once the Hive holds no order: what its tasks
                                         wrote outside their orders (the container's
                                         /tmp, the unowned entries of the hive-work and
                                         run worktree roots); ``release`` and ``sweep``
                                         call it, and the reclaim route before its
                                         providers (routers/hive_brains).
"""
from __future__ import annotations

import json
import logging
import os
import re
import shutil
import stat
import subprocess
import threading
import time
from pathlib import Path
from typing import Any, Callable, Optional

from core import process_group

logger = logging.getLogger(__name__)

WORK_ROOT = ("Hive", "work")
OUTPUTS_ROOT = "Outputs"
WORK_ID_RE = re.compile(r"so_[0-9a-f]{12}")
NAME_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,99}")
ACCESS = ("read", "write")
BRANCH_PREFIX = "hive/"
#: an order no one released is removed once nothing in it changed for this long
RETENTION_DAYS = 30
#: hang guards: a clone or fetch over the network, and a local git command
NET_TIMEOUT_S = 900
LOCAL_TIMEOUT_S = 120

#: one clear of the Hive's scratch at a time (``clear_scratch``), and the work orders
#: ``prepare`` is making now: a clear waits for none and runs while none is
_CLEAR_LOCK = threading.Lock()
_PREPARING = 0

ERR_BAD_ORDER = "the work order is not valid"
ERR_EXISTS = "this work order was prepared already"
ERR_PATH = "the workspace path is not a plain directory"
ERR_MIRROR = "the repository's mirror is not one this Hive made"
ERR_CLONE = "the repository could not be cloned"
ERR_FETCH = "the repository could not be fetched"
ERR_BUNDLE = "the Host's bundle could not be fetched"
ERR_NO_COMMIT = "the commit is not in the repository"
ERR_NO_REF = "the branch is not among the repository's remote branches"
ERR_WORKTREE = "the task's copy of the repository could not be made"
ERR_BUSY = "the session that runs this work order is still running"
ERR_WRITE = "the workspace could not be written"
ERR_RUNS = "the task's pipeline runs could not be ended"
ERR_CHECKS = "a detached check of the task could not be ended"
ERRORS = (ERR_BAD_ORDER, ERR_EXISTS, ERR_PATH, ERR_MIRROR, ERR_CLONE, ERR_FETCH, ERR_BUNDLE,
          ERR_NO_COMMIT, ERR_NO_REF, ERR_WORKTREE, ERR_BUSY, ERR_WRITE, ERR_RUNS, ERR_CHECKS)

_SHA_RE = re.compile(r"[0-9a-f]{40,64}")
#: the only variables a git command here sees (module doc)
_ENV_KEEP = ("PATH", "HOME", "USER", "LANG", "TMPDIR", "SSH_AUTH_SOCK")
_GIT_ENV = {"GIT_TERMINAL_PROMPT": "0", "GIT_CONFIG_NOSYSTEM": "1", "GIT_ATTR_NOSYSTEM": "1",
            "GIT_ASKPASS": "", "SSH_ASKPASS": "", "LC_ALL": "C"}
#: the global config the daemon's git reads: none (module doc); a test points it at its own
GLOBAL_CONFIG = os.devnull
#: what every git command here runs with (module doc); the ssh command is ``_ssh_opt``
GIT_SAFE_OPTS = ("-c", "core.hooksPath=" + os.devnull, "-c", "core.fsmonitor=false",
                 "-c", "core.attributesFile=" + os.devnull, "-c", "core.excludesFile=" + os.devnull,
                 "-c", "credential.helper=", "-c", "core.askPass=", "-c", "core.gitProxy=",
                 "-c", "core.alternateRefsCommand=", "-c", "remote.origin.uploadpack=git-upload-pack",
                 "-c", "protocol.allow=never", "-c", "protocol.https.allow=always",
                 "-c", "protocol.ssh.allow=always", "-c", "protocol.file.allow=always",
                 "-c", "submodule.recurse=false", "-c", "gc.auto=0", "-c", "maintenance.auto=false",
                 # a log would start the signature program the repository's config names
                 "-c", "log.showSignature=false")


def git_env() -> dict[str, str]:
    """The environment of a git command the daemon runs in a Hive's repositories: the
    variables in ``_ENV_KEEP`` only, global and system config off (module doc)."""
    env = {k: os.environ[k] for k in _ENV_KEEP if k in os.environ}
    env.update(_GIT_ENV, GIT_CONFIG_GLOBAL=GLOBAL_CONFIG)
    return env


def _ssh_opt() -> tuple[str, str]:
    import shlex
    known = _state() / "known_hosts"
    return ("-c", "core.sshCommand=ssh -F /dev/null -o BatchMode=yes -o StrictHostKeyChecking=accept-new "
            f"-o UserKnownHostsFile={shlex.quote(str(known))}")


class WorkError(ValueError):
    """The order is not prepared (or not released); the message is safe to return."""


def _state() -> Path:
    from config import get_app_data_dir
    return Path(get_app_data_dir()) / "hive"


def work_dir(workspace: Path, work_id: str) -> Path:
    if not WORK_ID_RE.fullmatch(work_id or ""):
        raise WorkError(ERR_BAD_ORDER)
    return Path(workspace).joinpath(*WORK_ROOT, work_id)


def repo_rel(work_id: str, name: str) -> str:
    """``Hive/work/<work_id>/repos/<name>``: where a repository of the order is worked on."""
    return "/".join((*WORK_ROOT, work_id, "repos", name))


def hive_root() -> Optional[Path]:
    """Where new orders' directories live (core/worktree_base ``hive_root``), or None:
    orders are then made in the workspace (module doc)."""
    from core.worktree_base import hive_root as root
    return root()


def _sound_home(p: Path, work_id: str) -> bool:
    """Whether *p* can be the directory ``prepare`` made for *work_id* in a hive-work
    root, judged from the path itself and never from the pointer in effect now (a
    session can rewrite that file, and a root switches only at a daemon start): an
    absolute path written as it resolves (no link on it), ``<base>/hive-work/<work_id>``,
    a folder, and its base one core/worktree_base ``refusal`` accepts for that root (no
    hidden folder, not in a git repository, the SwarmWS or the app data dir, and the
    hive-work root holding SwarmAI's root marker)."""
    from core import worktree_base as wb
    try:
        text = str(p)
        if not os.path.isabs(text) or os.path.normpath(text) != text or os.path.realpath(text) != text:
            return False
        if p.name != work_id or p.parent.name != wb.HIVE_DIR or not p.is_dir():
            return False
        # the base's rules include its hive-work root's: it holds SwarmAI's marker
        return wb.refusal(str(p.parent.parent), require_exists=False, subs=(wb.HIVE_DIR,)) is None
    except (OSError, ValueError):
        return False


def _linked(ws: Path, work_id: str) -> Optional[Path]:
    """The directory ``Hive/work/<work_id>`` of *ws* links to when it is the one
    ``prepare`` made: the link's text is the ``home`` the order records (before the order
    is written, while ``prepare`` runs, there is none to compare), a ``_sound_home``, and
    no link lies on ``Hive/work``. Else None. Never follows any other link."""
    if not WORK_ID_RE.fullmatch(work_id or "") or not _plain(ws, "/".join(WORK_ROOT)):
        return None
    try:
        text = os.readlink(ws.joinpath(*WORK_ROOT, work_id))
    except OSError:
        return None
    order = load(ws, work_id)
    if order is not None and order.get("home") != text:
        return None
    want = Path(text)
    return want if _sound_home(want, work_id) else None


def order_dir(workspace: Path, work_id: str) -> Optional[Path]:
    """The order's directory as it really is: the one ``Hive/work/<work_id>`` links to
    (``_linked``), or ``Hive/work/<work_id>`` itself when no component of it is a link
    (an order made in the workspace, which may not exist yet). None when it is a link
    ``prepare`` did not make, or a link lies on ``Hive/work``."""
    ws = Path(workspace)
    if not WORK_ID_RE.fullmatch(work_id or ""):
        return None
    d = ws.joinpath(*WORK_ROOT, work_id)
    if d.is_symlink():
        return _linked(ws, work_id)
    return d if _plain(ws, "/".join((*WORK_ROOT, work_id))) else None


def work_path(workspace: Path, rel: str) -> Optional[Path]:
    """The real path of the workspace-relative *rel*: inside an order's directory
    (``Hive/work/<work_id>/...``) the rest of it below ``order_dir``, elsewhere
    ``<workspace>/<rel>``; None when a link other than an order's own lies on the way
    (a component that does not exist yet is no link, as in ``_plain``)."""
    ws = Path(workspace)
    if not isinstance(rel, str) or not rel:
        return None
    parts = rel.split("/")
    if len(parts) >= 3 and tuple(parts[:2]) == WORK_ROOT and WORK_ID_RE.fullmatch(parts[2]):
        d = order_dir(ws, parts[2])
        rest = "/".join(parts[3:])
        if d is None or (rest and not _plain(d, rest)):
            return None
        return d / rest if rest else d
    return ws / rel if _plain(ws, rel) else None


def wire_rel(workspace: Path, path: Any) -> Optional[str]:
    """The workspace-relative name of *path* (by whatever name it is given, through a
    link or as it really is): its real path below the workspace's, or, below an order's
    directory in a hive-work root (``<base>/hive-work/<work_id>``),
    ``Hive/work/<work_id>/...`` when that order's link names that directory
    (``_linked``). None otherwise, also for a path that does not resolve."""
    from core.worktree_base import HIVE_DIR
    ws = Path(workspace)
    try:
        real = Path(os.path.realpath(str(path)))
        top = os.path.realpath(str(ws))
    except (TypeError, ValueError, OSError):
        return None
    try:
        parts = real.relative_to(top).parts
        return "/".join(parts) if parts else None
    except ValueError:
        pass
    parts = real.parts
    for i in range(1, len(parts) - 1):
        if parts[i] == HIVE_DIR and WORK_ID_RE.fullmatch(parts[i + 1]) \
                and _linked(ws, parts[i + 1]) == Path(*parts[:i + 2]):
            return "/".join((*WORK_ROOT, *parts[i + 1:]))
    return None


def outputs_rel(work_id: str) -> str:
    return f"{OUTPUTS_ROOT}/{work_id}"


def branch(work_id: str) -> str:
    return BRANCH_PREFIX + work_id


def _order_path(work_id: str, suffix: str = ".json") -> Path:
    if not WORK_ID_RE.fullmatch(work_id or ""):
        raise WorkError(ERR_BAD_ORDER)
    return _state() / "orders" / f"{work_id}{suffix}"


def _git(cwd: Optional[Path], *args: str, timeout: int = LOCAL_TIMEOUT_S,
         env: Optional[dict[str, str]] = None) -> Optional[subprocess.CompletedProcess]:
    """*env*: variables added to ``git_env`` (scripts/task_checks gives ``GIT_INDEX_FILE``);
    never one of its own, which are applied last and so always win."""
    try:
        return process_group.run(["git", *GIT_SAFE_OPTS, *_ssh_opt(), *args], cwd=str(cwd) if cwd else None,
                              env={**(env or {}), **git_env()},
                              capture_output=True, timeout=timeout, check=False, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return None


def _ok(p: Optional[subprocess.CompletedProcess]) -> bool:
    return p is not None and p.returncode == 0


def _is_dir(p: Optional[Path]) -> bool:
    return p is not None and p.is_dir()


def _plain(root: Path, rel: str) -> bool:
    """No component of ``root/rel`` that exists is a link."""
    p = root
    for part in rel.split("/"):
        p = p / part
        if p.is_symlink():
            return False
    return True


def _mirror_rel(url: str) -> str:
    from core import task_repos
    return task_repos.repo_dir(url).split("/", 2)[2] + ".git"        # <host>/<owner>/<name>.git


def _mirror_sound(m: Path) -> bool:
    """A bare repository this module made: a plain ``config``, ``objects``, ``refs`` and
    ``HEAD``, and none of the files that point git at another repository."""
    if not m.is_dir() or m.is_symlink():
        return False
    for name in ("config", "objects", "refs", "HEAD"):
        if (m / name).is_symlink() or not (m / name).exists():
            return False
    return not any((m / x).exists() or (m / x).is_symlink()
                   for x in ("commondir", "gitdir", "objects/info/alternates", "objects/info/http-alternates"))


def _write_mirror_config(m: Path, url: str) -> None:
    """The mirror's config from the URL alone (an earlier one, whoever wrote it, is not
    read), keeping its object format."""
    cfg = m / "config"
    fmt = "sha1"
    try:
        if cfg.is_file() and not cfg.is_symlink() and re.search(
                r"(?im)^\s*objectformat\s*=\s*sha256\s*$", cfg.read_text(encoding="utf-8", errors="replace")):
            fmt = "sha256"
    except OSError:
        pass
    lines = ["[core]", f"\trepositoryformatversion = {1 if fmt == 'sha256' else 0}", "\tbare = true"]
    if fmt == "sha256":
        lines += ["[extensions]", "\tobjectformat = sha256"]
    lines += ['[remote "origin"]', f"\turl = {url}", "\tfetch = +refs/heads/*:refs/remotes/origin/*"]
    tmp = m / f".config.{os.getpid()}.{time.monotonic_ns()}"
    fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")
    os.replace(tmp, cfg)


def _copy_bundle(ws: Path, sha: str) -> Optional[Path]:
    """The Host's bundle copied (without following a link) to the daemon's staging
    directory, so what git opens is the file that was checked; None when there is none."""
    from core.hive_repo_inbox import bundle_rel
    rel = bundle_rel(sha)
    if not _plain(ws, rel):
        return None
    try:
        fd = os.open(str(ws / rel), os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0))
    except OSError:
        return None
    try:
        import stat as _stat
        if not _stat.S_ISREG(os.fstat(fd).st_mode):
            return None
        out = _state() / "staging" / f"{sha}.{os.getpid()}.{time.monotonic_ns()}.bundle"
        out.parent.mkdir(parents=True, exist_ok=True)
        with open(fd, "rb", closefd=False) as src, open(out, "xb") as dst:
            shutil.copyfileobj(src, dst)
        return out
    finally:
        os.close(fd)


def _ensure_mirror(ws: Path, r: dict[str, Any]) -> Path:
    bundle = _copy_bundle(ws, r["sha"]) if r.get("sha") else None
    try:
        return _ensure_mirror_from(ws, r, bundle)
    finally:
        if bundle is not None:
            bundle.unlink(missing_ok=True)


def _ensure_mirror_from(ws: Path, r: dict[str, Any], bundle: Optional[Path]) -> Path:
    """The mirror of *r*, cloned or fetched, with the Host's bundle (copied out of the
    workspace, ``_copy_bundle``) fetched; the commit the task starts from is set on
    ``r["sha"]``. Call under its lock."""
    rel = _mirror_rel(r["url"])
    if not _plain(_state(), "mirrors/" + rel):
        raise WorkError(ERR_MIRROR)
    m = _state() / "mirrors" / rel
    has_bundle = bundle is not None
    if not m.exists():
        m.parent.mkdir(parents=True, exist_ok=True)
        tmp = m.parent / f".{m.name}.cloning"
        shutil.rmtree(tmp, ignore_errors=True)
        cloned = _ok(_git(None, "clone", "--bare", "--no-tags", "--", r["url"], str(tmp),
                          timeout=NET_TIMEOUT_S))
        if not cloned and has_bundle:
            # the remote is out of reach: a whole-branch bundle (the host sends one when
            # its checkout tracks no remote branch) is a repository of its own
            shutil.rmtree(tmp, ignore_errors=True)
            cloned = _ok(_git(None, "clone", "--bare", "--no-tags", "--", str(bundle), str(tmp),
                              timeout=NET_TIMEOUT_S))
        if not cloned or not _mirror_sound(tmp):
            shutil.rmtree(tmp, ignore_errors=True)
            raise WorkError(ERR_CLONE)
        _write_mirror_config(tmp, r["url"])
        os.replace(tmp, m)
    if not _mirror_sound(m):
        raise WorkError(ERR_MIRROR)
    _write_mirror_config(m, r["url"])
    fetched = _ok(_git(m, "fetch", "--prune", "--no-tags", "origin", timeout=NET_TIMEOUT_S))
    if r.get("sha"):
        if has_bundle and not _ok(_git(m, "fetch", "--no-tags", str(bundle),
                                       f"+HEAD:refs/swarm/incoming/{r['sha']}", timeout=NET_TIMEOUT_S)):
            raise WorkError(ERR_BUNDLE)
        if not _ok(_git(m, "cat-file", "-e", f"{r['sha']}^{{commit}}")):
            # the commit is what matters; an unreachable remote is the reason when it is missing
            raise WorkError(ERR_NO_COMMIT if fetched else ERR_FETCH)
    else:
        if not fetched:
            raise WorkError(ERR_FETCH)
        if not r.get("ref"):
            _git(m, "remote", "set-head", "origin", "--auto", timeout=NET_TIMEOUT_S)
        ref = f"refs/remotes/origin/{r['ref']}" if r.get("ref") else "refs/remotes/origin/HEAD"
        p = _git(m, "rev-parse", "--verify", "--quiet", ref + "^{commit}")
        sha = p.stdout.decode().strip() if _ok(p) else ""
        if not _SHA_RE.fullmatch(sha):
            raise WorkError(ERR_NO_REF)
        r["sha"] = sha
    return m


def _task_clone(m: Path, r: dict[str, Any], ws: Path, work_id: str) -> None:
    """The task's own clone of the mirror at ``r["sha"]``: on ``hive/<work_id>`` when
    writable, detached when read-only; its origin is the repository's URL and its
    remote-tracking branches are the mirror's. Made and checked out in the daemon's
    staging directory, then moved to where ``repo_rel`` really is (``work_path``: a path
    with a link on it other than the order's own is refused), and checked again there."""
    stage = _state() / "staging" / work_id / r["name"]
    shutil.rmtree(stage, ignore_errors=True)
    stage.parent.mkdir(parents=True, exist_ok=True)
    try:
        _clone_into(m, r, stage, work_id)
        rel = repo_rel(work_id, r["name"])
        dest = work_path(ws, rel)
        if dest is None or dest.exists() or dest.is_symlink():
            raise WorkError(ERR_PATH)
        _move(stage, dest)
        if dest.is_symlink() or work_path(ws, rel) != dest:
            raise WorkError(ERR_PATH)
    finally:
        shutil.rmtree(stage, ignore_errors=True)


def _move(src: Path, dest: Path) -> None:
    """``os.rename``; when *dest* is on another file system (the hive-work root on a
    volume of its own), a copy that keeps links as links, then the source is removed by
    the caller."""
    import errno
    try:
        os.rename(src, dest)
    except OSError as exc:
        if exc.errno != errno.EXDEV:
            raise
        shutil.copytree(src, dest, symlinks=True)


def _clone_into(m: Path, r: dict[str, Any], target: Path, work_id: str, detached: bool = False) -> None:
    """A writable clone also gets a commit identity in its config: the order's ``author``
    for the repository (the identity the Host's own checkout of it commits with,
    core/git_identity ``checkout_identity``), so the task's commits are the person's and
    a delivery made from here (a review the repository's own command sends) carries no
    product identity; SwarmAI's own (``SWARM_IDENTITY``) when the order names none (no
    checkout on the Host, a Host older than this field, or the repository's ``[landing]
    author`` is ``swarm``). Without one the agent's ``git commit`` (and a pipeline landing
    that uses the repository's own identity) would fail or borrow the machine's. The Host
    lands returned work under its own author either way (``hive_return``). *detached*: check the
    commit out detached even when writable (``base_clone``: its source, the task's clone,
    already has the task's branch, which the clone takes along)."""
    if not _ok(_git(None, "clone", "--no-checkout", "--no-tags", "--reference", str(m), "--",
                    str(m), str(target))):
        raise WorkError(ERR_WORKTREE)
    from core.repo_pipeline_config import SWARM_IDENTITY
    author = r.get("author") if isinstance(r.get("author"), dict) else None
    name, email = (author["name"], author["email"]) if author else SWARM_IDENTITY
    ident = [("config", "user.name", name),
             ("config", "user.email", email)] if r["access"] == "write" else []
    steps = [*ident,
             ("remote", "set-url", "origin", r["url"]),
             ("fetch", "--no-tags", "--quiet", str(m), "+refs/remotes/origin/*:refs/remotes/origin/*"),
             ("checkout", "-q", "-b", branch(work_id), r["sha"]) if r["access"] == "write" and not detached
             else ("checkout", "-q", "--detach", r["sha"])]
    for args in steps:
        if not _ok(_git(target, *args)):
            raise WorkError(ERR_WORKTREE)


def _parse(work_id: str, repos: Any) -> list[dict[str, Any]]:
    from core import task_repos
    if not WORK_ID_RE.fullmatch(work_id or "") or not isinstance(repos, list):
        raise WorkError(ERR_BAD_ORDER)
    try:
        declared = task_repos.parse([{k: v for k, v in r.items() if k in ("url", "ref", "sha")}
                                     for r in repos if isinstance(r, dict)])
    except task_repos.TaskRepoError:
        raise WorkError(ERR_BAD_ORDER) from None
    if len(declared) != len(repos):
        raise WorkError(ERR_BAD_ORDER)               # a malformed or repeated entry
    out, names = [], set()
    for r, d in zip(repos, declared):
        name, access, base = r.get("name"), r.get("access"), r.get("base")
        if not isinstance(name, str) or not NAME_RE.fullmatch(name) or name in names or access not in ACCESS:
            raise WorkError(ERR_BAD_ORDER)
        if base is not None and not (isinstance(base, str) and _SHA_RE.fullmatch(base) and d.get("sha")):
            raise WorkError(ERR_BAD_ORDER)               # a base goes with the round's own start
        try:
            contract = task_repos.contract_value(r.get("contract"))
            author = task_repos.author_value(r.get("author"))
        except task_repos.TaskRepoError:
            raise WorkError(ERR_BAD_ORDER) from None
        names.add(name)
        # ``base``: the commit the run started from when this round starts elsewhere (an
        # Elastic Workers correction round starts at the previous round's tip): where the
        # round's commits count from (core/task_repos) and ``base_clone`` runs a failed
        # check again
        # ``contract``: the binding's delivery contract as the Host sent it, for this Hive's
        # build workspace provider (core/build_workspace ``ensure_task``); never read here
        # ``in_place``: a writable clone of a task that returns no commits, delivered from
        # here by the repository's own command (core/task_spec ``delivers_in_place``); SHIP
        # here passes over it (core/ship_ledger ``_hive_orders``)
        # ``author``: the identity a writable clone commits as (``_clone_into``)
        out.append({"name": name, "url": d["url"], "ref": d["ref"], "sha": d.get("sha"), "access": access,
                    **({"base": base} if base else {}), **({"contract": contract} if contract is not None else {}),
                    **({"author": author} if author is not None and access == "write" else {}),
                    **({"in_place": True} if access == "write" and r.get("in_place") is True else {})})
    return out


def _rm_tree(root: Path, rel: str) -> None:
    """Remove ``root/rel`` when no component of it is a link (a link is never followed)."""
    if _plain(root, rel) and (root / rel).exists():
        shutil.rmtree(root / rel, ignore_errors=True)


def _unlink(p: Path) -> None:
    try:
        p.unlink()
    except OSError:
        pass


def _remove(ws: Path, work_id: str) -> None:
    """Remove this order's directories and its files (with its python venv in the replay
    user's shared location, where hive/bin/task-tools makes it on a Hive); nothing else.

    Its directory in a hive-work root first, wherever it was made: the ``home`` the order
    records (only when it is a ``_sound_home``) and ``<hive root in effect>/<work_id>``
    (when no link is on it; one that is a link is removed itself), never through a link;
    what the order's link names is never followed. Then ``Hive/work/<work_id>``: the link, removed and never followed, or the
    order's directory in the workspace. A stop between the two leaves a link to nothing,
    which the next release removes. While the recorded home is still there (it could
    not be removed), the order's files stay, so a later release or sweep tries again.
    Then the code graph of every clone that is gone is deleted
    (``code_intel.local_roots.prune_hive_graphs``): each order's clone has its own.

    Before anything is removed, every detached check call of the order that still runs
    is ended (core/task_check_calls ``end_all``: scripts/task_checks ``run --detach``),
    so a check that hangs ends with its task and never runs on in removed directories. A
    call that could not be ended removes nothing: WorkError(ERR_CHECKS), and the release
    or sweep is tried again later."""
    if WORK_ID_RE.fullmatch(work_id or "") and order_dir(ws, work_id) is not None:
        from core import task_check_calls
        ended = task_check_calls.end_all(checks_dir(ws, work_id), work_id)
        if ended:
            logger.info("hive_workspace: ended the detached check calls of %s: %s", work_id, ended)
        if any(v in task_check_calls.NOT_ENDED for v in ended.values()):
            logger.warning("hive_workspace: %s kept: a detached check call could not be ended (%s)",
                           work_id, ended)
            raise WorkError(ERR_CHECKS)
    rel = "/".join((*WORK_ROOT, work_id))
    lex = ws / rel
    order = load(ws, work_id)
    root = hive_root() if WORK_ID_RE.fullmatch(work_id or "") else None
    recorded = Path(order["home"]) if isinstance((order or {}).get("home"), str) else None
    homes = [recorded] if recorded is not None else []
    if root is not None:
        homes.append(root / work_id)
    for home in dict.fromkeys(homes):
        if root is not None and home == root / work_id:
            if home.is_symlink():
                _unlink(home)                      # the root's own entry: never followed
            else:
                _rm_tree(root, work_id)
        elif _sound_home(home, work_id):
            shutil.rmtree(home, ignore_errors=True)
    if lex.is_symlink():
        if _plain(ws, "/".join(WORK_ROOT)):
            _unlink(lex)
    else:
        _rm_tree(ws, rel)
    _rm_tree(ws, outputs_rel(work_id))
    from core.feature_map.replay_user import shared_dir
    shared = shared_dir()
    if shared is not None and WORK_ID_RE.fullmatch(work_id):
        _rm_tree(shared, f"work/{work_id}")
    try:
        # the code graph of a removed clone (bindings/hive/, keyed by the clone's path)
        # describes nothing any more: removed with it (core/code_intel/local_roots)
        from core.code_intel.local_roots import prune_hive_graphs
        prune_hive_graphs()
    except Exception as exc:  # noqa: BLE001 -- a graph left behind is pruned next time
        logger.warning("hive_workspace: code graphs not pruned (%s)", type(exc).__name__)
    if recorded is not None and _sound_home(recorded, work_id):
        return                                     # still there: the order is kept to try again
    for suffix in (".json", ".claim", ".claim.lock"):
        try:
            _order_path(work_id, suffix).unlink(missing_ok=True)
        except OSError:
            pass


def _write_order(order: dict[str, Any]) -> None:
    f = _order_path(order["work_id"])
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.parent / f".{f.name}.{os.getpid()}.{time.monotonic_ns()}.tmp"
    fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(json.dumps(order, indent=1))
    os.replace(tmp, f)


class _MirrorLock:
    """One exclusive lock per mirror, across threads too (flock on its own fd)."""

    def __init__(self, url: str) -> None:
        import hashlib
        self.path = _state() / "locks" / (hashlib.sha256(_mirror_rel(url).encode()).hexdigest()[:16] + ".lock")

    def __enter__(self):
        from utils.file_lock import flock_exclusive
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(str(self.path), os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0), 0o600)
        self.f = os.fdopen(fd, "a+")
        flock_exclusive(self.f)
        return self

    def __exit__(self, *exc):
        from utils.file_lock import flock_unlock
        try:
            flock_unlock(self.f)
        finally:
            self.f.close()


#: bounds of a work order's checks (core/swarm_out ``work_checks``): a Project Agent
#: declares a handful of setup lines and checks, each a CI step
MAX_CHECK_ITEMS = 50
MAX_CHECK_COMMAND = 8000
CHECK_ID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,99}")


def _parse_checks(checks: Any, repo_names: set[str]) -> Optional[dict[str, list[dict[str, str]]]]:
    """The order's setup and checks (scripts/task_checks runs them), or None when the
    Host sent none. Each names a repository of this order and a plain directory inside
    it; a check has an id of its own. Anything else refuses the whole order: a command is
    never run somewhere the order did not name."""
    if checks is None:
        return None
    if not isinstance(checks, dict) or set(checks) - {"setup", "validations"}:
        raise WorkError(ERR_BAD_ORDER)
    out: dict[str, list[dict[str, str]]] = {"setup": [], "validations": []}
    ids: set[str] = set()
    for kind in ("setup", "validations"):
        items = checks.get(kind) or []
        if not isinstance(items, list) or len(items) > MAX_CHECK_ITEMS:
            raise WorkError(ERR_BAD_ORDER)
        for it in items:
            if not isinstance(it, dict):
                raise WorkError(ERR_BAD_ORDER)
            cmd, repo, cwd = it.get("command"), it.get("repo"), it.get("cwd") or ""
            if not (isinstance(cmd, str) and cmd.strip() and len(cmd) <= MAX_CHECK_COMMAND
                    and "\x00" not in cmd and isinstance(repo, str) and repo in repo_names
                    and isinstance(cwd, str) and _plain_rel(cwd)):
                raise WorkError(ERR_BAD_ORDER)
            row = {"command": cmd, "repo": repo, "cwd": cwd}
            if kind == "validations":
                cid = it.get("id")
                if not isinstance(cid, str) or not CHECK_ID_RE.fullmatch(cid) or cid in ids:
                    raise WorkError(ERR_BAD_ORDER)
                ids.add(cid)
                row = {"id": cid, **row}
            out[kind].append(row)
    return out


def _plain_rel(rel: str) -> bool:
    """A relative directory with no empty, ``.`` or ``..`` part ("" is the repository
    itself)."""
    if rel == "":
        return True
    if rel.startswith("/") or "\\" in rel or "\x00" in rel:
        return False
    return all(part not in ("", ".", "..") for part in rel.split("/"))


def prepare(workspace: Path, work_id: str, repos: Any, checks: Any = None,
            for_exec: bool = False) -> dict[str, Any]:
    """Make the work order real (module doc); the order as recorded. ``checks``: the
    task's setup and checks by id (``_parse_checks``), kept in the order for
    scripts/task_checks. ``for_exec``: the order is one command's (core/hive_exec), marked
    ``exec``: it is no task's workspace (``latest_worktree`` passes over it). A clear of the Hive's scratch that runs is waited for, and none
    starts while this runs (``clear_scratch``): an order opening is never raced by one."""
    global _PREPARING
    with _CLEAR_LOCK:                              # waits for a clear that runs (``clear_scratch``)
        _PREPARING += 1
    try:
        return _prepare(workspace, work_id, repos, checks, for_exec)
    finally:
        with _CLEAR_LOCK:
            _PREPARING -= 1


def _prepare(workspace: Path, work_id: str, repos: Any, checks: Any, for_exec: bool) -> dict[str, Any]:
    ws = Path(workspace)
    items = _parse(work_id, repos)
    order_checks = _parse_checks(checks, {r["name"] for r in items})
    d = work_dir(ws, work_id)
    if not (_plain(ws, "/".join((*WORK_ROOT, work_id))) and _plain(ws, outputs_rel(work_id))):
        raise WorkError(ERR_PATH)
    root = hive_root()
    real = root / work_id if root is not None else None
    if d.exists() or (ws / outputs_rel(work_id)).exists() or _order_path(work_id).exists() \
            or (real is not None and (os.path.lexists(real))):
        raise WorkError(ERR_EXISTS)
    try:
        if real is not None:
            # the order's directory in the hive-work root, the link in the workspace
            # (module doc); its clones are moved there (``_task_clone``)
            (real / "repos").mkdir(parents=True)
            d.parent.mkdir(parents=True, exist_ok=True)
            os.symlink(str(real), str(d))
            if order_dir(ws, work_id) != real:
                raise WorkError(ERR_PATH)
        else:
            (d / "repos").mkdir(parents=True)
        (ws / outputs_rel(work_id)).mkdir(parents=True)
        listed = []
        for r in items:
            try:
                with _MirrorLock(r["url"]):
                    m = _ensure_mirror(ws, r)
                    _task_clone(m, r, ws, work_id)
            except WorkError as e:
                raise WorkError(f"{r['name']}: {e}") from None
            listed.append({**r, "dir": repo_rel(work_id, r["name"]),
                           "branch": branch(work_id) if r["access"] == "write" else None})
        order = {"work_id": work_id, "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                 "prepared_at": time.time(), "session_id": None, "repos": listed,
                 "outputs": outputs_rel(work_id), "upstream_command": True,
                 **({"exec": True} if for_exec else {})}
        if order_checks is not None:
            order["checks"] = order_checks
        if real is not None:
            # where the order's directory was made: what its link must name (``_linked``)
            # and what release removes (``_remove``), whatever the pointer says later;
            # the Hive's own, so not in the reply to the Host
            order["home"] = str(real)
        _write_order(order)
        return {k: v for k, v in order.items() if k != "home"}
    except WorkError:
        _remove(ws, work_id)
        raise
    except Exception as exc:  # noqa: BLE001 — any other failure: the fixed text, nothing left
        logger.warning("hive_workspace: preparing %s failed (%s)", work_id, type(exc).__name__)
        _remove(ws, work_id)
        raise WorkError(ERR_WRITE) from None


#: where scripts/task_checks keeps a task's check record and logs: inside the task's
#: own work directory, so the release removes them with it
CHECKS_DIR = "checks"
CHECKS_FILE = "checks.jsonl"
#: lines of a check record read back (``checks_record``)
MAX_RECORD_LINES = 500


def checks_dir(workspace: Path, work_id: str) -> Path:
    """``Hive/work/<work_id>/checks`` of *workspace*, by that name (through the order's
    link when it has one: the paths scripts/task_checks records are relative to the
    workspace); ``order_dir`` says whether it is the order's own."""
    return work_dir(workspace, work_id) / CHECKS_DIR


#: in the checks directory: the PATH entries and variables setup collected, as the shell
#: lines the order's session sources before each Bash command (scripts/task_checks writes
#: it with the checks' own ``env.json``)
AGENT_ENV_FILE = "agent-env.sh"
#: in the checks directory: what the order's session names in CLAUDE_ENV_FILE
#: (``task_session_env``)
SESSION_ENV_FILE = "session-env.sh"
#: the variable the Claude Code CLI reads a script from, which it runs in the shell of each
#: Bash command before the command (Claude Code 2.1.354, the CLI claude-agent-sdk 0.2.201
#: bundles, as measured first on 2.1.301: its session environment loader reads ``CLAUDE_ENV_FILE`` from the process
#: environment, a missing file is no script; the bash provider puts the script before
#: ``eval <command>``. Documented in Claude Code's settings, environment variables).
CLAUDE_ENV_FILE = "CLAUDE_ENV_FILE"
#: in the order's directory: the session's TMPDIR (``task_session_env``). A Hive's container
#: lives across tasks, so a task's temporary files in the container's /tmp (pytest's base
#: temp, an agent's scratch, one a killed process leaves) were removed by nothing; here they
#: go with the order (``release``). What an agent still writes to /tmp by its literal path
#: is cleared once the Hive holds no order (``clear_scratch``)
TMP_DIR = "tmp"
#: in the order's directory: the session's CARGO_TARGET_DIR (``task_session_env``), so cargo
#: builds of the order's clone and of its run worktrees land in the order and go with it
#: (an agent that picked its own target dir left 4-5 GB in /tmp or beside the worktrees)
CARGO_TARGET = "cargo-target"


def _shell_quote(text: str) -> str:
    return "'" + text.replace("'", "'\\''") + "'"


def task_session_env(workspace: Path, session_id: Optional[str],
                     work_id: Optional[str] = None) -> dict[str, str]:
    """The environment the CLI of a work order's session is started with:
    ``{CLAUDE_ENV_FILE: <checks>/session-env.sh, TMPDIR: <order>/tmp,
    CARGO_TARGET_DIR: <order>/cargo-target}``, or ``{}`` for any other session. Every
    process the session starts inherits them, so its temporary files and cargo's build
    output are removed with the order (``release``). Package caches (npm, pip, uv) keep
    their defaults: shared across tasks, they are the build tools' to reclaim
    (core/build_workspace), not scratch. On an AgentCore Hive the run's export name and
    bucket are blank there (``hive_agentcore.task_env``).

    *work_id*: the order the request that starts the session claimed (routers/chat);
    without it, the order ``bind`` recorded for *session_id* (a later start of the same
    session: a respawn, a daemon restart, a correction round). An order bound to another
    session gives ``{}``.

    The CLI reads the script once per session and keeps it, from its first Bash command
    on, which comes before the agent runs setup. So the file it names never changes:
    written here, it only sources ``agent-env.sh`` when that exists, and so each command
    reads what the latest setup wrote. Blocking (file reads and one write)."""
    ws = Path(workspace)
    if work_id is None:
        if not session_id:
            return {}
        work_id = next((w for w in _orders() if (load(ws, w) or {}).get("session_id") == session_id), None)
        if work_id is None:
            return {}
    order = load(ws, work_id)
    if order is None or order.get("session_id") not in (None, session_id):
        return {}
    d = work_path(ws, "/".join((*WORK_ROOT, work_id, CHECKS_DIR)))
    t = work_path(ws, "/".join((*WORK_ROOT, work_id, TMP_DIR)))
    if d is None or t is None:
        return {}
    try:
        d.mkdir(parents=True, exist_ok=True)
        t.mkdir(parents=True, exist_ok=True)
        agent = _shell_quote(str(d / AGENT_ENV_FILE))
        stub = d / SESSION_ENV_FILE
        tmp = d / f".{SESSION_ENV_FILE}.{os.getpid()}.{time.monotonic_ns()}.tmp"
        tmp.write_text(f"if [ -f {agent} ]; then . {agent}; fi\n", encoding="utf-8")
        os.replace(tmp, stub)
    except OSError as exc:
        logger.warning("hive_workspace: %s's session environment could not be written (%s)",
                       work_id, type(exc).__name__)
        return {}
    from core import hive_agentcore
    return {CLAUDE_ENV_FILE: str(stub), "TMPDIR": str(t), "CARGO_TARGET_DIR": str(t.parent / CARGO_TARGET),
            **hive_agentcore.task_env()}


#: why a base clone could not be made (``base_clone``), as scripts/task_checks records it
ERR_NO_BASE = "the work order names no commit this repository started from"
ERR_BASE_CLONE = "the base commit could not be checked out"


def base_clone(workspace: Path, order: dict[str, Any], name: str, target: Path,
               commit: Optional[str] = None) -> None:
    """A clone of the order's repository *name* at *commit* (scripts/task_checks: where the
    task's own commits count from now), else the commit the run started from (the
    order's ``base`` when it names one: a correction round that starts at an earlier
    round's tip, so a check that round broke is not red on base; else its ``sha``), in
    *target* (which must not exist), for scripts/task_checks to run
    a failed check on the base. Made from the task's own clone with the steps that made
    that clone (``_clone_into``: the same commit identity, origin URL and remote-tracking
    branches), so the only difference is the code; no network, no mirror. WorkError
    (``ERR_NO_BASE`` / ``ERR_BASE_CLONE``) when it cannot be made; *target* is then
    removed."""
    ws = Path(workspace)
    match = [r for r in order.get("repos") or [] if isinstance(r, dict) and r.get("name") == name]
    r = match[0] if match else None
    at = (commit or r.get("base") or r.get("sha")) if r is not None else None
    if r is None or not isinstance(at, str) or not _SHA_RE.fullmatch(at) \
            or not isinstance(r.get("url"), str) or r.get("access") not in ACCESS \
            or not isinstance(r.get("dir"), str) or work_path(ws, r["dir"]) is None:
        raise WorkError(ERR_NO_BASE)
    src = work_path(ws, r["dir"])
    if src is None or not src.is_dir() or target.exists():
        raise WorkError(ERR_BASE_CLONE)
    try:
        _clone_into(src, {**r, "sha": at}, target, order["work_id"], detached=True)
    except WorkError:
        shutil.rmtree(target, ignore_errors=True)
        raise WorkError(ERR_BASE_CLONE) from None


def checks_record(workspace: Path, work_id: str) -> list[dict[str, Any]]:
    """The check record scripts/task_checks wrote for the order (one JSON object per
    line), the last MAX_RECORD_LINES; [] when none was written. A line that does not read
    is skipped."""
    ws = Path(workspace)
    f = work_path(ws, "/".join((*WORK_ROOT, work_id, CHECKS_DIR, CHECKS_FILE)))
    if f is None or not f.is_file():
        return []
    out = []
    try:
        lines = f.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []
    for line in lines[-MAX_RECORD_LINES:]:
        try:
            x = json.loads(line)
        except ValueError:
            continue
        if isinstance(x, dict):
            out.append(x)
    return out


def order_for_repo(workspace: Path, root: Any) -> Optional[str]:
    """The id of the prepared work order with checks (scripts/task_checks) whose clone of
    a repository is *root* (``Hive/work/<work_id>/repos/<name>`` of *workspace*, by that
    name or by its real path, ``wire_rel``; listed in the order under that name), else None. How a pipeline run created on that clone
    knows it is a dispatched task's (core/run_protocol/next_step). Blocking (one read)."""
    ws = Path(workspace)
    name = wire_rel(ws, root)
    rel = tuple(name.split("/")) if name else ()
    if len(rel) != 5 or rel[:2] != WORK_ROOT or rel[3] != "repos" or not WORK_ID_RE.fullmatch(rel[2]):
        return None
    order = load(ws, rel[2])
    if order is None or not isinstance(order.get("checks"), dict):
        return None
    want = repo_rel(rel[2], rel[4])
    if not any(isinstance(r, dict) and r.get("name") == rel[4] and r.get("dir") == want
               for r in order.get("repos") or []):
        return None
    return rel[2]


def is_order_clone_place(root: Any) -> bool:
    """Whether *root* sits where a work order's clone sits, by the shape of its path alone
    (as given or as it really is): ``Hive/work/<work_id>/repos/<name>`` or
    ``hive-work/<work_id>/repos/<name>`` (a hive-work root, core/worktree_base). No link
    or order is read, so a missing link or an order already released still counts."""
    from core.worktree_base import HIVE_DIR
    try:
        given = Path(str(root))
        paths = (given.parts, Path(os.path.realpath(str(given))).parts)
    except (TypeError, ValueError, OSError):
        return False
    for parts in paths:
        if len(parts) >= 4 and parts[-2] == "repos" and WORK_ID_RE.fullmatch(parts[-3]) \
                and (parts[-4] == HIVE_DIR or (len(parts) >= 5 and tuple(parts[-5:-3]) == WORK_ROOT)):
            return True
    return False


def clone_contract(workspace: Path, root: Any) -> "tuple[bool, Optional[dict[str, Any]]]":
    """(whether *root* is a work order's clone by its place, ``is_order_clone_place``; the
    ``contract`` the order sent for it, read as ``Hive/work/<work_id>/repos/<name>`` of
    *workspace*, by that name or by its real path, ``wire_rel``, and listed in the order
    under that name, else None). The first is true also when the order is gone, its link
    is missing or it sent no contract: such a clone takes its contract from the order
    alone, never from a binding read on the Hive (core/build_workspace). Blocking (one
    read)."""
    ws = Path(workspace)
    place = is_order_clone_place(root)
    name = wire_rel(ws, root)
    rel = tuple(name.split("/")) if name else ()
    if len(rel) != 5 or rel[:2] != WORK_ROOT or rel[3] != "repos" or not WORK_ID_RE.fullmatch(rel[2]):
        return place, None
    order = load(ws, rel[2])
    want = repo_rel(rel[2], rel[4])
    for r in (order or {}).get("repos") or []:
        if isinstance(r, dict) and r.get("name") == rel[4] and r.get("dir") == want:
            return True, (r["contract"] if isinstance(r.get("contract"), dict) else None)
    return True, None


def contract_of_clone(workspace: Path, root: Any) -> Optional[dict[str, Any]]:
    """The ``contract`` the work order sent for the repository whose clone is *root*
    (``clone_contract``), else None: what a pipeline run created on that clone gives its
    build workspace provider (core/build_workspace). Blocking (one read)."""
    return clone_contract(workspace, root)[1]


def order_ids() -> list[str]:
    """The ids of the work orders this Hive holds now (prepared, not released)."""
    return _orders()


def load(workspace: Path, work_id: str) -> Optional[dict[str, Any]]:
    """The prepared order, or None when there is none (or it does not read)."""
    try:
        f = _order_path(work_id)
    except WorkError:
        return None
    if f.is_symlink() or not f.is_file():
        return None
    try:
        order = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return order if isinstance(order, dict) and order.get("work_id") == work_id else None


def order_state(workspace: Path, work_id: str) -> dict[str, Any]:
    """What the Host may ask about one of its orders (GET /api/hive/work/{id}): whether
    it exists, whether a session start took it (``claimed``), the session it named, and
    why that start failed before the session was named (``start_failed``, the reason
    ``mark_start_failed`` kept, else None). The Host asks for a dispatch that never
    learned its session id: claimed with a session, it follows that session; no order, or
    one never claimed, means the task never started; claimed with ``start_failed``, the
    start was refused and nothing ran (design 2026-11-01-brain-to-hive-zero-touch §2
    item 8)."""
    order = load(workspace, work_id)
    if order is None:
        return {"exists": False, "claimed": False, "session_id": None, "start_failed": None}
    try:
        claimed = _order_path(work_id, ".claim").is_file() and not _claim_abandoned(work_id, order)
    except WorkError:
        claimed = False
    sid = order.get("session_id")
    return {"exists": True, "claimed": claimed, "session_id": sid if isinstance(sid, str) else None,
            "start_failed": start_failed_of(order)}


#: the longest reason a failed session start is kept and shown with
START_REASON_MAX = 300
#: the fixed words every start refusal's reason begins with
START_REFUSED = "the task's session did not start"
_CODE_RE = re.compile(r"[A-Z][A-Z0-9_]{1,63}")
#: a refusal's message that shares a run this long with the task's text is not kept
_SHARED_RUN = 32


def _plain_text(text: Any, cap: int) -> str:
    """*text* on one line: control and format characters dropped, whitespace collapsed,
    at most *cap* characters."""
    import unicodedata
    s = "".join(c for c in str(text or "") if unicodedata.category(c)[0] != "C" or c in " \t\n")
    s = " ".join(s.split())
    return s[:cap - 1] + "…" if len(s) > cap else s


def _shares_text(msg: str, task: str) -> bool:
    """*msg* holds a run of _SHARED_RUN characters of *task*, at any offset, both compared
    as ``_plain_text`` leaves them (one line, control and format characters dropped), so
    it may carry the task's own words. A shorter shared run is not seen: a reason may keep
    a word or a short name the task also has."""
    t = _plain_text(task, len(str(task or "")) + 1)
    if len(msg) < _SHARED_RUN or len(t) < _SHARED_RUN:
        return False
    return any(msg[i:i + _SHARED_RUN] in t for i in range(len(msg) - _SHARED_RUN + 1))


def start_refusal(event: Any, task: Any = None) -> str:
    """The reason a session start was refused, from the error *event* the turn yielded
    before it named a session: the fixed words, the event's code and its own message,
    cleaned and clipped to START_REASON_MAX. The message is left out when it shares a run
    of _SHARED_RUN characters with *task* (the message that would have started the
    session), so a reason never carries a passage of the task. One rule for the Hive that records it and the Host that
    words the dispatch's refusal (core/swarm_out ``_start_session``)."""
    ev = event if isinstance(event, dict) else {}
    code = ev.get("code") if isinstance(ev.get("code"), str) and _CODE_RE.fullmatch(ev["code"]) else "ERROR"
    msg = _plain_text(ev.get("message") or ev.get("error") or "", START_REASON_MAX)
    if msg and task and _shares_text(msg, str(task)):
        msg = ""
    return _plain_text(f"{START_REFUSED} ({code}{': ' + msg if msg else ''})", START_REASON_MAX)


def start_failed_of(order: Any) -> Optional[str]:
    """The reason kept on *order* by ``mark_start_failed``, cleaned, or None."""
    got = order.get("start_failed") if isinstance(order, dict) else None
    reason = got.get("reason") if isinstance(got, dict) else None
    if not isinstance(reason, str):
        return None
    return _plain_text(reason, START_REASON_MAX) or None


def mark_start_failed(workspace: Path, work_id: str, reason: str) -> bool:
    """Keep on the order that the session start which claimed it failed before it named
    a session (routers/chat): ``order_state`` answers it, and on Elastic Workers the
    round's state.json says so (core/hive_agentcore). False when there is no order, it
    names a session already (that session runs it), or it cannot be written."""
    order = load(workspace, work_id)
    if order is None or order.get("session_id") is not None:
        return False
    order["start_failed"] = {"reason": _plain_text(reason, START_REASON_MAX), "at": time.time()}
    try:
        _write_order(order)
    except OSError:
        return False
    return True


def claim(work_id: str) -> bool:
    """Take the order for one session start (atomic: the ``.claim`` file is created
    exclusively, under the order's claim lock); False when there is no order or a start took
    it already. The claim holds the core/owner_id token of the process that took it (pid and
    start time): a claim whose owner is gone before any session was bound to the order (a
    backend that stopped between the claim and the session's first event) is abandoned, and
    this start takes it over."""
    from core import owner_id
    from utils.file_lock import flock_exclusive, flock_unlock
    try:
        if not _order_path(work_id).is_file():
            return False
        lock = open(_order_path(work_id, ".claim.lock"), "a")   # noqa: SIM115 — closed below
    except (OSError, WorkError):
        return False
    try:
        flock_exclusive(lock)
        try:
            if _claim_owner(work_id) is not None:
                if not _claim_abandoned(work_id):
                    return False
                _order_path(work_id, ".claim").unlink()
            fd = os.open(str(_order_path(work_id, ".claim")),
                         os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o600)
            try:
                os.write(fd, owner_id.token().encode())
            finally:
                os.close(fd)
            return True
        finally:
            flock_unlock(lock)
    except (OSError, WorkError):
        return False
    finally:
        lock.close()


def _claim_owner(work_id: str) -> Optional[str]:
    """The owner token a ``.claim`` holds ("" for one from before owners were recorded),
    None when there is no claim."""
    try:
        return _order_path(work_id, ".claim").read_text(encoding="utf-8").strip()
    except FileNotFoundError:
        return None
    except (OSError, WorkError, UnicodeDecodeError):
        return ""


def _claim_abandoned(work_id: str, order: Optional[dict] = None) -> bool:
    """Whether the order's claim was left by a start whose process is gone before it bound a
    session or recorded why it failed: no session ran under it, so the order is unstarted."""
    from core import owner_id
    held = _claim_owner(work_id)
    if not held:                         # no claim, or one with no owner to ask: as it is
        return False
    if order is None:
        try:
            order = json.loads(_order_path(work_id).read_text(encoding="utf-8"))
        except (OSError, WorkError, ValueError):
            return False
    if not isinstance(order, dict) or order.get("session_id") or order.get("start_failed"):
        return False
    return owner_id.alive(held) is False


def bind(workspace: Path, work_id: str, session_id: str) -> bool:
    """Record the session that runs the order (read by ``release``); False when there is
    no order or it names another session already."""
    order = load(workspace, work_id)
    if order is None or order.get("session_id") not in (None, session_id):
        return False
    order["session_id"] = session_id
    try:
        _write_order(order)
    except OSError:
        return False
    return True


def task_repos_of(order: dict[str, Any]) -> list[dict[str, Any]]:
    """The order's repositories as ``sessions.metadata.task_repos`` entries
    (core/task_repos.parse reads ``dir``, ``name`` and ``access``). A writable one keeps
    its ``author``: the Host's dispatch row is made of these, and a new round of the run
    (core/swarm_out ``_new_round_work``) gives its clone the same identity."""
    return [{"url": r["url"], "ref": r["ref"], "sha": r["sha"], "name": r["name"],
             "access": r["access"], "dir": r["dir"], **({"base": r["base"]} if r.get("base") else {}),
             **({"author": r["author"]} if r["access"] == "write" and isinstance(r.get("author"), dict) else {})}
            for r in order.get("repos") or []]


def _orders() -> list[str]:
    root = _state() / "orders"
    if not root.is_dir() or root.is_symlink():
        return []
    return sorted(f.stem for f in root.glob("so_*.json") if WORK_ID_RE.fullmatch(f.stem))


def latest_worktree(workspace: Path, url: str, only: Optional[Callable[[str], bool]] = None) -> Optional[str]:
    """The workspace-relative clone of *url* in the newest prepared order that has one
    (the code a Hive's review reads, core/code_intel/local_roots), or None. Ties go to
    the larger work id. An order of one command (``prepare`` ``for_exec``) is no task's and
    is passed over, as is one whose id *only* refuses."""
    from core import task_repos
    ws = Path(workspace)
    best: tuple[float, str, str] = (0.0, "", "")
    for wid in _orders():
        order = load(ws, wid) or {}
        if order.get("exec") or (only is not None and not only(wid)):
            continue
        at = order.get("prepared_at")
        for r in order.get("repos") or []:
            if (isinstance(r, dict) and isinstance(r.get("dir"), str) and isinstance(at, (int, float))
                    and task_repos._same_repo(str(r.get("url")), url) and (float(at), wid) > best[:2]
                    and _is_dir(work_path(ws, r["dir"]))):
                best = (float(at), wid, r["dir"])
    return best[2] or None


def release(workspace: Path, work_id: str, busy: Callable[[str], bool],
            end_runs: Optional[Callable[[str], Any]] = None) -> bool:
    """Remove the order's clones (``Hive/work/<work_id>/`` and the directory in the
    hive-work root its link names, ``_remove``, with ``hive/<work_id>``: its
    commits were sealed into the run record at each turn's end, core/hive_bundle),
    ``Outputs/<work_id>/`` and its record; the mirror and every other order are
    untouched. WorkError(ERR_BUSY) while ``busy(session_id)``; False when there was
    nothing.

    First, with ``end_runs`` (core/pipeline_human.end_session_runs, passed in so this
    module does not depend on the pipeline), the pipeline runs the order's session owns
    are ended: the Host's stop leaves a run waiting on a decision as it is, and once the
    clones are gone a run worktree made from one of them can no longer be saved or
    removed. When ``end_runs`` raises, nothing is removed: WorkError(ERR_RUNS), and the
    Host's release is tried again later. Last, ``clear_scratch_soon``: when no order is
    left, what the Hive's tasks wrote outside their orders goes too, on a worker of its
    own, so the Host's release does not wait for it."""
    ws = Path(workspace)
    d = work_dir(ws, work_id)
    order = load(ws, work_id)
    root = hive_root()
    if order is None and not os.path.lexists(d) and not (ws / outputs_rel(work_id)).exists() \
            and not (root is not None and os.path.lexists(root / work_id)):
        return False
    sid = (order or {}).get("session_id")
    if isinstance(sid, str) and busy(sid):
        raise WorkError(ERR_BUSY)
    if isinstance(sid, str) and sid and end_runs is not None:
        try:
            end_runs(sid)
        except Exception as exc:  # noqa: BLE001 — any failure: the fixed text, nothing removed
            logger.warning("hive_workspace: the runs of %s could not be ended (%s)", work_id,
                           type(exc).__name__)
            raise WorkError(ERR_RUNS) from None
    held = len(outputs_files(ws, work_id))
    _remove(ws, work_id)
    # the one trace of a release on the Hive: what its Outputs directory held when it went
    logger.info("hive work: released %s (session %s, %d files in %s)", work_id,
                sid if isinstance(sid, str) else None, held, outputs_rel(work_id))
    clear_scratch_soon(ws)                         # the last order gone: the Hive's scratch too
    return True


def order_of_session(workspace: Path, session_id: str) -> Optional[str]:
    """The id of the order bound to *session_id* (``bind``), or None: the session runs no
    order this Hive still holds."""
    if not isinstance(session_id, str) or not session_id:
        return None
    for wid in _orders():
        order = load(workspace, wid)
        if order is not None and order.get("session_id") == session_id:
            return wid
    return None


def forget_incoming(url: str, sha: str) -> None:
    """Drop the mirror's ref to a commit only one command ran on (``_ensure_mirror_from``
    keeps one per commit the Host sent). Blocking (git); a failure leaves the ref."""
    if not _SHA_RE.fullmatch(sha or ""):
        return
    with _MirrorLock(url):
        m = _state() / "mirrors" / _mirror_rel(url)
        if m.is_dir() and _mirror_sound(m):
            _git(m, "update-ref", "-d", f"refs/swarm/incoming/{sha}")


def outputs_files(workspace: Path, work_id: str) -> list[Path]:
    """The regular files under the order's ``Outputs/<work_id>/``, the directory the
    release removes, sorted: none when a component of that directory is a link or it is
    not a directory. Walked without following a link; a link or anything but a regular
    file in it is not listed."""
    ws = Path(workspace)
    if not WORK_ID_RE.fullmatch(work_id or "") or not _plain(ws, outputs_rel(work_id)):
        return []
    top = ws / outputs_rel(work_id)
    if not top.is_dir():
        return []
    out: list[Path] = []
    for dirpath, _dirs, names in os.walk(top, followlinks=False):
        for name in names:
            p = Path(dirpath) / name
            try:
                if stat.S_ISREG(p.lstat().st_mode):
                    out.append(p)
            except OSError:
                continue
    return sorted(out)


def _last_change(ws: Path, order: dict[str, Any]) -> float:
    """When the order was prepared or last worked on: the newest change to a clone's
    HEAD, index or refs, or to anything directly in its outputs directory."""
    times = [float(order.get("prepared_at") or 0)]
    paths = []
    for r in order.get("repos") or []:
        clone = work_path(ws, r["dir"]) if isinstance(r, dict) and isinstance(r.get("dir"), str) else None
        if clone is not None:
            g = clone / ".git"
            paths += [g / "HEAD", g / "index", g / "logs" / "HEAD"]
    out = ws / outputs_rel(order["work_id"])
    if _plain(ws, outputs_rel(order["work_id"])) and out.is_dir():
        paths += [out, *out.iterdir()]
    for p in paths:
        try:
            times.append(p.lstat().st_mtime)
        except OSError:
            continue
    return max(times)


def sweep(workspace: Path, busy: Callable[[str], bool], now: Optional[float] = None,
          end_runs: Optional[Callable[[str], Any]] = None) -> int:
    """Release orders nothing changed in for RETENTION_DAYS (``_last_change``), each with
    ``end_runs`` (``release``), and remove a directory of the hive-work root no order
    names once nothing changed in it for as long; the count. An order whose runs could
    not be ended stays. Last, ``clear_scratch`` (not counted): with no order open, the
    Hive's scratch outside any order."""
    ws = Path(workspace)
    now = time.time() if now is None else now
    n = 0
    orders = _orders()
    for wid in orders:
        order = load(ws, wid)
        if order is None or now - _last_change(ws, order) <= RETENTION_DAYS * 86400:
            continue
        try:
            if release(ws, wid, busy, end_runs):
                n += 1
        except (WorkError, OSError):
            continue
    # a directory in the hive-work root no order names (a prepare stopped before it
    # wrote the order): removed once nothing changed in it for as long, so the root can
    # also switch to another base (core/worktree_base ``occupants``)
    root = hive_root()
    try:
        orphans = [p for p in root.iterdir() if WORK_ID_RE.fullmatch(p.name) and p.name not in orders] \
            if root is not None else []
    except OSError:
        orphans = []
    for p in orphans:
        times = []
        for q in (p, p / "repos"):
            try:
                times.append(q.lstat().st_mtime)
            except OSError:
                continue
        if times and now - max(times) > RETENTION_DAYS * 86400 and load(ws, p.name) is None:
            _remove(ws, p.name)
            n += 0 if os.path.lexists(p) else 1
    _clear_quietly(ws, now)
    return n


# ── the Hive's scratch outside any order ──────────────────────────────────────────────

#: the container's /tmp a Hive clears (``clear_scratch``); $SWARM_HIVE_CONTAINER_TMP names
#: another (tests), and an empty value none
CONTAINER_TMP = "/tmp"
CONTAINER_TMP_ENV = "SWARM_HIVE_CONTAINER_TMP"
#: an entry changed within this is kept: a file the daemon made a moment ago and closed, to
#: be used next (a download, an unpacked upload)
SCRATCH_MIN_AGE_S = 600
#: entries of /tmp the session CLI the product pins (claude-agent-sdk's bundled Claude Code)
#: and the Node runtimes it and its MCP servers run on make for themselves and use between
#: commands without holding them open: its per-uid temp dir (``claude-<uid>``, under
#: CLAUDE_CODE_TMPDIR's default), its socket dir (``cc-socks``, ``cc-socks-<uid>``) and
#: Node's compile cache. Small, and a live session breaks without them: kept.
_CLI_TMP_RE = re.compile(r"claude-\d+|cc-socks(?:-\d+)?|node-compile-cache")
#: the run worktree root's own entries besides run dirs (core/run_worktree: its quarantine,
#: its landing locks); they follow its own lifecycle
_RUN_ROOT_OWN = (".quarantine", ".integrate")


def _owns_scratch() -> bool:
    """Whether this daemon is a Hive whose container or machine, and roots, are its own
    across tasks: an SSH machine's container (``SWARMAI_CARRIER=ssh``) or an EC2 Hive (no
    carrier: hive/swarmai-hive.service sets none). Anything else (an Elastic Workers
    microVM lives for one task; a carrier this code does not know; a desktop or a daemon)
    is not."""
    from core.carriers.base import SSH
    return os.environ.get("SWARMAI_MODE") == "hive" and os.environ.get("SWARMAI_CARRIER", "") in (SSH, "")


def _container_tmp() -> Optional[Path]:
    text = os.environ.get(CONTAINER_TMP_ENV, CONTAINER_TMP)
    if not text:
        return None
    real = os.path.realpath(text)
    return Path(real) if os.path.isabs(text) and os.path.isdir(real) else None


def _sessions_active() -> bool:
    """Whether a session of this daemon has a turn open (SessionRouter.is_busy) or background
    work running (a command it left running between turns): a session that runs no order
    (a Bot) may build in /tmp too. Unknown counts as active: no router
    in this process (a job run outside the daemon cannot see its sessions), or it could
    not be asked."""
    try:
        from core import session_registry
        r = session_registry.session_router
        return r is None or any(r.is_busy(u.session_id) or getattr(u, "has_background_work", False) is True
                                for u in r.list_units())
    except Exception as exc:  # noqa: BLE001 — not known: nothing is removed
        logger.warning("hive_workspace: whether a session runs is not known (%s); the Hive's "
                       "scratch is kept", type(exc).__name__)
        return True


def _held_names(top: Path) -> Optional[set[str]]:
    """The names of the entries of *top* a live process holds: an open file, a working
    directory, a mapped file, below one of them; or a unix socket bound there. None when
    /proc cannot be read (nothing can then be known held, so nothing is removed)."""
    prefix = str(top).rstrip("/") + "/"
    names: set[str] = set()

    def add(path: str) -> None:
        if path.startswith(prefix):
            names.add(path[len(prefix):].split("/", 1)[0].removesuffix(" (deleted)"))
    pids = _pids()
    if not pids:
        return None
    for pid in pids:
        for link in ("cwd", "root", "exe"):
            try:
                add(os.readlink(f"/proc/{pid}/{link}"))
            except OSError:
                pass
        try:
            fds = os.listdir(f"/proc/{pid}/fd")
        except OSError:
            continue
        for fd in fds:
            try:
                add(os.readlink(f"/proc/{pid}/fd/{fd}"))
            except OSError:
                pass
        try:
            with open(f"/proc/{pid}/maps", encoding="utf-8", errors="replace") as fh:
                for line in fh:
                    parts = line.split(None, 5)
                    if len(parts) == 6:
                        add(parts[5].rstrip("\n"))
        except OSError:
            pass
    try:
        with open("/proc/net/unix", encoding="utf-8", errors="replace") as fh:
            for line in list(fh)[1:]:
                parts = line.split()
                if len(parts) >= 8:
                    add(parts[7])
    except OSError:
        pass
    return names


def _pids() -> list[str]:
    try:
        return [d for d in os.listdir("/proc") if d.isdigit()]
    except OSError:
        return []


def _drop(p: Path) -> bool:
    """Remove the entry *p* itself: a link is unlinked (what it names is never followed),
    a directory removed with what it holds (shutil.rmtree follows no link inside); True
    when it is gone."""
    try:
        st = p.lstat()
    except OSError:
        return True
    try:
        if stat.S_ISDIR(st.st_mode):
            shutil.rmtree(p, ignore_errors=True)
        else:
            p.unlink()
    except OSError:
        pass
    return not os.path.lexists(p)


def _free(paths: list[Path]) -> dict[int, int]:
    """Free bytes of each file system holding one of *paths* (by device)."""
    out: dict[int, int] = {}
    for p in paths:
        try:
            dev = os.stat(p).st_dev
            if dev not in out:
                out[dev] = shutil.disk_usage(p).free
        except OSError:
            continue
    return out


def _old(e: Path, before: float) -> bool:
    try:
        return e.lstat().st_mtime < before
    except OSError:
        return False


#: the most entries ``_in_use`` looks at in one tree, and the seconds one clear spends
#: walking all of them; past either a tree counts as in use (fail closed), so an old
#: node_modules is not walked at every clear
WALK_MAX_ENTRIES = 200_000
WALK_MAX_S = 10.0


def _in_use(d: Path, before: float, deadline: float) -> bool:
    """Whether the tree under *d* must stay: something in it changed since *before* (not
    only *d* itself: a build writes deep inside), or it holds a ``.git`` (folder, file or
    link: a checkout can hold the only copy of commits). Walked without following a link;
    a folder that cannot be read, a tree larger than WALK_MAX_ENTRIES, or a walk still
    going at *deadline* (``time.monotonic``: one clear's WALK_MAX_S for all its trees)
    counts as in use (fail closed)."""
    stack = [str(d)]
    seen = 0
    while stack:
        if time.monotonic() > deadline:
            return True
        try:
            with os.scandir(stack.pop()) as it:
                entries = list(it)
        except OSError:
            return True
        seen += len(entries)
        if seen > WALK_MAX_ENTRIES:
            return True
        for e in entries:
            if e.name == ".git":
                return True
            try:
                if e.stat(follow_symlinks=False).st_mtime >= before:
                    return True
                if e.is_dir(follow_symlinks=False):
                    stack.append(e.path)
            except OSError:
                return True
    return False


def _root_strays(root: Path, keep: Callable[[str], bool], before: float, deadline: float) -> list[Path]:
    """The entries of a Hive root (under the machine user's home) ``clear_scratch`` removes:
    neither one *keep* names nor one changed since *before* or holding a git checkout
    anywhere in its tree (``_in_use``): the home is the person's too."""
    out = []
    for e in _entries(root):
        if keep(e.name) or not _old(e, before):
            continue
        if not e.is_symlink() and e.is_dir() and _in_use(e, before, deadline):
            continue
        out.append(e)
    return out


def _marked(root: Path) -> bool:
    """*root* is a folder SwarmAI made: it resolves to itself and holds the root marker as a
    file (core/worktree_base ``ROOT_MARKER``)."""
    from core import worktree_base as wb
    m = root / wb.ROOT_MARKER
    return os.path.realpath(str(root)) == str(root) and root.is_dir() and m.is_file() and not m.is_symlink()


def clear_scratch(workspace: Path, now: Optional[float] = None) -> dict[str, Any]:
    """Clear what a Hive's tasks wrote outside their orders, once it holds no order: what an
    agent wrote to the container's /tmp by its literal path, or beside the run worktrees
    (a cargo target dir of its own choosing), is removed by no order's release.

    Only on a Hive whose container or machine is its own across tasks (``_owns_scratch``:
    SSH, EC2; an Elastic Workers microVM is per task already), only while it holds no
    order (prepared and not released, or being prepared: ``prepare`` and a clear wait for
    each other) and no session has a turn open or background work (``_sessions_active``,
    asked again just before the removal); otherwise nothing.
    Nothing changed within SCRATCH_MIN_AGE_S goes. Then, and only in these places:
    - every entry of the container's /tmp (``CONTAINER_TMP``) this daemon's user owns,
      that no live process holds (``_held_names``: the daemon's sockets, a file open in
      it), but the session CLI's own (``_CLI_TMP_RE``); none when /proc cannot be read;
    - every entry of the hive-work root (``hive_root``, when it carries the root marker)
      but its marker and the order directories (``so_<id>``: their own lifecycle,
      ``sweep``);
    - every entry of the run worktree root (core/run_worktree ``wt_root``, when it carries
      the root marker or is the app data dir's own) but its marker, the run dirs and the
      run worktrees' own (``_RUN_ROOT_OWN``): those follow the runs' lifecycle.
    In the two roots (under the machine user's home) an entry changed anywhere in its tree
    within that time, or holding a git checkout, stays (``_root_strays``). An entry is removed itself, never through a link (a link in
    /tmp goes, what it names stays).
    ``{"cleared": bool, "why": str | None, "removed": int, "freed_gb": float}``. One clear
    runs at a time (release, sweep and the reclaim route can meet), its checks with it."""
    out: dict[str, Any] = {"cleared": False, "why": None, "removed": 0, "freed_gb": 0.0}
    with _CLEAR_LOCK:
        if not _owns_scratch():
            out["why"] = "not a Hive whose container is its own"
            return out
        if _orders() or _PREPARING:
            out["why"] = "an order is open"
            return out
        if _sessions_active():
            out["why"] = "a session has a turn open or background work running"
            return out
        return _clear(out, time.time() if now is None else now)


def _clear(out: dict[str, Any], now: float) -> dict[str, Any]:
    """The removal of ``clear_scratch``, once its checks passed (under its lock)."""
    from core import run_worktree
    from core import worktree_base as wb
    before = now - SCRATCH_MIN_AGE_S
    deadline = time.monotonic() + WALK_MAX_S
    victims: list[Path] = []
    tmp = _container_tmp()
    held = _held_names(tmp) if tmp is not None else None
    if tmp is not None and held is not None:
        uid = os.geteuid()
        for e in _entries(tmp):
            try:
                st = e.lstat()
            except OSError:
                continue
            if st.st_uid == uid and e.name not in held and not _CLI_TMP_RE.fullmatch(e.name) \
                    and st.st_mtime < before:
                victims.append(e)
    hroot = hive_root()
    if hroot is not None and _marked(hroot):
        victims += _root_strays(hroot, lambda n: n == wb.ROOT_MARKER or bool(WORK_ID_RE.fullmatch(n)),
                                before, deadline)
    wroot = run_worktree.wt_root()
    in_data = str(wroot) == os.path.join(os.path.realpath(str(_state().parent)), wb.RUN_DIR)
    if _marked(wroot) or (in_data and wroot.is_dir() and os.path.realpath(str(wroot)) == str(wroot)):
        victims += _root_strays(wroot, lambda n: n == wb.ROOT_MARKER or n in _RUN_ROOT_OWN
                                or bool(run_worktree.RUN_ID_RE.fullmatch(n)), before, deadline)
    # a session may have started a turn while the walk ran (an order cannot: ``prepare``
    # waits for this lock): asked again just before anything goes
    if victims and _sessions_active():
        out["why"] = "a session has a turn open or background work running"
        return out
    places = [p for p in (tmp, hroot, wroot) if p is not None]
    free_before = _free(places)
    out["removed"] = sum(1 for v in victims if _drop(v))
    after = _free(places)
    out["freed_gb"] = round(sum(max(0, after.get(d, f) - f) for d, f in free_before.items()) / 1e9, 1)
    out["cleared"] = True
    if out["removed"]:
        logger.info("hive_workspace: cleared the Hive's scratch (no order open): %d entries, %s GB",
                    out["removed"], out["freed_gb"])
    return out


def _entries(d: Path) -> list[Path]:
    try:
        return sorted(d.iterdir())
    except OSError:
        return []


#: the worker ``clear_scratch_soon`` runs clears on (never the pool other requests share),
#: made once under its lock; the clear it was last given
_SOON_LOCK = threading.Lock()
_SCRATCH_POOL: Any = None
_SCRATCH_LAST: Any = None


def clear_scratch_soon(workspace: Path) -> Any:
    """``clear_scratch`` on this module's own worker (``release``: the Host's release does
    not wait for it); the ``concurrent.futures.Future`` of its run, never raising (a failure
    is logged). A clear given earlier that has not started yet is that run: releases in a
    row queue one clear, not one each."""
    global _SCRATCH_POOL, _SCRATCH_LAST
    from concurrent.futures import ThreadPoolExecutor
    with _SOON_LOCK:
        if _SCRATCH_POOL is None:
            _SCRATCH_POOL = ThreadPoolExecutor(max_workers=1, thread_name_prefix="hive-scratch")
        last = _SCRATCH_LAST
        if last is not None and not last.done() and not last.running():
            return last
        _SCRATCH_LAST = _SCRATCH_POOL.submit(_clear_quietly, Path(workspace))
        return _SCRATCH_LAST


def scratch_settled(timeout: float = 60.0) -> bool:
    """Wait for the clear ``clear_scratch_soon`` started last; whether it ended (tests, and
    a caller that must see it done)."""
    from concurrent.futures import TimeoutError as FutureTimeout
    fut = _SCRATCH_LAST
    if fut is None:
        return True
    try:
        fut.result(timeout)
    except FutureTimeout:
        return False
    return True


def _clear_quietly(workspace: Path, now: Optional[float] = None) -> None:
    """``clear_scratch`` from a release or a sweep: a failure is logged, never raised."""
    try:
        clear_scratch(workspace, now)
    except Exception as exc:  # noqa: BLE001 — scratch left is cleared at the next release or sweep
        logger.warning("hive_workspace: the Hive's scratch was not cleared (%s)", type(exc).__name__)
