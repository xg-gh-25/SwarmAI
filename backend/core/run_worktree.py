"""run_worktree — one git worktree per pipeline run: create, validate, sync, land,
release, sweep (docs/design/pipeline-run-worktree.md, r4).

All deterministic git work for an isolated run lives here; the engine, the write
gate and the daemon sweep call it. Invariants:

- Paths and branches are DERIVED from run_id, never read from run.json:
  ``WT_ROOT/<run_id>/<repo_name>`` and ``refs/heads/run/<run_id>`` (§5.2).
- The run's change stays uncommitted relative to ``base``: worktree HEAD == base,
  except transiently inside ``sync`` / ``land`` (§7.1).
- Change set = tracked edits/deletions + explicitly ``git add``-ed new files;
  never ``add -A`` (§6.2). ``T`` = that set's tree (B excluded).
- Landing is native ``git merge --ff-only`` in the main checkout (§7.4).
- An unintegrated worktree is deleted only after a verified ledger snapshot (§8.1).

Key public symbols: ``WorktreeError``, ``wt_root``, ``wt_path``, ``branch_ref``,
``create``, ``validate``, ``change_tree``,
``untracked_new_files``, ``changed_paths``, ``sync``, ``landing_base``, ``land``, ``release``,
``snapshot_to_ledger``, ``sweep``, ``purge_quarantine``, ``mark``, ``diff_since``, ``own_isolated_run``,
``own_isolated_runs``,
``run_for_path``, ``active_worktree_roots``, ``last_activity``.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import logging
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Iterable

logger = logging.getLogger(__name__)

RUN_ID_RE = re.compile(r"^run_[A-Za-z0-9_]{1,64}$")
REPO_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
COMMIT_TIMEOUT_S = 300.0
INTEGRATE_LOCK_TIMEOUT_S = 30.0
STALE_DAYS = 14
_LIVE = ("active", "awaiting_human", "paused", "reflecting")   # = run_index.LIVE_STATUSES
_IN_PROGRESS = ("MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD", "rebase-merge", "rebase-apply")
# Dependency dirs of the main checkout made visible in a new worktree as symlinks (the
# worktree holds tracked files only): each repo declares its own in
# ``.swarmai/pipeline.toml`` ``[worktree] link`` (core/repo_pipeline_config.py; none by
# default). Each link is excluded from git (info/exclude: a symlink does not match a
# ``node_modules/`` gitignore line). The worktree gets a real directory whose entries
# link to the main checkout's (``link_entries``), never one link to the whole directory:
# a full reinstall in the worktree (``npm ci``, ``python -m venv --clear``) empties the
# directory it finds, and through a directory link that was the main checkout's own,
# which every other worktree shares. Through entry links it removes only links and
# installs into the worktree. An install that changes a linked entry in place still
# writes into the main checkout: ``npm install <pkg>`` into a linked ``@scope/`` or
# ``.bin/`` folder, ``pip install`` into a linked ``lib/``. Linking such an environment is
# the repo's own choice and risk. The mirror is taken when the worktree is made: a
# dependency added to the main checkout later is missing from it until it is reinstalled.


def dep_links(repo: "str | Path", rev: str = "HEAD") -> "tuple[str, ...]":
    """The dirs *repo* declares to link into a run worktree, as committed in *rev*."""
    from core.repo_pipeline_config import load_at
    return load_at(str(repo), rev).links


class WorktreeError(Exception):
    """A refused worktree operation: ``code`` is the error the model sees (§7.7)."""

    def __init__(self, code: str, message: str, **data):
        super().__init__(message)
        self.code, self.message, self.data = code, message, data

    def as_dict(self) -> dict:
        return {"code": self.code, "message": self.message, **self.data}


# ── locations ────────────────────────────────────────────────────────────────
def _home() -> Path:
    return Path(os.path.realpath(os.path.expanduser("~")))


def _data_dir() -> Path:
    """The app data dir (``~/.swarm-ai``; $SWARM_DATA_DIR in tests and other installs),
    so a test or a second install never sees this install's worktrees."""
    from config import get_app_data_dir
    return Path(os.path.realpath(str(get_app_data_dir())))


def wt_root() -> Path:
    """``<worktree base>/worktrees`` (core/worktree_base: the base the pointer file names,
    else the app data dir), or $SWARM_WORKTREE_ROOT (tests)."""
    env = os.environ.get("SWARM_WORKTREE_ROOT")
    if env:
        return Path(os.path.realpath(env))
    from core.worktree_base import run_root
    return run_root()


def ledger_root() -> Path:
    env = os.environ.get("SWARM_WORKTREE_LEDGER")
    return Path(os.path.realpath(env)) if env else _data_dir() / "worktree-ledger"


_WS_STAMP = ".workspace"


def stamp_workspace(run_id: str, workspace: "str | Path") -> None:
    """Record which SwarmWS owns ``WT_ROOT/<run_id>/`` — the sweep only judges
    worktrees of its own workspace (a test's temp workspace never sees real runs)."""
    d = wt_root() / run_id
    d.mkdir(parents=True, exist_ok=True)
    (d / _WS_STAMP).write_text(os.path.realpath(str(workspace)) + "\n", encoding="utf-8")


def drop_stamp_only_dir(run_id: str, workspace: "str | Path") -> bool:
    """Remove ``WT_ROOT/<run_id>/`` when it holds nothing but this workspace's stamp (an
    isolated run that never got a worktree): a left-over dir keeps the write gate armed
    for every session. Never touches a dir holding anything else."""
    d = wt_root() / run_id
    try:
        if not RUN_ID_RE.fullmatch(run_id) or os.path.islink(d) or not d.is_dir():
            return False
        if [p.name for p in d.iterdir()] != [_WS_STAMP] or not owned_by(run_id, workspace):
            return False
        (d / _WS_STAMP).unlink()
        d.rmdir()
        return True
    except OSError:
        return False


def owned_by(run_id: str, workspace: "str | Path") -> bool:
    try:
        got = (wt_root() / run_id / _WS_STAMP).read_text(encoding="utf-8").strip()
    except OSError:
        return False
    return got == os.path.realpath(str(workspace))


def _check_ids(run_id: str, repo_name: "str | None" = None) -> None:
    if not isinstance(run_id, str) or not RUN_ID_RE.fullmatch(run_id):
        raise WorktreeError("worktree_invalid", f"unsafe run id {run_id!r}")
    if repo_name is not None and (not isinstance(repo_name, str)
                                  or not REPO_NAME_RE.fullmatch(repo_name)
                                  or repo_name in (".", "..")):
        raise WorktreeError("worktree_invalid", f"unsafe repo name {repo_name!r}")


def wt_path(run_id: str, repo_name: str) -> Path:
    _check_ids(run_id, repo_name)
    return wt_root() / run_id / repo_name


def repo_key(main: "str | Path", entries: "Iterable[dict]") -> str:
    """The worktree key (``repo_name`` in run.json, the directory under
    ``WT_ROOT/<run_id>/``) for *main*: its directory name, unless another entry of the
    run already uses that name for a DIFFERENT repo — then ``<name>-<8 hex of the main
    path>``. *entries* must carry the resolved ``main`` of each entry (an entry without
    one counts as a different repo, so a key is never shared)."""
    real = os.path.realpath(str(main))
    base = re.sub(r"[^A-Za-z0-9._-]", "-", os.path.basename(real)).lstrip("._-") or "repo"
    base = base[:55]
    clash = any(isinstance(e, dict) and e.get("repo_name") == base
                and os.path.realpath(str(e.get("main") or "")) != real for e in entries)
    if not clash:
        return base
    return f"{base}-{hashlib.sha256(real.encode()).hexdigest()[:8]}"


def branch_name(run_id: str) -> str:
    _check_ids(run_id)
    return f"run/{run_id}"


def branch_ref(run_id: str) -> str:
    return "refs/heads/" + branch_name(run_id)


def run_for_path(path: "str | Path") -> "tuple[str, str] | None":
    """(run_id, repo_name) when *path* lies inside a derived worktree location."""
    try:
        rel = Path(os.path.realpath(str(path))).relative_to(os.path.realpath(str(wt_root())))
    except (ValueError, OSError):
        return None
    parts = rel.parts
    if len(parts) < 2 or not RUN_ID_RE.fullmatch(parts[0]) or not REPO_NAME_RE.fullmatch(parts[1]):
        return None
    return parts[0], parts[1]


def _no_symlinks(p: Path) -> bool:
    """No component from $HOME (or WT_ROOT's parent in tests) down to *p* is a symlink."""
    p = Path(os.path.abspath(str(p)))
    anchor = _home() if str(p).startswith(str(_home()) + os.sep) else Path(p.anchor)
    cur = anchor
    for part in p.relative_to(anchor).parts:
        cur = cur / part
        try:
            if os.path.islink(cur):
                return False
        except OSError:
            return False
    return True


# ── git ──────────────────────────────────────────────────────────────────────
_GIT_ENV = {"GIT_EDITOR": "true", "GIT_SEQUENCE_EDITOR": "true", "GIT_TERMINAL_PROMPT": "0",
            "GIT_MERGE_AUTOEDIT": "no"}


def git(cwd: "str | Path", *args: str, timeout: float = 60.0, env: "dict | None" = None,
        input_text: "str | None" = None) -> subprocess.CompletedProcess:
    """List-form git with a timeout; never opens an editor or a prompt. Raises
    WorktreeError('git_failed') when git cannot run at all (timeout included)."""
    # Inherited git env is dropped: GIT_DIR & co. would retarget the command, and
    # GIT_CONFIG_* (COUNT/KEY_n/VALUE_n/PARAMETERS) could switch the final commit's
    # hooks off (core.hooksPath) or rewrite the author — seen leaking between shells.
    e = {k: v for k, v in os.environ.items()
         if k not in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_LITERAL_PATHSPECS",
                      "GIT_COMMON_DIR", "GIT_OBJECT_DIRECTORY")
         and not k.startswith("GIT_CONFIG")}
    e.update(_GIT_ENV)
    if env:
        e.update(env)
    try:
        return subprocess.run(["git", "-C", str(cwd), "-c", "core.quotepath=off", *args],
                              capture_output=True, text=True, timeout=timeout, env=e,
                              input=input_text,
                              stdin=None if input_text is not None else subprocess.DEVNULL)
    except subprocess.TimeoutExpired as exc:
        raise WorktreeError("git_timeout", f"git {args[0]} timed out after {timeout:.0f}s") from exc
    except OSError as exc:
        raise WorktreeError("git_failed", f"git could not run: {exc}") from exc


def _out(cwd, *args, **kw) -> str:
    p = git(cwd, *args, **kw)
    if p.returncode != 0:
        raise WorktreeError("git_failed", f"git {' '.join(args[:3])} failed: "
                            f"{(p.stderr or p.stdout).strip()[:300]}")
    return p.stdout


def _rev(cwd, ref: str) -> str:
    return _out(cwd, "rev-parse", "--verify", "-q", ref + "^{commit}").strip()


def _git_path(cwd, name: str) -> Path:
    p = _out(cwd, "rev-parse", "--git-path", name).strip()
    return Path(p) if os.path.isabs(p) else Path(cwd) / p


# Per-process memo for the read-only answers one CLI call asks again and again (a
# pipeline_v1.py call ran --show-toplevel, --git-common-dir, symbolic-ref HEAD and worktree
# list several times each). Every key names the files the answer is read from, by
# identity (inode, mtime, size): git rewrites them by lock + rename, so any change
# gives a new key and a stale answer is never returned. A failure is never stored.
_REV_MEMO: "dict[tuple, object]" = {}
_REV_MEMO_MAX = 512


def _stat_key(path) -> "tuple | None":
    try:
        st = os.stat(path)
    except OSError:
        return None
    return (st.st_ino, st.st_mtime_ns, st.st_size)


def _git_marker(cwd) -> "tuple | None":
    """Identity of a repo/worktree ROOT's own `.git` entry, None for any other cwd.
    A `.git` FILE (linked worktree) is keyed on the file itself. A `.git` DIRECTORY is
    keyed on its inode plus `config` (core.worktree / core.bare) and `commondir`, the
    only things inside it that the root answers depend on. Not on the directory's
    mtime: that moves with every index.lock git takes, so the memo missed after any
    git write in the main checkout."""
    dot = os.path.join(str(cwd), ".git")
    try:
        st = os.stat(dot)
    except OSError:
        return None
    real = os.path.realpath(str(cwd))
    if os.path.isdir(dot):
        return (real, "dir", st.st_ino, _stat_key(os.path.join(dot, "config")),
                _stat_key(os.path.join(dot, "commondir")))
    return (real, "file", st.st_ino, st.st_mtime_ns, st.st_size)


def _memo_get(key, compute):
    if key is not None and key in _REV_MEMO:
        return _REV_MEMO[key]
    val = compute()
    if key is not None and val:
        if len(_REV_MEMO) >= _REV_MEMO_MAX:
            _REV_MEMO.clear()
        _REV_MEMO[key] = val
    return val


def _files_refs(common) -> bool:
    """True when the repo keeps refs as files. A reftable repo (git >= 2.45) leaves
    HEAD as a fixed stub and keeps the real HEAD in reftable/, so no HEAD file stat
    can tell a branch switch: HEAD-derived answers are not memoised there."""
    return not os.path.isdir(os.path.join(str(common), "reftable"))


def _memo(kind: str, cwd, compute) -> "str | None":
    m = _git_marker(cwd)
    return _memo_get((kind, *m) if m else None, compute)


def _common_dir(cwd) -> str:
    def compute() -> str:
        p = _out(cwd, "rev-parse", "--git-common-dir").strip()
        return os.path.realpath(p if os.path.isabs(p) else os.path.join(str(cwd), p))
    return _memo("common", cwd, compute)


def _toplevel(cwd) -> "str | None":
    def compute() -> "str | None":
        try:
            p = git(cwd, "rev-parse", "--show-toplevel", timeout=10)
        except WorktreeError:
            return None
        return os.path.realpath(p.stdout.strip()) if p.returncode == 0 and p.stdout.strip() else None
    return _memo("top", cwd, compute)


def busy_state(cwd) -> "str | None":
    """Name of an in-progress merge / rebase / cherry-pick / revert, else None.
    One rev-parse resolves every name (it prints one path per --git-path)."""
    args = [a for name in _IN_PROGRESS for a in ("--git-path", name)]
    paths = _out(cwd, "rev-parse", *args).splitlines()
    if len(paths) != len(_IN_PROGRESS):
        raise WorktreeError("git_failed", "git rev-parse --git-path returned "
                            f"{len(paths)} paths for {len(_IN_PROGRESS)} names")
    for name, p in zip(_IN_PROGRESS, paths):
        p = p.strip()
        if (Path(p) if os.path.isabs(p) else Path(cwd) / p).exists():
            return name
    return None


def _symbolic_head(cwd) -> "str | None":
    def compute() -> "str | None":
        p = git(cwd, "symbolic-ref", "-q", "HEAD", timeout=10)
        return p.stdout.strip() if p.returncode == 0 else None
    # Memoised only for a main checkout (`.git` directory) that keeps refs as files:
    # the answer is then the content of .git/HEAD. A detached HEAD (None) is never
    # stored.
    m = _git_marker(cwd)
    key = None
    if m and m[1] == "dir" and _files_refs(os.path.join(str(cwd), ".git")):
        hk = _stat_key(os.path.join(str(cwd), ".git", "HEAD"))
        key = ("head", *m, hk) if hk else None
    return _memo_get(key, compute)


# ── worktree list ────────────────────────────────────────────────────────────
def _worktree_list_key(main) -> "tuple | None":
    """Identity of every file `git worktree list` reads a path or branch from: the
    common dir's HEAD and config, and each admin dir's HEAD and gitdir. None when the
    main checkout is not a root with its own `.git` directory, or the repo uses
    reftable (no memo then)."""
    m = _git_marker(main)
    common = os.path.join(str(main), ".git")
    if not m or m[1] != "dir" or not _files_refs(common):
        return None
    parts: list = [m, _stat_key(os.path.join(common, "HEAD"))]
    root = os.path.join(common, "worktrees")
    try:
        names = sorted(os.listdir(root))
    except OSError:
        names = []
    for n in names:
        d = os.path.join(root, n)
        parts.append((n, _stat_key(os.path.join(d, "HEAD")), _stat_key(os.path.join(d, "gitdir"))))
    return ("wtlist", *parts)


def _worktree_list(main: "str | Path") -> "list[dict]":
    """`git worktree list --porcelain` → [{path, branch}] (no branch: detached).
    Memoised on the files those two fields are read from; a commit on a branch moves
    no such file and changes neither field."""
    def compute() -> "tuple":
        items, cur = [], {}
        for line in _out(main, "worktree", "list", "--porcelain").splitlines() + [""]:
            if not line:
                if cur:
                    items.append(cur)
                cur = {}
            elif line.startswith("worktree "):
                cur["path"] = os.path.realpath(line[9:])
            elif line.startswith("branch "):
                cur["branch"] = line[7:]
        return tuple(tuple(sorted(c.items())) for c in items)
    return [dict(c) for c in (_memo_get(_worktree_list_key(main), compute) or ())]


def is_registered(main, run_id: str, repo_name: str) -> bool:
    want = str(wt_path(run_id, repo_name))
    try:
        for w in _worktree_list(main):
            if w.get("path") != want:
                continue
            if w.get("branch") == branch_ref(run_id):
                return True
            # mid-rebase the worktree is detached; the branch is in head-name
            for d in ("rebase-merge", "rebase-apply"):
                f = _git_path(want, d) / "head-name"
                if f.is_file() and f.read_text(encoding="utf-8").strip() == branch_ref(run_id):
                    return True
        return False
    except (WorktreeError, OSError):
        return False


# ── create / validate ────────────────────────────────────────────────────────
def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _exclude_paths(common_dir: str, rels: "Iterable[str]") -> None:
    """Add ``/<rel>`` lines to the repo's info/exclude (shared by its worktrees)."""
    f = Path(common_dir) / "info" / "exclude"
    try:
        cur = f.read_text(encoding="utf-8") if f.exists() else ""
        have = set(cur.splitlines())
        add = [f"/{r}" for r in rels if f"/{r}" not in have]
        if add:
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(cur + ("" if cur.endswith("\n") or not cur else "\n")
                         + "\n".join(add) + "\n", encoding="utf-8")
    except OSError:
        pass  # only cosmetic: the link would show as untracked


def _ignored(wt: Path, rel: str) -> bool:
    """git ignores *rel* in *wt* (.gitignore or info/exclude)."""
    return git(wt, "check-ignore", "-q", "--no-index", "--", rel).returncode == 0


def link_entries(src: Path, dst: Path) -> bool:
    """Make *dst* a new directory mirroring *src* one level deep: each folder or link in
    it becomes a link to *src*'s entry, each regular file a copy (a tool that rewrites a
    top-level file, like npm's ``.package-lock.json``, then writes the worktree's own).
    The mirror is taken now: what is added to *src* later does not appear in *dst*.
    Returns False, with nothing left at *dst*, when it cannot be made."""
    try:
        os.mkdir(dst)
    except OSError:
        return False
    made: list[str] = []
    try:
        with os.scandir(src) as entries:
            for entry in entries:
                target = os.path.join(dst, entry.name)
                if entry.is_file(follow_symlinks=False):
                    shutil.copy2(entry.path, target, follow_symlinks=False)
                else:
                    os.symlink(entry.path, target)
                made.append(target)
        return True
    except OSError:
        for target in made:          # only what this call made: links and copies
            try:
                os.unlink(target)
            except OSError:
                pass
        try:
            os.rmdir(dst)
        except OSError:
            pass
        return False


def unlink_entries(path: "str | Path", src: "str | Path") -> None:
    """Remove the dependency link to *src* (the main checkout's directory) from a
    worktree without ever following a link: the old single link to *src*, or the links of
    ``link_entries`` that point into *src*. Anything else stays (an install in the
    worktree, a tracked file), for ``git worktree remove``; the directory goes when
    nothing is left in it (a copied top-level file is left, and removed with the rest of
    the ignored files)."""
    path, src = str(path), os.path.realpath(str(src))
    if os.path.islink(path):
        if os.path.realpath(path) == src:
            os.unlink(path)
        return
    if not os.path.isdir(path):
        return
    with os.scandir(path) as entries:
        links = [e.path for e in entries if e.is_symlink()
                 and os.path.dirname(os.path.realpath(e.path)) == src]
    for link in links:
        os.unlink(link)
    try:
        os.rmdir(path)
    except OSError:
        pass  # an install or a copied file is still there


def _link_dependencies(main: Path, wt: Path) -> "list[str]":
    """Mirror each dir *main* declares (``dep_links``) into *wt* (``link_entries``) when
    the worktree lacks it (so it is not tracked) → the repo-relative paths linked."""
    linked = []
    for rel in dep_links(main):
        src, dst = main / rel, wt / rel
        if not src.is_dir() or not dst.parent.is_dir() or os.path.lexists(dst):
            continue
        if link_entries(src, dst):
            linked.append(rel)
        # else: tests/builds then fail visibly; never fall back silently to main
    return linked


def create(run_id: str, repo_name: str, main: "str | Path",
           workspace: "str | Path | None" = None, at: "str | None" = None) -> dict:
    """Create ``WT_ROOT/<run_id>/<repo_name>`` on a new ``run/<run_id>`` branch at the
    latest code (core/upstream_start ``start_point``: the tip of the main checkout's
    upstream, after one bounded fetch, when the checkout has no uncommitted change to a
    tracked file, no commit its upstream lacks and is in no operation; else its HEAD; the
    main checkout itself is not moved, and other sessions' uncommitted edits stay out), or
    at commit *at* (a ledger restore). A run that starts ahead of the main checkout lands
    by fast-forwarding it (``sync``, ``land``). Returns the run.json ``worktrees[]`` entry
    (``start``: where it started from and why). Raises WorktreeError; the v1 engine then
    pauses the run, it never falls back to shared."""
    main = Path(os.path.realpath(str(main)))
    head_ref = _symbolic_head(main)
    if not head_ref or not head_ref.startswith("refs/heads/"):
        raise WorktreeError("main_checkout_busy", "main checkout is on a detached HEAD")
    busy = busy_state(main)
    if busy:
        raise WorktreeError("main_checkout_busy", f"main checkout has {busy} in progress")
    path = wt_path(run_id, repo_name)
    if path.exists():
        raise WorktreeError("worktree_invalid", f"{path} already exists")
    if not _no_symlinks(path.parent.parent):
        raise WorktreeError("worktree_invalid", f"a component of {path.parent.parent} is a symlink")
    start = None
    if at is None:
        from core import upstream_start
        start = upstream_start.start_point(main)
        head = start["sha"] or _rev(main, "HEAD")
    else:
        head = _rev(main, at)
    path.parent.mkdir(parents=True, exist_ok=True)
    if workspace is not None:
        stamp_workspace(run_id, workspace)
    branch = branch_name(run_id)
    kept = at is not None and git(main, "rev-parse", "-q", "--verify",
                                  f"refs/heads/{branch}").returncode == 0
    if kept and _rev(main, f"refs/heads/{branch}") != head:
        raise WorktreeError("worktree_create_failed",
                            f"{branch} moved since the snapshot was taken; restore it by hand")
    # a restore reuses the run branch a release kept (it still points at the base)
    p = git(main, "-c", "core.hooksPath=/dev/null", "worktree", "add", "-q",
            *((str(path), branch) if kept else ("-b", branch, str(path), head)), timeout=120)
    if p.returncode != 0:
        shutil.rmtree(path, ignore_errors=True)
        raise WorktreeError("worktree_create_failed", (p.stderr or p.stdout).strip()[:300])
    common = _common_dir(main)
    links = _link_dependencies(main, path)
    _exclude_paths(common, links)
    entry = {"repo_name": repo_name, "main": str(main), "git_common_dir": common,
             "integration_branch": head_ref, "base": head, "pre_sync_tip": None,
             "state": "active", "created_at": _now_iso(), "dep_links": links}
    if start is not None:
        entry["start"] = {"from": start["from"], "why": start["why"]}
    return entry


def adopt(run_id: str, repo_name: str, main: "str | Path") -> dict:
    """The entry for a worktree ``create`` made but its caller never recorded (killed
    in between). Only an untouched one is adopted: HEAD still at main's HEAD."""
    main = Path(os.path.realpath(str(main)))
    path = wt_path(run_id, repo_name)
    head_ref = _symbolic_head(main)
    base = _rev(path, "HEAD")
    if not head_ref or not is_registered(main, run_id, repo_name):
        raise WorktreeError("worktree_invalid", f"{path} cannot be adopted")
    return {"repo_name": repo_name, "main": str(main), "git_common_dir": _common_dir(main),
            "integration_branch": head_ref, "base": base, "pre_sync_tip": None,
            "state": "active", "created_at": _now_iso(), "dep_links": [],
            "adopted": True}


def validate(run_id: str, entry: dict, main: "str | Path") -> Path:
    """§5.2 checks before ANY use; returns the worktree path. Nothing is "repaired"
    from run.json — a mismatch is refused (WorktreeError 'worktree_invalid')."""
    name = entry.get("repo_name") if isinstance(entry, dict) else None
    path = wt_path(run_id, str(name))
    bad = lambda why: WorktreeError("worktree_invalid", f"worktree {path}: {why}")  # noqa: E731
    if os.path.realpath(str(path)) != str(path) or not _no_symlinks(path):
        raise bad("path is not the derived location or crosses a symlink")
    if not path.is_dir():
        raise bad("missing on disk")
    main = Path(os.path.realpath(str(main)))
    if not is_registered(main, run_id, str(name)):
        raise bad(f"not registered in git with branch {branch_ref(run_id)}")
    common = _common_dir(path)
    if common != entry.get("git_common_dir") or common != _common_dir(main):
        raise bad("git common dir differs from the recorded one")
    ib = entry.get("integration_branch")
    if not isinstance(ib, str) or not re.fullmatch(r"refs/heads/[A-Za-z0-9._/-]+", ib) \
            or ib != _symbolic_head(main):
        raise bad(f"integration branch {ib!r} is not the main checkout's branch")
    return path


# ── change set ───────────────────────────────────────────────────────────────
def deliverable_prefix(run_id: str) -> str:
    """The run's reserved .aidlc/deliverables/<run_id>/: never part of T, never written
    (the REPORT stays in the run's records; a landing before 2026-12-15 put it here)."""
    from core.run_protocol.tree import reserved_dir
    return reserved_dir(run_id)


def _temp_index(wt) -> "tuple[str, dict]":
    """A private copy of the worktree's index → (path, env). The caller removes it."""
    fd, tmp = tempfile.mkstemp(prefix="swarm-idx-")
    os.close(fd)
    src = _git_path(wt, "index")
    if src.exists():
        # copy2 keeps the index mtime: git's racy-entry check compares each entry's
        # mtime with the INDEX FILE's; a fresh mtime would hide a same-size edit
        # made in the same second as the checkout.
        shutil.copy2(src, tmp)
    else:
        os.unlink(tmp)
    return tmp, {"GIT_INDEX_FILE": tmp}


def change_tree(wt: "str | Path", run_id: str, add: "Iterable[str]" = ()) -> str:
    """``T``: the tree of the run's change set — index + tracked edits/deletions
    (``add -u`` on a private index copy), minus B. Untracked files are not in it,
    unless named in *add* (the Canvas view adds ``untracked_new_files``)."""
    tmp, env = _temp_index(wt)
    try:
        _out(wt, "add", "-u", env=env, timeout=120)
        add = list(add)
        if add:
            _out(wt, "add", "--", *add, env={**env, "GIT_LITERAL_PATHSPECS": "1"}, timeout=120)
        _out(wt, "rm", "-r", "-q", "--cached", "--ignore-unmatch", "--",
             deliverable_prefix(run_id).rstrip("/"), env=env)
        return _out(wt, "write-tree", env=env).strip()
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def untracked_new_files(wt: "str | Path", run_id: str) -> "list[str]":
    """Unignored, un-added new files (§6.2) — B and the dependency links excluded."""
    out = _out(wt, "ls-files", "--others", "--exclude-standard", "-z", timeout=60)
    b = deliverable_prefix(run_id)
    return sorted(p for p in out.split("\0")
                  if p and not p.startswith(b)
                  and not any(p == d or p.startswith(d + "/") for d in dep_links(wt)))


def changed_paths(wt: "str | Path", base: str, tree: str) -> "list[str]":
    """Repo-relative paths that differ between *base* and the tree *tree*."""
    out = _out(wt, "diff-tree", "-r", "--no-renames", "--name-only", "-z", base, tree)
    return sorted(p for p in out.split("\0") if p)


def hardlinked(wt: "str | Path", paths: Iterable[str]) -> "list[str]":
    """Tracked paths whose file has st_nlink > 1 (writes would reach another inode)."""
    bad = []
    for rel in paths:
        try:
            st = os.lstat(os.path.join(str(wt), rel))
        except OSError:
            continue
        if st.st_nlink > 1 and not os.path.islink(os.path.join(str(wt), rel)):
            bad.append(rel)
    return bad


#: the identity of a run's own snapshot commits (review snapshots, a Swarm Run's chain and
#: child bases): never landed, never pushed, so they need no git identity on the machine
#: (a fresh Hive or a CI runner has none). Dates stay real, unlike _FIXED_ID's
RUN_SNAPSHOT_ID = {"GIT_AUTHOR_NAME": "swarm-run", "GIT_AUTHOR_EMAIL": "run@swarm.local",
                   "GIT_COMMITTER_NAME": "swarm-run", "GIT_COMMITTER_EMAIL": "run@swarm.local"}


def _snapshot(wt, parent: str, tree: str, msg: str) -> str:
    return _out(wt, "commit-tree", tree, "-p", parent, "-m", msg, env=RUN_SNAPSHOT_ID).strip()


# ── review snapshots and test overlays (deterministic convergence §4) ────────
SNAPSHOT_REF_PREFIX = "refs/swarm/snapshots/"
_LABEL_RE = re.compile(r"^[A-Za-z0-9_-]{1,32}$")
# Overlay commits are content-addressed: a fixed identity and date make the same base
# plus the same file bytes give the same commit, so a checkout of it is reusable.
_FIXED_ID = {"GIT_AUTHOR_NAME": "swarm-overlay", "GIT_AUTHOR_EMAIL": "overlay@swarm.local",
             "GIT_COMMITTER_NAME": "swarm-overlay", "GIT_COMMITTER_EMAIL": "overlay@swarm.local",
             "GIT_AUTHOR_DATE": "1970-01-01T00:00:00+0000",
             "GIT_COMMITTER_DATE": "1970-01-01T00:00:00+0000"}


def snapshot_ref(run_id: str, label: str) -> str:
    _check_ids(run_id)
    if not isinstance(label, str) or not _LABEL_RE.fullmatch(label):
        raise WorktreeError("bad_label", f"snapshot label {label!r} is not [A-Za-z0-9_-]{{1,32}}")
    return f"{SNAPSHOT_REF_PREFIX}{run_id}/{label}"


def change_patch_id(wt: "str | Path", base: str, tree: str) -> str:
    """The stable patch-id of the change *base* -> *tree* ("" for no change). Two change
    sets with the same patch-id carry the same edits, also on different bases: a rebase
    that applied cleanly keeps it, any edit to the run's own change moves it, whitespace
    (Python indentation) and binary content included (``--verbatim``, ``--binary``)."""
    diff = _out(wt, "diff-tree", "-p", "--binary", "--no-renames", "--full-index", base, tree,
                timeout=120)
    if not diff.strip():
        return ""
    out = _out(wt, "patch-id", "--verbatim", input_text=diff).split()
    return out[0] if out else ""


def _patch_id(wt, a: str, b: str, run_id: str) -> str:
    diff = _out(wt, "diff", "--binary", "--no-renames", a, b, "--", ".",
                f":(exclude){deliverable_prefix(run_id).rstrip('/')}", timeout=120)
    if not diff.strip():
        return ""
    return _out(wt, "patch-id", "--stable", input_text=diff).split(" ")[0].strip()


# ── sync (before the landing, §7.2) ───────────────────────────────────────────────
def _unmerged(wt) -> "list[str]":
    out = _out(wt, "diff", "--name-only", "--diff-filter=U", "-z")
    return sorted(p for p in out.split("\0") if p)


def _rebase_onto(wt) -> "str | None":
    for d in ("rebase-merge", "rebase-apply"):
        f = _git_path(wt, d) / "onto"
        if f.is_file():
            return f.read_text(encoding="utf-8").strip()
    return None


def _stopped(p: subprocess.CompletedProcess) -> str:
    """git's own reason a rebase stopped: the first line of its message and its fatal: /
    error: lines (an identity error puts its fatal line after a long hint), at most 300
    characters."""
    lines = [ln.strip() for ln in ((p.stderr or "").strip() or (p.stdout or "")).splitlines()
             if ln.strip()]
    if not lines:
        return f"git rebase exited {p.returncode}"
    picked = [lines[0]] + [ln for ln in lines[1:] if ln.startswith(("fatal:", "error:"))]
    return " | ".join(picked)[:300]


def sync(run_id: str, entry: dict, main: "str | Path", onto: "str | None" = None) -> dict:
    """Rebase the run's change set onto the integration branch, or onto the commit *onto*
    when given (a local run's landing on the latest upstream, the engine's pinned
    ``core/upstream_start.landing_point``: a commit the branch's upstream has and the main
    checkout is only behind; the landing then fast-forwards main to it first:
    ``land`` here, core/run_protocol/landing ``_catch_up`` for the engine). Mutates *entry*
    (base / pre_sync_tip) on success. Returns {"status": "noop"|"rebased", "base",
    "patch_changed"} or raises WorktreeError: 'conflict' (rebase left in progress,
    ``unmerged`` listed), 'rebase_stopped' (git stopped the rebase with no unmerged path,
    e.g. no committer identity: git's reason; a first rebase is aborted and the worktree
    is back at its base, unless the abort fails too, which the message says; a
    ``--continue`` keeps the rebase and its resolution in progress),
    'untracked_collision', 'worktree_invalid'. A stop is a conflict only when git left
    unmerged paths: anything else is reported with git's reason, never as a conflict."""
    latest = onto                              # the parameter; ``onto`` is git's below
    wt = validate(run_id, entry, main)
    old_base = entry["base"]
    onto = _rebase_onto(wt)
    restore_invariant(run_id, entry, wt)
    if onto:                                   # re-entry after the model resolved conflicts
        left = _unmerged(wt)
        if left:
            raise WorktreeError("conflict", "rebase conflicts are not resolved yet",
                                unmerged=left, worktree=str(wt), unresolved=True)
        p = git(wt, "rebase", "--continue", timeout=300)
        if p.returncode != 0:
            left = _unmerged(wt)
            if left:
                raise WorktreeError("conflict", "the next commit of the rebase conflicts",
                                    unmerged=left, worktree=str(wt))
            if _rebase_onto(wt):
                # kept in progress: the resolution made so far stays; the next land
                # continues the rebase once git's reason is fixed
                raise WorktreeError("rebase_stopped", "the rebase stopped without a conflict "
                                    f"(it stays in progress): {_stopped(p)}", worktree=str(wt))
            raise WorktreeError("git_failed", (p.stderr or p.stdout).strip()[:300])
        return _finish_rebase(run_id, entry, wt, onto, old_base)
    if latest is not None and not re.fullmatch(r"[0-9a-f]{40}(?:[0-9a-f]{24})?", str(latest)):
        raise WorktreeError("worktree_invalid", f"{str(latest)[:60]!r} is not a commit id")
    target = _rev(main, latest if latest is not None else entry["integration_branch"])
    if target == old_base:
        return {"status": "noop", "base": old_base, "patch_changed": False}
    if git(wt, "merge-base", "--is-ancestor", target, old_base).returncode == 0 \
            and _on_upstream(main, entry, old_base):
        # the run started from the upstream's tip and the main checkout is only behind
        # it (``create``): nothing to rebase onto; ``land`` fast-forwards main first. A
        # base the upstream does not have (main was reset behind a run that started at
        # its own HEAD) is not that: it is refused below, as a rewritten branch
        return {"status": "noop", "base": old_base, "patch_changed": False, "main_behind": True}
    folded = _fold_hand_commits(run_id, wt, old_base)
    if _symbolic_head(wt) != branch_ref(run_id) or _rev(wt, "HEAD") != old_base:
        raise WorktreeError("worktree_invalid", "worktree HEAD is not the run's base "
                            "(was something committed by hand?)")
    # an explicit *onto* the base is not an ancestor of: the engine moves a worktree it put on
    # an upstream commit back onto main's HEAD (the person moved main past that commit), so
    # only the run's own change is carried over (``rebase --onto``), never that commit's
    across = latest is not None and \
        git(wt, "merge-base", "--is-ancestor", old_base, target).returncode != 0
    if not across and git(wt, "merge-base", "--is-ancestor", old_base, target).returncode != 0:
        from core import upstream_start
        up = upstream_start.upstream(main, entry["integration_branch"])
        if up is not None and _on_upstream(main, entry, old_base):
            short = entry["integration_branch"].replace("refs/heads/", "")
            raise WorktreeError("worktree_invalid", f"the run started from {old_base[:12]} on "
                                f"{up['remote']}/{up['branch']}, and the main checkout's {short} has "
                                "commits its upstream lacks: bring it up to date with its upstream "
                                "(git pull --rebase), then land again")
        raise WorktreeError("worktree_invalid", "base is not an ancestor of the integration "
                            "branch (was it rewritten?)")
    tree = change_tree(wt, run_id)
    snap = _snapshot(wt, old_base, tree, f"swarm: pre-sync snapshot of {run_id}")
    entry["pre_sync_tip"] = snap
    _out(wt, "reset", "-q", "--mixed", snap)
    try:
        p = git(wt, "rebase", "-q", *(("--onto", target, old_base) if across else (target,)),
                timeout=300)
    except WorktreeError:
        git(wt, "rebase", "--abort")
        git(wt, "reset", "-q", "--soft", old_base)   # back to the invariant
        raise
    if p.returncode != 0:
        err = (p.stderr or p.stdout)
        if _rebase_onto(wt):
            left = _unmerged(wt)
            if left:
                raise WorktreeError("conflict", "rebase onto the latest integration branch "
                                    "conflicts", unmerged=left, worktree=str(wt))
            # stopped with nothing to resolve (no committer identity, ...): nothing for the
            # run to do in the worktree, so it goes back to the invariant with git's reason
            aborted = git(wt, "rebase", "--abort")
            if aborted.returncode != 0 or _rebase_onto(wt):
                raise WorktreeError("rebase_stopped", "the rebase onto the latest integration "
                                    f"branch stopped without a conflict: {_stopped(p)}; and it "
                                    "could not be aborted (it stays in progress): "
                                    f"{_stopped(aborted)}", worktree=str(wt))
            git(wt, "reset", "-q", "--soft", old_base)
            raise WorktreeError("rebase_stopped", "the rebase onto the latest integration "
                                f"branch stopped without a conflict: {_stopped(p)}")
        git(wt, "reset", "-q", "--soft", old_base)   # back to the invariant
        if "untracked working tree files would be overwritten" in err:
            raise WorktreeError("untracked_collision", "un-added files collide with files the "
                                "integration branch added — git add or delete them",
                                files=_overwritten_list(err))
        raise WorktreeError("git_failed", err.strip()[:300])
    result = _finish_rebase(run_id, entry, wt, target, old_base)
    if folded:
        result["folded_commits"] = folded
    return result


def landing_base(main: "str | Path", branch_ref: "str | None", base: "str | None",
                 trusted: "Iterable[str]" = ()) -> "str | None":
    """The commit the main checkout *main* stands at for the landing of a run on *base*
    (LG-4's ``landing_bases``): its HEAD, or *base* when *base* is one of *trusted*, it is
    on *branch_ref*, its HEAD is only behind *base* and *base* is a commit the branch's
    upstream has (``_on_upstream``): the landing fast-forwards it there first (the run
    started from the upstream's tip, or its landing rebased onto it: ``sync``'s *onto*), so
    the landed commit is still a fast-forward of the code tested on *base*. *trusted*: the
    upstream commits the engine itself saw right after its own fetch (the run's recorded
    start, its landing's kept commit), never the live remote-tracking ref alone, which a
    command in a worktree can write. None when HEAD cannot be read."""
    p = git(main, "rev-parse", "--verify", "-q", "HEAD^{commit}")
    head = p.stdout.strip() if p.returncode == 0 else None
    if (head and base and branch_ref and head != base and base in set(trusted)
            and _symbolic_head(main) == branch_ref
            and git(main, "merge-base", "--is-ancestor", head, base).returncode == 0
            and _on_upstream(Path(main), {"integration_branch": branch_ref}, base)):
        return base
    return head


def _on_upstream(main: Path, entry: dict, base: str) -> bool:
    """*base* is a commit the main checkout's branch's upstream has (core/upstream_start):
    a run that started there may fast-forward a main only behind it to it, since that
    brings only the upstream's own commits; any other commit main lacks is not moved to."""
    from core import upstream_start
    up = upstream_start.upstream(main, entry["integration_branch"])
    return up is not None and upstream_start.behind_only(main, base, up["ref"])


def _fold_hand_commits(run_id: str, wt: Path, base: str) -> int:
    """Commits made by hand on the run branch on top of its base: fold them back into
    the run's change (``reset --soft base``: the index and every file keep their
    content; the commits stay in the reflog), so the sync rebases the change as usual
    instead of refusing (design 2026-11-01-pipeline-delivery-friction N3). Returns how
    many commits were folded; 0 when HEAD is the base, not on the run branch, or not a
    descendant of the base (then the sync refuses as before)."""
    try:
        head = _rev(wt, "HEAD")
    except WorktreeError:
        return 0
    if head == base or _symbolic_head(wt) != branch_ref(run_id):
        return 0
    if git(wt, "merge-base", "--is-ancestor", base, head).returncode != 0:
        return 0
    count = _out(wt, "rev-list", "--count", f"{base}..{head}").strip()
    _out(wt, "reset", "-q", "--soft", base)
    return int(count or 0)


def restore_invariant(run_id: str, entry: dict, wt: Path) -> bool:
    """Re-enter cleanly after an interrupted sync (killed, timed out, or the model ran
    ``git rebase --abort``): HEAD left on the pre-sync snapshot S (parent = base) with no
    rebase in progress → ``reset --soft base``. The change itself is untouched (S's tree
    is the working state). Returns True when it repaired something."""
    snap = entry.get("pre_sync_tip")
    base = entry.get("base")
    if not snap or not base or _rebase_onto(wt):
        return False
    try:
        head = _rev(wt, "HEAD")
        if head != snap or _rev(wt, f"{snap}^") != base \
                or _symbolic_head(wt) != branch_ref(run_id):
            return False
    except WorktreeError:
        return False
    _out(wt, "reset", "-q", "--soft", base)
    logger.warning("run %s: recovered an interrupted sync (HEAD back to base)", run_id)
    return True


def _overwritten_list(err: str) -> "list[str]":
    lines = err.splitlines()
    out, on = [], False
    for ln in lines:
        if "would be overwritten" in ln:
            on = True
            continue
        if on:
            if not ln.startswith(("\t", " ")) or not ln.strip():
                break
            out.append(ln.strip())
    return out


def _finish_rebase(run_id: str, entry: dict, wt: Path, onto: str, old_base: str) -> dict:
    _out(wt, "reset", "-q", "--soft", onto)
    entry["base"] = onto
    new_tree = change_tree(wt, run_id)
    snap = entry.get("pre_sync_tip")
    changed = bool(snap) and _patch_id(wt, old_base, snap, run_id) != _patch_id(wt, onto, new_tree, run_id)
    return {"status": "rebased", "base": onto, "patch_changed": changed,
            "pre_sync_tip": snap}


# ── landing (deliver stage-complete, §7.4) ───────────────────────────────────
def path_check(wt: "str | Path", base: str, tree: str) -> "list[str]":
    """Paths the landing refuses (§7.4 step 1): gitlinks, .gitmodules, symlinks that are
    absolute or leave the repo, .gitattributes filter/diff/merge drivers, .git variants."""
    bad: list[str] = []
    raw = _out(wt, "diff-tree", "-r", "--no-renames", "-z", base, tree)
    fields = raw.split("\0")
    i = 0
    while i + 1 < len(fields):
        meta, rel = fields[i], fields[i + 1]
        i += 2
        if not meta.startswith(":"):
            continue
        new_mode = meta[1:].split(" ")[1] if len(meta[1:].split(" ")) > 1 else ""
        parts = rel.split("/")
        if new_mode == "160000":
            bad.append(f"{rel}: submodule (gitlink) changes are not landed")
        elif rel == ".gitmodules":
            bad.append(".gitmodules: submodule config changes are not landed")
        elif any(p.lower() in (".git",) or p.lower().startswith(".git~") for p in parts):
            bad.append(f"{rel}: a .git path component")
        elif new_mode == "120000":
            target = _out(wt, "cat-file", "-p", f"{tree}:{rel}").strip()
            dest = os.path.normpath(os.path.join(os.path.dirname(rel), target))
            if os.path.isabs(target) or dest.startswith(".."):
                bad.append(f"{rel}: symlink pointing outside the repo ({target})")
        elif parts[-1] == ".gitattributes":
            text = git(wt, "cat-file", "-p", f"{tree}:{rel}").stdout
            if re.search(r"\b(filter|diff|merge)=", text):
                bad.append(f"{rel}: declares a filter/diff/merge driver — needs a human review")
    return bad


def _integrate_lock(entry: dict):
    """One lock per target REPO (its git common dir), whatever key each run gave it."""
    from core.run_lock import run_lock
    common = str(entry.get("git_common_dir") or entry.get("repo_name"))
    d = wt_root() / ".integrate" / hashlib.sha256(common.encode()).hexdigest()[:16]
    return run_lock(d, timeout=INTEGRATE_LOCK_TIMEOUT_S)


def _blob(main: Path, rev: str, rel: str) -> "bytes | None":
    """Bytes of *rel* at *rev* ("" = the index), None when it is not there. cat-file, not
    show: ``git show HEAD:app/[i].py`` for a path absent at HEAD falls back to treating the
    argument as a pathspec glob and exits 0 with no output, so a missing file read as
    empty bytes."""
    p = subprocess.run(["git", "-C", str(main), "cat-file", "blob", f"{rev}:{rel}"],
                       capture_output=True,
                       timeout=60, env={**os.environ, **_GIT_ENV})
    return p.stdout if p.returncode == 0 else None


_LAST_CARRY_BACKUP: "dict[str, str]" = {}


def _three_way(ours: bytes, base: bytes, theirs: bytes) -> "bytes | None":
    """The 3-way rule landing (_dirty_merge_plan) uses:
    ``git merge-file`` of *ours* and *theirs* against *base* → the merged bytes, or None
    for a binary input or a conflict."""
    if b"\0" in ours or b"\0" in base or b"\0" in theirs:
        return None
    tmp = Path(tempfile.mkdtemp(prefix="swarm-3way-"))
    try:
        for name, data in (("ours", ours), ("base", base), ("theirs", theirs)):
            (tmp / name).write_bytes(data)
        r = subprocess.run(["git", "merge-file", "-p", str(tmp / "ours"), str(tmp / "base"),
                            str(tmp / "theirs")], capture_output=True, timeout=60)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return r.stdout if r.returncode == 0 else None


def _dirty_merge_plan(main: Path, base: str, n: str, files: "list[str]",
                      run_id: str) -> "list[tuple[str, bytes, bytes, bytes, bytes]]":
    """Uncommitted edits in the main checkout (another session's) to files this run
    changes: ``git merge --ff-only`` refuses them, which blocked every landing while
    any session worked in main. Plan instead to carry them over: per file
    (rel, their bytes, base bytes, 3-way merge of theirs + the run's change, the run's bytes). Raises
    WorktreeError('blocked_by_uncommitted') — touching nothing — when an edit is
    staged, binary, a deletion, or does not merge cleanly."""
    unstaged = {p for p in _out(main, "diff", "--name-only", "-z").split("\0") if p}
    staged = {p for p in _out(main, "diff", "--cached", "--name-only", "-z").split("\0") if p}
    hit = sorted((unstaged | staged) & set(files))
    if not hit:
        return []
    plan, bad = [], []
    for rel in hit:
        cur_p = main / rel
        base_b, new_b = _blob(main, base, rel), _blob(main, n, rel)
        if (rel in staged or base_b is None or new_b is None or not cur_p.is_file()
                or cur_p.is_symlink()):
            bad.append(rel)
            continue
        cur_b = cur_p.read_bytes()
        merged = _three_way(cur_b, base_b, new_b)
        if merged is None:
            bad.append(rel)
            continue
        plan.append((rel, cur_b, base_b, merged, new_b))
    if bad:
        raise WorktreeError("blocked_by_uncommitted", "uncommitted changes in the main "
                            "checkout overlap this run's files and cannot be merged "
                            "automatically", files=bad)
    # their bytes go to disk first: nothing below may lose them (STEERING #20)
    keep = ledger_root() / run_id / "main-uncommitted" / time.strftime("%Y%m%dT%H%M%S")
    for rel, cur_b, *_rest in plan:
        dst = keep / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(cur_b)
    _LAST_CARRY_BACKUP[run_id] = str(keep)
    return plan


def _replace_bytes(path: Path, data: bytes) -> None:
    """Write *data* over *path* atomically (temp file + rename), keeping its mode."""
    tmp = path.with_name(f".{path.name}.swarm-{os.getpid()}.tmp")
    tmp.write_bytes(data)
    try:
        shutil.copymode(path, tmp)
    except OSError:
        pass
    os.replace(tmp, path)


def _merge_carrying(main: Path, n: str, plan, run_id: "str | None" = None
                    ) -> subprocess.CompletedProcess:
    """``git merge --ff-only n`` with the planned uncommitted files carried over: each
    is set back to base (refused if it changed since planned), the merge runs, then
    each gets the 3-way result. If the merge fails or raises, their bytes go back
    (whether git left the file at base or already at the run's version). A file a third
    writer changed in between is left as that writer left it; their planned bytes are
    in the ledger copy either way. *run_id*: the merge writes the landing stamp of
    ``run/<run_id>`` (core/session_landings.stamp) so the turn's changes card reads it."""
    reset: "list[tuple[str, bytes, bytes, bytes, bytes]]" = []
    m = None
    try:
        for item in plan:
            rel, cur_b, base_b, _m, _n = item
            if (main / rel).read_bytes() != cur_b:
                raise WorktreeError("blocked_by_uncommitted", "an uncommitted file in the "
                                    "main checkout changed while landing", files=[rel])
            _replace_bytes(main / rel, base_b)
            reset.append(item)
        env = None
        if run_id is not None:
            from core.session_landings import stamp
            # the entry must be written whatever the repo's core.logAllRefUpdates (git()
            # drops inherited GIT_CONFIG_*; these are the merge's own)
            env = {"GIT_REFLOG_ACTION": stamp(f"run/{run_id}", _rev(main, "HEAD")),
                   "GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "core.logAllRefUpdates",
                   "GIT_CONFIG_VALUE_0": "always"}
        m = git(main, "merge", "-q", "--ff-only", n, timeout=120, env=env)
    finally:
        ok = m is not None and m.returncode == 0
        for rel, cur_b, base_b, merged, new_b in reset:
            p = main / rel
            now = p.read_bytes() if p.is_file() else None
            if ok and now == new_b:
                _replace_bytes(p, merged)          # their edit + the run's change
            elif not ok and now in (base_b, new_b):
                _replace_bytes(p, cur_b)           # nothing landed: exactly what they had
    return m


def _main_busy(main: Path, entry: dict) -> "str | None":
    if _symbolic_head(main) != entry.get("integration_branch"):
        return "main checkout is not on the integration branch"
    b = busy_state(main)
    return f"main checkout has {b} in progress" if b else None


def land(run_id: str, entry: dict, main: "str | Path", message: str, expect_tree: str,
         write_b: "Callable[[Path], list] | None" = None,
         still_live: "Callable[[], bool] | None" = None) -> dict:
    """Final commit N in the worktree (parent C == base, full git hooks) + native
    ``git merge --ff-only N`` in the main checkout. Uncommitted edits in main to the
    run's files (another session's) are carried over by a clean 3-way merge (backed up
    to the ledger first), else the landing is refused (_dirty_merge_plan). A main that is
    only behind the run's base, a commit its upstream has (the run started from its
    upstream's tip, ``create``; ``_on_upstream``), is fast-forwarded to that base first (core/upstream_start ``fast_forward``: on its
    branch, no operation in progress, and git refusing to overwrite an uncommitted change;
    else needs_resync, saying why). On ANY
    failure the worktree goes back to HEAD == base, main's HEAD is unchanged (but for that
    fast-forward to commits its upstream already has) and those edits are back as they
    were. Mutates *entry* on success (state integrated). Returns
    {"sha", "files", "commit_s", "merge_s", "carried_uncommitted", "carried_backup"};
    raises WorktreeError
    with code changed_since_review | needs_resync | main_checkout_busy |
    blocked_by_uncommitted | busy | commit_slow | path_rejected | untracked_new_files."""
    main = Path(os.path.realpath(str(main)))
    wt = validate(run_id, entry, main)
    base = entry["base"]
    if _rebase_onto(wt) or _unmerged(wt):
        raise WorktreeError("conflict", "a rebase is in progress — finish or abort it, then run land again")
    if _rev(wt, "HEAD") != base:
        raise WorktreeError("worktree_invalid", "worktree HEAD is not the run's base")
    left = untracked_new_files(wt, run_id)
    if left:
        raise WorktreeError("untracked_new_files", "un-added new files in the worktree",
                            files=left, worktree=str(wt))
    tree = change_tree(wt, run_id)
    if tree != expect_tree:
        raise WorktreeError("changed_since_review", "the change differs from the tree that "
                            "was tested and reviewed")
    tip = _rev(main, entry["integration_branch"])
    if tip != base and git(main, "merge-base", "--is-ancestor", tip, base).returncode == 0 \
            and _on_upstream(main, entry, base):
        # the run started from the upstream's tip (``create``) and main is only behind it:
        # main is fast-forwarded to that start first, as a pull would (the commits are the
        # upstream's own); a main that may not follow it is left as it is, and said
        from core import upstream_start
        from core.run_lock import RunLockTimeout
        try:
            with _integrate_lock(entry):
                why = upstream_start.fast_forward(main, entry["integration_branch"], base,
                                                  uncommitted_ok=True)
        except RunLockTimeout as exc:
            raise WorktreeError("busy", "another run is landing into this repo") from exc
        if why:
            raise WorktreeError("needs_resync", f"the run started from {base[:12]} on the main "
                                f"checkout's upstream, which the main checkout is behind, and it "
                                f"could not be fast-forwarded there: {why}; bring it up to date "
                                "(git pull --ff-only), then land again")
    if _rev(main, entry["integration_branch"]) != base:
        raise WorktreeError("needs_resync", "the integration branch moved since the last sync")
    why = _main_busy(main, entry)
    if why:
        raise WorktreeError("main_checkout_busy", why)
    bad = path_check(wt, base, tree)
    if bad:
        raise WorktreeError("path_rejected", "landing refused for some paths", paths=bad)
    files = changed_paths(wt, base, tree)
    if not files:
        raise WorktreeError("nothing_to_land", "the run changed nothing in this repo")
    try:
        b_paths = list(write_b(wt) or []) if write_b else []
        _out(wt, "add", "-u")
        if b_paths:
            _out(wt, "add", "--", *b_paths)
        t0 = time.monotonic()
        try:
            p = git(wt, "commit", "-q", "-m", message, timeout=COMMIT_TIMEOUT_S)
        except WorktreeError as exc:
            if exc.code == "git_timeout":
                raise WorktreeError("commit_slow", f"the final commit took over "
                                    f"{COMMIT_TIMEOUT_S:.0f}s and was stopped") from exc
            raise
        commit_s = round(time.monotonic() - t0, 2)
        if p.returncode != 0:
            raise WorktreeError("commit_failed", (p.stderr or p.stdout).strip()[:400])
        n = _rev(wt, "HEAD")
        if _rev(wt, "HEAD^") != base:
            raise WorktreeError("worktree_invalid", "final commit's parent is not the base")
        if still_live is not None and not still_live():
            raise WorktreeError("run_not_live", "the run was cancelled before landing")
        from core.run_lock import RunLockTimeout
        carried: "list[str]" = []
        carried_backup = None
        try:
            with _integrate_lock(entry):
                plan = _dirty_merge_plan(main, base, n, files, run_id)
                t1 = time.monotonic()
                m = _merge_carrying(main, n, plan, run_id)
                merge_s = round(time.monotonic() - t1, 2)
                carried = [rel for rel, *_ in plan] if m.returncode == 0 else []
                carried_backup = _LAST_CARRY_BACKUP.pop(run_id, None) if carried else None
        except RunLockTimeout as exc:
            raise WorktreeError("busy", "another run is landing into this repo") from exc
        if m.returncode != 0:
            err = (m.stderr or m.stdout)
            if "would be overwritten" in err:
                raise WorktreeError("blocked_by_uncommitted", "uncommitted changes in the main "
                                    "checkout overlap this run's files",
                                    files=_overwritten_list(err) or None)
            if "Not possible to fast-forward" in err or "not possible to fast-forward" in err:
                raise WorktreeError("needs_resync", "the integration branch moved")
            if "index.lock" in err:
                raise WorktreeError("busy", "the main checkout's index is locked")
            raise WorktreeError("merge_failed", err.strip()[:400])
    except BaseException:
        git(wt, "reset", "-q", "--soft", base)
        raise
    entry.update(state="integrated", integrated={"sha": n, "at": _now_iso()}, base=n)
    return {"sha": n, "files": files + [p for p in b_paths if p not in files],
            "commit_s": commit_s, "merge_s": merge_s, "carried_uncommitted": carried,
            "carried_backup": carried_backup}


# ── the main checkout's uncommitted changes (main_dirty_scan) ─────────────────
def main_dirty(main: "str | Path") -> "list[dict]":
    """Every uncommitted change in the main checkout: {path, status, staged}; status
    modified | added | deleted | untracked | conflicted (renames as their two paths,
    ignored files left out). Raises WorktreeError when git fails."""
    # GIT_OPTIONAL_LOCKS=0: a status here runs after every Bash call (main_dirty_scan);
    # its index refresh must never hold main's index.lock against another writer
    p = git(main, "status", "--porcelain=v1", "-z", "--untracked-files=all", "--no-renames",
            timeout=20, env={"GIT_OPTIONAL_LOCKS": "0"})
    if p.returncode != 0:
        raise WorktreeError("git_failed", (p.stderr or p.stdout).strip()[:300])
    out = []
    for rec in p.stdout.split("\0"):
        if len(rec) < 4:
            continue
        x, y, path = rec[0], rec[1], rec[3:]
        if x == "?":
            out.append({"path": path, "status": "untracked", "staged": False})
            continue
        if "U" in (x, y) or (x, y) in (("A", "A"), ("D", "D")):
            status = "conflicted"
        elif "D" in (x, y):
            status = "deleted"
        elif "A" in (x, y):
            status = "added"     # y == "A": intent-to-add (`git add -N`), nothing staged
        else:
            status = "modified"
        out.append({"path": path, "status": status, "staged": x not in (" ", "?")})
    return out


# ── release, snapshot, ledger (§8.1) ─────────────────────────────────────────
def snapshot_to_ledger(run_id: str, entry: dict, main: "str | Path", reason: str) -> Path:
    """Snapshot EVERY unignored file of the worktree (rebase in progress included, not
    aborted) into ``ledger/<run_id>/<repo>/`` as bundle + binary diff, and VERIFY the
    bundle restores the same tree. Raises WorktreeError('snapshot_failed') — the
    caller then keeps the worktree."""
    repo_name = entry["repo_name"]
    wt = wt_path(run_id, repo_name)
    main = Path(os.path.realpath(str(main)))
    dest = ledger_root() / run_id / repo_name
    dest.mkdir(parents=True, exist_ok=True)
    fd, idx = tempfile.mkstemp(prefix="swarm-snap-idx-")
    os.close(fd)
    os.unlink(idx)
    env = {"GIT_INDEX_FILE": idx}
    ref = f"refs/swarm-ledger/{run_id}/{repo_name}"
    try:
        head = _rev(wt, "HEAD")
        _out(wt, "read-tree", head, env=env)
        # A dependency link already ignored (info/exclude) must NOT be named again:
        # git refuses `add` when a pathspec — even an :(exclude) one — names an ignored
        # path ("paths are ignored", rc=1), and the whole snapshot then failed. Only a
        # link git would otherwise pick up is excluded explicitly.
        _out(wt, "add", "-A", "--", ".", *(f":(exclude){d}" for d in dep_links(wt)
                                            if os.path.lexists(wt / d) and not _ignored(wt, d)),
             env=env, timeout=300)
        tree = _out(wt, "write-tree", env=env).strip()
        change, unadded = None, None   # None: restore by hand (README)
        if busy_state(wt) is None and head == entry.get("base"):
            try:  # what was IN the change set vs merely on disk (a restore keeps the split)
                change, unadded = change_tree(wt, run_id), untracked_new_files(wt, run_id)
            except WorktreeError:
                change, unadded = None, None
        snap = _snapshot(wt, head, tree, f"swarm: ledger snapshot of {run_id} ({reason})")
        base = entry.get("base") or head
        prereq = _out(wt, "merge-base", base, snap).strip() or base
        _out(main, "update-ref", ref, snap)
        bundle = dest / "worktree.bundle"
        _out(main, "bundle", "create", str(bundle), ref, f"^{prereq}", timeout=300)
        (dest / "changes.diff").write_text(
            _out(wt, "diff", "--binary", prereq, snap, timeout=300), encoding="utf-8")
        _verify_bundle(main, bundle, ref, tree)
        meta = {"run_id": run_id, "repo_name": repo_name, "base": prereq, "snapshot": snap,
                "tree": tree, "reason": reason, "at": _now_iso(),
                "integration_branch": entry.get("integration_branch"),
                "change_tree": change, "unadded": unadded,
                "git_common_dir": entry.get("git_common_dir")}
        (dest / "meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
        (dest / "README.md").write_text(_LEDGER_README.format(**meta), encoding="utf-8")
        return dest
    except WorktreeError as exc:
        raise WorktreeError("snapshot_failed", f"ledger snapshot failed: {exc.message}") from exc
    finally:
        if os.path.exists(idx):
            os.unlink(idx)
        git(main, "update-ref", "-d", ref)


def _verify_bundle(main: Path, bundle: Path, ref: str, tree: str) -> None:
    if git(main, "bundle", "verify", str(bundle), timeout=120).returncode != 0:
        raise WorktreeError("snapshot_failed", "git bundle verify failed")
    tmp = Path(tempfile.mkdtemp(prefix="swarm-ledger-check-"))
    try:
        _out(tmp, "init", "-q", "--bare", ".")
        alt = Path(_common_dir(main)) / "objects"
        (tmp / "objects" / "info").mkdir(parents=True, exist_ok=True)
        (tmp / "objects" / "info" / "alternates").write_text(str(alt) + "\n", encoding="utf-8")
        _out(tmp, "fetch", "-q", str(bundle), f"{ref}:refs/check", timeout=300)
        if _out(tmp, "rev-parse", "refs/check^{tree}").strip() != tree:
            raise WorktreeError("snapshot_failed", "restored snapshot tree differs")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


_LEDGER_README = """# Ledger snapshot of {run_id} / {repo_name}

The run ended ({reason}) before its change was integrated. The worktree was deleted
only after this snapshot was verified to restore the same tree.

- base: `{base}` (integration branch {integration_branch})
- snapshot commit: `{snapshot}` (tree `{tree}`), inside `worktree.bundle`
- preserved branch: `run/{run_id}`
- `changes.diff`: the same change as a binary diff, for reading

Restore:

    git worktree add /path/chosen-by-user run/{run_id}

The branch, bundle and diff have no time-based expiry. Only an explicitly authorized
`discard_snapshot` action may delete them.
"""


def _admin_dir_for(main: Path, path: Path) -> "Path | None":
    """The ``$GIT_COMMON_DIR/worktrees/<x>`` directory whose gitdir points at *path*
    (its name follows the path's last segment, not the run id)."""
    root = Path(_common_dir(main)) / "worktrees"
    if not root.is_dir():
        return None
    for d in root.iterdir():
        try:
            gd = (d / "gitdir").read_text(encoding="utf-8").strip()
        except OSError:
            continue
        if os.path.realpath(os.path.dirname(gd)) == str(path):
            return d
    return None


def _safe_to_touch(run_id: str, repo_name: str, main: Path) -> Path:
    """The derived path, after proving it is a real (non-symlinked) location that git
    has registered as this run's worktree. Anything else is refused: a planted symlink
    could otherwise point a delete at the main checkout."""
    path = wt_path(run_id, repo_name)
    if os.path.lexists(path):
        if not _no_symlinks(path) or os.path.realpath(str(path)) != str(path):
            raise WorktreeError("worktree_invalid", f"{path} crosses a symlink — not touched")
        if is_listed(main, path) is not True:
            raise WorktreeError("worktree_invalid", f"{path} is not a registered linked "
                                "worktree of this repo — not touched")
    return path


def is_listed(main, path: "str | Path") -> "bool | None":
    """True/False: *path* is / is not a LINKED worktree of *main* (any branch, detached
    included; never the main worktree itself). None: git could not tell."""
    return _listed(main, path)[0]


def _listed(main, path) -> "tuple[bool | None, str]":
    """``is_listed`` plus, when it is None, what git said."""
    want = os.path.realpath(str(path))
    try:
        items = _worktree_list(main)
    except WorktreeError as exc:
        return None, exc.message
    return any(w.get("path") == want for w in items[1:]) and items[0].get("path") != want, ""


def _registration(wd) -> "tuple[Path | None, bool | None, str]":
    """(main checkout, ``is_listed``, why git could not tell) for a dir under WT_ROOT."""
    try:
        common = _common_dir(wd)
    except WorktreeError as exc:
        return None, None, exc.message
    if os.path.basename(common) != ".git":
        return None, None, f"its git common dir {common} is no main checkout's .git"
    main = Path(common).parent
    return (main, *_listed(main, wd))


def _remove(run_id: str, entry: dict, main: Path, merged: bool,
            *, keep_branch: bool = False) -> None:
    path = _safe_to_touch(run_id, entry["repo_name"], main)
    for rel in (*dep_links(path), *entry.get("dep_links", ())):  # they point INTO main: drop them first
        unlink_entries(path / rel, main / rel)
    if path.exists():
        p = git(main, "worktree", "remove", "--force", str(path), timeout=120)
        if p.returncode != 0:
            # never fall back to rmtree: git refusing means this is not what we think it is
            raise WorktreeError("remove_failed", f"git worktree remove refused {path}: "
                                f"{(p.stderr or p.stdout).strip()[:200]}")
    admin = _admin_dir_for(main, path)
    if admin is not None:
        shutil.rmtree(admin, ignore_errors=True)
    if not keep_branch:
        git(main, "branch", "-q", "-d" if merged else "-D", branch_name(run_id))
    refs = git(main, "for-each-ref", "--format=%(refname)", f"refs/run/{run_id}/").stdout
    for r in refs.split():
        git(main, "update-ref", "-d", r)
    parent = path.parent
    try:
        if parent.is_dir() and not os.path.islink(parent) \
                and all(c.name == _WS_STAMP for c in parent.iterdir()):
            (parent / _WS_STAMP).unlink(missing_ok=True)
            parent.rmdir()
    except OSError:
        pass


def release(run_id: str, run_state: dict, mains: "dict[str, Path]", reason: str,
            landed: "set[str] | None" = None) -> "list[dict]":
    """Release every worktree of a run (§8.1). Integrated → remove; active → verified
    ledger snapshot, then remove; snapshot failure → keep and report. Mutates the
    entries in ``run_state["worktrees"]``. *mains*: repo_name → main checkout."""
    results = []
    for entry in run_state.get("worktrees") or []:
        if not isinstance(entry, dict) or entry.get("state") == "released":
            continue
        name = entry.get("repo_name")
        main = mains.get(name)
        if main is None:
            results.append({"repo": name, "ok": False, "error": "main checkout unknown"})
            continue
        try:
            path = _safe_to_touch(run_id, name, main)
            if not entry.get("git_common_dir"):
                # a row written before the field existed: record the common dir of the
                # main git named for it, so _sweep_branches finds its run/<id> branch
                # once the worktree is gone (it names mains only from this field)
                entry["git_common_dir"] = _common_dir(main)
            # *landed*: the repos the run's SIGNED landing says landed; a row claiming
            # "integrated" for any other repo is snapshotted like an active one
            if entry.get("state") == "integrated" and (landed is None or name in landed):
                _remove(run_id, entry, main, merged=True)
                entry.update(state="released", released_at=_now_iso())
                results.append({"repo": name, "ok": True, "integrated": True})
                continue
            ledger = None
            if path.exists():
                ledger = snapshot_to_ledger(run_id, entry, main, reason)
            _remove(run_id, entry, main, merged=False, keep_branch=True)
            entry.update(state="released", released_at=_now_iso(),
                         branch=branch_name(run_id),
                         ledger=str(ledger) if ledger else None, release_reason=reason)
            results.append({"repo": name, "ok": True, "integrated": False,
                            "ledger": str(ledger) if ledger else None})
        except WorktreeError as exc:
            results.append({"repo": name, "ok": False, "error": exc.message})
    # the run's base copies (pipeline-v1 base-tree, friction design D6) go with it
    from core.run_protocol import base_tree
    base_tree.remove(run_id)
    return results


# ── goal-cycle anchors (§6.3) ────────────────────────────────────────────────
_MARK_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")


def mark(run_id: str, entry: dict, main, name: str) -> str:
    """Snapshot the current change set as ``refs/run/<run_id>/marks/<name>``."""
    if not _MARK_RE.fullmatch(name or ""):
        raise WorktreeError("bad_mark", f"invalid mark name {name!r}")
    wt = validate(run_id, entry, main)
    snap = _snapshot(wt, _rev(wt, "HEAD"), change_tree(wt, run_id), f"swarm: mark {name}")
    _out(wt, "update-ref", f"refs/run/{run_id}/marks/{name}", snap)
    return snap


def diff_since(run_id: str, entry: dict, main, name: "str | None", stat: bool = False) -> str:
    """Diff of the change set since mark *name* (None = since base)."""
    wt = validate(run_id, entry, main)
    if name is None:
        start = entry["base"]
    else:
        if not _MARK_RE.fullmatch(name):
            raise WorktreeError("bad_mark", f"invalid mark name {name!r}")
        start = _rev(wt, f"refs/run/{run_id}/marks/{name}")
    tree = change_tree(wt, run_id)
    args = ["diff", "--no-renames"] + (["--stat"] if stat else ["--binary"])
    return _out(wt, *args, start, tree, timeout=120)


# ── run discovery ────────────────────────────────────────────────────────────
def _iter_runs(workspace: "str | Path", ids: "set[str] | None" = None):
    """(run.json path, view) of every Pipeline v1 run; *ids*: only the run dirs named
    in it. A run.json without a protected contract is not a run and is skipped. The
    view is run.json overlaid with what an agent cannot write (``_signed_view``):
    id / project from the run directory, owner and status from the logged events,
    mode from the contract (re-audit 536bb62b / 99f96949). *view* is a shallow copy."""
    from core import run_index
    for r in run_index.runs(workspace):
        name = r.path.parent.name
        if not name.startswith("run_") or (ids is not None and name not in ids):
            continue
        view = _signed_view(r.path, r.data)
        if view is not None:
            yield r.path, view


# (data_dir, run_id) -> ((contract stat, events stat), logged fields)
_SIGNED: "dict[tuple[str, str], tuple[tuple, dict]]" = {}


def _file_identity(path: Path) -> tuple:
    try:
        st = path.stat()
        return (st.st_mtime_ns, st.st_size, st.st_ino)
    except OSError:
        return ()


def _signed_view(run_file: Path, data: dict) -> "dict | None":
    """*data* overlaid with the run's logged facts; None when the run has no protected
    contract (not a v1 run). A contract whose events cannot be verified yields
    ``_unreadable: True`` with a live status: every reader then keeps the run and
    claims nothing from it, never treats it as finished. One stat of the contract and
    of the event log per call; the events are folded again only when they changed."""
    from config import get_app_data_dir
    from core.run_protocol.contract import contract_path, read_contract
    rid, project = run_file.parent.name, run_file.parents[3].name
    data_dir = Path(get_app_data_dir())
    try:
        cpath = contract_path(data_dir, rid)
    except Exception as exc:  # noqa: BLE001 — not a v1 run id
        logger.debug("run %s: no contract path, not a v1 run: %s", rid, exc)
        return None
    if not cpath.exists():
        return None
    key = (_file_identity(cpath), _file_identity(cpath.parent / "events.jsonl"),
           # a batch in flight changes what the log reads as (re-audit c772dd92)
           _file_identity(cpath.parent / "events.jsonl.intent"))
    hit = _SIGNED.get((str(data_dir), rid))
    if hit is not None and hit[0] == key:
        logged = hit[1]
    else:
        try:
            contract = read_contract(data_dir, rid)
            from core.run_protocol.engine import RunEngine
            engine = RunEngine.load(data_dir=data_dir, workspace=run_file.parents[5],
                                    project=project, run_id=rid)
            state = engine.projection(allow_pending=True)
            repos_ = sorted((contract or {}).get("expected_repos") or [])
            landed: list = []
            if state.get("landing") in ("landed", "human_override"):
                commits = engine.landed_commits()
                if set(commits) == {"primary"} and len(repos_) == 1:
                    commits = {repos_[0]: commits["primary"]}
                landed = sorted(commits)
            events = engine.store.read_events()
            logged = {"session_id": engine.owner_session(), "status": state.get("status"),
                      "_last_event_at": (events[-1].get("at") if events else None),
                      "stages": dict(state.get("stages") or {}),
                      "worktree_mode": (contract or {}).get("mode"),
                      "created_at": (contract or {}).get("created_at"),
                      "_repos": repos_, "_landed": landed}
        except Exception:  # noqa: BLE001 — unverifiable: keep it, claim nothing
            logger.warning("run %s: logged state unreadable; kept, claims nothing", rid,
                           exc_info=True)
            logged = {"session_id": None, "status": "active", "_unreadable": True}
        _SIGNED[(str(data_dir), rid)] = (key, logged)
    view = {**data, "id": rid, "project": project, **logged}
    repos = logged.get("_repos")
    if repos is not None:   # only the contract's repos can have worktrees
        landed = set(logged.get("_landed") or ())
        by_repo: dict = {}
        for e in data.get("worktrees") or []:
            if not isinstance(e, dict) or e.get("repo_name") not in repos:
                continue
            name = e.get("repo_name")
            # "integrated" (removed WITHOUT a snapshot) only when the logged landing
            # says this repo landed; a forged row is treated as active, so it is
            # snapshotted before removal (re-audit 84b72ec1 HIGH)
            if e.get("state") == "integrated" and name not in landed:
                e = {**e, "state": "active"}
            # one row per repo, an active row first: a forged duplicate cannot hide the
            # repo's live worktree (B-e re-audit HIGH)
            if name not in by_repo or (e.get("state") == "active"
                                        and by_repo[name].get("state") != "active"):
                by_repo[name] = e
        view["worktrees"] = list(by_repo.values())
        # whether the run stopped claiming the session's writes comes from SIGNED facts
        # (a landed repo, or a logged status that ended), never from a row's state an
        # agent can write (B-e re-audit HIGH: a forged "released" row ended the claim)
        view["_settled"] = bool(landed) or logged.get("status") not in (
            "active", "awaiting_human", "reflecting", "paused")
    return view


def active_entries(data: dict) -> "list[dict]":
    if data.get("worktree_mode") != "isolated":
        return []
    return [e for e in data.get("worktrees") or []
            if isinstance(e, dict) and e.get("state") == "active"]


def active_worktree_roots(workspace: "str | Path") -> "list[tuple[str, str]]":
    """(worktree path, repo name) of every live isolated run (no git calls).

    Hot path (artifact drift / source classification, once per Canvas row): a run.json
    is parsed only when its (mtime_ns, size) changed since the last call, so the cost is
    one stat per run instead of reading + parsing the whole run history (1000+ files)."""
    import glob
    prefix = os.path.join(str(workspace), "")
    out = []
    seen = set()
    for f in glob.glob(os.path.join(str(workspace), "Projects", "*", ".artifacts", "runs",
                                    "run_*", "run.json")):
        seen.add(f)
        for rid, repo in _live_summary(f):
            try:
                p = wt_path(rid, repo)
            except WorktreeError:
                continue
            if p.is_dir():
                out.append((str(p), repo))
    with _LIVE_SUMMARY_LOCK:
        for gone in [k for k in _LIVE_SUMMARY if k.startswith(prefix) and k not in seen]:
            del _LIVE_SUMMARY[gone]
    return out


# run.json path -> ((mtime_ns, size), ((run_id, repo_name), ...)). Only a live run has
# entries; a terminal run caches () and is re-read only when its file changes.
_LIVE_SUMMARY: "dict[str, tuple[tuple[int, int], tuple[tuple[str, str], ...]]]" = {}
_LIVE_SUMMARY_LOCK = threading.Lock()


def _contract_repos(rid: str) -> "frozenset[str]":
    """The repo names of *rid*'s protected contract; empty when it has none."""
    try:
        from config import get_app_data_dir
        from core.run_protocol.contract import read_contract
        contract = read_contract(get_app_data_dir(), rid)
    except Exception as exc:  # noqa: BLE001 — not a v1 run id / unreadable
        logger.debug("run %s: contract unreadable, no repos: %s", rid, exc)
        return frozenset()
    if not isinstance(contract, dict):
        return frozenset()
    return frozenset(str(r) for r in contract.get("expected_repos") or [])


def _live_summary(f: str) -> "tuple[tuple[str, str], ...]":
    """(run_id, repo_name) of the active worktrees of the live run at *f*, or ()."""
    try:
        st = os.stat(f)
    except OSError:
        return ()
    key = (st.st_mtime_ns, st.st_size)
    with _LIVE_SUMMARY_LOCK:
        hit = _LIVE_SUMMARY.get(f)
    if hit is not None and hit[0] == key:
        return hit[1]
    try:
        data = json.loads(Path(f).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ()   # not cached: a half-written file is read again next call
    val: "tuple[tuple[str, str], ...]" = ()
    if isinstance(data, dict) and data.get("status") in _LIVE:
        # display only (source classification), never an authority: still, the run id
        # is its directory's and the repos are its protected contract's, not run.json's
        # (re-audit 84b72ec1). The contract is read only when run.json changed.
        rid = Path(f).parent.name
        repos = _contract_repos(rid)
        if repos:
            val = tuple((rid, str(e.get("repo_name"))) for e in active_entries(data)
                        if e.get("repo_name") in repos)
    with _LIVE_SUMMARY_LOCK:
        _LIVE_SUMMARY[f] = (key, val)
    return val


def own_isolated_run(session_id: str, workspace: "str | Path",
                     with_empty: bool = True,
                     ids: "set[str] | None" = None) -> "dict | None":
    """The isolated run THIS session is driving (§4.2: no time window): the most
    recently changed of ``own_isolated_runs`` → {"project", "id", "worktrees":
    [(repo_name, path)], "cli", "settled", "status"}, or None. For a caller that needs
    one run (the amend gate's run name, the main-dirty reporter's seen state); whether
    the session may write a path is the write gate's question, judged against every
    run it owns."""
    runs = own_isolated_runs(session_id, workspace, with_empty=with_empty, ids=ids)
    return runs[0] if runs else None


def own_isolated_runs(session_id: str, workspace: "str | Path",
                      with_empty: bool = True,
                      ids: "set[str] | None" = None) -> "list[dict]":
    """Every isolated run THIS session owns, most recently changed first (ties keep
    the scan order), each as ``own_isolated_run`` returns it; ``worktrees`` lists its
    active, git-registered worktrees. *with_empty*=False: only runs that have at least
    one. *ids*: consider only these run ids (a caller that already narrowed them reads
    only those run.json files, not the whole history)."""
    if not session_id:
        return []
    found: "list[tuple[float, dict]]" = []
    for f, data in _iter_runs(workspace, ids):
        if data.get("session_id") != session_id or data.get("status") not in _LIVE:
            continue
        rid = str(data.get("id") or f.parent.name)
        wts = []
        for e in active_entries(data):
            try:
                p = wt_path(rid, str(e.get("repo_name")))
            except WorktreeError:
                continue
            main = main_of(p)
            if main is not None and is_registered(main, rid, str(e.get("repo_name"))):
                wts.append((str(e.get("repo_name")), str(p)))
        # logged facts (_signed_view); an unverifiable run claims nothing
        settled = bool(data["_settled"]) if "_settled" in data \
            else bool(data.get("_unreadable"))
        if wts or (with_empty and data.get("worktree_mode") == "isolated" and not settled
                   and data.get("status") in ("active", "reflecting")):
            # with_empty: a working v1 isolated run with no worktree yet still owns the
            # session's writes (its repos are isolated on first write, §16.9) — until it
            # lands or a worktree is released; a paused run never claims new repos
            try:
                t = f.stat().st_mtime
            except OSError:
                t = 0.0
            cand = (t, {"project": str(data.get("project") or f.parents[3].name), "id": rid,
                        "worktrees": wts, "cli": data.get("cli"), "settled": settled,
                        "status": data.get("status"), "created_at": data.get("created_at")})
            found.append(cand)
    found.sort(key=lambda c: c[0], reverse=True)   # stable: equal times keep scan order
    return [c[1] for c in found]


def main_of(path: "str | Path") -> "Path | None":
    """The main checkout a worktree belongs to (parent of its common dir)."""
    try:
        common = _common_dir(path)
    except WorktreeError:
        return None
    return Path(common).parent if os.path.basename(common) == ".git" else None


def entry_main(run_id: str, entry: dict, hint: "str | Path | None" = None) -> Path:
    """The main checkout of a run.json worktree entry, NAMED BY GIT (§16.9: run.json is
    untrusted, bindings are only a hint). A worktree on disk names its main through its
    own git pointer, which must be a linked worktree of that main and agree with the
    entry's pinned ``main`` and recorded common dir. A worktree no longer on disk (a
    released one) uses the pinned ``main`` (legacy entries: *hint*), accepted only if
    its git common dir is the recorded one. Raises WorktreeError 'worktree_invalid'."""
    name = str(entry.get("repo_name")) if isinstance(entry, dict) else ""
    wt = wt_path(run_id, name)
    pinned = entry.get("main") or (str(hint) if hint is not None else None)
    recorded = entry.get("git_common_dir")
    bad = lambda why: WorktreeError("worktree_invalid", f"worktree {wt}: {why}")  # noqa: E731
    if os.path.lexists(wt):
        m = main_of(wt)
        if m is None:
            raise bad("its git pointer names no main checkout")
        m = Path(os.path.realpath(str(m)))
        if entry.get("main") and os.path.realpath(str(entry["main"])) != str(m):
            raise bad("the recorded main checkout is not the one git registered it under")
        if recorded and _common_dir(m) != recorded:
            raise bad("git common dir differs from the recorded one")
        if is_listed(m, wt) is not True:
            raise bad("not a registered linked worktree of its main checkout")
        return m
    if not pinned:
        raise bad("not on disk and no recorded main checkout")
    m = Path(os.path.realpath(str(pinned)))
    try:
        ok = _toplevel(m) == str(m) and recorded is not None and _common_dir(m) == recorded
    except WorktreeError:
        ok = False
    if not ok:
        raise bad(f"{m} is not the repo this entry was created in")
    return m


_STATE_FILES = ("rebase-merge", "rebase-apply", "MERGE_HEAD", "CHERRY_PICK_HEAD",
                "REVERT_HEAD", "BISECT_LOG")


def _under(p: str, root: str) -> bool:
    return p == root or p.startswith(root.rstrip(os.sep) + os.sep)


#: how long repo_for_write waits for git to show the committed pipeline.toml: it runs
#: inside the write gate's budget (worktree_write_gate._GATE_TIMEOUT)
_ISOLATE_READ_S = 1.0
#: below this much time left, the git read is not started and the repo counts as isolated
_ISOLATE_MIN_READ_S = 0.2
#: (repo top, commit) -> its committed [worktree] isolate (None: it declares none): what
#: a commit holds never changes
_ISOLATE_SEEN: "dict[tuple[str, str], bool | None]" = {}
_SHA_RE = re.compile(r"^[0-9a-f]{40}(?:[0-9a-f]{24})?$")
#: the app config key (core.app_config_manager.DEFAULT_CONFIG) listing in-place markers
INPLACE_MARKERS_KEY = "worktree_inplace_markers"
_MARKER_KEYS = frozenset({"parent", "marker"})
_MAX_MARKERS = 32
_MAX_MARKER_UP = 4          # most leading ".." segments a marker path may start with
_MAX_MARKER_LEN = 200


def _marker_name_ok(name: object) -> bool:
    return (isinstance(name, str) and 0 < len(name) <= 100 and name not in (".", "..")
            and "/" not in name and "\\" not in name
            and not any(ord(ch) < 32 or ord(ch) == 127 for ch in name))


def inplace_marker_refusal(entry: object) -> "str | None":
    """Why *entry* is not an in-place marker, or None when it is one. A marker is
    ``{"marker": "<path>", "parent": "<name>"}``: ``marker`` is a path relative to the
    repository's top directory (``/`` separated; it may start with up to
    ``_MAX_MARKER_UP`` ``..`` segments to name a file next to or above the repository,
    and has no other ``.``, ``..`` or empty segment); ``parent`` (optional) is the name
    the repository's parent directory must have."""
    if not isinstance(entry, dict):
        return "each marker is an object with a \"marker\" path"
    extra = set(entry) - _MARKER_KEYS
    if extra:
        return f"unknown field {sorted(extra)[0]!r} (allowed: marker, parent)"
    marker = entry.get("marker")
    if (not isinstance(marker, str) or not marker or len(marker) > _MAX_MARKER_LEN
            or marker.startswith("/") or "\\" in marker
            or any(ord(ch) < 32 or ord(ch) == 127 for ch in marker)):
        return "\"marker\" must be a relative path with / separators"
    parts = marker.split("/")
    up = 0
    while up < len(parts) and parts[up] == "..":
        up += 1
    rest = parts[up:]
    if up > _MAX_MARKER_UP:
        return f"\"marker\" may climb at most {_MAX_MARKER_UP} directories (\"..\")"
    if not rest or not all(_marker_name_ok(x) for x in rest):
        return "\"marker\" must end in a name, with no other \".\", \"..\" or empty segment"
    if "parent" in entry and not _marker_name_ok(entry["parent"]):
        return "\"parent\" must be one directory name"
    return None


def parse_inplace_markers(value: object) -> "tuple[list[tuple[str | None, str]], list[str]]":
    """The (parent name or None, marker path) pairs of the app config's
    ``worktree_inplace_markers`` and a problem per entry left out (an invalid entry is
    dropped, never read loosely). Not a list: none, with one problem."""
    if value is None or value == []:
        return [], []
    if not isinstance(value, list):
        return [], [f"{INPLACE_MARKERS_KEY} must be a list"]
    if len(value) > _MAX_MARKERS:
        return [], [f"{INPLACE_MARKERS_KEY} holds at most {_MAX_MARKERS} markers"]
    out: "list[tuple[str | None, str]]" = []
    problems: "list[str]" = []
    for i, entry in enumerate(value):
        why = inplace_marker_refusal(entry)
        if why:
            problems.append(f"{INPLACE_MARKERS_KEY}[{i}]: {why}")
        else:
            out.append((entry.get("parent"), entry["marker"]))
    return out, problems


_MARKER_PROBLEMS_LOGGED: "set[str]" = set()


def _inplace_markers() -> "list[tuple[str | None, str]]":
    """The in-place markers the person set in the app config (``INPLACE_MARKERS_KEY``,
    read from AppConfigManager's cache: no file read here). The public default is empty.
    An unreadable config means none."""
    try:
        from core.app_config_manager import AppConfigManager
        value = AppConfigManager.instance().get(INPLACE_MARKERS_KEY, [])
    except Exception as exc:        # noqa: BLE001 — a config that cannot answer: no markers
        logger.warning("%s unreadable: %s", INPLACE_MARKERS_KEY, exc)
        return []
    markers, problems = parse_inplace_markers(value)
    for why in problems:
        if why not in _MARKER_PROBLEMS_LOGGED and len(_MARKER_PROBLEMS_LOGGED) < 64:
            _MARKER_PROBLEMS_LOGGED.add(why)
            logger.warning("in-place marker ignored: %s", why)
    return markers


def _origin_from_config(top: Path) -> "str | None":
    """The ``origin`` URL in ``<top>/.git/config``, read as a file (no git call: this runs
    inside the write gate's budget); None when there is none or the file cannot be read.
    Only the plain ``[remote "origin"]`` section is read (an include, or a ``url.<x>.insteadOf``
    rewrite, is not followed: such a repository simply gets no profile markers)."""
    try:
        text = (top / ".git" / "config").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    section = None
    for raw in text.splitlines():
        line = raw.strip()
        if line.startswith("["):
            section = line.lower().replace(" ", "")
            continue
        if section == '[remote"origin"]' and "=" in line:
            key, _, value = line.partition("=")
            if key.strip().lower() == "url":
                value = value.strip()
                if len(value) >= 2 and value[0] == value[-1] == '"':
                    value = value[1:-1]
                return value or None
    return None


def _profile_markers(top: Path) -> "list[tuple[str | None, str]]":
    """The in-place markers of the internal toolkit's code host profile that the repo at
    *top*'s origin matches (core/code_host_profiles ``inplace_markers``, checked by
    ``parse_inplace_markers`` when the profiles are loaded); [] with no toolkit profiles,
    no origin, no match, or profiles that cannot be read (then nothing is edited in place
    because of them). The origin is read when a write is checked, not when the run started:
    a run that points its checkout's origin at a profile's host, while the checkout already
    sits in that profile's layout next to an older marker, gets it edited in place. Like the
    moves ``_marker_hit`` leaves uncovered, that rearranges the person's own checkout; run
    isolation keeps a run's writes in its worktree, it does not contain an adversarial
    agent."""
    from core import code_host_profiles as chp
    try:
        if not chp.internal_profiles_dir().is_dir():
            return []
        origin = _origin_from_config(top)
        prof = chp.for_origin(origin) if origin else None
    except Exception as exc:        # noqa: BLE001 — unreadable profiles: none of their markers
        logger.warning("in-place markers of the code host profiles not read: %s", exc)
        return []
    if prof is None or not prof.inplace_markers:
        return []
    return parse_inplace_markers(prof.inplace_markers)[0]


def _marker_hit(top: Path, before: "float | None" = None) -> bool:
    """Whether an in-place marker matches the repo at *top* (one the person set in the app
    config, or one of the toolkit code host profile its origin matches,
    ``_profile_markers``, exactly as if it were in the app config): its parent
    directory has the marker's ``parent`` name (when it gives one) and the marker path,
    taken from *top*, exists. *before* (a run's start, epoch seconds): only a marker
    whose own inode last changed before it counts (``lstat`` ctime, which no write can
    set back): a file a run creates, moves, copies or hard-links in place gets a new
    ctime, so whatever command it uses a run cannot make a marker count for itself. A
    marker reached through a symlink (the marker itself or a directory on its path)
    never counts: a symlink would borrow another layout's older marker. Not covered, on
    purpose: a run renaming a directory that already holds an older marker, or moving
    the repository next to one. Rename keeps the ctime of what is inside, and the
    ctime of a directory also changes whenever a build adds an entry to it, so checking
    directories would turn a real in-place workspace into an isolated one in the
    middle of a run. Those moves rearrange the person's own layouts, and a session
    edits main checkouts natively anyway: run isolation keeps a run's writes in its
    worktree, it does not contain an adversarial agent. File checks only."""
    for parent, marker in [*_inplace_markers(), *_profile_markers(top)]:
        if parent is not None and top.parent.name != parent:
            continue
        target = os.path.normpath(os.path.join(str(top), marker))
        if os.path.realpath(target) != target:
            continue                      # through a symlink (or a dangling one)
        try:
            st = os.lstat(target)
        except OSError:
            continue
        if before is None or st.st_ctime < before:
            return True
    return False


def _ref_sha(g: Path, ref: str) -> "str | None":
    """The commit *ref* (``refs/heads/...``) of the git dir *g* points at, from its loose
    ref file or packed-refs; None when the branch has no commit yet."""
    try:
        return (g / ref).read_text(encoding="utf-8").strip() or None
    except OSError:
        pass
    try:
        packed = (g / "packed-refs").read_text(encoding="utf-8")
    except OSError:
        return None
    for line in packed.splitlines():
        if line.endswith(" " + ref):
            return line.split(" ", 1)[0]
    return None


_UNKNOWN = object()


def _committed_isolate(top: str, sha: str, budget: "float | None"):
    """The ``[worktree] isolate`` the repo at *top* commits in *sha*
    (``core.repo_pipeline_config.committed_isolate``): True / False when its
    pipeline.toml sets it, None when the commit holds no such file or a valid one that
    sets none, ``_UNKNOWN`` when git could not answer or the file is not valid (so a
    broken file never lets a marker decide). One git read per commit
    (cached); not started below ``_ISOLATE_MIN_READ_S`` of *budget*, capped at
    ``_ISOLATE_READ_S``."""
    rev = sha if _SHA_RE.match(sha) else "HEAD"
    key = (top, sha)
    if rev == sha and key in _ISOLATE_SEEN:
        return _ISOLATE_SEEN[key]
    timeout = _ISOLATE_READ_S if budget is None else min(_ISOLATE_READ_S, budget)
    if timeout < _ISOLATE_MIN_READ_S:
        return _UNKNOWN
    from core.repo_pipeline_config import UNREADABLE, committed_isolate
    declared = committed_isolate(top, rev, timeout=timeout)
    if declared == UNREADABLE:
        return _UNKNOWN
    if rev == sha:
        if len(_ISOLATE_SEEN) >= 256:
            _ISOLATE_SEEN.clear()
        _ISOLATE_SEEN[key] = declared
    return declared


def _isolates(top: Path, sha: str, budget: "float | None",
              markers_before: "float | None" = None) -> bool:
    """Whether the repo at *top* is isolated, in this order: a committed
    ``[worktree] isolate`` (true or false) decides; otherwise a configured in-place
    marker that matches (``_marker_hit``, changed before *markers_before*) means in
    place; otherwise isolated. A git read
    that cannot answer, or a committed file that is not valid, counts as isolated,
    marker or not, never as in place."""
    declared = _committed_isolate(str(top), sha, budget)
    if declared is _UNKNOWN:
        return True
    if declared is not None:
        return declared
    return not _marker_hit(top, markers_before)


def repo_for_write(path: "str | Path", workspace: "str | Path | None",
                   read_budget: "float | None" = None,
                   markers_before: "float | None" = None) -> "Path | None":
    """The main checkout a write to *path* would land in, when that repo can be isolated
    in a run worktree (§16.9) — else None. File reads and at most one git read per
    commit (it runs inside the write gate's time budget: *read_budget* is what is left of
    it, see ``_committed_isolate``). Not isolatable: no git repo; a linked worktree or
    submodule (``.git`` is a file); any run worktree; SwarmWS itself; the home dir or the
    app data dir ITSELF as a repo (a repo cloned under it, e.g. a bindings clone, is
    isolated); a repo with submodules; a main checkout on a detached HEAD or with a
    rebase / merge / cherry-pick / revert / bisect going; a repo edited in place
    (``_isolates``).

    A repository whose own tooling needs its checkout where it is (an internal build
    workspace, for one) is edited in place in one of two ways: it commits
    ``[worktree] isolate = false`` in its own ``.swarmai/pipeline.toml``
    (``core.repo_pipeline_config``), or an in-place marker for its layout is listed: by the
    person in the app config (``worktree_inplace_markers``, ``parse_inplace_markers``), or
    by the code host profile of the person's internal toolkit that its origin matches
    (``inplace_markers``, core/code_host_profiles; ``_profile_markers``). Neither needs a
    commit to the repository. A committed ``isolate`` (true or false) wins
    over a marker. *markers_before*: the asking run's start; a marker that changed after
    it does not count (``_marker_hit``), so the run cannot set one itself. The markers'
    public default is empty: the product recognizes no layout by itself. The committed file is the only git read here, made once every file
    check passed; when git cannot answer in time the repo is isolated (the default)."""
    p = os.path.realpath(str(path))
    if _under(p, os.path.realpath(str(wt_root()))):
        return None
    cur = Path(p)
    while not os.path.lexists(cur / ".git"):
        if cur.parent == cur:
            return None
        cur = cur.parent
    g = cur / ".git"
    if os.path.islink(g) or not g.is_dir() or not (g / "objects").is_dir():
        return None
    top = str(cur)
    if workspace is not None and top == os.path.realpath(str(workspace)):
        return None
    if top in (str(_home()), str(_data_dir())):
        return None
    if (cur / ".gitmodules").exists():
        return None
    try:
        head = (g / "HEAD").read_text(encoding="utf-8").strip()
    except OSError:
        return None
    if not head.startswith("ref: refs/heads/"):
        return None
    if any(os.path.lexists(g / n) for n in _STATE_FILES):
        return None
    ref = head[len("ref: "):].strip()
    sha = _ref_sha(g, ref)
    if sha is None:                      # unborn branch (no commit yet): no worktree base
        return None
    if not _isolates(cur, sha, read_budget, markers_before):
        return None
    return cur


def last_activity(run_id: str, data: dict) -> "float | None":
    """Newest mtime among the run's changed / untracked worktree files (and the
    worktree's index) — "is somebody still working here?" for the reapers (§8.2)."""
    best = None
    for e in active_entries(data):
        try:
            wt = wt_path(run_id, str(e.get("repo_name")))
            if not wt.is_dir():
                continue
            cands = [_git_path(wt, "index")]
            out = _out(wt, "status", "--porcelain", "-z", "--untracked-files=all", timeout=30)
            cands += [wt / rec[3:] for rec in out.split("\0") if len(rec) > 3]
        except WorktreeError:
            continue
        for c in cands:
            try:
                t = os.lstat(c).st_mtime
            except OSError:
                continue
            best = t if best is None or t > best else best
    return best


# ── sweep (§8.3) ─────────────────────────────────────────────────────────────
def _quarantine(d: Path, report: dict) -> None:
    q = wt_root() / ".quarantine"
    q.mkdir(parents=True, exist_ok=True)
    dest = q / f"{d.name}-{int(time.time())}"
    try:
        os.rename(d, dest)
        report["quarantined"].append(str(dest))
    except OSError as exc:
        report["errors"].append(f"quarantine {d}: {exc}")


QUARANTINE_KEEP_DAYS = 30
_QUARANTINE_TS = re.compile(r"-(\d{9,11})$")


def _holds_git(d: Path) -> bool:
    """A ``.git`` (folder, file or link) anywhere in the tree under *d*, never following a
    link; a folder that cannot be read counts as holding one (fail closed: the purge
    must never delete a checkout it could not look into). Iterative, so no depth of
    nesting can exhaust the stack."""
    stack = [str(d)]
    while stack:
        try:
            with os.scandir(stack.pop()) as it:
                entries = list(it)
        except OSError:
            return True
        for e in entries:
            if e.name == ".git":
                return True
            try:
                if e.is_dir(follow_symlinks=False):
                    stack.append(e.path)
            except OSError:
                return True
    return False


def purge_quarantine(q: "str | Path", now: "float | None" = None,
                     keep_days: int = QUARANTINE_KEEP_DAYS
                     ) -> "tuple[list[str], list[str], list[str]]":
    """Delete the entries of the quarantine folder *q* that went in more than *keep_days*
    ago, by the time stamp ``_quarantine`` put at the end of the name (an entry without
    one is left: nothing says when it came). A link is removed as a link, a folder
    without following any link in it → (purged, kept, errors). A folder holding a git
    checkout (``_holds_git``) is never deleted: it can hold the only copy of commits or
    uncommitted work, so it is kept and named in *kept*. The worktree roots are
    SwarmAI's own folders (core/worktree_base), so what else was quarantined there is a
    session's or a run's leftover (logs, a venv), never a person's file (design
    docs/design/2026-12-14-session-worktree-sweep.md §3.5)."""
    now = time.time() if now is None else now
    q = Path(q)
    purged: "list[str]" = []
    kept: "list[str]" = []
    errors: "list[str]" = []
    if os.path.islink(q) or not q.is_dir():
        return purged, kept, errors
    for e in sorted(q.iterdir()):
        m = _QUARANTINE_TS.search(e.name)
        if not m or now - int(m.group(1)) <= keep_days * 86400:
            continue
        try:
            if e.is_symlink() or not e.is_dir():
                os.unlink(e)
            elif _holds_git(e):
                kept.append(f"{e}: holds a git checkout; never deleted by the sweep")
                continue
            else:
                shutil.rmtree(e)
            purged.append(str(e))
        except (OSError, RecursionError) as exc:   # a tree too deep for rmtree is reported
            errors.append(f"purge {e}: {type(exc).__name__}: {str(exc)[:200]}")
    return purged, kept, errors


def _iso_ts(v) -> float:
    try:
        return datetime.fromisoformat(str(v).replace("Z", "+00:00")).timestamp()
    except (TypeError, ValueError):
        return 0.0


def _deliver_done(data: dict) -> bool:
    """The v1 run passed DELIVER: run.json ``stages`` is its {stage: state} map."""
    stages = data.get("stages")
    return isinstance(stages, dict) and stages.get("deliver") in ("completed", "degraded")


def sweep(workspace: "str | Path", owner_active: "Callable[[str | None], bool]",
          now: "float | None" = None, release_orphans: bool = False) -> dict:
    """Release what nobody will release (§8.3). Only worktrees under WT_ROOT that git
    has registered, and ``run/*`` branches, are touched. *owner_active(session_id)*
    must return True when the owner may still be working (the run is then left).

    One sweep at a time per install: the daemon's start-up sweep and the scheduled job
    start together, and two ``git bundle create`` of one ``run/*`` branch to the same
    ledger file fail on git's ``branch.bundle.lock`` (the loser reported "bundle failed"
    and failed the job on every daemon start). A sweep that finds another one running
    reports ``skipped`` and touches nothing; the running one does the work."""
    from core.run_lock import try_run_lock
    with try_run_lock(ledger_root()) as got:
        if not got:
            return {"released": [], "kept": [], "quarantined": [], "errors": [],
                    "branches": [], "tokens_purged": 0, "ledgers_purged": 0,
                    "skipped": "another worktree sweep is running"}
        return _sweep(workspace, owner_active, now, release_orphans)


def _sweep(workspace, owner_active, now, release_orphans) -> dict:
    from core.run_lock import RunLockTimeout, update_run
    now = time.time() if now is None else now
    report: dict = {"released": [], "kept": [], "quarantined": [], "errors": [],
                    "branches": [], "tokens_purged": 0, "ledgers_purged": 0}
    runs ={str(d.get("id") or f.parent.name): (f, d) for f, d in _iter_runs(workspace)}
    root = wt_root()
    for rd in sorted(root.iterdir()) if root.is_dir() else []:
        if rd.name.startswith(".") or not rd.is_dir():
            continue
        if os.path.islink(rd) or not RUN_ID_RE.fullmatch(rd.name):
            _quarantine(rd, report)
            continue
        if not owned_by(rd.name, workspace):
            continue  # another workspace's run (a test, a second install): not ours to judge
        for wd in sorted(rd.iterdir()):
            if wd.name == _WS_STAMP:
                continue
            if os.path.islink(wd) or not wd.is_dir() or not (wd / ".git").exists():
                _quarantine(wd, report)  # certainly not a worktree git knows
                continue
            main, listed, why = _registration(wd)
            if listed is None:
                # Not knowing is a keep, not a fault: the next sweep asks again. Seen on
                # a daemon start, when git calls into a main checkout under ~/Desktop
                # wait on macOS's folder-access prompt for the new build past their
                # timeout (run_3fe60e51, run_82c0dafd, 2026-11-30); as an error it
                # failed the job.
                report["kept"].append(f"{rd.name}/{wd.name}: git could not tell ({why}) — kept")
                continue
            if listed is False:
                _quarantine(wd, report)
                continue
            if rd.name not in runs and release_orphans:
                entry = {"repo_name": wd.name, "state": "active", "base": _rev(main, "HEAD")}
                try:
                    snapshot_to_ledger(rd.name, entry, main, "run record missing")
                    _remove(rd.name, entry, main, merged=False)
                    report["released"].append(f"{rd.name}/{wd.name} (no run record)")
                except WorktreeError as exc:
                    report["errors"].append(f"{rd.name}/{wd.name}: {exc.message}")
    for rid, (f, data) in runs.items():
        _sweep_run(rid, f, data, owner_active, now, report, update_run, RunLockTimeout)
    for rd in sorted(root.iterdir()) if root.is_dir() else []:
        rec = runs.get(rd.name)
        try:
            idle = rec is not None and now - rec[0].stat().st_mtime > 86400
        except OSError:
            idle = False
        if rec is None or rec[1].get("status") not in _LIVE or idle:
            drop_stamp_only_dir(rd.name, workspace)   # the next pipeline_v1.py call re-arms an idle run
    _sweep_branches(runs, report)
    _purge_ledgers(now, report)
    purged, kept, errs = purge_quarantine(root / ".quarantine", now)
    report["quarantine_purged"] = purged
    report["kept"] += kept
    report["errors"] += errs
    return report


def _sweep_run(rid, f, data, owner_active, now, report, update_run, RunLockTimeout) -> None:
    entries = active_entries(data) + [e for e in data.get("worktrees") or []
                                      if isinstance(e, dict) and e.get("state") == "integrated"]
    # a row whose worktree is gone has nothing left to release (its run/<id> branch
    # is _sweep_branches' job); retrying it only logs "main checkout unknown"
    entries = [e for e in entries if wt_path(rid, str(e.get("repo_name"))).exists()]
    if not entries:
        return
    if data.get("_unreadable"):
        report["kept"].append(f"{rid}: logged state unreadable")
        return
    live = data.get("status") in _LIVE
    reason = _release_reason(rid, f, data, entries, now)
    if reason is None:
        return
    if owner_active(data.get("session_id")):
        report["kept"].append(f"{rid}: owner session still active")
        return
    # Judged again under the run's operation lock, from a fresh read: a run that came
    # back to life after the scan keeps its worktree (re-audit ca91762f)
    from config import get_app_data_dir
    from core.run_protocol.oplock import RunBusy, operation
    try:
        with operation(Path(get_app_data_dir()) / "state" / "pipeline_agent_audit", rid,
                       timeout=5.0):
            try:
                fresh = _signed_view(f, json.loads(f.read_text(encoding="utf-8")))
            except (OSError, ValueError):
                fresh = None
            if fresh is None or fresh.get("_unreadable") \
                    or _release_reason(rid, f, fresh, entries, now) is None \
                    or owner_active(fresh.get("session_id")):
                report["kept"].append(f"{rid}: active again")
                return
            _release_stale(rid, f, entries, live, reason, report, update_run, RunLockTimeout,
                           landed=set(fresh.get("_landed") or ()))
    except RunBusy:
        report["kept"].append(f"{rid}: busy with another operation")


def _release_reason(rid, f, data, entries, now) -> "str | None":
    if data.get("status") not in _LIVE:
        return f"run {data.get('status')}"
    act = last_activity(rid, data) or 0.0
    # Deliver is recorded completed BEFORE its landing; a landing that is backing off
    # (busy, blocked by uncommitted main edits) stamps landing_attempt_at.
    tried = _iso_ts(data.get("landing_attempt_at"))
    if _deliver_done(data) and any(e.get("state") == "active" for e in entries) \
            and now - max(act, tried) > 86400:
        return "deliver finished but never integrated"
    try:
        mtime = f.stat().st_mtime
    except OSError:
        mtime = 0.0
    if now - max(act, mtime) > STALE_DAYS * 86400:
        return f"no activity for {STALE_DAYS} days"
    return None


def _release_stale(rid, f, entries, live, reason, report, update_run, RunLockTimeout,
                   landed: "set[str] | None" = None) -> None:
    # The main checkout is named by git through entry_main (an entry written before
    # git_common_dir was recorded is accepted from the worktree's own git pointer, as
    # everywhere else); requiring the field here left such a run's worktree in place
    # forever, re-reported as "main checkout unknown" on every sweep.
    mains = {}
    for e in entries:
        try:
            mains[e["repo_name"]] = entry_main(rid, e)
        except WorktreeError:
            continue
    holder: dict = {}

    def _mut(fresh: dict) -> bool:
        if fresh.get("status") in _LIVE and live is False:
            return False                      # revived meanwhile
        res = release(rid, fresh, mains, reason, landed=landed)
        holder["res"] = res
        if live:
            fresh["worktree_released_stale"] = {"at": _now_iso(), "reason": reason}
        fresh.pop("release_requested", None)
        return True
    try:
        update_run(f, _mut, timeout=5.0)
        report["released"].append({"run": rid, "reason": reason, "results": holder.get("res")})
    except (RunLockTimeout, OSError, ValueError) as exc:
        report["errors"].append(f"{rid}: {exc}")


def _sweep_branches(runs: dict, report: dict) -> None:
    mains = set()
    for _rid, (_f, data) in runs.items():
        for e in data.get("worktrees") or []:
            c = e.get("git_common_dir") if isinstance(e, dict) else None
            if c and os.path.basename(c) == ".git" and Path(c).is_dir():
                mains.add(Path(c).parent)
    for main in sorted(mains):
        try:
            refs = _out(main, "for-each-ref", "--format=%(refname)", "refs/heads/run/").split()
            listed = {w.get("branch") for w in _worktree_list(main)}
            head = _symbolic_head(main) or "HEAD"
        except WorktreeError:
            continue
        # a run started from the upstream tip of a checkout that was only behind
        # (core/upstream_start) holds commits the local branch does not have yet; they
        # are on the remote, so a branch inside the upstream is as merged as one inside
        # the local branch
        from core.upstream_start import upstream
        up = upstream(main, head) if head != "HEAD" else None
        tips = [head] + ([up["ref"]] if up and git(main, "rev-parse", "--verify", "--quiet", up["ref"]).returncode == 0 else [])
        for ref in refs:
            rid = ref.rsplit("/", 1)[-1]
            if ref in listed or not RUN_ID_RE.fullmatch(rid):
                continue
            data = runs.get(rid, (None, {}))[1]
            if data.get("status") in _LIVE:
                continue
            merged = any(git(main, "merge-base", "--is-ancestor", ref, t).returncode == 0 for t in tips)
            if not merged:
                dest = ledger_root() / rid / "branch"
                dest.mkdir(parents=True, exist_ok=True)
                b = dest / "branch.bundle"
                made = git(main, "bundle", "create", str(b), ref, f"^{head}")
                checked = made if made.returncode != 0 else git(main, "bundle", "verify", str(b))
                if checked.returncode != 0:
                    why = (checked.stderr or "").strip().splitlines()
                    report["errors"].append(f"{ref}: bundle failed — branch kept"
                                            + (f" ({why[0][:200]})" if why else ""))
                    continue
                report["branches"].append(f"{ref} (unmerged; branch + bundle kept)")
                continue
            git(main, "branch", "-q", "-D", ref[len("refs/heads/"):])
            report["branches"].append(f"{ref} (merged)")


def _purge_ledgers(now: float, report: dict) -> None:
    """V1 snapshots never expire; only authorized discard_snapshot deletes them."""
    report.setdefault("ledgers_purged", 0)


# ── after release (§6.4, §8.1, §8.3) ─────────────────────────────────────────
def landed_path(path: "str | Path", workspace: "str | Path") -> "Path | None":
    """A file path inside a run worktree that no longer exists → the same file in the
    main checkout, once that run's change landed there. Canvas rows recorded during
    the run keep resolving after the worktree is released (§6.4). None otherwise."""
    import glob
    if os.path.exists(str(path)):
        return None
    hit = run_for_path(path)
    if hit is None:
        return None
    rid, repo = hit
    try:
        rel = Path(os.path.realpath(str(path))).relative_to(os.path.realpath(str(wt_path(rid, repo))))
    except ValueError:
        return None
    if not rel.parts or ".." in rel.parts:
        return None
    for f in glob.glob(os.path.join(str(workspace), "Projects", "*", ".artifacts", "runs",
                                    rid, "run.json")):
        try:
            data = json.loads(Path(f).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        for e in data.get("worktrees") or [] if isinstance(data, dict) else []:
            if not isinstance(e, dict) or e.get("repo_name") != repo \
                    or not (e.get("integrated") or {}).get("sha"):
                continue
            common = str(e.get("git_common_dir") or "")
            if os.path.basename(common) != ".git":
                continue
            main = os.path.realpath(os.path.dirname(common))
            cand = os.path.realpath(os.path.join(main, str(rel)))
            if cand.startswith(main + os.sep) and os.path.isfile(cand):
                return Path(cand)
    return None


def restore_from_ledger(run_id: str, entry: dict, main: "str | Path",
                        workspace: "str | Path | None" = None) -> dict:
    """Rebuild a worktree released after a long idle period from its verified ledger
    snapshot (§8.3). Files = the snapshot; index = the change set as it was, so a file
    that was never ``git add``-ed comes back un-added and §6.2 still applies. Returns
    the new ``worktrees[]`` entry; raises WorktreeError('restore_failed')."""
    name = str(entry.get("repo_name"))
    _check_ids(run_id, name)
    main = Path(os.path.realpath(str(main)))
    dest = ledger_root() / run_id / name
    fail = lambda why: WorktreeError("restore_failed", why, ledger=str(dest))  # noqa: E731
    try:
        meta = json.loads((dest / "meta.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise fail("no readable ledger snapshot for this worktree") from None
    if not isinstance(meta, dict) or not meta.get("change_tree") or meta.get("unadded") is None:
        raise fail("the snapshot was taken mid-rebase or by an older version: restore it by "
                   "hand (ledger README)")
    if meta.get("git_common_dir") not in (None, _common_dir(main)):
        raise fail("the ledger belongs to another clone of this repo")
    if meta.get("integration_branch") != _symbolic_head(main):
        raise fail(f"the main checkout is not on {meta.get('integration_branch')}")
    ref = f"refs/swarm-ledger/{run_id}/{name}"
    try:
        _out(main, "fetch", "-q", str(dest / "worktree.bundle"), f"{ref}:{ref}", timeout=300)
        snap = _rev(main, ref)
        if snap != meta.get("snapshot"):
            raise fail("the bundle holds a different snapshot than meta.json")
        new = create(run_id, name, main, workspace=workspace, at=str(meta.get("base")))
        wt = wt_path(run_id, name)
        try:
            _out(wt, "read-tree", "--reset", "-u", snap, timeout=300)   # files
            _out(wt, "read-tree", str(meta["change_tree"]))              # index
            if change_tree(wt, run_id) != meta["change_tree"] \
                    or untracked_new_files(wt, run_id) != sorted(meta["unadded"]):
                raise fail("the rebuilt worktree differs from the snapshot")
        except WorktreeError:
            _remove(run_id, new, main, merged=False)
            raise
    except WorktreeError as exc:
        if exc.code == "restore_failed":
            raise
        raise fail(exc.message) from exc
    finally:
        git(main, "update-ref", "-d", ref)
    new["restored_from"] = str(dest)
    return new
