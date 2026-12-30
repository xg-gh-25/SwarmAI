"""turn_changes — what one chat turn changed in the code repos.

The chat's "N files changed" card (KiroCrew style: per-file +/- and an expandable
diff). Built from the same git primitive the pipeline's run worktrees use
(core/run_worktree.change_tree): a CHANGE TREE written from a private copy of the
index (``git add -u`` + ``write-tree`` under ``GIT_INDEX_FILE``), which never
touches the working tree, the real index or any ref.

Flow (one ``TurnChanges`` per turn, owned by the SessionUnit):

- ``TurnChanges.start()`` — at send() admission, snapshot the change tree of every
  code tree (bound-repo checkouts + live run worktrees: the trees
  needs_human_review classifies as ``source``). One job per tree on the dedicated
  ``turn_changes`` pool (core/executors — never the default pool, never the
  ``subprocess`` pool the fail-open safety gates wait on), while the model starts
  thinking; ~0.2s per repo, done long before its first tool call writes. A tree
  whose snapshot timed out (a dead mount) is skipped for ``_COOL_OFF_S``.
- ``note(event)`` / ``note_tool(block)`` — the router feeds every ``file_changed`` of
  the turn and every Edit/Write tool path (a dot-directory file such as
  ``.github/…`` has no ``file_changed``). Bash and interpreter writes are in the
  ``file_changed`` stream (streaming_orchestrator emits them).
- ``finish()`` — at ``result``. **This session's own worktrees** (``session_trees``; one
  created during the turn too) belong to it alone, so whatever changed there is this turn's,
  named or not (a script, sed, cp): the whole tree at the start is compared with the whole
  tree now (``_own_rows``), untracked files included on both sides. A worktree where nothing
  moved (``_state``: HEAD, ``git status`` and the stat of every file it names) costs that one
  look and no diff; a turn that called no tool, and a session without a worktree, not even
  that. **Any other tree** is shared with other sessions, so only the files the turn is known
  to have written are its own: for each tree the turn touched, snapshot again (plus
  its new untracked files) and diff the two trees limited to the touched files, so
  another session's edits elsewhere in the repo never show. A tree that went live
  during the turn (a run worktree the turn created) diffs from its HEAD — the run's
  base. A tree whose start snapshot failed is left off (diffing it from HEAD would
  show earlier uncommitted work as this turn's), and so is any other tree. Files
  outside the trees (SwarmWS knowledge and content) are the turn's deliverables,
  not code changes. Bookkeeping paths inside a tree (``Knowledge/DailyActivity/``,
  ``.context/``, ``.aidlc/deliverables/``) are left off too (``_excluded``).

The block carries counts and the two tree ids, not the diff text: the card fetches
one file's diff on demand (``diff_text``, GET /api/chat/turn-diff), so diff text
never lands in the messages table — its FTS index and session recall read message
content into prompts. The trees are unreferenced objects in the repo's object
store; git gc prunes them after its grace period (two weeks by default), after
which a row still shows its counts but its diff is gone.

Content-based: a commit made during the turn does not hide its changes. Known
limits: in a shared tree an untracked file that existed before the turn and was rewritten
shows as added; in a session worktree a file a tool the session started rewrote (a
generated document, a formatter) is listed like any other, as git does not say who wrote
it; past MAX_NEW_FILES / MAX_NEW_BYTES only the smallest new files are read, the others are
rows without a diff, up to a card's, and the rest counted (``omitted``). A display aid: every failure degrades to "no card" and never holds the
turn — ``finish`` is bounded by ``FINISH_BUDGET_S`` (a hang guard for a git call
stuck on a dead network mount; on expiry the result goes out with the trees diffed
so far).

The turn's landings (``read_landings``, core/session_landings) are read beside the rows, on
their own pool and time (``LANDINGS_BUDGET_S``): slow rows take nothing from them. What could
not be read then is ``unknown`` on the stored card, and is read again when the person looks at
the card (``reread_landings``), which writes the card back once everything was read.

Key public symbols: ``TurnChanges``, ``read_landings``, ``reread_landings``, ``diff_text``, ``diff_trees``, ``allowed_repo``, ``code_roots``,
``session_trees``, ``base_refs``, ``fork``, ``tree_rows``, ``HeadMoved``,
``MAX_FILES``, ``MAX_DIFF_LINES``.
"""
from __future__ import annotations

import asyncio
import copy
import logging
import os
import re
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Iterable, NamedTuple, Optional

logger = logging.getLogger(__name__)

# Rows on the card; beyond: the block says how many were left out.
MAX_FILES = 60
# A file with more changed lines than this is "file only" (its diff is not offered);
# the on-demand diff is refused beyond MAX_DIFF_CHARS whatever the row says.
MAX_DIFF_LINES = 4000
MAX_DIFF_CHARS = 1_000_000
# Hang guards only (a git call on a dead network mount never returns). Per call, and
# for the whole of finish(); on expiry that tree / the card is left out.
GIT_TIMEOUT_S = 30.0
FINISH_BUDGET_S = 10.0
# The landings' own time: read beside the rows, never on what slow rows left of theirs.
LANDINGS_BUDGET_S = 10.0
# Landings expanded on one card (core/session_landings, ~9 git calls each); a turn
# with more says so (landed_truncated) and Canvas lists them.
MAX_LANDINGS = 4
# A session worktree's untracked files are read whole up to this much (at the turn's start and
# at its end); beyond it (a build output git does not ignore) only a few of the turn's are.
MAX_NEW_FILES = 2000
MAX_NEW_BYTES = 50 * 1024 * 1024
# The tools whose input names the file they write (dot paths have no file_changed).
WRITE_TOOLS = frozenset({"Edit", "Write", "MultiEdit", "NotebookEdit"})

# Bookkeeping a turn writes alongside its work, never a code change of its own: the
# session log, context files, and the run's committed copies of its documents (the
# documents themselves are the turn's deliverables). Matched at the ROOT of the
# repo-relative path only: a deeper `src/.context/x.py` is code and stays on the card
# (matching at any depth would let a change hide from it).
_EXCLUDED_PREFIXES = ("Knowledge/DailyActivity/", ".context/", ".aidlc/deliverables/")


def _excluded(rel: str) -> bool:
    """A repo-relative path the changes card leaves off (chat turn spec v6 §7.4)."""
    rel = rel.replace(os.sep, "/")
    return any(rel.startswith(p) for p in _EXCLUDED_PREFIXES)
_SHA_RE = re.compile(r"^[0-9a-f]{40}([0-9a-f]{24})?$")


def _git(cwd: str, *args: str, env: Optional[dict] = None, ok: Iterable[int] = (0,),
         stdin: Optional[bytes] = None) -> str:
    # Literal pathspecs: a Next.js route file `[id].tsx` is a glob otherwise and
    # would pull another file's hunks into its row. GIT_OPTIONAL_LOCKS=0: these reads
    # run at every turn end and must never take the checkout's index.lock (a status /
    # diff refresh would, and a concurrent commit there would then fail).
    r = subprocess.run(  # lifetime: a short local git command; starts no long-lived children
        ["git", *args], cwd=cwd, capture_output=True, timeout=GIT_TIMEOUT_S, input=stdin,
        env={**os.environ, "GIT_LITERAL_PATHSPECS": "1", "GIT_OPTIONAL_LOCKS": "0",
             **(env or {})},
    )
    if r.returncode not in tuple(ok):
        raise RuntimeError(f"git {args[0]} failed ({r.returncode}): {r.stderr.decode('utf-8', 'replace')[:200]}")
    return r.stdout.decode("utf-8", "replace")


def _tree(top: str, add: Iterable[str] = ()) -> str:
    """The change tree of repo *top*: a private index copy, ``add -u`` (+ *add*), write-tree."""
    index = _git(top, "rev-parse", "--git-path", "index").strip()
    index_path = index if os.path.isabs(index) else os.path.join(top, index)
    # A private DIRECTORY: with split-index on, git writes sharedindex.* next to the
    # index file it is given; removing the directory removes those too.
    tmpdir = tempfile.mkdtemp(prefix="swarm-turn-idx-")
    tmp = os.path.join(tmpdir, "index")
    try:
        if os.path.exists(index_path):
            # copy2 keeps the mtime: git's racy-entry check compares entry mtimes with
            # the index file's, and a fresh mtime would hide a same-second edit.
            shutil.copy2(index_path, tmp)
        env = {"GIT_INDEX_FILE": tmp}
        _git(top, "add", "-u", env=env)
        new = [r for r in add if os.path.lexists(os.path.join(top, r))]
        if new:
            # One call for all new files (a scaffold turn writes hundreds); an ignored
            # path is skipped (exit 1). A path that is gone by now, or one inside a
            # submodule, aborts the whole call (128): again without the gone ones, and only
            # when none is gone one at a time, skipping the refused ones.
            while new:
                listed = "\0".join(new).encode("utf-8", "surrogateescape")
                try:
                    _git(top, "add", "--ignore-errors", "--pathspec-from-file=-", "--pathspec-file-nul",
                         env=env, ok=(0, 1), stdin=listed)
                    break
                except RuntimeError:
                    still = [r for r in new if os.path.lexists(os.path.join(top, r))]
                    if len(still) == len(new):
                        for rel in new:
                            _git(top, "add", "--", rel, env=env, ok=(0, 1, 128))
                        break
                    new = still
        return _git(top, "write-tree", env=env).strip()
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


def _toplevel(path: str) -> Optional[str]:
    d = path if os.path.isdir(path) else os.path.dirname(path)
    while d and not os.path.isdir(d):
        d = os.path.dirname(d)
    if not d:
        return None
    try:
        top = _git(d, "rev-parse", "--show-toplevel").strip()
    except (RuntimeError, OSError, subprocess.SubprocessError):
        return None
    return os.path.realpath(top) if top else None


def _main_checkout(top: str) -> str:
    """The checkout whose object store holds *top*'s objects (a worktree → its main)."""
    try:
        common = _git(top, "rev-parse", "--path-format=absolute", "--git-common-dir").strip()
    except (RuntimeError, OSError, subprocess.SubprocessError):
        return top
    return os.path.realpath(os.path.dirname(common)) if os.path.basename(common) == ".git" else top


def _parse_numstat(out: str) -> dict[str, tuple[Optional[int], Optional[int]]]:
    """``--numstat -z`` → {path: (added, deleted)}; None for a binary file."""
    stats: dict[str, tuple[Optional[int], Optional[int]]] = {}
    for rec in out.split("\0"):
        parts = rec.split("\t", 2) if rec else []
        if len(parts) == 3:
            a, d, p = parts
            stats[p] = (None, None) if a == "-" else (int(a), int(d))
    return stats


def _parse_name_status(out: str) -> dict[str, str]:
    items = [x for x in out.split("\0") if x]
    return {items[i + 1]: {"A": "added", "D": "deleted"}.get(items[i][:1], "modified")
            for i in range(0, len(items) - 1, 2)}


def code_roots() -> list[str]:
    """Every code tree a turn may write: bound checkouts + live run worktrees."""
    try:
        from core.needs_human_review import _worktree_roots
        from core.project_registry import get_swarmws
        return [os.path.realpath(p) for p, _repo in _worktree_roots(str(get_swarmws())) if Path(p).is_dir()]
    except Exception as exc:  # noqa: BLE001 — no roots = no card
        logger.debug("turn_changes: code roots unavailable: %s", exc)
        return []


def session_trees(session_id: Optional[str]) -> list[tuple[str, str]]:
    """This session's own worktrees (``scripts/session_worktree`` create:
    ``refs/heads/session/<key>-…``) in the bound repos, as (realpath, branch): code
    trees of its turns (design 2026-10-26-turn-cards-unified.md §3.4). One
    ``git worktree list`` per bound repo; blocking, run it in a pool."""
    from core.app_session_id import session_key, valid_app_session_id
    if not valid_app_session_id(session_id):
        return []
    try:
        from core.session_landings import _bound_checkouts
        repos = _bound_checkouts()
    except Exception as exc:  # noqa: BLE001 — no repos: no session trees
        logger.debug("turn_changes: bound repos unavailable: %s", exc)
        return []
    prefix = f"refs/heads/session/{session_key(session_id)}-"
    try:
        from scripts.session_worktree import root as _sw_root
        sw_root = os.path.realpath(_sw_root())
    except Exception as exc:  # noqa: BLE001 — no root known: no detached worktree is ours
        logger.debug("turn_changes: session-worktree root unavailable: %s", exc)
        sw_root = None
    out: list[tuple[str, str]] = []
    for repo in repos:
        try:
            listing = _git(repo, "worktree", "list", "--porcelain")
        except (RuntimeError, OSError, subprocess.SubprocessError) as exc:
            logger.debug("turn_changes: worktree list of %s failed: %s", repo, exc)
            continue
        ours: Optional[set[str]] = None      # this session's branches, read once if needed
        path = None
        for line in listing.splitlines():
            if line.startswith("worktree "):
                path = line[len("worktree "):]
            elif line.startswith("branch ") and path and line[len("branch "):].startswith(prefix):
                if os.path.isdir(path):
                    out.append((os.path.realpath(path), line[len("branch refs/heads/"):]))
            elif line == "detached" and path and sw_root and os.path.isdir(path):
                # create names it <root>/<name>/<repo> on session/<key>-<name> (§3.6):
                # detached, it is ours when that branch exists for its <name>
                real = os.path.realpath(path)
                parts = os.path.relpath(real, sw_root).split(os.sep)
                if len(parts) != 2 or parts[0] in ("..", "."):
                    continue
                if ours is None:
                    try:
                        # for-each-ref matches whole path segments: list session/, filter
                        ours = {r for r in _git(repo, "for-each-ref", "--format=%(refname)",
                                                "refs/heads/session/").split() if r.startswith(prefix)}
                    except (RuntimeError, OSError, subprocess.SubprocessError):
                        ours = set()
                if prefix + parts[0] in ours:
                    out.append((real, (prefix + parts[0])[len("refs/heads/"):]))
    return out


def _tree_of(top: str, commit: str) -> Optional[str]:
    try:
        return _git(top, "rev-parse", f"{commit}^{{tree}}").strip() or None
    except (RuntimeError, OSError, subprocess.SubprocessError):
        return None


def _created_commit(top: str, branch: str) -> Optional[str]:
    """The commit *branch* was created at (its reflog's ``branch: Created from``
    entry, read through git), or None: then the tree is left off, never diffed from
    a guess."""
    try:
        raw = _git(top, "reflog", "show", "--format=%H%x00%gs", f"refs/heads/{branch}", "--")
    except (RuntimeError, OSError, subprocess.SubprocessError):
        return None
    created = [x.split("\0", 1)[0] for x in raw.splitlines()
               if "\0" in x and x.split("\0", 1)[1].startswith("branch: Created from")]
    return created[-1] if created else None


# A fixed identity for the throwaway commits (_throwaway). Never the user's.
_REPLAY_ID = {"GIT_AUTHOR_NAME": "swarm-turn", "GIT_AUTHOR_EMAIL": "turn@swarm.invalid",
              "GIT_COMMITTER_NAME": "swarm-turn", "GIT_COMMITTER_EMAIL": "turn@swarm.invalid",
              "GIT_AUTHOR_DATE": "@0 +0000", "GIT_COMMITTER_DATE": "@0 +0000"}


def _throwaway(top: str, tree: str, *parents: str) -> str:
    """An unreferenced commit of *tree*: git's merges want commits; gc removes it."""
    return _git(top, "commit-tree", tree.strip(), *(x for p in parents for x in ("-p", p)), "-m", "turn",
                env=_REPLAY_ID).strip()


def _rebased_start(top: str, start: str, head_s: str, base_s: str, base_e: str) -> Optional[str]:
    """The turn-start tree *start* (HEAD *head_s* then) moved from merge-base *base_s*
    onto *base_e* (design 2026-10-26-turn-cards-unified.md §3.6): *start* itself when
    the base did not move, the replayed tree when it did, None when the replay
    conflicts or git cannot do it (the tree is then left off, never diffed S..E)."""
    if base_s == base_e:
        return start
    try:
        commit = _throwaway(top, start, head_s)
        out = _git(top, "merge-tree", "--write-tree", f"--merge-base={base_s}", base_e, commit)
    except (RuntimeError, OSError, subprocess.SubprocessError) as exc:
        logger.info("turn_changes: start of %s not replayable onto the new base (%s) — left off", top, exc)
        return None
    return out.splitlines()[0].strip() if out.strip() else None


def base_refs(top: str) -> list[str]:
    """What a session worktree's own work is measured against: the main checkout's branch
    (where ``land`` lands it) and that branch's upstream when it is fetched (the main
    checkout may be behind it, and the worktree start from it: core/upstream_start). Raises
    RuntimeError when the main checkout is on no branch."""
    from core.upstream_start import upstream
    main = _main_checkout(top)
    ref = _git(main, "symbolic-ref", "-q", "HEAD").strip()
    up = upstream(main, ref)
    fetched = up and _git(main, "for-each-ref", "--format=%(refname)", up["ref"]).strip()
    return [ref, up["ref"]] if fetched else [ref]


def fork(top: str, commit: str, refs: list[str]) -> str:
    """The commit *commit*'s own work sits on: its nearest ancestor that any of *refs* has.
    When there are several (it holds commits of two *refs* that went apart), a throwaway
    commit of their merge, so none of those commits is taken for its own work; of the first
    when they do not merge cleanly."""
    bases = _git(top, "merge-base", "--all", commit, *refs).split()
    base = bases[0]
    for other in bases[1:]:
        try:
            tree = _git(top, "merge-tree", "--write-tree", base, other).splitlines()[0].strip()
            base = _throwaway(top, tree, base, other)
        except (RuntimeError, OSError, subprocess.SubprocessError) as exc:
            logger.info("turn_changes: bases of %s do not merge (%s)", top, exc)
    return base


# What git writes in a worktree's HEAD reflog when a commit is MADE there; a checkout, a reset,
# a fast-forward or a rebase's own start and finish only go to a commit that was there.
_MADE = re.compile(r"^(commit|cherry-pick|revert|am|swarm-commit)\b"
                   r"|^[^:]*\((pick|squash|fixup|reword|edit|continue|amend)\)")


def _without_own(top: str, base: str, since: str) -> str:
    """*base* without the commits this worktree made (its own HEAD reflog says which): a turn
    that pushed or merged its work has it in *base*, between others' commits when it did so
    more than once, and it is the turn's work all the same. An earlier turn's commit is taken
    out too, which changes nothing: it is in the tree the turn started from. *since*: the base
    at the turn's start. A commit that cannot be taken out (others changed the same lines
    since) stays."""
    moves = _git(top, "log", "-g", "--format=%H%x00%gs", "HEAD", "--", ok=(0, 128))     # 128: no reflog
    made = {sha for sha, _, why in (m.partition("\0") for m in moves.splitlines()) if _MADE.match(why)}
    if not made:
        return base
    runs: list[list[str]] = []          # [newest, the parent of its oldest], newest run first
    for line in _git(top, "rev-list", "--topo-order", "--no-merges", "--parents", base, "--not", since).splitlines():
        sha, *parents = line.split()
        if sha in made and parents:
            if runs and runs[-1][1] == sha:
                runs[-1][1] = parents[0]
            else:
                runs.append([sha, parents[0]])
    for newest, before in runs:
        if base == newest:
            base = before
            continue
        try:
            tree = _git(top, "merge-tree", "--write-tree", f"--merge-base={newest}", base, before).splitlines()[0]
            base = _throwaway(top, tree, base)
        except (RuntimeError, OSError, subprocess.SubprocessError) as exc:
            logger.info("turn_changes: %s cannot be taken out of the base of %s (%s)", newest[:12], top, exc)
    return base


def _start_on_base(top: str, start: str, head_s: Optional[str], head_e: Optional[str]) -> Optional[str]:
    """_rebased_start for a session tree: the bases are where its own work sits (``fork``)
    at the start (HEAD *head_s*) and now (*head_e*), the latter without what the turn itself
    pushed or merged. Unknown head or base: *start*, as before (nothing to correct with)."""
    if not head_s or not head_e or head_s == head_e:
        return start
    try:
        refs = base_refs(top)
        base_s, base_e = fork(top, head_s, refs), fork(top, head_e, refs)
        base_e = _without_own(top, base_e, base_s)
    except (RuntimeError, OSError, subprocess.SubprocessError):
        return start
    return _rebased_start(top, start, head_s, base_s, base_e)


# Start snapshots per send are bounded: past this many trees the rest are not
# snapshotted, and their edits are left off the card (never diffed from a guess).
MAX_START_SNAPSHOTS = 32


def _pool(name: str = "turn_changes"):
    """A dedicated pool (core/executors): "turn_snapshot" for start snapshots,
    "turn_changes" for the rest — never the default pool, never the 'subprocess'
    pool the fail-open safety gates wait on."""
    from core import executors
    return executors.get_pool(name)


# A root whose snapshot timed out (a dead network mount) is skipped for a while, so
# it does not tie up a worker on every send.
_COOL_OFF_S = 600.0
_cool_off: dict[str, float] = {}


def _cooling(root: str) -> bool:
    return _cool_off.get(root, 0.0) > time.monotonic()


def _head(top: str) -> Optional[str]:
    try:
        return _git(top, "rev-parse", "-q", "--verify", "HEAD^{commit}").strip() or None
    except (RuntimeError, OSError, subprocess.SubprocessError):
        return None


class _State(NamedTuple):
    """What tells that something in a tree moved, without reading a file: two equal states
    have the same content. ``git status`` alone does not tell it (a changed file changed
    again reads the same), so each file it names has its stat beside it."""
    head: Optional[str]
    entries: tuple          # (``XY path``, (mtime, ctime, inode, size) or None), as git status lists them

    @property
    def new(self) -> dict[str, int]:
        """The untracked files (never an ignored one, or a repository inside): path -> size."""
        return {e[3:]: st[-1] for e, st in self.entries if st and e.startswith("?? ") and not e.endswith("/")}


def _state(top: str) -> _State:
    entries = []
    for e in _git(top, "status", "--porcelain", "-z", "-uall", "--no-renames",
                  "--ignore-submodules=dirty").split("\0"):
        if e:
            try:
                st = os.lstat(os.path.join(top, e[3:]))
                entries.append((e, (st.st_mtime_ns, st.st_ctime_ns, st.st_ino, st.st_size)))
            except OSError:         # deleted
                entries.append((e, None))
    return _State(_head(top), tuple(entries))


def _fits(new: dict[str, int]) -> bool:
    return len(new) <= MAX_NEW_FILES and sum(new.values()) <= MAX_NEW_BYTES


def new_files_to_read(new: dict[str, int]) -> list[str]:
    """The untracked files of *new* (path -> size) a snapshot reads: all of them, or, beyond
    MAX_NEW_FILES / MAX_NEW_BYTES, the smallest ones up to a card's rows."""
    if _fits(new):
        return list(new)
    out, size = [], 0
    for p in sorted(new, key=lambda p: (new[p], p))[:MAX_FILES]:
        size += new[p]
        if size > MAX_NEW_BYTES:
            break
        out.append(p)
    return out


class _Start(NamedTuple):
    """One code tree at the turn's start. ``state``: only for this session's own worktree,
    whose ``tree`` then holds its untracked files too (none when they do not fit)."""
    top: str
    tree: str
    taken: float            # monotonic time the snapshot was done
    head: Optional[str]
    state: Optional[_State] = None


def _snapshot_root(root: str, own: bool = False) -> _Start:
    """The start of one code tree (*own*: a worktree of this session). A job that ran as long as a git
    timeout — whatever it raised: _toplevel turns a timeout into "not a tree" —
    puts the root in cool-off."""
    if _cooling(root):
        raise RuntimeError("cooling off after a timeout")
    began = time.monotonic()
    try:
        top = _toplevel(root)
        if not top:
            raise RuntimeError("not a git tree")
        # the state first: an edit made while the tree is written then reads as a change
        mark = index_mark(top) if own else None
        state = _state(top) if own else None
        head = state.head if state else _head(top)
        new = state.new if state else {}
        tree = _tree(top, add=new if _fits(new) else ())
        if own and index_mark(top) != mark:
            raise HeadMoved(top)
        return _Start(top, tree, time.monotonic(), head, state)
    except Exception:
        if time.monotonic() - began >= GIT_TIMEOUT_S * 0.9:
            _cool_off[root] = time.monotonic() + _COOL_OFF_S
        raise


def _retrieve(fut: "asyncio.Future") -> None:
    """A job nobody awaits (the turn did not touch that repo) must not log
    'exception was never retrieved' every turn."""
    if not fut.cancelled() and fut.exception() is not None:
        logger.debug("turn_changes: start snapshot failed: %s", fut.exception())


class TurnChanges:
    """One turn's code changes: a start snapshot per tree, the files the turn is known to have
    written, and this session's own worktrees whole."""

    def __init__(self, roots: Optional[Iterable[str]] = None, *,
                 session_id: Optional[str] = None, turn_id: Optional[str] = None,
                 context: Optional[dict] = None):
        # None: discover the trees in the pool (code_roots reads run.json files).
        self._given = None if roots is None else [os.path.realpath(r) for r in roots]
        # This turn's landings are read by (session, turn id) from the stamp
        # a landing writes (core/session_landings.stamp); no turn id, none.
        # *context* is the session's hook context: run_owner_gate marks there that the
        # turn ran a landing command, session_worktree or a pipeline landing
        # (``_turn_sw``); none, no read; and that it ran a session_worktree command
        # (``_turn_worktree``).
        self._session_id, self._turn_id, self._context = session_id, turn_id, context
        self._made = self._landed = False       # what the context says of the turn, read as it ends
        # The card, computed once per turn: result and Stop may both finish it.
        self._result: Optional[asyncio.Future] = None
        self._jobs: dict[str, asyncio.Future] = {}      # root -> its _Start
        self._discovery: Optional[asyncio.Future] = None
        self._raw: dict[str, None] = {}                 # the paths as noted, in order
        self._partial: list[dict] = []
        self._left = 0                                  # new files counted, not read (_own_rows)
        self._skipped: set[str] = set()                 # live at the start, not snapshotted
        self._session_roots: set[str] = set()           # this session's worktrees at the start
        # When the turn's first tool call was seen: a start snapshot taken after it
        # may already hold the turn's own edit, so that tree is left off.
        self._first_tool_at: Optional[float] = None

    @classmethod
    def start(cls, roots: Optional[Iterable[str]] = None, *, session_id: Optional[str] = None,
              turn_id: Optional[str] = None, context: Optional[dict] = None) -> "TurnChanges":
        """Begin a turn: discover the trees, then snapshot each in its own pool job."""
        tc = cls(roots, session_id=session_id, turn_id=turn_id, context=context)
        loop = asyncio.get_running_loop()
        pool = _pool("turn_snapshot")

        async def kick() -> None:
            if tc._given is not None:
                found = tc._given
            else:
                found = await loop.run_in_executor(pool, code_roots)
                own = await loop.run_in_executor(pool, session_trees, tc._session_id)
                tc._session_roots = {p for p, _b in own}
                # its own first: a snapshot taken after the first tool call is of no use
                found = [*(p for p, _b in own), *(p for p in found if p not in tc._session_roots)]
            tc._skipped = set(found[MAX_START_SNAPSHOTS:])
            if tc._skipped:
                logger.warning("turn_changes: %d code trees not snapshotted (cap %d)", len(tc._skipped), MAX_START_SNAPSHOTS)
            for root in found[:MAX_START_SNAPSHOTS]:
                fut = loop.run_in_executor(pool, _snapshot_root, root, root in tc._session_roots)
                fut.add_done_callback(_retrieve)
                tc._jobs[root] = fut

        tc._discovery = asyncio.ensure_future(kick())
        tc._discovery.add_done_callback(_retrieve)
        return tc

    async def ready(self) -> None:
        """Wait for every start snapshot (tests; finish() waits only for what it needs)."""
        if self._discovery is not None:
            await self._discovery
        for fut in list(self._jobs.values()):
            try:
                await fut
            except Exception:  # noqa: BLE001 — finish() reports a failed start
                logger.debug("ready: suppressed exception on a fail-safe path", exc_info=True)
                pass

    def note(self, event: dict) -> None:
        """Remember a ``file_changed`` event's file."""
        path = event.get("absolutePath") or event.get("path")
        if isinstance(path, str) and os.path.isabs(path):
            self._raw[path] = None

    def note_tool(self, block: dict) -> None:
        """Remember the file an Edit/Write tool_use names, and when the turn's first
        tool call (any tool: a Bash write is only seen after it ran) went out."""
        if not isinstance(block, dict) or block.get("type") != "tool_use":
            return
        if self._first_tool_at is None:
            self._first_tool_at = time.monotonic()
        if block.get("name") not in WRITE_TOOLS:
            return
        inp = block.get("input") if isinstance(block.get("input"), dict) else {}
        path = inp.get("file_path") or inp.get("notebook_path")
        if isinstance(path, str) and os.path.isabs(path):
            self._raw[path] = None

    async def finish(self) -> Optional[dict]:
        """The ``turn_changes`` block for this turn, or None when nothing changed.
        Computed once: every call of the turn (``result`` and Stop may both come)
        awaits the same task and gets its own copy, so a second call never sees a
        card without the in-place rows the first one consumed. The task is shielded:
        a cancelled caller does not cancel it. Bounded by FINISH_BUDGET_S: on expiry
        the trees already diffed are shown, the rest are left off."""
        if self._result is None:
            self._result = asyncio.ensure_future(self._compute())
            self._result.add_done_callback(_retrieve)
        block = await asyncio.shield(self._result)
        return copy.deepcopy(block) if block is not None else None

    async def _compute(self) -> Optional[dict]:
        raw, self._raw = self._raw, {}
        self._partial, self._left = [], 0
        # read before the first await: the context is the session's, and after a Stop the next
        # turn resets it while this one still finishes. A session_worktree command (a
        # sub-agent's too) may have made a worktree that was not there at the start.
        said = self._context
        self._made = bool(self._session_id) and (said is None or bool(said.get("_turn_worktree")))
        self._landed = said is None or bool(said.get("_turn_sw"))
        # no landing command: no look. Beside the rows, on its own pool and time
        landings = asyncio.ensure_future(read_landings(self._session_id, self._turn_id)) \
            if self._session_id and self._turn_id and self._landed else None
        if raw or self._own_started() or self._made:
            try:
                await asyncio.wait_for(self._finish(raw), FINISH_BUDGET_S)
            except asyncio.TimeoutError:
                logger.warning("turn_changes: finish exceeded %.0fs — showing %d rows", FINISH_BUDGET_S, len(self._partial))
        block = _block(self._partial, await landings if landings else None, self._left)
        if block is not None and self._turn_id:
            block["turn_id"] = self._turn_id
        return block

    def _own_started(self) -> list[str]:
        """This session's worktrees to compare whole: none for a turn that called no tool,
        and only those whose start snapshot is there. One still running was not taken before
        the first tool call, so it is of no use and the turn's end does not wait for it."""
        if self._first_tool_at is None:
            return []
        return [r for r in self._session_roots if r in self._jobs and self._jobs[r].done()]

    async def _finish(self, raw: dict[str, str]) -> None:
        loop = asyncio.get_running_loop()
        pool = _pool()
        if self._discovery is not None:
            await self._discovery
        known = sorted([*self._jobs, *self._skipped], key=len, reverse=True)
        by_root, later = await loop.run_in_executor(pool, _group, raw, known,
                                                    self._session_id, self._made)
        for root in self._own_started():
            by_root.setdefault(root, [])
        for root, paths in sorted(by_root.items()):
            if root not in self._jobs:
                logger.info("turn_changes: %s was not snapshotted (cap) — left off", root)
                continue
            try:
                # shield: a timed-out finish must not cancel the shared job
                start = await asyncio.shield(self._jobs[root])
            except Exception as exc:  # noqa: BLE001 — no start: this tree stays off
                logger.info("turn_changes: no start snapshot for %s (%s) — left off", root, exc)
                continue
            if self._first_tool_at is not None and start.taken > self._first_tool_at:
                logger.info("turn_changes: start snapshot of %s came after the first tool call — left off", root)
                continue
            await self._diff_into(loop, pool, start, paths)
        # Trees that went live during the turn: a run worktree from its HEAD, a
        # session worktree from the commit it was created at.
        for _top, (paths, start) in sorted(later.items()):
            await self._diff_into(loop, pool, start, paths)

    async def _diff_into(self, loop, pool, start: _Start, paths: list[str]) -> None:
        top = start.top
        rels = sorted({rel for rel in (os.path.relpath(p, top) for p in paths if p.startswith(top + os.sep))
                       if not _excluded(rel)})
        if not rels and start.state is None:
            return
        try:
            if start.state is not None:
                rows, left = await loop.run_in_executor(pool, _own_rows, start, rels)
                self._left += left
            else:
                rows = await loop.run_in_executor(pool, _diff_top, top, rels, start.tree or None)
            self._partial.extend(rows)
        except Exception as exc:  # noqa: BLE001 — leave this tree off the card
            logger.warning("turn_changes: diff of %s failed: %s", top, exc)


async def read_landings(session_id: str, turn_id: str, pool: str = "turn_landings") -> dict:
    """This turn's landings (core/session_landings.read_turn), within LANDINGS_BUDGET_S;
    never raises: what could not be read is ``unknown`` (``reread_landings``), a landing of
    the turn still under way (it was stopped meanwhile) included."""
    from core import session_landings as sl
    deadline = sl.Deadline(LANDINGS_BUDGET_S)
    late = [{"repo": "", "reason": "landing"}] if sl.named(session_id, turn_id) in sl.UNDER_WAY else []
    try:
        found = await asyncio.wait_for(asyncio.get_running_loop().run_in_executor(
            _pool(pool), lambda: sl.read_turn(session_id, turn_id, deadline=deadline, limit=MAX_LANDINGS)),
            LANDINGS_BUDGET_S + 1)      # the read ends itself in time, with what it got
        return {**found, "unknown": [*found["unknown"], *late]}
    except asyncio.TimeoutError:
        reason = "timeout"
    except Exception as exc:  # noqa: BLE001 — a display aid
        logger.warning("turn_changes: landings unreadable: %s", exc)
        reason = "unreadable"
    return {"landed": [], "unverified": 0, "truncated": False, "unknown": [{"repo": "", "reason": reason}]}


async def reread_landings(session_id: str, turn_id: str) -> Optional[dict]:
    """The stored card of a turn whose landings could not all be read at its end, read again
    because the person looks at it (POST /api/chat/sessions/{sid}/turns/{turn}/landings).
    What it finds is added to the landings the card has, and the card is written back, whole
    once nothing is ``unknown``. A read that finds nothing, or misses a landing the card has,
    did not see everything (a repository no longer bound, an expired reflog): what the card
    could not read stays unread. None when the session has no such card."""
    from database import db
    found = await read_landings(session_id, turn_id, "canvas_changes")
    card: dict = {}

    def mend(block: dict) -> bool:
        if block.get("type") != "turn_changes" or block.get("turn_id") != turn_id:
            return False
        if not block.get("unknown"):
            card.update(block)
            return False
        had = block.get("landed") or []
        seen = {(x["gitRoot"], x["new"]) for x in found["landed"]}
        missed = [x for x in had if (x.get("gitRoot"), x.get("new")) not in seen]
        unknown = found["unknown"] or (block["unknown"] if missed else [])
        card.update(_block(block.get("files") or [], {**found, "landed": [*found["landed"], *missed], "unknown": unknown},
                           block.get("omitted") or 0) or {"type": "turn_changes", "files": []}, turn_id=turn_id)
        if not seen or (unknown and len(seen) + len(missed) == len(had)):
            return False                    # nothing new to keep
        block.clear()
        block.update(card)
        return True

    await db.messages.edit_block(session_id, f'"turn_id": "{turn_id}"', mend)
    return card or None


def _group(raw: dict[str, str], known: list[str], session_id: Optional[str] = None,
           made: bool = False) -> tuple[dict[str, list[str]], dict[str, tuple[list[str], _Start]]]:
    """Touched paths (realpath'd, in the pool) by the code tree that was snapshotted
    at the start; paths in a tree that is live NOW but was not then, by toplevel, with the
    start to diff from (no tree: its HEAD). A worktree of this session that was not there at
    the start is among those whether or not a path was noted in it; *made*: look for one
    although every noted path has its tree."""
    by_root: dict[str, list[str]] = {}
    rest: list[str] = []
    for p in raw:
        path = os.path.realpath(p)
        root = next((r for r in known if path == r or path.startswith(r + os.sep)), None)
        if root:
            by_root.setdefault(root, []).append(path)
        else:
            rest.append(path)
    later: dict[str, tuple[list[str], _Start]] = {}
    if not rest and not made:
        return by_root, later
    wt_home = _run_worktree_home()
    # Only a run worktree the turn CREATED may diff from HEAD (its HEAD is the run's
    # base), and a session worktree it created from the commit it was created at. Any
    # other tree missing at the start (a binding added mid-turn) is left off: HEAD
    # would show earlier uncommitted work as this turn's.
    starts: dict[str, _Start] = {}
    for r in code_roots() if rest else ():
        if r not in known and wt_home and r.startswith(wt_home + os.sep):
            starts[r] = _Start(r, "", 0.0, None)
    for r, branch in session_trees(session_id):
        if r not in known and r not in starts:
            commit = _created_commit(r, branch)
            created = _tree_of(r, commit) if commit else None
            if created:
                starts[r] = _Start(r, created, 0.0, commit, _State(commit, ()))
                later[r] = ([], starts[r])
    trees = sorted(starts, key=len, reverse=True)
    for path in rest:
        root = next((r for r in trees if path.startswith(r + os.sep)), None)
        top = _toplevel(root) if root else None
        if top:
            later.setdefault(top, ([], starts[root]._replace(top=top)))[0].append(path)
    return by_root, later


_DIFF = ("diff", "--no-renames", "--no-ext-diff", "--no-textconv")


def _diff_top(top: str, rels: list[str], start: Optional[str]) -> list[dict]:
    tracked = set(_git(top, "ls-files", "-z", "--", *rels).split("\0")) - {""}
    end = _tree(top, add=[r for r in rels if r not in tracked])
    if start is None:
        start = _git(top, "rev-parse", "HEAD^{tree}").strip()
    return diff_rows(top, start, end, rels)


class HeadMoved(Exception):
    """Git moved the worktree while its files were read (a rebase, a commit): what was read
    belongs to no one base, and may be other people's."""


def index_mark(top: str) -> tuple:
    """What tells that git rewrote the files of *top* between two looks: a checkout or a
    rebase writes the incoming files first and moves HEAD last, so HEAD alone shows them as
    this session's. Git holds ``index.lock`` while it writes them (HeadMoved) and puts a new
    index in place when it is done (another mark)."""
    index = os.path.join(top, _git(top, "rev-parse", "--git-path", "index").strip())
    if os.path.lexists(index + ".lock"):
        raise HeadMoved(top)
    st = os.stat(index)
    return st.st_mtime_ns, st.st_ino, st.st_size


def _own_rows(start: _Start, noted: list[str]) -> tuple[list[dict], int]:
    """(rows, new files only counted) of one worktree of this session: everything that
    changed since *start*, moved onto the base the branch sits on now. *noted*: the files
    the turn named, read even where the untracked ones do not fit. Read a second time
    when HEAD moved meanwhile; HeadMoved when it did again."""
    try:
        return _own_rows_once(start, noted)
    except HeadMoved:
        return _own_rows_once(start, noted)


def _own_rows_once(start: _Start, noted: list[str]) -> tuple[list[dict], int]:
    top = start.top
    if not os.path.isdir(top):
        return [], 0                        # landed and removed during the turn
    mark = index_mark(top)
    now = _state(top)
    if now == start.state:
        return [], 0
    base = _start_on_base(top, start.tree, start.head, now.head)
    if base is None:
        return [], 0
    before = start.state.new
    came = {p: size for p, size in now.new.items() if p not in before and not _excluded(p)}
    also = list(before) if _fits(before) else []
    if not _fits(before) or not _fits(came):        # else every noted file is among them
        also += noted
    rows, left = tree_rows(top, base, now.head, mark, came, also)
    return [f for f in rows if not _excluded(f["path"]) and not (
        # ignored since: the end tree leaves it out, and it is still there
        f["status"] == "deleted" and f["path"] in before and os.path.lexists(f["absolutePath"]))], left


def tree_rows(top: str, base: str, head: Optional[str], mark: tuple, new: dict[str, int],
              also: Iterable[str] = ()) -> tuple[list[dict], int]:
    """(rows, new files only counted) of everything that differs between tree *base* and the
    working state of *top*, whose HEAD was *head* and ``index_mark`` *mark* before *base* was
    chosen (HeadMoved when one is not any more). *new*: its untracked files, path -> size: those not read
    (``new_files_to_read``) are rows without a diff, up to a card's; *also*: more paths the
    working state holds."""
    also = list(also)
    read = new_files_to_read(new)
    end = _tree(top, add=dict.fromkeys([*also, *read]))
    if index_mark(top) != mark or _head(top) != head:
        raise HeadMoved(top)
    unread = sorted(new.keys() - {*also, *read})
    repo, git_root = os.path.basename(top), _main_checkout(top)
    rows = {f["path"]: f for f in diff_rows(top, base, end)}
    for p in unread[:MAX_FILES]:        # in *base*: it was tracked, and is not any more
        rows[p] = {**_row(top, repo, git_root, p, "modified" if p in rows else "added", None, None, base, end),
                   "binary": False, "diffable": False}
    return list(rows.values()), max(0, len(unread) - MAX_FILES)


def diff_rows(top: str, start: str, end: str, rels: Optional[list[str]] = None) -> list[dict]:
    """The card's rows for tree *start* → *end* of the checkout *top*: of the files *rels*,
    or of every file that differs."""
    if start == end:
        return []
    only = ("--", *rels) if rels is not None else ()
    numstat = _parse_numstat(_git(top, *_DIFF, "--numstat", "-z", start, end, *only))
    status = _parse_name_status(_git(top, *_DIFF, "--name-status", "-z", start, end, *only))
    repo, git_root = os.path.basename(top), _main_checkout(top)
    # a file of *rels* that is not in numstat was written, but its content ended where it started
    return [_row(top, repo, git_root, rel, status.get(rel, "modified"), *numstat[rel], start, end)
            for rel in (rels if rels is not None else numstat) if rel in numstat]


def _row(top: str, repo: str, git_root: str, rel: str, status: str, added: Optional[int],
         deleted: Optional[int], start: str, end: str) -> dict:
    binary = added is None
    return {
        "path": rel, "absolutePath": os.path.join(top, rel), "repo": repo,
        "status": status, "added": added, "deleted": deleted,
        "binary": binary,
        "diffable": not binary and (added or 0) + (deleted or 0) <= MAX_DIFF_LINES,
        "gitRoot": git_root, "start": start, "end": end,
    }


def _block(files: list[dict], landings: Optional[dict] = None, left: int = 0) -> Optional[dict]:
    """The card: in-place rows in review order (core/review_order: source files,
    largest first, then tests, then supporting files), then this turn's landings
    (core/session_landings). One row budget, MAX_FILES, spans all of them; each
    group says how many it left out (*left*: files known but not read, _own_rows). None
    when there is nothing to show."""
    landings = landings or {}
    landed = [dict(x) for x in landings.get("landed") or []]
    # a file both edited in place and landed this turn is shown once, under the landing
    under = {(f.get("gitRoot"), f.get("path")) for x in landed for f in x.get("files") or []}
    files = [f for f in files if (f.get("gitRoot"), f.get("path")) not in under]
    from core.review_order import ordered
    files = ordered(files)
    unknown = list(landings.get("unknown") or [])
    unverified = int(landings.get("unverified") or 0)
    truncated = bool(landings.get("truncated"))
    if not files and not landed and not unknown and not unverified and not truncated:
        return None
    budget = MAX_FILES
    block: dict = {"type": "turn_changes", "files": files[:budget]}
    if len(files) > budget or (left and files):
        block["omitted"] = max(len(files) - budget, 0) + left
    budget -= len(block["files"])
    for land in landed:
        rows = land.get("files") or []
        land["files"] = rows[:max(budget, 0)]
        if len(rows) > len(land["files"]):
            land["omitted"] = len(rows) - len(land["files"])
        budget -= len(land["files"])
    if landings:
        block.update({"landed": landed, "landed_truncated": truncated,
                      "unverified": unverified, "unknown": unknown})
    return block


# ── on-demand diff (GET /api/chat/turn-diff) ────────────────────────────────

def _run_worktree_home() -> Optional[str]:
    try:
        from core.run_worktree import wt_root
        return os.path.realpath(str(wt_root()))
    except Exception:  # noqa: BLE001
        logger.debug("_run_worktree_home: suppressed exception on a fail-safe path", exc_info=True)
        return None


class DiffUnavailable(Exception):
    """A transient failure (a git timeout, an OS error): worth a retry."""


def allowed_repo(git_root: str) -> bool:
    """Only the object store of a known code tree may be read."""
    want = os.path.realpath(git_root)
    roots = [r for r in code_roots() if not _cooling(r)]
    if want in roots:
        return True
    for r in roots:
        top = _toplevel(r)
        if top and (want == top or want == _main_checkout(top)):
            return True
    return False


def _is_file_in(root: str, tree: str, path: str) -> bool:
    out = _git(root, "ls-tree", "-z", tree, "--", path)
    return any(e.split("\t", 1)[-1] == path and " blob " in e.split("\t", 1)[0]
               for e in out.split("\0") if "\t" in e)


def _valid_diff_args(start: str, end: str, path: str) -> bool:
    """Two full tree ids and a safe repo-relative file path."""
    if not (_SHA_RE.fullmatch(start or "") and _SHA_RE.fullmatch(end or "")):
        return False
    parts = Path(path or "").parts
    return not (not path or os.path.isabs(path) or "\0" in path or path.endswith(("/", "\\"))
                or not parts or any(p in (".", "..") for p in parts))


def diff_trees(root: str, start: str, end: str, path: str) -> Optional[str]:
    """One file's unified diff between two trees of *root*, a repo the CALLER has
    authorized (``diff_text`` for the chat card, core/session_changes for the Canvas);
    None if not available (a malformed id, an unsafe path, a path that is not a file
    in either tree, a pruned tree, a diff larger than MAX_DIFF_CHARS). Raises
    DiffUnavailable on a transient failure."""
    if not _valid_diff_args(start, end, path):
        return None
    try:
        # A file in one of the trees only — a directory path would diff a whole
        # subtree, other sessions' edits included.
        if not (_is_file_in(root, start, path) or _is_file_in(root, end, path)):
            return None
        text = _git(root, *_DIFF, "--no-color", "-U3", start, end, "--", path)
    except RuntimeError as exc:          # git refused: a pruned tree, a bad object
        logger.debug("turn_changes: diff for %s unavailable: %s", path, exc)
        return None
    except (OSError, subprocess.SubprocessError) as exc:
        raise DiffUnavailable(str(exc)) from exc
    return text if len(text) <= MAX_DIFF_CHARS else None


def diff_text(git_root: str, start: str, end: str, path: str) -> Optional[str]:
    """One file's unified diff between two change trees for the chat card; None if
    not available (an unknown repo — only a known code tree's object store is read —
    or any case ``diff_trees`` refuses). Raises DiffUnavailable on a transient
    failure."""
    if not _valid_diff_args(start, end, path):
        return None
    if not allowed_repo(git_root):
        return None
    return diff_trees(os.path.realpath(git_root), start, end, path)
