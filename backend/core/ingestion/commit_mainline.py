"""When a registered commit was made, and whether the team's main branch has it.

A merged commit may correct a machine-written entry whoever made it (design
2026-12-25-ddd-refresh-corrects-entries §7: it passed the repository's own permissions and
review), so "merged" has to be true of the remote, never of this machine: a local branch,
or a branch the person has checked out, says nothing. The main branch is the default branch
of the team's remote (``_team_remote``), as the remote names it (``ls-remote --symref``), else as this clone
recorded it (``refs/remotes/<remote>/HEAD``); a commit is on it when the remote-tracking ref,
fetched just before, reaches it. A repository with no remote has no commit on one. When the
main branch cannot be told, no commit counts as on it (nothing is corrected on a guess), and
none is recorded as off it either (``Untold``): it is asked again.

A commit's time is its committer's (when it was made or rebased into place), never later
than when it was first read here: a clock set ahead cannot make an old commit the newest.

``refresh`` reads git and records both in ``commit_mainline`` (one row per evidence root); the
pipeline worker only reads that table (``facts``), so judging a unit never runs git.

Public: ``CommitFact``, ``Untold``, ``main_ref``, ``refresh``, ``facts``, ``when``.
"""
from __future__ import annotations

import json
import logging
import re
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, Mapping

logger = logging.getLogger(__name__)

#: seconds a remote has to name its main branch, and to bring this clone up to it
ANSWER_S = 10.0
FETCH_S = 120.0
#: nobody is there to answer a password dialog
_NO_DIALOG = {"GIT_ASKPASS": "", "SSH_ASKPASS_REQUIRE": "never"}
_SHA = re.compile(r"[0-9a-f]{40}(?:[0-9a-f]{24})?")


@dataclass(frozen=True)
class CommitFact:
    root_id: str
    repository: str
    sha: str
    at: datetime           # when it was made, never later than when it was read
    on_main: bool
    own: bool              # the person's own work (commit_origin)


def when(value) -> datetime | None:
    """An ISO time as an aware UTC datetime; None when it is none."""
    try:
        at = datetime.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None
    return at.replace(tzinfo=timezone.utc) if at.tzinfo is None else at.astimezone(timezone.utc)


class Untold(OSError):
    """Whether the main branch has a commit could not be found out this time (a remote that
    names no main branch and does not answer, a git call that failed). Not a "no": what was
    recorded before stays, and the caller asks again later."""


def _team_remote(repo: Path) -> str | None:
    """The remote whose main branch is the team's; None when the repository has none. Never
    the one the checked-out branch follows: a person who looks at someone's fork has a branch
    of that fork checked out, and its main branch passed nobody's review. With several
    remotes it is ``upstream`` (what a fork was made from), else ``origin`` (what was cloned);
    with neither it cannot be told (``Untold``)."""
    from core import upstream_start as us
    rc, out = us._git(repo, "remote")
    if rc != 0:
        raise Untold(f"git could not list the remotes of {repo.name}")
    remotes = [name for name in out.split() if us.remote_url(repo, name)]
    if len(remotes) <= 1:
        return remotes[0] if remotes else None
    for name in ("upstream", "origin"):
        if name in remotes:
            return name
    raise Untold(f"{repo.name} has several remotes and none is named upstream or origin")


def main_ref(repo: Path, *, fetch: bool = True, known: str | None = None) -> str | None:
    """The remote-tracking ref of *repo*'s main branch (module doc), brought up to date when
    *fetch* and the remote can be reached. None: the repository has no remote, so no main
    branch but its own. *known*: the ref found at an earlier time, used when the remote does
    not say. Raises ``Untold`` when there is a remote and its main branch is not known or
    not here."""
    from core import upstream_start as us
    remote = _team_remote(repo)
    if remote is None:
        return None
    prefix = f"refs/remotes/{remote}/"
    name = us.default_branch(repo, remote, ANSWER_S, _NO_DIALOG) if fetch else None
    if name is None:
        name = us.recorded_default_branch(repo, remote)
    if name is None and known and known.startswith(prefix):
        name = known[len(prefix):]
    if name is None:
        raise Untold(f"the main branch of {repo.name}'s remote {remote} could not be told")
    ref = prefix + name
    if fetch:
        why = us.fetch_error(repo, {"remote": remote, "branch": name, "ref": ref}, FETCH_S, _NO_DIALOG)
        if why:       # what was fetched last is still what the remote had
            logger.info("commit mainline: %s not fetched (%s)", repo, why)
    if not us._rev(repo, ref):
        raise Untold(f"{ref} of {repo.name} is not here and could not be fetched")
    return ref


def _times(repo: Path, shas: list[str]) -> dict[str, datetime]:
    """{sha: committer time} of the commits *repo* has."""
    from .sources.commit_coverage import _git
    if not shas:
        return {}
    out = _git(repo, "log", "--no-walk=unsorted", "--ignore-missing", "--stdin", "--format=%H %ct",
               stdin="".join(f"{s}\n" for s in shas))
    if out is None:
        raise Untold(f"git could not read the commits of {repo.name}")
    found: dict[str, datetime] = {}
    for line in out.splitlines():
        sha, _, stamp = line.partition(" ")
        try:
            found[sha] = datetime.fromtimestamp(int(stamp), timezone.utc)
        except (ValueError, OverflowError, OSError):
            continue
    return found


def _on(repo: Path, ref: str, shas: Iterable[str]) -> set[str]:
    """Those of *shas* (commits *repo* has) that *ref* reaches."""
    from .sources.commit_coverage import _git
    shas = list(shas)
    if not shas:
        return set()
    beyond = _git(repo, "rev-list", "--stdin", stdin="".join(f"{s}\n" for s in shas) + f"^{ref}\n")
    if beyond is None:
        raise Untold(f"git could not compare the commits of {repo.name} with {ref}")
    return set(shas) - set(beyond.split())


def refresh(conn: sqlite3.Connection, repo: Path, roots: Mapping[str, Mapping[str, str]], *,
            fetch: bool = True) -> dict[str, tuple[datetime, bool]]:
    """Read from git, and record, the time and the main branch of the commits *roots*
    (``{sha: {root id: when it was read}}``) of *repo*. ``{sha: (time, on main)}`` of those the
    repository has; one it does not have (any more) loses its claim to the main branch.
    Raises ``Untold``, with nothing recorded, when git or the remote gave no answer."""
    shas = [s for s in roots if _SHA.fullmatch(s)]
    times = _times(repo, shas)
    ids = [root for sha in shas for root in roots[sha]]
    known = conn.execute(
        "SELECT on_ref FROM commit_mainline WHERE on_ref IS NOT NULL AND root_id IN "
        "(SELECT value FROM json_each(?)) ORDER BY checked_at DESC LIMIT 1", (json.dumps(ids),)).fetchone()
    ref = main_ref(repo, fetch=fetch, known=known[0] if known else None) if times else None
    merged = _on(repo, ref, times) if ref else set()
    now = datetime.now(timezone.utc)
    out: dict[str, tuple[datetime, bool]] = {}
    rows = []
    for sha in shas:
        read = min((t for t in map(when, roots[sha].values()) if t), default=now)
        at = min(times[sha], read) if sha in times else None
        if at is not None:
            out[sha] = (at, sha in merged)
            rows += [(root, at.isoformat(), ref if sha in merged else None, now.isoformat())
                     for root in roots[sha]]
    conn.execute("BEGIN IMMEDIATE")
    try:
        conn.executemany(
            "INSERT INTO commit_mainline(root_id,committed_at,on_ref,checked_at) VALUES(?,?,?,?) "
            "ON CONFLICT(root_id) DO UPDATE SET committed_at=excluded.committed_at,"
            "on_ref=excluded.on_ref,checked_at=excluded.checked_at", rows)
        gone = [root for sha in shas if sha not in out for root in roots[sha]]
        conn.executemany("UPDATE commit_mainline SET on_ref=NULL, checked_at=? WHERE root_id=?",
                         [(now.isoformat(), root) for root in gone])
        conn.execute("COMMIT")
    except BaseException:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    return out


def facts(conn: sqlite3.Connection, root_ids: Iterable[str]) -> list[CommitFact]:
    """What is recorded of the bound repositories' commits among *root_ids*, from the store
    alone. One nothing was recorded for is on no main branch, at the time it was read."""
    from .commit_origin import own_roots, split_locator
    ids = [str(r) for r in dict.fromkeys(root_ids)]
    if not ids:
        return []
    marks = ",".join("?" * len(ids))
    rows = conn.execute(
        "SELECT r.root_id, r.locator, r.observed_at, m.committed_at, m.on_ref FROM evidence_roots r "
        "LEFT JOIN commit_mainline m ON m.root_id = r.root_id "
        f"WHERE r.root_kind='commit' AND r.root_id IN ({marks})", ids).fetchall()
    own = own_roots(conn, [r[0] for r in rows])
    out = []
    for root_id, locator, observed, committed, on_ref in rows:
        parts = split_locator(str(locator))
        at = when(committed) or when(observed)
        if parts and at:
            out.append(CommitFact(str(root_id), parts[0], parts[1], at, bool(on_ref), root_id in own))
    return out
