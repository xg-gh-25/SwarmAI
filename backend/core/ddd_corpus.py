"""One prepared retrieval corpus per DDD file, shared by every reader of the per-turn DDD
step (design docs/design/2026-11-30-every-turn-weight.md §2.3 ①).

The DDD step of a chat turn (``session_router._inject_ddd_for_active_project``) used to
read the project's DDD docs twice, split them into sections and entries, score every one
of ~7.2K entries with BM25, split the hit docs into addressing units (computing every
unit id) and read up to 60 knowledge/ files -- on every turn, at a cost that grew with
the DDD (277 ms in cProfile for SwarmAI's 3.9 MB). This module keeps, per file:

- ``DocCorpus`` (a canonical DDD doc): its text and content digest, and, each built on
  first use, its ``## `` sections (``memory_index.parse_memory_sections``), its entries
  (``ddd_entry_lifecycle.split_entries`` per section), its addressing units with their
  ids (``addressing._file_units``), and one inverted index per view;
- ``Blob`` (a knowledge/ or data-contract file, scored whole): its text and its index.

An index (``Postings``) stores per unit its token count and, per term, the units holding
it with the term's count and its first-occurrence rank in the unit. ``bm25`` scores any
concatenation of unit ranges of one or more indexes and returns EXACTLY what
``memory_index._bm25_scores`` returns for the corpus made of those units -- same keys in
the same order, equal floats, because each unit's term contributions are summed in the
order of their first occurrence, the order ``_bm25_scores`` sums them in -- while touching
only the postings of the query's terms. Tokens are ``memory_index._bm25_tokenize``'s, the
function ``_DOC_TOKEN_CACHE`` memoizes.

Freshness. A file is re-read when its stat stamp (``st_mtime_ns, st_size, st_ctime_ns,
st_ino, st_dev``) changed. Size and mtime alone miss a replacement of equal size whose
mtime was put back (``cp -p``, ``rsync -t``, ``os.utime``, a Hive installing a version);
the ctime or the inode of such a replacement differs (the convention of
``core.ingestion.units.parse_units``; ``relations_v2._GENERAL_CACHE`` keys on mtime and
size only). A re-read whose content digest is unchanged keeps the corpus already built. A
file whose last change is within ``RACY_NS`` of the time it was read is confirmed by
content on its next use even with an equal stamp: a file system with coarse timestamps can
keep mtime, ctime and inode across an in-place rewrite (git's "racily clean" entries).

Scope and bounds. Entries live per project directory -- the directory the turn reads,
``brain_versions.view``'s choice on a Hive, so a kept version never serves the live
directory or another version -- in an LRU bounded by ``MAX_BRAINS`` directories and
``MAX_CHARS`` characters of text. A file that is gone, unreadable or no longer listed is
dropped on its group's next read.

Concurrency. Readers run at the same time on the io pool and in ``asyncio.to_thread``.
``_LOCK`` guards the cache's dictionaries and counters only; files are read and views
built outside it. Values are immutable: frozen dataclasses, tuples, read-only mappings of
``bytes``. A view built by two threads at once is built twice and either result kept --
harmless, the views are pure functions of the text (as ``memory_index._bm25_tokenize_doc``).

RETENTION: like ``memory_index._DOC_TOKEN_CACHE`` this is process-global and keeps the DDD
text it read for the daemon's life, bounded by the LRU; ``lookup`` only returns the corpus
of a text object its caller already holds.
"""
from __future__ import annotations

import hashlib
import logging
import math
import os
import sys
import threading
import time
from array import array
from collections import Counter, OrderedDict
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path
from types import MappingProxyType
from typing import Callable, Iterable, Mapping, NamedTuple, Optional, Sequence, Union

logger = logging.getLogger(__name__)

#: The cache keeps at most MAX_BRAINS project directories (projects, Hive versions) and
#: at most MAX_CHARS characters of their files' text, dropping the least recently read
#: directory first (the one being read is always kept). Sized by text because the
#: projects differ by two orders of magnitude: measured, SwarmAI's DDD (3.9M characters
#: of docs, 0.7M of knowledge/) holds ~55 MB with every view built (its text 15.5 MB as a
#: Python string, section bodies 10.7, three indexes 22.5); the other nine projects of
#: that workspace have under 1M characters each. So a fifth project never pushes the big
#: one out, and two SwarmAI-sized Hive versions still fit.
MAX_BRAINS = 16
MAX_CHARS = 12_000_000
#: a file changed this close (ns) to its read is confirmed by content on its next use
RACY_NS = 1_000_000_000

_LOCK = threading.Lock()
#: project dir -> {(group, path): _Slot}; groups: "doc", "knowledge", "data-contract"
_BRAINS: "OrderedDict[str, dict[tuple[str, str], _Slot]]" = OrderedDict()
_READS: "Counter[str]" = Counter()        # path -> content reads (tests, observability)
_BUILDS: "Counter[str]" = Counter()       # path -> views built


# ── the index ───────────────────────────────────────────────────────────────

@dataclass(frozen=True, eq=False)
class Postings:
    """BM25 data of an ordered list of units: ``lens[i]`` is unit i's token count,
    ``cum`` the prefix sums of ``lens``, ``post[term]`` the packed ``array('i')`` bytes of
    ``(unit, count, first-occurrence rank)`` triples, units increasing."""
    lens: tuple[int, ...]
    cum: tuple[int, ...]
    post: Mapping[str, bytes]

    @classmethod
    def of(cls, texts: Iterable[str]) -> "Postings":
        from core.memory_index import _bm25_tokenize
        lens: list[int] = []
        grow: dict[str, array] = {}
        for i, text in enumerate(texts):
            toks = _bm25_tokenize(text)
            lens.append(len(toks))
            # Counter keeps first-occurrence order: the order _bm25_scores sums terms in
            for rank, (term, count) in enumerate(Counter(toks).items()):
                packed = grow.get(term)
                if packed is None:
                    # one string object per term across every index (memory)
                    packed = grow[sys.intern(term)] = array("i")
                packed.append(i)
                packed.append(count)
                packed.append(rank)
        cum = [0]
        for n in lens:
            cum.append(cum[-1] + n)
        return cls(tuple(lens), tuple(cum),
                   MappingProxyType({t: a.tobytes() for t, a in grow.items()}))

    def __len__(self) -> int:
        return len(self.lens)


Piece = tuple[Postings, int, int]


def bm25(query: str, pieces: Sequence[Piece]) -> list[tuple[int, int, float]]:
    """``memory_index._bm25_scores`` over the corpus made of units ``[lo, hi)`` of each
    ``(index, lo, hi)`` piece in order, as ``[(piece number, unit, raw score)]`` in that
    corpus order, scores > 0 only. Reads the postings of the query's terms only."""
    from core.memory_index import BM25_B, BM25_K1, _bm25_query_weights
    n_docs = sum(hi - lo for _p, lo, hi in pieces)
    if n_docs <= 0:
        return []
    q_weight = _bm25_query_weights(query)
    if not q_weight:
        return []
    avgdl = sum(p.cum[hi] - p.cum[lo] for p, lo, hi in pieces) / n_docs
    q_unique = set(q_weight)
    df = dict.fromkeys(q_unique, 0)
    matched: dict[tuple[int, int], list[tuple[int, str, int]]] = {}
    for term in q_unique:
        for pn, (index, lo, hi) in enumerate(pieces):
            packed = index.post.get(term)
            if packed is None:
                continue
            flat = memoryview(packed).cast("i")
            for j in range(0, len(flat), 3):
                unit = flat[j]
                if unit < lo:
                    continue
                if unit >= hi:
                    break
                df[term] += 1
                matched.setdefault((pn, unit), []).append((flat[j + 2], term, flat[j + 1]))
    idf = {t: math.log(1.0 + (n_docs - df[t] + 0.5) / (df[t] + 0.5)) for t in q_unique}
    out: list[tuple[int, int, float]] = []
    for pn, unit in sorted(matched):
        dl = pieces[pn][0].lens[unit]
        score = 0.0
        for _rank, term, f in sorted(matched[(pn, unit)]):
            denom = f + BM25_K1 * (1.0 - BM25_B + BM25_B * (dl / avgdl if avgdl else 1.0))
            score += q_weight[term] * idf[term] * (f * (BM25_K1 + 1.0)) / denom
        if score > 0:
            out.append((pn, unit, score))
    return out


# ── the prepared files ────────────────────────────────────────────────────────

def _built(path: str) -> None:
    with _LOCK:
        _BUILDS[path] += 1


class UnitRow(NamedTuple):
    """One addressing unit (``core.addressing.Unit`` without its paths)."""
    line: int
    section: str
    kind: str
    text: str
    id: str


@dataclass(frozen=True, eq=False)
class DocCorpus:
    """A canonical DDD doc, prepared. ``root`` is the project directory its addressing
    units are relative to. ``digest`` is "" for a corpus built outside the cache."""
    doc: str
    path: str
    root: str
    text: str
    digest: str

    @cached_property
    def sections(self) -> tuple[tuple[str, str], ...]:
        """``parse_memory_sections(text)`` as ``(name, body)`` pairs, in order."""
        from core.memory_index import parse_memory_sections
        _built(self.path)
        return tuple(parse_memory_sections(self.text).items())

    @cached_property
    def section_index(self) -> Postings:
        _built(self.path)
        return Postings.of(body for _name, body in self.sections)

    @cached_property
    def entries(self) -> tuple[tuple[str, str], ...]:
        """``(section, entry text)`` for every ``split_entries`` entry of every section."""
        from core.ddd_entry_lifecycle import split_entries
        _built(self.path)
        return tuple((name, e) for name, body in self.sections for e in split_entries(body))

    @cached_property
    def entry_index(self) -> Postings:
        _built(self.path)
        return Postings.of(text for _sec, text in self.entries)

    @cached_property
    def units(self) -> tuple[UnitRow, ...]:
        """``addressing._file_units`` of the doc: what ``cognition get`` addresses."""
        from core.addressing import _file_units
        _built(self.path)
        # an entry unit's text equals its entry's: keep one string object of the two
        same = {text: text for _sec, text in self.entries}
        return tuple(UnitRow(u.line, u.section, u.kind, same.get(u.text, u.text), u.id)
                     for u in _file_units("doc", self.doc, Path(self.path), Path(self.root),
                                          self.text))

    @cached_property
    def unit_index(self) -> Postings:
        _built(self.path)
        return Postings.of(u.text for u in self.units)

    @cached_property
    def unit_ranges(self) -> Mapping[str, tuple[tuple[int, int], ...]]:
        """section -> the ``[lo, hi)`` runs of ``units`` under it, in order (a name can
        head more than one span)."""
        runs: dict[str, list[tuple[int, int]]] = {}
        units = self.units
        start = 0
        for i in range(1, len(units) + 1):
            if i == len(units) or units[i].section != units[start].section:
                runs.setdefault(units[start].section, []).append((start, i))
                start = i
        return MappingProxyType({k: tuple(v) for k, v in runs.items()})


@dataclass(frozen=True, eq=False)
class Blob:
    """A knowledge/ or data-contract file, scored whole (one unit)."""
    path: str
    text: str
    digest: str

    @cached_property
    def index(self) -> Postings:
        _built(self.path)
        return Postings.of((self.text,))


Corpus = Union[DocCorpus, Blob]


@dataclass(frozen=True)
class _Slot:
    stamp: tuple
    trusted: bool          # read long enough after its last change to trust the stamp
    corpus: Corpus


# ── the cache ────────────────────────────────────────────────────────────────

def _stamp(st: os.stat_result) -> tuple:
    return (st.st_mtime_ns, st.st_size, st.st_ctime_ns, st.st_ino, st.st_dev)


def _entries(dirkey: str) -> dict:
    """The cache of *dirkey*, most recently used now. Call under ``_LOCK``."""
    entries = _BRAINS.get(dirkey)
    if entries is None:
        entries = _BRAINS[dirkey] = {}
        _BRAINS.move_to_end(dirkey)
        _evict()
    else:
        _BRAINS.move_to_end(dirkey)
    return entries


def _evict() -> None:
    """Drop least recently used directories past MAX_BRAINS / MAX_CHARS, never the most
    recent one. Call under ``_LOCK``; runs when a directory or a file's text is added,
    not on a cache hit."""
    def chars() -> int:
        return sum(len(slot.corpus.text) for e in _BRAINS.values() for slot in e.values())
    while len(_BRAINS) > 1 and (len(_BRAINS) > MAX_BRAINS or chars() > MAX_CHARS):
        _BRAINS.popitem(last=False)


def _drop(dirkey: str, key: tuple[str, str]) -> None:
    with _LOCK:
        entries = _BRAINS.get(dirkey)
        if entries is not None:
            entries.pop(key, None)


def _get(dirkey: str, group: str, path: Path, st: os.stat_result, before_stat: int,
         make: Callable[[str, str], Corpus]) -> Corpus:
    """The corpus of *path* (stat *st*, taken after ``time.time_ns()`` was
    *before_stat*): the cached one when its stamp is unchanged and trusted, else read the
    file -- raising what reading raises -- and keep the cached corpus when the content
    digest is unchanged, or ``make(text, digest)``."""
    key = (group, str(path))
    stamp = _stamp(st)
    with _LOCK:
        slot = _entries(dirkey).get(key)
    if slot is not None and slot.trusted and slot.stamp == stamp:
        return slot.corpus
    text = path.read_text(encoding="utf-8")
    digest = hashlib.blake2b(text.encode("utf-8"), digest_size=16).hexdigest()
    corpus = slot.corpus if slot is not None and slot.corpus.digest == digest \
        else make(text, digest)
    # a change after the stat gets a timestamp >= before_stat - granularity, which
    # differs from this stamp when this stamp is older than that by RACY_NS
    trusted = max(st.st_mtime_ns, st.st_ctime_ns) < before_stat - RACY_NS
    with _LOCK:
        _READS[str(path)] += 1
        _entries(dirkey)[key] = _Slot(stamp, trusted, corpus)
        _evict()
    return corpus


def load_doc(base: Path, doc: str, path: Path) -> Optional[DocCorpus]:
    """The prepared canonical doc *doc* at *path* of project directory *base*; None when
    the file does not exist. Raises ``OSError`` / ``UnicodeDecodeError`` when it cannot
    be read. Either way a file that does not answer is dropped from the cache."""
    dirkey, key = str(base), ("doc", str(path))
    try:
        before = time.time_ns()
        st = os.stat(path)
    except (FileNotFoundError, NotADirectoryError):
        _drop(dirkey, key)
        return None
    try:
        return _get(dirkey, "doc", path, st, before,
                    lambda text, digest: DocCorpus(doc, str(path), str(base), text, digest))
    except (OSError, UnicodeDecodeError):
        _drop(dirkey, key)
        raise


def load_blobs(base: Path, top: Path, group: str, max_files: int,
               max_bytes: int) -> tuple[tuple[str, Blob], ...]:
    """``(path relative to base, Blob)`` for the ``*.md`` files under *top* that the DDD
    step's whole-file legs read, chosen exactly as they always were: the first
    *max_files* of the sorted ``rglob``, a file larger than *max_bytes* skipped, a file
    that cannot be stat'ed or read (``OSError``) skipped; a ``UnicodeDecodeError``
    propagates. The directory is listed on every call; a cached file not chosen this time
    is dropped."""
    dirkey = str(base)
    out: list[tuple[str, Blob]] = []
    keep: set[str] = set()
    for p in sorted(top.rglob("*.md"))[:max_files]:
        try:
            before = time.time_ns()
            st = p.stat()
            if st.st_size > max_bytes:
                continue
            blob = _get(dirkey, group, p, st, before,
                        lambda text, digest, _p=p: Blob(str(_p), text, digest))
        except OSError:
            continue
        keep.add(str(p))
        out.append((str(p.relative_to(base)), blob))
    with _LOCK:
        entries = _BRAINS.get(dirkey) or {}
        for key in [k for k in entries if k[0] == group and k[1] not in keep]:
            del entries[key]
    return tuple(out)


def read_text(base: Path, path: Path) -> str:
    """The text of *path* under project directory *base*: from the cache when it holds
    the file at its current stamp, else read from disk (not cached)."""
    try:
        st = os.stat(path)
    except OSError:
        st = None
    if st is not None:
        stamp = _stamp(st)
        with _LOCK:
            entries = _BRAINS.get(str(base)) or {}
            for (_group, p), slot in entries.items():
                if p == str(path) and slot.trusted and slot.stamp == stamp:
                    return slot.corpus.text
    return path.read_text(encoding="utf-8")


def lookup(text: str) -> Optional[DocCorpus]:
    """The cached doc corpus whose text is this very object (identity, so never one of
    other content); None when the text did not come from the cache."""
    with _LOCK:
        for entries in _BRAINS.values():
            for (group, _p), slot in entries.items():
                if group == "doc" and slot.corpus.text is text:
                    return slot.corpus
    return None


def doc_corpus(doc: str, text: str, path: Path, base: Path) -> DocCorpus:
    """The corpus of *text*: the cached one it came from, else one built for this call
    only (a text a caller made itself), so every reader has one scoring path."""
    found = lookup(text)
    return found if found is not None else DocCorpus(doc, str(path), str(base), text, "")


def stats() -> dict:
    """Copies of the counters and the cache's shape (tests, observability)."""
    with _LOCK:
        return {"reads": dict(_READS), "builds": dict(_BUILDS), "dirs": list(_BRAINS),
                "entries": {d: [p for _g, p in e] for d, e in _BRAINS.items()}}


def reset() -> None:
    """Empty the cache and its counters (test hook; safe at runtime)."""
    with _LOCK:
        _BRAINS.clear()
        _READS.clear()
        _BUILDS.clear()
