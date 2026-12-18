"""Re-derive, once per entry, the ``external`` basis recorded under the earlier trust rule.

Until the origin rule (``pipeline_v2.Facts.basis``: ``external`` only when a unit is
``cited_external``, what it cites third-party or of unknown origin, ``provenance.lineage_origin``),
every unit whose cited evidence held an external-trust root was recorded ``external`` in
``unit_basis``. Every tool result is registered with external trust, the session's own
git, test and CI output included, so most of a Brain's entries were marked
``taint:external`` and delivered inside the UNTRUSTED fence (``untrusted_fence``), and the
mark no longer told third-party content apart. Every install has this backlog.

The provenance backlog (``provenance_backlog``, from the daily maintenance, once, after a
verified backup) runs ``rederive``, in two steps:

1. Re-derive. For each ``unit_basis`` row ``external`` of a unit CDF judged (its decision
   and candidate are recorded) that has no final ``basis_rederive`` row, the origin of the
   unit's own recorded lineage is read with the one resolve the pipeline judges by
   (``pipeline_v2._resolved``: its ``cited_origin``, recomputed from the lineage). Known own work
   (False) is lowered to ``inferred``: its ``unit_basis`` row, and the basis its decision
   records. Third-party (True) stays ``external``. An origin that cannot be told (None)
   stays ``external`` too; since a busy or unreadable store also reads as None, it is
   judged again at the next pass until ``MAX_TRIES`` passes saw it. Only ``external`` rows
   are read and only ``inferred`` is written (a row that moved meanwhile is left as it is):
   ``user`` and ``measured`` are never touched, nothing is raised, and what the every-turn
   files admit is not read here at all. Each outcome is a ``basis_rederive`` row, the
   store's once-only mark, carrying the rule it was judged by (``provenance.ORIGIN_RULE``):
   a unit with a final row is never judged again, except one left ``external`` because its
   origin could not be told under an earlier rule (no rule recorded, or another), which is
   judged once more under the rule in force, its tries counted afresh (a bound
   repository's commit the person or Swarm made was of unknown origin before
   ``commit_origin``). A pass judges at most ``PER_PASS`` units, the rest the next pass.
2. Render. The writer writes ``taint:external`` only when an entry is written, so a
   lowered entry keeps its mark until this step re-renders it from the store: in each
   file holding lowered entries not rendered yet, each such entry still recorded below
   ``external`` gets its metadata line re-rendered without the mark by the one metadata
   renderer (``ddd_entry_lifecycle.meta_comment``), and a reference document loses the
   ``taint: external`` frontmatter line ``writer._render_block`` writes for it. The file
   is written through ``governed_edit.apply_user_edit`` (archive first, baseline revised,
   so the entry's corpus root is registered with its recorded basis). The rewrite is
   checked first: the entries, their cand markers and the unit identities the parsers
   read are the same, the only change being the removed marks, and the memory guard
   finds nothing in it the file does not already hold (a governed write redacts only
   new text, ``governed_edit.guarded_text``, so a line a later guard tightening flags
   is saved as it is); otherwise the file is left alone, the check that failed is
   logged and its units are recorded ``left:check``, rendered again at the next pass
   until ``MAX_TRIES`` renders left them. A file changed meanwhile is tried again at
   the next pass. A TIMELINE event's mark follows the section it is under ("Not
   injected", writer), not its basis; a link bullet always carries one (it names an
   outside page): neither is changed.

It runs only once the one-time migration of the in-file marks has run
(``untrusted_fence.migrate_in_file_markers_once``): that migration records every in-file
mark as ``external`` and would undo a lowering whose mark was not rendered yet.

The recall and prompt fence (``untrusted_fence``) reads ``unit_basis``, so a lowered entry
is delivered unfenced from the moment its row is lowered.

``python -m core.ingestion.basis_rederive --dry-run`` prints what a pass would lower and
which files' marks it would render, and writes nothing. Without ``--dry-run`` it runs the
pass now (``--limit``: units judged; default all).

Public: ``rederive``, ``main``, ``ensure_table``, ``PER_PASS``, ``MAX_TRIES``.
"""
from __future__ import annotations

import argparse
import json
import logging
import sqlite3
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

TABLE_DDL = """
CREATE TABLE IF NOT EXISTS basis_rederive (
  unit_id TEXT PRIMARY KEY,
  before TEXT NOT NULL,
  after TEXT NOT NULL CHECK (after IN ('inferred','external')),
  reason TEXT NOT NULL,
  tries INTEGER NOT NULL,
  final INTEGER NOT NULL,
  rendered TEXT,
  at TEXT NOT NULL,
  render_tries INTEGER NOT NULL DEFAULT 0,
  rule TEXT
);
"""
EVENT = "basis_rederived"
PER_PASS = 2000
MAX_TRIES = 3
ACTOR = "agent:basis-rederive"
_REASONS = {False: "own_work", True: "third_party", None: "origin_unknown"}
# (a unit whose judging raised is recorded "judge_failed", counted as a try like None)
# rendered: the mark is gone; or why the file was not changed for the unit
RENDERED, NO_MARK, NOT_FOUND, LEFT = "rendered", "no_mark", "not_found", "left"
LEFT_CHECK = LEFT + ":check"      # the rewrite would change more than the marks: retried

#: the reasons of an outcome that could not tell the origin: under an earlier rule
#: (``provenance.ORIGIN_RULE``) such a final outcome is judged once more
_UNTOLD = ("origin_unknown", "judge_failed")
_SELECT = ("SELECT b.unit_id AS unit_id, i.*, {tries} AS rederive_tries "
           "FROM unit_basis b JOIN ingestion_units u ON u.unit_id = b.unit_id "
           "JOIN ingestion_inbox i ON i.id = u.candidate_id {join} "
           "WHERE b.basis = 'external' {due}{cutoff} ORDER BY b.unit_id")
# due: never judged, not final, or final as untold under an earlier rule; the tries of an
# outcome under an earlier rule start again (rule: the column, or NULL on a table made
# before rules were recorded, read by a dry run)
_DUE = _SELECT.format(
    tries="CASE WHEN {rule} = ? THEN r.tries ELSE 0 END",
    join="LEFT JOIN basis_rederive r ON r.unit_id = b.unit_id",
    due="AND (r.unit_id IS NULL OR r.final = 0 OR (r.after = 'external' AND r.reason IN "
        + "(" + ",".join(f"'{u}'" for u in _UNTOLD) + ") AND COALESCE({rule}, '') <> ?))",
    cutoff="{cutoff}")
# a dry run on a store without the table yet: nothing is judged yet
_DUE_FIRST = _SELECT.format(tries="NULL", join="", due="", cutoff="{cutoff}")


def ensure_table(conn: sqlite3.Connection) -> None:
    conn.executescript(TABLE_DDL)
    # a table made before renders were retried, or before outcomes recorded their rule
    for ddl, present in (("render_tries INTEGER NOT NULL DEFAULT 0", _has_render_tries),
                         ("rule TEXT", _has_rule)):
        if not present(conn):
            try:
                conn.execute(f"ALTER TABLE basis_rederive ADD COLUMN {ddl}")
                conn.commit()
            except sqlite3.OperationalError:
                if not present(conn):       # not another pass adding it at the same time
                    raise


def _has_column(conn: sqlite3.Connection, column: str) -> bool:
    return any(r[1] == column for r in conn.execute("PRAGMA table_info(basis_rederive)"))


def _has_render_tries(conn: sqlite3.Connection) -> bool:
    return _has_column(conn, "render_tries")


def _has_rule(conn: sqlite3.Connection) -> bool:
    return _has_column(conn, "rule")


def _table(conn: sqlite3.Connection, name: str) -> bool:
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
                        (name,)).fetchone() is not None


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _migrated() -> bool:
    """Whether the one-time migration of the in-file marks has run (module doc)."""
    from .untrusted_fence import _marker_path
    try:
        return _marker_path().exists()
    except OSError:
        return False


def _origin(row: dict) -> bool | None:
    """Whether what the unit in *row* cites is third-party (True), own work (False) or of
    unknown origin (None), read from the one resolve the pipeline judges by
    (``pipeline_v2._resolved``: ``cited_origin``, recomputed from the unit's lineage)."""
    from . import pipeline_v2
    origin = pipeline_v2._resolved(row).cited_origin
    return False if origin == "own" else True if origin == "third_party" else None


def _due(conn: sqlite3.Connection, limit: int | None, before: str | None = None) -> list[dict]:
    from .provenance import ORIGIN_RULE
    # the backlog's cutoff: a unit that arrived since was judged by the one resolve
    cutoff = " AND i.created_at < ?" if before else ""
    params: list[Any] = []
    if _table(conn, "basis_rederive"):
        rule = "r.rule" if _has_rule(conn) else "NULL"
        sql = _DUE.format(rule=rule, cutoff=cutoff)
        params += [ORIGIN_RULE, ORIGIN_RULE]
    else:
        sql = _DUE_FIRST.format(cutoff=cutoff)
    if before:
        params.append(before)
    cur = conn.cursor()
    cur.row_factory = sqlite3.Row
    rows = cur.execute(sql + ("" if limit is None else f" LIMIT {int(limit)}"), params).fetchall()
    return [dict(r) for r in rows]


def _judge(rows: list[dict]) -> list[dict]:
    """One outcome per unit: ``{unit_id, after, reason, tries, final}``. A unit whose
    judging fails is a try that could not be told, as a store that could not be read."""
    out = []
    for row in rows:
        reason = None
        try:
            origin = _origin(row)
        except Exception:  # noqa: BLE001 -- one unit's failure is its own: a try, as untold
            logger.warning("CDF basis re-derive: %s could not be judged", row["unit_id"],
                           exc_info=True)
            origin, reason = None, "judge_failed"
        tries = int(row.get("rederive_tries") or 0) + 1
        out.append({"unit_id": str(row["unit_id"]),
                    "after": "inferred" if origin is False else "external",
                    "reason": reason or _REASONS[origin], "tries": tries,
                    "final": origin is not None or tries >= MAX_TRIES})
    return out


def _lowered_decision(text: Any) -> str | None:
    """The unit's decision *text* with its recorded basis lowered to ``inferred``, or None
    when it records another basis (or cannot be read). Serialized as the worker serializes
    it, so the text patterns other readers match stay the same."""
    try:
        decision = json.loads(text or "")
    except (TypeError, ValueError):
        return None
    vector = decision.get("version_vector") if isinstance(decision, dict) else None
    if not isinstance(vector, dict) or vector.get("basis") != "external":
        return None
    vector["basis"] = "inferred"
    return json.dumps(decision, ensure_ascii=False)


def _record(conn: sqlite3.Connection, outcomes: list[dict]) -> int:
    """Write *outcomes* in one transaction, each marked with the rule it was judged by;
    how many units were lowered."""
    from .provenance import ORIGIN_RULE
    now = _now()
    lowered = 0
    conn.execute("BEGIN IMMEDIATE")
    try:
        for o in outcomes:
            after = o["after"]
            if after == "inferred":
                cur = conn.execute("UPDATE unit_basis SET basis='inferred', recorded_at=? "
                                   "WHERE unit_id=? AND basis='external'", (now, o["unit_id"]))
                if cur.rowcount != 1:
                    continue        # moved meanwhile: left as it is, judged again if external
                lowered += 1
                # read inside this write transaction: no other writer can change it between
                # this read and the write, so the decision and unit_basis agree
                row = conn.execute("SELECT decision FROM ingestion_units WHERE unit_id=?",
                                   (o["unit_id"],)).fetchone()
                text = _lowered_decision(row[0] if row else None)
                if text is not None:
                    conn.execute("UPDATE ingestion_units SET decision=? WHERE unit_id=?",
                                 (text, o["unit_id"]))
            conn.execute(
                "INSERT INTO basis_rederive(unit_id,before,after,reason,tries,final,rendered,at,rule) "
                "VALUES(?,?,?,?,?,?,NULL,?,?) ON CONFLICT(unit_id) DO UPDATE SET after=excluded.after,"
                "reason=excluded.reason,tries=excluded.tries,final=excluded.final,at=excluded.at,"
                "rule=excluded.rule",
                (o["unit_id"], "external", after, o["reason"], o["tries"], int(o["final"]), now,
                 ORIGIN_RULE))
        conn.execute("COMMIT")
    except BaseException:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    return lowered


# ── step 2: the file marks follow the store ──────────────────────────────────


def _unmarked_lines(text: str, ids: set[str]) -> tuple[str, set[str], set[str]]:
    """(*text* with the ``taint:external`` mark of each entry whose own cand marker names
    one of *ids* re-rendered away, the ids whose mark was removed, the ids found at all).
    A lifecycle entry: its metadata line, re-rendered by ``meta_comment`` from its parsed
    fields without the taint (a line inside a code fence, or one whose other fields would
    not survive, is left). A reference document: its ``taint: external`` frontmatter line."""
    from core.ddd_entry_lifecycle import _ENTRY_RE, _META_RE, _scan_entry, meta_comment
    from .units import _MARKER
    removed: set[str] = set()
    found = {m for m in _MARKER.findall(text) if m in ids}
    lines = text.split("\n")
    if lines and lines[0].strip() == "---":
        try:
            close = next(k for k in range(1, len(lines)) if lines[k].strip() == "---")
        except StopIteration:
            close = 0
        head = lines[1:close]
        cand = next((ln.split(":", 1)[1].strip() for ln in head
                     if ln.startswith("ingestion_candidate:")), "")
        if close and cand in ids:
            found.add(cand)
            keep = [ln for ln in head if ln.strip() != "taint: external"]
            if len(keep) != len(head):
                lines[1:close] = keep
                removed.add(cand)
            return "\n".join(lines), removed, found
    fenced, inside = set(), False
    for k, ln in enumerate(lines):
        if ln.lstrip().startswith(("```", "~~~")):
            inside = not inside
            fenced.add(k)
        elif inside:
            fenced.add(k)
    i = 0
    while i < len(lines):
        if i in fenced or not _ENTRY_RE.match(lines[i]):
            i += 1
            continue
        text_end, meta_idx, span_end = _scan_entry(lines, i)
        own = {m for m in _MARKER.findall("\n".join(lines[i:text_end])) if m in ids}
        if own and meta_idx is not None and meta_idx not in fenced:
            m = _META_RE.match(lines[meta_idx])
            if m and m.group(5) == "external":
                new = _meta_without_taint(m, meta_comment)
                if new:
                    indent = lines[meta_idx][:len(lines[meta_idx]) - len(lines[meta_idx].lstrip())]
                    lines[meta_idx] = indent + new.lstrip()
                    removed |= own
        i = max(span_end, i + 1)
    return "\n".join(lines), removed, found


def _meta_without_taint(m, meta_comment) -> str:
    """The metadata line *m* matched, re-rendered without its taint; "" when a field would
    not survive (an unparseable valid_until) or nothing else is set."""
    from datetime import date
    until = m.group(6)
    valid_until = None
    if until:
        try:
            valid_until = date.fromisoformat(until)
        except ValueError:
            return ""
    superseded = (m.group(7) or "").strip() or None
    if superseded == "null":
        superseded = None
    return meta_comment(source=m.group(4) or "", taint="", valid_until=valid_until,
                        superseded_by=superseded)


def _beyond_marks(path: Path, before: str, after: str, removed: set[str], workspace: Path) -> str:
    """The check *after* fails, "" when it differs from *before* only by the removed
    marks: the entries both parsers read (taint aside, which must be gone exactly for
    *removed*; ``entries``), the cand markers (``cand_markers``), the unit identities
    (``identities``), no removed mark left (``mark_kept``); and a governed write saves
    *after* as it is, the memory guard finding nothing in it *before* does not already
    hold (``memory_guard``)."""
    from core.ddd_entry_lifecycle import parse_entries
    from .governed_edit import guarded_text
    from .units import _MARKER, parse_text

    def entries(text):
        return [(e.title, e.section, e.raw_text, e.source, e.valid_until, e.superseded_by)
                for skip in (True, False) for e in parse_entries(text, skip_h3_spans=skip)]

    if entries(before) != entries(after):
        return "entries"
    if _MARKER.findall(before) != _MARKER.findall(after):
        return "cand_markers"
    rel = str(path.relative_to(workspace)) if path.is_relative_to(workspace) else path.name
    ids_before = [u.identity for u in parse_text(before, path.name, rel=rel)]
    if ids_before != [u.identity for u in parse_text(after, path.name, rel=rel)]:
        return "identities"
    still = {m for m in _MARKER.findall(after) if m in removed}
    if still and _unmarked_lines(after, still)[1]:
        return "mark_kept"               # a mark survived the rewrite
    return "" if guarded_text(after, before) == after else "memory_guard"


def _pending(conn: sqlite3.Connection) -> dict[str, set[str]]:
    """``{file: unit ids}`` of the lowered units whose file mark is not rendered yet: never
    tried, or left by the check fewer than ``MAX_TRIES`` times (a table made before
    renders were retried, read by a dry run, counts none)."""
    tries = "render_tries" if _has_render_tries(conn) else "0"
    ids = [str(r[0]) for r in conn.execute(
        "SELECT unit_id FROM basis_rederive WHERE after = 'inferred' AND (rendered IS NULL OR "
        f"(rendered = ? AND {tries} < ?))", (LEFT_CHECK, MAX_TRIES))]
    return _files_of(conn, ids)


def _files_of(conn: sqlite3.Connection, ids: list[str]) -> dict[str, set[str]]:
    """``{file: unit ids}``: the file each unit was written to, as its write plan recorded
    it, else as the writer derives it from the unit's decision (a reference document's
    file inside its folder: ``writer._target_path``); "" when neither can be read."""
    from .writer import _target_path, _relative
    out: dict[str, set[str]] = defaultdict(set)
    if not ids:
        return {}
    rows = conn.execute(
        "SELECT u.unit_id, u.decision, u.claim_group, (SELECT w.target_path FROM ingestion_writes w "
        "WHERE w.op_id = 'ingestion:' || u.unit_id AND w.step <> 'abandoned' LIMIT 1) "
        "FROM ingestion_units u WHERE u.unit_id IN (SELECT value FROM json_each(?))",
        (json.dumps(sorted(ids)),)).fetchall()
    for unit_id, decision, group, written in rows:
        rel = str(written or "")
        if not rel:
            try:
                value = json.loads(decision or "{}")
                claim = json.loads(group or "{}")
                if isinstance(value, dict) and value.get("destination"):
                    rel = _relative(_target_path(value, str(unit_id),
                                                 claim if isinstance(claim, dict) else {}))
            except (TypeError, ValueError):
                rel = ""
        out[rel].add(str(unit_id))
    return dict(out)


def _below_external(conn: sqlite3.Connection, ids: set[str]) -> set[str]:
    """Of *ids*, those ``unit_basis`` records below ``external`` now (read just before the
    file is rendered: a row raised back meanwhile keeps its mark)."""
    if not ids:
        return set()
    rows = conn.execute("SELECT unit_id FROM unit_basis WHERE unit_id IN (SELECT value FROM "
                        "json_each(?)) AND basis <> 'external'", (json.dumps(sorted(ids)),))
    return {str(r[0]) for r in rows}


def _render_file(workspace: Path, rel: str, ids: set[str], conn: sqlite3.Connection, *,
                 dry_run: bool, assume: frozenset[str] = frozenset()) -> dict[str, str] | None:
    """``{unit id: rendered outcome}`` for the units *ids* in the file *rel*, its marks
    rendered from the store (module doc); None when the file is to be tried again.
    *assume*: units read as lowered (the dry run's, which lowers nothing)."""
    from .governed_edit import apply_user_edit, revision_of
    from .api import StaleRevision
    from .contracts_v2 import TIMELINE_PATH
    if not rel or rel == TIMELINE_PATH:
        return {u: NOT_FOUND if not rel else NO_MARK for u in ids}
    path = workspace / rel
    try:
        before = path.read_text(encoding="utf-8")
    except (FileNotFoundError, IsADirectoryError, NotADirectoryError):
        return {u: NOT_FOUND for u in ids}
    except (OSError, UnicodeError):
        logger.warning("CDF basis re-derive: %s unreadable; rendered next pass", rel, exc_info=True)
        return None
    revision = revision_of(path)
    wanted = _below_external(conn, ids) | (ids & assume)
    after, removed, found = _unmarked_lines(before, wanted)
    outcome = {u: (RENDERED if u in removed else NO_MARK if u in found else NOT_FOUND) for u in ids}
    outcome.update({u: LEFT + ":basis_changed" for u in ids - wanted})
    if not removed:
        return outcome
    failed = _beyond_marks(path, before, after, removed, workspace)
    if failed:
        logger.warning("CDF basis re-derive: rendering %s would change more than its marks "
                       "(check %s failed); left", rel, failed)
        return {u: (LEFT_CHECK if v == RENDERED else v) for u, v in outcome.items()}
    if dry_run:
        return outcome
    try:
        apply_user_edit(path, after.encode("utf-8"), expected_revision=revision, actor=ACTOR)
    except StaleRevision:
        logger.info("CDF basis re-derive: %s changed meanwhile; rendered next pass", rel)
        return None
    except PermissionError:
        return {u: (LEFT + ":not_governed" if v == RENDERED else v) for u, v in outcome.items()}
    except Exception:  # noqa: BLE001 -- the file is tried again next pass
        logger.warning("CDF basis re-derive: writing %s failed; rendered next pass", rel,
                       exc_info=True)
        return None
    return outcome


def _render(conn: sqlite3.Connection, workspace: Path, *, dry_run: bool,
            extra: dict[str, set[str]] | None = None) -> dict[str, dict[str, str]]:
    """Step 2 over every file with lowered units not rendered yet (and, for a dry run,
    *extra*: the units the pass would lower, read as lowered); ``{file: {unit id:
    outcome}}``."""
    files = _pending(conn) if _table(conn, "basis_rederive") else {}
    assume = frozenset(u for ids in (extra or {}).values() for u in ids)
    for rel, ids in (extra or {}).items():
        files.setdefault(rel, set()).update(ids)
    done: dict[str, dict[str, str]] = {}
    for rel in sorted(files):
        outcome = _render_file(workspace, rel, files[rel], conn, dry_run=dry_run, assume=assume)
        if outcome is None:
            continue
        done[rel] = outcome
        if dry_run:
            continue
        conn.execute("BEGIN IMMEDIATE")
        try:
            conn.executemany("UPDATE basis_rederive SET rendered=?, render_tries=render_tries+1 "
                             "WHERE unit_id=?", [(v, u) for u, v in outcome.items()])
            conn.execute("COMMIT")
        except BaseException:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise
        left = sorted(u for u, v in outcome.items() if v == LEFT_CHECK)
        if left:
            spent = [str(r[0]) for r in conn.execute(
                "SELECT unit_id FROM basis_rederive WHERE unit_id IN (SELECT value FROM json_each(?)) "
                "AND render_tries >= ? ORDER BY unit_id", (json.dumps(left), MAX_TRIES))]
            if spent:
                logger.warning("CDF basis re-derive: %s left by the check %d times, not rendered "
                               "again: %s", rel, MAX_TRIES, ", ".join(spent))
            if len(spent) < len(left):
                logger.info("CDF basis re-derive: %s rendered again next pass", rel)
    return done


def rederive(conn: sqlite3.Connection, workspace_root: Path | str, *, dry_run: bool = False,
             limit: int | None = PER_PASS, before: str | None = None) -> dict[str, Any]:
    """One pass (module doc): judge at most *limit* units (None: all) of the candidates
    that arrived *before* (ISO time; None: any), lower the own-work ones, render the marks
    of the lowered units' files. *dry_run*: judge and report only.
    Returns ``{judged, lowered, kept, untold, units, files}`` (``units``: the outcome per
    unit judged; ``files``: per file, the outcome per unit rendered)."""
    root = Path(workspace_root)
    empty = {"judged": 0, "lowered": 0, "kept": 0, "untold": 0, "units": [], "files": {}}
    if not _table(conn, "unit_basis") or not _migrated():
        return empty
    if not dry_run:
        ensure_table(conn)
    outcomes = _judge(_due(conn, limit, before))
    lowered = 0
    if outcomes and not dry_run:
        lowered = _record(conn, outcomes)
    elif dry_run:
        lowered = sum(o["after"] == "inferred" for o in outcomes)
    # the dry run lowers nothing: its render step reads the units it would lower as lowered
    would = (_files_of(conn, [o["unit_id"] for o in outcomes if o["after"] == "inferred"])
             if dry_run else None)
    files = _render(conn, root, dry_run=dry_run, extra=would)
    result = {"judged": len(outcomes), "lowered": lowered,
              "kept": sum(o["after"] == "external" and o["final"] for o in outcomes),
              "untold": sum(not o["final"] for o in outcomes),
              "units": [{k: o[k] for k in ("unit_id", "after", "reason", "final")} for o in outcomes],
              "files": files}
    if not dry_run and (outcomes or files):
        detail = {k: result[k] for k in ("judged", "lowered", "kept", "untold")}
        detail["rendered"] = sum(v == RENDERED for f in files.values() for v in f.values())
        conn.execute("INSERT INTO ingestion_events(at,kind,detail) VALUES (?,?,?)",
                     (_now(), EVENT, json.dumps(detail, sort_keys=True)))
        conn.commit()
        logger.info("CDF basis re-derive: %s", detail)
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m core.ingestion.basis_rederive",
        description="Re-derive, once per entry, the external basis recorded under the earlier "
                    "trust rule: own work becomes inferred, and its file mark is rendered away.")
    parser.add_argument("--dry-run", action="store_true",
                        help="print what would be lowered and rendered, and write nothing")
    parser.add_argument("--limit", type=int, default=None,
                        help="judge at most this many units (default: all)")
    parser.add_argument("--units", action="store_true", help="print one line per unit judged")
    parser.add_argument("--before", default=None,
                        help="only units whose candidate arrived before this ISO time")
    args = parser.parse_args(argv)
    from config import get_swarmws
    from .store import connect_ro, connect_rw
    conn = connect_ro() if args.dry_run else connect_rw()
    try:
        if not _migrated():
            print("waits for the one-time migration of the in-file marks (the CDF worker's start)")
            return 0
        result = rederive(conn, Path(get_swarmws()), dry_run=args.dry_run, limit=args.limit,
                          before=args.before)
    finally:
        conn.close()
    if args.units:
        for unit in result["units"]:
            print(json.dumps(unit, ensure_ascii=False, sort_keys=True))
    for rel, outcome in sorted(result["files"].items()):
        counts: dict[str, int] = defaultdict(int)
        for value in outcome.values():
            counts[value] += 1
        print(json.dumps({"file": rel, **counts}, ensure_ascii=False, sort_keys=True))
    verb = "would lower" if args.dry_run else "lowered"
    print(f"{result['judged']} units judged; {verb} {result['lowered']} to inferred; "
          f"{result['kept']} stay external; {result['untold']} judged again next pass")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
