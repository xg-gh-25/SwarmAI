"""A code-kind Library mount also makes its documentation recallable.

A mount judged ``code`` (a repo marker such as ``.git``) gets a symbol graph; its
README and docs/*.md are chunked into the same shared Knowledge FTS5 a docs mount
uses, under the mount's own ``mount:<id>/`` keys, so the library recall leg returns
them as that mount's hits. Re-index prunes a deleted file's chunks, and unmount,
disable and a kind switch clear them. A docs mount is unchanged.
"""

from __future__ import annotations

import os
import sqlite3
import subprocess
import time
from pathlib import Path

import pytest

import core.library_mounts as lm
import core.vec_db as vdb
from core.knowledge_store import KnowledgeStore
from core.library_mounts import LibraryMounts, index_code_mount, index_docs_mount, judge_mount_kind
from core.recall_multi import _recall_library
from core.vec_db import open_vec_db

README_WORD = "quokkafjord"      # appears only in the README
GUIDE_WORD = "marmotlantern"     # appears only in docs/guide.md
SKIPPED_WORD = "zebrawidget"     # appears only in files the index must skip


@pytest.fixture
def store(tmp_path, monkeypatch) -> LibraryMounts:
    monkeypatch.setattr(vdb, "_DEFAULT_DB_PATH", tmp_path / "recall.db", raising=False)
    monkeypatch.setattr(lm, "_mounts_dir", lambda: tmp_path / "mounts")
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    s = LibraryMounts(conn)
    s.ensure_table()
    yield s
    for mid in list(lm._mount_graph_cache):
        lm._invalidate_mount_graph(mid)


def _repo(root: Path) -> Path:
    d = root / "tidepool-tools"
    d.mkdir()
    subprocess.run(["git", "init", "-q", str(d)], check=True)
    (d / "README.md").write_text(
        f"# Tidepool tools\n\nInstall with the {README_WORD} installer, then run it.\n")
    (d / "docs").mkdir()
    (d / "docs" / "guide.md").write_text(f"# Guide\n\nChange the {GUIDE_WORD} setting.\n")
    (d / "tide.py").write_text("def measure_tide(level):\n    return level * 2\n")
    for skipped in ("node_modules/dep/README.md", "build/notes.md", "dist/x.txt",
                    ".venv/lib/readme.rst", "generated/api.md"):
        f = d / skipped
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(f"# Skipped\n\n{SKIPPED_WORD} text\n")
    (d / ".gitignore").write_text("generated/\n")
    (d / "fixture.txt").write_text(f"{SKIPPED_WORD} " * 300_000)   # over the size limit
    (d / "slides.html").write_text(f"<html><body><p>{SKIPPED_WORD} slide</p></body></html>")
    # written an hour ago: an index stamped now finds the source unchanged since
    old = time.time() - 3600
    for p in [d, *d.rglob("*")]:
        os.utime(p, (old, old), follow_symlinks=False)
    return d


def _mount_keys(mid: str) -> set[str]:
    with open_vec_db() as conn:
        ks = KnowledgeStore(conn)
        ks.ensure_tables()
        return {k for k in ks.get_indexed_files() if k.startswith(f"mount:{mid}/")}


def _hits(word: str) -> list[str]:
    hits, _ = _recall_library(word)
    return [h["source"] for h in hits]


def test_a_code_mount_indexes_its_readme_and_recall_returns_it(tmp_path, store):
    repo = _repo(tmp_path)
    assert judge_mount_kind(str(repo)) == "code"
    mid = store.add_mount(scope="GLOBAL", path=str(repo), kind="code")
    out = index_code_mount(store, mid)
    assert out["status"] == "indexed" and out["symbols"] > 0 and out["chunks"] > 0
    row = store.get_mount(mid)
    assert row["kind"] == "code" and row["last_synced"] is not None
    assert row["index_version"] == lm.CODE_INDEX_VERSION
    assert (tmp_path / "mounts" / mid / "code_intel.db").exists()   # the symbol graph is still built
    assert f"mount:{mid}/README.md" in _hits(README_WORD)
    assert f"mount:{mid}/docs/guide.md" in _hits(GUIDE_WORD)


def test_vendored_build_ignored_big_and_non_doc_files_are_not_indexed(tmp_path, store):
    repo = _repo(tmp_path)
    mid = store.add_mount(scope="GLOBAL", path=str(repo), kind="code")
    index_code_mount(store, mid)
    assert _mount_keys(mid) == {f"mount:{mid}/README.md", f"mount:{mid}/docs/guide.md"}
    assert _hits(SKIPPED_WORD) == []


def test_a_symlink_out_of_the_repo_is_not_read(tmp_path, store):
    repo = _repo(tmp_path)
    secret = tmp_path / "outside.md"
    secret.write_text(f"# Private\n\n{SKIPPED_WORD}\n")
    (repo / "linked.md").symlink_to(secret)
    mid = store.add_mount(scope="GLOBAL", path=str(repo), kind="code")
    index_code_mount(store, mid)
    assert f"mount:{mid}/linked.md" not in _mount_keys(mid)


def test_a_symlink_to_an_ignored_file_inside_the_repo_is_not_read(tmp_path, store):
    repo = _repo(tmp_path)
    (repo / ".gitignore").write_text("generated/\n.env\n")
    (repo / ".env").write_text(f"TOKEN={SKIPPED_WORD}\n")
    (repo / "docs" / "setup.md").symlink_to("../.env")
    (repo / "config.md").symlink_to(".git/config")
    mid = store.add_mount(scope="GLOBAL", path=str(repo), kind="code")
    index_code_mount(store, mid)
    assert _mount_keys(mid) == {f"mount:{mid}/README.md", f"mount:{mid}/docs/guide.md"}


def test_when_git_cannot_answer_nothing_new_is_read_and_nothing_is_pruned(tmp_path, store, monkeypatch):
    repo = _repo(tmp_path)
    fresh = store.add_mount(scope="GLOBAL", path=str(repo), kind="code")
    done = store.add_mount(scope="OTHER", path=str(repo), kind="code")
    index_code_mount(store, done)
    before = _mount_keys(done)
    assert before

    def no_git(*a, **k):
        raise OSError("git not found")
    monkeypatch.setattr("utils.stdin_file.run_with_stdin_file", no_git)
    out = index_code_mount(store, fresh)
    assert out["status"] == "indexed" and out["symbols"] > 0   # the graph still lands
    assert _mount_keys(fresh) == set()                         # no gitignore answer: nothing read
    assert store.get_mount(fresh)["index_version"] is None     # and retried next sweep
    index_code_mount(store, done)
    assert _mount_keys(done) == before                         # what stood is not pruned
    assert store.get_mount(done)["index_version"] is None


def test_a_submodule_or_nested_repo_is_not_descended(tmp_path, store):
    repo = _repo(tmp_path)
    sub = repo / "vendor-lib"
    sub.mkdir()
    (sub / ".git").write_text("gitdir: ../.git/modules/vendor-lib\n")   # how a submodule looks
    (sub / "README.md").write_text(f"# Sub\n\n{SKIPPED_WORD}\n")
    mid = store.add_mount(scope="GLOBAL", path=str(repo), kind="code")
    index_code_mount(store, mid)
    assert _mount_keys(mid) == {f"mount:{mid}/README.md", f"mount:{mid}/docs/guide.md"}


def test_a_mount_inside_a_repo_honors_that_repos_gitignore(tmp_path, store):
    mono = tmp_path / "mono"
    mono.mkdir()
    subprocess.run(["git", "init", "-q", str(mono)], check=True)
    (mono / ".gitignore").write_text("private/\n")
    pkg = mono / "packages" / "otterkit"
    (pkg / "private").mkdir(parents=True)
    (pkg / "package.json").write_text("{}\n")
    (pkg / "README.md").write_text(f"# Otterkit\n\n{README_WORD}\n")
    (pkg / "private" / "notes.md").write_text(f"# Notes\n\n{SKIPPED_WORD}\n")
    assert judge_mount_kind(str(pkg)) == "code"
    mid = store.add_mount(scope="GLOBAL", path=str(pkg), kind="code")
    index_code_mount(store, mid)
    assert _mount_keys(mid) == {f"mount:{mid}/README.md"}


def test_the_cap_counts_files_left_after_gitignore(tmp_path, store, monkeypatch):
    repo = _repo(tmp_path)
    (repo / ".gitignore").write_text("generated/\n0data/\n")
    (repo / "0data").mkdir()
    for i in range(3):
        (repo / "0data" / f"{i}.md").write_text(f"# {i}\n\nignored data\n")
    monkeypatch.setattr(lm, "_DOCS_SCAN_CAP", 1)
    mid = store.add_mount(scope="GLOBAL", path=str(repo), kind="code")
    index_code_mount(store, mid)
    assert _mount_keys(mid) == {f"mount:{mid}/README.md"}


def test_a_vendored_dir_is_never_descended(tmp_path, store, monkeypatch):
    repo = _repo(tmp_path)
    seen: list[str] = []
    real = lm._not_content

    def spy(name):
        seen.append(name)
        return real(name)
    monkeypatch.setattr(lm, "_not_content", spy)
    list(lm._code_doc_items(repo))
    assert "README.md" in seen
    (repo / "node_modules" / "dep" / "deep.md").write_text("x")
    seen.clear()
    list(lm._code_doc_items(repo))
    assert "deep.md" not in seen


@pytest.mark.parametrize("change", ["disable", "unmount", "disable-enable"])
def test_a_disable_or_unmount_while_indexing_leaves_no_chunk(tmp_path, store, monkeypatch, change):
    repo = _repo(tmp_path)
    mid = store.add_mount(scope="GLOBAL", path=str(repo), kind="code")
    real = lm._code_doc_items

    def racing(src):
        # the person disables or unmounts it while the index reads the files
        if change == "unmount":
            store.delete_mount(mid)
        else:
            store.set_enabled(mid, False)
            if change == "disable-enable":
                store.set_enabled(mid, True)
        yield from real(src)
    monkeypatch.setattr(lm, "_code_doc_items", racing)
    out = index_code_mount(store, mid)
    assert out["status"] == ("unmounted" if change == "unmount" else "disabled")
    assert _mount_keys(mid) == set()
    if change != "unmount":
        row = store.get_mount(mid)          # reads never indexed: an enabled one is rebuilt
        assert row["last_synced"] is None and row["index_version"] is None


def test_a_code_row_left_with_a_docs_version_is_reindexed(tmp_path, store, monkeypatch):
    repo = _repo(tmp_path)
    mid = store.add_mount(scope="GLOBAL", path=str(repo), kind="code")
    index_code_mount(store, mid)
    # switched from docs to code before set_kind cleared the version
    store._conn.execute("UPDATE library_mounts SET index_version = ? WHERE id = ?",
                        (lm.DOCS_INDEX_VERSION, mid))
    spawned: list = []
    import core.code_intel.build as build
    monkeypatch.setattr(build, "spawn_child", lambda args: spawned.append(args))
    lm.refresh_all_mounts(store, reindex=True)
    assert spawned == [["-m", "core.library_mounts", "index-code", mid]]


def test_a_failed_documentation_pass_after_a_good_one_is_retried(tmp_path, store, monkeypatch):
    repo = _repo(tmp_path)
    mid = store.add_mount(scope="GLOBAL", path=str(repo), kind="code")
    index_code_mount(store, mid)
    assert store.get_mount(mid)["index_version"] == lm.CODE_INDEX_VERSION

    def broken(*a, **k):
        raise sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(vdb, "open_vec_db", broken)
    index_code_mount(store, mid)
    assert store.get_mount(mid)["index_version"] is None


def test_reindex_after_deleting_the_readme_removes_its_chunks(tmp_path, store):
    repo = _repo(tmp_path)
    mid = store.add_mount(scope="GLOBAL", path=str(repo), kind="code")
    index_code_mount(store, mid)
    (repo / "README.md").unlink()
    index_code_mount(store, mid)
    assert _mount_keys(mid) == {f"mount:{mid}/docs/guide.md"}
    assert _hits(README_WORD) == []


def test_unmount_removes_the_chunks(tmp_path, store):
    repo = _repo(tmp_path)
    mid = store.add_mount(scope="GLOBAL", path=str(repo), kind="code")
    index_code_mount(store, mid)
    assert _mount_keys(mid)
    assert store.delete_mount(mid) is True
    assert _mount_keys(mid) == set()
    assert _hits(README_WORD) == []


@pytest.mark.parametrize("kind", ["code", "docs"])
def test_disable_removes_the_chunks_and_reenable_reindexes(tmp_path, store, monkeypatch, kind):
    repo = _repo(tmp_path)
    mid = store.add_mount(scope="GLOBAL", path=str(repo), kind=kind)
    (index_code_mount if kind == "code" else index_docs_mount)(store, mid)
    assert _mount_keys(mid)
    store.set_enabled(mid, False)
    assert _mount_keys(mid) == set() and _hits(README_WORD) == []
    row = store.get_mount(mid)
    assert row["last_synced"] is None and row["indexed_empty_at"] is None
    spawned: list = []
    import core.code_intel.build as build
    monkeypatch.setattr(build, "spawn_child", lambda args: spawned.append(args))
    monkeypatch.setattr(lm, "_judge_kind", lambda path: kind)
    lm.refresh_all_mounts(store, reindex=True)
    assert spawned == []                                   # disabled: left alone
    store.set_enabled(mid, True)
    lm.refresh_all_mounts(store, reindex=True)
    assert spawned == [["-m", "core.library_mounts", f"index-{kind}", mid]]


def test_a_code_mount_indexed_before_this_version_is_reindexed_once(tmp_path, store, monkeypatch):
    repo = _repo(tmp_path)
    mid = store.add_mount(scope="GLOBAL", path=str(repo), kind="code")
    index_code_mount(store, mid)
    spawned: list = []
    import core.code_intel.build as build
    monkeypatch.setattr(build, "spawn_child", lambda args: spawned.append(args))
    lm.refresh_all_mounts(store, reindex=True)
    assert spawned == []                                   # current: nothing to do
    store._conn.execute("UPDATE library_mounts SET index_version = NULL WHERE id = ?", (mid,))
    lm.refresh_all_mounts(store, reindex=True)
    assert spawned == [["-m", "core.library_mounts", "index-code", mid]]


def test_a_store_that_cannot_be_written_keeps_the_graph_and_is_retried(tmp_path, store, monkeypatch):
    repo = _repo(tmp_path)
    mid = store.add_mount(scope="GLOBAL", path=str(repo), kind="code")

    def broken(*a, **k):
        raise sqlite3.OperationalError("disk I/O error")
    monkeypatch.setattr(vdb, "open_vec_db", broken)
    out = index_code_mount(store, mid)
    assert out["status"] == "indexed" and out["symbols"] > 0 and out["chunks"] == 0
    assert store.get_mount(mid)["index_version"] is None   # the next sweep tries again


def test_a_switch_from_code_to_docs_clears_the_chunks_and_the_version(tmp_path, store, monkeypatch):
    repo = _repo(tmp_path)
    mid = store.add_mount(scope="GLOBAL", path=str(repo), kind="code")
    index_code_mount(store, mid)
    import shutil
    shutil.rmtree(repo / ".git")                           # no repo marker left: docs
    import core.code_intel.build as build
    calls: list = []
    monkeypatch.setattr(build, "spawn_child", lambda args: calls.append(args))
    lm.refresh_all_mounts(store, reindex=True)
    row = store.get_mount(mid)
    assert row["kind"] == "docs" and row["index_version"] is None
    assert _mount_keys(mid) == set()
    assert calls == [["-m", "core.library_mounts", "index-docs", mid]]


def test_a_docs_mount_still_reads_every_text_file(tmp_path, store):
    d = tmp_path / "notes"
    d.mkdir()
    (d / "plan.md").write_text(f"# Plan\n\n{README_WORD}\n")
    (d / "script.py").write_text(f"# {GUIDE_WORD}\nprint(1)\n")
    (d / "deck.html").write_text(f"<html><body><p>{SKIPPED_WORD} slide</p></body></html>")
    (d / "node_modules").mkdir()
    (d / "node_modules" / "x.md").write_text("# x\n\nvendored\n")
    mid = store.add_mount(scope="GLOBAL", path=str(d), kind="docs")
    out = index_docs_mount(store, mid)
    assert out["status"] == "indexed"
    assert _mount_keys(mid) == {f"mount:{mid}/plan.md", f"mount:{mid}/script.py",
                                f"mount:{mid}/deck.html"}
    assert store.get_mount(mid)["index_version"] == lm.DOCS_INDEX_VERSION


def test_a_docs_mount_reads_no_symlink_nor_a_file_under_a_linked_folder(tmp_path, store):
    docs = tmp_path / "notes"
    (docs / "sub").mkdir(parents=True)
    (docs / "real.md").write_text("# Real\n\nordinary notes\n")
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.md").write_text(f"TOKEN={SKIPPED_WORD}\n")
    (docs / "linked.md").symlink_to(outside / "secret.md")
    (docs / "sub" / "far").symlink_to(outside, target_is_directory=True)
    mid = store.add_mount(scope="GLOBAL", path=str(docs), kind="docs")
    index_docs_mount(store, mid)
    assert _mount_keys(mid) == {f"mount:{mid}/real.md"}


@pytest.mark.parametrize("change", ["disable", "unmount", "disable-enable"])
def test_a_docs_mount_disabled_or_unmounted_while_indexing_leaves_no_chunk(tmp_path, store, monkeypatch, change):
    import core.knowledge_store as ks
    docs = tmp_path / "notes"
    docs.mkdir()
    (docs / "a.md").write_text("# A\n\nordinary notes\n")
    mid = store.add_mount(scope="GLOBAL", path=str(docs), kind="docs")
    real = ks.index_text_items

    def racing(kstore, prefix, items):
        out = real(kstore, prefix, items)
        if change == "unmount":
            store.delete_mount(mid)
        else:
            store.set_enabled(mid, False)
            if change == "disable-enable":
                store.set_enabled(mid, True)
        return out
    monkeypatch.setattr(ks, "index_text_items", racing)
    out = index_docs_mount(store, mid)
    assert out["status"] == ("unmounted" if change == "unmount" else "disabled")
    assert _mount_keys(mid) == set()
