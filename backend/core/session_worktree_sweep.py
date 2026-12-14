"""session_worktree_sweep — the hourly worktree sweep's session-worktree part (design
docs/design/2026-12-14-session-worktree-sweep.md §3).

``scripts/session_worktree`` makes worktrees under its ``root()`` and ``land`` keeps them
on purpose (the session often goes on working); nothing else removed them. Each round,
after the pipeline-run sweep and holding no run lock (jobs/handlers/worktree_sweep):

- A registered session worktree (``<name>/<repo>``) whose owner session the router does
  not hold (``held_session_keys``: its units and the sessions it restores after a
  restart; router unavailable: kept) and that saw no activity for 24 hours is removed
  through ``session_worktree.retire`` (preserved ref first, branch deleted only at the
  judged tip) when it is clean and ``landed`` proves its change is in the main
  checkout's branch (ref under ``landed/``); clean but not proven and idle 7 days (ref
  under ``unlanded/``); with uncommitted or untracked unignored files and idle 30 days,
  after a snapshot commit of its working tree (ref under ``unlanded/`` to the snapshot;
  a failed snapshot keeps it). A worktree whose owner cannot be read (a branch made
  without a session key, a detached HEAD) waits 30 idle days whatever its state. An
  operation in progress (rebase, merge) keeps it.
- Anything else under the root older than 24 hours is moved to
  ``<root>/.quarantine/<name>-<ts>``; names starting with ``.`` are untouched, and so is
  a git checkout git does not list as a worktree (a clone, a worktree whose main
  checkout moved: ``git worktree repair`` brings it back), which can hold the only copy
  of its work.
- Preserved refs expire: ``landed/`` after 30 days, ``unlanded/`` after 90 (by the date
  in the ref's name). Quarantine entries older than 30 days are deleted
  (``run_worktree.purge_quarantine``, which never deletes a git checkout; the run root's
  own are purged by its sweep).
- Git calls carry timeouts; a timeout keeps that item for the next round. At most
  ``MAX_PER_ROUND`` worktrees per round get the git-heavy judgment (status, landed,
  snapshot), the longest idle first (by the mtimes of their index and HEAD reflog, read
  from the admin dir without git).

Public: ``sweep(held_keys, now, limit) -> dict``, ``held_session_keys()``.
"""
from __future__ import annotations

import logging
import os
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from core import run_worktree as rw
from scripts import session_worktree as sw

logger = logging.getLogger(__name__)

DAY = 86400
IDLE_S = DAY                      # no activity for this long before anything is judged
UNLANDED_IDLE_S = 7 * DAY         # clean, landing not proven
DIRTY_IDLE_S = 30 * DAY           # uncommitted or untracked unignored files
JUNK_AGE_S = DAY                  # a non-worktree entry this old goes to .quarantine/
KEEP_DAYS = {"landed": 30, "unlanded": 90}
MAX_PER_ROUND = 50
_KEY_RE = re.compile(r"^session/([0-9a-f]{12})-")
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
#: status must not refresh the worktree's index: its mtime is the activity being read
_NO_LOCKS = {"GIT_OPTIONAL_LOCKS": "0"}


def held_session_keys() -> "set[str] | None":
    """``session_key`` of every session the router holds, whatever its state: its units,
    and the sessions it restores lazily after a daemon restart (``_persisted_sdk_ids``:
    a tab still open but not yet messaged since the restart has no unit). None when the
    router is unavailable (every worktree is then kept)."""
    try:
        from core import session_registry
        from core.app_session_id import session_key
        router = session_registry.session_router
        if router is None:
            return None
        ids = {u.session_id for u in router.list_units() if u.session_id}
        ids |= {sid for sid in dict(getattr(router, "_persisted_sdk_ids", None) or {}) if sid}
        return {session_key(sid) for sid in ids}
    except Exception:  # noqa: BLE001 — unknown liveness keeps every worktree
        logger.debug("session worktree sweep: router unavailable", exc_info=True)
        return None


def sweep(held_keys: "Callable[[], set[str] | None] | None" = None,
          now: "float | None" = None, limit: int = MAX_PER_ROUND) -> dict:
    """One round over ``session_worktree.root()``; *held_keys* (default
    ``held_session_keys``) names the owners still held. One round at a time per install
    (the daemon's start-up sweep and the scheduled job can start together); a round that
    finds another running reports ``skipped`` and touches nothing."""
    from core.run_lock import try_run_lock
    held_keys = held_keys or held_session_keys
    now = time.time() if now is None else now
    report: dict = {"removed": [], "kept": [], "quarantined": [], "errors": [],
                    "refs_purged": [], "quarantine_purged": []}
    state = sw._state_dir()
    state.mkdir(parents=True, exist_ok=True)
    with try_run_lock(state) as got:
        if not got:
            return {**report, "skipped": "another session worktree sweep is running"}
        root = sw.root()
        mains: "set[str]" = set()
        if root.is_dir() and not os.path.islink(root):
            try:
                keys = held_keys()
            except Exception as exc:  # noqa: BLE001 — an unknown owner is a live owner
                logger.warning("session worktree sweep: owners unknown, every worktree "
                               "kept: %s", exc)
                keys = None
            _scan(root, keys, now, limit, report, mains)
            purged, kept, errs = rw.purge_quarantine(root / ".quarantine", now)
            report["quarantine_purged"] += purged
            report["kept"] += kept
            report["errors"] += errs
        _purge_refs(now, report, mains)
    return report


# ── the root ────────────────────────────────────────────────────────────────
def _newest_mtime(p: Path) -> float:
    """The newest lstat mtime of *p* and, for a real folder, its direct entries (a log
    folder a session still writes into is not stale while its files change)."""
    try:
        best = os.lstat(p).st_mtime
    except OSError:
        return time.time()
    if os.path.isdir(p) and not os.path.islink(p):
        try:
            with os.scandir(p) as it:
                for i, e in enumerate(it):
                    if i >= 2000:
                        break
                    try:
                        best = max(best, e.stat(follow_symlinks=False).st_mtime)
                    except OSError:
                        continue
        except OSError:
            pass
    return best


def _quarantine(p: Path, label: str, root: Path, now: float, report: dict) -> None:
    """Move *p* (never followed: a link is moved as a link) into ``root/.quarantine/``
    once it is older than ``JUNK_AGE_S``; an empty folder is removed instead."""
    if now - _newest_mtime(p) < JUNK_AGE_S:
        return
    try:
        if p.is_dir() and not p.is_symlink() and not os.listdir(p):
            p.rmdir()
            return
    except OSError:
        pass
    q = root / ".quarantine"
    try:
        if os.path.islink(q):
            report["errors"].append(f"{q} is a link; nothing quarantined")
            return
        q.mkdir(exist_ok=True)
        dest = q / f"{label[:200]}-{int(now)}"
        n = 1
        while os.path.lexists(dest):
            n += 1
            dest = q / f"{label[:200]}-{n}-{int(now)}"
        os.rename(p, dest)
        report["quarantined"].append(str(dest))
    except OSError as exc:
        report["errors"].append(f"quarantine {p}: {exc}")


def _gitdir(wt: Path) -> "Path | None":
    """The admin dir a worktree's ``.git`` FILE names, when it exists; None for anything
    else (no ``.git``, a ``.git`` folder or link, a pointer to nothing)."""
    g = wt / ".git"
    if os.path.islink(g) or not g.is_file():
        return None
    try:
        text = g.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return None
    if not text.startswith("gitdir:"):
        return None
    d = Path(text[len("gitdir:"):].strip())
    d = d if d.is_absolute() else wt / d
    return d if d.is_dir() else None


def _cheap_activity(gitdir: Path) -> float:
    """Newest mtime of the worktree's index and HEAD reflog, read from its admin dir."""
    best = 0.0
    for rel in ("index", "logs/HEAD"):
        try:
            best = max(best, os.lstat(gitdir / rel).st_mtime)
        except OSError:
            continue
    return best


_NOT_A_WORKTREE = ("a git checkout git does not list as a worktree; kept (from its main "
                   "checkout `git worktree repair` makes it one again)")


def _has_git(p: Path) -> bool:
    return os.path.lexists(p / ".git")


def _scan(root: Path, keys, now: float, limit: int, report: dict, mains: "set[str]") -> None:
    candidates: "list[tuple[float, Path]]" = []
    for e in sorted(root.iterdir()):
        if e.name.startswith("."):
            continue
        if e.is_symlink() or not e.is_dir():
            _quarantine(e, e.name, root, now, report)
            continue
        if _has_git(e):
            # a repository or worktree right under the root: not <name>/<repo>
            candidates.append((0.0, e))
            continue
        try:
            kids = [c for c in sorted(e.iterdir()) if not c.name.startswith(".")]
        except OSError as exc:
            report["errors"].append(f"{e}: {exc}")
            continue
        if not any(not c.is_symlink() and c.is_dir() and _has_git(c) for c in kids):
            _quarantine(e, e.name, root, now, report)
            continue
        for c in kids:
            if c.is_symlink() or not c.is_dir() or not _has_git(c):
                _quarantine(c, f"{e.name}-{c.name}", root, now, report)
            else:
                candidates.append((0.0, c))
    budget = [limit]
    rows = []
    for _, c in candidates:
        g = _gitdir(c)
        if g is None:
            # a .git folder (a clone) or a pointer to no admin dir: no worktree git knows,
            # but it can hold the only copy of commits or edits, so it is never moved
            report["kept"].append(f"{os.path.relpath(c, root)}: {_NOT_A_WORKTREE}")
            continue
        rows.append((_cheap_activity(g), c))
    for act, c in sorted(rows, key=lambda r: (r[0], str(r[1]))):
        rel = os.path.relpath(c, root)
        try:
            _judge(c, root, keys, now, report, mains, budget)
        except rw.WorktreeError as exc:   # a git timeout: this one waits for the next round
            report["kept"].append(f"{rel}: {exc.message}")
        except sw.Refused as exc:
            report["kept"].append(f"{rel}: {exc}")
        except OSError as exc:
            report["errors"].append(f"{rel}: {exc}")


def _judge(wt: Path, root: Path, keys, now: float, report: dict, mains: "set[str]",
           budget: "list[int]") -> None:
    rel = os.path.relpath(wt, root)
    if os.path.realpath(wt) != str(wt):
        report["kept"].append(f"{rel}: its path crosses a link")
        return
    main, listed, why = rw._registration(wt)
    if listed is None:
        report["kept"].append(f"{rel}: git could not tell ({why})")
        return
    if listed is False or main is None:
        report["kept"].append(f"{rel}: {_NOT_A_WORKTREE}")
        return
    main = Path(os.path.realpath(main))
    mains.add(str(main))
    if wt.parent == root:
        report["kept"].append(f"{rel}: a worktree outside the <name>/<repo> layout")
        return
    ref = rw._symbolic_head(wt)
    branch = None
    if ref is not None:
        if not ref.startswith("refs/heads/" + sw.BRANCH_PREFIX):
            report["kept"].append(f"{rel}: on {ref}, not a {sw.BRANCH_PREFIX}* branch")
            return
        branch = ref[len("refs/heads/"):]
    tip = sw._current_tip(main, wt, branch)
    if not tip:
        report["kept"].append(f"{rel}: its HEAD names no commit")
        return
    if keys is None:
        report["kept"].append(f"{rel}: the session router is unavailable")
        return
    m = _KEY_RE.match(branch or "")
    if m and m.group(1) in keys:
        report["kept"].append(f"{rel}: its owner session is still held by the router")
        return
    if budget[0] <= 0:
        report["kept"].append(f"{rel}: left for the next round (the per-round limit "
                              "is reached)")
        return
    budget[0] -= 1
    busy = rw.busy_state(wt)
    if busy:
        report["kept"].append(f"{rel}: a {busy} is in progress")
        return
    act = _activity(wt)       # before status: nothing below may move these files
    changed = _changed(wt, main)
    idle = now - max([act] + [_mtime(wt / p) for p in changed])
    if idle < IDLE_S:
        report["kept"].append(f"{rel}: active in the last 24 hours")
        return
    if m is None and idle < DIRTY_IDLE_S:
        # no session key to ask the router about (a branch made without one, a detached
        # HEAD): its owner may still be at work, so only the longest wait applies
        report["kept"].append(f"{rel}: its owner cannot be told, idle under 30 days")
        return
    if changed:
        if idle < DIRTY_IDLE_S:
            report["kept"].append(f"{rel}: uncommitted changes, idle under 30 days")
            return
        try:
            snap, tree = sw.snapshot(wt, tip)
        except (sw.Refused, rw.WorktreeError) as exc:
            msg = getattr(exc, "message", None) or str(exc)
            report["kept"].append(f"{rel}: the snapshot failed ({msg[:200]}); kept")
            return
        out = sw.retire(main, wt, branch, tip, "unlanded", keep=snap, tree=tree, now=now)
        report["removed"].append({"worktree": rel, "kind": "snapshot", **out})
        return
    base = _base_commit(main)
    proof = sw.landed(main, tip, base) if base else None
    if proof is None and idle < UNLANDED_IDLE_S:
        report["kept"].append(f"{rel}: landing not proven, idle under 7 days")
        return
    kind = "landed" if proof else "unlanded"
    out = sw.retire(main, wt, branch, tip, kind, now=now)
    report["removed"].append({"worktree": rel, "kind": kind, "proof": proof, **out})


def _mtime(p: Path) -> float:
    try:
        return os.lstat(p).st_mtime
    except OSError:
        return 0.0


def _activity(wt: Path) -> float:
    return max(_mtime(rw._git_path(wt, "index")), _mtime(rw._git_path(wt, "logs/HEAD")))


def _changed(wt: Path, main: Path) -> "list[str]":
    """Paths ``git status`` lists (uncommitted, untracked unignored), the dependency
    links ``create`` made left out, as ``remove`` judges a worktree clean."""
    p = sw._git(wt, "status", "--porcelain", "-z", "--untracked-files=all", env=_NO_LOCKS,
                timeout=60)
    if p.returncode != 0:
        raise sw.Refused("git status failed: " + (p.stderr or "").strip()[:200])
    recs = p.stdout.split("\0")
    paths, skip = [], False
    for rec in recs:
        if skip:              # the source path of a rename record
            skip = False
            continue
        if len(rec) < 4:
            continue
        if rec[0] in "RC":
            skip = True
        paths.append(rec[3:])
    links = tuple(rw.dep_links(main))
    return [q for q in paths
            if not any(q == d or q.rstrip("/") == d or q.startswith(d + "/") for d in links)]


def _base_commit(main: Path) -> "str | None":
    """The commit of the main checkout's current branch; None on a detached HEAD."""
    ref = rw._symbolic_head(main)
    if not ref or not ref.startswith("refs/heads/"):
        return None
    p = sw._git(main, "rev-parse", "--verify", "-q", f"{ref}^{{commit}}")
    return p.stdout.strip() if p.returncode == 0 else None


# ── expiry ──────────────────────────────────────────────────────────────────
def _expired(ref: str, now: float) -> bool:
    """A preserved ref past its keep: ``<kind>/<YYYY-MM-DD>/...``, aged from the end of
    that UTC day. An unknown kind or date never expires."""
    parts = ref[len(sw.PRESERVED_PREFIX):].split("/")
    if len(parts) < 3 or parts[0] not in KEEP_DAYS or not _DATE_RE.match(parts[1]):
        return False
    try:
        day = datetime.strptime(parts[1], "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp()
    except ValueError:
        return False
    return now - (day + DAY) > KEEP_DAYS[parts[0]] * DAY


def _purge_refs(now: float, report: dict, mains: "set[str]") -> None:
    """Delete expired preserved refs in every main checkout that has some (the recorded
    list, plus the main checkouts seen this round); a checkout that is gone or holds none
    any more leaves the list."""
    from core.run_lock import RunLockTimeout, run_lock
    d = sw._repos_dir()
    try:
        d.mkdir(parents=True, exist_ok=True)
        with run_lock(d, timeout=30.0):
            keep = []
            for m in sorted(set(sw.recorded_repos()) | mains):
                main = Path(m)
                if not (main / ".git").is_dir():
                    continue
                try:
                    p = rw.git(main, "for-each-ref", "--format=%(refname) %(objectname)",
                               sw.PRESERVED_PREFIX, timeout=60)
                except rw.WorktreeError as exc:
                    keep.append(m)
                    report["errors"].append(f"{m}: {exc.message}")
                    continue
                left = 0
                for line in (p.stdout or "").splitlines():
                    ref, _, sha = line.partition(" ")
                    if not _expired(ref, now):
                        left += 1
                        continue
                    try:
                        done = rw.git(main, "update-ref", "-d", ref, sha, timeout=60)
                    except rw.WorktreeError as exc:
                        report["errors"].append(f"{m}: {ref}: {exc.message}")
                        left += 1
                        continue
                    if done.returncode == 0:
                        report["refs_purged"].append(f"{m}: {ref}")
                    else:
                        left += 1
                if left or p.returncode != 0:
                    keep.append(m)
            f = d / "list"
            tmp = d / f"list.{os.getpid()}.tmp"
            tmp.write_text("".join(k + "\n" for k in keep), encoding="utf-8")
            os.replace(tmp, f)
    except (OSError, RunLockTimeout) as exc:
        report["errors"].append(f"preserved refs: {exc}")
