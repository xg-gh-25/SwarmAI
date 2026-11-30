"""One prepared retrieval corpus per DDD file, shared by every reader of the per-turn DDD
step (design docs/design/2026-11-30-every-turn-weight.md §2.3 ①).

The DDD step of a chat turn (``session_router._inject_ddd_for_active_project``) used to
read the project's DDD docs twice, split them into sections and entries, score every one
of ~7.2K entries with BM25, split the hit docs into addressing units (computing every
unit id) and read up to 60 knowledge/ files -- on every turn, at a cost that grew with
the DDD (277 ms in cProfile for SwarmAI's 3.9 MB). This module keeps, per file:

- ``DocCorpus`` (a canonical DDD doc): its text and the digest of its bytes, and, each built on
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

Who builds it. The writer side, not the reader: CDF writes the DDD docs at session end,
so the next session's DDD step used to find every changed file stale and rebuild it on
the chat path (2716 ms on 2026-11-30). Every governed write goes through
``core.ingestion.materializer``'s ``write_bytes``, which calls ``written`` after its
replace: a project's canonical DDD doc is marked dirty, and the refresher thread
(``ddd-corpus-refresh``) brings its corpus up to date once the CDF burst writing it is
over (``QUIET_S``) -- derived from the cached one when only units were added
(``DocCorpus.derive``: each index re-uses the unchanged units' data), rebuilt otherwise
(overrides, withdrawals, edits) -- with every view built, then swapped in under
``_LOCK``. Only a change no writer marked (a hand edit by a person or an agent), or a
read that comes before the refresher, is still built by the reader -- derived from
the cached corpus like the refresher's, so a read inside a burst tokenizes only the
added units;
``stats()["reader_builds"]`` counts those and each "changed" one is logged. At daemon
start ``recall_multi.start_ddd_prebuild`` prepares every project's corpus in its own
thread.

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
The refresher swaps a corpus in only once every view is built, so a reader sees the old
complete corpus or the new complete one, never a half-built one.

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
from collections.abc import Sequence as _SequenceABC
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
#: path -> {"incremental" | "rebuild" | "unchanged": writer-side updates}
_UPDATES: "dict[str, Counter[str]]" = {}
#: path -> {"changed" | "before_refresh" | "refresh_failed" | "cold": doc corpora a
#: reader built itself}
_READER_BUILDS: "dict[str, Counter[str]]" = {}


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

    def reuse(self, old_texts: Sequence[str], new_texts: Sequence[str]) -> "Postings":
        """``Postings.of(new_texts)`` for this index of *old_texts*, tokenizing only the
        new texts no old unit had: a unit's data depends on its text alone, so a matched
        unit's lengths and postings are moved to its new position (the writer's update
        after CDF appended units). Exactly equal to the fresh build, whatever changed."""
        match = _match(old_texts, new_texts)
        to_new = array("i", [-1]) * len(old_texts)
        fresh: list[int] = []
        for j, k in enumerate(match):
            if k >= 0:
                to_new[k] = j
            else:
                fresh.append(j)
        mid = Postings.of([new_texts[j] for j in fresh])
        lens = [self.lens[k] if k >= 0 else 0 for k in match]
        for u, j in enumerate(fresh):
            lens[j] = mid.lens[u]
        cum = [0]
        for n in lens:
            cum.append(cum[-1] + n)
        post: dict[str, bytes] = {}
        for term, packed in self.post.items():
            arr = array("i")
            arr.frombytes(packed)
            mapped = array("i", [to_new[u] for u in arr[0::3]])
            if mapped and min(mapped) < 0:            # some of its units are gone
                kept = array("i")
                for x, j in enumerate(mapped):
                    if j >= 0:
                        kept.extend((j, arr[3 * x + 1], arr[3 * x + 2]))
                arr = kept
            else:
                arr[0::3] = mapped
            added = mid.post.get(term)
            if added is not None:
                arr = _merged(arr, _moved(added, fresh))
            if arr:
                post[term] = arr.tobytes()
        for term, added in mid.post.items():
            if term not in self.post:
                post[term] = _moved(added, fresh).tobytes()
        return Postings(tuple(lens), tuple(cum), MappingProxyType(post))


def _match(old: Sequence[str], new: Sequence[str]) -> list[int]:
    """For each unit of *new*, the unit of *old* with the same text it takes the place
    of, or -1: the earliest such unit after the previous match (in order, each old unit
    at most once)."""
    from bisect import bisect_left
    where: dict[str, list[int]] = {}
    for k, text in enumerate(old):
        where.setdefault(text, []).append(k)
    out: list[int] = []
    floor = 0
    for text in new:
        ks = where.get(text)
        k = -1
        if ks:
            i = bisect_left(ks, floor)
            if i < len(ks):
                k = ks[i]
                floor = k + 1
        out.append(k)
    return out


def _moved(packed: bytes, units: Sequence[int]) -> array:
    """The triples of *packed* with unit u renumbered ``units[u]``."""
    arr = array("i")
    arr.frombytes(packed)
    arr[0::3] = array("i", [units[u] for u in arr[0::3]])
    return arr


def _merged(a: array, b: array) -> array:
    """Two triple arrays of disjoint units, each in unit order, as one in unit order."""
    if not a or not b:
        return a or b
    if a[-3] < b[0]:
        return a + b
    rows = sorted(list(zip(a[0::3], a[1::3], a[2::3])) + list(zip(b[0::3], b[1::3], b[2::3])))
    out = array("i")
    for row in rows:
        out.extend(row)
    return out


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

    @cached_property
    def lines(self) -> "Lines":
        """``text.splitlines()`` as offsets into ``text`` (``recall_multi._locator``)."""
        _built(self.path)
        return Lines(self.text)

    @cached_property
    def spans(self) -> Mapping[str, tuple[tuple[int, int], ...]]:
        """section name -> its ``(first body line, end)`` spans in file order, from
        ``memory_index.section_spans`` (``recall_multi._locator``)."""
        from core.memory_index import section_spans
        _built(self.path)
        out: dict[str, list[tuple[int, int]]] = {}
        for name, first, end in section_spans(self.text):
            out.setdefault(name, []).append((first, end))
        return MappingProxyType({k: tuple(v) for k, v in out.items()})

    def prepare(self) -> "DocCorpus":
        """Build every view now (the writer and the startup prebuild), so no reader
        builds one; returns self."""
        for name in VIEWS:
            getattr(self, name)
        return self

    @classmethod
    def derive(cls, old: Optional["DocCorpus"], doc: str, path: str, root: str, text: str,
               digest: str) -> tuple["DocCorpus", str]:
        """The prepared corpus of *text* (every view built) and how it was made:
        ``"incremental"`` when every addressing unit of *old* is still in *text*, in
        order (CDF only appended units): each index *old* had built re-uses its units'
        data (``Postings.reuse``) and only the added or grown units are tokenized;
        ``"rebuild"`` when units were removed or changed (an override, a withdrawal, an
        edit): built fresh. Either way equal to a fresh build of *text*."""
        new = cls(doc, path, root, text, digest)
        mode = "rebuild"
        if old is not None:
            before = [u.text for u in old.units]
            if sum(1 for k in _match(before, [u.text for u in new.units]) if k >= 0) \
                    == len(before):
                mode = "incremental"
                built = old.__dict__
                for name, texts_of in _INDEXED:
                    index = built.get(name)
                    if index is not None:
                        _built(new.path)
                        # a cached_property is read from the instance dict first
                        new.__dict__[name] = index.reuse(texts_of(old), texts_of(new))
        return new.prepare(), mode


#: every view of a DocCorpus (DocCorpus.prepare builds them all)
VIEWS = ("sections", "section_index", "entries", "entry_index", "units", "unit_index",
         "unit_ranges", "lines", "spans")
#: each index of a DocCorpus and the unit texts it indexes
_INDEXED: tuple[tuple[str, Callable[[DocCorpus], list[str]]], ...] = (
    ("section_index", lambda c: [body for _name, body in c.sections]),
    ("entry_index", lambda c: [text for _sec, text in c.entries]),
    ("unit_index", lambda c: [u.text for u in c.units]),
)


class Lines(_SequenceABC):
    """``text.splitlines()`` without a second copy of the text: line i is a slice of
    ``text`` (start offsets and lengths, 16 bytes a line). Read-only."""
    __slots__ = ("_text", "_start", "_len")

    def __init__(self, text: str) -> None:
        start, length = array("q"), array("q")
        pos = 0
        for piece, line in zip(text.splitlines(True), text.splitlines()):
            start.append(pos)
            length.append(len(line))
            pos += len(piece)
        object.__setattr__(self, "_text", text)
        object.__setattr__(self, "_start", start)
        object.__setattr__(self, "_len", length)

    def __setattr__(self, name, value):
        raise AttributeError("Lines is read-only")

    def __len__(self) -> int:
        return len(self._start)

    def __getitem__(self, i):
        if isinstance(i, slice):
            return [self[k] for k in range(*i.indices(len(self)))]
        n = len(self._start)
        if i < 0:
            i += n
        if not 0 <= i < n:
            raise IndexError("line index out of range")
        s = self._start[i]
        return self._text[s:s + self._len[i]]

    def find_run(self, want: Sequence[str], ranges: Iterable[tuple[int, int]]) -> int:
        """The 1-based number of the first line i -- ranges in order, i in ``[a, b - n +
        1)`` of each ``(a, b)`` -- whose n lines, stripped, are *want* (stripped lines,
        the first non-empty), else 0: the scan ``recall_multi._locator`` makes over a
        list of lines, but finding the candidates for the first line with ``str.find``
        (a line equal to it once stripped contains it) instead of stripping every line."""
        from bisect import bisect_right
        n, first = len(want), want[0]
        text, start, length = self._text, self._start, self._len
        for a, b in ranges:
            last = max(a, b - n + 1)              # candidates are lines a .. last - 1
            if last <= a:
                continue
            lo, hi = start[a], start[last - 1] + length[last - 1]
            p = text.find(first, lo, hi)
            while p != -1:
                i = bisect_right(start, p) - 1
                if a <= i < last and all(self[i + k].strip() == want[k] for k in range(n)):
                    return i + 1
                p = text.find(first, p + 1, hi)
        return 0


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


_PREBUILD = threading.local()


class prebuilding:
    """``with prebuilding():`` -- the builds of this thread are the startup prebuild's,
    counted as "prebuild" in ``reader_builds``, not as a reader's."""

    def __enter__(self):
        _PREBUILD.on = True

    def __exit__(self, *exc):
        _PREBUILD.on = False


def cache_size() -> tuple[int, int]:
    """(directories, characters of text) the cache holds now (the startup prebuild stops
    before it would only evict what it built)."""
    with _LOCK:
        return len(_BRAINS), sum(len(slot.corpus.text) for e in _BRAINS.values()
                                 for slot in e.values())


def _drop(dirkey: str, key: tuple[str, str]) -> None:
    with _LOCK:
        entries = _BRAINS.get(dirkey)
        if entries is not None:
            entries.pop(key, None)


def _get(dirkey: str, group: str, path: Path, st: os.stat_result, before_stat: int,
         make: Callable[[str, str, Optional[Corpus]], Corpus]) -> Corpus:
    """The corpus of *path* (stat *st*, taken after ``time.time_ns()`` was
    *before_stat*): the cached one when its stamp is unchanged and trusted, else read the
    file -- raising what reading raises -- and keep the cached corpus when the content
    digest is unchanged or the refresher swapped in a corpus of these bytes meanwhile,
    else ``make(text, digest, cached corpus or None)`` (the reader builds it, counted in
    ``reader_builds``; a doc is derived from the cached corpus, as the refresher does)."""
    key = (group, str(path))
    stamp = _stamp(st)
    with _LOCK:
        slot = _entries(dirkey).get(key)
    if slot is not None and slot.trusted and slot.stamp == stamp:
        return slot.corpus
    data = path.read_bytes()
    digest = _digest(data)          # of the bytes: an unchanged file is never decoded
    if slot is not None and slot.corpus.digest == digest:
        corpus = slot.corpus
    else:
        with _LOCK:
            # the refresher may have installed it since the slot was looked at above
            now = (_BRAINS.get(dirkey) or {}).get(key)
        if now is not None and now.corpus.digest == digest:
            corpus = now.corpus
        else:
            # not prepared by the writer side (a hand edit, a read that came before the
            # refresher, the first read): the reader builds it, on its own thread, as it
            # always did, from the cached corpus when there is one: during a CDF burst
            # only units were added, so only those are tokenized (measured on the live
            # 2 MB TECH.md: 242 ms against 719 ms for a fresh build)
            corpus = make(_decode(data), digest, slot.corpus if slot is not None else None)
            if group == "doc":
                why = ("prebuild" if getattr(_PREBUILD, "on", False)
                       else "cold" if slot is None else _writer_state((dirkey, key)))
                with _LOCK:
                    _READER_BUILDS.setdefault(str(path), Counter())[why] += 1
                if why == "changed":
                    logger.info("ddd_corpus: %s changed outside the governed writer; "
                                "rebuilt by the reader", path)
    # a change after the stat gets a timestamp >= before_stat - granularity, which
    # differs from this stamp when this stamp is older than that by RACY_NS
    trusted = max(st.st_mtime_ns, st.st_ctime_ns) < before_stat - RACY_NS
    with _LOCK:
        _READS[str(path)] += 1
        _entries(dirkey)[key] = _Slot(stamp, trusted, corpus)
        _evict()
    return corpus


def _digest(data: bytes) -> str:
    """The content digest of a file's bytes (the writer's and the reader's)."""
    return hashlib.blake2b(data, digest_size=16).hexdigest()


def _decode(data: bytes) -> str:
    """Exactly ``Path.read_text(encoding="utf-8")`` of a file holding *data* (universal
    newlines); raises ``UnicodeDecodeError`` as it does."""
    import io
    return io.TextIOWrapper(io.BytesIO(data), encoding="utf-8").read()


def _reader_doc(old: Optional[Corpus], doc: str, path: Path, base: Path, text: str,
                digest: str) -> DocCorpus:
    """The corpus a reader builds for *text*: derived from the cached *old* one when it
    is a doc corpus (equal to a fresh build, ``DocCorpus.derive``), else a fresh one."""
    if isinstance(old, DocCorpus):
        return DocCorpus.derive(old, doc, str(path), str(base), text, digest)[0]
    return DocCorpus(doc, str(path), str(base), text, digest)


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
                    lambda text, digest, old: _reader_doc(old, doc, path, base, text, digest))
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
                        lambda text, digest, _old, _p=p: Blob(str(_p), text, digest))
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


# ── the writer side ─────────────────────────────────────────────────────────
#
# CDF writes in bursts (measured on the live journal, 2026-11-27..30: median 0.44 s
# between two writes of SwarmAI's DDD docs, 84% of TECH.md's writes within 2 s of the
# previous one; 17 writes in 15 s at 17:06). So a write only marks its file dirty
# (``written``, called by ``materializer.write_bytes`` after the replace) and one
# refresher thread brings the file's corpus up to date once the file has been quiet for
# QUIET_S -- or MAX_DELAY_S after its first unrefreshed write while a burst goes on: one
# update per burst, never on the writer's md_lock or the chat path.

#: a dirty file is refreshed once no write touched it for this long (s); the refresh
#: reads the file then, so it is also past RACY_NS and the slot is trusted at once
QUIET_S = 2.0
#: ... or this long after its first unrefreshed write, whatever the burst does (s)
MAX_DELAY_S = 20.0

_DIRTY_CV = threading.Condition()     # guards the four below; never taken under _LOCK
#: (project dir, (group, path)) -> [doc, path, first mark, last mark] (monotonic s)
_DIRTY: "dict[tuple[str, tuple[str, str]], list]" = {}
_REFRESHING: set = set()               # keys being refreshed now
_FAILED: set = set()                   # keys whose last refresh raised (until read)
_REFRESHER: list = []                  # the refresher thread, once started


def _doc_target(target: Path) -> Optional[tuple[Path, str, Path]]:
    """``(project dir, doc, path as readers name it)`` when *target* (resolved) is a
    canonical DDD doc of a project -- the file ``recall_multi._load_ddd_docs_text`` reads
    for it -- else None."""
    from core.project_registry import DDD_CANONICAL_DOCS
    if target.name not in DDD_CANONICAL_DOCS:
        return None                                       # most governed writes
    from core.ddd_paths import ddd_path
    from core.project_registry import get_projects_dir
    projects = get_projects_dir()
    try:
        rel = target.relative_to(projects.resolve(strict=False))
    except ValueError:
        return None
    if len(rel.parts) < 2 or rel.parts[0].startswith("."):
        return None
    base = projects / rel.parts[0]
    path = ddd_path(base, target.name)
    if path.resolve(strict=False) != target:
        return None                                       # a doc of that name elsewhere
    return base, target.name, path


def written(target: Path) -> None:
    """*target* (resolved) was just replaced by a governed write: when it is a project's
    canonical DDD doc, have the refresher bring its corpus up to date. Cheap (a path
    check and a dict entry), never raises, safe on any thread."""
    try:
        found = _doc_target(Path(target))
        if found is None:
            return
        base, doc, path = found
        key = (str(base), ("doc", str(path)))
        now = time.monotonic()
        with _DIRTY_CV:
            mark = _DIRTY.get(key)
            if mark is None:
                _DIRTY[key] = [doc, path, now, now]
            else:
                mark[3] = now
            if not _REFRESHER or not _REFRESHER[0].is_alive():
                _REFRESHER[:] = [threading.Thread(target=_refresher, name="ddd-corpus-refresh",
                                                  daemon=True)]
                _REFRESHER[0].start()
            _DIRTY_CV.notify_all()
    except Exception:  # noqa: BLE001 -- the write must never fail for the cache
        logger.warning("ddd_corpus: marking %s for refresh failed; the reader builds it",
                       target, exc_info=True)


def _refresher() -> None:
    """Refresh each dirty doc once it is due (QUIET_S quiet, or MAX_DELAY_S dirty)."""
    while True:
        with _DIRTY_CV:
            while True:
                now = time.monotonic()
                due = [k for k, (_d, _p, first, last) in _DIRTY.items()
                       if now - last >= QUIET_S or now - first >= MAX_DELAY_S]
                if due:
                    break
                wait = min((min(QUIET_S - (now - last), MAX_DELAY_S - (now - first))
                            for _d, _p, first, last in _DIRTY.values()), default=None)
                _DIRTY_CV.wait(timeout=None if wait is None else max(wait, 0.01))
            jobs = [(k, _DIRTY.pop(k)) for k in due]
            _REFRESHING.update(k for k, _m in jobs)
        for key, (doc, path, _first, _last) in jobs:
            failed = False
            try:
                _refresh(key[0], doc, path)
            except Exception:  # noqa: BLE001 -- the next reader builds it
                failed = True
                logger.warning("ddd_corpus: refreshing %s failed; the reader builds it",
                               path, exc_info=True)
            finally:
                with _DIRTY_CV:
                    _REFRESHING.discard(key)
                    if failed:
                        _FAILED.add(key)
                    else:
                        _FAILED.discard(key)
                    _DIRTY_CV.notify_all()


def _refresh(dirkey: str, doc: str, path: Path) -> str:
    """Bring the cached corpus of *path* up to date with the file, every view built, on
    the calling (refresher) thread; returns how: "incremental" (only units added: each
    index re-uses the cached units' data), "rebuild" (units removed or changed:
    overrides, withdrawals, edits), "unchanged", or "gone" (no such file). The slot is
    replaced under _LOCK only if no reader replaced it meanwhile, and a directory not in
    the cache comes in as the least recently used one: a write is not a read."""
    key = ("doc", str(path))
    with _LOCK:
        slot = (_BRAINS.get(dirkey) or {}).get(key)
    try:
        before = time.time_ns()
        st = os.stat(path)
        data = path.read_bytes()
    except FileNotFoundError:
        _drop(dirkey, key)
        return "gone"
    digest = _digest(data)
    old = slot.corpus if slot is not None and isinstance(slot.corpus, DocCorpus) else None
    if old is not None and old.digest == digest:
        corpus, mode = old.prepare(), "unchanged"
    else:
        corpus, mode = DocCorpus.derive(old, doc, str(path), dirkey, _decode(data), digest)
    trusted = max(st.st_mtime_ns, st.st_ctime_ns) < before - RACY_NS
    with _LOCK:
        entries = _BRAINS.get(dirkey)
        if entries is None:
            entries = _BRAINS[dirkey] = {}
            _BRAINS.move_to_end(dirkey, last=False)
        now = entries.get(key)
        if now is slot or now is None:
            entries[key] = _Slot(_stamp(st), trusted, corpus)
        elif now.corpus.digest == digest:
            corpus = now.corpus           # a reader built this content meanwhile: keep it
        _UPDATES.setdefault(str(path), Counter())[mode] += 1
        _evict()
    corpus.prepare()                      # (a reader's corpus: build its views here)
    return mode


def _writer_state(key: tuple[str, tuple[str, str]]) -> str:
    """Why a reader found *key* not prepared: "before_refresh" while a writer-side
    refresh of it is due or running, "refresh_failed" once (the last one raised), else
    "changed" (no governed write marked it: a hand edit)."""
    with _DIRTY_CV:
        if key in _DIRTY or key in _REFRESHING:
            return "before_refresh"
        if key in _FAILED:
            _FAILED.discard(key)
            return "refresh_failed"
    return "changed"


def wait_refreshed(timeout: float = 30.0) -> bool:
    """Wait until no writer-side refresh is due or running (tests, measurements, the
    startup prebuild); False on timeout."""
    end = time.monotonic() + timeout
    with _DIRTY_CV:
        while _DIRTY or _REFRESHING:
            left = end - time.monotonic()
            if left <= 0:
                return False
            _DIRTY_CV.notify_all()
            _DIRTY_CV.wait(timeout=min(left, 0.05))
    return True


def stats() -> dict:
    """Copies of the counters and the cache's shape (tests, observability):
    ``writer_updates`` path -> {"incremental" | "rebuild" | "unchanged": n},
    ``reader_builds`` path -> {"changed" | "before_refresh" | "refresh_failed" | "cold" |
    "prebuild": n} (docs a reader built itself: changed outside the governed writer, read
    before the refresher got to a governed write, after a refresh that raised, never read
    since the start; or built by the startup prebuild)."""
    with _LOCK:
        out = {"reads": dict(_READS), "builds": dict(_BUILDS), "dirs": list(_BRAINS),
               "entries": {d: [p for _g, p in e] for d, e in _BRAINS.items()},
               "writer_updates": {p: dict(c) for p, c in _UPDATES.items()},
               "reader_builds": {p: dict(c) for p, c in _READER_BUILDS.items()}}
    with _DIRTY_CV:
        out["dirty"] = [k[1][1] for k in _DIRTY]
    return out


def reset() -> None:
    """Empty the cache and its counters (test hook; safe at runtime). A refresh already
    running finishes; the files waiting for one are forgotten."""
    with _DIRTY_CV:
        _DIRTY.clear()
        _FAILED.clear()
    with _LOCK:
        _BRAINS.clear()
        _READS.clear()
        _BUILDS.clear()
        _UPDATES.clear()
        _READER_BUILDS.clear()
