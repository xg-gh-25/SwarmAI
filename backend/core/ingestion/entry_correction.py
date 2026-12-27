"""One DDD entry a merged commit corrects: what may be corrected, and the corrected text.

The rules of design 2026-12-25-ddd-refresh-corrects-entries §3.3, all of them facts code checks.
Three callers ask the same functions, so they cannot disagree: the run that asks the model
(``corrections``), the pipeline when it judges the correction (``overrides.check_correction``)
and the run again before an entry is retired without a successor.

- ``doc_entries`` — the entries of a project's DDD main documents, each with the exact bytes it
  has in its file (``span_hash``);
- ``standing`` — what an entry allows, from the stores: only an entry a machine wrote and
  nobody changed since may be corrected, never one resting on the person's words; one that
  names or quotes the person only by the person's own commits (``own_only``, which the
  caller also sets for an entry the model reads as a person's decision); and when what it says was true
  (its ``said``), since only a later commit may correct it. An entry nothing is recorded about
  has no time and is left alone;
- ``refusal`` — why these commits may not correct that entry, or None;
- ``edited`` — the entry's fields with the quoted sentences replaced, or why not.

An entry's text is taken apart into the fields it was rendered from and put together by the
same renderer (``ddd_entry_lifecycle.render_ddd_unit``); one that does not come back exactly
is not corrected, so what an edit does not quote stays as it was, letter for letter.

Public: ``DocEntry``, ``doc_entries``, ``Fields``, ``Standing``, ``standing``, ``refusal``,
``edited``, ``said_of``, ``names_the_person``, ``squash``, ``USER_REASONS``.
"""
from __future__ import annotations

import functools
import json
import re
import sqlite3
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

from .commit_mainline import CommitFact, when
from .contracts_v2 import CORRECTION_PASS

#: the refusals that mean "a person said this": the run reports such an entry as one the
#: code no longer agrees with
USER_REASONS = frozenset({"human_written", "user_words", "user_decided"})

# ── an entry of a main document ───────────────────────────────────────────────


@dataclass(frozen=True)
class DocEntry:
    anchor: str
    path: str               # relative to the workspace
    section: str
    line: int               # of the entry's first line in the file
    text: str
    span_hash: str          # governed_edit.span_hash of its bytes in the file
    source: str             # the metadata line's source; "" when it has none
    whole: bool             # its line and its metadata line, and nothing a person added
    twin: bool = False      # another entry of the file has the same identity

    @property
    def cand(self) -> str | None:
        from .units import cand_id
        return cand_id(self.text)


def doc_entries(workspace: Path, project: str) -> list[DocEntry]:
    """The entries of *project*'s four main documents as the files hold them now, in order."""
    from core.ddd_paths import ddd_path
    from core.project_registry import DDD_CANONICAL_DOCS
    root = Path(workspace) / "Projects" / project
    out: list[DocEntry] = []
    for doc in DDD_CANONICAL_DOCS:
        path = ddd_path(root, doc)
        if path.is_file():
            out += _file_entries(path, Path(workspace))
    return out


def _file_entries(path: Path, workspace: Path) -> list[DocEntry]:
    from core.ddd_entry_lifecycle import is_meta_line, parse_entries
    from .governed_edit import _entry_end, span_hash
    from .units import parse_text
    data = path.read_bytes()
    rel = path.resolve().relative_to(workspace.resolve()).as_posix()
    units = [u for u in parse_text(data.decode("utf-8"), path.name, rel=rel) if u.entry_type]
    seen: dict[str, int] = {}
    for unit in units:
        seen[unit.identity] = seen.get(unit.identity, 0) + 1
    out = []
    for unit in units:
        span = data[unit.byte_start:_entry_end(data, unit.byte_end)]
        rest = span[unit.byte_end - unit.byte_start:].decode("utf-8", "replace").strip("\r\n")
        meta = parse_entries(span.decode("utf-8", "replace"))
        out.append(DocEntry(
            anchor=unit.anchor, path=rel, section=unit.section,
            line=data[:unit.byte_start].count(b"\n") + 1, text=unit.text, span_hash=span_hash(span),
            source=meta[0].source if meta else "",
            whole="\n" not in rest and is_meta_line(rest) and "\n" not in unit.text,
            twin=seen[unit.identity] > 1))
    return out


# ── its fields ────────────────────────────────────────────────────────────────

_LEAD = re.compile(r"^- \[(\w+)\] \*\*(.+?)\*\* ")
_MARKER_END = re.compile(r" <!-- cand:[^>]*-->$")
# in the order the renderer writes them
_LABELS = (("how", "How"), ("why", "Why"), ("rejected", "Rejected"), ("applicability", "Applies when"))


@dataclass(frozen=True)
class Fields:
    """An entry's fields as its line shows them (each on one line)."""
    type: str
    title: str
    what: str
    how: str = ""
    why: str = ""
    rejected: str = ""
    applicability: str = ""

    NAMES = ("title", "what", "how", "why", "rejected", "applicability")

    @classmethod
    def of(cls, text: str) -> "Fields | None":
        """The fields of the entry line *text*, or None when it is no line the renderer
        writes back exactly. A ``(sources: …)`` list stays at the end of the last field."""
        line = _MARKER_END.sub("", text)
        lead = _LEAD.match(line)
        if lead is None or "\n" in line:
            return None
        values, name, rest = {}, "what", line[lead.end():]
        for key, label in _LABELS:
            before, mark, after = rest.partition(f" **{label}:** ")
            if mark:
                values[name], name, rest = before, key, after
        values[name] = rest
        fields = cls(type=lead.group(1), title=lead.group(2), **values)
        return fields if fields.line() == line else None

    def line(self) -> str:
        """The entry line of these fields, without a marker; "" for fields no entry has."""
        from core.ddd_entry_lifecycle import render_ddd_unit
        try:
            block = render_ddd_unit({k: getattr(self, k) for k in ("type", *self.NAMES)},
                                    date_str="2000-01-01", source="S4")
        except ValueError:
            return ""
        return block.split("\n", 1)[0]


# ── what it allows ────────────────────────────────────────────────────────────

# Whether an entry is a person's decision is a question of meaning: the model that proposes a
# correction answers it for each entry (``corrections.SCHEMA``: ``decided_by_person``). What
# code knows for certain is added to that, never taken from it: the person's name, their own
# words quoted by a session, words CDF recorded as theirs (``standing``). A word such as "user"
# says nothing about who decided: a third of a project's entries only describe what one sees.
# scripts written without spaces: a letter of these next to a word does not make it another
_CJK = r"\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7af"
_LETTER = rf"[^\W{_CJK}]"


def _named(name: str) -> str:
    """*name* as it is written ("Will" is one, "will" is not), not as a part of a longer word,
    of an address or of a path."""
    starts, ends = (not re.match(f"[{_CJK}]", c) for c in (name[0], name[-1]))
    return ((rf"(?<!{_LETTER})" if starts else "") + r"(?<![@/.-])" + f"(?-i:{re.escape(name)})"
            + (rf"(?!{_LETTER})" if ends else "") + "(?!/)")


@functools.lru_cache(maxsize=32)
def _persons(names: tuple[str, ...]) -> re.Pattern[str]:
    return re.compile("|".join(map(_named, names)) or r"(?!)", re.IGNORECASE)


#: the sources that write down what was said in a session: what they quote in 「」 is the
#: person's own wording (S4 and S6 quote code and documents)
_SESSION_SOURCES = frozenset({"S1", "S2", "S7"})


def names_the_person(text: str, names: Sequence[str] = (), *, source: str = "") -> bool:
    """Whether an entry names the person, or quotes them."""
    return (source in _SESSION_SOURCES and "「" in text) or bool(_persons(tuple(names)).search(text))


def names_key(project: str) -> str:
    return f"names:{project}"


def read_person_names(workspace: Path, repos: Sequence[Path]) -> list[str]:
    """What the person is called: their git identity in the project's repositories, and the
    names of USER.md. An entry may say who decided by name."""
    from .sources.commit_coverage import _git
    found: list[str] = []
    logins: list[str] = []
    for repo in repos:
        found.append(_git(repo, "config", "user.name") or "")
        login = (_git(repo, "config", "user.email") or "").strip().partition("@")[0]
        logins.append(login.rpartition("+")[2])          # 123+login@users.noreply…
    try:
        text = (Path(workspace) / ".context" / "USER.md").read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        text = ""
    # a line may say more than the name ("Ada — call her **Lady A**"): of its words, the ones
    # written as names are taken, or every entry with "call" in it would speak of the person
    said = re.findall(r"^- \*\*(?:Name|What to call you):\*\*[ \t]*(\S.*)$", text, re.MULTILINE)
    words = [w for line in [*found, *said] for w in re.split(r"[\s,;:()/*_`\"'“”—–]+", line)]
    names = {n.strip() for n in found} | {w for w in words if w != w.lower() or not w.isascii()}
    # a login that only repeats a name in small letters may be a common word ("will", "mark")
    names |= {n for n in logins if len(n) >= 4 and n not in {m.lower() for m in names}}
    return sorted(n for n in names if len(n) >= 2 and not n.isdigit())


def person_names(conn: sqlite3.Connection, project: str) -> tuple[str, ...]:
    """The names the person goes by, as the last run recorded them (``read_person_names``,
    kept by ``corrections._refresh``: judging a unit runs no git)."""
    row = conn.execute("SELECT value FROM correction_state WHERE key=?", (names_key(project),)).fetchone()
    return tuple(_json(row[0], [])) if row else ()


@dataclass(frozen=True)
class Standing:
    refusal: str | None              # why no commit corrects it
    said: datetime | None = None     # when what it says was so
    own_only: bool = False           # it may be a person's decision: the person's own commits only
    fields: Fields | None = None


def said_of(conn: sqlite3.Connection, root_ids: Iterable[str], *, correction: bool = False
            ) -> datetime | None:
    """When a unit resting on *root_ids* was so: its newest evidence, a commit by when it
    was made (``commit_mainline``), anything else by when it was seen. A *correction* also
    cites the entry it corrected, which says nothing about time and is left out."""
    ids = [str(r) for r in root_ids or ()]
    if not ids:
        return None
    rows = conn.execute(
        "SELECT r.root_kind, r.observed_at, m.committed_at FROM evidence_roots r "
        "LEFT JOIN commit_mainline m ON m.root_id = r.root_id "
        f"WHERE r.root_id IN ({','.join('?' * len(ids))})", ids).fetchall()
    times = [when(row[2]) or when(row[1]) for row in rows
             if not (correction and row[0] == "corpus_unit")]
    return max((t for t in times if t), default=None)


def _json(value: Any, default: Any) -> Any:
    try:
        return json.loads(value) if isinstance(value, str) else (default if value is None else value)
    except ValueError:
        return default


def _record(conn: sqlite3.Connection, unit_id: str) -> dict[str, Any] | None:
    """What CDF recorded of a written unit: the live tables (30 days), else the evaluation
    log (180 days); None when neither knows it."""
    row = conn.execute(
        "SELECT u.claim_group, i.source_v2, i.source, i.evidence_root_ids, i.extraction_pass, i.created_at "
        "FROM ingestion_units u JOIN ingestion_inbox i ON i.id=u.candidate_id WHERE u.unit_id=?",
        (unit_id,)).fetchone()
    if row is not None:
        return {"claim": _json(row[0], {}), "source": str(row[1] or row[2]), "roots": _json(row[3], []),
                "pass": row[4], "at": row[5]}
    row = conn.execute("SELECT record, source, at FROM ingestion_eval_log WHERE unit_id=?",
                       (unit_id,)).fetchone()
    if row is None:
        return None
    kept = _json(row[0], {})
    return {"claim": _json(kept.get("claim_group"), {}), "source": str(row[1]),
            "roots": _json(kept.get("evidence_root_ids"), []), "pass": kept.get("extraction_pass"),
            "at": row[2]}


def _written_line(unit_id: str, claim: Mapping[str, Any]) -> str:
    """The entry line the writer wrote for the unit, rendered from its record; "" when it
    cannot be."""
    from .writer import render_unit
    claim = dict(claim)
    if claim.get("kind") == "gap":
        # an open issue, as the writer wrote one while they were kept in the documents
        # (until docs/design/2026-11-30-cdf-gaps-out-of-ddd.md)
        claim.update(kind="cognition", type="guideline", how=claim.get("proposed_next"),
                     applicability=f"gap kind: {claim.get('gap_kind') or 'unknown'}")
    try:
        block = render_unit({"destination": {"store": "DDD"}}, unit_id, claim)
    except (TypeError, ValueError, AttributeError):
        return ""
    return block.split("\n", 1)[0]


def _bootstrap_record(project_dir: Path, line: str) -> dict[str, Any] | None:
    """The row a Brain's setup recorded for the entry it wrote as *line* (``applied.json``)."""
    from core.brain_bootstrap.apply import APPLIED_FILE
    try:
        rows = json.loads((project_dir / APPLIED_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return next((r for r in rows if isinstance(r, dict) and r.get("line") == line), None) \
        if isinstance(rows, list) else None


def unedited(conn: sqlite3.Connection, entry: DocEntry) -> bool:
    """Whether the CDF entry is still exactly what the writer wrote for its unit."""
    record = _record(conn, f"{entry.cand}.unit") if entry.cand else None
    return bool(record and entry.whole
                and _written_line(f"{entry.cand}.unit", record["claim"]) == entry.text)


def standing(conn: sqlite3.Connection, workspace: Path, project: str, entry: DocEntry) -> Standing:
    """What *entry* allows (module doc). Raises ``sqlite3.Error`` when the store cannot be
    read: nothing is decided on a guess."""
    fields = Fields.of(entry.text)
    own_only = names_the_person(entry.text, person_names(conn, project), source=entry.source)
    if entry.twin:
        return Standing("ambiguous")
    if entry.cand is None:
        if entry.source != "bootstrap":
            return Standing("human_written")
        row = _bootstrap_record(Path(workspace) / "Projects" / project, entry.text)
        if row is None or not entry.whole:
            return Standing("edited")
        if "user" in [str(s).strip() for s in row.get("sources") or []]:
            return Standing("user_words")            # the person's own answer at setup
        # recorded by its local day: over everywhere by noon UTC of the day after
        day = when(row.get("at"))
        said = day + timedelta(days=1, hours=12) if day else None
    else:
        unit_id = f"{entry.cand}.unit"
        basis = conn.execute("SELECT basis FROM unit_basis WHERE unit_id=?", (unit_id,)).fetchone()
        record = _record(conn, unit_id)
        if (basis and basis[0] == "user") or (record and record["source"] == "S1"):
            return Standing("user_words")
        if record is None:
            return Standing("no_time")
        if not entry.whole or _written_line(unit_id, record["claim"]) != entry.text:
            return Standing("edited")
        # words of the person the entry quotes, though the isolated check did not take
        # them as saying what it says; or it was so before it was corrected
        own_only = (own_only or bool(record["claim"].get("user_quote"))
                    or bool((record["claim"].get("corrects") or {}).get("own_only")))
        said = (said_of(conn, record["roots"], correction=record["pass"] == CORRECTION_PASS)
                or when(record["at"]))
    if said is None:
        return Standing("no_time")
    if fields is None or not entry.section:
        return Standing("unparsed")
    return Standing(None, said, own_only, fields)


def refusal(entry: Standing, commits: Sequence[CommitFact]) -> str | None:
    """Why the cited *commits* may not correct an entry of this standing, or None. Every one
    of them has to be allowed to: merged, later than the entry, and the person's own when
    the entry says a person decided it."""
    if not commits:
        return "no_commit"
    if not all(c.on_main for c in commits):
        return "not_on_main"
    if entry.refusal:
        return entry.refusal
    if entry.said is None or min(c.at for c in commits) <= entry.said:
        return "older_than_entry"
    if entry.own_only and not all(c.own for c in commits):
        return "user_decided"
    return None


# ── the corrected text ────────────────────────────────────────────────────────

def squash(text: str) -> str:
    """*text* as quotes are compared: no white space, no punctuation, one case."""
    return re.sub(r"[\W_]+", "", (text or "").lower())


#: what new text may not hold: it would end the title, open a field or be read as a mark
_MARKUP = ("<!--", "-->", "**")


def edited(fields: Fields, edits: Sequence[Mapping[str, Any]]) -> tuple[Fields | None, str | None]:
    """*fields* with each edit's ``quote`` replaced by its ``now`` (empty: dropped), or (None,
    why not): a quote that is not exactly once in the entry, inside one field; new text that
    says the same; markup; two quotes that overlap; nothing left of the
    title or the statement."""
    if not edits:
        return None, "no_edit"
    # an answer that only adds to what the entry says shows nothing false in it; one that
    # replaces a sentence may narrow another on the way ("…, unless B")
    adds = 0
    line = fields.line()
    spans: dict[str, list[tuple[int, int, str]]] = {}
    for edit in edits:
        quote = " ".join(str(edit.get("quote") or "").split())
        now = " ".join(str(edit.get("now") or "").split())
        homes = [n for n in Fields.NAMES if quote and quote in getattr(fields, n)]
        if not quote or line.count(quote) != 1 or len(homes) != 1:
            return None, "quote_not_once"
        name = homes[0]
        if any(mark in now for mark in _MARKUP) or (name == "title" and "|" in now):
            return None, "markup"
        if now and squash(now) == squash(quote):
            return None, "same_text"
        adds += bool(now) and squash(quote) in squash(now)
        start = getattr(fields, name).index(quote)
        spans.setdefault(name, []).append((start, start + len(quote), now))
    if adds == len(edits):
        return None, "only_adds"
    changed: dict[str, str] = {}
    for name, parts in spans.items():
        text, end = getattr(fields, name), len(getattr(fields, name)) + 1
        for start, stop, now in sorted(parts, reverse=True):
            if stop > end:
                return None, "edits_overlap"
            text, end = text[:start] + now + text[stop:], start
        changed[name] = " ".join(text.split())
    new = replace(fields, **changed)
    if not new.title or not new.what or Fields.of(new.line()) != new:
        return None, "nothing_left" if not (new.title and new.what) else "markup"
    return new, None
