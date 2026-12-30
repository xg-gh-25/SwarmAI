"""A Hive run's commits back on this machine (design
docs/design/2026-10-28-project-agent-flow.md §7 ⑨, host side).

``prepare(dispatch_id, url)``: take the bundle of one declared repository and check it
here, trusting nothing the Hive reported beyond "there is a bundle with this sha256":

- the repository is one this dispatch declared (its URL, exactly), its local checkout
  is the Brain's binding for that URL, and the bundle's key is recomputed from the
  directory this host sent (core/hive_bundle.key);
- the bundle's bytes have the sha256 the run's outcome named, within the size limit;
- ``git bundle verify`` passes, it has exactly one ref, and every prerequisite is an
  ancestor of this repository's main branch or, after one bounded fetch, of its upstream:
  a task brings its commits onto its upstream's newest commit before it returns them
  (core/task_upstream), and one sent from a lagging checkout starts there. The commits
  between main and the tip that the upstream has are the upstream's, never the run's
  change: the review counts from where the tip leaves the upstream (``_catch_up``). A main
  that is only behind its upstream is fast-forwarded there when the commits land, and not
  before; one with commits of its own the upstream lacks (landings not pushed yet) or
  uncommitted changes in the way is not moved, and the run's change alone is replayed onto
  it. A prerequisite neither has is refused, or
  it has its equivalent there, as when main's history was rewritten since the
  dispatch: the prerequisite is still on this machine and exactly one commit of main
  makes the same change (``git patch-id --stable``, among the newest
  ``EQUIVALENT_WINDOW`` commits since their merge-base; author and subject decide
  between several);
- its one ref's commit is the head the run's result names for the repository (the
  take-back is then of that result: ``of_result``);
- it is fetched with fsck, without tags or submodules, into
  ``refs/hive/<dispatch>/<key>`` only: no branch or tag here can move;
- the base is this machine's own ``merge-base`` of that tip and the main branch. A
  correction round on Elastic Workers starts at the previous round's tip, but counts
  and bundles its commits from where the run started (the work order's ``base``,
  core/task_repos), so its bundle builds on a commit main has and what is reviewed and
  landed holds every round's commits not landed yet. When a
  prerequisite was mapped to its equivalent, the bundle is fetched into
  ``refs/hive/<dispatch>/<key>-hive`` only and the Hive's commits are replayed onto that
  equivalent from git objects only (no worktree, no hook: ``_replay``); the replayed
  commits are what is reviewed and landed, and only then does ``refs/hive/<dispatch>/<key>``
  name them, so a next round that starts from that ref never ships the history main
  rewrote (the ``-hive`` ref is never shipped). The review says ``base_mapped``: the old
  base, its equivalent and the paths where the two bases' trees differ (what the Hive
  built against that main no longer has). A replay that conflicts (or holds a merge, or
  too many commits: ``ReplayRefused``) keeps the Hive's own commits at the ``-hive`` ref;
- the run's own start (the dispatch's ``sha``, as this host recorded it), still on this
  machine, that main rewrote with a change of content (no equivalent, and main is not
  merely behind its upstream: that is still refused, bring main up to date) is taken back
  all the same: the Hive's commits go into ``refs/hive/<dispatch>/<key>-hive`` as they are
  (nothing is lost; the run's own ref, which a next round on Elastic Workers is sent from,
  never names the history main rewrote), reviewed from that start. That state, and the one a
  refused replay leaves, is ``taken_back``, not ``prepared``, with ``base_rewritten``
  (``reason`` ``no_equivalent`` or ``replay_refused``, the old base, why) and ``next`` (what
  the agent can do: take the change over by hand and record it, discard, or rerun on a
  Hive that keeps its session; ``import_newest`` refuses to start a round from it):
  ``land`` refuses it (the commits do not build on main), while
  core/swarm_out_settle ``set_landed_by_hand`` checks a hand landing against it and a
  discard loses nothing (core/swarm_out_actor ``commits_here``). Still refused before
  anything is fetched: a prerequisite not on this machine at all, one with several
  equivalents, and one with none that is not the run's start; after the fetch (the
  commits at the ``-hive`` ref): the run's start rewritten with no equivalent together
  with another prerequisite main rewrote.

``kept_here(dispatch_id, dir)``: whether a take-back that ``prepare`` refused after it
fetched the tip (a replay conflict, a merge) still left the commits on this host: the
bundle kept in the run's state dir is
the one the result names, verifies in the checkout, and its tip is at the run's ref or its
``-hive`` ref (core/swarm_out_actor.commits_here: a discard then loses nothing).

What the person reviews: the files with their line counts in review order
(``core.review_order``: source, then tests, then supporting files), the commits (their messages
are the Hive's text, shown as data and never put into an agent's context), and the
protected files, marked so the reviewer reads them with care. Protected are, in every
repository, the person-only paths (``PERSON_ONLY``: what changes how git behaves here,
``GIT_PROTECTED``, and what runs on push or configures a coding agent, CI pipelines,
agent settings, MCP servers, SwarmAI's own ``.swarmai/`` and AGENTS.md / CLAUDE.md at
any depth, ``CI_AGENT_PROTECTED``), plus the repository's own globs
(``.swarmai/pipeline.toml`` ``[hive_return] protected``, read from this machine's main
branch). Those globs only widen what is marked: no setting removes a person-only path
(a default one file in the repository could switch off would protect nothing where that
file says so). The repository's globs land with the rest; the landed commit names every
protected file.

``take_kept_bundle(dispatch_id, row, declared, round)``: the newest bundle of a declared
repository the run's records keep here, across its rounds (an Elastic Workers round's
record is moved under ``rounds/<n>/`` when the next one starts), fetched into
``refs/hive/<dispatch>/<key>`` with the same checks ``prepare`` makes (the bytes against
the record's sha256 and size, verify, one ref, prerequisites in the main branch or with
their one equivalent there, fsck; a mapped one is replayed as ``prepare`` replays it),
whether or not a turn record names it: a round whose result never came, or that nobody
took back, left it here all the same (with ``rewritten_ok``, for a hand landing: a run's
start rewritten with no equivalent, the bundle's commits as they are at the ``-hive``
ref). ``import_newest`` is that for a re-run on Elastic
Workers (core/carriers/agentcore ``_returned_starts``), so the next round starts from it,
unless a take-back state already holds its commit (that state's ref is the start then);
core/swarm_out_settle ``set_landed_by_hand`` checks a hand landing against it when the
run's current result brought no commits back. Nothing is shown or landed from it: the
person reviews what the next round returns.

``land(dispatch_id, key, tip, allow_git_exec)``: only for the tip prepared and shown, and
only while it is of the commits the run's result names now (``of_result``: a later turn
that returned more makes an earlier turn's take-back stale);
merges the reviewed change (``base..tip``; for a later turn of the same run, what came
after the tip that landed) onto the run's branch from objects only (no working tree, no
hook, no filter), as one commit with a message this host writes (the Hive's commits stay at the ``refs/hive/`` ref),
and fast-forwards the branch to it. When the branch moved past the reviewed base the answer
says which files both sides changed (``since``: none in common, no test is due). When the
change does not apply there, ``ReturnConflict`` names the files and what core/return_ways
needs to write the correction that sends it back to its worker; by hand is the last way (a tip already on the branch, every commit of it there
because the Hive delivered its change itself and the checkout pulled it, is recorded as landed
with no commit: ``already_on`` names the branch and the commits from the base to the tip, none
when base == tip, and where a revert undoes back to; the same tree reached by other commits, the tip not on the branch, is still
refused: "the commits change nothing on the branch now"); the message ends with the repository's own landing
trailer and ``Hive-Dispatch: <dispatch id>`` (in a repository whose Brain says
``attribution: none``: the title, summary and Files only, no Hive wording and no
``Hive-Dispatch``; the reflog stamp ``swarm-land hive/<id>`` still names the dispatch). Paths under an ignored or linked directory of the
checkout are refused at prepare (git would write a file into a virtualenv), and the
person-only paths (``PERSON_ONLY``) are protected in every repository. The dispatching
session lands those too (whoever dispatched a run decides whether it lands), but only
naming each one it lands as reviewed (``reviewed``: exactly the person-only files of
``base..tip``, read from git, ``reviewed_refusal``); the landed commit's message, the
return state and the run's land entry list them. Not good enough is not recorded here: the
dispatcher re-runs the task with a correction or discards it. Qualifying the change (build,
tests, deploy) is the repository's own process, after this; pushing stays the person's.

``verify_hand_landing(states, commits, dropped, reviewed)``: when ``land`` refused (a
conflict, a change larger than the review shows), the dispatching agent lands the change
itself and names the commits; git here checks they are on the prepared branch, after the
base, and carry the run's change to the returned files (core/swarm_out_settle.set_landed_by_hand
records it). A run that returned person-only paths it records only when ``reviewed`` names
exactly those (every one the run returned, dropped or not), as the agent's ``land`` does.

``outputs_tip(repo, start, patches, local_ref)``: a run that delivered its change as patch
files in its Outputs (no commits came back) has no tip to check a hand landing against;
this builds one: the patch files applied in order to the run's start in a temporary index
(``git apply --cached``: no working tree, no hook, no filter), committed with the start as
its parent and kept at *local_ref*. ``verify_hand_landing`` then reads it like a prepared
state's tip (core/swarm_out_settle.set_landed_by_hand with ``patches``).
"""
from __future__ import annotations

import fnmatch
from collections import Counter
import hashlib
import json
import logging
import os
import re
import secrets
import subprocess
import time
from pathlib import Path
from typing import Any, Optional

from core import process_group

logger = logging.getLogger(__name__)

GIT_TIMEOUT_S = 120
MAX_FILES_SHOWN = 300
MAX_COMMITS_SHOWN = 50
_SHA_RE = re.compile(r"[0-9a-f]{40,64}")


class ReturnError(ValueError):
    """The commits cannot be taken back or landed (the message says why)."""


class ReturnConflict(ReturnError):
    """The run's change does not apply onto the branch as it is now: nothing landed.
    *files* conflict; *head* is the branch's commit it met; *lacks*: how many upstream
    commits the run sits on that the branch does not have (it is the branch that is behind);
    *unpushed*: the branch's commits that touch those files and only this machine has. What
    to do next is core/return_ways ``after_conflict``'s."""

    def __init__(self, message: str, state: dict, head: str, files: list[str], lacks: int,
                 unpushed: list[str]):
        super().__init__(message)
        self.state, self.head, self.files, self.lacks, self.unpushed = state, head, files, lacks, unpushed


class ReplayRefused(ReturnError):
    """The Hive's commits, at the ``-hive`` ref, do not replay onto the equivalent of
    their rewritten base (a conflict, a merge, too many commits): ``prepare`` keeps them as
    taken back, for a takeover by hand (``_replay``)."""


def _state_dir(dispatch_id: str) -> Path:
    from core import swarm_out, swarm_out_results
    if not swarm_out_results.DISPATCH_ID_RE.fullmatch(dispatch_id or ""):
        raise ReturnError("not a dispatch id")
    return swarm_out._state_dir() / "returns" / dispatch_id


def _key(key: str) -> str:
    from core import hive_bundle
    if not hive_bundle.KEY_RE.fullmatch(key or ""):
        raise ReturnError("not a bundle key")
    return key


def _git(cwd: Path, *args: str, check: bool = False,
         env: Optional[dict] = None) -> subprocess.CompletedProcess:
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "LC_ALL": "C", **(env or {})}
    try:
        p = process_group.run(["git", "-c", "core.fsmonitor=false", "-c", "core.hooksPath=/dev/null", *args],
                           cwd=str(cwd), env=env, capture_output=True, timeout=GIT_TIMEOUT_S, check=False)
    except (OSError, subprocess.SubprocessError) as exc:
        raise ReturnError(f"git could not run ({type(exc).__name__})") from None
    if check and p.returncode != 0:
        logger.warning("hive_return: git %s failed: %s", args[0], p.stderr.decode("utf-8", "replace").strip()[:300])
        raise ReturnError(f"git {args[0]} failed")
    return p


def _out(cwd: Path, *args: str) -> str:
    return _git(cwd, *args, check=True).stdout.decode("utf-8", "replace").strip()


# ── which repository, which checkout ─────────────────────────────────────────

def _row(dispatch_id: str) -> dict[str, Any]:
    from core import swarm_out
    try:
        row = swarm_out._log_row_of(dispatch_id)
    except swarm_out.SwarmOutError as e:
        raise ReturnError(str(e)) from None
    agent = row.get("project_agent")
    # a bundle is the one delivery there is; only a run from the retired branch-pr
    # delivery says otherwise (a row from before 2026-11-01 records "bundle")
    if not isinstance(agent, dict) or agent.get("delivery", "bundle") != "bundle":
        raise ReturnError("this run did not go out under a Project Agent that delivers a bundle")
    from core import hive_bundle
    if not hive_bundle.SESSION_RE.fullmatch(str(row.get("session_id") or "")):
        raise ReturnError("the Hive never named this run's session (or named it oddly)")
    return row


def returns_commits(row: dict) -> bool:
    """Whether the run *row* brings commits back to this machine: it was dispatched to
    return commits (its Project Agent record's ``returns``), or before ``returns`` existed.
    A run that returns an answer or a document writes only in a repository it delivers from
    where it worked (core/task_spec ``delivers_in_place``): those commits went out from the
    Hive and are never taken back here, so nothing of them is fetched, kept or landed."""
    agent = row.get("project_agent") if isinstance(row.get("project_agent"), dict) else {}
    return agent.get("returns") in (None, "commits")


#: why a run's commits are not taken back (``returns_commits``)
NOT_RETURNED = ("this run returns an answer or a document: the commits it made were delivered from "
                "where it worked and are never taken back or landed here")


def _declared(row: dict, url: str) -> dict[str, Any]:
    for r in row.get("repos") or []:
        if isinstance(r, dict) and r.get("url") == url:
            return r
    raise ReturnError("this run did not declare that repository")


def _checkout(brain: str, url: str) -> Path:
    """The local checkout the Brain binds for *url*."""
    from core import task_repos
    from core.project_agent import _bindings, repo_roots
    from core.project_agent_session import PinError, brain_dir
    from core.project_registry import get_swarmws
    try:
        d = brain_dir(get_swarmws(), brain)
    except PinError as e:
        raise ReturnError(str(e)) from None
    roots = repo_roots(d)
    for name, b in _bindings(d).items():
        if task_repos._same_repo(task_repos._origin_key(b.clone), url) and name in roots:
            return roots[name]
    raise ReturnError(f"{brain} has no local checkout of this repository")


def _target_branch(repo: Path, declared_ref: Optional[str]) -> str:
    """The branch the commits land on: the one the checkout has checked out, which must
    be the run's declared ref when it declared one. The checkout must be a main
    checkout (session_worktree lands there)."""
    if _out(repo, "rev-parse", "--git-dir") != _out(repo, "rev-parse", "--git-common-dir"):
        raise ReturnError(f"{repo} is a linked worktree; the Brain's binding must point at the main checkout")
    p = _git(repo, "symbolic-ref", "--quiet", "HEAD")
    if p.returncode != 0:
        raise ReturnError(f"{repo} is on a detached HEAD; check out its branch first")
    branch = p.stdout.decode().strip()
    if declared_ref and branch != f"refs/heads/{declared_ref}":
        raise ReturnError(f"the run worked on {declared_ref}, but {repo} has "
                          f"{branch.replace('refs/heads/', '')} checked out; check out {declared_ref} first")
    return branch


def _protected(repo: Path, branch: str) -> list[str]:
    """The repository's ``[hive_return] protected`` globs, from this machine's branch."""
    from core.repo_pipeline_config import ConfigError, hive_return_protected
    try:
        return hive_return_protected(str(repo), branch)
    except ConfigError as e:
        raise ReturnError(f"{e}; fix it before taking commits back") from None


def _is_protected(path: str, globs: list[str]) -> bool:
    """Case-insensitive: on a case-insensitive disk ``.CLAUDE/x`` is written into
    ``.claude/`` (more paths protected, never fewer)."""
    import unicodedata
    p = unicodedata.normalize("NFC", path).casefold()
    for g in (unicodedata.normalize("NFC", x).casefold() for x in globs):
        if fnmatch.fnmatchcase(p, g) or (g.endswith("/**") and (p + "/").startswith(g[:-2])):
            return True
    return False


# ── prepare ──────────────────────────────────────────────────────────────────

def _bundle_fact(dispatch_id: str, declared: dict) -> dict[str, Any]:
    from core import hive_bundle, swarm_out_results
    rec = swarm_out_results.load(dispatch_id) or {}
    res = rec.get("result") if isinstance(rec.get("result"), dict) else {}
    for f in ((res.get("work") or {}).get("repos") or []):
        if isinstance(f, dict) and f.get("dir") == declared.get("dir"):
            b = f.get("bundle")
            if not isinstance(b, dict):
                break
            if b.get("error"):
                raise ReturnError(f"the Hive could not bundle the commits: {b['error']}")
            if b.get("key") != hive_bundle.key(str(declared.get("dir"))):
                raise ReturnError("the bundle does not belong to the declared repository")
            return b
    raise ReturnError("the run's result names no bundle for this repository (refresh the result first)")


def _from_record(dispatch_id: str, b: dict, dest: Path) -> bool:
    """Copy the bundle from the run's record kept here (core/hive_records), checking its
    bytes against the fact again; False when the record does not hold it."""
    from core import hive_records
    if not isinstance(b.get("seq"), int):
        return False
    src = hive_records.bundle_path(dispatch_id, b["seq"], b["key"])
    if src is None:
        return False
    return _copy_checked(src, b, dest)


def _copy_checked(src: Path, b: dict, dest: Path) -> bool:
    """Copy *src* to *dest* when its bytes are exactly ``b["size"]`` long and hash to
    ``b["sha256"]`` (read once, never past the size); False, with *dest* untouched,
    otherwise."""
    tmp = dest.with_name(f".{dest.name}.{secrets.token_hex(4)}.tmp")
    h = hashlib.sha256()
    n = 0
    try:
        with open(src, "rb") as f, open(tmp, "wb") as out:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                n += len(chunk)
                if n > b["size"]:
                    break
                h.update(chunk)
                out.write(chunk)
        if n != b["size"] or h.hexdigest() != b["sha256"]:
            return False
        os.replace(tmp, dest)
        return True
    finally:
        tmp.unlink(missing_ok=True)


async def _download(row: dict, b: dict, dest: Path) -> None:
    from core import hive_bundle
    dest.parent.mkdir(parents=True, exist_ok=True)
    import asyncio
    if await asyncio.to_thread(_from_record, row["dispatch_id"], b, dest):
        return
    if isinstance(b.get("seq"), int):
        raise ReturnError("the run's record here does not hold this bundle yet; refresh the result, "
                          "then take the commits back")
    # the run's current round, reached through its carrier (a row written before rounds:
    # the one its Hive and session name)
    from core.carriers import registry
    handle = registry.handle_of(row)
    car = registry.carrier(handle.carrier)
    if getattr(car, "run_scoped", False):
        # a round that is a machine of its own (Elastic Workers) hands its bundles over
        # in its record only: its session is never asked (it may have ended)
        raise ReturnError("the run's record here does not hold this bundle yet; refresh the result, "
                          "then take the commits back")
    inst = await car.connect(handle)
    tmp = dest.with_name(f".{dest.name}.{secrets.token_hex(4)}.tmp")
    h = hashlib.sha256()
    n = 0
    stale = ("the Hive's bundle is not the one in the result shown (a later turn may have made a new one); "
             "refresh the result, then take the commits back")
    import httpx
    from core import hive_records

    def check(chunk: bytes) -> None:
        nonlocal n
        n += len(chunk)
        if n > hive_bundle.MAX_BUNDLE_BYTES or n > b["size"]:
            raise ReturnError(stale)
        h.update(chunk)
    try:
        async with registry.client_for(inst, 300) as client:
            async with client.stream("GET", f"/api/hive/bundles/{row['session_id']}/{b['key']}") as r:
                if r.status_code != 200:
                    raise ReturnError(f"the Hive did not send the bundle (HTTP {r.status_code})")
                await hive_records.write_stream(r.aiter_bytes(), tmp, check)
        if n != b["size"] or h.hexdigest() != b["sha256"]:
            raise ReturnError(stale)
        await asyncio.to_thread(os.replace, tmp, dest)
    except httpx.HTTPError as e:
        raise ReturnError(f"the Hive did not answer ({type(e).__name__}); nothing was taken back") from None
    finally:
        # a cancel too: the removal runs to its end in its thread
        await asyncio.shield(asyncio.to_thread(tmp.unlink, missing_ok=True))


def _bundle_header(path: Path) -> tuple[list[str], list[tuple[str, str]]]:
    """(prerequisite shas, [(sha, ref)]) from the bundle's header."""
    prereq: list[str] = []
    refs: list[tuple[str, str]] = []
    with open(path, "rb") as f:
        first = f.readline().decode("utf-8", "replace").strip()
        if first not in ("# v2 git bundle", "# v3 git bundle"):
            raise ReturnError("not a git bundle")
        for _ in range(10000):
            line = f.readline().decode("utf-8", "replace").rstrip("\n")
            if not line:
                break
            if line.startswith("@"):
                continue
            if line.startswith("-"):
                sha = line[1:].split(" ", 1)[0]
                if not _SHA_RE.fullmatch(sha):
                    raise ReturnError("the bundle's header is malformed")
                prereq.append(sha)
            else:
                sha, _, ref = line.partition(" ")
                if not _SHA_RE.fullmatch(sha) or not ref:
                    raise ReturnError("the bundle's header is malformed")
                refs.append((sha, ref))
    return prereq, refs


#: how many of the branch's newest commits since its merge-base with a missing
#: prerequisite are looked through for the prerequisite's equivalent; one older than
#: that is not found (the bundle is refused as having none)
EQUIVALENT_WINDOW = 2000

#: one commit's own change as ``git patch-id`` reads it; the same command for the
#: prerequisite and for the branch's commits, so their ids compare whatever the diff
#: settings here are (merges have no patch: they match nothing)
_PATCH_LOG = ("log", "-p", "--diff-merges=off", "--no-renames", "--binary", "--no-ext-diff",
              "--no-textconv", "--no-color", "--format=commit %H")


def _patch_ids(repo: Path, *revs: str) -> dict[str, str]:
    """{commit: stable patch id} of the commits ``git log *revs`` lists (newest first);
    a merge, or a commit that changes nothing, has none. The log streams into
    ``git patch-id`` (no patch text is held here)."""
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "LC_ALL": "C"}
    try:
        with subprocess.Popen(["git", *_SAFE, *_PATCH_LOG, *revs, "--"], cwd=str(repo), env=env,  # lifetime: a short local git command; starts no long-lived children
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as log:
            try:
                p = subprocess.run(["git", "patch-id", "--stable"], cwd=str(repo), env=env, stdin=log.stdout,  # lifetime: a short local git command; starts no long-lived children
                                   capture_output=True, timeout=GIT_TIMEOUT_S, check=False)
            finally:
                log.stdout.close()
            rc = log.wait(timeout=GIT_TIMEOUT_S)
    except (OSError, subprocess.SubprocessError) as exc:
        raise ReturnError(f"git could not run ({type(exc).__name__})") from None
    if rc != 0 or p.returncode != 0:
        raise ReturnError("git patch-id failed")
    out: dict[str, str] = {}
    for line in p.stdout.decode("utf-8", "replace").splitlines():
        parts = line.split()
        if len(parts) == 2 and _SHA_RE.fullmatch(parts[1]):
            out[parts[1]] = parts[0]
    return out


def _equivalents(repo: Path, sha: str, branch: str) -> list[str]:
    """The commits of *branch* that make the same change as *sha* (a commit this machine
    has that *branch* does not contain): the same stable patch id, among the newest
    ``EQUIVALENT_WINDOW`` commits since their merge-base (of the whole branch when they
    have none: a rewrite from the root commit on). Several are narrowed to the ones
    with the same author name, email and subject (when none has them, all stay); [] when
    there is none (or *sha* is a merge, or changes nothing)."""
    own = _patch_ids(repo, "--max-count=1", sha).get(sha)
    if own is None:
        return []
    mb = _git(repo, "merge-base", sha, branch)
    since = mb.stdout.decode().strip()
    # no merge-base: the rewrite reached the root commit; the newest commits of the branch
    window = f"{since}..{branch}" if mb.returncode == 0 and _SHA_RE.fullmatch(since) else branch
    hits = [c for c, pid in _patch_ids(repo, "--no-merges", f"--max-count={EQUIVALENT_WINDOW}",
                                       window).items() if pid == own]
    if len(hits) > 1:
        def ident(c: str) -> str:
            return _out(repo, "show", "-s", "--no-show-signature", "--format=%an%x00%ae%x00%s", c)
        mine = ident(sha)
        same = [c for c in hits if ident(c) == mine]
        if same:
            return same
    return hits


def _verify_and_fetch(repo: Path, branch: str, bundle: Path, local_ref: str,
                      also: tuple[str, ...] = (), start: Any = None) -> tuple[str, str, dict[str, str], list[str]]:
    """(tip, base, mapped, stranded) after every check; the tip is at *local_ref* only
    (when a prerequisite was mapped: at ``<local_ref>-hive`` only, *local_ref* is not
    moved). Every prerequisite must be in *branch* itself (not only in its upstream): the
    commits are reviewed and landed against that branch. *also*: a Swarm Run child's
    commits may build on its lead run's snapshot refs instead (they are material for that
    run, never landed: design 2026-10-31-swarm-run §5.4). A prerequisite in neither, but
    on this machine, with exactly one equivalent on *branch* (``_equivalents``: the
    branch's history was rewritten since the dispatch) is accepted: *mapped* is
    {prerequisite: equivalent}, and the caller replays the commits onto it
    (``_take_replayed``) before anything is reviewed; *base* is then that equivalent (the
    caller takes the merge-base of the replayed tip). A prerequisite on this machine with
    no equivalent on *branch* that is the dispatch's own start (*start*: the row's
    ``sha``, which this host recorded when it sent the task, never the Hive's word), where
    *branch* is not merely behind its upstream (``_behind_upstream``: that is refused,
    bring the branch up to date), is the base the run started from, rewritten here with a
    change of content: *stranded* is ``[start]``, nothing is mapped or replayed, the
    Hive's commits are fetched into ``<local_ref>-hive`` as they are (nothing is lost;
    *local_ref*, where a next round is sent from, is not moved) and *base* is *start*.
    Such commits do not build on *branch*: the caller records them as taken back, not
    prepared (``prepare``), and they are only landed by hand or discarded. Refused as
    before: a prerequisite not on this machine at all, one with several equivalents, and
    one with none that is not the dispatch's start (a commit only some other ref here has,
    such as another Swarm Run's snapshot; *start* None: none is). Refused after the fetch
    (the commits at the ``-hive`` ref, for a takeover by hand or a discard): the start
    rewritten with no equivalent together with another prerequisite *branch* rewrote
    (the review from the start would hold that history too)."""
    prereq, refs = _bundle_header(bundle)
    if len(refs) != 1:
        raise ReturnError(f"the bundle has {len(refs)} refs; one is expected")
    if not prereq:
        raise ReturnError("the bundle carries a whole history, not commits on top of this repository")
    short = branch.replace("refs/heads/", "")
    mapped: dict[str, str] = {}
    stranded: list[str] = []
    for sha in prereq:
        if _git(repo, "merge-base", "--is-ancestor", sha, branch).returncode == 0 or any(
                _git(repo, "merge-base", "--is-ancestor", sha, ref).returncode == 0 for ref in also):
            continue
        behind = f"(bring {short} up to date with its upstream, then take the commits back again)"
        if _git(repo, "cat-file", "-e", f"{sha}^{{commit}}").returncode != 0:
            raise ReturnError(f"the bundle builds on {sha[:12]}, which is not in this machine's {short} "
                              f"and not on this machine at all, so no rewritten copy of it on {short} can "
                              f"be looked for either {behind}")
        eq = _equivalents(repo, sha, branch)
        if not eq and (sha != start or _behind_upstream(repo, sha, branch)):
            raise ReturnError(f"the bundle builds on {sha[:12]}, which is not in this machine's {short} {behind}")
        if not eq:
            stranded.append(sha)       # the run's start, rewritten here with a change of content
            continue
        if len(eq) > 1:
            raise ReturnError(f"the bundle builds on {sha[:12]}, which is not in this machine's {short}; "
                              f"{len(eq)} commits of {short} make the same change ("
                              + ", ".join(c[:12] for c in eq[:5]) + ("…" if len(eq) > 5 else "")
                              + "), so which one it became is not clear: take the change over by hand")
        mapped[sha] = eq[0]
    if _git(repo, "bundle", "verify", "-q", str(bundle)).returncode != 0:
        raise ReturnError("git bundle verify failed")
    tip, ref = refs[0]
    into = _hive_ref(local_ref) if (mapped or stranded) else local_ref
    _out(repo, "-c", "fetch.fsckObjects=true", "-c", "transfer.fsckObjects=true", "fetch", "-q",
         "--no-tags", "--no-recurse-submodules", "--no-write-fetch-head", str(bundle),
         f"+{ref}:{into}")
    if _out(repo, "rev-parse", "--verify", f"{into}^{{commit}}") != tip:
        raise ReturnError("the fetched tip is not the bundle's")
    if stranded and mapped:
        raise ReturnError(f"the bundle builds on {stranded[0][:12]}, the run's start, which this machine's {short} "
                          f"rewrote with no commit making the same change, and on {len(mapped)} more commit(s) "
                          f"{short} rewrote, so the run's change cannot be told apart from that history: take "
                          f"the change over by hand from {into}, or discard the run")
    if stranded:
        return tip, stranded[0], {}, stranded
    if mapped:
        # the replay decides the base (a rewrite from the root shares no history with it)
        return tip, next(iter(mapped.values())), mapped, []
    base = _out(repo, "merge-base", tip, branch)
    if not _SHA_RE.fullmatch(base):
        raise ReturnError("the commits share no history with the main branch")
    return tip, base, mapped, []


def _behind_upstream(repo: Path, sha: str, branch: str) -> bool:
    """*sha* is in *branch*'s upstream (its configured one, else ``origin``'s branch of
    the same name) and *branch* is an ancestor of that upstream: the branch only lags
    behind it, so it is brought up to date, not taken over by hand. False when it has no
    upstream here, or has commits the upstream lacks (rewritten here)."""
    short = branch.replace("refs/heads/", "")
    p = _git(repo, "rev-parse", "--symbolic-full-name", "--verify", "--quiet", f"{short}@{{upstream}}")
    up = p.stdout.decode("utf-8", "replace").strip() if p.returncode == 0 else ""
    if not up.startswith("refs/"):
        up = f"refs/remotes/origin/{short}"
        if _git(repo, "rev-parse", "--verify", "--quiet", f"{up}^{{commit}}").returncode != 0:
            return False
    return (_git(repo, "merge-base", "--is-ancestor", sha, up).returncode == 0
            and _git(repo, "merge-base", "--is-ancestor", branch, up).returncode == 0)


def _catch_up(repo: Path, branch: str, prereq: list[str], also: tuple[str, ...] = (),
              tip: Optional[str] = None, start: Any = None) -> Optional[dict[str, Any]]:
    """Whether the commits build on commits only the upstream has: ``{"from": the branch's
    tip, "to": the upstream's tip}`` when the branch is only behind its upstream (``land``
    fast-forwards it there), the same with ``"apart": True`` when the branch has commits of
    its own the upstream lacks (it is not moved, and the run's change alone is replayed onto
    it), else None (the checks that follow say what is missing). Two ways to tell:

    - *tip* None, before the bundle is fetched: a prerequisite not in the branch (nor in
      *also*) is in the upstream. With a branch apart, not one the branch itself once had
      (the run's start *start*, the row's ``sha``, or older, and the branch's reflog says so:
      ``_once_on``): that one the branch rewrote, and ``_equivalents`` finds what it became;
    - *tip* given, after the fetch, every prerequisite in the branch: the merge-base of the
      tip and the upstream's tip is not in the branch, so the upstream holds commits that
      come after the branch on the way to the tip (a Hive whose facts count from the run's
      start all the same). Those commits are the upstream's, not the run's change, and the
      review counts from that merge-base.

    Moves no branch and no file, whatever state the checkout is in: one bounded fetch of the
    upstream (its remote-tracking ref only, core/upstream_start ``fetch``) when the upstream
    here does not hold what is looked for yet: a prerequisite, or with *tip* any commit
    between the branch and the tip, which is so for most take-backs (a run's own commits are
    on no upstream), so with *tip* a take-back into a checkout that has an upstream fetches
    it once."""
    from core import upstream_start

    def on_branch(sha: str) -> bool:
        return _git(repo, "merge-base", "--is-ancestor", sha, branch).returncode == 0

    if tip is None:
        pending = [sha for sha in prereq
                   if not on_branch(sha)
                   and not any(_git(repo, "merge-base", "--is-ancestor", sha, ref).returncode == 0
                               for ref in also)]
        if not pending:
            return None

        def holds(ref: str) -> bool:           # the upstream here has every pending prerequisite
            return all(_git(repo, "cat-file", "-e", f"{sha}^{{commit}}").returncode == 0
                       and upstream_start.behind_only(repo, sha, ref) for sha in pending)
    else:
        if on_branch(tip):                     # nothing after the branch: nothing to tell apart
            return None

        def holds(ref: str) -> bool:           # the upstream here has a commit the branch lacks
            p = _git(repo, "merge-base", tip, ref)
            mb = p.stdout.decode().strip() if p.returncode == 0 else ""
            return bool(_SHA_RE.fullmatch(mb)) and not on_branch(mb)
    up = upstream_start.upstream(repo, branch)
    if up is None:
        return None
    if not holds(up["ref"]):
        upstream_start.fetch(repo, up)
        if not holds(up["ref"]):
            return None
    out: dict[str, Any] = {"from": _out(repo, "rev-parse", "--verify", f"{branch}^{{commit}}"),
                           "to": _out(repo, "rev-parse", "--verify", f"{up['ref']}^{{commit}}")}
    if _git(repo, "merge-base", "--is-ancestor", out["from"], out["to"]).returncode != 0:
        if tip is None and (not isinstance(start, str) or not _SHA_RE.fullmatch(start) or any(
                _git(repo, "merge-base", "--is-ancestor", sha, start).returncode == 0
                and _once_on(repo, branch, sha) for sha in pending)):
            return None                        # what the branch rewrote, not what only the upstream has
        out["apart"] = True
    return out


#: how many of the branch's newest reflog entries ``_once_on`` looks at
_REFLOG_WINDOW = 1000


def _once_on(repo: Path, branch: str, sha: str) -> bool:
    """Whether *branch* had *sha* at some time, by its reflog here (True when it keeps none:
    not known, so nothing is assumed)."""
    p = _git(repo, "rev-list", "-g", f"--max-count={_REFLOG_WINDOW}", branch)
    was = dict.fromkeys(p.stdout.decode("utf-8", "replace").split()) if p.returncode == 0 else {}
    if not was:
        return True
    left = _git(repo, "rev-list", "--max-count=1", sha, *(f"^{c}" for c in was))
    return left.returncode != 0 or not left.stdout.strip()


def _hive_ref(local_ref: str) -> str:
    """Where the Hive's own commits are kept when they were replayed (never shipped)."""
    return f"{local_ref}-hive"


#: the most paths where the two bases differ that the review lists (the count is whole)
MAX_DIFFERS_SHOWN = 50

#: the most commits replayed onto a rewritten base (each is a few git calls; more is
#: taken over by hand)
MAX_REPLAY_COMMITS = 200


def _take_replayed(repo: Path, branch: str, local_ref: str, hive_tip: str,
                   mapped: dict[str, str]) -> tuple[str, dict[str, str], dict[str, Any]]:
    """Replay the Hive's commits (at ``<local_ref>-hive``) onto the equivalent of their
    base (``_replay``) and point *local_ref* at the replayed tip. Returns (replayed tip,
    {Hive commit: replayed commit}, ``base_mapped``: ``{from, to, differs,
    differs_total}``, *differs* the paths where the old base's tree and its equivalent's
    differ). *local_ref* is not moved when the replay is refused."""
    tip, done = _replay(repo, branch, _hive_ref(local_ref), hive_tip, mapped)
    (old, new), = mapped.items()
    raw = _git(repo, *_SAFE, "diff", "--name-only", "-z", "--no-renames", "--no-ext-diff",
               "--no-textconv", old, new, check=True).stdout.decode("utf-8", "replace")
    differs = [p for p in raw.split("\0") if p]
    _out(repo, "update-ref", "-m", "hive return: replayed onto the rewritten branch", local_ref, tip)
    return tip, done, {"from": old, "to": new, "differs": differs[:MAX_DIFFERS_SHOWN],
                       "differs_total": len(differs)}


def _replay(repo: Path, branch: str, hive_ref: str, tip: str, mapped: dict[str, str]) -> tuple[str, dict[str, str]]:
    """The Hive's commits ``<prerequisite>..tip`` put again onto the prerequisite's
    equivalent (*mapped*, from ``_verify_and_fetch``), one by one, from git objects only:
    each is a ``merge-tree`` of the chain so far and the commit over its own parent (a
    cherry-pick without a worktree, a hook or a filter), committed with the commit's own
    author, committer, dates and message, so the same bundle replays to the same commits
    every time (a later turn's ancestry check holds). Returns (replayed tip, {Hive commit:
    replayed commit}). Refused when the commits include a merge or build on more than one
    rewritten commit (more than one base to place), are more than
    ``MAX_REPLAY_COMMITS``, do not build on the named prerequisite one after another or
    include a commit already on *branch* (the prerequisite is the Hive's word: a named old
    commit must not pull the branch's own commits into the replay), or one of them
    conflicts (the message names the files); *hive_ref* (the Hive's own commits) is named
    for the takeover by hand."""
    short = branch.replace("refs/heads/", "")
    merges = _out(repo, "rev-list", "--count", "--min-parents=2", tip, *(f"^{p}" for p in mapped))
    if merges != "0":
        raise ReplayRefused(f"the commits build on a commit {short} rewrote and include a merge, which is not "
                          f"replayed here; take the change over by hand from {hive_ref}")
    if len(mapped) != 1:
        raise ReturnError(f"the commits build on {len(mapped)} commits {short} rewrote, which is not replayed "
                          f"here; take the change over by hand from {hive_ref}")
    (old, new), = mapped.items()
    chain = _out(repo, "rev-list", "--reverse", "--topo-order", tip, f"^{old}").split()
    if len(chain) > MAX_REPLAY_COMMITS:
        raise ReplayRefused(f"the commits build on a commit {short} rewrote and are {len(chain)} commits, more "
                          f"than the {MAX_REPLAY_COMMITS} replayed here; take the change over by hand "
                          f"from {hive_ref}")
    # The prerequisite comes from the bundle's header, which the Hive writes: the commits
    # must really build on it, one after another, and none of them may already be on the
    # branch. Otherwise a named old commit would pull the branch's own commits into the
    # replay (re-applying them onto the equivalent, under their own authors).
    own = _out(repo, "rev-list", "--count", tip, f"^{old}", f"^{branch}")
    prev = old
    for c in chain:
        if _out(repo, "rev-parse", "--verify", f"{c}^1") != prev:
            raise ReturnError(f"the commits do not build on {old[:12]}, the commit the bundle names as their "
                              f"base; take the change over by hand from {hive_ref}")
        prev = c
    if own != str(len(chain)):
        raise ReturnError(f"some of the commits on {old[:12]} are already in {short}; take the change over "
                          f"by hand from {hive_ref}")
    cur, done = new, {}
    for c in chain:
        parent = _out(repo, "rev-parse", "--verify", f"{c}^1")
        mt = _git(repo, *_SAFE, "merge-tree", "--write-tree", "--no-messages", "--name-only", "-z",
                  f"--merge-base={parent}", cur, c)
        fields = mt.stdout.decode("utf-8", "replace").split("\0")
        if mt.returncode == 1:
            files = sorted({f for f in fields[1:] if f})
            more = f" and {len(files) - 10} more" if len(files) > 10 else ""
            raise ReplayRefused(f"the commits do not replay onto {new[:12]}, the commit of {short} that makes the "
                              f"same change as {old[:12]} they build on ({short}'s history was rewritten): "
                              f"{c[:12]} conflicts in " + ", ".join(files[:10]) + more
                              + f"; take the change over by hand from {hive_ref}")
        if mt.returncode != 0 or not _SHA_RE.fullmatch(fields[0]):
            raise ReturnError("git merge-tree failed (git 2.40 or newer is needed)")
        cur = _recommit(repo, c, fields[0], cur)
        done[c] = cur
    return cur, done


def _recommit(repo: Path, commit: str, tree: str, parent: str) -> str:
    """A commit object with *commit*'s author, committer, encoding and message on *tree*
    over *parent* (its signature is dropped: it signed other content)."""
    raw = _git(repo, "cat-file", "commit", commit, check=True).stdout
    head, _, msg = raw.partition(b"\n\n")
    kept, keep = [], False
    for line in head.split(b"\n"):
        if not line.startswith(b" "):            # a header; " ..." continues the one before
            keep = line.split(b" ", 1)[0] in (b"author", b"committer", b"encoding")
        if keep:
            kept.append(line)
    obj = b"tree %s\nparent %s\n" % (tree.encode(), parent.encode()) + b"\n".join(kept) + b"\n\n" + msg
    try:
        p = subprocess.run(["git", "hash-object", "-t", "commit", "-w", "--stdin"], cwd=str(repo), input=obj,  # lifetime: a short local git command; starts no long-lived children
                           capture_output=True, timeout=GIT_TIMEOUT_S, check=False)
    except (OSError, subprocess.SubprocessError) as exc:
        raise ReturnError(f"git could not run ({type(exc).__name__})") from None
    new = p.stdout.decode().strip()
    if p.returncode != 0 or not _SHA_RE.fullmatch(new):
        raise ReturnError("the replayed commit could not be written")
    return new


#: paths that change how git itself behaves on this machine (filters, drivers, LFS,
#: submodules, hooks kept in the tree): protected in every repository
GIT_PROTECTED = ("**/.gitattributes", ".gitattributes", ".lfsconfig", "**/.lfsconfig", ".gitmodules",
                 ".husky/**", ".githooks/**", ".pre-commit-config.yaml")
#: paths that run code on push (CI pipelines and the local actions they call) or that
#: configure a coding agent run here (its settings, hooks, MCP servers, rules and the
#: instruction files it reads, at any depth; SwarmAI's own ``.swarmai/``, whose review
#: guidance goes into its reviewers' prompts), and editor / container tasks that run on
#: open: protected in every repository, like GIT_PROTECTED
CI_AGENT_PROTECTED = (
    ".github/workflows/**", ".github/actions/**", ".gitlab-ci.yml", ".circleci/**",
    "azure-pipelines.yml", "azure-pipelines.yaml", "Jenkinsfile", "**/Jenkinsfile",
    ".claude/**", "**/.claude/**", ".mcp.json", "**/.mcp.json", ".cursor/**", "**/.cursor/**",
    ".kiro/**", "**/.kiro/**", ".gemini/**", "**/.gemini/**", ".codex/**", ".amazonq/**",
    ".windsurf/**", ".windsurfrules", ".clinerules/**", ".github/copilot-instructions.md",
    ".github/instructions/**", ".cursorrules", ".aider.conf.yml", ".roo/**", ".roomodes",
    ".roorules", ".roorules-*", ".kilocode/**", ".continue/**", ".continuerc.json", ".junie/**",
    ".swarmai/**",
    "AGENTS.md", "**/AGENTS.md", "CLAUDE.md", "**/CLAUDE.md", "GEMINI.md", "**/GEMINI.md",
    ".vscode/tasks.json", ".devcontainer/**", ".devcontainer.json")
#: what a landing from a Hive marks for the reviewer and lands only once reviewed: the
#: dispatching session's ``land``, its hand landing (``verify_hand_landing``) and a Swarm
#: Run's child merge (core/run_protocol/child_merge) each name every one of these files
#: they land as reviewed (``reviewed_refusal``, checked from git), which the run's card and
#: the landing summary list; the person's Land from the card needs no list. Who may is the
#: route's actor (core/swarm_out_actor: the session that answers for the run, never another;
#: run_owner_gate refuses a sub-agent's ``--reviewed``): like every such check in Swarm Out
#: this stops the agent's own mistakes, not an agent set on getting past it (the agent and
#: the daemon share an OS user). The name is from when only the person landed them
PERSON_ONLY = GIT_PROTECTED + CI_AGENT_PROTECTED


def person_only(paths: list[str]) -> list[str]:
    """The *paths* an agent lands only naming each as reviewed (``PERSON_ONLY``)."""
    return [p for p in paths if _is_protected(p, list(PERSON_ONLY))]


def _names(paths: list[str]) -> str:
    more = f" and {len(paths) - 10} more" if len(paths) > 10 else ""
    return ", ".join(paths[:10]) + more


def person_only_reason(paths: list[str]) -> str:
    """What the person-only *paths* (from ``person_only``) of a landing are."""
    return ("these commits change files that make code run on their own, here or on push, or that "
            "configure the coding agents (git hooks and filters, submodules, CI pipelines, agent "
            "settings and instructions): " + _names(paths))


def person_only_refusal(paths: list[str]) -> str:
    """The refusal of an agent's landing of the person-only *paths* (from ``person_only``)
    it did not name as reviewed, by ``land``, by hand (``verify_hand_landing``) or in a
    child merge: the dispatching session lands them once it has read each one's diff."""
    return (person_only_reason(paths) + "; the dispatching session lands them only after reading "
            "each one's diff and naming it --reviewed <path>, one per file")


def reviewed_refusal(held: list[str], reviewed: Optional[list[str]]) -> Optional[str]:
    """Why the paths an agent named *reviewed* do not match the person-only files *held*
    of its landing (both git paths, compared exactly), else None: every held file is named
    and nothing else is. Pure; no model."""
    named = {str(p) for p in reviewed or [] if str(p or "")}
    want = set(held)
    missing = sorted(want - named)
    extra = sorted(named - want)
    if not missing and not extra:
        return None
    parts = []
    if missing:
        parts.append(person_only_refusal(missing))
    if extra:
        parts.append("--reviewed names files that are not person-only files of this landing: "
                     + _names(extra) + " (name exactly the person-only files it lands)")
    return "; ".join(parts)


def changed_paths(repo: Path, base: str, tip: str) -> set[str]:
    """Every path ``base..tip`` changes, read from git (the review's file list is capped):
    what a landing's person-only set is read from."""
    return _changed(repo, base, tip)
_BAD_CHARS = re.compile(r"[\x00-\x1f\x7f\u200b-\u200f\u202a-\u202e\u2066-\u2069\ufeff]")


def _unsafe_paths(repo: Path, paths: list[str], base: Optional[str] = None) -> list[str]:
    """Paths the commits may not write on this machine: under a directory this checkout
    ignores (a dependency dir such as a virtualenv), under a link, or with control or
    bidi characters (a name that would not read as what it is). A path *base* already
    tracks is not ignored (git never ignores a tracked file, whatever a pattern says: a
    lock file under ``*.lock``)."""
    from utils.stdin_file import run_with_stdin_file   # never input= (its module doc)
    out = [p for p in paths if _BAD_CHARS.search(p)]
    ok = [p for p in paths if p not in out]
    tracked: set[str] = set()
    if ok and base is not None:
        # on stdin, one ``<base>:<path>`` a line (no control character in a path here), so
        # any number of paths fits; a failure leaves every path to the ignore check
        try:
            r = run_with_stdin_file(["git", "cat-file", "--batch-check=%(objecttype)"],
                                    "".join(f"{base}:{p}\n" for p in ok), cwd=str(repo),
                                    capture_output=True, timeout=GIT_TIMEOUT_S, check=False)
        except (OSError, subprocess.SubprocessError):
            r = None
        lines = r.stdout.decode("utf-8", "replace").splitlines() if r is not None and r.returncode == 0 else []
        if len(lines) == len(ok):
            tracked = {p for p, kind in zip(ok, lines) if kind == "blob"}
    unknown = [p for p in ok if p not in tracked]
    if unknown:
        r = run_with_stdin_file(["git", "check-ignore", "--no-index", "--stdin", "-z"], "\0".join(unknown),
                                cwd=str(repo), capture_output=True, timeout=GIT_TIMEOUT_S, check=False)
        out += [p for p in r.stdout.decode("utf-8", "replace").split("\0") if p]
    for p in ok:
        cur = repo
        for part in Path(p).parts[:-1]:
            cur = cur / part
            if cur.is_symlink():
                out.append(p)
                break
    return sorted(set(out))


def _review(repo: Path, base: str, tip: str, globs: list[str]) -> dict[str, Any]:
    raw = _out(repo, "diff", "--numstat", "-z", "--no-renames", "--no-ext-diff", "--no-textconv", base, tip)
    globs = [*PERSON_ONLY, *globs]
    files = []
    for entry in raw.split("\0"):
        parts = entry.split("\t", 2)
        if len(parts) == 3:
            add, dele, path = parts
            files.append({"path": path[:500], "added": int(add) if add.isdigit() else None,
                          "deleted": int(dele) if dele.isdigit() else None,
                          "protected": _is_protected(path, globs)})
    log = _out(repo, "log", f"--max-count={MAX_COMMITS_SHOWN}", "--format=%H%x1f%s%x1e", f"{base}..{tip}")
    commits = []
    for rec in log.split("\x1e"):
        sha, _, subject = rec.strip().partition("\x1f")
        if _SHA_RE.fullmatch(sha):
            commits.append({"sha": sha, "subject": subject[:300]})
    bad = _unsafe_paths(repo, [f["path"] for f in files], base)
    if bad:
        raise ReturnError("the commits write where they may not on this machine (an ignored or linked "
                          "directory, or a name with control characters): " + ", ".join(repr(b) for b in bad[:5]))
    from core.review_order import ordered
    files = ordered(files)   # the heart of the change first; the cap drops supporting files first
    return {"files": files[:MAX_FILES_SHOWN], "files_total": len(files),
            "protected_files": [f["path"] for f in files if f["protected"]], "commits": commits}


def _save(dispatch_id: str, key: str, state: dict) -> None:
    d = _state_dir(dispatch_id)
    d.mkdir(parents=True, exist_ok=True)
    tmp = d / f".{key}.json.tmp"
    tmp.write_text(json.dumps(state, indent=1), encoding="utf-8")
    os.replace(tmp, d / f"{key}.json")


def load(dispatch_id: str, key: str) -> Optional[dict]:
    try:
        return json.loads((_state_dir(dispatch_id) / f"{_key(key)}.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def states_of(dispatch_id: str) -> list[dict[str, Any]]:
    """Every take-back state of the run kept here, by key. Blocking (file reads)."""
    try:
        files = sorted(_state_dir(dispatch_id).glob("*.json"))
    except (OSError, ReturnError):
        return []
    out = []
    for f in files:
        try:
            st = load(dispatch_id, f.stem)
        except ReturnError:
            continue
        if isinstance(st, dict):
            out.append(st)
    return out


def reviews(dispatch_id: str) -> list[dict[str, Any]]:
    """What each take-back of the run's commits found, one entry per repository taken back
    so far (``prepare``, then ``land``): its ``url``, ``key``, ``tip``, the protected files
    the change touches and its ``status``. Read from the state files alone: nothing is
    fetched for it, and a repository not taken back yet is not listed."""
    return [{"url": st["url"], "key": st.get("key"), "tip": st["tip"],
             "protected_files": list(st.get("protected_files") or []), "status": st.get("status")}
            for st in states_of(dispatch_id) if st.get("url") and st.get("tip")]


def _is_bundle_named(path: Path, b: dict) -> bool:
    """*path* holds exactly the bytes the result names (``size`` and ``sha256``)."""
    if type(b.get("size")) is not int or not isinstance(b.get("sha256"), str):
        return False
    try:
        if path.stat().st_size != b["size"]:
            return False
        h = hashlib.sha256()
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
    except OSError:
        return False
    return h.hexdigest() == b["sha256"]


def kept_here(dispatch_id: str, rdir: str) -> bool:
    """Whether the commits the run's result names for the repository declared as *rdir*
    are on this host although taking them back was refused after ``_verify_and_fetch``
    fetched the tip (history shared with nothing, the review refusing; a replay that
    conflicts is recorded as ``taken_back``): the bundle ``prepare`` kept in the run's
    state dir is the one the result names now (its size and sha256: a file from an earlier turn is not), ``git
    bundle verify`` passes for it in the Brain's checkout, and its tip is the commit at
    ``refs/hive/<dispatch>/<key>`` or at its ``-hive`` ref. A refusal before the fetch
    (two equivalent bases, a prerequisite not here, the wrong branch checked out) leaves
    the tip at neither: False, as when any of the rest is not so or cannot be read
    (a malformed record too). A take-back recorded as ``taken_back`` (a rewritten base)
    is found by core/swarm_out_actor ``_taken_back`` instead. Blocking."""
    from core import hive_bundle
    try:
        key = _key(hive_bundle.key(rdir))
        bundle = _state_dir(dispatch_id) / f"{key}.bundle"
        if not bundle.is_file():
            return False
        row = _row(dispatch_id)
        declared = next((r for r in row.get("repos") or [] if isinstance(r, dict) and r.get("dir") == rdir), None)
        brain = row["project_agent"].get("brain")
        if declared is None or not isinstance(declared.get("url"), str) or not isinstance(brain, str):
            return False
        if not _is_bundle_named(bundle, _bundle_fact(dispatch_id, declared)):
            return False
        repo = _checkout(brain, declared["url"])
        if _git(repo, "bundle", "verify", "-q", str(bundle)).returncode != 0:
            return False
        _prereq, refs = _bundle_header(bundle)
        if len(refs) != 1:
            return False
        tip = refs[0][0]
        local_ref = f"refs/hive/{dispatch_id}/{key}"
        for ref in (local_ref, _hive_ref(local_ref)):
            p = _git(repo, "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}")
            if p.returncode == 0 and p.stdout.decode("utf-8", "replace").strip() == tip:
                return True
        return False
    except (ReturnError, OSError, AttributeError, TypeError, KeyError, ValueError):
        return False                 # not knowing is not "the commits are here"


async def prepare(dispatch_id: str, url: str) -> dict[str, Any]:
    """Take back, check and describe one repository's commits (nothing lands)."""
    import asyncio
    _state_dir(dispatch_id)                       # a dispatch id, before any path is built
    row = await asyncio.to_thread(_row, dispatch_id)
    if not returns_commits(row):
        raise ReturnError(NOT_RETURNED)
    declared = _declared(row, url)
    b = await asyncio.to_thread(_bundle_fact, dispatch_id, declared)
    repo = await asyncio.to_thread(_checkout, row["project_agent"]["brain"], url)
    bundle = _state_dir(dispatch_id) / f"{b['key']}.bundle"
    await _download(row, b, bundle)
    local_ref = f"refs/hive/{dispatch_id}/{b['key']}"
    before = load(dispatch_id, b["key"]) or {}

    def _work() -> dict[str, Any]:
        branch = _target_branch(repo, declared.get("ref"))
        lead = _lead_refs(repo, row)
        # the bundle's one ref is the head the run's result names: the state written below
        # is then of that result (``of_result``), whatever the Hive reported besides
        from core import swarm_out_results
        _prereq, refs = _bundle_header(bundle)
        if len(refs) == 1 and refs[0][0] != result_head(swarm_out_results.load(dispatch_id), b["key"]):
            raise ReturnError("the bundle's commit is not the head the run's result names for this "
                              "repository; refresh the result, then take the commits back")
        # commits that build on what only the upstream has: reviewed from where they leave
        # it; a branch only behind it is fast-forwarded there when they land (``land``)
        catch_up = _catch_up(repo, branch, _prereq, lead, start=declared.get("sha"))
        tip, base, mapped, stranded = _verify_and_fetch(repo, branch, bundle, local_ref,
                                                        (*lead, catch_up["to"]) if catch_up else lead,
                                                        declared.get("sha"))
        if catch_up is None and not (mapped or stranded):
            # every prerequisite is on the branch, but the Hive may have pulled the upstream
            # during the run: the upstream's commits between the branch and the tip are not
            # the run's change (counted from where the tip leaves the upstream, landed by
            # fast-forwarding the branch there first)
            catch_up = _catch_up(repo, branch, _prereq, lead, tip=tip)
        hive_tip, replayed, moved, ref = tip, {}, {}, local_ref
        if catch_up and not (mapped or stranded):
            base = _out(repo, "merge-base", tip, catch_up["to"])
            moved["catch_up"] = catch_up
        rewritten: Optional[dict[str, Any]] = None
        short = branch.replace("refs/heads/", "")
        if stranded:
            # this machine's branch rewrote the run's start with a change of content: the
            # commits are kept at the -hive ref as the Hive made them (never shipped to a
            # next round), counted from that start; a takeover by hand or a discard settles them
            ref = _hive_ref(local_ref)
            rewritten = {"reason": "no_equivalent", "from": stranded[0],
                         "why": f"the commits build on {stranded[0][:12]}, which this machine's {short} "
                                f"rewrote: no commit of {short} makes the same change"}
        elif mapped:
            # this machine's branch was rewritten since the dispatch: what is reviewed and
            # landed is the Hive's commits replayed onto the equivalent of their base
            # (the ref then names the replayed tip: every reader pairs it with ``tip``)
            try:
                tip, replayed, mapping = _take_replayed(repo, branch, local_ref, hive_tip, mapped)
            except ReplayRefused as e:
                if len(mapped) != 1:
                    raise
                # kept at the -hive ref, as the Hive made them (the run's ref, where a next
                # round starts, never names the history the branch rewrote)
                (old, new), = mapped.items()
                base, ref = old, _hive_ref(local_ref)
                rewritten = {"reason": "replay_refused", "from": old, "to": new, "why": str(e)}
            else:
                base = _out(repo, "merge-base", tip, branch)
                moved = {"base_mapped": mapping, "hive_tip": hive_tip, "hive_ref": _hive_ref(local_ref)}
        # a Swarm Run child starts from a snapshot of its lead run's worktree, which may hold
        # the lead's own edits: what the child changed is what came after that snapshot
        start = None if (mapped or stranded) else _child_base(repo, declared.get("sha"), lead, tip)
        if start is not None and _git(repo, "merge-base", "--is-ancestor", start, base).returncode != 0:
            base = start                       # (else the child took newer upstream commits in)
        landed = before.get("landed_tip")
        if landed and rewritten is not None:
            landed = before.get("landed_hive_tip") or landed     # the tip is the Hive's own commit
        elif landed:
            # the Hive tip that landed is its replayed copy now (whatever it was replayed
            # onto when it landed: main may have been rewritten again since)
            landed = replayed.get(before.get("landed_hive_tip") or landed, landed)
        if landed == tip:
            raise ReturnError("these commits already landed")
        if landed:
            # a later turn's commits: only what came after the landed tip is new
            on = before.get("landed")
            if _git(repo, "merge-base", "--is-ancestor", landed, tip).returncode == 0:
                base = landed
            elif not (isinstance(on, str) and _SHA_RE.fullmatch(on)
                      and _git(repo, "merge-base", "--is-ancestor", on, tip).returncode == 0):
                # (one built on the landing's own commit, brought onto the upstream that has
                # it, counts from there as any other: ``base`` stands)
                raise ReturnError("the Hive rewrote the commits that already landed; review them by hand "
                                  f"from {ref}")
        review = _review(repo, base, tip, _protected(repo, branch))
        dirty = bool(_out(repo, "status", "--porcelain", "--untracked-files=no"))
        kept = ("landed_tip", "landed_hive_tip", "landed", "landed_at")
        state = {**{k: before[k] for k in kept if k in before},
                 "dispatch_id": dispatch_id, "url": url, "key": b["key"], "repo": str(repo),
                 "branch": branch, "ref": ref, "tip": tip, "base": base, **moved, **review,
                 # uncommitted edits in the checkout may make the landing refuse
                 "checkout_dirty": dirty,
                 "prepared_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "status": "prepared"}
        if rewritten is not None:
            # taken back, not prepared: ``land`` refuses it, a hand landing or a discard settles it
            state.update({"status": "taken_back", "base_rewritten": rewritten,
                          "next": taken_back_next(dispatch_id, short, rewritten["why"], base, ref)})
        _save(dispatch_id, b["key"], state)
        from core import return_ways, swarm_out_results
        # what the reader does next, how the run's checks went (one that stands from before
        # newer upstream commits with the commit it ran on, ``carried``) and whether the branch
        # moved since: of this moment, so answered and never kept
        res = (swarm_out_results.load(dispatch_id) or {}).get("result")
        return {**state, **return_ways.commands(dispatch_id, state),
                "checks": res.get("checks") if isinstance(res, dict) else None,
                "standing": return_ways.standing(repo, branch, base, changed_paths(repo, base, tip))}
    return await asyncio.to_thread(_work)


def taken_back_next(dispatch_id: str, branch: str, why: str, base: str, ref: str) -> str:
    """What a take-back that cannot be landed as it is (status ``taken_back``) answers:
    why, and what the dispatching agent can do next. A rerun continues only on a Hive
    that keeps its session (it comes back the same way): Elastic Workers start a round
    from commits sent from here, and ``import_newest`` never sends these."""
    return (f"{why}, so these commits do not build on {branch} and return-land cannot land them. "
            f"They are kept here at {ref}. Next: take the change over by hand (in a session "
            f"worktree, `git cherry-pick {base[:12]}..{ref}`, resolve, run the tests, land) and record "
            f"it with `swarm_out landed-by-hand {dispatch_id} --commit <sha> --why <w>`; or `swarm_out "
            f"discard {dispatch_id}` (its commits stay at {ref}). `swarm_out rerun {dispatch_id}` "
            f"continues only on a Hive that keeps the run's session, on the old base, and its commits "
            f"come back the same way; Elastic Workers refuse to start a round from them.")


def _held(dispatch_id: str, key: str, repo: Path, local_ref: str, tip: str) -> bool:
    """A take-back state here (``prepare``'s, or ``land``'s after it) already holds the
    commit *tip*: it took that bundle (its ``hive_tip`` when its base was mapped, else its
    ``tip``, is *tip*), or a later one that builds on it. The state names no bundle, so the
    commit it took is what is compared."""
    state = load(dispatch_id, key)
    if not isinstance(state, dict) or state.get("ref") != local_ref:
        return False
    took = state.get("hive_tip") or state.get("tip")
    if not isinstance(took, str) or not _SHA_RE.fullmatch(took):
        return False
    return took == tip or _git(repo, "merge-base", "--is-ancestor", tip, took).returncode == 0


def take_kept_bundle(dispatch_id: str, row: dict, declared: dict, round: Optional[int] = None,
                     *, unless_held: bool = False, rewritten_ok: bool = False) -> Optional[dict[str, Any]]:
    """The newest bundle of *declared* the run's records here keep, across its rounds
    (core/hive_records ``kept_bundles``: the current round's record, then each earlier
    round's; *round*: only that round's), fetched into ``refs/hive/<dispatch>/<key>`` of
    the Brain's checkout with the checks ``prepare`` makes on a bundle (its bytes against
    the record's sha256 and size, ``git bundle verify``, one ref, every prerequisite on the
    main branch or with its one equivalent there, fsck; a mapped one is replayed as
    ``prepare`` replays it, and the ref then names the replayed tip). Whether a turn record
    names it does not matter: a round whose result never came (or nobody took back) left
    it here all the same. ``{repo, branch, ref, tip, key, round}``; None when no
    record keeps a bundle of it, or (*unless_held*) a take-back state already holds that
    bundle's commit (``_held``: it is at the state's ref, nothing is fetched). ReturnError
    when a check refuses. A bundle on the run's start that the branch rewrote with no
    equivalent is taken into the ``-hive`` ref as it is; with *rewritten_ok* (a hand
    landing's check, never a next round's start) ``ref`` names that, otherwise it is
    refused saying so, so a next round is never sent the history the branch rewrote.
    Nothing is shown or landed here. None for a run that returns no commits
    (``returns_commits``): nothing of it is taken back, so a next round starts where the
    run started. Blocking."""
    from core import hive_bundle, hive_records
    url, rdir = declared.get("url"), declared.get("dir")
    if not isinstance(url, str) or not isinstance(rdir, str) or not rdir or not returns_commits(row):
        return None
    k = hive_bundle.key(rdir)
    try:
        kept = hive_records.kept_bundles(dispatch_id, k)
    except ValueError:
        return None
    if round is not None:
        kept = [b for b in kept if b["round"] == round]
    if not kept:
        return None
    newest = kept[0]
    agent = row.get("project_agent") if isinstance(row.get("project_agent"), dict) else {}
    if not isinstance(agent.get("brain"), str):
        raise ReturnError("the run names no Brain to take its commits back into")
    repo = _checkout(agent["brain"], url)
    dest = _state_dir(dispatch_id) / f"{k}.kept.bundle"
    dest.parent.mkdir(parents=True, exist_ok=True)
    local_ref = f"refs/hive/{dispatch_id}/{k}"
    try:
        if not _copy_checked(newest["path"], newest, dest):
            raise ReturnError("the run's record here does not hold its newest bundle whole")
        branch = _target_branch(repo, declared.get("ref"))
        if unless_held:
            _prereq, refs = _bundle_header(dest)
            if len(refs) == 1 and _held(dispatch_id, k, repo, local_ref, refs[0][0]):
                return None
        lead = _lead_refs(repo, row)
        caught = _catch_up(repo, branch, _bundle_header(dest)[0], lead, start=declared.get("sha"))
        tip, _base, mapped, stranded = _verify_and_fetch(repo, branch, dest, local_ref,
                                                         (*lead, caught["to"]) if caught else lead,
                                                         declared.get("sha"))
        if stranded and not rewritten_ok:
            short = branch.replace("refs/heads/", "")
            raise ReturnError(f"the commits build on {stranded[0][:12]}, the run's start, which this machine's "
                              f"{short} rewrote with no commit making the same change: a next round is not "
                              f"started from them (the history {short} rewrote is never sent); take the change "
                              f"over by hand from {_hive_ref(local_ref)}, or discard the run")
        if stranded:
            local_ref = _hive_ref(local_ref)      # the run's start rewritten: only a hand landing's check
        elif mapped:
            # the next round starts from the ref: never from the history the branch rewrote
            tip, _done, _mapping = _take_replayed(repo, branch, local_ref, tip, mapped)
    finally:
        dest.unlink(missing_ok=True)
    logger.info("hive_return: %s's kept bundle of %s (round %d, seq %d) taken into %s",
                dispatch_id, k, newest["round"], newest["seq"], local_ref)
    return {"repo": str(repo), "branch": branch, "ref": local_ref, "tip": tip, "key": k,
            "round": newest["round"]}


def import_newest(dispatch_id: str, row: dict, declared: dict) -> Optional[dict[str, Any]]:
    """Where a re-run on Elastic Workers starts *declared* (core/carriers/agentcore
    ``_returned_starts``): the newest bundle of it the run's records keep, across its
    rounds, taken into ``refs/hive/<dispatch>/<key>`` (``take_kept_bundle``), unless a
    take-back state already holds it (the caller then starts from that state's ref). None
    in both of those cases and when no record keeps a bundle of it. ReturnError when a
    check refuses. Blocking."""
    return take_kept_bundle(dispatch_id, row, declared, unless_held=True)


#: a Swarm Run child's start snapshot (``refs/swarm/snapshots/<run>/b<n>-<repo>``,
#: core/run_protocol/child_cli), not the run's chain or the worktree it last took
_CHILD_BASE_REF = re.compile(r"refs/swarm/snapshots/run_[0-9a-f]{8,32}/b[0-9]+-[A-Za-z0-9_-]+")


def _child_base(repo: Path, sha: Any, lead: tuple[str, ...], tip: str) -> Optional[str]:
    """The commit a Swarm Run child started from when it is the tip of one of its lead
    run's child-start snapshots (in *lead*, ``_lead_refs``) and an ancestor of *tip*, else
    None. A ref that no longer resolves is passed over."""
    if not lead or not isinstance(sha, str) or not _SHA_RE.fullmatch(sha):
        return None
    tips = set()
    for r in lead:
        if _CHILD_BASE_REF.fullmatch(r):
            p = _git(repo, "rev-parse", "--verify", "-q", f"{r}^{{commit}}")
            if p.returncode == 0:
                tips.add(p.stdout.decode("utf-8", "replace").strip())
    if sha not in tips or _git(repo, "merge-base", "--is-ancestor", sha, tip).returncode != 0:
        return None
    return sha


def _lead_refs(repo: Path, row: dict) -> tuple[str, ...]:
    """A Swarm Run child's lead run's snapshot refs in *repo* (core/run_worktree), else ()."""
    run = row.get("parent_run")
    if not isinstance(run, str) or not re.fullmatch(r"run_[0-9a-f]{8,32}", run):
        return ()
    p = _git(repo, "for-each-ref", "--format=%(refname)", f"refs/swarm/snapshots/{run}/")
    out = p.stdout.decode("utf-8", "replace") if isinstance(p.stdout, bytes) else (p.stdout or "")
    return tuple(r for r in out.split("\n") if r)


# ── land ────────────────────────────────────────────────────────────

def _prepared(dispatch_id: str, key: str, tip: str) -> dict[str, Any]:
    from core import swarm_out_results
    state = load(dispatch_id, key)
    if state and state.get("status") == "taken_back":
        raise ReturnError(str(state.get("next") or "these commits do not build on the branch: take the "
                              "change over by hand and record it (landed-by-hand), rerun, or discard"))
    if not state or state.get("status") != "prepared":
        raise ReturnError("these commits were not prepared for review (take them back first)")
    if not tip or state.get("tip") != tip:
        raise ReturnError("the commits changed since they were shown; review them again")
    if not of_result(state, result_head(swarm_out_results.load(dispatch_id), key)):
        raise ReturnError("these commits are an earlier turn's: the run's result names newer ones, which "
                          "were not taken back; take them back (return-prepare), review them, then land")
    return state


def of_result(state: Any, head: Any) -> bool:
    """Whether the take-back *state* (``prepare``'s, or ``land``'s after it) is of the
    commits whose head the run's current result names for the repository (*head*:
    ``result_head``, or the ``head`` of the result's entry for it). The state does not say
    which turn's bundle it took, so the Hive commit it took is compared: ``hive_tip`` when
    its base was mapped and ``tip`` is the replayed copy, else ``tip`` (``land`` keeps
    both). A re-run whose later turn returned more commits makes an earlier turn's
    take-back, prepared or landed, not this result's: those commits were never reviewed or
    landed. No head, or a state that took none, is not this result's. The one test of
    this for every reader (``land``, core/swarm_out_actor ``_taken_back``,
    core/swarm_out_settle ``set_landed_by_hand`` and ``_code``)."""
    if not isinstance(state, dict):
        return False
    took = state.get("hive_tip") or state.get("tip")
    return isinstance(took, str) and bool(took) and isinstance(head, str) and took == head


def result_head(rec: Any, key: str) -> Optional[str]:
    """The head commit the kept result *rec* (core/swarm_out_results.load) names for the
    repository whose bundle key is *key* (``hive_bundle.key`` of its dir), else None (no
    result, no such repository, or more than one entry for it)."""
    from core import hive_bundle
    res = rec.get("result") if isinstance(rec, dict) else None
    work = res.get("work") if isinstance(res, dict) else None
    repos = work.get("repos") if isinstance(work, dict) else None
    heads = [r.get("head") for r in repos or [] if isinstance(r, dict) and isinstance(r.get("dir"), str)
             and hive_bundle.key(r["dir"]) == key] if isinstance(repos, list) else []
    return heads[0] if len(heads) == 1 and isinstance(heads[0], str) and heads[0] else None


def run_start(repo: Path, declared_sha: Any, tip: str, branch: str) -> Optional[str]:
    """The commit the run's commits at *tip* count from in the checkout *repo*: the
    dispatch's own start (*declared_sha*, the row's ``sha``, where round 1 started) when
    *tip* builds on it, else the merge-base of *tip* and *branch* (an earlier round was
    replayed onto the equivalent of a base *branch* rewrote: that equivalent); None when
    neither resolves. A correction round on Elastic Workers starts at the previous
    round's tip and carries this as its ``base`` (core/carriers/agentcore
    ``_returned_starts``): where its commits count from and its bundle builds on
    (core/task_repos: every round's commits not landed yet, on a commit the branch has),
    and where a failed check is run again (core/hive_workspace ``base_clone``: a check an
    earlier round broke is the run's own failure, never red on base). Blocking."""
    if isinstance(declared_sha, str) and _SHA_RE.fullmatch(declared_sha) \
            and _git(repo, "merge-base", "--is-ancestor", declared_sha, tip).returncode == 0:
        return declared_sha
    p = _git(repo, "merge-base", tip, branch)
    base = p.stdout.decode("utf-8", "replace").strip() if p.returncode == 0 else ""
    return base if _SHA_RE.fullmatch(base) else None


#: who the commit ``outputs_tip`` makes is by (it is never landed: only read by the check)
_OUTPUTS_IDENT = {"GIT_AUTHOR_NAME": "SwarmAI", "GIT_AUTHOR_EMAIL": "swarm@swarmai.dev",
                  "GIT_COMMITTER_NAME": "SwarmAI", "GIT_COMMITTER_EMAIL": "swarm@swarmai.dev"}


def outputs_tip(repo: Path, start: str, patches: list[Path], local_ref: str) -> str:
    """The run's change as its returned patch files make it (module docstring): *patches*
    applied in order to *start* in a temporary index of *repo*, committed with *start* as
    its parent and kept at *local_ref*; returns that commit. Only git objects are written
    (no working tree, no hook, no filter). Raises ReturnError naming a patch that does not
    apply, or when together they change nothing. Blocking."""
    import tempfile
    if not _SHA_RE.fullmatch(start or ""):
        raise ReturnError("the run's start is not a full commit id")
    with tempfile.TemporaryDirectory(prefix="swarm-outputs-") as tmp:
        idx = {"GIT_INDEX_FILE": os.path.join(tmp, "index")}
        if _git(repo, "read-tree", start, env=idx).returncode != 0:
            raise ReturnError(f"the run's start {start[:12]} is not in {repo}")
        for patch in patches:
            p = _git(repo, *_SAFE, "apply", "--cached", "--whitespace=nowarn", "--", str(patch), env=idx)
            if p.returncode != 0:
                why = p.stderr.decode("utf-8", "replace").strip().splitlines()
                raise ReturnError(f"{patch.name} does not apply to the run's start {start[:12]}"
                                  + (f": {why[0][:200]}" if why else ""))
        tree = _git(repo, "write-tree", check=True, env=idx).stdout.decode().strip()
    if tree == _out(repo, "rev-parse", f"{start}^{{tree}}"):
        raise ReturnError("the patches change nothing on the run's start")
    tip = _git(repo, "commit-tree", tree, "-p", start, "-m", "the run's change as its returned patches make it",
               check=True, env=_OUTPUTS_IDENT).stdout.decode().strip()
    _out(repo, "update-ref", local_ref, tip)
    return tip


#: git settings for every command that could check files out or run something: no
#: hooks, no fsmonitor, git-lfs off (its filter would fetch from an .lfsconfig in the
#: Hive's tree)
_SAFE = ("-c", "core.hooksPath=/dev/null", "-c", "core.fsmonitor=false", "-c", "filter.lfs.process=",
         "-c", "filter.lfs.smudge=", "-c", "filter.lfs.clean=", "-c", "filter.lfs.required=false")


# ── one changed file, both versions (read-only) ─────────────────────────────

#: the largest version of a file shown (above it: listed, never cut)
FILE_VERSION_MAX_BYTES = 1 << 20
#: how far a version is looked into for a NUL byte (git's own binary test)
_BINARY_SNIFF = 8000


class ReturnPathError(ReturnError):
    """The path asked for is not one of the prepared files (the route answers 400)."""


def _listed_path(path: str) -> str:
    """*path* as asked, when it could be a file the review lists: relative, no ``..``
    or ``.`` segment, no control or invisible character. Whether it IS listed is
    checked against the state."""
    if not isinstance(path, str) or not path or len(path) > 500:
        raise ReturnPathError("name one of the changed files")
    if _BAD_CHARS.search(path):
        raise ReturnPathError("that path has control or invisible characters")
    if path.startswith("/"):
        raise ReturnPathError("that path is absolute; name one of the changed files")
    if any(seg in ("", ".", "..") for seg in path.split("/")):
        raise ReturnPathError("that path is not one of the changed files")
    return path


def _version(repo: Path, rev: str, path: str) -> dict[str, Any]:
    """One side of a file from git's objects only (``cat-file``: no working tree, no
    filter, no textconv, no hook): {exists, text, binary, too_large}."""
    spec = f"{rev}:{path}"
    t = _git(repo, *_SAFE, "cat-file", "-t", spec)
    if t.returncode != 0:
        return {"exists": False, "text": None, "binary": False, "too_large": False}
    if t.stdout.decode().strip() != "blob":         # a submodule's commit, a tree
        return {"exists": True, "text": None, "binary": True, "too_large": False}
    size = _out(repo, *_SAFE, "cat-file", "-s", spec)
    if not size.isdigit():
        raise ReturnError("git cat-file failed")
    if int(size) > FILE_VERSION_MAX_BYTES:
        return {"exists": True, "text": None, "binary": False, "too_large": True}
    data = _git(repo, *_SAFE, "cat-file", "blob", spec, check=True).stdout
    if b"\0" in data[:_BINARY_SNIFF]:
        return {"exists": True, "text": None, "binary": True, "too_large": False}
    return {"exists": True, "text": data.decode("utf-8", "replace"), "binary": False, "too_large": False}


def file_versions(dispatch_id: str, url: str, path: str) -> dict[str, Any]:
    """Both versions of one file the prepared (or landed) review lists: at the reviewed
    base and at the Hive's tip, read from this machine's git objects only. Nothing is
    written; a path the review does not list is refused before git is asked."""
    _state_dir(dispatch_id)
    path = _listed_path(path)
    from core import hive_bundle
    declared = _declared(_row(dispatch_id), url)
    state = load(dispatch_id, hive_bundle.key(str(declared.get("dir"))))
    if not state or state.get("status") not in ("prepared", "taken_back", "landed") or state.get("url") != url:
        raise ReturnError("these commits were not taken back for review yet (take them back first)")
    if path not in {f.get("path") for f in state.get("files") or [] if isinstance(f, dict)}:
        raise ReturnPathError("that path is not one of the changed files")
    base, tip = str(state.get("base") or ""), str(state.get("tip") or "")
    if not _SHA_RE.fullmatch(base) or not _SHA_RE.fullmatch(tip):
        raise ReturnError("the review's state is unreadable; take the commits back again")
    repo = Path(state["repo"])
    before, after = _version(repo, base, path), _version(repo, tip, path)
    binary = before["binary"] or after["binary"]
    too_large = not binary and (before["too_large"] or after["too_large"])
    hide = binary or too_large
    return {"path": path, "base_sha": base, "tip_sha": tip,
            "base": None if hide else before["text"], "tip": None if hide else after["text"],
            "base_exists": before["exists"], "tip_exists": after["exists"],
            "binary": binary, "too_large": too_large}


#: a plan's work-package label at the start of a dispatch title ("W1 · "), core/dispatch_plan
_PLAN_LABEL = re.compile(r"^W\d+ · ")


def _has_subject(summary: str) -> bool:
    """Whether *summary* opens with a subject line: one line of at most 72 characters, then a
    blank line and a body."""
    head, sep, body = summary.partition("\n\n")
    return bool(sep) and bool(body.strip()) and "\n" not in head and 0 < len(head.strip()) <= 72


def landing_message(title: str, hive: Any, dispatch_id: str, ref: str, files: list,
                    protected: list, summary: Optional[str], mapped: Optional[dict] = None,
                    reviewed: Optional[list] = None, attribution: bool = True) -> str:
    """The landed commit's message, written on this machine: the run's title, the summary
    the landing's reviewer wrote (what changed and why), and the files with their line
    counts as prepare computed them. The Hive's own commit messages are its text and are
    never copied here (an agent reads this log later); they stay at *ref*. *mapped*
    (``base_mapped``: ``{from, to, differs, differs_total}``): the commits were replayed
    onto the equivalent of the base they built on, which this machine's branch rewrote;
    the message says so and names the paths where the two bases differ. *reviewed*: the
    person-only files the dispatching session named as reviewed (``reviewed_refusal``).
    *attribution* False (the repository's Brain says ``attribution: none``,
    ``repo_attribution.attribution_off``): the title, the summary and the Files list only,
    with no ``hive:`` prefix, no plan label (``W1 · ``) and no sentence naming the Hive, the
    dispatch or its ref; a summary that opens with a subject line (``_has_subject``) gives
    the commit that subject in place of the title. The return state and the run's land
    entry still record the rest."""
    if attribution:
        msg = f"hive: {title}"
    else:
        # The repository's own history: a plan's work-package label ("W1 · ") is the
        # dispatch's, and a summary that opens with a subject line and goes on to a body
        # gives the commit that subject in its reviewer's words, not the dispatch's title.
        msg = _PLAN_LABEL.sub("", title, count=1)
        if summary and _has_subject(summary):
            msg, summary = summary.split("\n", 1)[0], summary.split("\n", 1)[1].lstrip("\n")
    if summary:
        msg += "\n\n" + summary
    rows = [f"  {f.get('path')} (+{f.get('added', 0)} -{f.get('deleted', 0)})"
            if isinstance(f.get("added"), int) else f"  {f.get('path')} (binary)" for f in files]
    if rows:
        msg += "\n\nFiles:\n" + "\n".join(rows)
    if not attribution:
        return msg
    msg += (f"\n\nThe commits of a Hive run ({hive}, dispatch {dispatch_id}), reviewed and "
            f"squashed on this machine. The Hive's own commits are at {ref}.")
    if isinstance(mapped, dict) and mapped.get("from") and mapped.get("to"):
        msg += (f"\n\nThey built on {str(mapped['from'])[:12]}, which this machine's branch rewrote; they "
                f"were replayed onto {str(mapped['to'])[:12]}, the commit that makes the same change.")
        differs = [str(p) for p in mapped.get("differs") or []]
        if differs:
            total = mapped.get("differs_total") if isinstance(mapped.get("differs_total"), int) else len(differs)
            msg += (" The two bases differ in: " + ", ".join(differs[:20])
                    + (f" and {total - 20} more" if total > 20 else "") + ".")
    if protected:
        msg += ("\n\nChanges protected paths: " + ", ".join(protected[:20])
                + (" …" if len(protected) > 20 else ""))
    if reviewed:
        # every one, never capped: this line is the record of what the dispatcher reviewed
        msg += "\n\nPerson-only files the dispatching session reviewed: " + ", ".join(reviewed)
    return msg


def dispatch_trailer(dispatch_id: str) -> str:
    """The trailer line naming the Hive dispatch whose commits a landed commit carries,
    so a reader of the history tells an agent run's commit from a person's. Not written
    in a repository whose Brain turned attribution off: the landing's reflog stamp
    (``swarm-land hive/<id>``) names the dispatch there (``ship_ledger``,
    ``commit_coverage``)."""
    return f"Hive-Dispatch: {dispatch_id}"


def _summary(summary: Optional[str]) -> Optional[str]:
    if summary is None:
        return None
    text = "\n".join(line.rstrip() for line in str(summary).strip().splitlines())
    if _BAD_CHARS.search(text.replace("\n", "").replace("\t", "")):
        # the same set refused in a path: control, zero-width and direction characters
        raise ReturnError("the landing summary has control or invisible characters")
    return text or None


def land(dispatch_id: str, key: str, tip: str, allow_git_exec: bool = True,
         summary: Optional[str] = None, reviewed: Optional[list[str]] = None,
         session: Optional[str] = None, turn: Optional[str] = None) -> dict[str, Any]:
    """Land the prepared tip the person or the dispatching agent reviewed (a branch that was
    only behind the upstream the commits build on, ``catch_up``, is fast-forwarded there
    first, under the repository's landing lock): landing is the
    judgment, so protected paths need no approval of their own (the landed commit's
    message names them). The agent's landing (the route passes ``allow_git_exec`` False
    for it: design 2026-11-02-hive-run-decision-record §2) lands the person-only paths
    (``PERSON_ONLY``: git hooks and filters, which make git run code on this machine on
    its own, and CI pipelines and coding-agent configuration, which run code on push or
    steer an agent on this machine) only when *reviewed* names exactly the person-only
    files of ``base..tip``, read from git, not the capped review (``reviewed_refusal``):
    the dispatcher decides whether its run lands, and its review of those files is
    explicit. The landed commit's message, the state and the result list them. The
    person's landing from the run's card (``allow_git_exec`` True; the name is from when
    the set held git hooks only) needs no list. A repository's own protected globs the
    agent lands once reviewed. The commit is built from objects only
    (``merge-tree --write-tree`` of the branch and the tip over the reviewed base, then
    ``commit-tree``): no working tree holds the Hive's files and no hook runs until the
    main checkout fast-forwards to it, which runs no hook either. A tip that is already an
    ancestor of the branch head (``_settle_on_branch``) makes no commit: it lands as
    "already on <branch>" and the run settles as after any landing; a merge tree equal to
    the branch's tree with the tip not on the branch is refused. A run that returns an
    answer or a document has nothing prepared to land (``prepare`` refuses it).
    *session* / *turn*: whose command this is, for the landing's stamp (that turn's card and
    that chat's Canvas show it, core/session_landings); a landing nobody's turn made has none."""
    from core.session_landings import UNDER_WAY, named
    by = named(session, turn)
    UNDER_WAY.append(by)
    try:
        return _land(dispatch_id, key, tip, allow_git_exec, _summary(summary), reviewed, by)
    finally:
        UNDER_WAY.remove(by)


def _land(dispatch_id: str, key: str, tip: str, allow_git_exec: bool, summary: Optional[str],
          reviewed: Optional[list[str]], by: tuple[str, str]) -> dict[str, Any]:
    """``land``'s checks, then its landing under the repository's lock."""
    state = _prepared(dispatch_id, key, tip)
    repo = Path(state["repo"])
    if _git(repo, "rev-parse", "--verify", "--quiet", f"{state['ref']}^{{commit}}").stdout.decode().strip() != tip:
        raise ReturnError("the ref of these commits moved since they were shown; review them again")
    # from every file base..tip changes, not only the marked or shown ones: the review is
    # capped, and one prepared before a path joined PERSON_ONLY did not mark it
    held = person_only(sorted({*state["protected_files"], *(f["path"] for f in state["files"]),
                               *changed_paths(repo, state["base"], tip)}))
    if not allow_git_exec:
        why = reviewed_refusal(held, reviewed)
        if why:
            raise ReturnError(why)
    # the hand landing names the person-only files as reviewed too (``verify_hand_landing``)
    by_hand = "" if allow_git_exec else "; name each person-only file among them --reviewed"
    if state["files_total"] > len(state["files"]):
        raise ReturnError(f"the commits change {state['files_total']} files, more than the review shows; "
                          f"land them by hand from {state['ref']}{by_hand}")
    branch = _target_branch(repo, state["branch"].replace("refs/heads/", ""))
    from core.run_lock import RunLockTimeout
    from core.run_worktree import landing_lock
    try:
        with landing_lock(repo):
            return _land_locked(dispatch_id, key, tip, state, repo, branch, held, allow_git_exec,
                                summary, by_hand, by)
    except RunLockTimeout:
        raise ReturnError("another landing into this repository is running; land again in a moment") from None


def _land_locked(dispatch_id: str, key: str, tip: str, state: dict[str, Any], repo: Path, branch: str,
                 held: list[str], allow_git_exec: bool, summary: Optional[str], by_hand: str,
                 by: tuple[str, str]) -> dict[str, Any]:
    """``land``'s steps that move the branch, under the repository's landing lock."""
    from core import swarm_out, upstream_start
    head = _out(repo, "rev-parse", "--verify", f"{branch}^{{commit}}")
    if _ancestor(repo, tip, head):
        # every commit of the take-back is on the branch already (the Hive delivered the
        # change itself and the checkout pulled it): nothing to merge, before merge-tree,
        # which would call later edits of the same lines a conflict
        return _settle_on_branch(dispatch_id, key, tip, state, repo, branch, held, allow_git_exec)
    mine = changed_paths(repo, state["base"], tip)
    cu = state.get("catch_up")
    if isinstance(cu, dict) and not cu.get("apart") and isinstance(cu.get("to"), str) \
            and _SHA_RE.fullmatch(cu["to"]) and not _ancestor(repo, cu["to"], head) \
            and not mine & _uncommitted(repo):
        # the commits build on the upstream's tip the branch was only behind when they were
        # prepared: the checkout goes there first, as a pull would (commits the person's
        # own remote has; git refuses where a file it would write has an uncommitted
        # change), then the reviewed change lands on it. One that cannot go there now is not
        # moved: the change alone is replayed onto the branch as it is
        why = upstream_start.fast_forward(repo, branch, cu["to"], uncommitted_ok=True)
        logger.info("hive_return: %s %s to its upstream %s%s", repo, branch, cu["to"][:12],
                    f" not fast-forwarded ({why})" if why else " fast-forwarded")
        if not why:
            head = cu["to"]
            if _ancestor(repo, tip, head):     # the upstream the branch caught up with holds them
                return _settle_on_branch(dispatch_id, key, tip, state, repo, branch, held, allow_git_exec)
    since = _since(repo, state["base"], head, mine)
    mt = _git(repo, *_SAFE, "merge-tree", "--write-tree", "--no-messages", "--name-only", "-z",
              f"--merge-base={state['base']}", head, tip)
    fields = mt.stdout.decode("utf-8", "replace").split("\0")
    tree = fields[0].strip()
    if mt.returncode == 1:
        files = sorted({f for f in fields[1:] if f})
        raise ReturnConflict(f"the commits do not apply onto {branch.replace('refs/heads/', '')} (a conflict in "
                             f"{_names(files) or 'files git did not name'}); nothing landed. The last way is to "
                             f"land them by hand from {state['ref']}{by_hand}", state, head, files,
                             *_behind_and_unpushed(repo, branch, state["base"], head, files))
    if mt.returncode != 0 or not _SHA_RE.fullmatch(tree):
        raise ReturnError("git merge-tree failed (git 2.40 or newer is needed)")
    if tree == _out(repo, "rev-parse", f"{head}^{{tree}}"):
        # the branch holds the same change through other commits (the tip is not on it):
        # whether those are the run's change is not git's to say
        raise ReturnError("the commits change nothing on the branch now")
    from core.run_protocol.landing import LandingError, _ident_env, landing_settings, with_trailer
    row = swarm_out._log_row_of(dispatch_id)
    from core.repo_attribution import attribution_off
    attribution = not attribution_off(repo)
    title = " ".join(str(row.get("title") or "").split())[:72] \
        or ("a Hive run" if attribution else "Land the reviewed change")
    msg = landing_message(title, row.get("hive"), dispatch_id, state.get("hive_ref") or state["ref"],
                          state["files"], sorted({*state["protected_files"], *held}), summary,
                          state.get("base_mapped"), held if not allow_git_exec else None,
                          attribution=attribution)
    try:   # the repository's own author and trailer ([landing] in .swarmai/pipeline.toml)
        settings = landing_settings(str(repo), branch)
    except LandingError as e:
        raise ReturnError(str(e)) from None
    c = subprocess.run(["git", *_SAFE, "commit-tree", tree, "-p", head, "-F", "-"], cwd=str(repo),  # lifetime: a short local git command; starts no long-lived children
                       input=with_trailer(msg, settings["trailer"],
                                          (dispatch_trailer(dispatch_id),) if attribution else ()).encode(),
                       env={**os.environ, **_ident_env(settings["author"]), "LC_ALL": "C"},
                       capture_output=True, timeout=GIT_TIMEOUT_S, check=False)
    new = c.stdout.decode().strip()
    if c.returncode != 0 or not _SHA_RE.fullmatch(new):
        logger.warning("hive_return: commit-tree failed: %s", c.stderr.decode("utf-8", "replace")[:300])
        raise ReturnError("the landing commit could not be made")
    from core.ship_engine import landing_finding
    found = landing_finding(repo, branch, head, new)
    if found:
        raise ReturnError(f"{found}\nFor a finding in the message give another summary; for one in a file send "
                          f"the run back with the correction, or land it by hand from {state['ref']}{by_hand}.")
    # the merge below moves whatever is checked out: the person may have switched branches
    # while this landing waited for the lock or built its commit
    if _target_branch(repo, None) != branch:
        raise ReturnError(f"{repo} no longer has {branch.replace('refs/heads/', '')} checked out (it was "
                          "switched while landing); nothing landed, switch back and land again")
    # the landing's record, as session_worktree stamps it (design 2026-10-25-turn-result-card
    # §3); *by* is the command's, never this process's: the daemon has no turn of its own
    from core.session_landings import stamp
    m = subprocess.run(["git", *_SAFE, "-c", "core.logAllRefUpdates=always", "merge", "--ff-only", "-q", new],  # lifetime: a short local git command; starts no long-lived children
                       cwd=str(repo), env={**os.environ, "GIT_REFLOG_ACTION": stamp(f"hive/{dispatch_id}", head, by), "LC_ALL": "C"},
                       capture_output=True, timeout=GIT_TIMEOUT_S, check=False)
    if m.returncode != 0:
        logger.warning("hive_return: ff into %s refused: %s", branch, m.stderr.decode("utf-8", "replace")[:300])
        raise ReturnError(f"{branch.replace('refs/heads/', '')} could not fast-forward (it moved, or the checkout "
                          f"has uncommitted edits to these files); the commit {new[:12]} is not landed")
    return {**_mark_landed(dispatch_id, key, tip, state, branch, new, held, allow_git_exec), "since": since}


def _uncommitted(repo: Path) -> set[str]:
    """The tracked files of the checkout that differ from its HEAD."""
    raw = _git(repo, *_SAFE, "diff", "--name-only", "-z", "--no-renames", "--no-ext-diff", "--no-textconv",
               "HEAD").stdout.decode("utf-8", "replace")
    return {p for p in raw.split("\0") if p}


def _since(repo: Path, base: str, head: str, mine: set[str]) -> dict[str, Any]:
    """What the branch at *head* got since the reviewed *base*: ``{"commits", "lacks",
    "common", "tests"}``, *common* the files it and the run (*mine*) both changed there,
    *lacks* the commits the run was tested on that the branch does not have (it could not be
    fast-forwarded to its upstream): both decide whether a test is due on the landed code."""
    count = _out(repo, "rev-list", "--count", f"{base}..{head}")
    lacks = _out(repo, "rev-list", "--count", f"{head}..{base}")
    p = _git(repo, "merge-base", base, head)
    fork = p.stdout.decode().strip() if p.returncode == 0 else ""
    both = sorted(mine & _changed(repo, fork, head)) if _SHA_RE.fullmatch(fork) else []
    if lacks != "0":
        say = (f"the branch lacks {lacks} upstream commit(s) the run was tested on: run its tests on the landed "
               "code, or bring the branch up to date first")
    elif count == "0":
        say = "the branch had not moved: nothing to rerun here"
    elif both:
        say = f"both sides changed {_names(both)}: run the tests that reach these files on the landed code"
    else:
        say = "no file changed on both sides: nothing to rerun here"
    return {"commits": int(count) if count.isdigit() else 0, "lacks": int(lacks) if lacks.isdigit() else 0,
            "common": both, "tests": say}


def _behind_and_unpushed(repo: Path, branch: str, base: str, head: str, files: list[str]) -> tuple[int, list[str]]:
    """(how many commits the run's *base* has that *head* lacks, the commits of *head* since
    then that touch *files* and are not on the branch's upstream) (``ReturnConflict``)."""
    from core import upstream_start
    lacks = _out(repo, "rev-list", "--count", f"{head}..{base}")
    up = upstream_start.upstream(repo, branch)
    out: list[str] = []
    if files and up is not None and upstream_start._rev(repo, up["ref"]):
        out = _out(repo, "--literal-pathspecs", "rev-list", head, f"^{base}", f"^{up['ref']}", "--",
                   *files).split()
    return int(lacks) if lacks.isdigit() else 0, [c for c in out if _SHA_RE.fullmatch(c)]


def _mark_landed(dispatch_id: str, key: str, tip: str, state: dict[str, Any], branch: str, landed: str,
                 held: list[str], allow_git_exec: bool, extra: Optional[dict[str, Any]] = None) -> dict[str, Any]:
    """The take-back's state as landed at *landed* and the run settled: the same records
    after a landing commit and after a tip found on the branch already."""
    state.update({"status": "landed", "landed_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                  "landed": landed, "landed_tip": tip, "landed_hive_tip": state.get("hive_tip") or tip,
                  # the person-only files the dispatcher named reviewed (equal to the held set)
                  "reviewed": held if not allow_git_exec else [], **(extra or {})})
    _save(dispatch_id, key, state)
    from core import swarm_out_settle
    swarm_out_settle.mark_code_landed(dispatch_id)     # accepted: no turn adds commits now
    out = {"landed": True, "head": landed[:12], "into": branch.replace("refs/heads/", ""),
           "protected_files": state["protected_files"][:20], "reviewed": state["reviewed"]}
    if extra and isinstance(extra.get("already_on"), dict):
        out["already_on"] = extra["already_on"]
    return out


def _settle_on_branch(dispatch_id: str, key: str, tip: str, state: dict[str, Any], repo: Path, branch: str,
                      held: list[str], allow_git_exec: bool) -> dict[str, Any]:
    """The take-back's tip is an ancestor of the branch head: its commits came to the branch
    another way (a Hive that delivered its own change upstream, which this checkout then
    pulled), so the landing makes no commit and moves nothing. It is recorded as landed at
    the tip, ``already_on`` naming the branch, the take-back's base and its commits from
    there to the tip (none when base == tip: a later round that started from the earlier
    round's commits, a checkout that pulled them before the take-back, or a run that only
    pulled the upstream's work, ``_catch_up``), and the run
    settles as after any landing. ``undo_from`` is where a revert of it undoes back to
    (``verify_revert``): the base, or with base == tip the one commit the bundle builds on,
    where the Hive counted the run's commits not landed here from (``_undo_from``); without
    one, ``undo`` says why: ``none`` (nothing of the run's after it) or ``unmatchable``
    (no one range is the run's alone)."""
    short = branch.replace("refs/heads/", "")
    log = _out(repo, "rev-list", "--reverse", f"{state['base']}..{tip}")
    commits = [c for c in log.split() if _SHA_RE.fullmatch(c)]
    logger.info("hive_return: %s's tip %s is already on %s (%d commit(s)): landed with no commit", dispatch_id,
                tip[:12], short, len(commits))
    undo_from, undo = (state["base"], None) if commits else _undo_from(dispatch_id, key, repo, tip)
    already = {"branch": short, "from": state["base"], "commits": commits, "reason": f"already on {short}",
               "undo_from": undo_from, **({"undo": undo} if undo else {})}
    return _mark_landed(dispatch_id, key, tip, state, branch, tip, held, allow_git_exec, {"already_on": already})


def _undo_from(dispatch_id: str, key: str, repo: Path, tip: str) -> tuple[Optional[str], Optional[str]]:
    """(the commit, None) when the take-back's bundle builds on exactly one commit, an
    ancestor of *tip* and not *tip*: the run's commits not landed here are what follows it
    (a bundle is counted from where the run started, or from the tip that landed before).
    (None, ``none``) when that one commit is *tip*: nothing of the run's comes after it.
    (None, ``unmatchable``) otherwise: no bundle kept, or several prerequisites (the run
    merged other work, such as its upstream, so no one range is the run's alone and a
    revert of one would undo that work too); ``verify_revert`` then refuses, as for a
    revert that needed a conflict resolved."""
    bundle = _state_dir(dispatch_id) / f"{key}.bundle"
    try:
        prereq, _refs = _bundle_header(bundle)
    except (OSError, ReturnError):
        return None, "unmatchable"
    if len(prereq) == 1 and prereq[0] == tip:
        return None, "none"
    if len(prereq) != 1 or not _SHA_RE.fullmatch(prereq[0]) or not _ancestor(repo, prereq[0], tip):
        return None, "unmatchable"
    return prereq[0], None



#: a commit id the agent names: hex only, so git never reads it as an option or a ref name
_COMMIT_ID_RE = re.compile(r"[0-9a-f]{7,64}")
_SHOWN = 10
#: a dropped path scoped to one repository: ``<url>::<path>``
_SCOPE = "::"


def _changed(repo: Path, a: str, b: str) -> set[str]:
    """The paths that differ between two commits (renames as delete + add), exactly as git
    names them (split on NUL, nothing stripped)."""
    raw = _git(repo, "diff", "--name-only", "-z", "--no-renames", "--no-ext-diff", "--no-textconv", a, b,
               check=True).stdout.decode("utf-8", "replace")
    return {p for p in raw.split("\0") if p}


def _blob(repo: Path, rev: str, path: str) -> str:
    p = _git(repo, "rev-parse", "--verify", "--quiet", f"{rev}:{path}")
    return p.stdout.decode().strip() if p.returncode == 0 else ""


def _content(repo: Path, obj: str) -> Optional[Counter]:
    """A blob's lines, counted (stripped, blank ones left out); None for an object that
    is not a blob (a submodule's commit)."""
    if not obj:
        return Counter()
    if _out(repo, "cat-file", "-t", obj) != "blob":
        return None
    raw = _git(repo, *_SAFE, "cat-file", "blob", obj, check=True).stdout.decode("utf-8", "replace")
    return Counter(x.strip() for x in raw.split("\n") if x.strip())


class _Run:
    """The run's own change to one returned file (``base..tip``), read once."""

    def __init__(self, repo: Path, base: str, tip: str, path: str):
        self.tip_obj = _blob(repo, tip, path)
        base_obj = _blob(repo, base, path)
        self.base = _content(repo, base_obj)
        tip_lines = _content(repo, self.tip_obj)
        if self.base is None or tip_lines is None:
            self.added = self.removed = Counter()     # a submodule: compared by its commit
        else:
            self.added = tip_lines - self.base        # what the run wrote there, net
            self.removed = self.base - tip_lines      # what it took out, net


def _holds(repo: Path, run: _Run, commit: str, path: str) -> bool:
    """The file as *commit* leaves it holds the run's whole change to it: every line the
    run wrote there, as many times more than the base had it as the run wrote it (a
    conflict resolution keeps them wherever main's edits put them; another edit of the
    same file lacks them, and a line the base already had does not count for the run);
    for a run that only took lines out, they are out; a file the run deleted is gone; a
    binary file, a mode change or a submodule is the tip's exact object. Main having
    removed a base copy of a line the run also wrote reads as not holding (fail closed:
    the agent names that file ``--dropped``)."""
    obj = _blob(repo, commit, path)
    if not run.tip_obj:
        return not obj
    if not run.added and not run.removed:
        return obj == run.tip_obj
    have = _content(repo, obj) if obj else None
    if not have:
        return False
    base = run.base or Counter()
    return (all(have[x] >= base[x] + n for x, n in run.added.items())
            and all(have[x] <= base[x] - n for x, n in run.removed.items()))


def _drops(states: list[dict], returned: list[set[str]], dropped: list[str]) -> list[set[str]]:
    """Each repository's dropped paths: ``<path>`` for the one repository that returned
    it, ``<url>::<path>`` for one of several that did. Raises ReturnError for a path no
    repository returned, or one several returned without naming which."""
    per, unknown, ambiguous = _scoped(states, returned, dropped)
    if unknown:
        raise ReturnError("these paths are not files the run returned: " + ", ".join(unknown[:_SHOWN]))
    if ambiguous:
        raise ReturnError("more than one repository of this run returned " + ", ".join(ambiguous[:_SHOWN])
                          + f": name the one you dropped it from as <url>{_SCOPE}<path>")
    return per


def _reviewed(states: list[dict], held: list[set[str]], reviewed: list[str]) -> list[set[str]]:
    """Each repository's person-only files the agent named reviewed, scoped as ``--dropped``
    is (``<path>``, or ``<url>::<path>`` for a file several repositories returned). Raises
    ReturnError when the names are not exactly the person-only files the run returned:
    one missing, one extra (``reviewed_refusal``), or one several returned unscoped."""
    per, unknown, ambiguous = _scoped(states, held, reviewed)
    if ambiguous:
        raise ReturnError("more than one repository of this run returned " + ", ".join(ambiguous[:_SHOWN])
                          + f": name each one you reviewed as <url>{_SCOPE}<path>")
    why = [w for w in [reviewed_refusal(sorted(h), sorted(n)) for h, n in zip(held, per)] if w]
    if unknown:
        why.append("--reviewed names files that are not person-only files the run returned: "
                   + ", ".join(unknown[:_SHOWN]) + " (name exactly the person-only files it returned)")
    if why:
        raise ReturnError("; ".join(why))
    return per


def _scoped(states: list[dict], returned: list[set[str]], names: list[str]
            ) -> tuple[list[set[str]], list[str], list[str]]:
    """*names* (``<path>`` or ``<url>::<path>``) matched to the repository whose set holds
    each: per repository the paths, the names none holds, the paths several hold unscoped."""
    per: list[set[str]] = [set() for _ in states]
    unknown, ambiguous = [], []
    for raw in names or []:
        d = str(raw or "")
        if not d:
            continue
        # scoped by a repository's url as its prefix (a path or a url may hold ``::``)
        scoped = [(i, d[len(s["url"]) + len(_SCOPE):]) for i, s in enumerate(states)
                  if d.startswith(s["url"] + _SCOPE) and d[len(s["url"]) + len(_SCOPE):] in returned[i]]
        hits = [i for i, _p in scoped] or [i for i, files in enumerate(returned) if d in files]
        path = scoped[0][1] if scoped else d
        if not hits:
            unknown.append(d)
        elif len(hits) > 1:
            ambiguous.append(path)
        else:
            per[hits[0]].add(path)
    return per, unknown, ambiguous


def _ancestor(repo: Path, a: str, b: str) -> bool:
    p = _git(repo, "merge-base", "--is-ancestor", a, b)
    if p.returncode not in (0, 1):
        raise ReturnError("git merge-base failed")
    return p.returncode == 0


def verify_hand_landing(states: list[dict], commits: list[str], dropped: list[str],
                        reviewed: Optional[list[str]] = None) -> list[dict[str, Any]]:
    """The commits the dispatching agent says landed a run's change by hand, after
    ``land`` answered a conflict (or a change larger than the review shows). *states* are
    the return-prepare states of the repositories still waiting to land (``prepare``:
    repo, branch, base, tip). Checked from git here, no model:

    - each named commit is in exactly one of those repositories, reachable from its
      prepared branch and not from its prepared base (made after the run started);
    - each makes at least one file the run returned there hold the run's whole change
      to it, which a parent of it did not (``base..tip``, read whole: the review's file list
      is capped; see ``_holds``), so a commit on the branch that only edits the same
      file (the one the conflict was with, say), or a later one that only keeps the
      landed lines, is not the run's landing;
    - for every returned file but those the agent names in *dropped* (left out on
      purpose, kept in the record: ``_drops``), one named commit leaves the file holding
      the run's whole change, so a commit unrelated to the run, or one that lands only
      part of it unsaid, cannot settle it; every repository needs a commit;
    - *reviewed* names exactly the person-only files the run returned (``person_only``,
      over the whole ``base..tip``, not the capped review; ``<url>::<path>`` as for
      *dropped*), checked before any commit is read, as the agent's ``land`` checks them
      (``reviewed_refusal``): the dispatcher lands those files only by saying it reviewed
      each one. Every person-only file the run returned is named, *dropped* or not: which
      commit on the branch carries a file's bytes (one not named, a resolution that
      changed a line) is not something git here can tell, so a dropped one may be on the
      branch all the same. Every caller is the agent's: the route refuses the person
      (whose own is the run card's Landed by hand, core/swarm_out_settle.set_manual_landed).

    Raises ReturnError naming what does not hold; returns per repository its url, key,
    the full commit ids, the dropped paths and the reviewed person-only files."""
    wanted: list[str] = []
    for c in commits or []:
        c = str(c or "").strip().lower()
        if not _COMMIT_ID_RE.fullmatch(c):
            raise ReturnError(f"not a commit id: {c[:20]!r} (7 to 64 hex characters)")
        if c not in wanted:
            wanted.append(c)
    if not wanted:
        raise ReturnError("name the commit(s) that landed the run's change on the branch (--commit)")
    if not states:
        raise ReturnError("no repository of this run waits to land")
    returned = [_changed(Path(s["repo"]), s["base"], s["tip"]) for s in states]
    drops = _drops(states, returned, dropped)
    held = [set(person_only(sorted(files))) for files in returned]
    try:
        named = _reviewed(states, held, list(reviewed or []))
    except ReturnError as e:
        where = [s["url"] for s, h in zip(states, held) if h]
        raise ReturnError((f"in {', '.join(where)}, " if where else "") + str(e)) from None
    per: list[list[str]] = [[] for _ in states]
    for c in wanted:
        hits, seen = [], set()
        for i, s in enumerate(states):
            repo, branch, base = Path(s["repo"]), s["branch"], s["base"]
            p = _git(repo, "rev-parse", "--verify", "--quiet", f"{c}^{{commit}}")
            full = p.stdout.decode().strip() if p.returncode == 0 else ""
            if not _SHA_RE.fullmatch(full):
                continue
            if not _ancestor(repo, full, branch):
                seen.add(f"{c[:12]} is not on {branch.replace('refs/heads/', '')} in {s['url']}: land it "
                         "there first (`scripts.session_worktree land`)")
                continue
            if _ancestor(repo, full, base):
                seen.add(f"{c[:12]} is older than the run's base {base[:12]} in {s['url']}: it was on "
                         f"{branch.replace('refs/heads/', '')} before the run started")
                continue
            hits.append((i, full))
        if not hits:
            raise ReturnError("; ".join(sorted(seen)) if seen else
                              f"{c[:12]} is not a commit in any repository this run brought commits to")
        if len(hits) > 1:
            raise ReturnError(f"{c[:12]} names a commit in more than one repository of this run: give more of its id")
        i, full = hits[0]
        if full not in per[i]:
            per[i].append(full)
    left = [s["url"] for s, shas in zip(states, per) if not shas]
    if left:
        raise ReturnError("no commit you named landed " + ", ".join(left)
                          + ": name the commit(s) on its branch that landed its change")
    out = []
    for s, shas, files, drop, rev in zip(states, per, returned, drops, named):
        if not files:
            raise ReturnError(f"the run's commits in {s['url']} change no file: there is nothing to land by hand")
        repo, carried, run = Path(s["repo"]), set(), {}
        for full in shas:
            parents = _out(repo, "rev-parse", f"{full}^@").split()
            # what the commit changes against any parent (a merge brings the run's files in
            # from one side)
            mine = set().union(*(_changed(repo, par, full) for par in parents)) & files
            if not mine:
                raise ReturnError(f"{full[:12]} changes none of the files the run returned in {s['url']}: "
                                  "it did not land this run")
            here, before = set(), set()
            for path in sorted(mine):
                if path not in run:
                    run[path] = _Run(repo, s["base"], s["tip"], path)
                if not _holds(repo, run[path], full, path):
                    continue
                # the commit that makes the file hold it (a parent did not: for a merge of
                # main into the run's side, main): a later commit that only keeps the
                # landed lines is not part of the landing
                if any(not _holds(repo, run[path], par, path) for par in parents):
                    here.add(path)
                else:
                    before.add(path)
            if not here and before:
                raise ReturnError(f"{', '.join(sorted(before)[:_SHOWN])} in {s['url']} already held the run's whole "
                                  f"change before {full[:12]}: name the commit that made it hold the change, or "
                                  "--dropped it when main already had those lines")
            if not here:
                raise ReturnError(f"{full[:12]} changes " + ", ".join(sorted(mine)[:_SHOWN]) + f" in {s['url']} "
                                  "but leaves none of them holding the run's whole change: it is not the run's "
                                  "landing (when one file landed over several commits, name the one that "
                                  "completed it)")
            carried |= here
        missing = sorted(files - carried - drop)
        if missing:
            more = f" and {len(missing) - _SHOWN} more" if len(missing) > _SHOWN else ""
            raise ReturnError(f"no commit you named leaves the run's whole change in files it returned in "
                              f"{s['url']}: " + ", ".join(missing[:_SHOWN]) + more + "; name the commits that "
                              "land them, or --dropped <path> for each you left out on purpose")
        out.append({"url": s["url"], "key": s["key"], "commits": shas, "dropped": sorted(drop),
                    "reviewed": sorted(rev)})
    return out


def _patch_id(repo: Path, a: str, b: str) -> Optional[str]:
    """The stable patch id of the change from ``a`` to ``b`` (None: no change)."""
    diff = _git(repo, *_SAFE, "diff", "--no-ext-diff", "--no-textconv", "--binary", a, b, check=True).stdout
    if not diff.strip():
        return None
    try:
        p = subprocess.run(["git", "patch-id", "--stable"], cwd=str(repo), input=diff,  # lifetime: a short local git command; starts no long-lived children
                           capture_output=True, timeout=GIT_TIMEOUT_S, check=False)
    except (OSError, subprocess.SubprocessError) as exc:
        raise ReturnError(f"git could not run ({type(exc).__name__})") from None
    out = p.stdout.decode("utf-8", "replace").split()
    return out[0] if out else None


def undo_of(state: dict) -> Optional[str]:
    """How a landed take-back *state* is undone, one rule for ``verify_revert`` and the
    run's record (core/swarm_out_record ``_landed``): None, a range to check a revert
    against (a landing commit, or ``already_on`` with ``undo_from``); ``none``, nothing of
    the run's to undo; ``unmatchable``, any other ``already_on`` (no one range is the
    run's alone, or the reason was not recorded)."""
    on = state.get("already_on")
    if not isinstance(on, dict) or isinstance(on.get("undo_from"), str):
        return None
    return "none" if on.get("undo") == "none" else "unmatchable"


def verify_revert(dispatch_id: str, commits: list[str]) -> list[dict[str, str]]:
    """The commits the dispatching agent says undo this run's landing (design
    2026-11-02-hive-run-decision-record §1): every landed repository has exactly one of
    them, it is on the branch the landing went to, and its change is the exact reverse
    of the landed commit's (the same stable patch id as landed→landed^; for a landing
    that found its tip on the branch already, ``already_on``, the reverse of its
    ``undo_from``..tip, one revert commit for the whole range; one whose ``undo`` is
    ``none`` has nothing to undo and is skipped; any landing without ``undo_from`` that is
    not ``none`` refuses the whole revert, naming its repository, since no one commit can
    be checked against it). Raises
    ReturnError naming what does not hold; returns the pairs it matched."""
    d = _state_dir(dispatch_id)
    landed = []
    for f in sorted(d.glob("*.json")):
        st = load(dispatch_id, f.stem) or {}
        if st.get("status") == "landed" and st.get("landed"):
            landed.append(st)
    if not landed:
        raise ReturnError("nothing of this run is landed here")
    wanted = [c.strip() for c in commits or [] if isinstance(c, str) and c.strip()]
    if not wanted:
        raise ReturnError("name the commit that undoes the landing (--commit)")
    stuck = [st for st in landed if undo_of(st) == "unmatchable"]
    if stuck:
        raise ReturnError(f"the landing in {stuck[0].get('url') or 'a repository'} was on the branch before it "
                          "landed and its commits are not one range of the run's own (its bundle builds on more "
                          "than one commit: it merged other work; or the bundle is not kept here), so no commit "
                          "can be checked against it: revert it by hand")
    # found on the branch with nothing of the run's after where the bundle builds on
    landed = [st for st in landed if undo_of(st) is None]
    if not landed:
        raise ReturnError("nothing of this run's landing is here to undo: its commits were on the branch "
                          "before it landed, with none of its own after them")
    matched, used = [], set()
    for st in landed:
        repo, branch, commit = Path(st["repo"]), st.get("branch") or "HEAD", st["landed"]
        on = st.get("already_on")
        # landed with no commit of its own: the change is undo_from..tip (the landed tip)
        target = _patch_id(repo, commit, on["undo_from"] if isinstance(on, dict) else f"{commit}^")
        hit = None
        for c in wanted:
            if c in used:
                continue
            p = _git(repo, "rev-parse", "--verify", "--quiet", f"{c}^{{commit}}")
            full = p.stdout.decode().strip() if p.returncode == 0 else ""
            if not full:
                continue
            if _git(repo, "merge-base", "--is-ancestor", full, branch).returncode != 0:
                continue
            if _patch_id(repo, f"{full}^", full) == target:
                hit = (c, full)
                break
        if hit is None:
            how = (f"one commit that reverses {on['undo_from'][:12]}..{commit[:12]} exactly: it landed with no "
                   f"commit of its own (git revert --no-commit {on['undo_from'][:12]}..{commit[:12]}, then commit)"
                   if isinstance(on, dict) else "it must be on that branch and reverse it exactly")
            raise ReturnError(f"no commit you named undoes the landing {commit[:12]} on "
                              f"{branch.rsplit('/', 1)[-1]} ({how})")
        used.add(hit[0])
        matched.append({"landed": commit, "revert": hit[1]})
    extra = [c for c in wanted if c not in used]
    if extra:
        raise ReturnError("these commits undo nothing this run landed: " + ", ".join(x[:12] for x in extra))
    return matched
