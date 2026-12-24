"""The prepared DDD retrieval corpus (core.ddd_corpus) shared by the per-turn DDD step.

Design docs/design/2026-11-30-every-turn-weight.md §2.3 ① and §2.4 I8-I10: one prepared
corpus per DDD file (text, sections, entries, addressing units with ids, an inverted index
per view), validated by its stat stamp and confirmed by content hash, kept per project
directory in a small LRU. Rankings must stay exactly what the uncached code returned:
``_reference_recall_ddd`` and ``_reference_best_entry`` below are the implementation this
change replaced, copied verbatim (only the module prefixes added), and every ranking test
compares against them on the same files and queries.

Fixtures build the workspace under tmp_path; no one's real DDD is read.
"""
from __future__ import annotations

import os
import random
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from hypothesis import given, settings, strategies as st

from core import ddd_corpus, memory_index, recall_multi
from core import session_router as sr

P = "Corp"
VOCAB = ("pipeline worktree landing review expert handout recall cache index session "
         "router resume timeout spawn hive brain version dispatch distillation entry "
         "section budget ranking token prompt daemon").split()
CJK = ("缓存", "检索", "倒排索引", "发送前", "变慢", "会话", "流水线", "审查")


def _entry(rng: random.Random, i: int) -> str:
    words = rng.sample(VOCAB, rng.randint(2, 9)) + rng.sample(CJK, rng.randint(0, 2))
    kind = rng.choice(("[decision] ", "[pitfall] ", "[guideline] ", ""))
    return f"- {kind}**Entry {i} {words[0]}** " + " ".join(words) + f" n{i}"


def _doc(rng: random.Random, title: str, sections: list[str], n: int, start: int) -> str:
    out = [f"# {title}", ""]
    k = start
    for name in sections:
        out += [f"## {name}", ""]
        for _ in range(n):
            out.append(_entry(rng, k))
            k += 1
            if rng.random() < 0.15:          # a prose block between entries
                out += ["", "Some prose about " + " ".join(rng.sample(VOCAB, 4)) + ".", ""]
        out.append("")
    return "\n".join(out)


def _make_brain(ws: Path, project: str = P, seed: int = 7) -> Path:
    from core.ddd_paths import data_contract_dir, ddd_path
    rng = random.Random(seed)
    base = ws / "Projects" / project
    (base / "2-understanding").mkdir(parents=True, exist_ok=True)
    docs = {
        "PRODUCT.md": _doc(rng, "PRODUCT", ["Vision", "Success Criteria", "Non-Goals"], 6, 0),
        # "What Worked" twice: parse_memory_sections joins the two bodies; the addressing
        # units of that name come from two separate spans
        "TECH.md": _doc(rng, "TECH", ["Architecture", "What Worked", "Conventions",
                                      "What Worked — Major Deliveries"], 40, 100),
        "IMPROVEMENT.md": _doc(rng, "IMPROVEMENT", ["What Worked", "What Failed",
                                                    "What to Watch For"], 50, 400),
        "PROJECT.md": _doc(rng, "PROJECT", ["Current Focus", "Recent Decisions"], 30, 700),
    }
    for doc, text in docs.items():
        ddd_path(base, doc).write_text(text, encoding="utf-8")
    kdir = ddd_path(base, "knowledge")
    (kdir / "designs").mkdir(parents=True, exist_ok=True)
    for i in range(5):
        (kdir / "designs" / f"d{i}.md").write_text(
            "# design\n\n" + " ".join(rng.choices(VOCAB + list(CJK), k=200)), encoding="utf-8")
    (kdir / "big.md").write_text("pipeline " * 9000, encoding="utf-8")   # > 64K: skipped
    dc = data_contract_dir(base)
    dc.mkdir(parents=True, exist_ok=True)
    (dc / "contract.md").write_text("# contract\n\nsession router dispatch brain table",
                                    encoding="utf-8")
    return base


QUERIES = ("pipeline worktree landing", "recall cache index 缓存", "session router resume",
           "hive brain version dispatch", "倒排索引 发送前 变慢", "budget ranking token",
           "entry n412", "nothingmatcheshere", "review expert handout prompt daemon")


@pytest.fixture
def ws(tmp_path, monkeypatch):
    root = tmp_path / "ws"
    (root / "Projects").mkdir(parents=True)
    monkeypatch.setenv("SWARM_WORKSPACE", str(root))
    ddd_corpus.reset()
    yield root
    ddd_corpus.reset()


# ── the implementation this change replaced (verbatim) ───────────────────────

def _reference_load(project):
    from core.project_registry import get_projects_dir, get_swarmws, DDD_CANONICAL_DOCS
    from core import brain_versions
    from core.ddd_paths import ddd_path
    if not project:
        return None, {}
    base = get_projects_dir() / project
    if not base.exists():
        return None, {}
    base = brain_versions.view(get_swarmws(), project, base)
    docs_text = {}
    for doc in DDD_CANONICAL_DOCS:
        p = ddd_path(base, doc)
        if not p.exists():
            continue
        try:
            docs_text[doc] = p.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
    return base, docs_text


def _reference_recall_ddd(query, project, max_sections):
    hits = []
    base, _docs_text = _reference_load(project)
    if base is None:
        return hits, "none"
    from core.ddd_paths import ddd_path
    scored = []
    _sections_by_doc = {doc: memory_index.parse_memory_sections(text)
                        for doc, text in _docs_text.items()}
    scored.extend(recall_multi._ddd_section_scores_multi(query, _docs_text,
                                                         sections_by_doc=_sections_by_doc))
    entry_hits = recall_multi._ddd_entry_hits(query, _docs_text, max_sections,
                                              sections_by_doc=_sections_by_doc)
    kdir = ddd_path(base, "knowledge")
    if kdir.is_dir():
        kdocs = {}
        for kp in sorted(kdir.rglob("*.md"))[:60]:
            try:
                if kp.stat().st_size > 64 * 1024:
                    continue
                kdocs[str(kp.relative_to(base))] = kp.read_text(encoding="utf-8")
            except OSError:
                continue
        if kdocs:
            raw = memory_index._bm25_scores(query, kdocs)
            for rel, score in memory_index._normalize_bm25_scores(raw).items():
                scored.append((rel, "(whole file)", score * 0.7))
    from core.ddd_paths import data_contract_dir
    dc_dir = data_contract_dir(base)
    if dc_dir.is_dir():
        dcdocs = {}
        for dp in sorted(dc_dir.rglob("*.md"))[:20]:
            try:
                if dp.stat().st_size > 32 * 1024:
                    continue
                dcdocs[str(dp.relative_to(base))] = dp.read_text(encoding="utf-8")
            except OSError:
                continue
        if dcdocs:
            raw_dc = memory_index._bm25_scores(query, dcdocs)
            for rel, score in memory_index._normalize_bm25_scores(raw_dc).items():
                scored.append((rel, "(moat contract)", score * 0.5))
    if not scored and not entry_hits:
        return hits, "none"
    scored.sort(key=lambda t: t[2], reverse=True)
    top = scored[:max_sections]
    hits = [{"doc": d, "section": s, "score": round(sc, 4)} for d, s, sc in top]
    entry_best = max(entry_hits, key=lambda h: h["score"], default=None)
    if max_sections >= 1 and entry_best is not None and entry_best["score"] > 0:
        already = any(h.get("content") == entry_best["content"] for h in hits)
        if not already:
            entry_hit = {"doc": entry_best["doc"], "section": entry_best["section"],
                         "score": round(entry_best["score"], 4),
                         "content": entry_best["content"]}
            hits = [h for h in hits
                    if not (not h.get("content")
                            and h.get("doc") == entry_hit["doc"]
                            and h.get("section") == entry_hit["section"])]
            hits = (hits[:max_sections - 1] + [entry_hit]) if hits else [entry_hit]
            hits.sort(key=lambda h: h["score"], reverse=True)
    return hits, "keyword"


def _reference_best_entry(hit, base, docs_text, keywords, accept=None):
    from core import addressing
    from core.ddd_paths import ddd_path
    doc, sec = str(hit.get("doc") or ""), str(hit.get("section") or "")
    text = (docs_text or {}).get(doc)
    if base is None or text is None or sec.startswith("("):
        return hit
    path = ddd_path(base, doc)
    units = [u for u in addressing._file_units("doc", doc, Path(path), Path(base), text)
             if u.section == sec]
    if not units:
        return hit
    raw = memory_index._bm25_scores(keywords, {str(i): u.text for i, u in enumerate(units)})
    if not raw:
        return hit
    for i, _score in sorted(raw.items(), key=lambda kv: kv[1], reverse=True):
        if accept is None or accept(units[int(i)].text):
            return {**hit, "content": units[int(i)].text}
    return None


def _inject(project=P, message="pipeline worktree landing review"):
    out = []
    sr._inject_ddd_for_active_project(SimpleNamespace(system_prompt=""), message,
                                      (project, "signal1_editor_path"), deliver=out.append)
    return "".join(out)


# ── ranking equality (R1.5) ──────────────────────────────────────────────────

def test_ranking_equals_uncached_implementation(ws, monkeypatch):
    """_recall_ddd (cold and warm) and the delivered Project DDD block are exactly what
    the uncached implementation gives for the same files and queries."""
    _make_brain(ws)
    for max_sections in (1, 3, 5):
        for q in QUERIES:
            want = _reference_recall_ddd(q, P, max_sections)
            assert recall_multi._recall_ddd(q, P, max_sections) == want, q     # cold or warm
            assert recall_multi._recall_ddd(q, P, max_sections) == want, q     # warm
    assert ddd_corpus.stats()["builds"], "the cached path was not used"
    messages = ("pipeline worktree landing review", "session router resume timeout",
                "倒排索引 发送前 变慢 缓存", "hive brain version dispatch distillation")
    new_blocks = [_inject(message=m) for m in messages]
    monkeypatch.setattr(recall_multi, "_recall_ddd", _reference_recall_ddd)
    monkeypatch.setattr(sr, "_best_entry_of_section", _reference_best_entry)
    old_blocks = [_inject(message=m) for m in messages]
    assert new_blocks == old_blocks
    assert any("[DDD:Corp]" in b and " — " in b for b in new_blocks)


def test_best_entry_of_section_equals_uncached_implementation(ws):
    """Every section of every doc, a hit on it gives the same best unit as before,
    including a section name that occurs in two spans (What Worked)."""
    _make_brain(ws)
    base, docs_text = recall_multi._load_ddd_docs_text(P)
    for doc, text in docs_text.items():
        for sec in memory_index.parse_memory_sections(text):
            for q in QUERIES:
                hit = {"doc": doc, "section": sec, "score": 0.5}
                assert sr._best_entry_of_section(hit, base, docs_text, q) == \
                    _reference_best_entry(hit, base, docs_text, q), (doc, sec, q)


_TOKENS = st.sampled_from(VOCAB[:10] + list(CJK[:4]) + ["n1", "n2", "x_y", "a"])


@settings(max_examples=150, deadline=None)
@given(units=st.lists(st.lists(_TOKENS, max_size=12).map(" ".join), min_size=1, max_size=25),
       cuts=st.lists(st.integers(0, 25), max_size=3),
       query=st.lists(_TOKENS, min_size=1, max_size=5).map(" ".join))
def test_bm25_equals_memory_index_bm25_scores(units, cuts, query):
    """The index scorer over any split of a unit list into pieces gives exactly
    memory_index._bm25_scores over the whole list: same keys, same order, equal floats."""
    bounds = sorted({0, len(units), *[min(c, len(units)) for c in cuts]})
    pieces, keys = [], []
    for lo, hi in zip(bounds, bounds[1:]):
        pieces.append((ddd_corpus.Postings.of(units[lo:hi]), 0, hi - lo))
        keys.append([str(i) for i in range(lo, hi)])
    got = {keys[pn][i]: s for pn, i, s in ddd_corpus.bm25(query, pieces)}
    want = memory_index._bm25_scores(query, {str(i): u for i, u in enumerate(units)})
    assert list(got.items()) == list(want.items())


def test_bm25_over_ranges_of_one_index(ws):
    """Ranges of one index score as the corpus made of those units alone."""
    units = ["pipeline cache", "cache cache index", "recall", "pipeline recall cache", "x"]
    post = ddd_corpus.Postings.of(units)
    got = [(i, s) for _pn, i, s in ddd_corpus.bm25("cache pipeline", [(post, 1, 2), (post, 3, 5)])]
    want = memory_index._bm25_scores("cache pipeline", {"1": units[1], "3": units[3], "4": units[4]})
    assert [(str(i), s) for i, s in got] == list(want.items())


# ── I8: unchanged files are not read again, a change rebuilds only its file ──────

def _counts():
    s = ddd_corpus.stats()
    return dict(s["reads"]), dict(s["builds"])


def test_i8_unchanged_files_are_not_read_or_rebuilt(ws, monkeypatch):
    monkeypatch.setattr(ddd_corpus, "RACY_NS", 0)     # the fixture files were just written
    _make_brain(ws)
    first = _inject()
    reads, builds = _counts()
    assert reads and builds
    assert _inject() == first
    assert _counts() == (reads, builds)


def test_i8_one_changed_file_rebuilds_only_that_file(ws, monkeypatch):
    from core.ddd_paths import ddd_path
    monkeypatch.setattr(ddd_corpus, "RACY_NS", 0)
    base = _make_brain(ws)
    _inject()
    reads, builds = _counts()
    tech = ddd_path(base, "TECH.md")
    tech.write_text(tech.read_text(encoding="utf-8") + "\n- pipeline worktree new one\n",
                    encoding="utf-8")
    _inject()
    reads2, builds2 = _counts()
    changed_reads = {p for p in reads2 if reads2[p] != reads.get(p)}
    changed_builds = {p for p in builds2 if builds2[p] != builds.get(p)}
    assert changed_reads == {str(tech)}
    assert changed_builds <= {str(tech)} and changed_builds


# ── I9: a replacement that keeps size and mtime is seen ─────────────────────────

def test_i9_same_size_same_mtime_replace_is_seen(ws, monkeypatch):
    from core.ddd_paths import ddd_path
    monkeypatch.setattr(ddd_corpus, "RACY_NS", 0)    # the stamp alone must see it
    base = _make_brain(ws)
    hits, _ = recall_multi._recall_ddd("zebraquux", P, 5)
    assert not hits
    assert ddd_corpus.stats()["builds"]
    tech = ddd_path(base, "TECH.md")
    old = tech.read_text(encoding="utf-8")
    st0 = tech.stat()
    i = old.index("pipeline")
    new = old[:i] + "zebraquux" + old[i + len("zebraquux"):]      # same length, ASCII
    assert len(new.encode()) == len(old.encode()) and new != old
    time.sleep(0.01)
    tech.write_text(new, encoding="utf-8")                       # in place: same inode
    os.utime(tech, ns=(st0.st_atime_ns, st0.st_mtime_ns))         # mtime put back
    st1 = tech.stat()
    assert (st1.st_size, st1.st_mtime_ns) == (st0.st_size, st0.st_mtime_ns)
    hits, _ = recall_multi._recall_ddd("zebraquux", P, 5)
    assert any(h["doc"] == "TECH.md" for h in hits), hits


def test_racy_stamp_is_confirmed_by_content(ws, monkeypatch):
    """A file modified within RACY_NS of being read is re-read and hashed on the next
    call even when its stamp is unchanged (a file system with coarse timestamps can
    keep mtime, ctime and inode across an in-place rewrite)."""
    from core.ddd_paths import ddd_path
    base = _make_brain(ws)
    monkeypatch.setattr(ddd_corpus, "_stamp", lambda st: ("fixed",))   # coarse clock
    monkeypatch.setattr(ddd_corpus, "RACY_NS", 10 ** 15)
    assert not recall_multi._recall_ddd("zebraquux", P, 5)[0]
    tech = ddd_path(base, "TECH.md")
    old = tech.read_text(encoding="utf-8")
    i = old.index("pipeline")
    tech.write_text(old[:i] + "zebraquux" + old[i + 9:], encoding="utf-8")
    assert any(h["doc"] == "TECH.md" for h in recall_multi._recall_ddd("zebraquux", P, 5)[0])


# ── I10: what CDF writes is recalled on the next call ─────────────────────────

def test_i10_cdf_written_entry_is_recalled_next_call(ws, monkeypatch):
    """CDF writes a doc through a temporary file and os.replace (materializer
    write_bytes); the next recall finds the new entry by its words."""
    import tempfile
    from core.ddd_paths import ddd_path
    monkeypatch.setattr(ddd_corpus, "RACY_NS", 0)
    base = _make_brain(ws)
    assert not recall_multi._recall_ddd("quokka marsupial", P, 5)[0]
    imp = ddd_path(base, "IMPROVEMENT.md")
    data = imp.read_bytes() + b"\n- [pitfall] **Quokka marsupial trap** never feed a quokka\n"
    fd, tmp = tempfile.mkstemp(prefix=f".{imp.name}.", suffix=".tmp", dir=imp.parent)
    with os.fdopen(fd, "wb") as f:
        f.write(data)
    os.replace(tmp, imp)
    hits, _ = recall_multi._recall_ddd("quokka marsupial", P, 5)
    assert any("Quokka marsupial trap" in (h.get("content") or "") for h in hits), hits


# ── eviction, bounds, Hive versions ─────────────────────────────────────────────

def test_gone_file_is_evicted(ws):
    from core.ddd_paths import ddd_path
    base = _make_brain(ws)
    recall_multi._recall_ddd("pipeline", P, 5)
    k0 = ddd_path(base, "knowledge") / "designs" / "d0.md"
    tech = ddd_path(base, "TECH.md")
    cached = ddd_corpus.stats()["entries"][str(base)]
    assert str(k0) in cached and str(tech) in cached
    k0.unlink()
    tech.unlink()
    hits, _ = recall_multi._recall_ddd("pipeline worktree", P, 10)
    cached = ddd_corpus.stats()["entries"][str(base)]
    assert str(k0) not in cached and str(tech) not in cached
    assert all(h["doc"] != "TECH.md" and "d0.md" not in h["doc"] for h in hits)
    assert hits == _reference_recall_ddd("pipeline worktree", P, 10)[0]


def test_lru_keeps_a_bounded_number_of_brains(ws, monkeypatch):
    monkeypatch.setattr(ddd_corpus, "MAX_BRAINS", 2)
    bases = [_make_brain(ws, f"Proj{i}", seed=i) for i in range(3)]
    for i in range(3):
        recall_multi._recall_ddd("pipeline", f"Proj{i}", 3)
    assert ddd_corpus.stats()["dirs"] == [str(bases[1]), str(bases[2])]
    recall_multi._recall_ddd("pipeline", "Proj1", 3)                 # touched: most recent
    recall_multi._recall_ddd("pipeline", "Proj0", 3)
    assert ddd_corpus.stats()["dirs"] == [str(bases[1]), str(bases[0])]


def test_lru_is_bounded_by_text_size(ws, monkeypatch):
    """Projects differ by orders of magnitude: past MAX_CHARS of cached text the least
    recently read directory goes, however few directories there are; the directory
    being read always stays."""
    bases = [_make_brain(ws, f"Proj{i}", seed=i) for i in range(3)]
    recall_multi._recall_ddd("pipeline", "Proj0", 3)
    one = sum(len(t) for t in recall_multi._load_ddd_docs_text("Proj0")[1].values())
    monkeypatch.setattr(ddd_corpus, "MAX_CHARS", int(one * 2.5))   # room for two
    for i in (1, 2):
        recall_multi._recall_ddd("pipeline", f"Proj{i}", 3)
    assert ddd_corpus.stats()["dirs"] == [str(bases[1]), str(bases[2])]
    monkeypatch.setattr(ddd_corpus, "MAX_CHARS", 1)                # less than one
    recall_multi._recall_ddd("pipeline", "Proj0", 3)
    assert ddd_corpus.stats()["dirs"] == [str(bases[0])]
    assert recall_multi._recall_ddd("pipeline", "Proj0", 3) == \
        _reference_recall_ddd("pipeline", "Proj0", 3)


def test_hive_version_dir_is_its_own_key(ws, monkeypatch):
    """On a Hive the session reads the kept version brain_versions.view names: the corpus
    comes from that directory and is cached under it, apart from the live directory."""
    import shutil
    from core import brain_versions
    from core.ddd_paths import ddd_path
    live = _make_brain(ws)
    version = ws / "version-v1" / P
    shutil.copytree(live, version)
    vtech = ddd_path(version, "TECH.md")
    vtech.write_text(vtech.read_text(encoding="utf-8") + "\n- versionmarker only here\n",
                     encoding="utf-8")
    monkeypatch.setattr(brain_versions, "view", lambda ws_, brain, live_, *a, **k: version)
    base, docs = recall_multi._load_ddd_docs_text(P)
    assert base == version and "versionmarker" in docs["TECH.md"]
    assert recall_multi._recall_ddd("versionmarker", P, 3)[0]
    monkeypatch.setattr(brain_versions, "view", lambda ws_, brain, live_, *a, **k: live_)
    base, docs = recall_multi._load_ddd_docs_text(P)
    assert base == live and "versionmarker" not in docs["TECH.md"]
    assert not recall_multi._recall_ddd("versionmarker", P, 3)[0]
    assert set(ddd_corpus.stats()["dirs"]) == {str(version), str(live)}


# ── concurrency, immutability, the calling thread ───────────────────────────────

def test_concurrent_cold_readers_get_the_same_result(ws):
    _make_brain(ws)
    want = {q: _reference_recall_ddd(q, P, 5) for q in QUERIES}
    ddd_corpus.reset()
    barrier = threading.Barrier(8)
    got, errors = [], []

    def run(k):
        try:
            barrier.wait()
            for q in QUERIES[k % 3:] + QUERIES[:k % 3]:
                got.append((q, recall_multi._recall_ddd(q, P, 5)))
                base, docs = recall_multi._load_ddd_docs_text(P)
                for doc in docs:
                    sr._best_entry_of_section({"doc": doc, "section": "What Worked"},
                                              base, docs, q)
        except Exception as exc:  # noqa: BLE001 — collected and asserted below
            errors.append(exc)
    threads = [threading.Thread(target=run, args=(k,)) for k in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=60)
    assert not errors, errors
    assert len(got) == 8 * len(QUERIES)
    assert all(res == want[q] for q, res in got)


def test_handed_out_values_cannot_change_the_cache(ws):
    _make_brain(ws)
    base, docs = recall_multi._load_ddd_docs_text(P)
    sections = recall_multi._parse_docs_sections(docs)
    sections["TECH.md"]["Architecture"] = "overwritten"
    sections["TECH.md"].clear()
    docs["TECH.md"] = "gone"
    base2, docs2 = recall_multi._load_ddd_docs_text(P)
    again = recall_multi._parse_docs_sections(docs2)
    assert "Architecture" in again["TECH.md"] and again["TECH.md"]["Architecture"] != "overwritten"
    corpus = ddd_corpus.lookup(docs2["TECH.md"])
    assert corpus is not None
    assert isinstance(corpus.sections, tuple) and isinstance(corpus.units, tuple)
    with pytest.raises(Exception):
        corpus.text = "x"                                        # frozen
    with pytest.raises(TypeError):
        corpus.entry_index.post["pipeline"] = b""               # read-only mapping


def test_ddd_step_stays_on_the_calling_thread(ws, monkeypatch):
    """The DDD step starts no thread and submits nothing to a pool (design §2.3: the lever
    is less CPU, not more threads)."""
    import concurrent.futures
    _make_brain(ws)

    def refuse(*a, **k):
        raise AssertionError("the DDD step must not use threads")
    monkeypatch.setattr(threading.Thread, "start", refuse)
    monkeypatch.setattr(concurrent.futures.ThreadPoolExecutor, "submit", refuse)
    block = _inject()
    assert "[DDD:Corp]" in block
    assert recall_multi.recall_all("pipeline worktree", project=P, domains=("ddd",)).buckets["ddd"]


# ── failure modes ────────────────────────────────────────────────────────────

def test_unreadable_doc_is_skipped_and_not_cached(ws):
    from core.ddd_paths import ddd_path
    base = _make_brain(ws)
    proj = ddd_path(base, "PROJECT.md")
    proj.write_bytes(b"\xff\xfe## Recent Decisions\n\n- \xff broken\n")
    base2, docs = recall_multi._load_ddd_docs_text(P)
    assert "PROJECT.md" not in docs and "TECH.md" in docs
    assert str(proj) not in ddd_corpus.stats()["entries"].get(str(base), {})
    assert recall_multi._recall_ddd("pipeline worktree", P, 5) == \
        _reference_recall_ddd("pipeline worktree", P, 5)
    assert _inject()


# ── the writer's incremental update equals a fresh build (run_48a9d664) ─────────

def _reference_locator(doc: str, path: Optional[Path], text: str):
    """Where to read a unit or a section of *doc* in full: ``<absolute path>:<line> (§
    <section>)`` when the doc's file is known (the reader's cwd is often another repo,
    where a bare doc name resolves to nothing), else ``<doc>#<section>``. The
    ``path:line`` part is copyable as is into ``knowledge get``. *text* is the doc's text.

    A unit is found by its first lines as a sequence (it is a contiguous run of the doc's
    lines), searched only inside its own section (every span of that name, in file
    order): one line alone -- ``---``, a fence, a table header, a repeated bullet --
    also occurs elsewhere, and a whole-file search of the first line returned an earlier
    copy, sometimes in another section. No match falls back to the heading's line."""
    from core import memory_index
    lines = text.splitlines()
    spans: dict[str, list[tuple[int, int]]] = {}
    for name, first, end in memory_index.section_spans(text):
        spans.setdefault(name, []).append((first, end))

    def locate(section: str, unit: str = "") -> str:
        where = f"{doc}#{section}" if section else doc
        if path is None:
            return where
        line = 0
        # a unit is a contiguous run of the doc's lines: match its first lines as a
        # sequence (one line alone repeats -- a fence, a table header)
        want = [ln.strip() for ln in (unit or "").strip().splitlines()][:6]
        # a unit before the first heading (section "") is searched from the top: an
        # empty-name heading later in the doc also has section "", but the preamble
        # comes first
        ranges = [(0, len(lines))] if not section else spans.get(section, [])
        if want and any(w and not recall_multi._COMMENT_LINE_RE.match(w) for w in want):
            n = len(want)
            line = next((i + 1 for a, b in ranges for i in range(a, max(a, b - n + 1))
                         if all(lines[i + k].strip() == want[k] for k in range(n))), 0)
        if not line and section in spans:
            line = spans[section][0][0]       # the heading's own line (1-based)
        if not line:
            return str(path)
        return f"{path}:{line} (§ {section})" if section else f"{path}:{line}"
    return locate



def _views_equal(a: ddd_corpus.DocCorpus, b: ddd_corpus.DocCorpus) -> None:
    assert a.sections == b.sections
    assert a.entries == b.entries
    assert a.units == b.units
    assert dict(a.unit_ranges) == dict(b.unit_ranges)
    assert dict(a.spans) == dict(b.spans)
    assert list(a.lines) == list(b.lines) == b.text.splitlines()
    for name in ("section_index", "entry_index", "unit_index"):
        x, y = getattr(a, name), getattr(b, name)
        assert (x.lens, x.cum) == (y.lens, y.cum), name
        assert dict(x.post) == dict(y.post), name
    for q in QUERIES:
        for name in ("section_index", "entry_index", "unit_index"):
            x, y = getattr(a, name), getattr(b, name)
            assert ddd_corpus.bm25(q, [(x, 0, len(x))]) == ddd_corpus.bm25(q, [(y, 0, len(y))])


def _edits(text: str) -> list[tuple[str, str, str]]:
    """(name, new text, the mode derive must take) for appends (units added only), an
    edit inside an entry, an override and a withdrawal of the fixture TECH.md."""
    lines = text.split("\n")
    first_entry = next(i for i, l in enumerate(lines) if l.startswith("- "))
    worked = text.index("\n## What Worked\n")
    conv = text.index("\n## Conventions")
    entry = "- [decision] **Quokka marsupial** pipeline cache quokka n9001\n"
    return [
        ("append at the end", text + "\n" + entry, "incremental"),
        ("append to a middle section", text[:conv] + "\n" + entry + text[conv:], "incremental"),
        ("append to the first section", "\n".join(lines[:first_entry] + [entry.rstrip()] +
                                                 lines[first_entry:]), "incremental"),
        ("two entries and a new section", text[:worked] + "\n" + entry + entry.replace("n9001", "n9002")
         + "\n## Brand New\n\n" + entry.replace("n9001", "n9003") + text[worked:], "incremental"),
        ("inside an entry", text.replace(" n101", " widened words n101", 1), "rebuild"),
        ("withdraw an entry", "\n".join(lines[:first_entry] + lines[first_entry + 1:]), "rebuild"),
        ("override an entry", text.replace(" n102", " overridden n102", 1).replace(" n103", "", 1),
         "rebuild"),
        ("rewrite", text.replace("pipeline", "conduit"), "rebuild"),
    ]


@pytest.mark.parametrize("built", ["every view", "entry index only", "nothing"])
def test_incremental_update_equals_fresh_build(ws, built):
    """DocCorpus.derive -- the writer side's update after CDF writes -- gives a corpus
    equal in every view to a fresh build of the new text: indexes re-using the old units'
    data after appends, a rebuild after an edit, an override or a withdrawal, whichever
    views the old corpus had built."""
    from core.ddd_paths import ddd_path
    base = _make_brain(ws)
    path = ddd_path(base, "TECH.md")
    text = path.read_text(encoding="utf-8")
    for name, new_text, mode in _edits(text):
        old = ddd_corpus.DocCorpus("TECH.md", str(path), str(base), text, "old")
        if built == "every view":
            old.prepare()
        elif built == "entry index only":
            old.entry_index
        got, how = ddd_corpus.DocCorpus.derive(old, "TECH.md", str(path), str(base), new_text, "new")
        assert how == mode, name
        assert set(ddd_corpus.VIEWS) <= set(got.__dict__), name      # every view built
        _views_equal(got, ddd_corpus.DocCorpus("TECH.md", str(path), str(base), new_text, "new"))
        if mode == "rebuild":
            gone = set(old.entries) - set(got.entries)
            assert gone and not any(e in got.entries for e in gone), name


_REUSE_TOKENS = st.sampled_from(VOCAB[:8] + list(CJK[:3]) + ["n1", "x_y"])
_UNIT = st.lists(_REUSE_TOKENS, max_size=10).map(" ".join)


@settings(max_examples=250, deadline=None)
@given(old=st.lists(_UNIT, max_size=20),
       picks=st.lists(st.one_of(st.integers(0, 40), _UNIT), max_size=25))
def test_splice_equals_postings_of(old, picks):
    """Postings.reuse -- an old index's units moved, dropped or kept in place, new units
    tokenized -- is Postings.of of the new unit list: same lengths, prefix sums and
    postings, for any new list (kept, reordered, repeated, removed and new units)."""
    new = [p if isinstance(p, str) else old[p % len(old)] if old else "x" for p in picks]
    got = ddd_corpus.Postings.of(old).reuse(old, new)
    want = ddd_corpus.Postings.of(new)
    assert (got.lens, got.cum) == (want.lens, want.cum)
    assert dict(got.post) == dict(want.post)


def test_locator_equals_uncached_implementation(ws):
    """recall_multi._locator reading the prepared corpus's lines and spans gives the
    location the uncached implementation gives, for every unit of every doc, a section
    alone, and a text that did not come from the cache."""
    base = _make_brain(ws)
    base, docs_text = recall_multi._load_ddd_docs_text(P)
    from core.ddd_paths import ddd_path
    for doc, text in docs_text.items():
        corpus = ddd_corpus.lookup(text)
        assert corpus is not None
        new = recall_multi._locator(doc, ddd_path(base, doc), text)
        old = _reference_locator(doc, ddd_path(base, doc), text)
        for u in corpus.units:
            assert new(u.section, u.text) == old(u.section, u.text), (doc, u.line)
        for sec in corpus.spans:
            assert new(sec) == old(sec)
        assert new("no such section", "- nothing") == old("no such section", "- nothing")
        copy = "".join(text)                    # equal text, not the cache's object
        assert recall_multi._locator(doc, ddd_path(base, doc), copy)("", corpus.units[0].text) \
            == old("", corpus.units[0].text)
