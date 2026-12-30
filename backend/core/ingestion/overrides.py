"""Declared overrides: a decision context says which entry its new unit replaces (design
docs/design/2026-10-30-brain-driven.md §2.1).

Only the context that made the new decision may retire the old one: the after-session
review (S7, from the user's own words) or a pipeline run's report (S3, from its own
change); and a correction by a merged commit (S4, below), which code builds. The judge's "contradicts" never does: it pairs a newer observation with an entry
on the same subject, and about one in four such pairs is not a contradiction at all.

A declaration is ``"<8-character id> | <first line>"`` (contracts_v2.OverrideRef). It stands
only if, deterministically:
- the unit is not ``cited_external``: third-party content (a web page, an MCP tool's
  result, a peer's message, a Hive lesson document, a Read under Attachments/ or
  Downloads/) never retires an entry, and neither does content whose origin cannot be told
  (``ResolvedEvidence.cited_origin``, from ``provenance.lineage_origin``; refused
  ``third_party`` / ``origin_unknown``, the two ways a unit is ``cited_external``). The
  session's own tool output (git, tests, the CI of its own commits) is its own work, not
  third-party, though it is registered with external trust. By design this follows the
  tool's name and a Read's path only (``session_inputs.third_party_tool``): a shell command
  is never parsed, so what a Bash call fetched (``curl``, ``gh issue view``) or a Read of a
  cloned repository counts as own work too. That residual is accepted here as for TIMELINE
  placement and an entry's basis (``pipeline_v2.Facts.basis``): telling it apart would take the session's own git, gh and test output with it,
  and what such a unit could retire is bounded below (a CDF entry only, never one resting on
  the person's words without their words and the user check, said later, kept in the vault
  and recorded); and its project is the one
  its source fixed (the session's own project for S7, the run's for S3; an S3 run must
  have landed);
- the id names exactly one live entry of the unit's project DDD whose first line matches
  the declared one (so a wrong id cannot retire another entry); or one CDF entry of MEMORY,
  EVOLUTION or the General Brain, which belong to no project: then the new unit must go
  to that same file over its floor, or (General Brain) to that same document
  (``_global_refusal``); a target resting on the user's words needs a unit resting on them
  and the isolated user check;
- that entry was written by CDF (it carries a ``cand:`` marker): CDF never retires what a
  person wrote;
- a target resting on the user's words (a DDD entry recorded ``user`` is one of its Brain's
  policies) is retired only by a unit resting on them too (``weaker_than_target``), and only
  after the isolated user check finds those words replace it (``Checked.ask_user``, asked
  as well for any target of a unit resting on the user's words);
- the new unit was said after the entry: the latest ``observed_at`` of their evidence
  (an unknown time is compared by the entry's own date, by day). A unit said earlier than
  the entry it would replace is stale itself: it is not written (``older_than_existing``).
  A unit said the same day keeps the entry and is written beside it.

``check`` runs while the unit is judged and returns the anchors to retire; ``apply`` retires
them (``governed_edit.withdraw``, status ``overridden``) once the unit's decision is stored,
once per (unit, anchor), recorded in ``ingestion_events``; a retirement a concurrent edit
made stale is retried by the daily maintenance (``worker._apply_overrides`` → ``apply``).
A cognition unit retires them when it is written, or when it is found the same as an
existing entry (reinforced, or rejected ``already_exists``): its statement then lives in
that entry, so its targets are checked the same way (``pipeline_v2._check_same_overrides``;
that entry itself is refused ``same_entry``) and retired only while that entry is still
in force (``in_force``; recorded ``same_not_in_force`` once it is gone).

An event (S7 only) declares overrides of its own session's earlier events, held by
``check_session_own``; ``apply`` retires them as ``overridden``. Like ``check``, it goes by
the origin of the unit's cited evidence (``cited_origin``); what the session read but did
not cite is not looked at, and what it retires is bounded to this session's own CDF entries.

The declarations refused for provenance before the origin was decided in one place
(reasons ``cited_external``, the earliest trust rule's, ``third_party`` and
``origin_unknown``), and those of units found the same as an existing entry before such
units had theirs checked (nothing recorded), are judged again once by ``override_replay``.

A **correction** (design 2026-12-25-ddd-refresh-corrects-entries; ``contracts_v2.Corrects``,
built by ``corrections`` from a merged commit) replaces the one entry it was made from, held by
``check_correction``: permission comes from the cited commits alone (on the main branch of
their remote, later than the entry, the person's own where the entry says a person decided it),
never from the entry's own origin. Refused, the whole correction is rejected
(``pipeline_v2._judge_correction``): it is the entry's own text with a sentence replaced, so
written beside it, it would leave the old and the new rule both in force.

What protects "compare the old text, retire it, keep the new entry" of a correction:

- the new entry is written first, by the journaled writer (``writer._execute_plan``: the
  document's ``md_lock``, and the file's hash compared under it). The old one still being
  there, a stop at any point loses nothing;
- the retirement (``governed_edit.withdraw``) compares the old entry's bytes with the ones the
  correction was made from (``expect``) in the same read its plan is made from, and compares
  that read's hash with the file again under the document's ``md_lock`` before it writes. No
  transaction spans the two files' worth of steps: each is its own journal row
  (``ingestion_writes``), finished by ``writer.recover`` after a stop;
- the old entry leaves only while the new one is in force (``in_force``): one the person took
  out in between leaves the old entry where it is;
- a text anyone changed meanwhile (``EntryChanged``) or an entry someone else took out
  (``EntryGone``, unless this unit's own finished withdrawal did: ``withdrawn_by``) wins: the
  correction's own new entry is taken back, unless it was edited too;
- the outcome is recorded once per (unit, anchor) in ``ingestion_events``; with no outcome
  recorded yet, the next pass (the worker's hourly one, the daily maintenance, and at start
  after ``recover``) does the same steps again, each of which finds what is already done.

``apply`` runs under this module's ``_LOCK`` in the worker's process, the only one that
retires corrected entries; the run that enqueues them never does.

Public: ``Checked``, ``check``, ``check_session_own``, ``check_correction``, ``apply``, ``in_force``,
``APPLIED_EVENT``, ``SAME_STATES``, ``WITHDRAWN``.
"""
from __future__ import annotations

import json
import logging
import re
import sqlite3
import threading
import time
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from pathlib import Path

logger = logging.getLogger(__name__)

APPLIED_EVENT = "override_applied"
WITHDRAWN = "withdrawn"          # the recorded outcome of an override that took its entry out
CORRECTION_ACTOR = "cdf:correction"
_DATE = re.compile(r"\b(20\d\d-\d\d-\d\d)\b")
# normalized characters of a declared first line that must match: resolve's (one rule)
from .contracts_v2 import CORRECTION_PASS  # noqa: E402
from .relations_v2 import MIN_HEAD  # noqa: E402

# an entry's CDF id comes from its own marker comment (units.cand_id), never from a
# cand id its text happens to cite


def _cand(text: str) -> str | None:
    from .units import cand_id
    return cand_id(text)


@dataclass
class Checked:
    targets: list[str] = field(default_factory=list)       # CDF anchors to retire
    refused: list[dict] = field(default_factory=list)      # {ref, reason}
    older: bool = False                                     # the unit is older than a target
    # (anchor, entry text) of every-turn, General Brain and project DDD targets of a unit
    # resting on the user's words, or that rest on them: retired only when the isolated
    # user check finds the user's words replace them (pipeline_v2)
    ask_user: list[tuple[str, str]] = field(default_factory=list)


def _target_basis(conn: sqlite3.Connection, cand: str) -> str:
    """The basis the target entry was written with (unit_basis); unknown counts as the
    strongest, ``user``: an entry is never retired on a guess about what it rested on."""
    try:
        row = conn.execute("SELECT basis FROM unit_basis WHERE unit_id=?", (f"{cand}.unit",)).fetchone()
    except sqlite3.Error:
        row = None
    return str(row[0]) if row and row[0] else "user"


def _ddd_target_basis(conn: sqlite3.Connection, cand: str) -> str | None:
    """The basis a project DDD target was recorded with, read from ``unit_basis`` as
    ``policies()`` reads it: no record is no policy (None; an entry written before bases
    were recorded is not the person's, and an inference may still retire it); a store that
    cannot be read counts as ``user``: an entry is never retired on a guess about what it
    rested on. A copy the router moved out of EVOLUTION / MEMORY, which ``policies()`` never
    delivers (``basis_rejudge.rerouted_self``), keeps its basis here on purpose: resting on
    the person's words, it is retired only by their words too."""
    try:
        row = conn.execute("SELECT basis FROM unit_basis WHERE unit_id=?", (f"{cand}.unit",)).fetchone()
    except sqlite3.Error:
        return "user"
    return str(row[0]) if row and row[0] else None


def _global_refusal(kind: str, entry, *, store: str | None, path: str | None,
                    basis: str | None) -> str | None:
    """Why a unit may not retire this every-turn or General Brain *entry*, or None.

    An every-turn entry leaves only for a unit going to the same file that itself passed
    that file's floor. A General Brain entry leaves for a unit going to its own document
    (the same subject, in either folder, as a DDD entry leaves for its project) or for one going up into
    MEMORY / EVOLUTION over that floor."""
    up = basis in _EVERY_TURN_BASIS
    if kind == "every_turn":
        if store != EVERY_TURN_TARGETS.get(entry.path):
            return "every_turn_floor"
        return None if up else "every_turn_basis"
    from .contracts_v2 import general_twins
    if store == "COMMON_DDD" and entry.path in general_twins(str(path)):
        return None
    if store in ("MEMORY", "EVOLUTION"):
        return None if up else "every_turn_basis"
    return "every_turn_floor"


def _said(conn: sqlite3.Connection, root_ids) -> str | None:
    ids = [str(r) for r in root_ids or ()]
    if not ids:
        return None
    marks = ",".join("?" * len(ids))
    row = conn.execute(f"SELECT MAX(observed_at) FROM evidence_roots WHERE root_id IN ({marks})",
                       ids).fetchone()
    return str(row[0]) if row and row[0] else None


def _entry_said(conn: sqlite3.Connection, cand: str) -> str | None:
    row = conn.execute("SELECT evidence_root_ids, extraction_pass FROM ingestion_inbox WHERE id=?",
                       (cand,)).fetchone()
    if not row:
        return None
    try:
        if row[1] == CORRECTION_PASS:
            # as of the commit that corrected it, not of the run that did: a session held
            # between the two is later than what the entry says
            from .entry_correction import said_of
            at = said_of(conn, json.loads(row[0] or "[]"), correction=True)
            return at.isoformat() if at else None
        return _said(conn, json.loads(row[0] or "[]"))
    except (TypeError, ValueError):
        return None


def _first_line(text: str) -> str:
    from .withdrawn import normalize
    lines = [line for line in str(text).strip().splitlines() if line.strip()]
    return normalize(lines[0]) if lines else ""


def _cdf_anchor(workspace: Path, path: str, cand: str) -> str | None:
    from .units import parse_units
    target = Path(path)
    try:
        units = parse_units(target, root=workspace)
    except (OSError, ValueError):
        return None
    unit = next((u for u in units if u.identity == f"cand:{cand}.unit"), None)
    return unit.anchor if unit is not None else None


# The files read in every turn whose CDF entries a declaration may retire, and the General
# Brain (``relations_v2.general_brain_files``). STEERING / USER / TOOLS are the user's own.
EVERY_TURN_TARGETS = {".context/MEMORY.md": "MEMORY", ".context/EVOLUTION.md": "EVOLUTION"}
# What a unit must rest on to take an entry out of the files read in every turn: the same
# floor as writing one there (design 2026-10-30-cdf-agent-decides §2 K1).
_EVERY_TURN_BASIS = frozenset({"user", "measured"})


def _global_entries(workspace: Path) -> list:
    """``(entry, kind)`` of the every-turn files and the General Brain."""
    from .relations_v2 import _entries_of, _general_entries
    out = []
    for rel in EVERY_TURN_TARGETS:
        path = workspace / rel
        if path.is_file():
            out += [(e, "every_turn") for e in _entries_of(path, workspace)]
    return out + [(e, "general") for e in _general_entries(workspace)]


def _said_later(conn: sqlite3.Connection, out: Checked, ref: str, entry_text: str,
                cand: str, new_said: str | None) -> bool:
    """Whether the new unit was said after the entry (module doc); records the refusal."""
    old_said = _entry_said(conn, cand)
    if new_said and old_said:
        if new_said < old_said:
            out.older = True
            out.refused.append({"ref": ref, "reason": "older_than_existing"})
            return False
        if new_said == old_said:
            out.refused.append({"ref": ref, "reason": "not_later"})
            return False
        return True
    dates = _DATE.findall(entry_text)
    if new_said and dates:
        if new_said[:10] < max(dates):
            out.older = True
            out.refused.append({"ref": ref, "reason": "older_than_existing"})
            return False
        if new_said[:10] == max(dates):
            out.refused.append({"ref": ref, "reason": "not_later"})
            return False
    return True


#: why a declaration is refused for where the unit's evidence comes from: the two ways a
#: unit is ``cited_external`` (health check C11 counts them)
ORIGIN_REFUSALS = {"third_party": "third_party", "unknown": "origin_unknown"}


def _origin_refusal(cited_origin: str) -> str | None:
    """Why the origin of a unit's cited evidence keeps it from retiring anything, or None:
    explicitly third-party content, or content whose origin cannot be told (fail closed:
    anything but ``own``)."""
    if cited_origin == "own":
        return None
    return ORIGIN_REFUSALS.get(cited_origin, "origin_unknown")


def check(conn: sqlite3.Connection, *, workspace: Path, project: str | None, source: str,
          declared, new_root_ids, cited_origin: str = "unknown",
          home: str | None = None, destination_store: str | None = None,
          basis: str | None = None,
          destination_path: str | None = None) -> Checked:
    """The anchors a unit's declared overrides may retire (see module doc).
    *cited_origin*: where the unit's own cited lineage comes from
    (``ResolvedEvidence.cited_origin``: ``own``, ``third_party``, or ``unknown``, the
    default): only a unit that is not ``cited_external`` (``own``) may retire anything. The
    session's own tool output is own work. A unit that rests on
    the agent's own inference may: the agent that made the change in that conversation is
    the one who knows what it made untrue (design 2026-10-30-cdf-agent-decides), and what
    it retires is CDF's own entry, kept in the vault and recorded. *home*: the project the source fixed (the session's own project for
    S7, the run's for S3); a declaration about any other project is refused.

    A declaration naming an entry of MEMORY, EVOLUTION or the General Brain belongs to no
    project: it needs no project or home, but ``_global_refusal`` (*destination_store* and
    *destination_path*: where the new unit goes; *basis*: what it rests on, ``Facts.basis``), the marker
    and said-later rules, and, for a target that rests on the user's words, a unit that
    does too plus the isolated user check (``Checked.ask_user``; design
    2026-11-02-knowledge-reaches-judgment ②: without this the every-turn files were only
    ever added to). A target the floor refuses that the project's DDD also names is
    resolved there."""
    from core import addressing
    from .contracts_v2 import OVERRIDE_RE, OVERRIDE_SOURCES
    from .relations_v2 import head_matches
    from .withdrawn import normalize
    out = Checked()
    declared = list(declared or ())
    if not declared:
        return out
    if source not in OVERRIDE_SOURCES:
        out.refused = [{"ref": d, "reason": "source"} for d in declared]
        return out
    why = _origin_refusal(cited_origin)
    if why is not None:
        out.refused = [{"ref": d, "reason": why} for d in declared]
        return out
    new_said = _said(conn, new_root_ids)
    glob = None
    local: list = []
    floor_refused: dict[str, str] = {}      # ref -> why the global path refused it
    for ref in declared:
        m = OVERRIDE_RE.match(str(ref))
        if not m:
            out.refused.append({"ref": ref, "reason": "malformed"})
            continue
        uid, head = m.group(1), normalize(m.group(2))
        if len(head) < MIN_HEAD:
            out.refused.append({"ref": ref, "reason": "head_too_short"})
            continue
        if glob is None:
            glob = _global_entries(Path(workspace))
        # by the id only, never by the heading alone as relations_v2.resolve does for an
        # EVOLUTION entry a unit was folded into since the listing: an override takes the
        # whole entry out, so it stands only for the text the deciding context was shown
        hits = [(e, kind) for e, kind in glob if e.id == uid and head_matches(normalize(e.head), head)]
        if not hits:
            local.append((ref, uid, head))
            continue
        if len({e.anchor for e, _ in hits}) != 1:
            out.refused.append({"ref": ref, "reason": "ambiguous"})
            continue
        entry, kind = hits[0]
        why = _global_refusal(kind, entry, store=destination_store, path=destination_path,
                              basis=basis)
        if why is not None:
            if project:
                local.append((ref, uid, head))      # the same text may be a DDD entry too
                floor_refused[ref] = why
            else:
                out.refused.append({"ref": ref, "reason": why})
            continue
        cand = _cand(entry.text)
        if cand is None:
            out.refused.append({"ref": ref, "reason": "human_written"})
            continue
        rests_on_user = _target_basis(conn, cand) == "user"
        if rests_on_user and basis != "user":
            out.refused.append({"ref": ref, "reason": "weaker_than_target"})
            continue
        if not _said_later(conn, out, ref, entry.text, cand, new_said):
            continue
        if entry.anchor not in out.targets:
            out.targets.append(entry.anchor)
            if rests_on_user or basis == "user":
                # a unit resting on a user quote is asked whether those words replace the
                # entry, whatever the entry rests on: injected text can pair a real,
                # unrelated quote with an override
                out.ask_user.append((entry.anchor, entry.text))
    if not local:
        return out
    if not project:
        out.refused += [{"ref": ref, "reason": "no_project"} for ref, _u, _h in local]
        return out
    if not home or home != project:
        out.refused += [{"ref": ref, "reason": "outside_home_project"} for ref, _u, _h in local]
        return out
    for ref, uid, head in local:
        units = [u for u in addressing.matches(project, uid) if u.store == "doc"
                 and head_matches(_first_line(u.text), head)]
        if len(units) != 1:
            out.refused.append({"ref": ref, "reason": floor_refused.get(ref)
                                or ("not_found" if not units else "ambiguous")})
            continue
        unit = units[0]
        cand = _cand(unit.text)
        if cand is None:
            out.refused.append({"ref": ref, "reason": "human_written"})
            continue
        anchor = _cdf_anchor(workspace, unit.path, cand)
        if anchor is None:
            out.refused.append({"ref": ref, "reason": "not_found"})
            continue
        # an entry resting on the person's words is one of its Brain's policies
        # (core.project_agent_ddd): held like an every-turn target (design
        # 2026-12-02-person-words-provenance G3)
        rests_on_user = _ddd_target_basis(conn, cand) == "user"
        if rests_on_user and basis != "user":
            out.refused.append({"ref": ref, "reason": "weaker_than_target"})
            continue
        if not _said_later(conn, out, ref, unit.text, cand, new_said):
            continue
        if anchor not in out.targets:
            out.targets.append(anchor)
            if rests_on_user or basis == "user":
                out.ask_user.append((anchor, unit.text))
    return out


def check_session_own(conn: sqlite3.Connection, *, workspace: Path, project: str | None,
                      source: str, declared, session_ref: str | None,
                      cited_origin: str = "unknown") -> Checked:
    """The anchors an event's declared overrides may retire: an event that this same
    session's earlier review wrote (design 2026-10-31-extraction-at-task-end E3).

    The later review of a session completes what an earlier one recorded half done
    ("root cause found" -> "fixed"), so it is the context that may replace it: by id and
    first line, a live CDF-written TIMELINE event whose candidate's ``source_ref`` is this
    session. Another session's event, a person's entry, a cognition entry, or a
    declaration from any source but S7 retires nothing. A later pass is later by
    construction (its entry is not written yet), so no time is compared. *cited_origin*: as
    for ``check``, only a lineage known to be own work (``own``) retires anything.
    """
    from . import relations_v2
    out = Checked()
    declared = list(declared or ())
    if not declared:
        return out
    if source != "S7" or not session_ref:
        out.refused = [{"ref": d, "reason": "source"} for d in declared]
        return out
    why = _origin_refusal(cited_origin)
    if why is not None:
        out.refused = [{"ref": d, "reason": why} for d in declared]
        return out
    entries = relations_v2.timeline_entries(workspace) + relations_v2.pool(workspace, project)
    for ref in declared:
        entry, why = relations_v2.resolve(ref, entries)
        if entry is None:
            out.refused.append({"ref": ref, "reason": why})
            continue
        cand = _cand(entry.text)
        if cand is None:
            out.refused.append({"ref": ref, "reason": "human_written"})
            continue
        row = conn.execute("SELECT source_ref, unit_kind, COALESCE(source_v2, source) "
                           "FROM ingestion_inbox WHERE id=?", (cand,)).fetchone()
        # the review's own candidate only (an S1 unit the user dictated may carry the
        # session id as its ref and is never this review's to retire)
        if row is None or row[0] != session_ref or row[2] != "S7":
            out.refused.append({"ref": ref, "reason": "other_session"})
            continue
        if row[1] != "event":
            out.refused.append({"ref": ref, "reason": "kind"})
            continue
        if entry.anchor not in out.targets:
            out.targets.append(entry.anchor)
    return out


def check_correction(conn: sqlite3.Connection, *, workspace: Path, project: str | None,
                     home: str | None, unit, root_ids) -> Checked:
    """Whether the correction *unit* may retire the entry it was made from (module doc): that
    entry, or the one reason it may not. Asked when it is judged and again right before the
    entry is retired, which a file being saved can put off: in between the person may have
    changed the entry, or made it rest on their words. *root_ids*: the unit's own evidence, the cited
    commits and the entry itself. Raises when the store cannot be read (the worker then
    judges the unit again later)."""
    from .commit_mainline import facts
    from .entry_correction import doc_entries, refusal, standing
    ref, corrects = unit.overrides[0], unit.corrects

    def no(reason: str) -> Checked:
        return Checked(refused=[{"ref": ref, "reason": reason}])
    if not project or home != project:
        return no("outside_home_project")
    commits = facts(conn, root_ids)
    cited = conn.execute(
        "SELECT root_kind, locator FROM evidence_roots WHERE root_id IN "
        f"({','.join('?' * len(root_ids))})", [str(r) for r in root_ids]).fetchall() if root_ids else []
    if any(kind != "commit" and (kind, locator) != ("corpus_unit", corrects.anchor)
           for kind, locator in cited):
        return no("evidence")              # permission rests on commits and nothing else
    entry = next((e for e in doc_entries(workspace, project) if e.anchor == corrects.anchor), None)
    if entry is None:
        return no("not_found")
    if entry.span_hash != corrects.span_hash:
        return no("changed")
    allowed = standing(conn, workspace, project, entry)
    if corrects.own_only:                  # as it was read when the correction was made
        allowed = replace(allowed, own_only=True)
    why = refusal(allowed, commits)
    return no(why) if why else Checked(targets=[entry.anchor])


_RECORD = """INSERT INTO ingestion_events(at,kind,detail) SELECT ?,?,?
    WHERE NOT EXISTS (SELECT 1 FROM ingestion_events WHERE kind = ?
      AND json_extract(detail, '$.unit_id') = ? AND json_extract(detail, '$.anchor') = ?)"""
_LOCK = threading.Lock()


def _recorded(conn: sqlite3.Connection) -> set[tuple[str, str]]:
    rows = conn.execute("SELECT json_extract(detail,'$.unit_id'), json_extract(detail,'$.anchor') "
                        "FROM ingestion_events WHERE kind = ?", (APPLIED_EVENT,))
    return {(str(a), str(b)) for a, b in rows}


# The units whose declared overrides are retired besides a written one: found the same as
# an existing entry, reinforcing it or adding nothing to it (pipeline_v2.run_unit_v2). SQL
# over ingestion_units' state and reason; the replay and health check C11 read it too.
SAME_STATES = "(u.state = 'reinforced' OR (u.state = 'rejected' AND u.reason = 'already_exists'))"
SAME_NOT_IN_FORCE = "same_not_in_force"


def in_force(root: Path, rel_path: str, identity: str) -> bool | None:
    """Whether the entry *identity* (``cand:<id>``, or a person's entry's own identity) is
    still in the main file *rel_path* (a block of its own, or its fold line in an EVOLUTION
    class entry): False when the file is gone or does not hold it, None when the file
    could not be read (not told: asked again later)."""
    from . import units
    from .writer import folded_identities
    path = Path(root) / rel_path
    if not path.is_file():
        return False
    try:
        return (any(u.identity == identity for u in units.parse_units(path, root=Path(root)))
                or identity in folded_identities(path))
    except (OSError, ValueError):
        return None


def _same_in_force(root: Path, anchor: str) -> bool | None:
    """``in_force`` for the entry a unit was found the same as, named by its *anchor*
    (``<path>#<section>#<identity>``)."""
    if not anchor or "#" not in anchor:
        return False
    return in_force(root, anchor.split("#", 1)[0], anchor.rsplit("#", 1)[-1])


def apply(conn: sqlite3.Connection, unit_id: str | None = None) -> int:
    """Retire the entries units declared they override (a written unit, or one found the
    same as an entry still in force: module doc); return how many were retired. Each
    (unit, anchor) result is recorded once; a stale one is retried later."""
    with _LOCK:
        return _apply(conn, unit_id)


def _apply(conn: sqlite3.Connection, unit_id: str | None) -> int:
    from .governed_edit import StaleRevision, withdraw
    sql = ("SELECT u.unit_id, u.decision, i.payload, u.state FROM ingestion_units u "
           f"JOIN ingestion_inbox i ON i.id = u.candidate_id WHERE (u.state = 'written' OR {SAME_STATES}) "
           "AND u.decision LIKE '%\"overrides\"%'" + (" AND u.unit_id = ?" if unit_id else ""))
    rows = conn.execute(sql, (unit_id,) if unit_id else ()).fetchall()
    done = _recorded(conn) if rows else set()
    root: Path | None = None
    retired = 0
    for uid, decision, payload, state in rows:
        try:
            decided = json.loads(decision or "{}")
            vector = decided.get("version_vector", {})
            targets = vector.get("overrides") or []
            unit = json.loads(payload or "{}")
            title = str(unit.get("title") or "")
        except (TypeError, ValueError):
            continue
        pending = [a for a in targets if (str(uid), a) not in done]
        if not pending:
            continue
        live = True
        if state != "written":
            # its statement lives in the entry it was found the same as: retired only while
            # that one is in force (the person may have withdrawn it meanwhile)
            if root is None:
                from config import get_swarmws
                root = Path(get_swarmws())
            from .rehome import current_anchor
            live = _same_in_force(root, current_anchor(conn, str(vector.get("same_anchor") or ""), root))
            if live is None:
                logger.info("CDF override by %s: its same entry could not be read; retried later", uid)
                continue
        if isinstance(unit.get("corrects"), dict):
            for anchor in pending:
                result = _retire_corrected(conn, str(uid), anchor, unit, decided)
                if result is None:
                    logger.info("CDF correction of %s by %s not finished; tried again later", anchor, uid)
                    continue
                retired += result == WITHDRAWN
                _record(conn, uid, anchor, result)
            continue
        for anchor in pending:
            if not live:
                _record(conn, uid, anchor, SAME_NOT_IN_FORCE)
                continue
            try:
                withdraw(anchor, f"overridden by: {title}"[:500] or "overridden",
                         actor="cdf:override", status="overridden")
                result = WITHDRAWN
            except StaleRevision:
                logger.info("CDF override of %s by %s is stale; retried later", anchor, uid)
                continue
            except Exception as exc:  # noqa: BLE001 -- recorded, never retried forever
                logger.warning("CDF override of %s by %s refused", anchor, uid, exc_info=True)
                result = f"error:{type(exc).__name__}"
            retired += result == WITHDRAWN
            _record(conn, uid, anchor, result)
    return retired


#: a file someone is saving right now is read again this often before a retirement is left
#: to the next pass
_STALE_TRIES = 5
TAKEN_BACK = "taken_back"


def correction_reason(did: str, commits: list[str], because: list[str]) -> str:
    """What a person reads of a correction in the change record (at most the 500 characters
    a withdrawal's reason has): the commits, then each passage that fits whole. All of
    them are in the record's ``evidence``."""
    shown = ", ".join(commits[:8]) + (f" and {len(commits) - 8} more" if len(commits) > 8 else "")
    reason = f"{did} by merged commit {shown}"
    for passage in because:
        more = f"{reason}{':' if passage is because[0] else ' …'} 「{' '.join(passage.split())}」"
        if len(more) > 500 or not more.isprintable():
            break
        reason = more
    return reason


def _withdraw_exactly(anchor: str, expect: str, reason: str, *, by: str, evidence: dict) -> None:
    """``governed_edit.withdraw`` of an entry a commit made untrue, read again a few times
    when the file is being saved at that moment."""
    from .governed_edit import StaleRevision, withdraw
    for attempt in range(_STALE_TRIES):
        try:
            withdraw(anchor, reason, actor=CORRECTION_ACTOR, status="closed", expect=expect, by=by,
                     evidence=evidence)
            return
        except StaleRevision:
            if attempt == _STALE_TRIES - 1:
                raise
            time.sleep(0.05 * 2 ** attempt)


def _still_may(conn: sqlite3.Connection, uid: str, unit: dict, decided: dict) -> str | None:
    """``check_correction`` of the written correction *uid* as things are now: None, or the
    reason it may not retire its entry any more."""
    from config import get_swarmws
    from .contracts_v2 import SOURCE_UNIT
    row = conn.execute("SELECT evidence_root_ids FROM ingestion_inbox WHERE id=?",
                       (uid.removesuffix(".unit"),)).fetchone()
    project = str((decided.get("destination") or {}).get("project") or "")
    checked = check_correction(conn, workspace=Path(get_swarmws()), project=project, home=project,
                               unit=SOURCE_UNIT.validate_python(unit),
                               root_ids=json.loads(row[0] or "[]") if row else [])
    return None if checked.targets else str(checked.refused[0]["reason"])


def _retire_corrected(conn: sqlite3.Connection, uid: str, anchor: str, unit: dict,
                      decided: dict) -> str | None:
    """Retire the entry a written correction replaces; the outcome to record: ``withdrawn``, or
    ``taken_back:<why>`` when the old entry was not the one it was made from any more and the
    new one left again (``kept_both:<why>`` when the new one was edited too, or could not be
    taken out; ``new_gone`` when the new one was not in force any more, so the old one stayed).
    None when it is not decided yet."""
    from config import get_swarmws
    from .governed_edit import EntryChanged, EntryGone, StaleRevision, withdrawn_by
    from .rehome import homes
    path = homes(conn, [uid]).get(uid) or str((decided.get("destination") or {}).get("relative_path") or "")
    live = in_force(Path(get_swarmws()), path, f"cand:{uid}")
    if live is None:
        return None
    if not live:
        # taken out by the person, or taken back by a pass that was stopped: with it gone
        # the old entry is the only one that says anything
        return (WITHDRAWN if withdrawn_by(conn, uid) else
                f"{TAKEN_BACK}:changed" if withdrawn_by(conn, f"back:{uid}") else "new_gone")
    corrects = unit["corrects"]
    evidence = {k: list(corrects.get(k) or []) for k in ("commits", "because")}
    try:
        why = _still_may(conn, uid, unit, decided)
        if why and why != "not_found":              # an entry that is gone is told apart below
            return _take_back(conn, uid, decided, why)
        _withdraw_exactly(anchor, str(corrects.get("span_hash") or ""),
                          correction_reason("corrected", **evidence), by=uid, evidence=evidence)
        return WITHDRAWN
    except EntryGone:
        if withdrawn_by(conn, uid):
            return WITHDRAWN                    # this unit's own, before a stop
        why = "gone"
    except EntryChanged:
        why = "changed"
    except (StaleRevision, OSError, sqlite3.Error):
        return None
    except Exception as exc:  # noqa: BLE001 -- refused for good: the old entry stays, so the new one goes
        logger.warning("CDF correction of %s by %s refused", anchor, uid, exc_info=True)
        why = f"error:{type(exc).__name__}"
    return _take_back(conn, uid, decided, why)


def _take_back(conn: sqlite3.Connection, uid: str, decided: dict, why: str) -> str | None:
    """Take out the entry the correction *uid* wrote: the one it was to replace is someone
    else's text now, and that is the version kept."""
    from config import get_swarmws
    from .entry_correction import doc_entries, unedited
    from .governed_edit import EntryChanged, EntryGone, StaleRevision
    try:
        project = str((decided.get("destination") or {}).get("project") or "")
        mine = next((e for e in doc_entries(Path(get_swarmws()), project)
                     if e.anchor.rsplit("#", 1)[-1] == f"cand:{uid}"), None)
        if mine is None:
            return f"{TAKEN_BACK}:{why}"
        if not unedited(conn, mine):
            return f"kept_both:{why}"
        _withdraw_exactly(mine.anchor, mine.span_hash,
                          f"taken back: the entry it corrected may not be retired any more ({why})",
                          by=f"back:{uid}", evidence={})
    except EntryGone:
        pass
    except EntryChanged:
        return f"kept_both:{why}"
    except (StaleRevision, OSError, sqlite3.Error):
        return None
    return f"{TAKEN_BACK}:{why}"


def _record(conn: sqlite3.Connection, uid: str, anchor: str, result: str) -> None:
    detail = json.dumps({"unit_id": uid, "anchor": anchor, "result": result},
                        ensure_ascii=False, sort_keys=True)
    conn.execute(_RECORD, (datetime.now(timezone.utc).isoformat(), APPLIED_EVENT, detail,
                           APPLIED_EVENT, uid, anchor))
    conn.commit()
