"""Server-derived provenance and bounded v2 enqueueing for CDF.

- ``register_root`` stores immutable, content-addressed evidence roots.
- ``resolve_evidence`` validates anchor ownership and closes parent lineage.
- ``record_extraction_attempt`` records source coverage without failing hot paths.
- ``check_unit`` runs the checks of a unit that need no evidence (contract, URLs, scan).
- ``enqueue_unit`` validates and enqueues one v2 source unit within 1.5 seconds.
- ``ingest_link_status`` records deterministic link-check classifications.
"""
from __future__ import annotations

import hashlib
import json
import logging
import sqlite3
import time
import uuid
from datetime import datetime, timezone
from typing import Any, Literal, Mapping
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from pydantic import ValidationError

from core.memory_guard import MemoryGuard

from . import contracts_v2
from .api import EnqueueResult
from .api_v2 import EvidenceRoot, ExtractionAttempt, ResolvedEvidence
from .store import connect_rw

logger = logging.getLogger(__name__)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _canonical(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _strings(value: Any) -> list[str]:
    """Every string in *value* (a dict / list tree), keys included, in a stable order."""
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [s for k in sorted(value, key=str) for s in (_strings(k) + _strings(value[k]))]
    if isinstance(value, (list, tuple)):
        return [s for v in value for s in _strings(v)]
    return []


def _digest(data: bytes | str) -> str:
    raw = data if isinstance(data, bytes) else data.encode("utf-8", errors="surrogatepass")
    return hashlib.sha256(raw).hexdigest()


def _root_id(kind: str, locator: str, content_hash: str) -> str:
    return _digest(f"{kind}|{locator}|{content_hash}")


def _canonical_url(locator: str) -> str:
    sanitized = contracts_v2.sanitize_source_url(locator)
    parts = urlsplit(sanitized)
    kept = [(key, value) for key, value in parse_qsl(parts.query, keep_blank_values=True)
            if key.lower() not in {"gclid", "fbclid"}]
    return urlunsplit((parts.scheme.lower(), parts.netloc.lower(), parts.path.rstrip("/"),
                       urlencode(kept), ""))


def _row_root(row: sqlite3.Row | Mapping[str, Any]) -> EvidenceRoot | None:
    try:
        parents = tuple(json.loads(row["parent_root_ids"]))
        root = EvidenceRoot(
            root_id=str(row["root_id"]), root_kind=row["root_kind"],
            locator=str(row["locator"]), content_hash=str(row["content_hash"]),
            trust=row["trust"], parent_root_ids=parents,
        )
    except (KeyError, TypeError, ValueError, json.JSONDecodeError, ValidationError):
        return None
    if root.root_id != _root_id(root.root_kind, root.locator, root.content_hash):
        return None
    return root


def register_root(kind: contracts_v2.EvidenceRootKind, locator: str, content: bytes | str,
                  trust: contracts_v2.RootTrust, *, parent_root_ids: tuple[str, ...] = (),
                  observed_at: str | None = None) -> str:
    """Idempotently register one immutable evidence root."""
    if kind not in contracts_v2.EvidenceRootKind.__args__:
        raise ValueError("invalid evidence root kind")
    if trust not in contracts_v2.ROOT_TRUST_ORDER:
        raise ValueError("invalid evidence trust")
    canonical_locator = _canonical_url(locator) if kind == "web_document" else str(locator)
    content_hash = _digest(content)
    parents = tuple(sorted(set(parent_root_ids)))
    conn = connect_rw()
    try:
        parent_rows: dict[str, EvidenceRoot] = {}
        if parents:
            marks = ",".join("?" for _ in parents)
            for row in conn.execute(
                    f"SELECT * FROM evidence_roots WHERE root_id IN ({marks})", parents):
                parsed = _row_root(row)
                if parsed is not None:
                    parent_rows[parsed.root_id] = parsed
        if kind == "agent_document":
            trust = (min((root.trust for root in parent_rows.values()),
                         key=contracts_v2.ROOT_TRUST_ORDER.__getitem__)
                     if len(parent_rows) == len(parents) and parents else "external")
        root_id = _root_id(kind, canonical_locator, content_hash)
        now = _now()
        parent_json = _canonical(list(parents))
        conn.execute(
            "INSERT INTO evidence_roots(root_id,root_kind,locator,content_hash,trust,"
            "parent_root_ids,observed_at,created_at) VALUES(?,?,?,?,?,?,?,?) "
            "ON CONFLICT(root_id) DO NOTHING",
            (root_id, kind, canonical_locator, content_hash, trust, parent_json,
             observed_at or now, now),
        )
        existing = conn.execute("SELECT * FROM evidence_roots WHERE root_id=?", (root_id,)).fetchone()
        parsed = _row_root(existing) if existing is not None else None
        if parsed is None or parsed.trust != trust or parsed.parent_root_ids != parents:
            raise sqlite3.IntegrityError("evidence root conflicts with immutable provenance")
        return root_id
    finally:
        conn.close()




def register_corpus_root(locator: str, content_hash: str,
                         trust: contracts_v2.RootTrust, *,
                         conn: sqlite3.Connection | None = None) -> str:
    """Register one parsed baseline unit without re-reading or rewriting its text."""
    if trust not in contracts_v2.ROOT_TRUST_ORDER:
        raise ValueError("invalid evidence trust")
    if len(content_hash) != 64 or any(char not in "0123456789abcdef" for char in content_hash):
        raise ValueError("invalid corpus unit content hash")
    root_id = _root_id("corpus_unit", locator, content_hash)
    owned = conn is None
    connection = conn or connect_rw()
    try:
        table = connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='evidence_roots'"
        ).fetchone()
        if table is None:
            return root_id
        now = _now()
        connection.execute(
            "INSERT INTO evidence_roots(root_id,root_kind,locator,content_hash,trust,"
            "parent_root_ids,observed_at,created_at) VALUES(?,?,?,?,?,'[]',?,?) "
            "ON CONFLICT(root_id) DO NOTHING",
            (root_id, "corpus_unit", locator, content_hash, trust, now, now),
        )
        connection.commit()
        return root_id
    finally:
        if owned:
            connection.close()
def _lookup_anchor(conn: sqlite3.Connection, anchor: str, *, session_id: str | None,
                   run_id: str | None) -> EvidenceRoot | None:
    if anchor.startswith("event:"):
        event_id = anchor[len("event:"):]
        if not session_id:
            return None
        try:
            data_path = __import__("core.session_inputs", fromlist=["_db_path"])._db_path()
            uri = f"file:{data_path.resolve()}?mode=ro"
            with sqlite3.connect(uri, uri=True, timeout=1.0) as data:
                row = data.execute(
                    "SELECT content_hash,root_id FROM session_inputs "
                    "WHERE event_id=? AND session_id=?", (event_id, session_id)).fetchone()
        except (OSError, sqlite3.Error):
            return None
        if row is None or not row[1]:
            return None
        root_row = conn.execute("SELECT * FROM evidence_roots WHERE root_id=?", (row[1],)).fetchone()
        root = _row_root(root_row) if root_row is not None else None
        return root if root is not None and root.content_hash == row[0] else None
    if anchor.startswith("finding:"):
        rest = anchor[len("finding:"):]
        owner, separator, finding_id = rest.partition(":")
        if not separator or owner != run_id:
            return None
        row = conn.execute(
            "SELECT * FROM evidence_roots WHERE root_kind='run_finding' AND locator=?",
            (f"{owner}:{finding_id}",)).fetchone()
    elif anchor.startswith("run_event:"):
        rest = anchor[len("run_event:"):]
        owner, separator, event_id = rest.partition(":")
        if not separator or owner != run_id:
            return None
        row = conn.execute("SELECT * FROM evidence_roots WHERE locator=?",
                           (f"{owner}:{event_id}",)).fetchone()
    elif anchor.startswith("commit:"):
        sha = anchor[len("commit:"):]
        if run_id:
            row = conn.execute(
                "SELECT * FROM evidence_roots WHERE root_kind='commit' AND locator=?",
                (f"{run_id}:{sha}",)).fetchone()
        else:
            candidates = conn.execute(
                "SELECT * FROM evidence_roots WHERE root_kind='commit' AND locator LIKE 'repo:%' "
                "ORDER BY locator"
            ).fetchall()
            rows = [candidate for candidate in candidates
                    if str(candidate["locator"]).endswith(f":{sha}")]
            if len({str(candidate["locator"]) for candidate in rows}) != 1:
                return None         # none, or the same commit in two repositories
            # one commit registered again with another record (S4 bounds a record that an
            # earlier scan registered whole): the newest is what was read last
            row = max(rows, key=lambda r: (str(r["created_at"]), str(r["root_id"])))
    elif anchor.startswith("unit:"):
        row = conn.execute(
            "SELECT * FROM evidence_roots WHERE root_kind='corpus_unit' AND locator=? "
            "ORDER BY created_at DESC, root_id DESC LIMIT 1",
            (anchor[len("unit:"):],)).fetchone()
    elif anchor.startswith("metric:"):
        window = anchor[len("metric:"):]
        locator = f"{run_id}:{window}" if run_id else window
        row = conn.execute(
            "SELECT * FROM evidence_roots WHERE root_kind='metric_window' AND locator=?",
            (locator,)).fetchone()
    elif anchor.startswith(("doc:", "web:")):
        prefix = "doc:" if anchor.startswith("doc:") else "web:"
        row = conn.execute("SELECT * FROM evidence_roots WHERE root_id=?",
                           (anchor[len(prefix):],)).fetchone()
        if row is not None:
            expected = "web_document" if prefix == "web:" else None
            if expected is not None and row["root_kind"] != expected:
                return None
            if row["root_kind"] == "agent_document" and ":" in str(row["locator"]):
                owner = str(row["locator"]).partition(":")[0]
                if owner.startswith("run_") and owner != run_id:
                    return None
                if not owner.startswith("run_") and session_id is not None \
                        and owner not in {session_id, "workspace", "repo"}:
                    return None
    else:
        return None
    return _row_root(row) if row is not None else None


def _closure(conn: sqlite3.Connection, roots: tuple[EvidenceRoot, ...]) -> tuple[set[str], bool]:
    lineage: set[str] = set()
    pending = [root.root_id for root in roots]
    complete = True
    while pending:
        root_id = pending.pop()
        if root_id in lineage:
            continue
        row = conn.execute("SELECT * FROM evidence_roots WHERE root_id=?", (root_id,)).fetchone()
        root = _row_root(row) if row is not None else None
        if root is None:
            complete = False
            continue
        lineage.add(root_id)
        pending.extend(root.parent_root_ids)
    return lineage, complete


# the one tool_text root a pipeline run registers for its own repo and tool context
# (core/run_protocol/provenance._context_root: "<run id>:repo/tool context")
_RUN_CONTEXT = ":repo/tool context"
# the root kinds that are the person's or the work's own: the person's words and answers,
# a measurement, an entry of the corpus (one registered with external trust is asked about
# its own evidence: _entry_third_party), a run's finding or validation, a run's commit (a
# bound repository's commit S4 registered is own work when the person or Swarm made it,
# as recorded at its registration: commit_origin), a metric window, the dispatching
# agent's answer, a document the agent wrote (its trust and parents are its sources').
# Any other kind not named third-party below cannot be told.
_OWN_ROOT_KINDS = frozenset({"user_message", "human_answer", "host_answer", "measured_field",
                             "corpus_unit", "run_finding", "run_validation", "commit",
                             "metric_window", "agent_document"})


class OriginUnreadable(OSError):
    """The stores a lineage's origin is read from (ingestion.db, the session ledger) could
    not be read: no answer, which a caller that records its answer for good must not take
    for an origin that cannot be told (``strict``). An ``OSError``: the worker defers the
    unit and judges it again (``worker._unit_failed``)."""


def lineage_third_party(root_ids, *, conn: sqlite3.Connection | None = None,
                        strict: bool = False) -> bool | None:
    """Whether a unit's evidence lineage (*root_ids*, already closed over parents) holds
    explicitly third-party content: a web document, a channel peer's message (external
    trust; the channel owner's is the user's), a Hive lesson
    document (``agent_document`` under ``contracts_v2.HIVE_REF_PREFIX``), or a session
    input the ledger says is third-party (``session_inputs.input_origins``: a web fetch or
    search, an MCP tool, a Read under Attachments/ or Downloads/, an attached file). True
    when one is; False when every root is known and none is; None when the origin of a
    root cannot be told (an unknown root, a root kind not known to be own work such as an
    outside file revision, a bound repository's commit S4 registered that is not recorded
    as made by the person or Swarm (``commit_origin``), an unreadable store, a legacy tool
    result whose tool call is not in its transcript). A tool's trust (external) is not the question:
    every tool result is external, and most are the session's own work. A cited entry of
    the corpus (``corpus_unit``, registered without parents) registered with external
    trust is asked about its own evidence (``_entry_third_party``): citing a third-party
    entry is citing third-party content. *conn*: an open ingestion store connection to
    read instead of opening a read-only one. *strict*: a store that cannot be read raises
    ``OriginUnreadable`` instead of answering None."""
    ids = [str(r) for r in dict.fromkeys(root_ids or ())]
    if not ids:
        return False
    owned = conn is None
    try:
        if owned:
            from .store import connect_ro      # it only reads
            conn = connect_ro()
    except FileNotFoundError:
        # no store at all: none of these roots is registered, so their origin cannot be
        # told (an answer, not a store that failed to read)
        return None
    except (OSError, sqlite3.Error) as exc:
        if strict:
            raise OriginUnreadable(f"ingestion store unreadable: {exc}") from exc
        return None
    try:
        return _lineage_third_party(conn, ids, 0, strict)
    except OriginUnreadable:
        raise
    except (OSError, sqlite3.Error) as exc:     # the ledger's (OSError) or this store's
        if strict:
            raise OriginUnreadable(f"provenance store unreadable: {exc}") from exc
        return None
    finally:
        if owned:
            conn.close()


#: what ``lineage_origin`` answers: every root known to be own work, a root explicitly
#: third-party, a root whose origin cannot be told
CitedOrigin = Literal["own", "third_party", "unknown"]
#: the rule ``lineage_origin`` answers by, recorded by what judges its backlog
#: (``basis_rederive``, ``rehome``, ``override_replay``, ``provenance_backlog``): what an
#: earlier rule could not tell is judged once more under this one. ``commit_origin``: a
#: bound repository's commit the person or Swarm made is own work (before it, every such
#: commit was of unknown origin).
ORIGIN_RULE = "commit_origin"


def lineage_origin(root_ids, *, conn: sqlite3.Connection | None = None,
                   strict: bool = False) -> CitedOrigin:
    """Where a unit's cited lineage (*root_ids*, closed over parents) comes from, by
    ``lineage_third_party``: ``own`` (False), ``third_party`` (True), ``unknown`` (None).
    The one definition of "the unit cites external content"
    (``ResolvedEvidence.cited_external``: not ``own``); every reader reads that, never
    a root's trust (each tool result is external trust, the session's own included).
    *strict*: a store that cannot be read raises ``OriginUnreadable`` (no answer), never
    ``unknown``."""
    answer = lineage_third_party(root_ids, conn=conn, strict=strict)
    return "own" if answer is False else "third_party" if answer else "unknown"


#: the root kinds that are a person's own words: a message they sent in a session, their
#: answer to a run, the channel owner's message (a peer's is external trust)
_PERSON_WORD_KINDS = frozenset({"user_message", "human_answer", "channel_message"})


def lineage_person_only(root_ids, *, conn: sqlite3.Connection | None = None,
                        strict: bool = False) -> bool:
    """Whether every root of *root_ids* is a person's own words (``_PERSON_WORD_KINDS``
    with user trust). False when any root is anything else (a tool result, the agent's
    own message, a measurement, an entry), is unknown, or the store cannot be read: the
    person's words carry a claim with nothing else beside them only when nothing else is
    there (``pipeline_v2.Facts.words_hold``). *strict*: a store that cannot be read raises
    ``OriginUnreadable``."""
    ids = [str(r) for r in dict.fromkeys(root_ids or ())]
    if not ids:
        return False
    owned = conn is None
    try:
        if owned:
            from .store import connect_ro      # it only reads
            conn = connect_ro()
    except FileNotFoundError:
        return False                       # no store: no root is the person's
    except (OSError, sqlite3.Error) as exc:
        if strict:
            raise OriginUnreadable(f"ingestion store unreadable: {exc}") from exc
        return False
    try:
        marks = ",".join("?" for _ in ids)
        rows = conn.execute(f"SELECT root_kind, trust FROM evidence_roots WHERE root_id IN ({marks})",
                            ids).fetchall()
    except sqlite3.Error as exc:
        if strict:
            raise OriginUnreadable(f"ingestion store unreadable: {exc}") from exc
        return False
    finally:
        if owned:
            conn.close()
    return len(rows) == len(ids) and all(
        str(kind) in _PERSON_WORD_KINDS and str(trust) == "user" for kind, trust in rows)


def _entry_third_party(conn: sqlite3.Connection, locator: str, depth: int,
                       strict: bool = False) -> bool | None:
    """Whether the corpus entry at *locator* (``<path>#<section>#<identity>``), registered
    with external trust, rests on third-party content. A CDF entry (``cand:`` identity)
    whose recorded basis (``unit_basis``) is not ``external`` rests on nothing
    third-party; one recorded ``external`` is asked about its own cited lineage (the
    lineage its evidence envelope holds, asked again now), so the answer does not wait for
    an older basis to be re-derived.
    An entry CDF did not write (an installed Brain's, a repository-sourced one, one marked
    by hand), one with no record, or one cited by an entry already asked about, cannot be
    told (None)."""
    identity = locator.rsplit("#", 1)[-1]
    if depth > 0 or not identity.startswith("cand:"):
        return None
    unit_id = identity[len("cand:"):]
    row = conn.execute("SELECT basis FROM unit_basis WHERE unit_id=?", (unit_id,)).fetchone()
    if row is None:
        return None
    if str(row[0]) != "external":
        return False
    found = conn.execute("SELECT i.envelope FROM ingestion_units u JOIN ingestion_inbox i "
                         "ON i.id = u.candidate_id WHERE u.unit_id=?", (unit_id,)).fetchone()
    if found is None:
        return None
    try:
        envelope = json.loads(found[0] or "{}")
    except (TypeError, ValueError):
        return None
    if not isinstance(envelope, dict):
        return None
    # its own cited lineage, asked again now: never a mark its envelope stored at enqueue
    lineage = envelope.get("lineage_root_ids", envelope.get("root_ids")) or ()
    if not lineage:
        return None
    return _lineage_third_party(conn, [str(r) for r in dict.fromkeys(lineage)], depth + 1, strict)


def _lineage_third_party(conn: sqlite3.Connection, ids: list[str], depth: int,
                         strict: bool = False) -> bool | None:
    """``lineage_third_party`` over an open store (raises ``sqlite3.Error``)."""
    marks = ",".join("?" for _ in ids)
    rows = conn.execute(
        f"SELECT root_id, root_kind, locator, trust FROM evidence_roots WHERE root_id IN ({marks})",
        ids).fetchall()
    unknown = len(rows) != len(ids)      # a third-party root still answers True
    events: list[str] = []
    entries: list[str] = []
    commits: list[str] = []
    for root_id, kind, locator, trust in rows:
        locator = str(locator)
        if kind == "web_document":
            return True
        if kind == "channel_message" and trust == "external":
            return True                  # a peer's; the channel owner's words are the user's
        if kind == "agent_document" and locator.startswith(contracts_v2.HIVE_REF_PREFIX):
            return True
        if kind == "corpus_unit":
            if trust == "external":
                entries.append(locator)  # asked about its own evidence below
            continue
        if kind == "commit" and locator.startswith("repo:"):
            # a bound repository's commit S4 registered: own work when the person or Swarm
            # made it, as recorded when it was registered (commit_origin), never read
            # from git here; a teammate's, or one with no record, cannot be told
            commits.append(str(root_id))
            continue
        if kind == "tool_text":
            if locator.startswith("run_") and locator.endswith(_RUN_CONTEXT):
                continue                 # a pipeline run's own repo and tool work
            # registered by session_inputs._record_one as "<session id>:<event id>"
            at = locator.find(":input:")
            if at < 0:
                unknown = True
            else:
                events.append(locator[at + 1:])
        elif kind not in _OWN_ROOT_KINDS and kind != "channel_message":
            unknown = True
    origins: dict[str, bool | None] = {}
    if events:
        from core.session_inputs import input_origins
        origins = input_origins(events, strict=strict)
    if any(origins.get(e) is True for e in events):
        return True
    for locator in entries:
        answer = _entry_third_party(conn, locator, depth, strict)
        if answer is True:
            return True
        unknown = unknown or answer is None
    if commits and not unknown:
        from .commit_origin import own_roots
        unknown = len(own_roots(conn, commits)) != len(set(commits))
    return None if unknown or any(origins.get(e) is None for e in events) else False


def _effective_trust(row: Any) -> str:
    """The trust a root is read with. A baseline entry (``corpus_unit``) registered as the
    user's counts as the user's only when it is a CDF entry or a person's edit introduced
    it (writer.baseline_origin, the writer's own record): an entry of unknown origin
    (written before CDF, by hand, by a command) is inferred, so it never raises the
    strength of what cites it. Roots registered before origins were recorded are read
    the same way, so nothing stored is rewritten."""
    trust, kind, locator = str(row[0]), str(row[1]), str(row[2])
    if trust == "user" and kind == "corpus_unit":
        from .writer import ORIGIN_CDF, ORIGIN_PERSON, baseline_origin
        if baseline_origin(locator) not in (ORIGIN_CDF, ORIGIN_PERSON):
            return "inferred"
    return trust


def resolve_evidence(anchors: list[str], *, session_id: str | None,
                     run_id: str | None) -> ResolvedEvidence:
    """Resolve owned anchors, close their lineage, and derive its strength (from the roots'
    trust) and its origin (``lineage_origin``: what ``cited_external`` reads)."""
    conn = connect_rw()
    try:
        roots: list[EvidenceRoot] = []
        unresolved: list[str] = []
        for anchor in anchors:
            root = _lookup_anchor(conn, anchor, session_id=session_id, run_id=run_id)
            if root is None:
                unresolved.append(anchor)
            else:
                roots.append(root)
        direct = tuple(dict.fromkeys(root.root_id for root in roots))
        lineage, complete = _closure(conn, tuple(roots))
        if not complete:
            unresolved.extend(anchor for anchor in anchors if anchor not in unresolved)
        trust_of = {
            root_id: _effective_trust(row)
            for root_id in lineage
            if (row := conn.execute("SELECT trust,root_kind,locator FROM evidence_roots "
                                    "WHERE root_id=?", (root_id,)).fetchone()) is not None
        }
        all_trusts = set(trust_of.values())
        if lineage and all_trusts == {"user"}:
            strength = "user_explicit"
        elif lineage and all_trusts <= {"user", "measured"}:
            strength = "measured"
        else:
            strength = "run_lesson" if run_id else "inferred"
        ordered = tuple(sorted(lineage))
        return ResolvedEvidence(
            root_ids=direct, lineage_root_ids=ordered, strength=strength,
            cited_origin=lineage_origin(ordered, conn=conn),
            person_only=lineage_person_only(ordered, conn=conn),
            unresolved=tuple(dict.fromkeys(unresolved)),
        )
    finally:
        conn.close()


def record_extraction_attempt(attempt: ExtractionAttempt, *, status: str, units_emitted: int = 0,
                              invalid_units: list[dict] | None = None, splits: int = 0,
                              error: str | None = None) -> str:
    """Insert or finish an extraction attempt; DB errors never reach a source."""
    if status not in {"running", "ok", "no_unit", "failed"}:
        return ""
    attempt_id = attempt.attempt_id or f"extract-{uuid.uuid4().hex}"
    try:
        conn = connect_rw(busy_timeout_ms=500)
        try:
            now = _now()
            existing = conn.execute(
                "SELECT invalid_units FROM extraction_attempts WHERE attempt_id=?", (attempt_id,)
            ).fetchone()
            prior_invalid = json.loads(existing[0]) if existing is not None else []
            combined_invalid = [*prior_invalid, *(invalid_units or [])]
            conn.execute(
                "INSERT INTO extraction_attempts(attempt_id,source,evidence_range,extractor_version,"
                "started_at,finished_at,units_emitted,units_invalid,splits,invalid_units,status,error) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(attempt_id) DO UPDATE SET "
                "finished_at=excluded.finished_at,units_emitted=excluded.units_emitted,"
                "units_invalid=excluded.units_invalid,splits=excluded.splits,"
                "invalid_units=excluded.invalid_units,status=excluded.status,error=excluded.error",
                (attempt_id, attempt.source, _canonical(attempt.evidence_range),
                 attempt.extractor_version, now, None if status == "running" else now,
                 units_emitted, len(combined_invalid), splits,
                 _canonical(combined_invalid), status, error),
            )
            return attempt_id
        finally:
            conn.close()
    except (OSError, sqlite3.Error):
        logger.warning("failed to record CDF extraction attempt", exc_info=True)
        return ""


def _record_invalid(attempt_id: str, raw: Any, reason: str) -> None:
    if not attempt_id:
        return
    try:
        conn = connect_rw(busy_timeout_ms=500)
        try:
            row = conn.execute(
                "SELECT invalid_units FROM extraction_attempts WHERE attempt_id=?", (attempt_id,)
            ).fetchone()
            if row is None:
                return
            values = json.loads(row[0])
            values.append({"raw": raw, "reason": reason, "status": "rejected_at_source"})
            conn.execute(
                "UPDATE extraction_attempts SET units_invalid=units_invalid+1,invalid_units=? "
                "WHERE attempt_id=?", (_canonical(values), attempt_id))
        finally:
            conn.close()
    except (OSError, sqlite3.Error, ValueError):
        logger.warning("failed to append invalid CDF unit", exc_info=True)


def _semantic_claim(unit: Any) -> str:
    values = {}
    for field in contracts_v2.SEMANTIC_FIELDS[unit.kind]:
        value = getattr(unit, field, None)
        values[field] = " ".join(value.split()) if isinstance(value, str) else value
    return _digest(_canonical(values))


def _owned_root(root: EvidenceRoot, session_id: str | None, run_id: str | None) -> bool:
    if root.root_kind == "user_message":
        return bool(session_id and root.locator.startswith(f"{session_id}:"))
    if root.root_kind == "human_answer":
        return bool(run_id and root.locator.startswith(f"{run_id}:"))
    return False


def _reject(attempt_id: str, raw: Any, reason: str) -> EnqueueResult:
    _record_invalid(attempt_id, raw, reason)
    return EnqueueResult("rejected", None, reason)


def check_unit(raw: dict[str, Any]) -> tuple[Any, str | None]:
    """What ``enqueue_unit`` checks of a unit before its evidence: the contract (a
    link's ``source_url`` sanitized in *raw* first), a credentialed URL in its text,
    injection patterns and secrets. ``(typed unit, None)`` when it passes, ``(None,
    reason)`` when refused, with the reason ``enqueue_unit`` records. A source that
    refuses a whole batch before it writes any row asks this of every unit first
    (``sources/s6_document``)."""
    try:
        if raw.get("kind") == "reference" and raw.get("source_url"):
            raw["source_url"] = contracts_v2.sanitize_source_url(raw["source_url"])
        if contracts_v2.semantic_urls_have_credentials(raw.get("summary"), raw.get("body")):
            return None, "credentialed_url"
        typed = contracts_v2.SOURCE_UNIT.validate_python(raw)
    except (TypeError, ValueError, ValidationError) as exc:
        return None, "credentialed_url" if "credentialed_url" in str(exc) else f"invalid_unit: {exc}"

    # Injection patterns read the unit's text as a model will, its string values one per
    # line (the JSON encoding escapes line breaks, so a role marker that opens a line
    # could never match there); secret redaction is checked on the canonical form.
    canonical = _canonical(typed.model_dump(mode="json"))
    scan = MemoryGuard().scan("\n".join(_strings(typed.model_dump(mode="json"))))
    if scan.rejected or MemoryGuard().scan(canonical).sanitized_content != canonical:
        return None, "unsafe"
    return typed, None


def enqueue_unit(source: contracts_v2.SourceId, source_ref: str, unit: contracts_v2.SourceUnit, *,
                 session_id: str | None, run_id: str | None,
                 project_snapshot: dict[str, Any] | None = None, attempt_id: str = "",
                 extraction_pass: contracts_v2.ExtractionPass = "main") -> EnqueueResult:
    """Validate provenance and enqueue one v2 unit with separate idem/dedup keys."""
    raw = unit.model_dump(mode="json") if hasattr(unit, "model_dump") else dict(unit)
    typed, refusal = check_unit(raw)
    if refusal is not None:
        return _reject(attempt_id, raw, refusal)
    # a correction comes from the code that built it, in its own pass, and nothing else
    # comes in that pass: whatever a model or a Hive put in a unit retires no entry by it
    if (getattr(typed, "corrects", None) is not None) != (
            extraction_pass == contracts_v2.CORRECTION_PASS) or (
            extraction_pass == contracts_v2.CORRECTION_PASS and source != contracts_v2.CORRECTION_SOURCE):
        return _reject(attempt_id, raw, "correction_source")
    resolved = resolve_evidence(list(typed.evidence), session_id=session_id, run_id=run_id)
    if resolved.unresolved or not resolved.root_ids:
        return _reject(attempt_id, raw, "missing_evidence")

    conn = connect_rw()
    try:
        roots = tuple(
            root for root_id in resolved.root_ids
            if (row := conn.execute("SELECT * FROM evidence_roots WHERE root_id=?", (root_id,)).fetchone())
            is not None and (root := _row_root(row)) is not None
        )
    finally:
        conn.close()
    from .usage import record_many_async
    record_many_async(
        (root.locator for root in roots if root.root_kind == "corpus_unit"),
        "cited_as_evidence", session_id or run_id or "",
    )
    trusted_kinds = contracts_v2.TRUSTED_PASS_ROOT_KINDS.get(extraction_pass)
    if trusted_kinds is not None and (
            len(roots) != len(resolved.root_ids)
            or any(root.root_kind not in trusted_kinds or not _owned_root(
                root, session_id, run_id) for root in roots)):
        return _reject(attempt_id, raw, "untrusted_pass_root")

    claim_hash = _semantic_claim(typed)
    idem_key = _digest(f"{source}|{source_ref}|{extraction_pass}|{claim_hash}")
    dedup_key = _digest(
        f"{'|'.join(sorted(resolved.root_ids))}|{typed.kind}|{claim_hash}"
    )
    candidate_id = f"cand-{idem_key[:24]}"
    payload = typed.model_dump(mode="json")
    payload_json = _canonical(payload)
    evidence_json = _canonical(list(resolved.root_ids))
    now = _now()
    lane = contracts_v2.SOURCES_V2[source]["lane"]
    snapshot = project_snapshot or {}

    # SQLite waits about twice its busy timeout for one BEGIN IMMEDIATE on a WAL database
    # held by a writer (measured on 3.47: 500 ms -> 0.93 s), so each attempt gets half of
    # what is left: the 1.5 s budget is then the wall clock it promises.
    deadline = time.monotonic() + 1.5
    for attempt in range(3):
        conn = None
        remaining_ms = int((deadline - time.monotonic()) * 1000)
        if remaining_ms <= 0:
            return EnqueueResult("busy", None, "ingestion database busy")
        try:
            conn = connect_rw(busy_timeout_ms=min(500, remaining_ms) // 2)
            conn.execute("BEGIN IMMEDIATE")
            if source == "S1":
                if not session_id or len(roots) != 1 or roots[0].root_kind != "user_message":
                    conn.execute("ROLLBACK")
                    return _reject(attempt_id, raw, "s1_stale_evidence")
                data_path = __import__("core.session_inputs", fromlist=["_db_path"])._db_path()
                uri = f"file:{data_path.resolve()}?mode=ro"
                with sqlite3.connect(uri, uri=True, timeout=1.0) as data:
                    # The newest TURN-OPENING input (a person's message, a channel peer's
                    # message, or a system-built prompt) must be this user message:
                    # a later system / peer turn makes an older user message stale (§9.2).
                    latest = data.execute(
                        "SELECT root_id FROM session_inputs WHERE session_id=? AND kind IN "
                        "('user_message','channel_message','system_prompt') "
                        "ORDER BY created_at DESC,event_id DESC LIMIT 1", (session_id,)).fetchone()
                if latest is None or latest[0] != roots[0].root_id:
                    conn.execute("ROLLBACK")
                    return _reject(attempt_id, raw, "s1_stale_evidence")
                count = 0
                for row in conn.execute(
                        "SELECT evidence_root_ids FROM ingestion_inbox WHERE source_v2='S1'"):
                    if roots[0].root_id in json.loads(row[0] or "[]"):
                        count += 1
                if count >= contracts_v2.S1_MAX_UNITS_PER_MESSAGE:
                    conn.execute("ROLLBACK")
                    return _reject(attempt_id, raw, "s1_unit_cap")
            # a declared project is the hint and the one candidate (design §7); a
            # session's project is a candidate only (contracts_v2.project_candidates)
            hint = contracts_v2.snapshot_project(snapshot)
            candidates = contracts_v2.project_candidates(typed, snapshot)
            cursor = conn.execute(
                "INSERT INTO ingestion_inbox(id,idem_key,source,source_ref,lane,payload,"
                "payload_schema,content_hash,envelope,project_snapshot,project_candidates,"
                "created_at,unit_kind,source_v2,extraction_pass,evidence_root_ids,project_hint,dedup_key) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?) "
                "ON CONFLICT(idem_key) DO NOTHING RETURNING id",
                (candidate_id, idem_key, source, source_ref, lane, payload_json,
                 f"{typed.kind}:v2", _digest(payload_json),
                 # the lineage, never its origin: that is asked again on every read
                 # (pipeline_v2._resolved), so a queued or deferred unit is judged by the
                 # rule in force when it is judged
                 _canonical({"strength": resolved.strength,
                             "lineage_root_ids": list(resolved.lineage_root_ids)}),
                 _canonical(snapshot), _canonical(candidates), now, typed.kind, source,
                 extraction_pass, evidence_json, hint, dedup_key),
            )
            inserted = cursor.fetchone()
            if inserted:
                conn.execute("COMMIT")
                from .wake import wake
                wake(lane)
                return EnqueueResult("queued", candidate_id)
            prior = conn.execute(
                "SELECT id,content_hash FROM ingestion_inbox WHERE idem_key=?", (idem_key,)
            ).fetchone()
            conn.execute("COMMIT")
            if prior is not None and prior["content_hash"] == _digest(payload_json):
                return EnqueueResult("duplicate", prior["id"])
            return EnqueueResult("id_collision", prior["id"] if prior else None,
                                 "content hash differs")
        except sqlite3.OperationalError as exc:
            if conn is not None and conn.in_transaction:
                conn.execute("ROLLBACK")
            if "locked" not in str(exc).lower() and "busy" not in str(exc).lower():
                return _reject(attempt_id, raw, str(exc))
            if attempt == 2:
                return EnqueueResult("busy", None, "ingestion database busy")
            time.sleep(0.01)
        except (OSError, sqlite3.DatabaseError) as exc:
            if conn is not None and conn.in_transaction:
                conn.execute("ROLLBACK")
            return _reject(attempt_id, raw, str(exc))
        finally:
            if conn is not None:
                conn.close()
    return EnqueueResult("busy", None, "ingestion database busy")


def ingest_link_status(url_root_id: str, status: str, *, http_status: int | None = None) -> None:
    """Record one link check without modifying the referenced document."""
    lowered = status.lower()
    if lowered == "unchecked":
        classified = "unchecked"
    elif lowered == "ok" and http_status is not None and 200 <= http_status < 400:
        classified = "ok"
    elif lowered in {"nxdomain", "dead"} and (lowered == "nxdomain" or http_status in {404, 410}):
        classified = "dead"
    else:
        classified = "unreachable"
    conn = connect_rw()
    try:
        root = conn.execute(
            "SELECT locator FROM evidence_roots WHERE root_id=? AND root_kind='web_document'",
            (url_root_id,),).fetchone()
        if root is None:
            raise ValueError("link status requires a web_document root")
        checked = None if classified == "unchecked" else _now()
        conn.execute(
            "INSERT INTO link_status(url_root_id,url,last_checked,status,http_status) VALUES(?,?,?,?,?) "
            "ON CONFLICT(url_root_id) DO UPDATE SET url=excluded.url,last_checked=excluded.last_checked,"
            "status=excluded.status,http_status=excluded.http_status",
            (url_root_id, root[0], checked, classified, http_status),
        )
    finally:
        conn.close()
