"""An unchanged Knowledge/ file is not read again, and the index stays what a full sync
builds (``knowledge_store.knowledge_files``)."""
from __future__ import annotations

import hashlib
import os
import sqlite3
import time
from pathlib import Path

import pytest

from core import knowledge_store as ks
from core.knowledge_store import KnowledgeStore, sync_knowledge_index

_CDF = "# Facts\n\n## Rules\n- [guideline] **One** first. <!-- cand:c1.unit -->\n- [pitfall] **Two** second. <!-- cand:c2.unit -->\n"
_ARCHIVE = "# A\n\n## Old\n- [decision] **Kept** alpha body\n- [decision] **Moved** beta body\n"


def _store(path=":memory:") -> KnowledgeStore:
    store = KnowledgeStore(sqlite3.connect(str(path)))
    store.ensure_tables()
    return store


@pytest.fixture()
def tree(tmp_path) -> Path:
    root = tmp_path / "Knowledge"
    for rel, text in {
        "Notes/a.md": "# A\n\n## One\nalpha body\n\n## Two\nbeta body\n",
        "Notes/b.md": "# B\n\n## Three\ngamma body\n",
        "Notes/deep/c.md": "no heading, one chunk\n",
        "Notes/empty.md": "",
        "Library/facts.md": _CDF,
        "Archives/MEMORY-archive-2026-01.md": _ARCHIVE,
        "../.context/EVOLUTION-archive.md": _ARCHIVE,
    }.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    _settle(tmp_path)
    return root


def _settle(root: Path) -> None:
    """The next syncs run long after the files changed: past the racy window. The pause
    is real: file timestamps move once per kernel tick, and a change in the tick of the
    write before it leaves the stat as it was (what the window is for)."""
    time.sleep(0.05)
    ahead = time.time_ns() + 60 * 1_000_000_000
    ks.time = _Clock(ahead)


class _Clock:
    """``time`` for the module, its wall clock moved forward."""

    def __init__(self, ns):
        self._ahead = ns - time.time_ns()

    def time_ns(self):
        return time.time_ns() + self._ahead

    monotonic = staticmethod(time.monotonic)


@pytest.fixture(autouse=True)
def _real_clock_after():
    yield
    ks.time = time


@pytest.fixture()
def reads(monkeypatch) -> list[str]:
    """The files read from here on, by name."""
    seen: list[str] = []
    real = Path.read_text

    def read_text(self, *a, **k):
        seen.append(self.name)
        return real(self, *a, **k)
    monkeypatch.setattr(Path, "read_text", read_text)
    return seen


def _rows(store) -> list:
    return store._conn.execute("SELECT source_file, chunk_index, heading, content, content_hash "
                               "FROM knowledge_chunks ORDER BY 1, 2").fetchall()


def _equals_a_full_sync(store, tree) -> bool:
    """Same rows as a new index of the tree, the full-text index in step with them."""
    fresh = _store()
    sync_knowledge_index(fresh, tree)
    store._conn.execute("INSERT INTO knowledge_fts(knowledge_fts, rank) VALUES('integrity-check', 1)")
    return _rows(store) == _rows(fresh)


def test_an_unchanged_tree_is_synced_without_reading_a_file(tree, reads):
    store = _store()
    first = sync_knowledge_index(store, tree)
    assert "a.md" in reads and first["chunks_added"] > 0
    before = _rows(store)
    reads.clear()
    again = sync_knowledge_index(store, tree)
    assert reads == []
    assert again == {**first, "chunks_added": 0, "chunks_skipped": first["chunks_added"]}
    assert _rows(store) == before and _equals_a_full_sync(store, tree)


def _same_size(text: str) -> str:
    return text.replace("alpha", "omega")


@pytest.mark.parametrize("change,read", [
    ("grown", ["a.md"]), ("same-size", ["a.md"]), ("same-size-mtime-put-back", ["a.md"]),
    ("replaced-mtime-put-back", ["a.md"]), ("touched", ["a.md"]), ("shrunk", ["a.md"]),
    ("emptied", ["a.md"]), ("added", ["new.md"]), ("renamed", ["z.md"]), ("deleted", []),
    ("empty-deleted", [])])
def test_a_changed_tree_gives_the_index_of_a_full_sync(tree, reads, change, read):
    store = _store()
    sync_knowledge_index(store, tree)
    a = tree / "Notes/a.md"
    text, st = a.read_text(encoding="utf-8"), a.stat()
    if change == "grown":
        a.write_text(text + "\n## Four\ndelta body\n", encoding="utf-8")
    elif change.startswith("same-size"):
        a.write_text(_same_size(text), encoding="utf-8")
        if change.endswith("put-back"):
            os.utime(a, ns=(st.st_atime_ns, st.st_mtime_ns))
    elif change.startswith("replaced"):
        new = tree / "Notes/tmp"
        new.write_text(_same_size(text), encoding="utf-8")
        os.utime(new, ns=(st.st_atime_ns, st.st_mtime_ns))
        os.replace(new, a)
    elif change == "touched":
        os.utime(a)
    elif change == "shrunk":
        a.write_text("# A\n\n## One\nalpha body\n", encoding="utf-8")
    elif change == "emptied":
        a.write_text("", encoding="utf-8")
    elif change == "added":
        (tree / "Notes/new.md").write_text("## New\nnew body\n", encoding="utf-8")
    elif change == "renamed":
        a.rename(tree / "Notes/z.md")
    elif change == "deleted":
        a.unlink()
    elif change == "empty-deleted":
        (tree / "Notes/empty.md").unlink()
    _settle(tree)
    reads.clear()
    sync_knowledge_index(store, tree)
    assert reads == read
    assert _equals_a_full_sync(store, tree)
    known = set(store.indexed_file_stamps())
    assert known == {p for p in known if (tree / p).exists() or p.startswith(".context/")}
    reads.clear()
    sync_knowledge_index(store, tree)
    assert reads == []


def test_a_file_changed_within_the_clock_granularity_of_its_index_is_read_again(tree, reads):
    """Its second change can leave every stat field as it was."""
    ks.time = time                                      # the files were written just now
    store = _store()
    sync_knowledge_index(store, tree)
    reads.clear()
    sync_knowledge_index(store, tree)
    assert "a.md" in reads and "b.md" in reads


@pytest.mark.parametrize("how", ["repair", "nuclear-repair", "migrate", "fresh-index"])
def test_a_rebuilt_index_is_followed_by_a_full_read(tree, reads, how):
    store = _store()
    sync_knowledge_index(store, tree)
    if how == "repair":
        store.repair_fts_index()
    elif how == "nuclear-repair":
        real, failed = store._conn, []

        class Conn:                                     # the in-place rebuild cannot read it
            def execute(self, sql, *a):
                if "'rebuild'" in sql and not failed:
                    failed.append(1)
                    raise sqlite3.DatabaseError("database disk image is malformed")
                return real.execute(sql, *a)

            def __getattr__(self, name):
                return getattr(real, name)
        store._conn = Conn()
        store.repair_fts_index()
        store._conn = real
        assert failed
    elif how == "migrate":
        store._conn.execute("DROP TABLE knowledge_fts")
        store._conn.execute("CREATE VIRTUAL TABLE knowledge_fts USING fts5(content, "
                            "content=knowledge_chunks, content_rowid=id)")
        store.ensure_tables()
    else:
        store._conn.execute("DELETE FROM knowledge_chunks_index_state")
        store.ensure_tables()
    reads.clear()
    sync_knowledge_index(store, tree)
    assert {"a.md", "b.md", "c.md", "facts.md", "EVOLUTION-archive.md"} <= set(reads)
    assert _equals_a_full_sync(store, tree)


def test_a_new_chunking_version_reads_every_file(tree, reads, monkeypatch):
    store = _store()
    sync_knowledge_index(store, tree)
    monkeypatch.setattr(ks, "CHUNKING_VERSION", ks.CHUNKING_VERSION + 1)
    reads.clear()
    sync_knowledge_index(store, tree)
    assert {"a.md", "b.md", "facts.md"} <= set(reads)


@pytest.mark.parametrize("harm", [
    "DELETE FROM knowledge_chunks WHERE source_file='Notes/a.md'",
    "DELETE FROM knowledge_chunks WHERE source_file='Notes/a.md' AND chunk_index=1",
    "UPDATE knowledge_chunks SET content_hash='x' WHERE source_file='Notes/a.md' AND chunk_index=0",
])
def test_rows_changed_by_any_other_writer_are_read_again(tree, reads, harm):
    store = _store()
    sync_knowledge_index(store, tree)
    store._conn.execute(harm)
    store._conn.commit()
    store.repair_fts_index = None
    reads.clear()
    sync_knowledge_index(store, tree)
    assert reads == ["a.md"]


def test_chunks_dropped_with_their_table_are_read_again(tree, reads):
    """DROP TABLE runs no trigger: the stored count tells."""
    store = _store()
    sync_knowledge_index(store, tree)
    store._conn.execute("DROP TABLE knowledge_chunks")
    store._conn.execute("DROP TABLE knowledge_fts")
    store.ensure_tables()
    reads.clear()
    sync_knowledge_index(store, tree)
    assert "a.md" in reads and _equals_a_full_sync(store, tree)


def test_a_file_whose_write_fails_is_neither_half_indexed_nor_recorded(tree, monkeypatch):
    store = _store()
    real, calls = KnowledgeStore.upsert_chunk, []

    def failing(self, **kw):
        if kw["source_file"] == "Notes/a.md":
            calls.append(kw["chunk_index"])
            if len(calls) == 2:
                raise sqlite3.OperationalError("disk I/O error")
        return real(self, **kw)
    monkeypatch.setattr(KnowledgeStore, "upsert_chunk", failing)
    with pytest.raises(sqlite3.OperationalError):
        sync_knowledge_index(store, tree)
    assert calls == [0, 1]
    assert "Notes/a.md" not in store.get_indexed_files() | set(store.indexed_file_stamps())
    monkeypatch.undo()
    sync_knowledge_index(store, tree)
    assert _equals_a_full_sync(store, tree)


def test_mounts_keep_their_chunks_and_a_deadline_still_defers(tree, reads):
    store = _store()
    ks.index_text_items(store, "mount:m1/", [("x.md", "## H\nmounted body\n")])
    sync_knowledge_index(store, tree)
    reads.clear()
    out = sync_knowledge_index(store, tree, deadline=time.monotonic() - 1)
    assert (out["files_scanned"], out["deferred"]) == (0, 7) and reads == []
    sync_knowledge_index(store, tree)
    assert "mount:m1/x.md" in store.get_indexed_files()


def test_the_one_file_writer_and_the_sync_agree(tree, reads, monkeypatch, tmp_path):
    """``sync_knowledge_file`` (CDF) and the sync write the same rows for a file: neither
    undoes the other's, and an older text it wrote is not taken for the current one."""
    from core.vec_db import open_vec_db
    monkeypatch.setattr("config.get_swarmws", lambda: tmp_path)
    monkeypatch.setattr("config.get_app_data_dir", lambda: tmp_path)
    facts = tree / "Library/facts.md"
    with open_vec_db(tmp_path / "data.db") as conn:
        store = KnowledgeStore(conn)
        store.ensure_tables()
        sync_knowledge_index(store, tree)
        assert ks.sync_knowledge_file(facts)["chunks_added"] == 0
        reads.clear()
        assert sync_knowledge_index(store, tree)["chunks_added"] == 0 and reads == []
        # it read the file before a change the sync then indexed, and commits last
        current = facts.read_text(encoding="utf-8")
        real = ks._cdf_chunks_for_file

        def older(path, source_file, content):
            return [{**c, "content": "older", "content_hash": "older"} for c in real(path, source_file, content)]
        monkeypatch.setattr(ks, "_cdf_chunks_for_file", older)
        ks.sync_knowledge_file(facts)
        monkeypatch.setattr(ks, "_cdf_chunks_for_file", real)
        assert facts.read_text(encoding="utf-8") == current
        sync_knowledge_index(store, tree)
        assert _equals_a_full_sync(store, tree)


def test_an_older_text_cannot_be_committed_under_the_current_files_record(tree, tmp_path, monkeypatch):
    """A second writer holding a text it read before the file's last change (a removed
    secret, say) commits between the sync's look at the rows and its record of the file:
    it must wait, so the record is dropped by its write and the next sync repairs it."""
    db = tmp_path / "k.db"
    store = _store(db)
    sync_knowledge_index(store, tree)
    store._conn.execute("DELETE FROM knowledge_files WHERE source_file='Notes/b.md'")
    store._conn.commit()                                # its rows match, it is read again
    other = KnowledgeStore(sqlite3.connect(str(db), timeout=0))
    real, waited = KnowledgeStore.get_existing_hashes, []

    def older_write():
        other.upsert_chunk("Notes/b.md", 0, "Three", "## Three\nremoved secret", "older")

    def hashes(self, source_file):
        out = real(self, source_file)
        if self is store and source_file == "Notes/b.md":
            try:
                older_write()
            except sqlite3.OperationalError as exc:
                waited.append(str(exc))
        return out
    monkeypatch.setattr(KnowledgeStore, "get_existing_hashes", hashes)
    sync_knowledge_index(store, tree)
    monkeypatch.undo()
    assert waited == ["database is locked"]
    older_write()                                       # its turn, once the sync committed
    sync_knowledge_index(store, tree)
    assert _equals_a_full_sync(store, tree)


@pytest.mark.asyncio
async def test_the_three_chunks_of_each_sync_are_the_days_new_session(tree, monkeypatch):
    """Measured in the field: nearly every sync added 3 chunks. They are real: a session's
    first row of the day changes the day file's frontmatter (its count), the block before
    it (the new block's marker ends it) and adds its own. Nothing is written again."""
    from core.daily_activity_writer import write_daily_activity
    from core.session_hooks import HookContext
    from core.summarization import StructuredSummary

    async def summarize(sid, sentence):
        ctx = HookContext(session_id=sid, agent_id="a", message_count=2,
                          session_start_time="2026-01-01T10:00:00", session_title="A session title")
        await write_daily_activity(StructuredSummary(
            session_title=f"Work of {sid}", summary_sentence=sentence, enriched=True), ctx, tree.parent)
        _settle(tree)
    store = _store()
    for sid in ("sess-1", "sess-2"):
        await summarize(sid, "first words")
        sync_knowledge_index(store, tree)
    await summarize("sess-3", "first words")
    assert sync_knowledge_index(store, tree)["chunks_added"] == 3
    assert sync_knowledge_index(store, tree)["chunks_added"] == 0
    await summarize("sess-3", "more words")                 # the newest session goes on
    assert sync_knowledge_index(store, tree)["chunks_added"] == 1
    assert sync_knowledge_index(store, tree)["chunks_added"] == 0


def test_the_chunking_version_names_what_the_chunker_does(tree):
    """The chunks of a fixed corpus, by hash. Red: the chunker changed, so raise
    ``CHUNKING_VERSION`` (files already indexed are read again) and set the new hash."""
    store = _store()
    sync_knowledge_index(store, tree)
    digest = int.from_bytes(hashlib.sha256(repr(_rows(store)).encode()).digest()[:6], "big")
    assert (ks.CHUNKING_VERSION, digest) == (1, 98154573933627)
