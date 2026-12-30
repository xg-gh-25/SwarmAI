"""What a producing agent says about existing entries, and the check that holds it to them.

Design docs/design/2026-10-30-cdf-agent-decides.md §3 D1: the agent with the context
decides whether its new unit is new, the same as an entry, adds to one, or (for a
correction) repeats an earlier correction. Code never judges that; it does two things:

- ``candidates(...)`` — retrieval only: for one unit, the entries it may be related to
  (the BM25 best of the every-turn files, the General Brain and the project's DDD, the
  earlier units of the same session, and for a correction every EVOLUTION correction and
  the closest of the General Brain's), each shown as ``<id> | <first line>`` with its
  text, for the agent to declare against.
- ``resolve(ref, pool)`` — the fact check: a declaration ``"<8-character id> | <first
  line>"`` stands only when the id and the first line name exactly one entry of the pool
  (``head_matches``, the same rule as an override, ``overrides.check``); an EVOLUTION
  entry a unit can be folded into (``writer.foldable``) is also named by its whole first
  line alone, since folding a unit into it changes its id. A declaration that does not is
  ignored and recorded; the unit is then treated as new (nothing is lost).

Ids are ``ddd_entry_lifecycle.unit_id`` of the entry's text (what ``knowledge find``
prints for a DDD entry). ``restated`` finds the same text already written in the target
file (identity, not meaning). Public: ``Entry``, ``pool``, ``withdrawn_entries``,
``candidates``, ``corrections``, ``restated``, ``resolve``, ``head_matches``,
``MIN_HEAD``; for events,
``event_entries`` / ``closest_event_entries`` / ``closest_events`` (one ranking for both
doors that write events) and ``unit_text`` (what a unit is ranked by).
"""
from __future__ import annotations

import logging
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

logger = logging.getLogger(__name__)

MIN_HEAD = 12           # normalized characters of a declared first line that must match
# BM25 candidates shown per unit: enough for a change to find every entry it makes untrue
TOP = 10
EVERY_TURN_FILES = (".context/MEMORY.md", ".context/EVOLUTION.md", ".context/STEERING.md",
                    ".context/USER.md", ".context/TOOLS.md")


@dataclass(frozen=True)
class Entry:
    id: str
    anchor: str          # <path relative to the workspace>#<section>#<identity>
    path: str
    section: str
    text: str

    @property
    def head(self) -> str:
        return first_line(self.text)

    def shown(self) -> str:
        return f"{self.id} | {self.head}"


def first_line(text: str) -> str:
    clean = re.sub(r"<!--.*?-->", " ", text or "", flags=re.S)
    lines = [line.strip() for line in clean.splitlines() if line.strip()]
    return lines[0][:200] if lines else ""


def _norm(text: str) -> str:
    from .withdrawn import normalize
    return normalize(text)


def _entries_of(path: Path, workspace: Path) -> list[Entry]:
    from core.ddd_entry_lifecycle import unit_id
    from .units import parse_units
    try:
        units = parse_units(path, root=workspace)
        rel = path.resolve().relative_to(workspace.resolve()).as_posix()
    except (OSError, ValueError):
        return []
    out = []
    for unit in units:
        text = str(unit.text or "")
        body = [line for line in re.sub(r"<!--.*?-->", " ", text, flags=re.S).splitlines() if line.strip()]
        if not body or all(line.lstrip().startswith("#") for line in body):
            continue                                  # a heading alone is no entry
        out.append(Entry(unit_id(text), f"{rel}#{unit.section}#{unit.identity}", rel,
                         str(unit.section), text))
    return out


_GENERAL_CACHE: dict[str, tuple[tuple[int, int], list["Entry"] | None]] = {}


def _general_brain(workspace: Path) -> list[tuple[Path, list["Entry"]]]:
    """The General Brain documents CDF writes into (``route_general``) with their entries:
    the top-level documents of its two folders (``contracts_v2.GENERAL_BRAIN_DIRS``) that hold
    a CDF entry. A Library document no unit was
    ever written to (an org chart, a standard) and a reference CDF wrote (its header
    names the one candidate it came from) are not part of it. Parsed once per version of
    a file (its mtime and size)."""
    from .contracts_v2 import GENERAL_BRAIN_DIRS
    folders = [Path(workspace) / d for d in GENERAL_BRAIN_DIRS]
    out: list[tuple[Path, list[Entry]]] = []
    seen = set()
    for path in [p for d in folders for p in sorted(d.glob("*.md"))]:
        try:
            st = path.stat()
        except OSError:
            continue
        key, stamp = str(path), (st.st_mtime_ns, st.st_size)
        seen.add(key)
        hit = _GENERAL_CACHE.get(key)
        if hit is None or hit[0] != stamp:
            try:
                text = path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            brain = "<!-- cand:" in text and _is_brain_document(text)
            hit = (stamp, _entries_of(path, workspace) if brain else None)
            _GENERAL_CACHE[key] = hit
        if hit[1] is not None:
            out.append((path, hit[1]))
    for key in [k for k in _GENERAL_CACHE if k.startswith(tuple(f"{d}{os.sep}" for d in folders)) and k not in seen]:
        del _GENERAL_CACHE[key]                       # a file that is gone
    return out


def general_brain_files(workspace: Path) -> list[Path]:
    """The General Brain documents (see ``_general_brain``): a main cognition file."""
    return [path for path, _ in _general_brain(workspace)]


def _general_entries(workspace: Path) -> list["Entry"]:
    return [entry for _, entries in _general_brain(workspace) for entry in entries]


def _is_brain_document(text: str) -> bool:
    """A General Brain document (many units, ``writer`` writes ``ingestion_candidate:
    n/a (multi-unit)`` in its header), not one reference (its header names the one
    candidate it came from)."""
    return "\ningestion_candidate: cand-" not in text


def pool(workspace: Path, project: str | None) -> list[Entry]:
    """Every entry a unit may be declared against: the every-turn files, the General
    Brain documents CDF writes into (read in every project, so a lesson filed there is
    found again from any project) and the main docs of *project*'s DDD (archives are not
    in force)."""
    files = [workspace / rel for rel in EVERY_TURN_FILES]
    if project:
        from core.ddd_paths import ddd_path
        from core.project_registry import DDD_CANONICAL_DOCS
        root = workspace / "Projects" / project
        files += [ddd_path(root, doc) for doc in DDD_CANONICAL_DOCS]
    out: list[Entry] = []
    for path in files:
        if path.is_file():
            out += _entries_of(path, workspace)
    return out + _general_entries(workspace)


TIMELINE_FILE = ".context/TIMELINE.md"
EVOLUTION_FILE = ".context/EVOLUTION.md"


def timeline_entries(workspace: Path) -> list[Entry]:
    """Every TIMELINE entry, the month summaries included: what an event's declaration is
    resolved against (``pipeline_v2``) and what a session's own earlier events are found
    in. The events a new event is shown are ``event_entries``."""
    path = Path(workspace) / TIMELINE_FILE
    return _entries_of(path, Path(workspace)) if path.is_file() else []


def _is_month_summary(entry: Entry) -> bool:
    return "month_summary" in entry.text or "month_supplement" in entry.text


def event_entries(workspace: Path) -> list[Entry]:
    """The TIMELINE events a new event is compared with: every event, none of the month
    summaries (a summary names every event of its month, so it ranked near the top for
    any query and is no event to declare ``same`` or ``adds`` against)."""
    return [e for e in timeline_entries(workspace) if not _is_month_summary(e)]


# what a unit is ranked by: everything it says. An event says it in its title, what,
# impact and outcome (it has no why or how); a query without impact and outcome missed
# the words an event shares with the earlier record of the same work
_QUERY_FIELDS = {"event": ("title", "what", "impact", "outcome")}
_DEFAULT_QUERY = ("title", "what", "why", "how", "summary")


def unit_text(unit) -> str:
    """The text *unit* is ranked by against the entries it may relate to."""
    fields = _QUERY_FIELDS.get(str(getattr(unit, "kind", "") or ""), _DEFAULT_QUERY)
    return " ".join(str(getattr(unit, f, "") or "") for f in fields)


def closest_event_entries(query: str, workspace: Path, *, top: int = TOP,
                          also: Iterable[Entry] = ()) -> list[Entry]:
    """The *top* recorded events closest to *query* (BM25 over ``event_entries``), plus
    *also*. Both doors that write events rank against ``event_entries`` (the session
    review, ``s7_review._candidates``, which reads them once for all its units; a run's
    report, ``closest_events``), so they agree on what is already recorded."""
    return candidates(query, event_entries(workspace), top=top, also=also)


def closest_events(query: str, workspace: Path | None = None, *, top: int = TOP) -> list[str]:
    """The TIMELINE events closest to *query* (``closest_event_entries``), as the ``<id> |
    <first line>`` refs an event declares ``same`` or ``adds`` with: shown to a writer of
    events that has no other view of the timeline (a run's report, ``pipeline-v1
    events``), so work already recorded by a session review is declared instead of
    written again. No query, no events."""
    if workspace is None:
        from config import get_swarmws
        workspace = Path(get_swarmws())
    if not (query or "").strip():
        return []
    return [e.shown() for e in closest_event_entries(query, workspace, top=top)]


def withdrawn_entries(records) -> list[Entry]:
    """The completed withdrawals (``withdrawn.records``) as entries a unit may be declared
    against: one the user withdrew is refused when declared the same, one closed or done
    is a recurrence (pipeline_v2)."""
    from core.ddd_entry_lifecycle import unit_id
    return [Entry(unit_id(r.text), r.anchor, r.path, f"withdrawn:{r.status}", r.text) for r in records]


def candidates(text: str, entries: list[Entry], *, top: int = TOP,
               also: Iterable[Entry] = ()) -> list[Entry]:
    """The *top* entries of *entries* closest to *text* (BM25), plus *also* (the closest of
    the session's earlier units, the captured corrections), each once."""
    from core.memory_index import _bm25_scores
    best: list[Entry] = []
    if (text or "").strip() and entries:
        scores = _bm25_scores(text, {str(i): e.text for i, e in enumerate(entries)})
        ranked = sorted(((s, int(i)) for i, s in scores.items() if s > 0), reverse=True)
        best = [entries[i] for _s, i in ranked[:top]]
    seen, out = set(), []
    for entry in [*best, *also]:
        if entry.anchor not in seen:
            seen.add(entry.anchor)
            out.append(entry)
    return out


def corrections(entries: list[Entry]) -> list[Entry]:
    """The captured corrections, so a repeat of one is found: EVOLUTION's Corrections
    Captured, and the General Brain's ``[correction]`` entries (where a correction no user
    words back is kept, under its topic's section, e.g. "What Failed")."""
    from .contracts_v2 import is_general_document
    return [e for e in entries
            if (e.path.endswith("EVOLUTION.md") and "Correction" in e.section)
            or (is_general_document(e.path)
                and e.text.lstrip().startswith("- [correction]"))]


def restated(title: str, what: str, entries: list[Entry], path: str) -> Entry | None:
    """An entry of the file at *path* (of a General Brain document: of the one with its name in
    either folder) that holds the unit's title and *what* verbatim
    (after ``withdrawn.normalize``): the same text written again is the same entry, a fact,
    not a judgment. Text shorter than ``withdrawn.MIN_RESTATED`` is never matched."""
    from .contracts_v2 import general_twins
    from .withdrawn import MIN_RESTATED
    body = _norm(f"{title} {what}")
    if len(body) < MIN_RESTATED:
        return None
    where = general_twins(path)
    found = [e for e in entries if e.path in where and body in _norm(e.text)]
    return found[0] if len(found) == 1 else None


def resolve(ref: str | None, entries: list[Entry]) -> tuple[Entry | None, str]:
    """(the entry *ref* names, "") or (None, why not)."""
    from .contracts_v2 import OVERRIDE_RE
    if not ref:
        return None, "none"
    m = OVERRIDE_RE.match(str(ref))
    if not m:
        return None, "malformed"
    uid, head = m.group(1), _norm(m.group(2))
    if len(head) < MIN_HEAD:
        return None, "head_too_short"
    found = [e for e in entries if e.id == uid and head_matches(_norm(e.head), head)]
    if not found:
        from .writer import foldable
        # a foldable EVOLUTION entry's id changes with every unit folded into it (the id is
        # a content hash), so a declaration made from an earlier listing names it by its
        # heading: "### C<n> | …" is unique in the file. Only such an entry: everywhere
        # else the id is checked
        found = [e for e in entries if e.path == EVOLUTION_FILE and foldable(e.text, e.section)
                 and _norm(e.head) == head]
    if len({e.anchor for e in found}) != 1:
        return None, "not_found" if not found else "ambiguous"
    return found[0], ""


def head_matches(entry_head: str, declared: str) -> bool:
    """Whether a declared first line names an entry's first line, both normalized
    (``withdrawn.normalize``): the declared line is a prefix of the entry's (it may be cut
    short), or the entry's is a prefix of the declared one (it was copied with what the
    listing prints after it: the path, "(this session)"). The second needs
    the entry's line to be at least MIN_HEAD long: an empty first line (a withdrawal
    record's may be) is a prefix of every line. The one rule for ``resolve`` and
    ``overrides.check``."""
    if entry_head.startswith(declared):
        return True
    return len(entry_head) >= MIN_HEAD and declared.startswith(entry_head)
