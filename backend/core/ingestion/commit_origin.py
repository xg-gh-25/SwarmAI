"""Whose a bound repository's commit is, decided once from the commit itself (S4).

S4 registers each commit of a bound repository that no session or run here covers as a
``commit`` evidence root ``repo:<repository>:<sha>`` (``sources/s4_code``). Whether a unit
citing such a root cites own work (``provenance.lineage_third_party``) depends on who made
the commit:

- ``own``: its author email is the repository's configured ``git config user.email`` (the
  person, by their own git identity); or it carries the product's attribution identity
  (Swarm: the email of ``prompt_builder.SWARM_ATTRIBUTION["commit"]``, as its author or a
  ``Co-Authored-By`` trailer) AND a ``Hive-Dispatch`` trailer naming a dispatch this
  machine logged (``swarm_out``'s dispatch log: the person's own Hive work, which commits
  as Swarm);
- ``unknown``: anyone else's. The attribution identity alone is one of these: it is the
  same for every SwarmAI user, so a teammate's SwarmAI commit in a shared repository
  carries it too (``commit_coverage`` needs this machine's reflog beside it for the same
  reason).

The person's git identity is the evidence the person chose, and git does not
authenticate it: a commit someone authored under the person's email, merged into a bound
repository, counts as the person's. Requiring this machine's reflog instead would drop
the person's commits made on their other machines; a unit built from such a commit still
passes CDF's own checks (``provenance.check_unit``: injection patterns, secrets).

It is decided from git, with the repository's configured identity as it is at that
moment: when S4 registers the root, or, for a root registered before this was recorded,
when the backfill decides it. It is kept in the ``commit_origin`` table keyed by the root
id (``evidence_roots`` is immutable: its rows and their trust are never changed). Reading
it (``own_roots``) is one query of this table, never git: the read runs for every unit
the pipeline worker judges. A repository or a commit that cannot be read records nothing,
so its root stays of unknown origin; the first decision recorded for a root is kept.

``backfill`` gives the roots registered before this was recorded their row, by the same
decision, once (``provenance_backlog`` runs it before re-deriving the bases); a git call
that failed in a checkout is tried again at its next passes, up to ``MAX_TRIES``.
``assumed`` lets a dry run read what the backfill would record, without writing it.

Public: ``decide``, ``record``, ``backfill``, ``own_roots``, ``assumed``, ``ensure_table``,
``ORIGINS``, ``PER_PASS``, ``MAX_TRIES``.
"""
from __future__ import annotations

import contextlib
import contextvars
import logging
import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Iterator, Literal, Mapping

logger = logging.getLogger(__name__)

TABLE_DDL = """
CREATE TABLE IF NOT EXISTS commit_origin (
  root_id TEXT PRIMARY KEY,
  origin TEXT NOT NULL CHECK (origin IN ('own','unknown')),
  reason TEXT NOT NULL,
  at TEXT NOT NULL
);
"""
Origin = Literal["own", "unknown"]
ORIGINS: tuple[Origin, ...] = ("own", "unknown")
#: why a commit is own work, or why it is not told
CONFIGURED_IDENTITY = "configured_identity"     # authored by the repository's user.email
OWN_DISPATCH = "own_dispatch"                   # Swarm's, for a dispatch this machine logged
ATTRIBUTION_ONLY = "attribution_only"           # Swarm's, for whom cannot be told
OTHER_AUTHOR = "other_author"
#: roots a backfill pass decides
PER_PASS = 500
#: passes a root whose git call failed in a checkout is tried at
MAX_TRIES = 3
#: the locator prefix S4 registers a bound repository's commit under
PREFIX = "repo:"

_SHA = re.compile(r"[0-9a-f]{40}(?:[0-9a-f]{24})?")
_EMAIL = re.compile(r"<([^<>\s]+)>")
# fields, values and records are separated by control characters git writes for us
_US, _RS, _END = "\x1f", "\x1e", "\x00"
_ASSUMED: contextvars.ContextVar[Mapping[str, str] | None] = contextvars.ContextVar(
    "commit_origin_assumed", default=None)


def ensure_table(conn: sqlite3.Connection) -> None:
    conn.executescript(TABLE_DDL)


def _table(conn: sqlite3.Connection) -> bool:
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='commit_origin'"
                        ).fetchone() is not None


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _email(value: str) -> str:
    """The email of a ``Name <email>`` value (lowercased), or the value itself when it is
    a bare email; "" when it holds none."""
    found = _EMAIL.search(value or "")
    text = found.group(1) if found else (value or "").strip()
    return text.lower() if "@" in text else ""


def attribution_email() -> str:
    """The email of the product's attribution identity, from the one constant the CLI
    is told to sign commits with (``prompt_builder.SWARM_ATTRIBUTION``)."""
    from core.prompt_builder import SWARM_ATTRIBUTION
    return _email(SWARM_ATTRIBUTION["commit"].split(":", 1)[-1])


def split_locator(locator: str) -> tuple[str, str] | None:
    """(repository, sha) of an S4 commit root's locator ``repo:<repository>:<sha>``."""
    if not locator.startswith(PREFIX):
        return None
    repository, separator, sha = locator[len(PREFIX):].rpartition(":")
    return (repository, sha) if separator and repository and sha else None


def _logged_dispatches() -> set[str]:
    """The dispatch ids this machine's Swarm Out log holds; empty when it cannot be read
    (a commit naming one then cannot be told)."""
    try:
        from core import swarm_out
        return {str(row["dispatch_id"]) for row in swarm_out._read_log()}
    except Exception as exc:  # noqa: BLE001 -- an unreadable log names no dispatch
        logger.info("commit origin: dispatch log unreadable (%s)", type(exc).__name__)
        return set()


def decide(repository: str | Path, shas: Iterable[str]) -> dict[str, tuple[Origin, str]] | None:
    """{sha: (origin, reason)} of the commits *shas* of *repository* (module doc), each
    read from git once. A sha git does not know is absent. None when the repository
    cannot be read (not a directory, not a git checkout, a git call that fails or times
    out): nothing is decided."""
    from .sources.commit_coverage import _git
    wanted = [s for s in dict.fromkeys(str(s) for s in shas) if _SHA.fullmatch(s)]
    repo = Path(repository)
    if not wanted or not repo.is_dir():
        return None
    fmt = _US.join(("%H", "%ae", "%(trailers:key=Co-Authored-By,valueonly,separator=%x1e)",
                    "%(trailers:key=Hive-Dispatch,valueonly,separator=%x1e)")) + "%x00"
    out = _git(repo, "log", "--no-walk=unsorted", "--ignore-missing", "--stdin", f"--format={fmt}",
               stdin="".join(f"{sha}\n" for sha in wanted))
    if out is None:
        return None
    # the person's identity as this repository is configured now (any scope git reads)
    configured = _email(_git(repo, "config", "user.email") or "")
    swarm = attribution_email()
    logged: set[str] | None = None          # read once, only when a commit names a dispatch
    decided: dict[str, tuple[Origin, str]] = {}
    for record in out.split(_END):
        parts = record.strip("\n").split(_US)
        if len(parts) != 4 or not _SHA.fullmatch(parts[0]):
            continue
        author = _email(parts[1])
        signers = {author} | {_email(v) for v in parts[2].split(_RS)}
        dispatches = {v.strip() for v in parts[3].split(_RS) if v.strip()}
        if configured and author == configured:
            decided[parts[0]] = ("own", CONFIGURED_IDENTITY)
        elif swarm and swarm in signers:
            if dispatches and logged is None:
                logged = _logged_dispatches()
            decided[parts[0]] = (("own", OWN_DISPATCH) if dispatches & (logged or set())
                                 else ("unknown", ATTRIBUTION_ONLY))
        else:
            decided[parts[0]] = ("unknown", OTHER_AUTHOR)
    return decided


def _checkout(repository: str) -> bool:
    """Whether *repository* is a git checkout still (a git call that failed there may
    succeed at a later pass; a path that is none never will)."""
    try:
        return (Path(repository) / ".git").exists()
    except OSError:
        return False


def _insert(conn: sqlite3.Connection, rows: Mapping[str, tuple[Origin, str]]) -> None:
    now = _now()
    conn.executemany("INSERT INTO commit_origin(root_id,origin,reason,at) VALUES (?,?,?,?) "
                     "ON CONFLICT(root_id) DO NOTHING",
                     [(root_id, origin, reason, now) for root_id, (origin, reason) in rows.items()])


def record(repository: str, roots: Mapping[str, str], *, conn: sqlite3.Connection | None = None) -> int:
    """Decide and record the origin of the commit roots *roots* ({sha: root id}) S4 just
    registered for *repository*; how many rows were recorded. Never raises: a repository
    that cannot be read, or a store that cannot be written, records nothing (the roots
    stay of unknown origin, logged)."""
    try:
        decided = decide(repository, roots)
    except Exception:  # noqa: BLE001 -- an origin that cannot be decided is unknown
        logger.warning("commit origin: %s could not be read", repository, exc_info=True)
        return 0
    rows = {roots[sha]: got for sha, got in (decided or {}).items() if sha in roots}
    if not rows:
        return 0
    owned = conn is None
    try:
        if owned:
            from .store import connect_rw
            conn = connect_rw()
        ensure_table(conn)
        _insert(conn, rows)
        conn.commit()
        return len(rows)
    except (OSError, sqlite3.Error):
        logger.warning("commit origin: recording %d roots of %s failed", len(rows), repository,
                       exc_info=True)
        return 0
    finally:
        if owned and conn is not None:
            conn.close()


def own_roots(conn: sqlite3.Connection, root_ids: Iterable[str]) -> set[str]:
    """Of *root_ids*, the commit roots recorded ``own`` (and, in a dry run, assumed so:
    ``assumed``). One query of the table, never git; no table yet: none. Raises
    ``sqlite3.Error`` when the store cannot be read (the caller's question then has no
    answer)."""
    ids = list(dict.fromkeys(str(r) for r in root_ids))
    if not ids:
        return set()
    assumed = _ASSUMED.get() or {}
    own = {r for r in ids if assumed.get(r) == "own"}
    if _table(conn):
        marks = ",".join("?" for _ in ids)
        own.update(str(r[0]) for r in conn.execute(
            f"SELECT root_id FROM commit_origin WHERE origin='own' AND root_id IN ({marks})", ids))
    return own


@contextlib.contextmanager
def assumed(origins: Mapping[str, str] | None) -> Iterator[None]:
    """Within it, ``own_roots`` also reads *origins* ({root id: origin}) as recorded: a dry
    run of the backlog reads what its backfill would record, and writes nothing."""
    token = _ASSUMED.set(dict(origins or {}))
    try:
        yield
    finally:
        _ASSUMED.reset(token)


def _due(conn: sqlite3.Connection, *, before: str | None, after: str, limit: int | None) -> list[tuple[str, str]]:
    """(root id, locator) of the S4 commit roots with no row yet, past the cursor *after*,
    registered *before* (ISO time; None: any), in root id order."""
    sql = ("SELECT root_id, locator FROM evidence_roots WHERE root_kind='commit' "
           "AND substr(locator, 1, ?) = ? AND root_id > ?")
    params: list[Any] = [len(PREFIX), PREFIX, after]
    if _table(conn):
        sql += " AND root_id NOT IN (SELECT root_id FROM commit_origin)"
    if before:
        sql += " AND created_at < ?"
        params.append(before)
    sql += " ORDER BY root_id"
    if limit is not None:
        sql += f" LIMIT {int(limit)}"
    return [(str(r[0]), str(r[1])) for r in conn.execute(sql, params)]


def _pending(conn: sqlite3.Connection, ids: Iterable[str]) -> list[tuple[str, str]]:
    """(root id, locator) of the roots *ids* still without a row."""
    wanted = sorted(set(ids))
    if not wanted:
        return []
    marks = ",".join("?" for _ in wanted)
    sql = f"SELECT root_id, locator FROM evidence_roots WHERE root_id IN ({marks})"
    if _table(conn):
        sql += " AND root_id NOT IN (SELECT root_id FROM commit_origin)"
    return [(str(r[0]), str(r[1])) for r in conn.execute(sql + " ORDER BY root_id", wanted)]


def backfill(conn: sqlite3.Connection, *, dry_run: bool = False, before: str | None = None,
             after: str = "", limit: int | None = PER_PASS,
             retry: Mapping[str, int] | None = None) -> dict[str, Any]:
    """One pass over at most *limit* S4 commit roots without a row (None: all), past the
    cursor *after* (a root id; the pass before ended there), registered *before*, and the
    roots of *retry* ({root id: tries}: their git call failed in a checkout at an earlier
    pass). Each is decided as S4 decides it, git read once per repository for its commits.
    A repository that is no git checkout, or a commit git does not know, gets no row (the
    root stays of unknown origin) and is not tried again; a git call that fails in a
    checkout is tried again at the next pass, ``MAX_TRIES`` times in all. *dry_run*: decide
    and report only. Returns ``{judged, own, unknown, unread, after, retry, origins}``
    (``after``: the cursor for the next pass; ``retry``: the roots to try again then;
    ``origins``: {root id: origin} decided)."""
    tries = {str(r): int(n) for r, n in (retry or {}).items()}
    due = _due(conn, before=before, after=after, limit=limit)
    again = _pending(conn, (r for r, n in tries.items() if n < MAX_TRIES))
    by_repo: dict[str, dict[str, str]] = {}
    unread = 0
    for root_id, locator in [*due, *again]:
        parts = split_locator(locator)
        if parts is None:
            unread += 1
            continue
        by_repo.setdefault(parts[0], {})[parts[1]] = root_id
    decided: dict[str, tuple[Origin, str]] = {}
    left: dict[str, int] = {}
    for repository, roots in sorted(by_repo.items()):
        try:
            got = decide(repository, roots)
        except Exception:  # noqa: BLE001 -- an origin that cannot be decided is unknown
            logger.warning("commit origin: %s could not be read", repository, exc_info=True)
            got = None
        failed = got is None and _checkout(repository)       # it may read at a later pass
        for sha, root_id in roots.items():
            if got and sha in got:
                decided[root_id] = got[sha]
            elif failed and tries.get(root_id, 0) + 1 < MAX_TRIES:
                left[root_id] = tries.get(root_id, 0) + 1
            else:
                unread += 1
    if decided and not dry_run:
        ensure_table(conn)
        _insert(conn, decided)
        conn.commit()
    origins = {root_id: origin for root_id, (origin, _reason) in decided.items()}
    return {"judged": len(due) + len(again), "own": sum(o == "own" for o in origins.values()),
            "unknown": sum(o == "unknown" for o in origins.values()), "unread": unread,
            "after": due[-1][0] if due else after, "retry": left, "origins": origins}
