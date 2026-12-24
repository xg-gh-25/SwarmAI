"""What an internal id in an assistant's reply stands for: its kind and its title.

A reply names work by id (``so_…``, ``pl_…``, ``run_…``, a dispatch's ``source_ref``, a
commit hash); the chat shows the title and keeps the id in the tooltip
(desktop ``pages/chat/components/RefName.tsx``). This module only reads, through the
records' own readers: no store and no index of its own.

- ``so_<hex>``: the dispatch log's row (``core/swarm_out._read_log``: every dispatch ever
  sent, settled ones too), with its stage from the last runs snapshot when there is one
  (never refreshed for this).
- ``pl_<hex>``: the plan file (``core/swarm_out_plans.load``), with the session that
  answers for it.
- ``run_<hex>``: the first line of the pipeline run's requirement (``core/run_index``:
  every run, not only the recent ones the list shows; ``listed`` says whether it is there).
- a dispatch's ``source_ref``, compared exactly, whatever it names: the newest dispatch
  that carries it. An id with a record of its own is that record, also when another
  dispatch names it as its ``source_ref``.
- a commit hash (7-40 hex): its subject and repository, from the checkouts the Brains bind
  (``core/repo_changes.allowed_roots``). One ``git log`` per repository for all the hashes
  of a call, and none when a call names no hash. A hash two repositories give different
  subjects for is ambiguous and left out; a repository that does not answer in time is
  read as not having it.

An id that is unknown, ambiguous or malformed is absent from the answer. Blocking (files,
git): call ``lookup`` off the event loop.

Public: ``MAX_IDS``, ``lookup``.
"""
from __future__ import annotations

import logging
import os
import re
import subprocess
import time
from typing import Any, Iterable, Optional

logger = logging.getLogger(__name__)

#: ids one call may ask for
MAX_IDS = 50
#: a title's longest shown length: a commit subject or a requirement can be any text
MAX_TITLE_CHARS = 500
#: one git call's time, and all of a call's git calls together
GIT_TIMEOUT_S = 5.0
GIT_BUDGET_S = 8.0

_RUN = re.compile(r"run_[0-9a-f]{6,40}")
_COMMIT = re.compile(r"[0-9a-fA-F]{7,40}")


def _first_line(text: Any) -> str:
    """The first line of *text* that says something, its whitespace collapsed; one longer
    than ``MAX_TITLE_CHARS`` ends in ``…`` there."""
    if not isinstance(text, str):
        return ""
    line = next((line for raw in text.splitlines() if (line := " ".join(raw.split()))), "")
    return line if len(line) <= MAX_TITLE_CHARS else line[:MAX_TITLE_CHARS].rstrip() + "…"


def _dispatches(ids: "set[str]") -> "tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]]]":
    """The entries of *ids* that are a dispatch's id, and of those that are, exactly, a
    dispatch's ``source_ref``."""
    from core import swarm_out
    try:
        rows = swarm_out._read_log()
    except (OSError, ValueError) as e:
        logger.warning("ref_names: dispatch log unreadable (%s)", type(e).__name__)
        return {}, {}
    own: dict[str, dict[str, Any]] = {}
    named: dict[str, dict[str, Any]] = {}
    for row in rows:                       # oldest first: a later dispatch of one source_ref wins
        for found, key in ((own, row.get("dispatch_id")), (named, row.get("source_ref"))):
            if isinstance(key, str) and key in ids:
                found[key] = row
    snap = swarm_out.snapshot() if own or named else None
    live = {r.get("dispatch_id"): r for r in (snap or {}).get("runs") or [] if isinstance(r, dict)}

    def entry(row: dict[str, Any]) -> dict[str, Any]:
        out = {"kind": "dispatch", "title": _first_line(row.get("title")), "dispatch_id": row["dispatch_id"]}
        now = live.get(row["dispatch_id"]) or {}
        if isinstance(now.get("stage"), str):
            out["state"] = now["stage"]
            if isinstance(now.get("why"), str):
                out["why"] = now["why"]
        return out
    entries = ({key: e for key, row in found.items() if (e := entry(row))["title"]} for found in (own, named))
    return next(entries), next(entries)


def _plan(plan_id: str) -> Optional[dict[str, Any]]:
    from core import swarm_out_plans
    doc = swarm_out_plans.load(plan_id)
    title = _first_line((doc or {}).get("title"))
    if not doc or not title:
        return None
    entry = {"kind": "plan", "title": title}
    owner = swarm_out_plans.owner(doc)
    if owner:
        entry["owner"] = owner
    return entry


def _runs(ids: "set[str]") -> dict[str, dict[str, Any]]:
    from config import get_swarmws
    from core import pipeline_metrics, run_index
    out: dict[str, dict[str, Any]] = {}
    seen: set[str] = set()
    since = time.time() - run_index.RUN_WINDOW_DAYS * 86400
    for r in run_index.runs(get_swarmws()):
        run_id = r.path.parent.name        # the directory names the run, never the file's own id
        if run_id not in ids:
            continue
        if run_id in seen:                 # two projects hold a run of this id
            out.pop(run_id, None)
            continue
        seen.add(run_id)
        title = _first_line(r.data.get("requirement"))
        if title:
            out[run_id] = {"kind": "run", "title": title, "state": pipeline_metrics.display_status(r.data),
                           "listed": r.mtime >= since and pipeline_metrics.is_v1(run_id)}
    return out


def _subjects(root: str, hashes: "list[str]", timeout: float) -> "list[tuple[str, str]]":
    """(full hash, subject) of each of *hashes* that names one commit in *root*. One git
    process; a hash it does not know, or that is short for several objects, is skipped."""
    cmd = ["git", "-c", "core.fsmonitor=false", "-c", "log.showSignature=false", "-C", root,
           # the subject cut by git itself: one can be as long as its writer likes
           "log", "--no-walk=unsorted", "--ignore-missing", "-z", f"--format=%H%x09%<({MAX_TITLE_CHARS + 3},trunc)%s",
           *(f"{h}^{{commit}}" for h in hashes), "--"]
    try:
        done = subprocess.run(cmd, capture_output=True, timeout=timeout, check=False,  # lifetime: one short local git read; fsmonitor and signature checks off, so it starts no helper
                              env={**os.environ, "GIT_OPTIONAL_LOCKS": "0", "GIT_TERMINAL_PROMPT": "0",
                                   # a partial clone asked for a commit it lacks must not fetch it
                                   # (nor run the transport its config names); a git too old for
                                   # the first variable is allowed no protocol at all
                                   "GIT_NO_LAZY_FETCH": "1", "GIT_ALLOW_PROTOCOL": ""})
    except (OSError, subprocess.SubprocessError) as e:
        logger.info("ref_names: %s did not answer (%s)", os.path.basename(root), type(e).__name__)
        return []
    if done.returncode != 0:
        return []
    pairs = (rec.partition("\t") for rec in done.stdout.decode("utf-8", "replace").split("\0") if rec)
    return [(sha.strip(), subject) for sha, _, subject in pairs]


def _commits(ids: "list[str]") -> dict[str, dict[str, Any]]:
    from core import repo_changes
    found: dict[str, dict[str, Any]] = {}
    ambiguous: set[str] = set()
    end = time.monotonic() + GIT_BUDGET_S
    for root, name in repo_changes.allowed_roots().items():
        left = end - time.monotonic()
        if left <= 0:
            logger.info("ref_names: out of time, some repositories were not read")
            break
        got = _subjects(root, ids, min(left, GIT_TIMEOUT_S))
        for h in ids:
            # by prefix: a branch or tag named like a hash resolves to another commit
            subjects = {_first_line(s) for sha, s in got if sha.startswith(h.lower())} - {""}
            if not subjects:
                continue
            title = subjects.pop()
            if subjects or (h in found and found[h]["title"] != title):
                ambiguous.add(h)
            found.setdefault(h, {"kind": "commit", "title": title, "repo": name})
    return {h: e for h, e in found.items() if h not in ambiguous}


def lookup(ids: Iterable[str]) -> dict[str, dict[str, Any]]:
    """``{id: {kind, title, ...}}`` for each of *ids* it knows (module docstring)."""
    from core import source_ref, swarm_out_plans
    asked = [i for i in dict.fromkeys(ids) if isinstance(i, str) and 0 < len(i) <= source_ref.MAX_CHARS]
    if not asked:
        return {}
    out, named = _dispatches(set(asked))
    for i in asked:
        if swarm_out_plans.valid_id(i) and (entry := _plan(i)):
            out[i] = entry
    if runs := {i for i in asked if _RUN.fullmatch(i)}:
        out.update(_runs(runs))
    if commits := [i for i in asked if _COMMIT.fullmatch(i)]:
        out.update(_commits(commits))
    return {**named, **out}                # an id's own record before a dispatch that names it
