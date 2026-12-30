"""session_worktree — a native session's own git worktree, on demand (design
docs/design/2026-10-24-swarmai-usable-by-anyone.md §3.8).

When another session has uncommitted edits in the same checkout
(core/shared_checkout.py tells the agent), the agent makes its change here instead:

    "$SWARM_BACKEND_BIN" py -m scripts.session_worktree create <repo path> [--name N]
    "$SWARM_BACKEND_BIN" py -m scripts.session_worktree land <worktree path>
    "$SWARM_BACKEND_BIN" py -m scripts.session_worktree remove <worktree path>

- create: a new branch ``session/<key>-<name>`` (``session/<name>`` without a session
  id; ``<key>`` = core.app_session_id.session_key) at the latest code (core/upstream_start
  ``start_point``: the tip of the main checkout's upstream after one bounded fetch when the
  checkout has no uncommitted change to a tracked file, no commit its upstream lacks and
  is in no operation, else its HEAD; ``start`` says which and why; the main checkout
  is not moved), checked out in ``<worktree base>/session-worktrees/<name>/<repo dir name>`` (``root()``;
  core/worktree_base: ``~/SwarmAI`` by default); the dirs the repo declares in
  ``.swarmai/pipeline.toml`` ``[worktree] link`` are symlinked in (core/run_worktree).
  The other session's uncommitted edits stay in the main checkout. When a toolkit code
  host profile matches the repo with a build workspace provider, its build dir is made
  (core/build_workspace ``ensure_session``) and given as ``build_dirs``; build there.
  The daemon sweep removes that workspace once the worktree is gone (``land`` keeps it).
  When one of the person's Hives has room and this turn has not said where its work runs, the
  answer also carries ``placement`` (``_placement``): this is where local code work starts.
- land: the worktree must have no uncommitted changes; then it asks core/upstream_start
  ``landing_point`` (one bounded fetch; design
  docs/design/2026-12-15-build-workspace-reclaim-and-land-on-latest.md §2.5). When the
  main checkout is on its branch, in no operation, has no uncommitted change to a tracked
  file, is only behind its upstream, the fetch worked and this is not a Hive, the branch
  is rebased onto the upstream's fetched tip, and the final ``merge --ff-only``
  fast-forwards the main checkout through it to the landed commit. Otherwise, as before,
  onto the main checkout's current branch (refused when the branch started from the
  upstream's tip and the main checkout has commits its upstream lacks, as a rebase would
  copy the upstream's commits); ``upstream`` in the output says which and why. A branch
  that already holds the rebase target is not rebased (a rebase would flatten the
  upstream's merges). When the commits the rebase brought in changed a file the branch
  changes and the worktree has a build dir, the output carries ``rebuild: {files,
  build_dirs}`` and a ``hint`` to build there again before SHIP delivers; it never
  refuses. A refusal (a conflict, named with its unmerged files; a rebase git stopped for
  another reason, with git's reason; or the main checkout has uncommitted edits to the
  same files) is printed as is and nothing is forced: the main checkout is untouched, a
  stopped rebase is aborted, and a branch rebased before a later refusal is put back
  where it was (``reset --keep``). A fast-forward of the main checkout to the upstream's
  tip that git's dry run refuses (an untracked file in the way) keeps the landing local. Before the merge, a branch that puts a file back to where the
  branch began while the rebase target changed it since is refused
  (scripts/check_no_revert); a main checkout whose branch moved since land read it
  (another session landed) is refused too. A branch with nothing of its own lands
  nothing; one whose change only the upstream holds (squashed there) is
  ``already_landed`` and the main checkout is fast-forwarded to the upstream's tip
  (``fast_forward`` says so, or why not), so ``remove`` finds it landed. The merge writes the landing's one record,
  git's own reflog entry of the destination branch, stamped ``swarm-land <branch>
  session=<key> turn=<id> onto=<commit>`` (design
  docs/design/2026-10-25-turn-result-card.md §3), ``<commit>`` being what the branch's
  own commits sit on (the rebase target; for a branch not rebased, its fork on the
  upstream when that holds the target), so ``onto..new`` is the landing's commits only;
  "Already up to date" lands nothing (``landed: false``). Where SHIP pushes the landing
  (core/ship_policy ``grants_push``), ``ci`` says who watches CI on it: SHIP does, so the
  session reports the landing and ends its turn.
  A branch whose content is already in the main checkout's branch (``_content_in_base``:
  a squash landing such as a Hive run's return-land put it there as a new commit) is not
  rebased: land answers ``landed: false, already_landed: true`` and moves nothing (one
  only the upstream holds: above).
- remove: removes the worktree and deletes its branch, only once ``landed`` proves the
  branch's change is in the main checkout's branch (land first): its tip is an ancestor,
  merging it changes nothing (``_content_in_base``), every commit's patch is there under
  another SHA (``git cherry``), or the reverse of its whole diff applies to the base (a
  squash landing the base changed elsewhere since). Before anything is removed the tip is
  kept under ``refs/swarm-preserved/session-worktrees/landed/<UTC date>/<name>-<repo>``
  in the main checkout (``preserve``), so a removal can be undone; the daemon's hourly
  sweep removes worktrees the same way (core/session_worktree_sweep, ``retire``). Never
  deletes work no ref holds.

Output is one JSON object on stdout; exit 0 on success, 1 on a refusal, 2 on bad use.
Not ``<worktree base>/worktrees``: that tree belongs to pipeline runs and its sweeper
quarantines anything else.
"""
from __future__ import annotations

import argparse
import contextlib
import json
import os
import re
import secrets
import shutil
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from core import run_worktree as rw  # noqa: E402
from scripts import check_no_revert  # noqa: E402

NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
BRANCH_PREFIX = "session/"


class Refused(Exception):
    pass


def root() -> Path:
    """``<worktree base>/session-worktrees`` (core/worktree_base), or
    $SWARM_SESSION_WORKTREE_ROOT (tests)."""
    env = os.environ.get("SWARM_SESSION_WORKTREE_ROOT")
    if env:
        return Path(os.path.realpath(env))
    from core.worktree_base import session_root
    return session_root()


def _git(cwd, *args, timeout=120.0, env=None):
    return rw.git(cwd, *args, timeout=timeout, env=env)


def _out(cwd, *args) -> str:
    p = _git(cwd, *args)
    if p.returncode != 0:
        raise Refused((p.stderr or p.stdout).strip()[:500] or f"git {args[0]} failed")
    return p.stdout.strip()


def _main_checkout(path: Path) -> Path:
    path = Path(os.path.realpath(path))
    top = rw._toplevel(path if path.is_dir() else path.parent)
    if not top:
        raise Refused(f"{path} is not inside a git repository")
    top = Path(os.path.realpath(top))
    if not (top / ".git").is_dir():
        raise Refused(f"{top} is a linked worktree; pass the main checkout")
    return top


def _branch_of_main(main: Path) -> str:
    ref = rw._symbolic_head(main)
    if not ref or not ref.startswith("refs/heads/"):
        raise Refused(f"{main} is on a detached HEAD")
    return ref[len("refs/heads/"):]


def _attribution() -> "tuple[str, str]":
    """(session key, turn id) for the landing stamp (core/session_landings.attribution)."""
    from core.session_landings import attribution
    return attribution()


def create(repo: str, name: "str | None") -> dict:
    main = _main_checkout(Path(repo))
    base = _branch_of_main(main)
    busy = rw.busy_state(main)
    if busy:
        raise Refused(f"{main} has a {busy} in progress")
    name = name or time.strftime("%Y%m%d-%H%M%S-") + secrets.token_hex(2)
    if not NAME_RE.match(name):
        raise Refused(f"bad name {name!r}")
    path = root() / name / main.name
    if path.exists():
        raise Refused(f"{path} already exists")
    key = _attribution()[0]
    branch = BRANCH_PREFIX + (f"{key}-{name}" if key != "none" else name)
    path.parent.mkdir(parents=True, exist_ok=True)
    from core import upstream_start
    start = upstream_start.start_point(main)
    p = _git(main, "worktree", "add", "-q", "-b", branch, str(path), start["sha"] or "HEAD")
    if p.returncode != 0:
        raise Refused((p.stderr or p.stdout).strip()[:500])
    links = rw._link_dependencies(main, path)
    rw._exclude_paths(rw._common_dir(main), links)
    out = {"path": str(path), "branch": branch, "base_branch": base, "main": str(main),
           "dep_links": links, "start": start}
    built = _build_dirs(path)
    if built:
        out["build_dirs"] = built
    return out


#: how long ``create`` waits for the daemon's word on where the work can run
PLACEMENT_TIMEOUT_S = 3


def _placement() -> "dict | None":
    """``{"machines", "instruction"}`` when the daemon says a Hive has room and this turn has not
    said where its work runs (``GET /api/swarm-out/placement``, core/placement_nudge.at_start:
    it knows the turn and who may be told). None on a Hive, in another person's channel
    session, without a session, and when the daemon does not answer: the worktree is made
    either way."""
    from core.aws_account import is_hive_mode
    from core.knowledge_cli import RESTRICTED_ENV
    if is_hive_mode() or os.environ.get(RESTRICTED_ENV) or not os.environ.get("SWARM_APP_SESSION_ID"):
        return None
    try:
        from scripts.swarm_out import _json
        got = _json("GET", "/placement", timeout=PLACEMENT_TIMEOUT_S).get("placement")
    except Exception:  # noqa: BLE001 — a help to the agent, never a failed create
        return None
    return got if isinstance(got, dict) else None


def _build_dirs(path: Path) -> "dict | None":
    """The build dir the toolkit's provider made for the new worktree ({repo: {"build_dir"} |
    {"reason"}}), or None when no provider matches its repo. Never fails create: a failure
    is the repo's reason, and ``scripts.build_workspace ensure`` tries again."""
    try:
        from core import build_workspace
        res = build_workspace.ensure_session(path)
    except Exception as exc:  # noqa: BLE001 — the worktree is made either way
        return {path.name: {"reason": f"no build directory: {type(exc).__name__}: {exc}"[:200]}}
    if res.get("busy"):
        return {path.name: {"reason": res.get("note") or "another ensure is running"}}
    rows = res.get("repos") or {}
    return {name: {k: v for k, v in row.items() if k in ("build_dir", "reason")}
            for name, row in rows.items()} or None


def _own_worktree(path: str) -> "tuple[Path, Path, str]":
    """(worktree, main checkout, branch) for a worktree this tool created."""
    wt = Path(os.path.realpath(path))
    if not str(wt).startswith(str(root()) + os.sep):
        raise Refused(f"{wt} is not a session worktree (under {root()})")
    top = rw._toplevel(wt)
    if not top or Path(os.path.realpath(top)) != wt:
        raise Refused(f"{wt} is not a worktree root")
    common = Path(rw._common_dir(wt))
    main = Path(os.path.realpath(common.parent))
    ref = rw._symbolic_head(wt) or ""
    if not ref.startswith("refs/heads/" + BRANCH_PREFIX):
        raise Refused(f"{wt} is not on a {BRANCH_PREFIX}* branch")
    return wt, main, ref[len("refs/heads/"):]


def land(path: str) -> dict:
    wt, main, branch = _own_worktree(path)
    if _out(wt, "status", "--porcelain"):
        raise Refused(f"{wt} has uncommitted changes; commit them first")
    base = _branch_of_main(main)
    # Pin the local base tip once: "moved while landing" compares it, so another session
    # landing in between is caught (and ff-only catches a move after that check).
    local = _out(main, "rev-parse", "--verify", f"refs/heads/{base}^{{commit}}")
    # The latest upstream, when the main checkout may follow it and is only behind it
    # (design docs/design/2026-12-15-build-workspace-reclaim-and-land-on-latest.md §2.5):
    # then the branch is rebased onto the upstream's tip, and the merge below
    # fast-forwards the main checkout through it. Else onto the local tip, as before.
    point = _landing_point(main, branch, base, local)
    # the commit the rebase and the revert check both use, pinned here: another session
    # landing in between cannot make the check judge a tip the branch was never rebased
    # onto (it would call that session's files our reverts)
    target = point["sha"] or local
    where = base if not point["sha"] else point["why"]
    if not point["sha"]:
        started_upstream = _started_on_upstream(main, branch, base, local)
        if started_upstream:
            raise Refused(started_upstream)
    key, turn = _attribution()
    common = {"landed_branch": branch, "into": base, "main": str(main),
              "attribution": {"session": key, "turn": turn}, "upstream": point["why"]}
    if _is_ancestor(main, branch, local):
        # "Already up to date": nothing of its own, and nothing moves (remove and the
        # sweep judge it landed against the local tip)
        return {"landed": False, **common, "head": _out(wt, "rev-parse", "HEAD")[:12]}
    if not _is_ancestor(main, branch, target):
        # squash-landed (return-land's single commit): a rebase would replay commits whose
        # change is already there and stop on a conflict; nothing is left to land
        in_local = _content_in_base(main, branch, local)
        if in_local or (target != local and _content_in_base(main, branch, target)):
            out = {"landed": False, "already_landed": True, **common,
                   "head": _out(wt, "rev-parse", "HEAD")[:12]}
            if not in_local:
                # only the upstream has it: bring the main checkout there, so it holds the
                # change and remove / the sweep (judged against it) agree
                from core import upstream_start
                try:
                    with _landing(main):
                        why = upstream_start.fast_forward(main, f"refs/heads/{base}", target)
                except Refused as exc:      # the change is landed: only the catch-up waits
                    why = str(exc)
                out["fast_forward"] = target if why is None else f"not done: {why}"
            return out
    # a branch that already holds the target (it started from the upstream's tip, which
    # main is behind) needs no rebase: one would flatten the upstream's merges
    old_tip = _out(wt, "rev-parse", "HEAD")
    rebased = not _is_ancestor(main, target, branch)
    p = _git(wt, "rebase", "-q", target) if rebased else None
    if p is not None and p.returncode != 0:
        # a conflict only when git left unmerged files; any other stop (no committer
        # identity, ...) is said with git's reason, so the fix is the right one
        unmerged = [f for f in _git(wt, "diff", "--name-only", "--diff-filter=U", "-z")
                    .stdout.split("\0") if f]
        _git(wt, "rebase", "--abort")
        if unmerged:
            raise Refused(f"rebase onto {where} stopped (conflict in {', '.join(unmerged[:10])}"
                          + (" ..." if len(unmerged) > 10 else "")
                          + f"); resolve it in {wt} by hand: " + (p.stderr or p.stdout).strip()[:400])
        raise Refused(f"rebase onto {where} stopped without a conflict; nothing merged, fix "
                      "git's reason and run land again: " + rw._stopped(p))
    head = _out(wt, "rev-parse", "HEAD")
    try:
        # before the lock: a finding stops its author here, not everyone at SHIP's push
        from core.ship_engine import landing_finding
        found = landing_finding(main, base, target if rebased else _sits_on(main, head, base, target), head)
        if found:
            raise Refused(found)
        with _landing(main):
            out = _merge(main, wt, branch, base, local, target, where, head, rebased, common)
    except Refused as exc:
        if not rebased:
            raise
        # a refused landing leaves the branch where it was, not on a target it never landed on
        raise Refused(f"{exc}{_put_back(wt, old_tip, head)}") from None
    if out["landed"]:
        if rebased:
            out.update(_rebuild_hint(main, wt, old_tip, target))
        out.update(_who_watches_ci(main, base))
        from core import live_build
        out.update(live_build.landing_note(main, head))
    return out


@contextlib.contextmanager
def _landing(main: Path):
    """The lock every landing into *main*'s repository holds while it moves the branch
    (core/run_worktree ``landing_lock``); Refused when another one keeps it."""
    from core.run_lock import RunLockTimeout
    try:
        with rw.landing_lock(main):
            yield
    except RunLockTimeout:
        raise Refused("another landing into this repository is running; nothing merged, run "
                      "land again in a moment") from None


def _who_watches_ci(main: Path, base: str) -> dict:
    """``{"ci"}``: SHIP pushes this landing and watches its CI, so nobody waits for it;
    {} where SHIP does not push the branch (whoever pushes checks CI). Information only:
    a grant that cannot be read never fails a landing that is already made."""
    try:
        from core import ship_policy
        from core.ship_cli import WATCHES_CI
        if not ship_policy.grants_push(main, base):
            return {}
    except Exception as exc:  # noqa: BLE001 — a line about the landing, never its failure
        print(f"session_worktree: the ship grant of {main.name} could not be read "
              f"({type(exc).__name__})", file=sys.stderr)
        return {}
    return {"ci": f"SHIP delivers this landing. {WATCHES_CI}"}


def _merge(main: Path, wt: Path, branch: str, base: str, local: str, target: str, where: str,
           head: str, rebased: bool, common: dict) -> dict:
    """The revert check, the moved check and the ``merge --ff-only`` of ``land``, once the
    branch is on *target*; Refused before any ref moved."""
    # ff-only checks that the branch continues the base, not what it does to files:
    # a squash from an old tree passes it and undoes what others landed meanwhile.
    start = check_no_revert.branch_start(str(main), branch)
    # a target the branch's start already holds (it started from the upstream's tip)
    # changed nothing since the branch began: nothing it holds can be undone
    reverted = [] if start and _is_ancestor(main, target, start) else \
        check_no_revert.reverted_paths(str(main), branch, target, start)
    if reverted:
        raise Refused(f"{branch} puts {len(reverted)} file(s) back to where it began, "
                      f"undoing what {where} changed since: {', '.join(reverted[:10])}"
                      + (" ..." if len(reverted) > 10 else "")
                      + f". Squash with `git reset --soft $(git merge-base HEAD {target[:12]})`.")
    # The check holds only for the pinned local tip. If the base moved since, say so; a
    # move after this read is still caught by ff-only (the branch does not contain it).
    if _out(main, "rev-parse", "--verify", f"refs/heads/{base}^{{commit}}") != local:
        raise Refused(f"{base} moved while landing (another session landed); "
                      "nothing merged, run land again")
    # the merge fast-forwards whatever branch the main checkout has checked out: one the
    # person switched to while the landing fetched would get it, reported as *base*'s
    on = _git(main, "symbolic-ref", "-q", "HEAD")
    if on.returncode != 0 or on.stdout.strip() != f"refs/heads/{base}":
        raise Refused(f"the main checkout no longer has {base} checked out (it was switched "
                      "while landing); nothing merged, switch back and run land again")
    if head == local:     # "Already up to date" (the rebase dropped every commit): no ref moves
        return {"landed": False, **common, "head": head[:12]}
    # The stamp is the landing's record: git writes it, under its own ref lock, into
    # the destination's reflog entry; the session's cards read only that, and count
    # onto..new as the landing's commits, so onto is the commit the branch's own
    # commits sit on (design docs/design/2026-10-25-turn-result-card.md §3.1).
    onto = target if rebased else _sits_on(main, head, base, target)
    from core.session_landings import stamp
    p = _git(main, "-c", "core.logAllRefUpdates=always", "merge", "--ff-only", "-q", branch,
             env={"GIT_REFLOG_ACTION": stamp(branch, onto)})
    if p.returncode != 0:
        raise Refused(f"merge --ff-only into {base} refused: "
                      + (p.stderr or p.stdout).strip()[:400])
    has_log = _git(main, "reflog", "exists", f"refs/heads/{base}").returncode == 0
    return {"landed": True, **common, "onto": onto, "new": head, "head": head[:12],
            "record": "ok" if has_log else "missing"}


def _put_back(wt: Path, old_tip: str, rebased: str) -> str:
    """Move the worktree's branch back from the rebased commit *rebased* to *old_tip*
    (``reset --keep``: a file edited since is never overwritten; a branch that moved since
    is left alone) → a note for the refusal."""
    p = _git(wt, "rev-parse", "HEAD")
    if p.returncode == 0 and p.stdout.strip() == rebased \
            and _git(wt, "reset", "-q", "--keep", old_tip).returncode == 0:
        return f" (the branch is back at {old_tip[:12]}, as before the landing)"
    return f" (the branch stays rebased at {rebased[:12]}; it was at {old_tip[:12]})"


def _landing_point(main: Path, branch: str, base: str, local: str) -> dict:
    """core/upstream_start ``landing_point`` for *branch*: the upstream tip to rebase onto
    (``{"sha", "why"}``) or no commit and why. The branch's fork on the upstream (as last
    fetched) is the base it checks the upstream still has; with no upstream ref yet, the
    local tip *local* (the main checkout must be only behind the upstream anyway). A
    fast-forward of the main checkout to that tip git would refuse (its dry run: an
    untracked file in the way, by path or a file/directory clash; an ignored file is
    expendable, as to git's own fast-forward) gives no commit either, and the landing
    stays local."""
    from core import upstream_start
    up = upstream_start.upstream(main, base)
    fork = ""
    if up is not None:
        p = _git(main, "merge-base", branch, up["ref"])
        fork = p.stdout.strip() if p.returncode == 0 else ""
    got = upstream_start.landing_point(main, f"refs/heads/{base}", fork or local)
    if got["sha"] and got["sha"] != local:
        # git's own answer (a dry run of the two-tree merge the fast-forward does: no file or
        # index is written): an untracked file in the way, by path or a file/directory
        # clash, on the filesystem as it is (case-insensitive ones included); an ignored
        # file is expendable, as to merge. Older git reads only .gitignore files with this
        # flag: a file ignored only by info/exclude or core.excludesFile then still keeps
        # the landing local, which is safe (it lands as before)
        p = _git(main, "read-tree", "-m", "-u", "-n", "--exclude-per-directory=.gitignore",
                 local, got["sha"])
        if p.returncode != 0:
            said = next((ln.strip() for ln in (p.stderr or p.stdout or "").splitlines() if ln.strip()),
                        "git read-tree failed")
            return {"sha": None, "why": f"a fast-forward of the main checkout to {got['sha'][:12]} "
                                        f"would be refused: {said[:300]}"}
    return got


def _sits_on(main: Path, head: str, base: str, target: str) -> str:
    """The commit an unrebased branch's own commits sit on: its fork on *base*'s upstream
    when that holds *target* (a branch that started from the upstream's tip, which the
    main checkout was behind: the upstream's commits are not this landing's), else
    *target*."""
    from core import upstream_start
    up = upstream_start.upstream(main, base)
    if up is None:
        return target
    p = _git(main, "merge-base", head, up["ref"])
    fork = p.stdout.strip() if p.returncode == 0 else ""
    if fork and _is_ancestor(main, target, fork):
        return fork
    return target


def _changed(main: Path, a: str, b: str) -> "set[str]":
    p = _git(main, "-c", "core.quotepath=off", "diff", "--name-only", "--no-renames", "-z", a, b)
    return {f for f in p.stdout.split("\0") if f} if p.returncode == 0 else set()


def _rebuild_hint(main: Path, wt: Path, old_tip: str, target: str) -> dict:
    """``{"rebuild": {"files", "build_dirs"}, "hint"}`` when the commits the rebase brought
    in (the branch's old fork with *target* → *target*) changed a file the branch itself
    changes and the worktree has a build dir (core/build_workspace ``session_build_dirs``):
    what was built there no longer holds the landed code. Else {}: no overlap, the earlier
    build stays good for what the branch changed (E2). Never refuses: the landing is done."""
    p = _git(main, "merge-base", old_tip, target)
    fork = p.stdout.strip() if p.returncode == 0 else ""
    if not fork:
        return {}
    files = sorted(_changed(main, fork, target) & _changed(main, fork, old_tip))
    if not files:
        return {}
    try:
        from core import build_workspace
        dirs = build_workspace.session_build_dirs(wt)
    except Exception:  # noqa: BLE001 — a hint only; the landing is done
        dirs = {}
    if not dirs:
        return {}
    return {"rebuild": {"files": files, "build_dirs": dirs},
            "hint": (f"the commits the rebase onto {target[:12]} brought in changed {len(files)} "
                     f"file(s) this change also changes ({', '.join(files[:10])}"
                     + (" ..." if len(files) > 10 else "")
                     + f"): build again in {', '.join(sorted(dirs.values()))} before SHIP "
                       "delivers")}


def _is_ancestor(main: Path, branch: str, base: str) -> bool:
    return _git(main, "merge-base", "--is-ancestor", branch, base).returncode == 0


def _started_on_upstream(main: Path, branch: str, base: str, target: str) -> "str | None":
    """Why *branch* cannot land: it started from commits of *base*'s upstream that *base*
    does not have, and *base* has commits of its own besides (a rebase would copy the
    upstream's commits into *base* as new commits); else None. A *base* only behind that
    start is fast-forwarded by the landing itself."""
    if _is_ancestor(main, target, branch):
        return None
    from core import upstream_start
    up = upstream_start.upstream(main, base)
    if up is None:
        return None
    fork = _git(main, "merge-base", branch, up["ref"])
    fork_sha = fork.stdout.strip() if fork.returncode == 0 else ""
    if not fork_sha or _is_ancestor(main, fork_sha, target):
        return None
    return (f"{branch} started from {fork_sha[:12]} on {up['remote']}/{up['branch']}, and {base} has "
            f"commits its upstream lacks: bring {base} up to date with its upstream (git pull "
            "--rebase), then land again; nothing merged")


def _content_in_base(main: Path, branch: str, base: str) -> bool:
    """Whether merging *branch* into *base* would change nothing: ``git merge-tree
    --write-tree <base> <branch>`` merges cleanly to exactly ``<base>^{tree}``. True for a
    branch whose commits were landed as another commit (a squash: return-land's single
    commit, ``git merge --squash``), which is never an ancestor of the base. A conflict,
    any change the merge would make, or a git that cannot answer is False: the branch
    then counts as unmerged and nothing is removed."""
    p = _git(main, "merge-tree", "--write-tree", "--no-messages", base, branch)
    tree = (p.stdout or "").strip().splitlines()[:1]
    if p.returncode != 0 or not tree:
        return False
    q = _git(main, "rev-parse", "--verify", f"{base}^{{tree}}")
    return q.returncode == 0 and tree[0] == q.stdout.strip()


def _cherry_all_in_base(main: Path, tip: str, base: str) -> bool:
    """Every commit of *tip* not in *base* has its patch in *base* under another SHA:
    ``git cherry base tip`` prints only ``-`` lines (a branch rebased or cherry-picked
    onto the base, then landed). No line, or git unable to answer, is False."""
    p = _git(main, "cherry", base, tip)
    lines = [ln for ln in (p.stdout or "").splitlines() if ln.strip()]
    return p.returncode == 0 and bool(lines) and all(ln.startswith("- ") for ln in lines)


def _reverse_applies(main: Path, tip: str, base: str) -> bool:
    """The base already holds the branch's whole change: the reverse of ``git diff
    <merge-base> <tip>`` applies cleanly to the base's tree, checked in a temporary index
    (``read-tree base`` + ``apply --cached -R --check``), so no checkout, index or file
    is touched. A squash landing the base changed elsewhere since passes; a change the
    base lacks does not. An empty diff (the branch changes nothing) is True."""
    mb = _git(main, "merge-base", base, tip)
    if mb.returncode != 0 or not mb.stdout.strip():
        return False
    tmp = tempfile.mkdtemp(prefix="swarm-landed-")
    try:
        patch, idx = os.path.join(tmp, "change.patch"), os.path.join(tmp, "index")
        d = _git(main, "diff", "--binary", "--full-index", "--no-renames", "--no-ext-diff",
                 "--no-textconv", f"--output={patch}", mb.stdout.strip(), tip)
        if d.returncode != 0:
            return False
        if os.path.getsize(patch) == 0:
            return True
        env = {"GIT_INDEX_FILE": idx}
        if _git(main, "read-tree", base, env=env).returncode != 0:
            return False
        return _git(main, "apply", "--cached", "-R", "--check", patch, env=env).returncode == 0
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def landed(main: Path, tip: str, base: str) -> "str | None":
    """Which proof shows the change of the commit *tip* is in the commit *base* (design
    docs/design/2026-12-14-session-worktree-sweep.md §3.2): ``ancestor`` (tip is in the
    base's history), ``merge`` (``_content_in_base``), ``cherry`` (every commit's patch is
    in the base under another SHA), ``reverse`` (the reverse of the branch's whole diff
    applies to the base). None when none holds: the branch counts as not landed. The one
    judgment of "landed" for ``remove`` and the daemon's sweep."""
    if _is_ancestor(main, tip, base):
        return "ancestor"
    if _content_in_base(main, tip, base):
        return "merge"
    if _cherry_all_in_base(main, tip, base):
        return "cherry"
    if _reverse_applies(main, tip, base):
        return "reverse"
    return None


def landed_on(main: Path, tip: str, branch: str) -> "str | None":
    """``landed`` against the main checkout's *branch* (a ``refs/heads/`` name), then
    against that branch's upstream: a session worktree that started from the upstream tip
    of a checkout that was only behind (core/upstream_start) holds commits its local
    branch does not have yet, which are on the remote all the same. None when neither
    holds."""
    from core.upstream_start import upstream
    targets = [f"{branch}^{{commit}}"]
    up = upstream(main, branch)
    if up:
        targets.append(f"{up['ref']}^{{commit}}")
    asked = set()
    for ref in targets:
        p = _git(main, "rev-parse", "--verify", "-q", ref)
        base = p.stdout.strip() if p.returncode == 0 else ""
        if base in asked:           # both on one commit: the same answer
            continue
        asked.add(base)
        proof = landed(main, tip, base) if base else None
        if proof:
            return proof
    return None


PRESERVED_PREFIX = "refs/swarm-preserved/session-worktrees/"
_REF_PART = re.compile(r"[^A-Za-z0-9_-]")


def _ref_part(text: str) -> str:
    """A name from disk as one safe ref component (no dot, slash or ``..``)."""
    return (_REF_PART.sub("-", text).strip("-") or "x")[:80]


def _state_dir() -> Path:
    """``<app data dir>/session-worktree-sweep``: the sweep's lock and the list of main
    checkouts that hold preserved refs (``recorded_repos``)."""
    return rw._data_dir() / "session-worktree-sweep"


def _repos_dir() -> Path:
    return _state_dir() / "repos"


def recorded_repos() -> "list[str]":
    """The main checkouts ``preserve`` wrote a ref into (the sweep expires them there)."""
    try:
        text = (_repos_dir() / "list").read_text(encoding="utf-8")
    except OSError:
        return []
    return sorted({ln.strip() for ln in text.splitlines() if ln.strip()})


def _record_repo(main: Path) -> None:
    from core.run_lock import RunLockTimeout, run_lock
    d = _repos_dir()
    try:
        d.mkdir(parents=True, exist_ok=True)
        with run_lock(d, timeout=30.0):
            if str(main) in recorded_repos():
                return
            with open(d / "list", "a", encoding="utf-8") as f:
                f.write(str(main) + "\n")
    except (OSError, RunLockTimeout):
        # the ref is written; only its expiry waits until the sweep sees this checkout
        # again through one of its worktrees
        pass


def preserve(main: Path, commit: str, kind: str, name: str, repo: str,
             now: "float | None" = None) -> str:
    """Keep *commit* under ``refs/swarm-preserved/session-worktrees/<kind>/<UTC
    date>/<name>-<repo>`` in *main* (*kind*: ``landed`` | ``unlanded``) → the ref. A ref
    of that name holding another commit is never overwritten: a short SHA is added to the
    name. Raises Refused when git cannot write it (nothing may be removed then)."""
    if kind not in ("landed", "unlanded"):
        raise ValueError(kind)
    day = time.strftime("%Y-%m-%d", time.gmtime(time.time() if now is None else now))
    ref = f"{PRESERVED_PREFIX}{kind}/{day}/{_ref_part(name)}-{_ref_part(repo)}"
    for cand in (ref, f"{ref}-{commit[:12]}"):
        have = _git(main, "rev-parse", "--verify", "-q", cand)
        if have.returncode == 0:
            if have.stdout.strip() == commit:
                break
            continue
        if _git(main, "update-ref", cand, commit, "0" * len(commit)).returncode == 0:
            break
    else:
        raise Refused(f"could not keep {commit[:12]} under {ref}; nothing removed")
    _record_repo(Path(os.path.realpath(main)))
    return cand


def _work_tree_tree(wt: Path, tip: str) -> str:
    """The tree of every unignored file of *wt* (tracked edits and untracked files; the
    dependency links left out), built in a temporary index from *tip*
    (``read-tree`` + ``add -A`` + ``write-tree``): the worktree's own index is untouched."""
    fd, idx = tempfile.mkstemp(prefix="swarm-sw-idx-")
    os.close(fd)
    os.unlink(idx)
    env = {"GIT_INDEX_FILE": idx}
    try:
        _out_env(wt, env, "read-tree", tip)
        links = [d for d in rw.dep_links(wt) if os.path.lexists(wt / d) and not rw._ignored(wt, d)]
        _out_env(wt, env, "add", "-A", "--", ".", *(f":(exclude){d}" for d in links))
        return _out_env(wt, env, "write-tree")
    finally:
        if os.path.exists(idx):
            os.unlink(idx)


def _out_env(cwd, env, *args) -> str:
    p = _git(cwd, *args, env=env)
    if p.returncode != 0:
        raise Refused((p.stderr or p.stdout).strip()[:500] or f"git {args[0]} failed")
    return p.stdout.strip()


def snapshot(wt: Path, tip: str) -> "tuple[str, str]":
    """A commit of the worktree as it is on disk (its uncommitted edits and untracked
    unignored files), whose parent is *tip* → (commit, tree), as
    ``run_worktree.snapshot_to_ledger`` makes one. The commit is checked to hold that
    tree. Raises Refused when it cannot be made."""
    tree = _work_tree_tree(wt, tip)
    commit = _out_env(wt, rw.RUN_SNAPSHOT_ID, "commit-tree", tree, "-p", tip,
                      "-m", f"swarm: snapshot of session worktree {wt.parent.name}/{wt.name} "
                            "before the sweep removed it")
    if _out(wt, "rev-parse", "--verify", f"{commit}^{{tree}}") != tree:
        raise Refused(f"the snapshot of {wt} does not hold its tree")
    return commit, tree


def _current_tip(main: Path, wt: Path, branch: "str | None") -> str:
    ref = f"refs/heads/{branch}^{{commit}}" if branch else "HEAD^{commit}"
    p = _git(main if branch else wt, "rev-parse", "--verify", "-q", ref)
    return p.stdout.strip() if p.returncode == 0 else ""


def retire(main: Path, wt: Path, branch: "str | None", tip: str, kind: str, *,
           keep: "str | None" = None, tree: "str | None" = None,
           now: "float | None" = None) -> dict:
    """Remove the session worktree *wt* and delete *branch* (None: a detached worktree),
    judged at *tip*: the one removal path of ``remove`` and the sweep. In order: a branch
    (or detached HEAD) that moved since it was judged is left alone (Refused); the commit
    (*keep*, the snapshot commit, else *tip*) is kept under a preserved ref
    (``preserve``); for a snapshot (*tree* its tree) the worktree must still hold exactly
    that tree, checked this late so a file written since the snapshot stops the removal;
    the dependency links are taken out without following them; then ``git worktree
    remove`` (``--force`` only for a snapshot, whose every unignored file the snapshot
    holds) and the branch is deleted only at *tip*."""
    if _current_tip(main, wt, branch) != tip:
        raise Refused(f"{branch or wt} moved since it was judged (a new commit); nothing removed")
    ref = preserve(main, keep or tip, kind, wt.parent.name, wt.name, now=now)
    if tree is not None and _work_tree_tree(wt, tip) != tree:
        raise Refused(f"{wt} changed since its snapshot; nothing removed (the snapshot is "
                      f"kept under {ref})")
    for rel in rw.dep_links(main):          # our links, so the worktree reads clean
        rw.unlink_entries(wt / rel, main / rel)
    p = _git(main, "worktree", "remove", *(["--force"] if keep else []), str(wt))
    if p.returncode != 0:
        raise Refused((p.stderr or p.stdout).strip()[:500])
    out = {"removed": str(wt), "preserved": ref}
    if branch:
        p = _git(main, "update-ref", "-d", f"refs/heads/{branch}", tip)
        if p.returncode != 0:
            raise Refused(f"{branch} moved while it was being removed (a new commit): the worktree "
                          f"is removed, the branch is kept; land it, then remove it with "
                          f"`git branch -d {branch}`")
        out["branch_deleted"] = branch
    try:
        wt.parent.rmdir()
    except OSError:
        pass
    return out


def remove(path: str) -> dict:
    wt, main, branch = _own_worktree(path)
    base = _branch_of_main(main)
    # the commits judged below: the branch is deleted only at this tip (a commit made
    # meanwhile keeps it), and landed is asked against the base and its upstream
    tip = _out(main, "rev-parse", "--verify", f"refs/heads/{branch}^{{commit}}")
    if landed_on(main, tip, f"refs/heads/{base}") is None:
        raise Refused(f"{branch} is not merged into {base}; land it first (nothing removed)")
    return retire(main, wt, branch, tip, "landed")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="session_worktree", description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("create"); c.add_argument("repo"); c.add_argument("--name")
    sub.add_parser("land").add_argument("worktree")
    sub.add_parser("remove").add_argument("worktree")
    a = ap.parse_args(argv)
    try:
        out = (create(a.repo, a.name) if a.cmd == "create"
               else land(a.worktree) if a.cmd == "land" else remove(a.worktree))
        where = _placement() if a.cmd == "create" else None
        if where:
            out["placement"] = where
    except (Refused, rw.WorktreeError) as exc:
        print(json.dumps({"ok": False, "error": getattr(exc, "message", None) or str(exc)}))
        return 1
    print(json.dumps({"ok": True, **out}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
