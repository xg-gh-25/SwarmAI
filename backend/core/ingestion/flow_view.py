"""Read-only queries behind the Cognition flow view, written for a person to read.

The view answers, in this order: what did SwarmAI learn, where did it land, how was each
item decided, and is anything wrong (design docs/design/2026-10-30-cdf-flow-view.md).

- ``landed_overview(window)``: the outcome totals, where written and reinforced units
  landed (store / project / file), the counts each decision step let through, dropped or
  moved, the few anomalies worth a person's look, what was learned per bucket and source
  (``learned_by_source``; the sources of SOURCE_GROUPS, the rest as ``other``) and the
  workspace's project Brains (``brains``, so a Brain that learned nothing is named too).
- ``list_units(filters, page)``: one row per unit with its whole title and text, where it
  landed, the relation the producing agent declared and the reason code with its group,
  its visible ID (an Evolution entry's number and the numbers a class holds, entry_ids),
  and whether the person can withdraw it (``can_redact`` / ``redaction_anchor``). Window
  ``all`` lists a scope (a file, a Brain, a place) whatever its age.
- ``reason_group(state, reason)``: the one mapping from a stored outcome to the step that
  produced it; the frontend phrases a group, it never re-derives one.

Same safety as ``queries``: ``mode=ro`` connections, parameterised SQL, every text
secret-redacted and capped, pages of at most 50.
"""
from __future__ import annotations

from contextlib import closing
from pathlib import Path

from config import get_swarmws
from datetime import timedelta
import json
import re
import sqlite3
from typing import Any

from . import entry_ids, queries
from core.memory_guard import MemoryGuard

from .contracts_v2 import PARKED_DEFER_REASONS
from .queries import _MAX_FIELD_BYTES, _WINDOWS, _clip_utf8, _iso, _json, _table_exists, _utc_now

# the .context files the prompt carries every turn (of TIMELINE, only its month summaries);
# a project's DDD and the General Brain / Library are recalled
EVERY_TURN_STORES = ("MEMORY", "EVOLUTION", "STEERING", "USER", "TOOLS", "TIMELINE")
PROJECT_STORES = ("DDD",)
GENERAL_STORES = ("COMMON_DDD", "KNOWLEDGE")
PLACES = {"every_turn": EVERY_TURN_STORES, "project": PROJECT_STORES, "general": GENERAL_STORES}

# which decision step produced an outcome (pipeline_v2.run_unit_v2, worker, store migrations)
# an event titled as a commit subject (contracts_v2.commit_shaped) is a shape check too
_BASIC = frozenset({"noisy", "credentialed_url", "malformed_payload", "commit_title"})
# a Hive lesson about a project other than its run's Brain (pipeline_v2: project_outside_brain)
_PLACE = frozenset({"project_outside_brain"})
# a project that did not exist was dropped before the General Brain took these (D7)
_NO_PROJECT = frozenset({"unknown_project", "todo_without_project"})
#: ``brain_rule``: a unit kept out of STEERING as a Brain rule's words, before Brain rules
#: were retired (design 2026-12-01-project-agent-from-ddd §4); only old ledger rows carry it
_KNOWN = frozenset({"already_exists", "brain_rule"})
_WITHDRAWN = frozenset({"withdrawn"})          # the same as what the user withdrew
_OLDER = frozenset({"older_than_existing"})    # an existing entry is newer
_BACKLOG = frozenset({"discarded_backlog"})
# reasons only the retired v1 quality reviewer and card 3 produced (deleted 2026-10-30)
_RETIRED = frozenset({"retired_v1", "speculative", "not_atomic", "volatile", "not_grounded",
                      "not_significant", "not_self_contained", "unrenderable", "not_durable",
                      "untyped", "no_judgment_value", "conflict_unresolved",
                      "self_contradictory", "conflicts_stronger", "destination_mismatch"})
_WAITING_STATES = ("queued", "judged", "writing", "deferred")
_NOT_KEPT_STATES = ("rejected", "merged", "expired_unprocessed")
OUTCOMES = ("all", "new", "adds", "reinforced", "not_kept", "waiting")
# the sources the view names on its own; every other one (S0, S2, S5, a legacy name) is "other"
SOURCE_GROUPS = ("S1", "S3", "S4", "S6", "S7")
# the filters that make a window-free ("all") list a scope rather than the whole store
SCOPE_FILTERS = ("place", "store", "project", "path", "path_prefix")

_OUTCOME_SQL = {
    "all": "1=1",
    "new": "u.state='written' AND COALESCE(u.reason,'')<>'adds'",
    "adds": "u.state='written' AND u.reason='adds'",
    "reinforced": "u.state='reinforced'",
    "not_kept": f"u.state IN ({','.join(repr(s) for s in _NOT_KEPT_STATES)})",
    "waiting": f"u.state IN ({','.join(repr(s) for s in (*_WAITING_STATES, 'failed_poison'))})",
}
_STORE = "json_extract(u.destination,'$.store')"
# where a unit really landed: a reinforcement strengthens the entry it is the same as,
# which may sit in another file than the unit's destination (pipeline_v2._same_entry)
_LANDED_PATH = ("COALESCE(CASE WHEN u.state='reinforced' THEN "
                "json_extract(u.decision,'$.version_vector.same_path') END, "
                "json_extract(u.destination,'$.relative_path'))")
_PROJECT_NAME = re.compile(r"^[\w .\-/]{1,80}$")
_KEYWORD_CANDIDATES = 5000


def reason_group(state: str | None, reason: str | None) -> str:
    """The step behind one stored outcome: ``new`` / ``adds`` / ``reinforced`` (kept),
    ``basic`` / ``place`` / ``known`` / ``withdrawn`` / ``older`` (not kept, live steps),
    ``no_project`` / ``backlog`` / ``retired`` (not kept, earlier versions), ``other``,
    ``waiting`` / ``failed`` / ``expired``. A written unit adds to an entry only when it
    says so (reason ``adds``); every other write, a v1 one too, is new."""
    reason = reason or ""
    if state == "written":
        return "adds" if reason == "adds" else "new"
    if state == "reinforced":
        return "reinforced"
    if state in _WAITING_STATES:
        return "waiting"
    if state == "failed_poison":
        return "failed"
    if state == "expired_unprocessed":
        return "expired"
    if state == "merged":
        return "known"
    for group, codes in (("basic", _BASIC), ("place", _PLACE), ("known", _KNOWN),
                         ("withdrawn", _WITHDRAWN), ("older", _OLDER), ("no_project", _NO_PROJECT),
                         ("backlog", _BACKLOG), ("retired", _RETIRED)):
        if reason in codes:
            return group
    return "other"


_FIRST_LINE_MARKS = re.compile(r"^\s*(?:[-*]\s*)?(?:\[[^\]]*\]\s*)?")


def declared_target(ref: Any) -> str | None:
    """The entry an agent's ``same`` / ``adds`` names, as a reader sees it: the
    ``<id> | <first line>`` declaration without its id, list marker, type tag or bold."""
    if not isinstance(ref, str) or not ref.strip():
        return None
    text = ref.split("|", 1)[1] if "|" in ref else ref
    text = _FIRST_LINE_MARKS.sub("", text.strip().splitlines()[0] if text.strip() else "")
    text = text.replace("**", "").strip()
    return _clip_utf8(text, 240) or None


_KEPT_GROUPS = ("new", "adds")
_NOT_KEPT_GROUPS = ("basic", "place", "known", "withdrawn", "older", "no_project", "backlog",
                    "retired", "other", "expired")


def _bucket_keys(window: str) -> tuple[int, list[str]]:
    """The trend buckets of *window*, oldest first, as UTC ISO prefixes: hours for 24h,
    days for 7d and 30d (``created_at`` is UTC ISO, so a prefix is its bucket)."""
    now = _utc_now()
    if window == "24h":
        start = now.replace(minute=0, second=0, microsecond=0) - timedelta(hours=23)
        return 13, [(start + timedelta(hours=h)).strftime("%Y-%m-%dT%H") for h in range(24)]
    days = 7 if window == "7d" else 30
    start = now.date() - timedelta(days=days - 1)
    return 10, [(start + timedelta(days=d)).isoformat() for d in range(days)]


def _fold(counts: dict[str, int]) -> dict[str, int]:
    """Captured / learned / reinforced / not kept from per-group counts."""
    return {"captured": sum(counts.values()),
            "learned": sum(counts.get(g, 0) for g in _KEPT_GROUPS),
            "reinforced": counts.get("reinforced", 0),
            "not_kept": sum(counts.get(g, 0) for g in _NOT_KEPT_GROUPS)}


def _since(window: str) -> str:
    if window not in _WINDOWS:
        raise ValueError("window must be one of 24h, 7d, 30d")
    return _iso(_utc_now() - _WINDOWS[window])


def _clean(value: Any, maximum: int = _MAX_FIELD_BYTES) -> str:
    """*value* secret-redacted (scanned whole, then capped at the detail page size)."""
    if not isinstance(value, str):
        return ""
    return _clip_utf8(MemoryGuard().scan(value).sanitized_content, maximum)


def _scrub(value: Any) -> Any:
    """Every string leaf of a response secret-redacted (an allowlist by construction: a
    field added later is scanned too)."""
    if isinstance(value, dict):
        return {key: _scrub(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_scrub(item) for item in value]
    return _clean(value) if isinstance(value, str) else value


def _landing(path: str | None, store: str | None, project: str | None) -> tuple[str | None, str | None]:
    """The store and project of the file a unit landed in (*path*): a project's file names
    its Brain by its folder, whatever the unit declared; a reinforcement of an entry
    elsewhere names that file's store."""
    if not path:
        return store, project
    if path.startswith(".context/"):
        stem = Path(path).stem.upper()
        return (stem if stem in EVERY_TURN_STORES else store), None
    if path.startswith("Projects/"):
        parts = path.split("/")
        return "DDD", parts[1] if len(parts) > 1 else project
    return store, project


def _unit_fields(claim: Any) -> dict[str, Any]:
    """Title, text, kind, type and scope of one stored unit (v2 claim groups; a v1 one
    carries only ``text``). Title and text are whole (the list clamps them visually);
    only a field over the detail page size is capped, the detail view pages the rest."""
    claim = claim if isinstance(claim, dict) else {}
    kind = claim.get("kind") or "cognition"
    kind_type = (claim.get("type") or claim.get("event_kind") or claim.get("reference_kind"))
    text = claim.get("what") or claim.get("summary") or claim.get("text")
    scope = claim.get("scope")
    return {
        "kind": str(kind), "type": str(kind_type) if isinstance(kind_type, str) else None,
        "title": _clean(claim.get("title")), "text": _clean(text),
        "scope": _clean(scope, 200) or None,
        "same": declared_target(_clean(claim.get("same"))),
        "adds": declared_target(_clean(claim.get("adds"))),
    }


def source_group(source: Any) -> str:
    """The source a bar segment is drawn as: one of SOURCE_GROUPS, else ``other``."""
    return str(source) if str(source) in SOURCE_GROUPS else "other"


def _brains() -> list[str]:
    """The workspace's project Brains by name (core.project_registry); none when the
    workspace cannot be read."""
    try:
        from core.project_registry import list_project_names
        return list_project_names()
    except OSError:
        return []


def landed_overview(window: str = "24h") -> dict[str, Any]:
    """Outcome totals, where kept units landed, step counts and anomalies for *window*."""
    since = _since(window)
    base = "FROM ingestion_units u JOIN ingestion_inbox i ON i.id=u.candidate_id WHERE i.created_at >= ?"
    parked = sorted(PARKED_DEFER_REASONS)
    with closing(queries.connect_ro()) as conn:
        conn.row_factory = sqlite3.Row
        outcome_source_rows = conn.execute(
            f"""SELECT u.state AS state, u.reason AS reason,
                       COALESCE(i.source_v2, i.source) AS source, COUNT(*) AS n
                {base} GROUP BY 1,2,3""", (since,)).fetchall()
        # the trend: per bucket of the window; and the window before, to compare with
        width, keys = _bucket_keys(window)
        bucket_rows = conn.execute(
            f"""SELECT substr(i.created_at, 1, {width}) AS b, u.state AS state, u.reason AS reason,
                       COALESCE(i.source_v2, i.source) AS source, COUNT(*) AS n
                FROM ingestion_units u JOIN ingestion_inbox i ON i.id=u.candidate_id
                WHERE i.created_at >= ? GROUP BY 1,2,3,4""", (keys[0],)).fetchall()
        # the distinct origins (commits, runs, sessions) what was learned came from (a written
        # unit is always learned: reason_group gives it new or adds)
        ref_rows = conn.execute(
            f"""SELECT DISTINCT COALESCE(i.source_v2, i.source) AS source, i.source_ref AS ref
                {base} AND u.state='written'""", (since,)).fetchall()
        previous_since = _iso(_utc_now() - 2 * _WINDOWS[window])
        previous_rows = conn.execute(
            """SELECT u.state AS state, u.reason AS reason, COUNT(*) AS n
               FROM ingestion_units u JOIN ingestion_inbox i ON i.id=u.candidate_id
               WHERE i.created_at >= ? AND i.created_at < ? GROUP BY 1,2""",
            (previous_since, since)).fetchall()
        earliest = conn.execute("SELECT MIN(created_at) FROM ingestion_inbox").fetchone()[0]
        source_rows = conn.execute(
            f"SELECT COALESCE(i.source_v2, i.source) AS source, COUNT(*) AS n {base} GROUP BY 1",
            (since,)).fetchall()
        landed_rows = conn.execute(
            f"""SELECT {_STORE} AS store, json_extract(u.destination,'$.project') AS project,
                       json_extract(u.destination,'$.relative_path') AS dest_path,
                       {_LANDED_PATH} AS path, u.state AS state, COUNT(*) AS n
                {base} AND u.state IN ('written','reinforced') GROUP BY 1,2,3,4,5""",
            (since,)).fetchall()
        moved_rows = conn.execute(
            f"""SELECT json_extract(u.destination,'$.rerouted_from') AS src, {_STORE} AS dst,
                       u.state AS state, COUNT(*) AS n
                {base} AND json_extract(u.destination,'$.rerouted_from') IS NOT NULL
                GROUP BY 1,2,3""", (since,)).fetchall()
        # waiting on purpose (a parked deferral waits for its section or its Brain's setup,
        # no retry) is not late
        waiting_long = int(conn.execute(
            f"""SELECT COUNT(*) FROM ingestion_units u JOIN ingestion_inbox i ON i.id=u.candidate_id
               WHERE u.state IN ('queued','judged','writing','deferred') AND i.created_at < ?
               AND NOT (u.state='deferred' AND COALESCE(u.defer_reason, u.reason, '')
                        IN ({','.join('?' * len(parked))}))""",
            (_iso(_utc_now() - timedelta(hours=24)), *parked)).fetchone()[0])
        links_skipped = 0
        if _table_exists(conn, "ingestion_events"):
            links_skipped = int(conn.execute(
                """SELECT COUNT(*) FROM ingestion_events
                   WHERE resolved=0 AND at >= ? AND kind='relation_skipped'""",
                (since,)).fetchone()[0])
        # the 30-day cleanup is kept when nothing older than its cutoff (plus the day it
        # runs) is left; no timestamp of its run is recorded anywhere
        oldest_row = conn.execute("SELECT MIN(created_at) FROM ingestion_inbox").fetchone()
        overdue = int(conn.execute("SELECT COUNT(*) FROM ingestion_inbox WHERE created_at < ?",
                                   (_iso(_utc_now() - timedelta(days=31)),)).fetchone()[0])

    groups: dict[str, int] = {}
    reasons: dict[str, dict[str, int]] = {}
    outcome_rows: dict[tuple[Any, Any], dict[str, Any]] = {}
    for row in outcome_source_rows:
        entry = outcome_rows.setdefault((row["state"], row["reason"]),
                                        {"state": row["state"], "reason": row["reason"], "n": 0})
        entry["n"] += int(row["n"])
    for row in outcome_rows.values():
        group = reason_group(row["state"], row["reason"])
        groups[group] = groups.get(group, 0) + int(row["n"])
        code = str(row["reason"] or row["state"] or "-")
        reasons.setdefault(group, {})
        reasons[group][code] = reasons[group].get(code, 0) + int(row["n"])
    total = sum(groups.values())
    kept_new, kept_adds = groups.get("new", 0), groups.get("adds", 0)
    not_kept = sum(groups.get(g, 0) for g in ("basic", "place", "known", "withdrawn", "older",
                                                "no_project", "backlog", "retired", "other", "expired"))
    waiting = groups.get("waiting", 0) + groups.get("failed", 0)

    landed_map: dict[tuple[str, str | None, str | None], dict[str, Any]] = {}
    for row in landed_rows:
        # the Brain is the file it landed in, never the name the unit declared: a unit that
        # named a project that does not exist ("CDF") but was written into SwarmAI's
        # documents belongs to SwarmAI (the row a click opens filters by that path)
        store, project = _landing(row["path"], str(row["store"] or "-"), row["project"])
        key = (store, project, row["path"])
        entry = landed_map.setdefault(key, {"store": store, "project": project, "path": row["path"],
                                            "written": 0, "reinforced": 0})
        entry["written" if row["state"] == "written" else "reinforced"] += int(row["n"])
    landed = sorted(landed_map.values(), key=lambda r: (-(r["written"] + r["reinforced"]), str(r["path"])))
    moved_all = sum(int(r["n"]) for r in moved_rows)
    # what went into a brain instead of an every-turn file and was written there
    moved: dict[tuple[str, str], int] = {}
    for row in moved_rows:
        if row["state"] == "written":
            key = (str(row["src"]), str(row["dst"]))
            moved[key] = moved.get(key, 0) + int(row["n"])

    projects = {str(r["project"]) for r in landed if r["store"] == "DDD" and r["project"]}
    spellings = sorted({p for p in projects
                        if _PROJECT_NAME.match(p)
                        and any(q != p and q.casefold() == p.casefold() for q in projects)})
    db_bytes = 0
    try:
        db_bytes = queries.ingestion_db_path().stat().st_size
    except OSError:
        pass
    oldest = oldest_row[0] if oldest_row else None
    attention: list[dict[str, Any]] = []
    if groups.get("failed"):
        attention.append({"code": "failed", "count": groups["failed"]})
    if waiting_long:
        attention.append({"code": "waiting_long", "count": waiting_long})
    if overdue:
        attention.append({"code": "cleanup_overdue", "count": overdue, "bytes": db_bytes, "since": oldest})
    if links_skipped:
        attention.append({"code": "links_skipped", "count": links_skipped})
    if spellings:
        attention.append({"code": "spelling", "count": len(spellings), "example": ", ".join(spellings)})

    per_bucket: dict[str, dict[str, int]] = {key: {} for key in keys}
    by_source: dict[str, dict[str, int]] = {key: {g: 0 for g in (*SOURCE_GROUPS, "other")} for key in keys}
    for row in bucket_rows:
        if row["b"] in per_bucket:
            group = reason_group(row["state"], row["reason"])
            per_bucket[row["b"]][group] = per_bucket[row["b"]].get(group, 0) + int(row["n"])
            if group in _KEPT_GROUPS:
                by_source[row["b"]][source_group(row["source"])] += int(row["n"])
    series = [{"bucket": key, **_fold(per_bucket[key]), "learned_by_source": by_source[key]}
              for key in keys]
    # the window's own learned totals per source, read from the window's rows as "totals"
    # are: the series holds whole buckets from the first one that starts inside the
    # window, so it may hold less than the window, never more
    learned_sources = {g: 0 for g in (*SOURCE_GROUPS, "other")}
    for row in outcome_source_rows:
        if reason_group(row["state"], row["reason"]) in _KEPT_GROUPS:
            learned_sources[source_group(row["source"])] += int(row["n"])
    # one origin counts once per group: "other" holds several sources that may share one
    refs = {(source_group(row["source"]), row["ref"]) for row in ref_rows if row["ref"]}
    learned_refs = {g: sum(1 for group, _ in refs if group == g) for g in (*SOURCE_GROUPS, "other")}
    previous_counts: dict[str, int] = {}
    for row in previous_rows:
        group = reason_group(row["state"], row["reason"])
        previous_counts[group] = previous_counts.get(group, 0) + int(row["n"])
    # a window that reaches before the first item has no full period to compare with
    previous = _fold(previous_counts) if earliest and str(earliest) <= previous_since else None

    return _scrub({
        "window": window, "since": since, "total": total,
        "series": series, "previous": previous,
        "totals": {"new": kept_new, "adds": kept_adds, "reinforced": groups.get("reinforced", 0),
                   "not_kept": not_kept, "waiting": waiting},
        "groups": groups, "reasons": reasons,
        "sources": {str(r["source"]): int(r["n"]) for r in source_rows},
        "steps": {
            "captured": total,
            "basic_dropped": groups.get("basic", 0),
            "place_dropped": groups.get("place", 0),
            "moved": moved_all,
            "reinforced": groups.get("reinforced", 0),
            "known": groups.get("known", 0),
            "withdrawn": groups.get("withdrawn", 0),
            "older": groups.get("older", 0),
            "written": kept_new + kept_adds,
        },
        "landed": landed,
        "moved": [{"from": src, "to": dst, "count": n} for (src, dst), n in sorted(moved.items())],
        "attention": attention,
        "store_bytes": db_bytes, "oldest_at": oldest,
        "learned_sources": learned_sources, "learned_refs": learned_refs,
        "brains": _brains(),
    })


def list_units(filters: dict[str, Any] | None = None, page: int = 1) -> dict[str, Any]:
    """One readable row per unit, newest first, filtered by outcome, source, place,
    store / project / path / path prefix (a landed row: where the unit really landed),
    keyword and window (``all``: no age limit, only with a scope); pages of at most 50. A
    keyword matches the redacted text only, so a search cannot confirm a secret the view
    does not show; an entry number (``C225``) also matches the entry that has it and the
    class entries that hold it."""
    filters = dict(filters or {})
    page = max(1, int(page or 1))
    page_size = min(50, max(1, int(filters.get("page_size") or 25)))
    outcome = filters.get("outcome") or "all"
    if outcome not in _OUTCOME_SQL:
        raise ValueError(f"outcome must be one of {', '.join(OUTCOMES)}")
    window = filters.get("window") or "24h"
    if window == "all":
        # a scope's entries whatever their age; never the whole store
        if not any(filters.get(name) for name in SCOPE_FILTERS):
            raise ValueError("window all needs a scope: place, store, project, path or path_prefix")
        clauses, params = [_OUTCOME_SQL[outcome]], []
    else:
        clauses = ["i.created_at >= ?", _OUTCOME_SQL[outcome]]
        params = [_since(window)]
    place = filters.get("place")
    if place:
        if place not in PLACES:
            raise ValueError("place must be one of every_turn, project, general")
        stores = PLACES[place]
        clauses.append(f"{_STORE} IN ({','.join('?' * len(stores))})")
        params.extend(stores)
    for name, column in (("source", "COALESCE(i.source_v2, i.source)"), ("store", _STORE),
                         ("project", "json_extract(u.destination,'$.project')"),
                         ("path", _LANDED_PATH)):
        value = filters.get(name)
        if value:
            clauses.append(f"{column} = ?")
            params.append(value)
    prefix = filters.get("path_prefix")
    if prefix:
        # case-sensitive (LIKE is not): Projects/swarmai/ is not Projects/SwarmAI/
        clauses.append(f"substr({_LANDED_PATH}, 1, length(?)) = ?")
        params.extend((str(prefix), str(prefix)))
    keyword = str(filters.get("keyword") or "").strip()
    workspace = Path(get_swarmws())
    ids = entry_ids.read_evolution_ids(workspace)
    # an entry number matches the entry that has it and the class entries that hold it
    by_id = sorted(uid for uid, found in ids.items()
                   if entry_ids.is_entry_id(keyword)
                   and keyword.upper() in {found["entry_id"], *found["holds"]})
    if keyword:
        escaped = keyword.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        id_clause = f" OR u.unit_id IN ({','.join('?' * len(by_id))})" if by_id else ""
        clauses.append(f"(u.claim_group LIKE ? ESCAPE '\\'{id_clause})")
        params.extend((f"%{escaped}%", *by_id))
    where = " AND ".join(clauses)
    sql_base = f"FROM ingestion_units u JOIN ingestion_inbox i ON i.id=u.candidate_id WHERE {where}"
    # the file the writer really wrote (a reference may get a document of its own); the
    # write's op_id is the primary key ``ingestion:<unit id>`` (writer._build_plan)
    select = f"""SELECT u.unit_id, u.candidate_id, u.claim_group, u.destination, u.decision,
                        u.state, u.reason, i.created_at, COALESCE(i.source_v2, i.source) AS source,
                        i.source_ref, {_LANDED_PATH} AS landed_path,
                        (SELECT w.target_path FROM ingestion_writes w
                          WHERE w.op_id = 'ingestion:' || u.unit_id AND w.step = 'done') AS write_path
                 {sql_base} ORDER BY i.created_at DESC, u.unit_id"""
    search_capped = False
    with closing(queries.connect_ro()) as conn:
        conn.row_factory = sqlite3.Row
        if keyword:
            # the raw text matched in SQL; keep only rows whose REDACTED text still matches
            found = conn.execute(f"{select} LIMIT ?", (*params, _KEYWORD_CANDIDATES + 1)).fetchall()
            search_capped = len(found) > _KEYWORD_CANDIDATES
            needle = keyword.casefold()
            wanted = set(by_id)
            found = [row for row in found[:_KEYWORD_CANDIDATES]
                     if row["unit_id"] in wanted
                     or needle in _clean(str(row["claim_group"] or "")).casefold()]
            total = len(found)
            rows = found[(page - 1) * page_size: page * page_size]
        else:
            total = int(conn.execute(f"SELECT COUNT(*) {sql_base}", params).fetchone()[0])
            rows = conn.execute(f"{select} LIMIT ? OFFSET ?",
                                (*params, page_size, (page - 1) * page_size)).fetchall()
        removed = entry_ids.removed_entries(conn, {str(row["unit_id"]) for row in rows})
    items = []
    for row in rows:
        fields = _unit_fields(_json(row["claim_group"], {}))
        destination = _json(row["destination"], {})
        destination = destination if isinstance(destination, dict) else {}
        vector = (_json(row["decision"], {}) or {}).get("version_vector") or {}
        store, project = destination.get("store"), destination.get("project")
        path, section = destination.get("relative_path"), destination.get("section")
        if row["landed_path"] != path:              # reinforced an entry in another file
            store, project = _landing(row["landed_path"], store, project)
            path, section = row["landed_path"], None
        unit_id = str(row["unit_id"])
        gone = removed.get(unit_id)
        visible = ids.get(unit_id) if path == entry_ids.EVOLUTION_PATH else None
        target = row["write_path"] or path
        anchor = entry_ids.redaction_anchor(
            state=row["state"], unit_id=unit_id, target_path=target,
            section=destination.get("section"), store=destination.get("store"),
            destination_path=destination.get("relative_path"), removed=gone is not None,
            present=row["state"] == "written" and unit_id in entry_ids.markers_in(workspace, target))
        items.append({
            "unit_id": row["unit_id"], "candidate_id": row["candidate_id"],
            "created_at": row["created_at"], "source": row["source"],
            "source_ref": str(row["source_ref"] or ""),
            **{key: fields[key] for key in ("kind", "type", "title", "text", "scope")},
            "state": row["state"], "reason": row["reason"],
            "group": reason_group(row["state"], row["reason"]),
            "store": store, "project": project, "path": path, "section": section,
            "moved_from": destination.get("rerouted_from"),
            "relation": "same" if fields["same"] else ("adds" if fields["adds"] else None),
            "target": fields["same"] or fields["adds"],
            "basis": vector.get("basis") if isinstance(vector, dict) else None,
            "entry_id": (visible or {}).get("entry_id") or (gone or {}).get("entry_id"),
            "holds": list((visible or {}).get("holds") or []),
            "can_redact": anchor is not None, "redaction_anchor": anchor,
            "withdrawn_as": (gone or {}).get("status"),
        })
    return _scrub({"items": items, "page": page, "page_size": page_size, "total": total,
                   "has_next": page * page_size < total, "search_capped": search_capped})
