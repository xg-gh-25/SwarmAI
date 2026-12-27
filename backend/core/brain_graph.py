"""brain_graph — the entries of MEMORY.md, EVOLUTION.md and STEERING.md, for the page that
shows what every reply carries (desktop places/brain/MemoryView).

The page reads entries: each opens in place with its whole text, and one that CDF wrote can be
withdrawn from there. This module serves the three files in one shape:

- ``build_brain_graph(MEMORY.md)``: the 7-type ontology (principle / correction /
  decision / model / guideline / pitfall / process) from ``parse_entries``.
- ``build_evolution_graph(EVOLUTION.md)``: the ``### `` block entries, by kind
  (correction ``### Cnnn``, competence ``### Knnn`` under "## Competence Learned",
  class / data-point / … for older shapes).
- ``build_rules_graph(STEERING.md)``: the person's standing rules, all of the kind ``rule``:
  what CDF kept from their words and every line or paragraph they wrote themselves, titled
  by its whole first line. The file's own guidance (its comments, what stands before its
  first section and after its closing rule in quotes or italics, ``_(…)_`` hints) is none.

Response shape: ``{nodes, entries, total}``.

- ``nodes``: ``[{type, count}]`` in display-priority order, only the types that have
  entries (a zero-count type would be a filter with nothing behind it).
- ``entries``: every entry, newest first.
- ``total``: the entry count, equal to the sum of the node counts.

An entry is ``{title, meta, type, date, text, anchor}``; an evolution entry also has ``id``
(``C103``) and ``label`` (its short title). ``text`` is what the entry says after its title,
without its marker comments. ``anchor`` is what POST /api/ingestion/redact takes to withdraw
it, only for an entry with CDF's own marker (``entry_ids.redaction_anchor``'s rule); None for
a hand-written one, and for one whose marker stands more than once in the file (a copied
line): the withdrawal takes the first it finds, which may be the other one. ``date`` is ``YYYY-MM-DD`` or None: for MEMORY and STEERING the entry's
trailing stamp ``(2026-11-02, run_…)``, else the first date in its line, else its
last-referenced date; for EVOLUTION the date in the header (``### C103 | 2026-11-24``).
Newest first sorts by that date, an undated entry last, keeping document order among
equal dates. A content with nothing in it has no entries; a parser that fails raises, so the
page says it could not read the file, never that nothing is there.
"""
from __future__ import annotations

import re
from collections import Counter
from datetime import date as _date
from textwrap import dedent
from typing import Optional

from core.ddd_entry_lifecycle import VALID_TYPES, parse_entries

__all__ = [
    "build_brain_graph", "build_evolution_graph", "build_rules_graph",
    "MEMORY_DISPLAY_ORDER", "EVOLUTION_DISPLAY_ORDER",
]

# DISPLAY-priority ordering. Node ORDER follows the cognitive priority, NOT the
# VALID_TYPES tuple order (9 callers depend on that tuple; it is left untouched).
# MEMORY_DISPLAY_ORDER MUST be a permutation of VALID_TYPES (a missing type would
# silently drop its entries from the nodes; an extra would be a phantom).
MEMORY_DISPLAY_ORDER = (
    "principle", "correction",      # meta-cognitive
    "decision", "model",            # cognitive
    "guideline", "pitfall", "process",  # operational
)

# EVOLUTION has its own vocabulary. Priority: recurring structural patterns (class),
# corrections, what the agent learned it can do (competence), then the supporting
# kinds; 'entry' is the catch-all fallback, LAST.
EVOLUTION_DISPLAY_ORDER = (
    "class", "correction", "competence", "meta-correction", "root-cause",
    "data-point", "directive", "failed-evolution", "entry",
)

MEMORY_PATH, EVOLUTION_PATH, STEERING_PATH = (
    ".context/MEMORY.md", ".context/EVOLUTION.md", ".context/STEERING.md")

_DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")
# A trailing stamp: "(2026-11-02)" / "(2026-08-25, run_f291ad72)".
_PAREN_DATE_RE = re.compile(r"\((\d{4}-\d{2}-\d{2})\b[^()]*\)")
# The leading id of an evolution header: C103 / K007 / F001.
_EVO_ID_RE = re.compile(r"^([A-Za-z]\d+)\b")
# The body's first bold after a field label: "- **Correction**: **Assert a state …**".
_BODY_BOLD_RE = re.compile(r"^\s*-\s*\*\*[^*]+\*\*\s*:\s*\*\*(.+?)\*\*")
# Leading bracket tags in a title: "[C-bias] Next-step proposals …".
_TAGS_RE = re.compile(r"^(?:\[[^\]]*\]\s*)+")
# MEMORY.md's sections about the file itself (context/MEMORY.md): no entries.
_ABOUT_THE_FILE = frozenset({"Memory Rules", "How This Works"})
# Where a long bold title turns into its explanation.
_TITLE_CUTS = (": ", " — ", "; ")
_COMMENT_RE = re.compile(r"<!--.*?-->", re.S)
# An entry's own lead: "- [decision] **Its title**", then what separates it from the text.
_LEAD_RE = re.compile(r"^- (?:\[\w+\] )?\*\*.+?\*\*[ \t]*(?:[—–:-][ \t]+)?")
# A bold lead of a hand-written rule: "**Tests first:** …", "**Tests first** — …".
_BOLD_LEAD_RE = re.compile(r"^(?:\*\*([^*]+[.:!?。：！？])\*\*|\*\*([^*]+)\*\*[ \t]*[—–:：-](?=\s))[ \t]*")
_ITEM_RE = re.compile(r"^(?:[-*]|\d+[.)])\s+(.*)$")
# An evolution block's field label: "- **Correction**: ".
_FIELD_RE = re.compile(r"^\s*-\s*\*\*[^*]+\*\*\s*:\s*")


def _valid_date(s: Optional[str]) -> Optional[str]:
    if not s:
        return None
    try:
        return _date.fromisoformat(s).isoformat()
    except ValueError:
        return None


def _newest_first(items: list[dict]) -> list[dict]:
    # sorted(reverse=True) is stable: equal dates keep document order; "" (undated) last
    return sorted(items, key=lambda it: it.get("date") or "", reverse=True)


def _plain(text: str) -> str:
    """The text without its comments, whole."""
    return "\n".join(line.rstrip() for line in _COMMENT_RE.sub("", text).strip().splitlines()).strip()


def _anchor(path: str, section: str, marked: str, once: frozenset[str],
            folded: frozenset[str] = frozenset()) -> Optional[str]:
    """What withdraws the entry *marked* (its text with comments), or None when it carries no
    marker of its own or one that is not in *once* (``_once``); *folded*: the ids of the units
    folded into it, which are not it."""
    from core.ingestion.units import cand_marker
    own = cand_marker(marked)
    return f"{path}#{section}#cand:{own}" if own in once and own not in folded else None


def _once(content: str) -> frozenset[str]:
    """The marker ids that stand exactly once in the file: each names one entry."""
    from core.ingestion.units import _MARKER
    return frozenset(i for i, n in Counter(_MARKER.findall(content or "")).items() if n == 1)


def _graph(items: list[dict], order: tuple[str, ...]) -> dict:
    items = _newest_first(items)
    counts = Counter(it["type"] for it in items)
    return {"nodes": [{"type": t, "count": counts[t]} for t in order if counts[t]],
            "entries": items, "total": len(items)}


def _memory_entry_date(e) -> Optional[str]:
    stamps = _PAREN_DATE_RE.findall(e.raw_text or "")
    for s in reversed(stamps):
        if _valid_date(s):
            return _valid_date(s)
    if e.created_date:
        return e.created_date.isoformat()
    if e.last_referenced:
        return e.last_referenced.isoformat()
    return None


def build_brain_graph(memory_content: str) -> dict:
    """The type counts and the entries of MEMORY.md (see the module docstring)."""
    once = _once(memory_content)
    items: list[dict] = []
    for e in parse_entries(memory_content):
        # parse_entries coerces unknown types to the default, so entry_type is always
        # in VALID_TYPES; guard anyway so total == sum(node counts) always holds
        if e.entry_type not in VALID_TYPES or e.section in _ABOUT_THE_FILE:
            continue
        items.append({
            "title": e.title,
            # meta: a short human hint (last-referenced date if known, else section)
            "meta": (e.last_referenced.isoformat() if e.last_referenced else e.section or ""),
            "type": e.entry_type,
            "date": _memory_entry_date(e),
            "text": _plain(_LEAD_RE.sub("", e.raw_text or "", count=1)),
            "anchor": _anchor(MEMORY_PATH, e.section or "", e.raw_text or "", once),
        })
    return _graph(items, MEMORY_DISPLAY_ORDER)


def _hidden_lines(lines: list[str]) -> set[int]:
    """The lines of STEERING.md that are inside a comment running over several lines (its
    examples), which are no rules; a comment within one line is left to ``_plain``."""
    out: set[int] = set()
    inside = False
    for i, line in enumerate(lines):
        rest = _COMMENT_RE.sub("", line)
        if inside:
            out.add(i)
            inside = "-->" not in rest
        elif "<!--" in rest:
            out.add(i)
            inside = True
    return out


def _kept_rule(e, hidden: set[int], section: str, once: frozenset[str]) -> tuple[dict, int]:
    """A rule CDF wrote into STEERING.md, and the line after it. A comment block right after
    it ends it: that is not its text, and what stands behind the comment is another rule."""
    end = next((n for n in range(e.line_number + 1, e.end_line + 1) if n in hidden), e.end_line + 1)
    raw = "\n".join((e.raw_text or "").splitlines()[:end - e.line_number])
    return {"title": e.title, "meta": section, "type": "rule", "date": _memory_entry_date(e),
            "text": _plain(_LEAD_RE.sub("", raw, count=1)),
            "anchor": _anchor(STEERING_PATH, e.section or "", raw, once)}, end


def _written_rule(own: list[str], section: str, outside: bool) -> Optional[dict]:
    """A rule the person wrote, from its lines; None for the file's own words: a ``_(…)_``
    hint, a line of dashes, and *outside* the sections a sentence in italics."""
    said = _plain("\n".join(own)).splitlines()
    # wrapped lines are one sentence; what is listed under it is its text
    under = next((n for n, x in enumerate(said) if n and _ITEM_RE.match(x.strip())), len(said))
    title = " ".join(" ".join(said[:under]).split())
    if not title or re.fullmatch(r"_\(.*\)_|[-*_ ]+", title) or (outside and re.fullmatch(r"_.*_", title)):
        return None
    # a bold lead ("**Short messages.** Two lines at most") is its title, the rest its text; a
    # bold word inside a sentence ("**Never** commit to main") is not
    lead = _BOLD_LEAD_RE.match(title)
    rest = title[lead.end():].strip() if lead else ""
    stamp = _PAREN_DATE_RE.findall("\n".join(said))
    text = "\n".join(x for x in (rest, dedent("\n".join(said[under:]))) if x)
    return {"title": (lead.group(1) or lead.group(2)).strip() if lead and rest else title,
            "meta": section, "type": "rule", "date": _valid_date(stamp[-1]) if stamp else None,
            "text": text, "anchor": None}


def build_rules_graph(steering_content: str) -> dict:
    """The person's standing rules in STEERING.md (see the module docstring)."""
    from core.ingestion.units import cand_marker
    items: list[dict] = []
    lines = steering_content.splitlines()
    hidden, once = _hidden_lines(lines), _once(steering_content)
    kept = {e.line_number: e for e in parse_entries(steering_content)
            if e.line_number not in hidden and cand_marker(e.raw_text or "")}
    # before the first section and after the closing rule the file speaks for itself
    section, outside, own, i = "", True, [], 0

    def written() -> None:
        rule = _written_rule(own, section, outside) if own else None
        own.clear()
        if rule:
            items.append(rule)

    while i < len(lines):
        line, e = lines[i], kept.get(i)
        if e is not None:
            written()
            rule, i = _kept_rule(e, hidden, section, once)
            items.append(rule)
            continue
        if not line.strip() and i not in hidden and own and next((x for x in lines[i:] if x.strip()), "")[:1].isspace():
            i += 1          # a list under the rule, after an empty line, is still its text
            continue
        heading = re.match(r"^#{1,6}\s+(.*)$", line)
        dashes = re.fullmatch(r"\s*(?:-{3,}|\*{3,}|_{3,})\s*", line)
        if i in hidden or not line.strip() or heading or dashes or (outside and line.startswith(">")):
            written()
            if i not in hidden and line.startswith("## "):
                section, outside = line[3:].strip(), False
            elif i not in hidden and dashes:
                outside = True
        else:
            line = re.sub(r"^>\s?", "", line)
            bullet = _ITEM_RE.match(line)
            # a line at the margin after an indented one is a paragraph of its own
            if bullet or (own and own[-1][:1].isspace() and not line[:1].isspace()):
                written()
            own.append(bullet.group(1) if bullet else line)
        i += 1
    written()
    return _graph(items, ("rule",))


def _evo_label(header: str, ident: Optional[str], body: list[str]) -> str:
    """The short title of an evolution entry: the header's own text after its id and
    date ("C093 | 2026-11-01 · CLASS B: observe before asserting"), else the body's first
    bold, cut where it turns into its explanation; "" when there is neither (the header
    is only an id and a date: the id alone says it, not the header again)."""
    rest = header
    if ident:
        rest = rest[len(ident):]
    rest = _DATE_RE.sub("", rest)
    rest = _TAGS_RE.sub("", rest.strip(" |·-—\t")).strip(" |·-—\t")
    if rest:
        return rest
    for line in body:
        m = _BODY_BOLD_RE.match(line)
        if not m:
            continue
        text = _TAGS_RE.sub("", m.group(1).strip()).strip()
        for cut in _TITLE_CUTS:
            i = text.find(cut)
            if i >= 12:
                text = text[:i]
        return text.strip().rstrip(".")
    return ""


def _evo_text(label: str, body: list[str]) -> str:
    """What a block says: its lines without the first field's label, and without its bold
    lead when that is the title already shown (a lead longer than the title stays whole)."""
    lines = _plain("\n".join(body)).splitlines()
    if not lines:
        return ""
    first = _FIELD_RE.sub("", lines[0], count=1)
    m = re.match(r"^\*\*(.+?)\*\*\s*", first)
    if m and _TAGS_RE.sub("", m.group(1).strip()).strip().rstrip(".") == label:
        first = first[m.end():]
    return "\n".join([first, *lines[1:]]).strip()


def build_evolution_graph(evolution_content: str) -> dict:
    """The kind counts and the entries of EVOLUTION.md (see the module docstring).

    EVOLUTION.md's entries are ``### `` blocks, which parse_entries cannot parse (it
    reads ``## `` sections and ``- `` bullets), so this scans the headers; a block runs
    to the next ``###`` or ``##``. Structural section markers ("Core Principle", …)
    are filtered by archive_browse.is_real_evolution_entry; a kind outside
    EVOLUTION_DISPLAY_ORDER folds into 'entry' so total == sum(node counts)."""
    from core.archive_browse import _evolution_kind, is_real_evolution_entry

    items: list[dict] = []
    once = _once(evolution_content)
    from core.ingestion.writer import _FOLD_LINE
    blocks: list[tuple[str, list[str], str]] = []
    current: Optional[tuple[str, list[str], str]] = None
    section = ""
    for line in evolution_content.splitlines():
        if line.startswith("### "):
            current = (line[4:].strip(), [], section)
            blocks.append(current)
        elif line.startswith("## ") or line.startswith("# "):
            current = None
            section = line[3:].strip() if line.startswith("## ") else section
        elif current is not None:
            current[1].append(line)
    for header, body, inside in blocks:
        if not is_real_evolution_entry(header):
            continue
        kind = _evolution_kind(header)
        if kind not in EVOLUTION_DISPLAY_ORDER:
            kind = "entry"
        m = _EVO_ID_RE.match(header)
        ident = m.group(1).upper() if m else None
        dm = _DATE_RE.search(header)
        label, whole = _evo_label(header, ident, body), "\n".join(body)
        folded = frozenset(f.group(3) for f in _FOLD_LINE.finditer(whole))
        items.append({
            "title": header,
            "meta": "",
            "type": kind,
            "date": _valid_date(dm.group(0) if dm else None),
            "id": ident,
            "label": label,
            "text": _evo_text(label, body),
            "anchor": _anchor(EVOLUTION_PATH, inside, whole, once, folded),
        })
    return _graph(items, EVOLUTION_DISPLAY_ORDER)
