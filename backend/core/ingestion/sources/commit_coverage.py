"""Which commits a SwarmAI session or a Hive run on this machine already covers (S4).

A commit made inside a SwarmAI session is reviewed with its whole context by that
session's after-session review (S7: every session is reviewed), or, made in a turn that
drove a pipeline run the session created, by that run's REFLECT report (S3), which S7
leaves that turn to (``run_coverage``); a Hive run dispatched
under a Project Agent sends its sessions' and runs' lessons back to the Brain (S6,
``core/hive_lessons``); a commit a pipeline run landed is excluded by its run audit
(``s4_code.landed_commit_shas``). Extracting such a commit again from its diff only adds
a second, context-free copy of the same work to the DDD, so S4 leaves it out before any
model call. Everything here is read from git and the Swarm Out dispatch log, never from
a model:

- **session** — the commit's trailers carry the Swarm attribution line every SwarmAI
  session's CLI is told to write (``prompt_builder.SWARM_ATTRIBUTION``), AND this
  repository's reflog shows it was made here: the new id of a ``commit`` entry (also an
  amend, initial or merge commit) or of a rebase step (pick, reword, edit, squash, fixup,
  or continue after a conflict: ``pull --rebase`` rewrites a session's own commits this
  way), or it lies in the range
  of a landing stamp a SwarmAI session wrote (``session_landings.stamp``: a session
  worktree's branch and its reflog are deleted once it lands, so the stamp is what
  remains), less what a remote-tracking ref had fetched by then (a worktree that pulled
  before landing brings others' commits into the range). The trailer alone is not enough: a collaborator's commit pulled into the
  repository carries it too, and was reviewed into their Brain, not this one (pull,
  fetch, merge and cherry-pick entries never count).
- **hive** — the commit carries a ``Hive-Dispatch`` trailer (``hive_return.dispatch_trailer``)
  naming a dispatch this machine logged under the Project Agent of the commit's own Brain
  (the project S4 extracts for): its lessons come back there. A dispatch with no Project
  Agent, one for another Brain, or one this machine never made, is not covered.

Anything that cannot be read (not a git checkout, a git call that fails or times out, an
unreadable dispatch log) covers nothing: S4 then extracts the commit as it always did.

Public: ``covered``.
"""
from __future__ import annotations

import logging
import os
import re
import subprocess
from pathlib import Path
from typing import Iterable

logger = logging.getLogger(__name__)

GIT_TIMEOUT_S = 30
_ENV = {**os.environ, "GIT_OPTIONAL_LOCKS": "0", "LC_ALL": "C"}
_SHA = re.compile(r"[0-9a-f]{40}")
# fields, values and records are separated by control characters git writes for us
# (\x1f, \x1e, NUL); records are split on NUL only: str.splitlines() also breaks on
# \x1c-\x1e, which would cut a commit with two trailer values in half
_US, _RS, _END = "\x1f", "\x1e", "\x00"
# the action of a reflog entry that made the commit it points to: `git commit` (its
# variants in parentheses) or one step of a rebase that rewrote a local commit
_MADE_HERE = re.compile(
    r"^(?:commit(?: \((?:amend|initial|merge)\))?"
    r"|(?:[a-z -]*rebase(?: -i| -m)?) \((?:pick|reword|edit|squash|fixup|continue)\)):")


def _git(repo: Path, *args: str, stdin: str | None = None) -> str | None:
    """stdout of one git call in *repo*, or None when it fails or times out."""
    try:
        done = subprocess.run(["git", *args], cwd=repo, input=stdin, capture_output=True,
                              text=True, timeout=GIT_TIMEOUT_S, env=_ENV, check=False)
    except (OSError, subprocess.SubprocessError) as exc:
        logger.info("commit_coverage: git %s failed in %s (%s)", args[0], repo,
                    type(exc).__name__)
        return None
    return done.stdout if done.returncode == 0 else None


def _attribution() -> str:
    """The value of the Swarm attribution trailer (``Swarm <swarm@swarmai.dev>``)."""
    from core.prompt_builder import SWARM_ATTRIBUTION
    return SWARM_ATTRIBUTION["commit"].split(":", 1)[1].strip()


def _trailers(repo: Path, shas: list[str]) -> dict[str, tuple[set[str], set[str], int]] | None:
    """{sha: (co-authors, Hive dispatch ids, committer time)} of *shas*, or None."""
    fmt = _US.join(("%H", "%ct",
                    f"%(trailers:key=Co-Authored-By,valueonly,separator=%x1e)",
                    f"%(trailers:key=Hive-Dispatch,valueonly,separator=%x1e)")) + "%x00"
    out = _git(repo, "log", "--no-walk=unsorted", "--stdin", f"--format={fmt}",
               stdin="".join(f"{sha}\n" for sha in shas))
    if out is None:
        return None
    rows: dict[str, tuple[set[str], set[str], int]] = {}
    for record in out.split(_END):
        parts = record.strip("\n").split(_US)
        if len(parts) != 4 or not _SHA.fullmatch(parts[0]):
            continue
        authors = {v.strip() for v in parts[2].split(_RS) if v.strip()}
        dispatches = {v.strip() for v in parts[3].split(_RS) if v.strip()}
        rows[parts[0]] = (authors, dispatches, int(parts[1]) if parts[1].isdigit() else 0)
    return rows


def _made_here(repo: Path, since: int) -> set[str] | None:
    """Ids this repository's reflogs show were made here: by a commit or rebase entry,
    or inside the range of a SwarmAI session's landing stamp recorded at or after
    *since* (a landing comes after the commits it lands), less the commits a
    remote-tracking ref already held when that landing was made. None when unreadable."""
    from core.session_landings import _STAMP
    out = _git(repo, "log", "-g", "--all", "--date=unix",
               f"--format=%H{_US}%gD{_US}%gs%x00")
    if out is None:
        return None
    made: set[str] = set()
    ranges: set[tuple[str, str, int | None]] = set()
    fetched: list[tuple[int, str]] = []     # (when, tip) of every remote-tracking update
    for record in out.split(_END):
        parts = record.strip("\n").split(_US, 2)
        if len(parts) != 3 or not _SHA.fullmatch(parts[0]):
            continue
        new, selector, subject = parts
        when_text = selector.rsplit("@{", 1)[-1].rstrip("}")
        when = int(when_text) if when_text.isdigit() else None
        if selector.startswith("refs/remotes/"):
            fetched.append((when if when is not None else 0, new))
            continue
        if _MADE_HERE.match(subject):
            made.add(new)
            continue
        stamp = _STAMP.match(subject)
        if stamp and (when is None or when >= since):
            ranges.add((stamp.group(4), new, when))
    for onto, new, when in ranges:
        before = {tip for at, tip in fetched if when is not None and at <= when}
        landed = _git(repo, "rev-list", "--stdin",
                      stdin="".join([f"{onto}..{new}\n", *(f"^{tip}\n" for tip in sorted(before))]))
        if landed is not None:
            made.update(sha for sha in landed.split() if _SHA.fullmatch(sha))
    return made


def _project_agent_dispatches() -> dict[str, str]:
    """{dispatch id: Brain} of the dispatches this machine logged under a Project Agent
    (their lessons return to that Brain: ``hive_lessons._agent_of``); empty when the log
    cannot be read."""
    try:
        from core import hive_lessons, swarm_out
        return dict(got for row in swarm_out._read_log()
                    if (got := hive_lessons._agent_of(row)) is not None)
    except Exception as exc:  # noqa: BLE001 - an unreadable log covers nothing
        logger.info("commit_coverage: dispatch log unreadable (%s)", type(exc).__name__)
        return {}


def covered(repository: str | os.PathLike[str], shas: Iterable[str],
            project: str | None = None) -> dict[str, str]:
    """{sha: "session" | "hive"} for the commits of *repository* among *shas* that a
    SwarmAI session or a Project Agent Hive run on this machine already covers; every
    other commit (and every commit, when the repository cannot be read) is absent.
    *project*: the Brain S4 extracts for; a Hive landing covers it only when its
    dispatch's lessons return to that Brain (any Brain when None)."""
    wanted = list(dict.fromkeys(s for s in shas if _SHA.fullmatch(str(s))))
    repo = Path(repository)
    if not wanted or not repo.is_dir():
        return {}
    rows = _trailers(repo, wanted)
    if not rows:
        return {}
    out: dict[str, str] = {}
    hive = [sha for sha, (_a, dispatches, _t) in rows.items() if dispatches]
    if hive:
        agents = _project_agent_dispatches()
        out.update({sha: "hive" for sha in hive
                    if any(d in agents and project in (None, agents[d]) for d in rows[sha][1])})
    swarm = _attribution()
    signed = [sha for sha, (authors, _d, _t) in rows.items()
              if sha not in out and swarm in authors]
    if signed:
        made = _made_here(repo, since=min(rows[sha][2] for sha in signed))
        out.update({sha: "session" for sha in signed if made and sha in made})
    return out
