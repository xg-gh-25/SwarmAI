"""worktree_write_gate — PreToolUse gate that keeps an isolated run's writes inside
its own worktree (docs/design/pipeline-run-worktree.md §6.1).

Matcher ``Write|Edit|MultiEdit|NotebookEdit|Bash|Read|Grep``, its own hook group (not
the 4-hour Bash chain), bounded by ``_GATE_TIMEOUT``, fail-open on its own errors,
operator bypass ``SWARM_GATE_FORCE=worktree_write_gate`` in the daemon environment. Close to
zero cost while no run worktree exists. Judgments:

1. this session owns one or more isolated runs (``run_worktree.own_isolated_runs``) →
   DENY writes to the main checkout of any of them (file tools, Bash writes
   ``file_change_classifier`` can parse, git index/ref-changing subcommands there),
   naming the worktree path to use instead (the newest such run's). One exception: a
   path-limited git discard of plain files there (``_main_undo``), the way a run undoes a
   change that reached its main checkout anyway (a copy through a Bash form this gate
   cannot resolve), which would otherwise stop its landing's fast-forward for good. It is
   a discard the git wrapper judges (core/exec_guard):
   refused over another live session's uncommitted files, everything else saved under
   ``refs/swarm-preserved/`` first, so nothing of anyone's work is lost to it. A dispatched
   task's own clone is not judged while a rebase, merge, cherry-pick or revert is in
   progress in it (``_finishing``): the task brings its commits onto the newest upstream
   there (core/task_upstream) and must be able to resolve, finish or abort it;
2. same session → DENY writes into the worktree of a run it does not own (or a
   deregistered one). A write into the worktree of any run it owns is allowed, from
   wherever the call runs: the runs are one session's, and a run whose tree changed
   after its review is reviewed and tested again by its own checks. Each target is
   judged against the run it belongs to, never against whichever run changed last;
3. git state shared by all worktrees → DENY, for every session: ``stash`` inside any
   run worktree; ref changes of another run's ``run/*`` branch; ``worktree
   add/remove/move/prune`` aimed at WT_ROOT. A command run INSIDE a run worktree, or in
   any checkout of the repository of a run the session owns (its main checkout or
   another linked worktree: one git common dir), additionally may not touch any ref but
   the session's own ``run/*`` branches (inside an owned run's worktree: that run's
   branch; anywhere else: the branch of any run the session owns), nor config (without
   --worktree), gc --prune, reflog expire, replace, notes, ``push .``. Any other
   repository (another git common dir) is the session's own business.

4. the session is bound to a real app session and owns no run with a worktree → DENY
   writes into any run's worktree (file tools, Bash writes, git commands that write a
   work tree). Writes to a main checkout are NOT judged: native coding there is the
   default (design 2026-10-24-swarmai-usable-by-anyone §3.4). Nor is a write to a
   repository no owned run has a worktree for: it is edited in place (cleanup decisions
   2026-12-16 §4, P7: no gate pushes native work into a pipeline run).

A file-write deny of rule 1 whose target is already an uncommitted change in the
main checkout (an untracked leftover, a stray edit) adds a note: the worktree is made
from HEAD and does not have that file, and the git discard that undoes it there
(``_main_edit_note``).

Also: a hardlinked regular file (st_nlink > 1) in the worktree is not writable (a
directory's link count is its subdirectories, never a shared file); Read / Grep
of the main checkout gets a reminder (allow + additionalContext). Bash parsing is
fixed at today's parsers — gaps are caught by the sync-time check (§7.2), not by
growing this parser. Public: ``create_worktree_write_gate``, ``judge``.
"""
from __future__ import annotations

import asyncio
import logging
import os
import stat
import threading
import time
from typing import Any

from core.gate_force import force_enabled

logger = logging.getLogger(__name__)

_GATE_TIMEOUT = 3.0
_NOTE_CAP = 1.0      # most a deny hint's git call may take
_NOTE_MARGIN = 0.5   # gate budget kept back for the rest of the judgment
_TL = threading.local()   # .deadline: monotonic end of this judgment's gate budget
_OWN_TTL = 5.0
MATCHER = "Write|Edit|MultiEdit|NotebookEdit|Bash|Read|Grep"
_PATH_KEYS = {"Write": "file_path", "Edit": "file_path", "MultiEdit": "file_path",
              "NotebookEdit": "notebook_path", "Read": "file_path", "Grep": "path"}
_GIT_WRITES_MAIN = frozenset({
    "commit", "add", "rm", "mv", "restore", "checkout", "switch", "stash", "apply", "am",
    "reset", "clean", "merge", "pull", "rebase", "cherry-pick", "revert", "update-index"})
_REF_CMDS = frozenset({"update-ref", "symbolic-ref", "branch", "tag"})
_SHARED_STATE = frozenset({"replace", "notes"})
#: git commands that make a commit on the current branch
_COMMIT_CMDS = frozenset({"commit", "cherry-pick", "revert", "am", "merge"})
#: their forms that make no new commit
_NO_NEW_COMMIT = frozenset({"--abort", "--quit", "--skip", "--show-current-patch"})
HAND_COMMIT_DENY = (
    "a run's code is never committed by hand in its worktree: its landing (`land` in "
    "DELIVER) makes the one commit, from the worktree as it is, and needs the worktree's "
    "HEAD to stay on the run's base. Leave the change uncommitted (staged or not): BUILD, "
    "REVIEW and TEST already read it from the worktree.")
_CONFIG_READ = frozenset({"--get", "--get-all", "--get-regexp", "-l", "--list",
                          "--get-urlmatch", "--show-origin", "--show-scope", "--name-only"})


# E: the stash deny names read-only git commands that exist (no retired run-diff)
STASH_DENY = ("git stash is shared by every worktree (refs/stash): a stash made here can be "
              "popped into the main checkout. To look at the base without moving anything, "
              "use read-only git in this worktree against the branch the run forked from "
              "(`git worktree list` shows the main checkout and its branch <base>): "
              "`git diff <base>...HEAD`, `git show <base>:<path>`.")


def _deny(msg: str) -> dict:
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                   "permissionDecisionReason": "DENY (worktree gate): " + msg}}


def _real(p: str, cwd: str) -> str:
    p = os.path.expanduser(p)
    return os.path.realpath(p if os.path.isabs(p) else os.path.join(cwd or os.getcwd(), p))


def _under(p: str, root: str) -> bool:
    return p == root or p.startswith(root.rstrip(os.sep) + os.sep)


class _Own:
    """The session's isolated run: id, {repo: worktree path}, {repo: main checkout}."""

    def __init__(self, run_id: str, wts: "list[tuple[str, str]]"):
        from core.run_worktree import main_of
        self.id = run_id
        self.wts = dict(wts)
        self.mains = {}
        for name, path in wts:
            m = main_of(path)
            if m is not None:
                self.mains[name] = os.path.realpath(str(m))

    def main_hit(self, p: str) -> "tuple[str, str] | None":
        """(repo, worktree twin of p) when p lies in one of this run's main checkouts."""
        from core.run_worktree import wt_root
        if _under(p, os.path.realpath(str(wt_root()))):
            return None
        for name, main in self.mains.items():
            if _under(p, main):
                return name, os.path.join(self.wts[name], os.path.relpath(p, main))
        return None


def _runs(own: "_Own | list[_Own] | None") -> "list[_Own]":
    """The session's owned runs, newest first: *own* is one run (a caller judging a
    single run) or the list ``_state`` builds from ``run_worktree.own_isolated_runs``."""
    if own is None:
        return []
    return [own] if isinstance(own, _Own) else list(own)


def _main_run(runs: "list[_Own]", p: str) -> "tuple[_Own, tuple[str, str]] | None":
    """(run, (repo, worktree twin of p)) of the newest owned run whose main checkout
    holds *p*, or None."""
    for r in runs:
        m = r.main_hit(p)
        if m is not None:
            return r, m
    return None


def _finishing(main: str) -> bool:
    """*main* is a dispatched task's own clone (core/hive_workspace) with an operation of git
    in progress in it: nobody else works there, and what is started must be finished."""
    from core.hive_workspace import is_order_clone_place
    from core.run_worktree import WorktreeError, busy_state
    try:
        return is_order_clone_place(main) and busy_state(main) is not None
    except WorktreeError:
        return False


def _v1_reserved(p: str, worktree: str, run_id: str) -> "str | None":
    """A v1 run's ``.aidlc/deliverables/`` is reserved: the run's code tree leaves it
    out and nothing writes it (its REPORT stays in the run's records, never in a
    repository), so an agent write there is refused rather than silently not landing."""
    try:
        rel = os.path.relpath(p, os.path.realpath(worktree)).replace(os.sep, "/")
    except ValueError:
        return None
    if not (rel == ".aidlc/deliverables" or rel.startswith(".aidlc/deliverables/")):
        return None
    return (f"{p} is under .aidlc/deliverables/, which run {run_id} reserves: nothing "
            "there lands (the run's REPORT stays in its own records, "
            ".artifacts/runs/<run_id>/REPORT.md); do not write it")


def _file_verdict(p: str, own: "_Own | list[_Own] | None") -> "dict | None":
    """Rules 1 and 2 for one write target *p*. *own*: the session's owned runs (one or a
    list, newest first)."""
    from core.run_worktree import run_for_path
    runs = _runs(own)
    hit = run_for_path(p)
    if hit is not None:
        rid, repo = hit
        if not runs:
            # a session that owns no run never writes into a run's worktree, whatever
            # mode it is in (re-audit 536bb62b: this used to be allowed)
            return _deny(f"{p} is inside run {rid}'s worktree, and this session owns no "
                         "run with a worktree. Only that run's session writes there.")
        mine = next((r for r in runs if r.id == rid), None)
        if mine is None or repo not in mine.wts:
            return _deny(f"{p} is inside run {rid}'s worktree, not this session's run "
                         f"({', '.join(r.id for r in runs)}). Write only under "
                         f"{', '.join(w for r in runs for w in r.wts.values())}.")
        reserved = _v1_reserved(p, mine.wts[repo], rid)
        if reserved:
            return _deny(reserved)
        try:
            st = os.lstat(p)
            # a directory's st_nlink counts its subdirectories; a symlink is not a file
            if stat.S_ISREG(st.st_mode) and st.st_nlink > 1:
                return _deny(f"{p} is a hard link (it shares its data with another file, "
                             "possibly in the main checkout); recreate it as a normal file "
                             "with `cp --remove-destination` style replacement first")
        except OSError:
            pass
        return None
    if runs:
        hit_main = _main_run(runs, p)
        if hit_main is not None:
            r, m = hit_main
            if _finishing(r.mains[m[0]]):
                return None
            note = _main_edit_note(r.mains[m[0]], p)
            return _deny(f"this session's run {r.id} works in its own worktree; do not "
                         f"write the main checkout. Use {m[1]} instead of {p}." + note)
    return None


def _with_deadline(deadline: float, fn, *args):
    """Run *fn* with ``_TL.deadline`` set on this thread, cleared afterwards (also when
    *fn* raises), so a pooled thread never carries one judgment's budget into the next."""
    _TL.deadline = deadline
    try:
        return fn(*args)
    finally:
        _TL.deadline = None


def _budget_left(cap: float) -> float:
    """Seconds a git read inside the judgment may take: *cap*, or less when the gate's
    deadline (``_TL.deadline``, set by ``_decide_by``) minus ``_NOTE_MARGIN`` is nearer,
    so it can never push the judgment past ``_GATE_TIMEOUT``. One read is budgeted: the
    optional deny hint (``_main_edit_note``), which a short budget drops; it never drops
    a deny. The other checks keep their own fixed timeouts."""
    deadline = getattr(_TL, "deadline", None)
    return cap if deadline is None else min(cap, deadline - time.monotonic() - _NOTE_MARGIN)


_GIT_READ_FLAGS = frozenset({"--check", "--stat", "--numstat", "--summary",
                             "--show-current-patch"})


def _git_maintenance(sub: str, args: "list[str]", command: str = "") -> bool:
    """A git command that may run in a main checkout without a run: a read-only form,
    an abort of an operation in progress, or a fast-forward sync of the integration
    branch (it cannot rewrite anyone's uncommitted work: git refuses an overlapping
    fast-forward). ``stash`` / ``reset`` / ``checkout`` stay denied — in a shared
    checkout they move or discard other sessions' work."""
    if sub == "stash" and args[:1] in (["list"], ["show"]):
        return True
    if sub in ("apply", "am") and any(a in _GIT_READ_FLAGS for a in args) \
            and "--apply" not in args:      # --apply turns applying back on
        return True
    if sub in ("merge", "rebase", "cherry-pick", "revert", "am") and "--abort" in args:
        return True   # recovery: it rolls back whoever started the operation
    if sub not in ("pull", "merge") or "--ff-only" not in args:
        return False
    # a fast-forward that cannot touch uncommitted work and only follows upstream:
    # no autostash (it stashes every session's edits; also via -c or config), no
    # rebase/squash, and no target that is a run's branch or the repo itself ('.')
    if "autostash" in command.lower() or any(
            a in ("-r", "--squash", "--no-ff") or a.startswith("--rebase") for a in args):
        return False
    pos = [a for a in args if not a.startswith("-")]
    return not any(a == "." or a.startswith(("run/", "refs/heads/run/")) for a in pos)


def _no_run_git_verdict(g: dict, command: str = "") -> "dict | None":
    """Rule 4 (module docstring) for a git command that writes the work tree, index or
    HEAD (``_GIT_WRITES_MAIN``, minus _git_maintenance): a session without an isolating
    run may not run one inside a run's worktree. A file write there is rule 2's
    (``_file_verdict``). Its own main checkouts are its own business (design
    2026-10-24-swarmai-usable-by-anyone §3.4)."""
    from core.run_worktree import run_for_path
    sub, args = g["sub"], g["args"]
    if sub not in _GIT_WRITES_MAIN or _git_maintenance(sub, args, command):
        return None
    hit = run_for_path(os.path.join(os.path.realpath(g["dir"]), ".swarm-git-op"))
    if hit is not None:
        return _deny(f"git {sub} in {g['dir']} is inside run {hit[0]}'s worktree; this "
                     "session does not own that run. Write only in a worktree of a run of "
                     "your own.")
    return None


def _main_edit_note(main: str, p: str) -> str:
    """The deny's extra line when *p* is already an uncommitted change in the main
    checkout *main* (untracked, modified, deleted, ...): the worktree is made from HEAD,
    so it does not have that version and "the same change in the worktree" cannot reach
    it; the note names the git discard that undoes it there (``main_undo_command``,
    ``V1_MAIN_EDIT_REMEDY`` with the path filled in). '' for a clean path, a directory, a path
    outside *main*, or when git cannot tell in time. The git call gets what is left of
    the gate's budget (``_TL.deadline``) minus ``_NOTE_MARGIN``, at most ``_NOTE_CAP``,
    and is skipped below 0.2s: a hint must never push the judgment past the budget,
    where the gate fails open and the deny itself is lost."""
    from core.run_worktree import git
    rel = os.path.relpath(p, main)
    if rel == "." or rel.startswith(".." + os.sep) or rel == ".." or os.path.isdir(p):
        return ""
    if getattr(_TL, "no_note", False):
        return ""            # a pass whose deny is re-judged afresh: its note is discarded
    budget = _budget_left(_NOTE_CAP)
    if budget < 0.2:
        return ""
    try:
        r = git(main, "status", "--porcelain=v1", "-z", "--untracked-files=all",
                "--no-renames", "--", ":(literal)" + rel, timeout=budget,
                env={"GIT_OPTIONAL_LOCKS": "0"})
    except Exception:   # noqa: BLE001 — a hint only; the deny stands without it
        logger.debug("_main_edit_note: suppressed exception on a fail-safe path", exc_info=True)
        return ""
    if r.returncode != 0 or not r.stdout.strip("\0"):
        return ""
    undo = main_undo_command(main, rel, untracked=r.stdout.startswith("??"))
    return (f"\n{p} is already an uncommitted change in the main checkout, so the worktree "
            f"does not have it. If this session wrote it, re-apply that change at the same "
            f"relative path in the run's worktree, then undo it in the main checkout with "
            f"`{undo}` ({_UNDO_GUARD}). If another session wrote it, leave it alone.")


#: what guards the undo the remedy names (the git wrapper judges it)
_UNDO_GUARD = ("SwarmAI saves it first and refuses when another session's uncommitted "
               "work is there")

# Pipeline v1 has no claim or repo-add command (repos are fixed at `create --repo`), so
# every hint about a main-checkout edit points at this one executable remedy.
V1_MAIN_EDIT_REMEDY = (
    "If this session wrote it, re-apply that change at the same relative path in the "
    "run's worktree, then undo it in the main checkout with `git -C <main checkout> "
    "restore --staged --worktree -- <path>` (a tracked file) or `git -C <main checkout> "
    f"clean -f -- <path>` (an untracked one): {_UNDO_GUARD}. If another session wrote it, "
    "leave it alone.")


def main_undo_command(main: str, rel: str, untracked: bool) -> str:
    """The path-limited git discard (``_main_undo``) that undoes *rel*'s uncommitted change
    in the main checkout *main*: ``clean -f`` for an untracked file, else ``restore
    --staged --worktree`` (a new file in the index goes too)."""
    import shlex
    verb = "clean -f" if untracked else "restore --staged --worktree"
    return f"git -C {shlex.quote(main)} {verb} -- {shlex.quote(rel)}"


#: options of a path-limited discard that only put files back to HEAD (or the index)
_UNDO_FLAGS = {
    "restore": frozenset({"-W", "--worktree", "-S", "--staged", "-SW", "-WS", "-q", "--quiet",
                          "--source=HEAD"}),
    "checkout": frozenset({"-q", "--quiet"}),
    "clean": frozenset({"-f", "--force", "-q", "--quiet", "-n", "--dry-run", "-fq", "-qf"}),
}
_CLEAN_FORCE = frozenset({"-f", "--force", "-fq", "-qf"})
_PATHSPEC_MAGIC = ("*", "?", "[", "\\")


def _main_undo(sub: str, args: "list[str]", d: str, main: str) -> bool:
    """Whether ``git <sub> <args>`` run in *d* only undoes uncommitted changes of plain
    files in the main checkout *main* (rule 1's exception): ``restore`` (worktree and/or
    index, from HEAD or the index), ``checkout [HEAD] -- <paths>``, ``clean`` with one
    ``-f`` (no ``-d``/``-x``/``-X``/``-i``), each naming at least one path, every one a
    plain file path inside *main* (no pathspec magic, glob, ``.`` or directory). Any
    other form (a whole tree, a branch switch, another source, ``reset``) is a write this
    gate keeps denying. Pure parsing plus one stat per path."""
    flags = _UNDO_FLAGS.get(sub)
    if flags is None:
        return False
    before, paths, dashdash = list(args), [], False
    if "--" in args:
        i = args.index("--")
        before, paths, dashdash = args[:i], args[i + 1:], True
    opts = [a for a in before if a.startswith("-")]
    pos = [a for a in before if not a.startswith("-")]
    if any(o not in flags for o in opts):
        return False
    if sub == "restore" and "-s" in before:
        return False
    if sub == "checkout":
        # without `--` a word may be a branch; before it only HEAD names the source
        if not dashdash or pos not in ([], ["HEAD"]):
            return False
    else:
        paths = pos + paths
    if sub == "clean" and sum(o in _CLEAN_FORCE for o in opts) != 1:
        return False          # git clean needs one -f; a second deletes nested repositories
    if not paths:
        return False
    root = os.path.realpath(main)
    for rel in paths:
        if not rel or rel.startswith((":", "-")) or any(c in rel for c in _PATHSPEC_MAGIC):
            return False
        p = _real(rel, d)
        if p == root or not _under(p, root) or os.path.isdir(p) \
                or ".git" in os.path.relpath(p, root).split(os.sep):
            return False
    return True


def v1_command(args: str) -> str:
    """``"$SWARM_BACKEND_BIN" pipeline-v1 <args>``: the run CLI, the same packaged and in
    dev (design 2026-10-24-swarmai-usable-by-anyone §3.2; ``pipeline_command.command_text``).
    The variable names this backend's own program wherever the agent's cwd is."""
    from core import pipeline_command
    return pipeline_command.command_text(args)


def _git_segments(command: str, cwd: str) -> "list[dict]":
    """Each `git …` simple command → {sub, args, dir} with -C / --work-tree /
    --git-dir / GIT_DIR / GIT_WORK_TREE and leading cd/pushd applied."""
    from core.command_wrappers import _wrapper_chdir, leading_assignments
    from core.security_hooks import (_cd_segment_target, _gate_shell_segments,
                                     _skip_leading_wrappers)
    segs = _gate_shell_segments(command) or []
    cur, out = cwd, []
    for seg in segs:
        t = _cd_segment_target(seg, cur)
        if t is not None:
            cur = t or cur
            continue
        toks = _skip_leading_wrappers(seg)
        if not toks or os.path.basename(toks[0]) != "git":
            continue
        d, k = cur, 1
        moved = _wrapper_chdir(seg)            # env -C DIR, mutation_check --cwd DIR
        if moved:
            d = _real(moved, cur)
        for a in leading_assignments(seg):
            if a.startswith("GIT_WORK_TREE="):
                d = _real(a.split("=", 1)[1], cur)
            elif a.startswith("GIT_DIR="):
                d = os.path.dirname(_real(a.split("=", 1)[1], cur))
        while k < len(toks):
            a = toks[k]
            if a in ("-C", "--work-tree", "--git-dir") and k + 1 < len(toks):
                v = _real(toks[k + 1], d)
                d = os.path.dirname(v) if a == "--git-dir" else v
                k += 2
            elif a.startswith(("--work-tree=", "--git-dir=")):
                v = _real(a.split("=", 1)[1], d)
                d = os.path.dirname(v) if a.startswith("--git-dir") else v
                k += 1
            elif a.startswith("-C") and len(a) > 2:
                d, k = _real(a[2:], d), k + 1
            elif a in ("-c", "--namespace", "--exec-path") and k + 1 < len(toks):
                k += 2
            elif a.startswith("-"):
                k += 1
            else:
                break
        out.append({"sub": toks[k] if k < len(toks) else None, "args": toks[k + 1:], "dir": d})
    return out


def _ref_writes(sub: str, args: "list[str]") -> "list[str] | None":
    """Ref names a ref-changing git command writes; None = a read-only form."""
    pos = [a for a in args if not a.startswith("-")]
    flags = [a for a in args if a.startswith("-")]
    if sub == "update-ref":
        return pos[:1] or None
    if sub == "symbolic-ref":
        return pos[:1] if len(pos) >= 2 or "-d" in flags or "--delete" in flags else None
    if sub == "branch":
        reads = {"--list", "-l", "-a", "--all", "-r", "--remotes", "-v", "-vv", "--verbose",
                 "--show-current", "--contains", "--merged", "--no-merged", "--points-at",
                 "--format", "--sort", "--color", "--no-color", "--column"}
        if not pos or any(f.split("=")[0] in reads for f in flags):
            return None
        if any(f in ("-d", "-D", "--delete") for f in flags):
            return pos
        if any(f in ("-m", "-M", "-c", "-C", "--move", "--copy") for f in flags):
            return pos[:2]
        return pos[:1]  # create / -f: the second positional is a start point
    if sub == "tag":
        if not pos or any(f in ("-l", "--list", "-v", "--verify") for f in flags):
            return None
        return pos[:1] if "-d" not in flags and "--delete" not in flags else pos
    return None


# the git subcommands rule 3's strict part judges (resolving a common dir costs one git
# call, so only these pay it)
_STRICT_SUBS = frozenset({"worktree", "config", "gc", "reflog", "push", *_REF_CMDS,
                          *_SHARED_STATE})


def _shares_owned_repo(d: str, runs: "list[_Own]") -> bool:
    """Whether *d* is a checkout of the repository of an owned run: the main checkout
    its git common dir names is one of the runs' main checkouts."""
    from core.run_worktree import main_of
    m = main_of(d)
    return m is not None and os.path.realpath(str(m)) in {
        main for r in runs for main in r.mains.values()}


def _norm_ref(name: str) -> str:
    if name.startswith("refs/"):
        return name
    return "refs/heads/" + name


def _git_verdict(g: dict, own: "_Own | list[_Own] | None") -> "dict | None":
    from core.run_worktree import run_for_path, wt_root
    sub, args, d = g["sub"], g["args"], g["dir"]
    if not sub:
        return None
    in_wt = run_for_path(d)
    runs = _runs(own)
    # the run this git command runs for: the owned run whose worktree it runs in, else
    # the newest owned run whose main checkout it runs in, else the newest owned run
    rd = os.path.realpath(d)
    hit_main = _main_run(runs, rd) if runs else None
    own = (next((r for r in runs if in_wt is not None and r.id == in_wt[0]), None)
           or (hit_main[0] if hit_main else None) or (runs[0] if runs else None))
    # strict only where the run's worktrees live: inside a run worktree, or in a checkout
    # sharing the git common dir of a run this session owns (its main checkout, or a
    # linked worktree of the same repository); any other repository is the session's own
    strict = in_wt is not None or hit_main is not None
    if not strict and runs and sub in _STRICT_SUBS:
        strict = _shares_owned_repo(rd, runs)
    root = os.path.realpath(str(wt_root()))
    # `stash list` / `stash show` only read refs/stash (denied 10-20 and 10-21)
    if sub == "stash" and in_wt is not None and not (args and args[0] in ("list", "show")):
        return _deny(STASH_DENY)
    if sub in _COMMIT_CMDS and in_wt is not None and not _NO_NEW_COMMIT.intersection(args):
        return _deny(HAND_COMMIT_DENY)
    if sub == "worktree" and args and args[0] in ("add", "remove", "move", "prune"):
        if strict or any(_under(_real(a, d), root) for a in args[1:] if not a.startswith("-")):
            return _deny("run worktrees are created and removed by the pipeline tools only")
    if sub in _REF_CMDS:
        names = _ref_writes(sub, args) or []
        # inside an owned run's worktree: that run's branch only; anywhere else (the main
        # checkout, another session's worktree): the branch of any run this session owns
        mine = [own] if in_wt is not None and own is not None and own.id == in_wt[0] else runs
        own_refs = {f"refs/heads/run/{r.id}" for r in mine}
        for n in names:
            r = _norm_ref(n)
            if r.startswith("refs/heads/run/") and r not in own_refs:
                return _deny(f"{r} belongs to another pipeline run")
            if strict and r not in own_refs:
                return _deny(f"refs are shared by every worktree; {sub} on {r} from a run "
                             "worktree would bypass the integration (landing happens at "
                             "deliver stage-complete)")
    if strict:
        if sub == "config" and "--worktree" not in args and not any(
                a in _CONFIG_READ for a in args) and (
                len([a for a in args if not a.startswith("-")]) >= 2
                or any(a.startswith(("--unset", "--add", "--replace", "--rename", "--remove"))
                       for a in args)):
            return _deny("repository config is shared by every worktree; use "
                         "`git config --worktree` or ask the user")
        if (sub == "gc" and any(a.startswith("--prune") for a in args)) \
                or (sub == "reflog" and args[:1] == ["expire"]) or sub in _SHARED_STATE \
                or (sub == "push" and "." in args):
            return _deny(f"git {sub} changes state shared by every worktree")
    if runs and sub in _GIT_WRITES_MAIN and hit_main is not None:
        r, m = hit_main
        if _main_undo(sub, args, d, r.mains[m[0]]) or _finishing(r.mains[m[0]]):
            return None   # rule 1's exception: the git wrapper judges it
        return _deny(f"this session's run {r.id} works in its own worktree; run git "
                     f"{sub} in {r.wts[m[0]]}, not in the main checkout")
    return None


def _bash_targets(command: str, cwd: str) -> "list[tuple[str, str, bool]]":
    """(path, the string as written, read from an interpreter heredoc's text) for each
    write or delete target of *command*, relative ones resolved after its cd's."""
    from core.file_change_classifier import (parse_bash_delete_targets,
                                             parse_bash_heredoc_write_candidates,
                                             parse_bash_write_targets)
    from core.security_hooks import _cd_segment_target, _gate_shell_segments
    base = cwd
    for seg in _gate_shell_segments(command) or []:
        t = _cd_segment_target(seg, base)
        if t:
            base = t
    plain = parse_bash_write_targets(command) + parse_bash_delete_targets(command)
    heredoc = [r for r in parse_bash_heredoc_write_candidates(command) if r not in plain]
    raw = list(dict.fromkeys(plain + heredoc))
    return [(_real(r, base), r, r in heredoc) for r in raw]


def _heredoc_hint(verdict: dict, raw: str) -> dict:
    """A deny of a string read from an interpreter heredoc: which string was taken for
    a write target, why, and the two ways through (design 2026-10-26-pipeline-review-
    closure §5.2 point 3). The deny itself is unchanged: the after-the-fact scan cannot
    catch writes this would let through (another run's worktree, ignored files)."""
    out = verdict.get("hookSpecificOutput") or {}
    out["permissionDecisionReason"] = str(out.get("permissionDecisionReason", "")) + (
        f" The string {raw!r} was read as a possible write target: this heredoc goes to "
        "an interpreter and its text has a write call, so every path-like string in it "
        "counts. Two ways through: write the script to a file and run it (python3 "
        "/tmp/x.py is not read as a heredoc), or cd outside the checkout first so a "
        "relative path no longer lands in it.")
    return verdict

def judge(input_data: "dict[str, Any]", own: "_Own | list[_Own] | None",
          no_run: bool = False) -> "dict | None":
    """The verdict for one tool call (None = allow without comment). *own*: the runs
    this session owns (one ``_Own`` or a list, newest first; None: none). *no_run*:
    rule 4 applies (a bound session that owns no run with a worktree)."""
    tool = input_data.get("tool_name")
    ti = input_data.get("tool_input") or {}
    cwd = input_data.get("cwd") or ""
    runs = _runs(own)
    if tool in ("Read", "Grep"):
        p = ti.get(_PATH_KEYS[tool])
        hit_main = _main_run(runs, _real(p, cwd)) if runs and p else None
        if hit_main is not None:
            r, m = hit_main
            return {"decision": "approve", "additionalContext":
                    f"Note: you are reading the main checkout; run {r.id}'s copy is {m[1]}."}
        return None
    if tool in _PATH_KEYS:
        p = ti.get(_PATH_KEYS[tool])
        if not p:
            return None
        return _file_verdict(_real(p, cwd), own)
    if tool != "Bash":
        return None
    command = ti.get("command") or ""
    if not isinstance(command, str) or not command.strip():
        return None
    if "git" in command:
        for g in _git_segments(command, cwd):
            v = _git_verdict(g, own)
            if v is None and no_run:
                v = _no_run_git_verdict(g, command)
            if v is not None:
                return v
    for p, raw, from_heredoc in _bash_targets(command, cwd):
        v = _file_verdict(p, own)
        if v is not None:
            if from_heredoc and v.get("hookSpecificOutput", {}).get("permissionDecision") == "deny":
                return _heredoc_hint(v, raw)
            return v
    return None


def _any_run_worktree() -> bool:
    from core.run_worktree import wt_root
    root = wt_root()
    try:
        return root.is_dir() and any(d.name.startswith("run_") for d in root.iterdir())
    except OSError:
        return False


def create_worktree_write_gate(session_context: "dict[str, Any]"):
    """Factory (module docstring). session_context: the mutable dict SessionUnit
    updates; ``sdk_session_id`` holds the app session id (read at call time). A context
    marked ``_unbound`` (hook_builder's fallback when no session context was given: its
    id is the agent id, no run can ever be linked to it) never gets rule 4."""
    from core import executors
    cache: dict = {}

    def _state(sid: str, any_wt: bool):
        from core.run_worktree import own_isolated_runs
        from core.security_hooks import _pipeline_runs_root
        # every run the session owns, not only the newest: each write is judged
        # against the run whose worktree it targets
        rs = own_isolated_runs(sid, _pipeline_runs_root()) if sid and any_wt else []
        own = [_Own(r["id"], r["worktrees"]) for r in rs] or None
        nr = bool(sid) and own is None and not session_context.get("_unbound")
        return own, nr

    def _decide(sid: str, input_data: dict) -> "dict | None":
        any_wt = _any_run_worktree()
        if not any_wt and input_data.get("tool_name") in ("Read", "Grep"):
            return None      # rules 1–3 need a worktree; rule 4 never judges reads
        hit = cache.get(sid)
        if hit is None or time.monotonic() - hit[0] > _OWN_TTL:
            own, nr = _state(sid, any_wt)
            cache.clear()
            cache[sid] = (time.monotonic(), own, nr)
            return judge(input_data, own, no_run=nr)
        # a cached deny is judged again afresh below: no hint in this pass (it would be
        # thrown away after spending the shared budget)
        _TL.no_note = True
        try:
            v = judge(input_data, hit[1], no_run=hit[2])
        finally:
            _TL.no_note = False
        if v is not None and v.get("hookSpecificOutput", {}).get("permissionDecision") == "deny":
            cache.pop(sid, None)  # e.g. the run just made a worktree: judge afresh
            return _decide(sid, input_data)
        return v

    def _decide_by(deadline: float, sid: str, input_data: dict) -> "dict | None":
        # the deadline counts from submission, so time queued in the executor is spent too
        return _with_deadline(deadline, _decide, sid, input_data)

    async def _gate(input_data: "dict[str, Any]", tool_use_id: "str | None",
                    context: Any) -> "dict[str, Any]":
        # No verdict → {} (not "approve": an approve would skip can_use_tool's checks).
        if input_data.get("tool_name") not in _PATH_KEYS and input_data.get("tool_name") != "Bash":
            return {}
        sid = str(session_context.get("sdk_session_id") or "")
        t0 = time.monotonic()
        try:
            v = await asyncio.wait_for(
                executors.run_in("gate", _decide_by, time.monotonic() + _GATE_TIMEOUT,
                                 sid, input_data), timeout=_GATE_TIMEOUT)
        except Exception as exc:  # incl. TimeoutError — fail-open, the sync check is the backstop
            ti = input_data.get("tool_input") or {}
            what = ti.get("command") or ti.get(_PATH_KEYS.get(input_data.get("tool_name"), "")) or ""
            logger.warning("worktree_write_gate: judgment failed after %.1fs — failing open "
                           "(%s %s): %s", time.monotonic() - t0, input_data.get("tool_name"),
                           str(what)[:120], type(exc).__name__)
            return {}
        if v is None:
            return {}
        if v.get("hookSpecificOutput", {}).get("permissionDecision") == "deny" \
                and force_enabled("worktree_write_gate", input_data):
            logger.warning("[worktree-gate] FORCE override (%s): %s", sid,
                           v["hookSpecificOutput"]["permissionDecisionReason"][:200])
            return {}
        if "hookSpecificOutput" in v:
            logger.warning("[BLOCKED] worktree_write_gate (%s): %s", sid,
                           v["hookSpecificOutput"]["permissionDecisionReason"][:200])
        return v

    return _gate
