"""The DDD retrieval corpus is brought up to date by the writer, not the chat path
(run_48a9d664; design docs/design/2026-11-30-every-turn-weight.md §2.3 ①).

CDF writes a project's DDD docs at session end through ``materializer.write_bytes``,
which marks the file for the writer side's refresher (``ddd_corpus.written``); once the
burst is over the refresher thread brings the file's corpus up to date. The next
session's DDD step (``session_router._inject_ddd_for_active_project``) then builds nothing
on its own thread, recalls what was just written and no longer returns what was
overridden or withdrawn. A change no writer marked (a hand edit) is still rebuilt by the
reader, counted and logged. At daemon start one thread prebuilds every project's corpus.

The next session starts after the burst (live: 21 s after CDF's last write on
2026-11-30); the tests stand for that by waiting for the refresher (``_settle``), with
its quiet period set to 0 so they do not wait 2 s each.

The CDF writes are real: ``writer.apply_unit`` and ``governed_edit.withdraw`` over an
isolated ingestion store (the fixture of tests/test_cdf_writer_core.py), run on a thread
of their own as the CDF worker runs them. Builds are seen by a spy on the build hooks of
``core.ddd_corpus`` (every view build calls ``_built``, every index ``Postings.of``) that
records the thread.
"""
from __future__ import annotations

import logging
import threading
import time
from pathlib import Path

import pytest

from core import ddd_corpus, recall_multi
from core.ddd_paths import ddd_path
from tests.test_cdf_writer_core import _connect, _decision, _unit, corpus  # noqa: F401
from tests.test_ddd_corpus import P, _inject, _make_brain, _reference_recall_ddd

QUOKKA = "Quokka marsupial trap"


class _Spy:
    """Records the thread of every corpus build (a view, an index, a splice)."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.threads: list[int] = []
        built, of = ddd_corpus._built, ddd_corpus.Postings.of.__func__

        def _built(path):
            self.threads.append(threading.get_ident())
            built(path)

        def _of(cls, texts):
            self.threads.append(threading.get_ident())
            return of(cls, texts)
        monkeypatch.setattr(ddd_corpus, "_built", _built)
        monkeypatch.setattr(ddd_corpus.Postings, "of", classmethod(_of))

    def here(self) -> int:
        """Builds on the calling thread so far."""
        return self.threads.count(threading.get_ident())

    def clear(self) -> None:
        self.threads.clear()


def _on_writer_thread(fn):
    """Run *fn* on a thread of its own, as the CDF worker thread runs a write."""
    out: list = []

    def run():
        try:
            out.append(("ok", fn()))
        except BaseException as exc:  # noqa: BLE001 -- re-raised below
            out.append(("err", exc))
    t = threading.Thread(target=run, name="cdf-ingestion")
    t.start()
    t.join(60)
    kind, value = out[0]
    if kind == "err":
        raise value
    return value


def _settle(timeout: float = 30.0) -> None:
    """The time until the next session: wait until no writer-side refresh is due or
    running."""
    end = time.monotonic() + timeout
    with ddd_corpus._DIRTY_CV:
        while ddd_corpus._DIRTY or ddd_corpus._REFRESHING:
            left = end - time.monotonic()
            assert left > 0, "the refresher did not finish"
            ddd_corpus._DIRTY_CV.notify_all()
            ddd_corpus._DIRTY_CV.wait(timeout=min(left, 0.05))


@pytest.fixture
def brain(corpus, monkeypatch):  # noqa: F811 -- the CDF writer fixture
    from core.ingestion.api_v2 import SCHEMA_V2_DDL
    from core.ingestion.writer import ensure_baseline
    monkeypatch.setattr(ddd_corpus, "QUIET_S", 0.0, raising=False)
    ddd_corpus.reset()
    base = _make_brain(corpus["workspace"])
    conn = _connect(corpus["db"])
    conn.executescript(SCHEMA_V2_DDL)
    conn.commit()
    conn.close()
    ensure_baseline()
    yield {**corpus, "base": base, "tech": ddd_path(base, "TECH.md")}
    _settle()
    ddd_corpus.reset()


def _cdf_add(brain, unit_id: str, title: str, text: str, section: str = "Conventions") -> str:
    """CDF's writer adds one entry to the project's TECH.md (writer.apply_unit)."""
    from core.ingestion.writer import apply_unit
    conn = _connect(brain["db"])
    try:
        row = _unit(conn, unit_id, text, title=title)
        decision = _decision(unit_id, "DDD", f"Projects/{P}/2-understanding/TECH.md", section)
        return apply_unit(decision, row, conn)
    finally:
        conn.close()


def _warm() -> None:
    """Every view of every doc built, as after a session's DDD step (base or fix)."""
    _inject()
    _base, docs = recall_multi._load_ddd_docs_text(P)
    for text in docs.values():
        corpus_ = ddd_corpus.lookup(text)
        for name in ("sections", "section_index", "entries", "entry_index", "units",
                     "unit_index", "unit_ranges", "lines", "spans"):
            getattr(corpus_, name, None)


def _contents(hits) -> str:
    return "\n".join(str(h.get("content") or "") for h in hits)


# ── fail-to-pass: a CDF write, then the DDD step ────────────────────────────────

def test_cdf_write_then_ddd_step_builds_nothing_on_calling_thread(brain, monkeypatch):
    """After CDF's writer appends an entry to TECH.md, the next DDD step builds no corpus
    view on its own thread and recalls the new entry (on the base, the step rebuilt the
    changed file here); the writer side updated the file incrementally."""
    _warm()
    spy = _Spy(monkeypatch)
    assert _on_writer_thread(lambda: _cdf_add(
        brain, "u.quokka", QUOKKA, "Never feed a quokka bread; pipeline cache quokka.")) == "done"
    assert QUOKKA in brain["tech"].read_text(encoding="utf-8")
    _settle()
    spy.clear()
    block = _inject(message="quokka marsupial trap pipeline")
    assert spy.here() == 0, f"{spy.here()} corpus builds on the calling thread"
    assert QUOKKA in block
    hits, _ = recall_multi._recall_ddd("quokka marsupial trap", P, 5)
    assert QUOKKA in _contents(hits)
    assert spy.here() == 0
    assert hits == _reference_recall_ddd("quokka marsupial trap", P, 5)[0]
    assert ddd_corpus.stats()["writer_updates"][str(brain["tech"])] == {"incremental": 1}


@pytest.mark.parametrize("status,actor", [("withdrawn", "user"), ("overridden", "cdf")])
def test_withdrawn_or_overridden_entry_is_gone_after_writer_update(brain, monkeypatch,
                                                                    status, actor):
    """An entry CDF wrote and then withdrew (the user) or overrode (overrides.apply) is
    no longer returned, and the DDD step builds nothing on its thread: the writer side
    rebuilt that one file after the withdrawal."""
    from core.ingestion.governed_edit import withdraw
    _warm()
    spy = _Spy(monkeypatch)
    _on_writer_thread(lambda: _cdf_add(brain, "u.quokka", QUOKKA, "Never feed a quokka bread."))
    _settle()
    assert QUOKKA in _contents(recall_multi._recall_ddd("quokka marsupial trap", P, 5)[0])
    anchor = f"Projects/{P}/2-understanding/TECH.md#Conventions#cand:u.quokka"
    _on_writer_thread(lambda: withdraw(anchor, "replaced by a newer lesson", actor=actor,
                                       status=status))
    assert QUOKKA not in brain["tech"].read_text(encoding="utf-8")
    _settle()
    spy.clear()
    hits, _ = recall_multi._recall_ddd("quokka marsupial trap", P, 5)
    block = _inject(message="quokka marsupial trap pipeline")
    assert spy.here() == 0
    assert QUOKKA not in _contents(hits) and QUOKKA not in block
    assert hits == _reference_recall_ddd("quokka marsupial trap", P, 5)[0]
    updates = ddd_corpus.stats()["writer_updates"][str(brain["tech"])]
    assert updates.get("incremental") == 1 and updates.get("rebuild") == 1, updates


# ── failure modes ────────────────────────────────────────────────────────────

def test_failed_refresh_never_fails_the_write(brain, monkeypatch):
    """A writer-side failure -- in the refresh, or in marking the file -- never fails the
    governed write; the next reader builds the corpus itself and sees the new content."""
    def boom(*a, **k):
        raise RuntimeError("corpus bug")
    _warm()
    monkeypatch.setattr(ddd_corpus, "_refresh", boom)
    assert _on_writer_thread(lambda: _cdf_add(brain, "u.quokka", QUOKKA, "Never feed a quokka.")) \
        == "done"
    _settle()
    assert QUOKKA in brain["tech"].read_text(encoding="utf-8")
    hits, _ = recall_multi._recall_ddd("quokka marsupial trap", P, 5)    # the reader builds
    assert QUOKKA in _contents(hits)
    built = ddd_corpus.stats()["reader_builds"][str(brain["tech"])]
    assert built.get("refresh_failed") == 1 and "changed" not in built   # not a hand edit
    monkeypatch.setattr(ddd_corpus, "_doc_target", boom)
    assert _on_writer_thread(lambda: _cdf_add(brain, "u.other", "Other lesson", "Other text.")) \
        == "done"
    assert "Other lesson" in brain["tech"].read_text(encoding="utf-8")


def test_failed_replace_marks_nothing(brain, monkeypatch):
    import os as _os
    from core.ingestion.materializer import get_materializer
    _warm()
    monkeypatch.setattr(type(get_materializer()), "_authorize", lambda self, op, *p: None)

    def fail(*a, **k):
        raise OSError("disk full")
    monkeypatch.setattr(_os, "replace", fail)
    with pytest.raises(OSError):
        get_materializer().write_bytes(brain["tech"], b"# T\n\n- new\n", op_id="t")
    s = ddd_corpus.stats()
    assert s["dirty"] == [] and not s["writer_updates"]


def test_non_ddd_write_leaves_the_cache_alone(brain, monkeypatch):
    """A governed write of any other file (MEMORY.md, a knowledge note, a TECH.md that is
    not the project's DDD doc) reads nothing and builds nothing for the corpus."""
    from core.ingestion.materializer import get_materializer
    _warm()
    monkeypatch.setattr(type(get_materializer()), "_authorize", lambda self, op, *p: None)
    before = ddd_corpus.stats()
    spy = _Spy(monkeypatch)
    ws, base = brain["workspace"], brain["base"]
    for target in (ws / ".context" / "MEMORY.md", ddd_path(base, "knowledge") / "new.md",
                   base / "assets" / "TECH.md", ws / "Knowledge" / "TECH.md"):
        get_materializer().write_bytes(target, b"# x\n\n- pipeline cache\n", op_id="t")
    assert not spy.threads
    assert ddd_corpus.stats() == before


def test_hand_edit_is_rebuilt_by_the_reader_and_counted(brain, caplog):
    """A change no writer prepared -- a person or an agent editing the file -- is seen
    and rebuilt by the next reader as before, counted and logged."""
    _warm()
    tech = brain["tech"]
    tech.write_text(tech.read_text(encoding="utf-8") + f"\n- **{QUOKKA}** by hand\n",
                    encoding="utf-8")
    with caplog.at_level(logging.INFO, logger="core.ddd_corpus"):
        hits, _ = recall_multi._recall_ddd("quokka marsupial trap", P, 5)
    assert QUOKKA in _contents(hits)
    assert ddd_corpus.stats()["reader_builds"][str(tech)].get("changed") == 1
    assert any("changed outside the governed writer" in r.getMessage() for r in caplog.records)


def test_reader_before_the_refresh_builds_itself_and_is_counted(brain, monkeypatch):
    """A DDD step that comes during a CDF burst, before the refresher got to the file,
    builds the corpus itself as before -- with the new content -- and is counted as
    "before_refresh", not as a change outside the writer; the refresher then keeps that
    corpus and builds its remaining views, so the next step builds nothing."""
    monkeypatch.setattr(ddd_corpus, "QUIET_S", 3600.0)       # the burst is still going on
    _warm()
    _on_writer_thread(lambda: _cdf_add(brain, "u.quokka", QUOKKA, "Never feed a quokka."))
    assert brain["tech"].as_posix() in [Path(p).as_posix() for p in ddd_corpus.stats()["dirty"]]
    hits, _ = recall_multi._recall_ddd("quokka marsupial trap", P, 5)
    assert QUOKKA in _contents(hits)
    built = ddd_corpus.stats()["reader_builds"][str(brain["tech"])]
    assert built.get("before_refresh") == 1 and "changed" not in built
    monkeypatch.setattr(ddd_corpus, "QUIET_S", 0.0)          # the burst is over
    _settle()
    assert ddd_corpus.stats()["writer_updates"][str(brain["tech"])] == {"unchanged": 1}
    spy = _Spy(monkeypatch)
    assert QUOKKA in _inject(message="quokka marsupial trap pipeline")
    assert spy.here() == 0


def test_reader_before_the_refresh_derives_from_the_cached_corpus(brain, monkeypatch):
    """The reader that comes before the refresher tokenizes only the added units, as the
    refresher would (a fresh build of a 2 MB doc took three times as long, live), and
    recalls exactly what a reader with no cache recalls."""
    monkeypatch.setattr(ddd_corpus, "QUIET_S", 3600.0)       # the burst is still going on
    _warm()
    _on_writer_thread(lambda: _cdf_add(brain, "u.quokka", QUOKKA, "Never feed a quokka."))
    modes = []
    derive = ddd_corpus.DocCorpus.derive.__func__

    def spy(cls, old, *a):
        out = derive(cls, old, *a)
        modes.append((old is not None, out[1]))
        return out
    monkeypatch.setattr(ddd_corpus.DocCorpus, "derive", classmethod(spy))
    hits, _ = recall_multi._recall_ddd("quokka marsupial trap", P, 5)
    assert (True, "incremental") in modes
    assert hits == _reference_recall_ddd("quokka marsupial trap", P, 5)[0]


def test_a_burst_of_writes_is_refreshed_once(brain, monkeypatch):
    """CDF writes in bursts (median 0.44 s apart, live): the writes of one burst cost one
    writer-side update of the file, after the burst."""
    monkeypatch.setattr(ddd_corpus, "QUIET_S", 3600.0)
    _warm()
    for k in range(4):
        _on_writer_thread(lambda k=k: _cdf_add(brain, f"u.q{k}", f"{QUOKKA} {k}", f"Lesson {k}."))
    assert not ddd_corpus.stats()["writer_updates"]
    monkeypatch.setattr(ddd_corpus, "QUIET_S", 0.0)
    _settle()
    assert ddd_corpus.stats()["writer_updates"][str(brain["tech"])] == {"incremental": 1}
    spy = _Spy(monkeypatch)
    block = _inject(message="quokka marsupial trap lesson")
    assert spy.here() == 0 and QUOKKA in block


def test_max_delay_refreshes_during_a_long_burst(brain, monkeypatch):
    """A burst that never pauses is still refreshed MAX_DELAY_S after its first write."""
    monkeypatch.setattr(ddd_corpus, "QUIET_S", 3600.0)
    monkeypatch.setattr(ddd_corpus, "MAX_DELAY_S", 0.0)
    _warm()
    _on_writer_thread(lambda: _cdf_add(brain, "u.quokka", QUOKKA, "Never feed a quokka."))
    _settle()
    assert ddd_corpus.stats()["writer_updates"][str(brain["tech"])] == {"incremental": 1}


# ── concurrency ──────────────────────────────────────────────────────────────

def test_writer_and_readers_concurrently_never_see_torn_state(brain, monkeypatch):
    """While a writer thread alternates TECH.md between two contents (an append, then
    its removal) through write_bytes and the refresher swaps corpora in, every reader's
    result is the reference result of one of the two contents, and no reader raises."""
    from core.ingestion.materializer import get_materializer
    monkeypatch.setattr(type(get_materializer()), "_authorize", lambda self, op, *p: None)
    tech = brain["tech"]
    a = tech.read_bytes()
    b = a + f"\n- [decision] **{QUOKKA}** pipeline cache quokka review\n".encode()
    queries = ("quokka marsupial trap", "pipeline cache", "session router resume")
    want = {}
    for data in (b, a):
        tech.write_bytes(data)
        want[data] = {q: _reference_recall_ddd(q, P, 5) for q in queries}
    _warm()
    stop, errors, results = threading.Event(), [], []

    def write():
        try:
            for k in range(12):
                get_materializer().write_bytes(tech, b if k % 2 == 0 else a, op_id="t")
                time.sleep(0.01)
        except Exception as exc:  # noqa: BLE001 -- asserted below
            errors.append(exc)
        finally:
            stop.set()

    def read():
        try:
            while not stop.is_set():
                for q in queries:
                    results.append((q, recall_multi._recall_ddd(q, P, 5)))
        except Exception as exc:  # noqa: BLE001 -- asserted below
            errors.append(exc)
    threads = [threading.Thread(target=write)] + [threading.Thread(target=read) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(60)
    assert not errors, errors
    assert results
    assert all(res in (want[a][q], want[b][q]) for q, res in results)
    _settle()
    assert ddd_corpus.stats()["writer_updates"][str(tech)]          # the refresher ran
    assert recall_multi._recall_ddd(queries[0], P, 5) == want[a][queries[0]]   # a written last


# ── the startup prebuild ─────────────────────────────────────────────────────────

def test_prebuild_thread_prepares_every_project(brain, monkeypatch):
    """start_ddd_prebuild runs in its own daemon thread (not the event loop, the io pool
    or the default executor) and prepares every project's corpus there: the first DDD
    step afterwards builds nothing on its thread."""
    _make_brain(brain["workspace"], "Other", seed=3)
    ddd_corpus.reset()
    spy = _Spy(monkeypatch)
    thread = recall_multi.start_ddd_prebuild()
    thread.join(60)
    assert thread.name == "ddd-corpus-prebuild" and thread.daemon
    assert spy.threads and set(spy.threads) == {thread.ident}
    spy.clear()
    for project in (P, "Other"):
        assert "[DDD:" in _inject(project=project)
    assert spy.here() == 0
    assert set(ddd_corpus.stats()["dirs"]) == {str(brain["base"]),
                                               str(brain["workspace"] / "Projects" / "Other")}


def test_prebuild_failure_of_one_project_spares_the_others(brain, monkeypatch, caplog):
    _make_brain(brain["workspace"], "Other", seed=3)
    ddd_corpus.reset()
    real = recall_multi.prebuild_ddd

    def flaky(project):
        if project == P:
            raise RuntimeError("broken brain")
        return real(project)
    monkeypatch.setattr(recall_multi, "prebuild_ddd", flaky)
    with caplog.at_level(logging.WARNING, logger="core.recall_multi"):
        done = recall_multi.prebuild_all_ddd()
    assert P not in done and done["Other"] > 0
    assert any("skipped" in r.getMessage() for r in caplog.records)


def test_prebuild_stops_at_what_the_cache_holds(brain, monkeypatch):
    """Projects are prebuilt the most recently changed first, and only as many as the
    corpus LRU holds: building more would evict what was just built."""
    import os as _os
    other = _make_brain(brain["workspace"], "Other", seed=3)
    old = time.time() - 3600
    for doc in ("PRODUCT.md", "TECH.md", "IMPROVEMENT.md", "PROJECT.md"):
        _os.utime(ddd_path(other, doc), (old, old))                 # Other: changed earlier
    ddd_corpus.reset()
    monkeypatch.setattr(ddd_corpus, "MAX_BRAINS", 1)
    assert list(recall_multi.prebuild_all_ddd()) == [P]
    assert ddd_corpus.stats()["dirs"] == [str(brain["base"])]


def test_a_governed_move_into_place_is_refreshed(brain, monkeypatch):
    """materializer.move (a journaled tree move) that puts a DDD doc in place marks it
    like write_bytes does."""
    from core.ingestion.materializer import get_materializer
    _warm()
    monkeypatch.setattr(type(get_materializer()), "_authorize", lambda self, op, *p: None)
    staged = brain["tech"].with_name("TECH.staged")
    staged.write_text(brain["tech"].read_text(encoding="utf-8") + f"\n- **{QUOKKA}** moved in\n",
                      encoding="utf-8")
    get_materializer().move(staged, brain["tech"], op_id="t")
    _settle()
    assert ddd_corpus.stats()["writer_updates"][str(brain["tech"])] == {"incremental": 1}
    spy = _Spy(monkeypatch)
    assert QUOKKA in _inject(message="quokka marsupial trap pipeline")
    assert spy.here() == 0


def test_daemon_start_launches_the_prebuild():
    """main.py's lifespan starts the prebuild thread on every startup path: the call is
    a statement of its own in the body of a top-level try statement of lifespan (not in
    a branch, a handler or a comment), after the fast/full split and before the yield
    (at startup, not at shutdown)."""
    import ast
    import inspect
    import main
    fn = next(n for n in ast.walk(ast.parse(inspect.getsource(main)))
              if isinstance(n, ast.AsyncFunctionDef) and n.name == "lifespan")

    def is_the_call(st) -> bool:
        return isinstance(st, ast.Expr) and isinstance(st.value, ast.Call) \
            and getattr(st.value.func, "id", None) == "start_ddd_prebuild"

    def mentions(node) -> bool:
        return any(isinstance(c, ast.Call) and getattr(c.func, "id", None) == "start_ddd_prebuild"
                   for c in ast.walk(node))
    top = [i for i, st in enumerate(fn.body) if mentions(st)]
    assert len(top) == 1
    statement = fn.body[top[0]]
    assert isinstance(statement, ast.Try) and any(is_the_call(st) for st in statement.body)
    split = next(i for i, st in enumerate(fn.body)
                 if isinstance(st, ast.If) and getattr(st.test, "id", None) == "skip_init_pipeline")
    start = next(i for i, st in enumerate(fn.body)
                 if isinstance(st, ast.Expr) and isinstance(st.value, ast.Yield))
    assert split < top[0] < start
