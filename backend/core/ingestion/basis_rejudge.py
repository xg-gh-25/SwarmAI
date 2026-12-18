"""What an entry of a project's DDD rests on, judged by today's rule (design
docs/design/2026-12-02-person-words-provenance.md §2 G1, G2).

A Brain's policies are the entries of its four main files whose ``unit_basis`` is ``user``
(core.project_agent_ddd), so "user" must mean one thing there: the unit's ``user_quote`` is
found verbatim in a person's message it cites (a user-trust ``event:``), and
``user_check.grounds`` holds for what the entry says. A project unit is asked that since
967b4395f (pipeline_v2.POLICY_STORES); this module applies the same rule where it was not:

- ``run_once(root)`` (G1): every CDF entry of the four main files of every project under
  ``Projects/`` that rests on ``user`` or whose candidate carries a ``user_quote``, and whose
  unit decision holds no ``user_check`` conclusion (the deterministic mark of an entry judged
  before 967b4395f: since then every DDD unit with a verified quote is asked, and a unit
  rerouted from an every-turn file after a "no" carries that "no"), is judged once, both
  ways: quote found and ``grounds`` holding for the entry's current text → ``user``;
  otherwise the basis its other facts give (``pipeline_v2.Facts.basis``: external when it
  is ``cited_external``, third-party or of unknown origin, else measured or inferred). What
  cannot be checked (no candidate record left, no person's message, a payload no longer
  valid, a text longer than the check reads) is not ``user``. A unit the router moved out of EVOLUTION or MEMORY
  (``rerouted_self``) is no target. Each unit
  is asked at most once: the outcome is a ``basis_rejudge`` row, and a unit with one is
  never asked again. A call that did not answer (``Verdict.reason`` "check failed: …": the
  model unreachable, a timeout), or a session store that could not be read
  (``pipeline_v2.read_user_texts``), is no answer: nothing is recorded, and after
  ``MAX_FAILED_IN_A_ROW`` such calls the pass stops; the next start asks again. On the live
  path a failed check is a "no" for one new unit; here an outage at start would turn every
  policy into an inference for good.
- ``raise_restated(entry, unit, row, by_unit)`` (G2): a unit resting on the person's words
  that is the same as an entry of a project's four main files resting on less (the files a
  Brain's policies come from; an every-turn file or the General Brain is never raised here,
  its own admission floor decides its basis) asks ``grounds`` about the entry's own text
  with the person's messages the unit cites; when it holds the entry rests on ``user``.
  The entry is neither replaced nor retired. A real but unrelated quote paired with a
  planted entry does not hold, so the planted entry stays what it was. A rerouted entry
  (``rerouted_self``) is never raised.
- ``rerouted_self(conn, unit_ids)``: the units whose decision records that the router moved
  them out of EVOLUTION or MEMORY into a project's DDD or the General Brain
  (``pipeline_v2._home`` stamps ``destination.rerouted_from`` with the store the producing
  agent declared). Their producer declared a lesson about the agent or the world, not a
  requirement of the Brain: the lesson's home is EVOLUTION / MEMORY, so the DDD
  copy is never raised to ``user`` here and is never a policy (``project_agent_ddd``). The
  fact is read from the router's record, never from the ``rerouted_from:`` text the writer
  puts in the entry's marker: a file's text is not provenance.

Only ``unit_basis`` and ``basis_rejudge`` are written, in one transaction that first checks
the basis is still the one read before the ask (the judge may raise it meanwhile); no file
is written. The baseline re-reads ``unit_basis`` when a file is next written
(writer._manifest_entry). ``RejudgePass`` runs ``run_once`` on its own thread once the CDF
worker is ready, after the run lane started (worker.WorkerHandle._ready): it is never part
of the startup maintenance and holds no lane.
"""
from __future__ import annotations

import json
import logging
import re
import sqlite3
import threading
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

logger = logging.getLogger(__name__)

TABLE_DDL = """
CREATE TABLE IF NOT EXISTS basis_rejudge (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  unit_id TEXT NOT NULL,
  kind TEXT NOT NULL CHECK (kind IN ('rejudge','restated')),
  before TEXT,
  after TEXT NOT NULL CHECK (after IN ('user','measured','inferred','external')),
  reason TEXT NOT NULL,
  by_unit TEXT,
  check_version TEXT,
  at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_basis_rejudge_unit ON basis_rejudge(unit_id);
"""
#: calls in a row that did not answer before the pass stops (the model is unreachable)
MAX_FAILED_IN_A_ROW = 3
_FAILED = "check failed"
#: the every-turn files whose units are lessons about the agent or the world
#: (pipeline_v2.AGENT_SELF_STORES): one rerouted out of them is no Brain policy
SELF_STORES = ("EVOLUTION", "MEMORY")
_COMMENT = re.compile(r"<!--.*?-->", re.S)


def entry_claim(text: str) -> str:
    """An entry's current text as the check reads it: its comments (the cand marker, the
    source line) removed, on one line; nothing cut (user_check refuses a claim too long
    to read, as on the live path)."""
    return " ".join(_COMMENT.sub(" ", text or "").split())


def ensure_table(conn: sqlite3.Connection) -> None:
    conn.executescript(TABLE_DDL)


def rerouted_self(conn: sqlite3.Connection, unit_ids) -> set[str]:
    """Of *unit_ids*, those whose decision records the router moved them out of EVOLUTION or
    MEMORY (module doc); one query. A destination that is no valid JSON names nothing."""
    ids = sorted({str(u) for u in unit_ids or ()})
    if not ids:
        return set()
    rows = conn.execute(
        "SELECT unit_id FROM ingestion_units WHERE unit_id IN (SELECT value FROM json_each(?)) "
        "AND COALESCE(CASE WHEN json_valid(destination) THEN "
        "json_extract(destination,'$.rerouted_from') END, rerouted_from) IN (?,?)",
        (json.dumps(ids), *SELF_STORES)).fetchall()
    return {str(r[0]) for r in rows}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _basis(conn: sqlite3.Connection, unit_id: str) -> str | None:
    row = conn.execute("SELECT basis FROM unit_basis WHERE unit_id=?", (unit_id,)).fetchone()
    return str(row[0]) if row else None


def _judged(conn: sqlite3.Connection, unit_id: str) -> bool:
    return conn.execute("SELECT 1 FROM basis_rejudge WHERE unit_id=? LIMIT 1",
                        (unit_id,)).fetchone() is not None


def record(conn: sqlite3.Connection, *, unit_id: str, kind: str, before: str | None, after: str,
           reason: str, by_unit: str | None = None, check_version: str | None = None,
           stop: threading.Event | None = None) -> bool:
    """Set *unit_id*'s basis to *after* and keep the row, in one transaction; nothing when
    its basis is no longer *before*, (G1) the unit was judged meanwhile, or *stop* is set
    once the write lock is held. True when written."""
    ensure_table(conn)
    conn.execute("BEGIN IMMEDIATE")
    try:
        if stop is not None and stop.is_set():
            conn.execute("ROLLBACK")
            return False
        if _basis(conn, unit_id) != before or (kind == "rejudge" and _judged(conn, unit_id)):
            conn.execute("ROLLBACK")
            logger.info("cdf basis re-judge: %s moved while it was asked; left as it is", unit_id)
            return False
        now = _now()
        if after != before:
            conn.execute("INSERT INTO unit_basis(unit_id,basis,recorded_at) VALUES(?,?,?) "
                         "ON CONFLICT(unit_id) DO UPDATE SET basis=excluded.basis,"
                         "recorded_at=excluded.recorded_at", (unit_id, after, now))
        conn.execute("INSERT INTO basis_rejudge(unit_id,kind,before,after,reason,by_unit,"
                     "check_version,at) VALUES(?,?,?,?,?,?,?,?)",
                     (unit_id, kind, before, after, reason, by_unit, check_version, now))
        conn.execute("COMMIT")
        return True
    except BaseException:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise


def _entries(root: Path) -> Iterator[tuple[str, str]]:
    """``(unit id, entry text)`` of every CDF entry of the four main files of every project.
    A marker on more than one entry proves neither (policies() delivers neither): skipped."""
    from core.ddd_paths import ddd_path
    from core.project_registry import DDD_CANONICAL_DOCS
    from .units import parse_units
    projects = root / "Projects"
    if not projects.is_dir():
        return
    found: dict[str, list[str]] = {}
    for project in sorted(projects.iterdir()):
        if not project.is_dir() or project.is_symlink():
            continue
        for name in DDD_CANONICAL_DOCS:
            path = ddd_path(project, name)
            try:
                if not path.is_file() or path.is_symlink():
                    continue
                units = parse_units(path)
            except (OSError, UnicodeError, ValueError):
                logger.debug("cdf basis re-judge: %s unreadable", path, exc_info=True)
                continue
            for unit in units:
                identity = str(unit.identity)
                if identity.startswith("cand:"):
                    found.setdefault(identity[len("cand:"):], []).append(unit.text)
    for unit_id, texts in found.items():
        if len(texts) == 1:
            yield unit_id, texts[0]


def _json(value: Any, default: Any) -> Any:
    if value is None:
        return default
    try:
        return json.loads(value) if isinstance(value, str) else value
    except (TypeError, ValueError):
        return default


@dataclass(frozen=True)
class Outcome:
    before: str | None
    after: str
    reason: str
    check_version: str | None = None
    answered: bool = True


def _judge(conn: sqlite3.Connection, unit_id: str, text: str) -> Outcome | None:
    """The basis today's rule gives the entry *unit_id* (module doc), or None when it is no
    target or was judged already."""
    from . import user_check
    from .contracts_v2 import SOURCE_UNIT
    from .pipeline_v2 import _facts, _resolved, read_user_texts
    if _judged(conn, unit_id) or rerouted_self(conn, [unit_id]):
        return None
    before = _basis(conn, unit_id)
    cand = unit_id[:-len(".unit")] if unit_id.endswith(".unit") else unit_id
    inbox = conn.execute("SELECT * FROM ingestion_inbox WHERE id=?", (cand,)).fetchone()
    payload = _json(inbox["payload"], {}) if inbox is not None else {}
    quoted = isinstance(payload, dict) and bool(payload.get("user_quote"))
    if before != "user" and not quoted:
        return None
    if inbox is None:
        return Outcome(before, "inferred", "no_candidate")
    decision = conn.execute("SELECT decision FROM ingestion_units WHERE unit_id=?",
                            (unit_id,)).fetchone()
    vector = (_json(decision[0], {}) or {}).get("version_vector") if decision else None
    if isinstance(vector, dict) and vector.get("user_check") is not None:
        return None                     # checked when it was judged: never asked again
    row = dict(inbox)
    row["unit_id"] = unit_id
    from .provenance import OriginUnreadable
    try:
        resolved = _resolved(row)
    except OriginUnreadable as exc:     # the stores could not be read: no answer
        return Outcome(before, before or "inferred", f"{_FAILED}: {exc}"[:200], answered=False)
    try:
        unit = SOURCE_UNIT.validate_python(payload)
    except Exception as exc:  # noqa: BLE001 -- a payload of an older shape: nothing to check it with
        logger.info("cdf basis re-judge: %s has a payload of an older shape (%s); not the person's",
                    unit_id, type(exc).__name__)
        # the rule Facts.basis applies: external only when it is cited_external
        return Outcome(before, "external" if resolved.cited_external else "inferred",
                       "unreadable_payload")
    texts = read_user_texts(unit, row)
    if texts is None:                   # the session store could not be read: no answer
        return Outcome(before, before or "inferred", "messages unreadable", answered=False)
    facts = _facts(unit, row, resolved, texts=texts)
    if not facts.user_words:
        return Outcome(before, facts.basis, "quote_not_found")
    claim = entry_claim(text)
    if len(claim) > user_check.MAX_CLAIM_CHARS:
        # the check reads no claim this long (nor does the live path); not shown in part,
        # which could make an unread rest of the entry the person's
        return Outcome(before, replace(facts, user_words=False).basis, "claim_too_long")
    verdict = user_check.grounds(claim, texts)
    if verdict.reason.startswith(_FAILED):
        return Outcome(before, before or "inferred", verdict.reason, answered=False)
    facts = replace(facts, confirmed=verdict.holds, user_words=verdict.holds)
    return Outcome(before, facts.basis, "user_check" if verdict.holds else "user_check_denied",
                   user_check.CHECK_VERSION)


def run_once(root: Path | str, *, stop: threading.Event | None = None) -> dict[str, int]:
    """G1 over the workspace at *root* (module doc); returns what it did, by outcome."""
    from .store import connect_rw
    counts = {"judged": 0, "changed": 0, "unanswered": 0}
    conn = connect_rw()
    try:
        ensure_table(conn)
        failed = 0
        for unit_id, text in _entries(Path(root)):
            if stop is not None and stop.is_set():
                break
            outcome = _judge(conn, unit_id, text)
            if outcome is None:
                continue
            if not outcome.answered:
                counts["unanswered"] += 1
                failed += 1
                if failed >= MAX_FAILED_IN_A_ROW:
                    logger.warning("cdf basis re-judge: user_check did not answer %d times in a row "
                                   "(%s); the next start asks again", failed, outcome.reason)
                    break
                continue
            failed = 0
            if record(conn, unit_id=unit_id, kind="rejudge", before=outcome.before,
                      after=outcome.after, reason=outcome.reason,
                      check_version=outcome.check_version, stop=stop):
                counts["judged"] += 1
                counts["changed"] += outcome.after != outcome.before
    finally:
        conn.close()
    if counts["judged"] or counts["unanswered"]:
        logger.info("cdf basis re-judge: %s", counts)
    return counts


def raise_restated(entry: Any, unit: Any, row: Any, by_unit: str) -> bool:
    """G2 (module doc): True when *entry* now rests on the person's words."""
    from core.project_registry import DDD_CANONICAL_DOCS
    from . import user_check
    from .pipeline_v2 import read_user_texts
    from .store import connect_ro, connect_rw
    from .units import cand_id
    path = Path(str(getattr(entry, "path", "") or ""))
    if path.parts[:1] != ("Projects",) or path.name not in DDD_CANONICAL_DOCS:
        return False                    # only a project's main files hold its policies
    cand = cand_id(str(getattr(entry, "text", "") or ""))
    if cand is None:
        return False                    # a person's own entry: nothing of CDF's to raise
    unit_id = f"{cand}.unit"
    try:
        conn = connect_ro()
        try:
            before = _basis(conn, unit_id)
            rerouted = bool(rerouted_self(conn, [unit_id]))
        finally:
            conn.close()
    except (OSError, sqlite3.Error):
        logger.warning("cdf: restated entry %s not raised (store unreadable)", unit_id, exc_info=True)
        return False
    claim = entry_claim(entry.text)
    if before == "user" or rerouted or len(claim) > user_check.MAX_CLAIM_CHARS:
        return False
    texts = read_user_texts(unit, row)
    if texts is None:
        logger.warning("cdf: restated entry %s not raised (session store unreadable)", unit_id)
        return False
    verdict = user_check.grounds(claim, texts)
    if not verdict.holds:
        logger.info("cdf: %s restates %s, whose text the person's words do not ground (%s)",
                    by_unit, unit_id, verdict.reason)
        return False
    try:
        conn = connect_rw()
        try:
            return record(conn, unit_id=unit_id, kind="restated", before=before, after="user",
                          reason="restated", by_unit=by_unit, check_version=user_check.CHECK_VERSION)
        finally:
            conn.close()
    except (OSError, sqlite3.Error):
        logger.warning("cdf: restated entry %s not raised (store not writable)", unit_id, exc_info=True)
        return False


class RejudgePass:
    """``run_once`` on its own thread, started once when the CDF worker is ready."""

    def __init__(self, workspace_root: Path | str) -> None:
        self.root = Path(workspace_root)
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        with self._lock:
            if self._thread is not None or self._stop.is_set():
                return
            self._thread = threading.Thread(target=self._run, name="cdf-basis-rejudge", daemon=True)
            self._thread.start()

    def _run(self) -> None:
        try:
            run_once(self.root, stop=self._stop)
        except Exception:  # noqa: BLE001 -- never into the worker; tried again next start
            logger.warning("cdf basis re-judge failed; it runs again at the next start", exc_info=True)

    def stop_and_join(self, timeout: float) -> None:
        """Ask it to stop: it starts no write after this (the answer of a model call in
        flight is not recorded), and is waited for at most *timeout* seconds."""
        with self._lock:
            self._stop.set()
            thread = self._thread
        if thread is not None:
            thread.join(timeout)
            if thread.is_alive():
                logger.info("cdf basis re-judge still waiting on a model call; it records nothing")
