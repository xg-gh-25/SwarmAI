"""What the Brain page looks up across every Brain at once (docs/design/2026-12-27-places.md,
"Brain"): the search over everything, and what was decided and corrected this week.

``search(q)`` reads and ranks with what ``cognition find`` has (``core.addressing``,
``core.cognition``): every Brain's units, MEMORY and EVOLUTION; the other documents of
``Knowledge/`` and the mounted folders come from their full-text index, which picks the
candidates. One corpus holds them all, so one scorer orders them (scores of two corpora do not
compare). With *brain*
only that Brain is searched: its units, the documents of its repositories, then its code.

``languages()``: what the entries it searches are written in (core/brain_find_further asks).

``recent()`` reads the entries the Brain pages show (``core.brain_knowledge``) and the
corrections of ``EVOLUTION.md``, those folded into a class entry included.

``of_brain(name)`` is the same for one Brain: its last decisions, whenever they were made.

All answer with whole entries of one shape (``_item``). ``path`` is relative to the
workspace and only ever inside a Brain, ``Knowledge/`` or ``.context/``; an entry read from
anywhere else (a mounted folder, a repository) has none. On a worker Hive the stores it may
not read are left out (``cognition.stores_for``).

Parsed files are kept by version (path, mtime, size): a Brain that did not change is not
parsed again. Synchronous and CPU-bound: callers run it off the event loop.

Public: ``search``, ``languages``, ``recent``, ``of_brain``, ``MAX_HITS``, ``RECENT_MAX``.
"""
from __future__ import annotations

import logging
import posixpath
import re
import threading
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable, Optional

from core import addressing, brain_knowledge as bk, cognition
from core.addressing import Unit
from core.project_agent import GENERAL_BRAIN

logger = logging.getLogger(__name__)

MAX_HITS = 40
RECENT_MAX = 20
QUERY_MAX = 400                  # characters of the query that are searched for
_TEXT_BUDGET = 400_000           # characters of entry text one answer carries
_SECTION_MAX = 20_000            # of a document's section shown whole; of a longer one, the passage found:
_PASSAGE_MAX = 2_000
_CODE_HITS = 8
_INDEX_HITS = 200                # read from the full-text index, before what others already hold is dropped
_INDEX_WAIT_MS = 3_000           # for a lock on it: then it is named as not searched
_KEPT_MAX = 256
_SAMPLE = 60                     # entries of a store that tell its language, and the characters read of each
_SAMPLE_CHARS = 600

_ENTRY = re.compile(r"^\s*-\s*\[([a-z]+)(?::[a-z_-]+)?\]\s*\*\*(.+?)\*\*\s*(?:—\s*)?", re.S)
_CORRECTION = re.compile(r"^###\s+([CK])\d+\s*\|\s*(\d{4}-\d{2}-\d{2})[^\n]*\n"
                         r"-\s*\*\*[A-Za-z]+\*\*\s*:\s*\*\*(.+?)\*\*\s*", re.S)
# bookkeeping of a class entry: the numbers it holds, and the number before a folded title
_HOLDS = re.compile(r"\s*\*\*(?:Also )?[Hh]olds:\*\*\s*[CK]\d+(?:\s*,\s*[CK]\d+)*")
_FOLDED = re.compile(r"^- [CK]\d+ \((\d{4}-\d{2}-\d{2})\):", re.M)
_HEADING = re.compile(r"^#{1,6}\s+(.+?)\s*#*\s*(?:\n|$)")
_DATE = re.compile(r"\((\d{4}-\d{2}-\d{2})\b")

_kept: dict[str, tuple[tuple, list[Unit]]] = {}
_lock = threading.Lock()


# ── reading, kept by file version ────────────────────────────────────────────

def _versioned(key: str, files: Iterable[Path], read: Callable[[], list[Unit]]) -> list[Unit]:
    """What *read* gives for *files*, read again only when one of them changed. The version
    is taken before the read: a write in between is seen by the next call."""
    stamp = []
    for p in files:
        try:
            st = p.stat()
        except OSError:
            continue
        stamp.append((str(p), st.st_mtime_ns, st.st_size))
    version = tuple(stamp)
    with _lock:
        hit = _kept.get(key)
    if hit and hit[0] == version:
        return hit[1]
    units = read()
    with _lock:
        _kept[key] = (version, units)
        while len(_kept) > _KEPT_MAX:                # the one kept longest: a Brain that is gone
            _kept.pop(next(iter(_kept)))
    return units


def _brain_units(name: str) -> list[Unit]:
    root = addressing.brain_root(name)
    if root is None:
        return []
    files = [p for _s, _d, p in addressing._all_files(root, [], addressing.is_general(name))]
    return _versioned(f"brain:{root}", files, lambda: addressing.ddd_units(name).units)


def _context_units(store: str) -> list[Unit]:
    """The entries of MEMORY or EVOLUTION with their archives; the files' own guidance
    (how they are kept) is no entry."""
    files = cognition.store_files(store)
    units = _versioned(f"{store}:{cognition.context_dir()}", files, lambda: cognition.store_units(store))
    return [u for u in units if u.text.lstrip().startswith("### " if store == "evolution" else "- ")]


def _names() -> list[str]:
    """Every Brain by name, General first (a project carrying that name is not listed), also
    one that holds only documents of its own and no main one."""
    return [name for name, root, _has in addressing.projects() if root is not None]


# ── one shape ────────────────────────────────────────────────────────────────

def _parts(text: str) -> tuple[str, str, str, Optional[str]]:
    """(type, title, the rest, the date it names) of a whole entry. A text with no title of
    its own has "" (the caller says where it stands instead)."""
    plain = bk._plain(text)
    m = _CORRECTION.match(plain)
    if m:
        words = _FOLDED.sub(r"- \1:", _HOLDS.sub("", plain[m.end():])).strip()
        return ("correction" if m.group(1) == "C" else ""), m.group(3).strip(), words, m.group(2)
    dated = _DATE.search(plain)
    m = _ENTRY.match(plain)
    if m:
        return m.group(1), " ".join(m.group(2).split()), plain[m.end():].strip(), dated.group(1) if dated else None
    m = _HEADING.match(plain)
    if m:
        return "", m.group(1), plain[m.end():].strip(), None
    return "", "", plain, None


def _item(*, title: str, text: str, kind: str, store: str, path: Optional[str], doc: str,
          brain: Optional[str] = None, line: Optional[int] = None, section: str = "",
          date: Optional[str] = None, archived: bool = False, anchor: Optional[str] = None) -> dict[str, Any]:
    """One entry. ``store``: brain / memory / corrections / library / repository / code;
    ``anchor``: what a withdrawal names (``POST /ingestion/redact``), when it can be."""
    return {"title": title, "text": text, "type": kind, "store": store, "brain": brain,
            "doc": doc, "section": section, "path": path, "line": line, "date": date,
            "archived": archived, "anchor": anchor}


def _anchor(workspace: Path, rel: str, unit_id: Optional[str], elsewhere: bool = False) -> Optional[str]:
    """The withdrawal anchor of a CDF-written entry of a main file, as the parser that
    resolves it names it; None for a hand-written one, and for one that is *elsewhere* (an
    archive, a document of its own) or whose marker does not name it alone."""
    if not unit_id or elsewhere:
        return None
    from core.ingestion.units import parse_units, single_markers
    try:
        if unit_id not in single_markers((workspace / rel).read_text(encoding="utf-8")):
            return None
        units = parse_units(workspace / rel, root=workspace)
    except (OSError, ValueError):
        return None
    return next((u.anchor for u in units if u.identity == f"cand:{unit_id}"), None)


def _file_day(path: Path) -> Optional[str]:
    try:
        return datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).isoformat()
    except OSError:
        return None


def _of_unit(workspace: Path, store: str, brain: Optional[str], u: Unit,
             written: dict[str, dict[str, Any]]) -> dict[str, Any]:
    from core.ingestion.units import cand_marker
    kind, title, text, day = _parts(u.text)
    archived = u.store == "archive" or "-archive" in u.doc
    base = (".context" if brain is None else "Knowledge/Library" if brain == GENERAL_BRAIN else f"Projects/{brain}")
    rel = posixpath.normpath(f"{base}/{u.rel}")     # ../Internal/x.md: the General Brain's other folder
    unit_id = cand_marker(u.text)
    date = (written.get(unit_id or "") or {}).get("written_at") or day
    if date is None and u.store == "corpus":
        date = _file_day(Path(u.path))          # a document of its own: when it last changed
    return _item(title=title or u.section or Path(u.doc).stem, text=text, kind=kind, store=store, brain=brain,
                 doc=Path(u.doc).name, section=u.section, path=rel, line=u.line, date=date,
                 archived=archived, anchor=_anchor(workspace, rel, unit_id, archived or u.store == "corpus"))


def _of_library(workspace: Path, row: dict[str, Any]) -> dict[str, Any]:
    source, heading = str(row.get("source") or ""), str(row.get("heading") or "")
    knowledge = (workspace / "Knowledge").resolve()
    file = (knowledge / source).resolve()
    inside = file.is_relative_to(knowledge) and file.is_file()      # a mount's key is no file here
    kind, title, text, day = _parts(str(row.get("text") or ""))
    store = str(row.get("store") or "library")
    return _item(title=title or heading or Path(source).stem, text=text, kind=kind, store=store,
                 brain=row.get("brain"), doc=source if store == "repository" else Path(source).name, section=heading,
                 path=f"Knowledge/{source}" if inside else None, line=row.get("line"),
                 date=(_file_day(file) if inside else None) or day)


# ── search ───────────────────────────────────────────────────────────────────

def _indexed(query: str, bind: Optional[str] = None) -> list[dict[str, Any]]:
    """What the full-text index holds for *query*, best first: the documents of ``Knowledge/``
    and of the mounted folders, or with *bind* those of that Brain's repositories. Not
    through ``recall_filter``: it keeps what a prompt has room for (three, none for one plain
    word), and a person's search wants what there is. Raises when the index cannot be read,
    which recall's own reads answer with an empty list."""
    from config import get_app_data_dir
    if not (get_app_data_dir() / "data.db").is_file():
        return []                                    # no index here; never create one
    from core.knowledge_store import KnowledgeStore
    from core.recall_engine import RecallEngine
    from core.vec_db import open_vec_db
    with open_vec_db(busy_timeout_ms=_INDEX_WAIT_MS) as conn:
        if not conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'knowledge_fts'").fetchone():
            return []                                # nothing was indexed yet
        conn.execute("SELECT 1 FROM knowledge_fts LIMIT 1").fetchone()       # the store's own search hides a failure
        engine = RecallEngine(KnowledgeStore(conn))
        rows = engine.search(query, top_k=_INDEX_HITS, bind_project=bind)
        if engine.last_search_errors:
            raise RuntimeError(", ".join(engine.last_search_errors))
    return [{"source": str(r.get("source_file") or ""), "heading": r.get("heading") or "", "text": r.get("content") or ""}
            for r in rows]


def _passage(text: str, query: str) -> str:
    """Of a text longer than anyone reads in a list: its paragraphs from the first that holds a
    searched word on, each whole, as many as fit."""
    if len(text) <= _SECTION_MAX:
        return text
    words = query.casefold().split()
    parts = re.split(r"\n\s*\n", text)
    at = next((i for i, p in enumerate(parts) if any(w in p.casefold() for w in words)), 0)
    out = parts[at]
    for p in parts[at + 1:]:
        if len(out) + len(p) > _PASSAGE_MAX:
            break
        out += "\n\n" + p
    return out


def _whole_section(source: str, heading: str, chunk: str) -> tuple[str, Optional[int]]:
    """(The section of a ``Knowledge/`` file that holds *chunk*, whole, its line). A heading may
    stand in a file more than once ("Notes" under every day): the section is the one with the
    chunk's own lines in it. The chunk itself when there is none, and when the section is a list of
    entries (the chunk is one of them)."""
    from core.knowledge_store import is_cdf_multi_unit
    from core.recall_multi import _knowledge_text
    text = _knowledge_text(source)
    if text is None:
        return chunk, None
    lines = text.splitlines()
    heads = [(i, len(m.group(1)), m.group(2)) for i, s in enumerate(lines) if (m := re.match(r"(#{1,6})[ \t]+(.+?)[ \t]*$", s))]
    own = {s.strip() for s in chunk.splitlines() if s.strip()}
    spans = []
    for n, (start, level, title) in enumerate(heads):
        if title == heading:
            end = next((i for i, other, _t in heads[n + 1:] if other <= level), len(lines))
            if own <= {s.strip() for s in lines[start:end]}:
                spans.append((end - start, start, end))
    if not spans:
        return chunk, None
    _size, start, end = min(spans)
    section = "\n".join(lines[start:end]).rstrip()
    return (chunk if is_cdf_multi_unit(source, text) else section), start + 1


def _library(query: str) -> list[dict[str, Any]]:
    """The documents that no other part of the search reads: the General Brain's units stand
    for ``Library/`` and ``Internal/``, MEMORY's and EVOLUTION's for their archives."""
    from core.recall_multi import is_repo_doc_source
    rows = [r for r in cognition.worker_library(_indexed(query)) if not r["source"].startswith((*cognition.GENERAL_SOURCES, ".context/"))]
    out = []
    for r in rows[:MAX_HITS]:
        if not is_repo_doc_source(r["source"]):
            text, line = _whole_section(r["source"], r["heading"], r["text"])
            r = r | {"text": text, "line": line}
        out.append(r | {"text": _passage(r["text"], query)})
    return out


def _repo_docs(query: str, brain: str) -> list[dict[str, Any]]:
    """The documents of the repositories *brain* owns that match (read into the index under
    ``bind:<brain>/``)."""
    from core.knowledge_store import BIND_KEY_PREFIX
    mine = f"{BIND_KEY_PREFIX}{brain}/"
    return [r | {"source": r["source"][len(mine):], "text": _passage(r["text"], query), "store": "repository", "brain": brain}
            for r in _indexed(query, bind=brain)[:MAX_HITS] if r["source"].startswith(mine)]


def _code(query: str, brain: str) -> list[dict[str, Any]]:
    found = cognition.find_store("code", query, project=brain, top=_CODE_HITS)
    if found.note:
        raise RuntimeError(found.note)
    out = []
    for r in found.units:
        where = "/".join(x for x in (r.get("repo"), r.get("file_path")) if x)
        out.append(_item(title=str(r.get("name") or where), text=str(r.get("signature") or ""), kind="", store="code",
                         brain=brain, doc=where, path=None, line=r.get("line")))
    return out


def languages(brain: Optional[str] = None) -> dict[str, float]:
    """``{language: share}`` of what ``search`` looks through, by an even sample of the entries;
    a store that cannot be read is left out (the search names it)."""
    from core.knowledge_language import brain_languages
    chosen, _why = cognition.stores_for("ddd,memory,evolution") if brain is None else (["ddd"], {})
    texts: dict[str, str] = {}
    for name in ([brain] if brain is not None else _names()) if "ddd" in chosen else []:
        texts |= _sample(name, lambda name=name: _brain_units(name))
    for store in ("memory", "evolution"):
        if store in chosen:
            texts |= _sample(store, lambda store=store: _context_units(store))
    return brain_languages(texts)


def _sample(key: str, read: Callable[[], list[Unit]]) -> dict[str, str]:
    """{one name per entry: its text} of every so many entries that *read* gives."""
    try:
        units = read()
    except Exception:  # noqa: BLE001 -- the search itself says which store could not be read
        logger.debug("brain search: the language of %s not told", key, exc_info=True)
        return {}
    step = len(units) // _SAMPLE + 1
    return {f"{key}:{n}": units[n].text[:_SAMPLE_CHARS] for n in range(0, len(units), step)}


def search(workspace: Path, q: str, brain: Optional[str] = None) -> dict[str, Any]:
    """``{"query", "items", "unread"}``: at most ``MAX_HITS`` whole entries, best first;
    ``unread`` names the stores that could not be searched, so "nothing found" is never
    said for what was not read."""
    q = (q or "").strip()[:QUERY_MAX]
    if not q:
        return {"query": q, "items": [], "unread": []}
    pool: list[tuple[str, Optional[str], Any]] = []          # (store, brain, Unit or Library row)
    unread: list[str] = []

    def leg(store: str, read: Callable[[], list[tuple[str, Optional[str], Any]]]) -> None:
        try:
            pool.extend(read())
        except Exception:  # noqa: BLE001 -- one store that fails is named, the others still answer
            logger.warning("brain search: %s not searched", store, exc_info=True)
            if store not in unread:
                unread.append(store)

    if brain is not None:
        leg("brain", lambda: [("brain", brain, u) for u in _brain_units(brain)])
        if not addressing.is_general(brain):
            leg("repository", lambda: [("repository", brain, r) for r in _repo_docs(q, brain)])
    else:
        chosen, _why = cognition.stores_for("ddd,library,memory,evolution")
        for name in _names() if "ddd" in chosen else []:
            leg("brain", lambda name=name: [("brain", name, u) for u in _brain_units(name)])
        if "memory" in chosen:
            leg("memory", lambda: [("memory", None, u) for u in _context_units("memory")])
        if "evolution" in chosen:
            leg("corrections", lambda: [("corrections", None, u) for u in _context_units("evolution")])
        if "library" in chosen:
            leg("library", lambda: [("library", None, r) for r in _library(q)])

    # one corpus for one scorer: the ranking takes units, a Library row stands in as one
    def scored(i: int, store: str, x: Any) -> Unit:
        if not isinstance(x, Unit):
            return Unit("", "", 0, store, "", "", "block", f"{x.get('heading') or ''}\n{x.get('text') or ''}", str(i))
        # a text with no title of its own is shown under its section's: found by it too
        return x if x.text.lstrip().startswith(("- [", "#")) or not x.section else replace(x, text=f"{x.section}\n{x.text}")
    as_units = [scored(i, store, x) for i, (store, _b, x) in enumerate(pool)]
    at = {id(u): i for i, u in enumerate(as_units)}
    ranked, _more = cognition._rank(as_units, q, MAX_HITS * 2, sum(len(u.text) for u in as_units))
    best, room = ranked[:1], _TEXT_BUDGET        # the best one always, however long
    for u in ranked[1:]:                         # one that does not fit is passed over, not what follows it
        if len(u.text) <= room:
            best.append(u)
            room -= len(u.text)
    seen: set[str] = set()
    picked = []
    # an entry and its archived copy have one text: the one in force stands for both
    for u in sorted(best, key=lambda u: u.store == "archive" or "-archive" in u.doc):
        x = pool[at[id(u)]][2]
        key = bk._plain(x.text if isinstance(x, Unit) else str(x.get("text") or ""))
        if key not in seen:
            seen.add(key)
            picked.append(at[id(u)])
    order = {at[id(u)]: n for n, u in enumerate(best)}
    hits = [pool[i] for i in sorted(picked, key=order.__getitem__)][:MAX_HITS]

    from core.ingestion.units import cand_marker
    ids = [m for _s, _b, x in hits if isinstance(x, Unit) and (m := cand_marker(x.text))]
    conn = bk._connect()
    try:
        written = bk._records(conn, [{"unit_id": i} for i in ids])
    finally:
        if conn is not None:
            conn.close()
    items = [_of_unit(workspace, store, b, x, written) if isinstance(x, Unit) else _of_library(workspace, x)
             for store, b, x in hits]
    if brain is not None and not addressing.is_general(brain) and len(items) < MAX_HITS:
        leg("code", lambda: [("code", brain, i) for i in _code(q, brain)])
        items += [x for store, _b, x in pool if store == "code"][:MAX_HITS - len(items)]
    return {"query": q, "items": items, "unread": unread}


# ── this week ────────────────────────────────────────────────────────────────

def _corrections(workspace: Path, since: datetime) -> list[dict[str, Any]]:
    """The corrections written into ``EVOLUTION.md`` since *since*: its own entries, and those
    folded into a class entry, whose words are in this month's archive. A file not changed
    since then holds none."""
    from core.ingestion.units import cand_marker
    if cognition.worker_refusal("evolution"):
        return []
    out = []
    for path in cognition.store_files("evolution"):
        try:
            if path.stat().st_mtime < since.timestamp():
                continue
        except OSError:
            continue
        main = "-archive" not in path.name
        for u in _versioned(f"file:{path}", [path], lambda path=path: cognition.file_units("evolution", path)):
            kind, title, text, day = _parts(u.text)
            unit_id = cand_marker(u.text)
            if kind != "correction" or not day or day < since.date().isoformat() or not unit_id:
                continue
            if not main and not u.section.startswith("Folded"):
                continue                     # retired, not learned this week
            anchor = (_anchor(workspace, f".context/{u.rel}", unit_id) if main
                      else f".context/EVOLUTION.md#Corrections Captured#cand:{unit_id}")
            out.append(_item(title=title, text=text, kind=kind, store="corrections", doc=path.name,
                             section=u.section, path=f".context/{u.rel}", line=u.line, date=day, anchor=anchor)
                       | {"unit_id": unit_id})
    return out


def _of_entry(e: dict[str, Any], brain: str, at: datetime) -> dict[str, Any]:
    """An entry as the Brain pages parse it (``brain_knowledge``), in the one shape."""
    _kind, title, text, _day = _parts(e["text"])
    return _item(title=title or e["title"], text=text, kind=e["type"], store="brain", brain=brain, doc=e["doc"],
                 section=e["section"], path=e["path"], date=at.isoformat(),
                 anchor=e["anchor"] if e["single"] else None)


def recent(workspace: Path, now: Optional[datetime] = None) -> dict[str, Any]:
    """``{"decisions", "corrections"}`` of the last seven days, newest first, at most
    ``RECENT_MAX`` of each: the decisions written into any Brain, and the corrections
    written into a Brain or into ``EVOLUTION.md``."""
    now = now or datetime.now(timezone.utc)
    since = now - bk.RANGES["week"]
    entries = [dict(e, brain=name) for name in _names() for e in bk._entries(workspace, name)
               if e["type"] in ("decision", "correction")]
    own = _corrections(workspace, since)
    conn = bk._connect()
    try:
        recs = bk._records(conn, entries + own)
        replaced, _adds = bk._relations(conn)
    finally:
        if conn is not None:
            conn.close()
    dated: list[tuple[datetime, dict[str, Any]]] = []
    for e in entries:
        at = bk._when((recs.get(e["unit_id"]) or {}).get("written_at"))
        if at is None or at < since or e["anchor"] in replaced:
            continue
        dated.append((at, _of_entry(e, e["brain"], at)))
    for c in own:
        unit_id = c.pop("unit_id")
        written = (recs.get(unit_id) or {}).get("written_at")
        at = bk._when(written or c["date"])
        if at is None or c["anchor"] in replaced or (written and at < since):
            continue                     # one known by its day only was compared by day
        dated.append((at, c | {"date": written or c["date"]}))
    dated.sort(key=lambda x: x[0], reverse=True)
    pick = lambda kind: [i for _at, i in dated if i["type"] == kind][:RECENT_MAX]  # noqa: E731
    return {"decisions": pick("decision"), "corrections": pick("correction")}


def of_brain(workspace: Path, name: str, now: Optional[datetime] = None) -> dict[str, Any]:
    """``{"decisions", "week_by_doc"}`` of one Brain: its decisions, newest first, whenever they
    were made (at most ``RECENT_MAX``), and how many entries each of its documents got in the
    last seven days."""
    since = (now or datetime.now(timezone.utc)) - bk.RANGES["week"]
    entries = bk._entries(workspace, name)
    conn = bk._connect()
    try:
        recs = bk._records(conn, entries)
        replaced, _adds = bk._relations(conn)
    finally:
        if conn is not None:
            conn.close()
    week: dict[str, int] = {}
    made: list[tuple[datetime, dict[str, Any]]] = []
    for e in entries:
        at = bk._when((recs.get(e["unit_id"]) or {}).get("written_at"))
        if at is None or e["anchor"] in replaced:
            continue
        if at >= since:
            week[e["doc"]] = week.get(e["doc"], 0) + 1
        if e["type"] == "decision":
            made.append((at, _of_entry(e, name, at)))
    made.sort(key=lambda x: x[0], reverse=True)
    return {"decisions": [i for _at, i in made[:RECENT_MAX]], "week_by_doc": week}
