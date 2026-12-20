"""core.preserve: what a save keeps, that a restore puts it back, and its limits.

Real files and real git repositories under tmp_path; nothing is mocked except the
store's limits. Invariants:
  - a file save copies the bytes; a restore writes them back and keeps the current
    content as a new entry first (so a restore can be undone); the same bytes saved
    twice make one entry;
  - a git save keeps the whole repository's uncommitted state (unstaged, staged and
    untracked files) at refs/swarm-preserved/<id> without touching the index, the
    working tree or the shared stash list; a restore brings back every file after
    reset --hard + clean -fd and refuses to overwrite a file changed since, unless
    --force (which saves the current state first); an empty index (a
    `clone --no-checkout`, `rm -r --cached .`) is saved too, never a failure;
  - a stash save keeps every entry's commit; a restore stores the dropped ones back;
  - limits, a repository without a commit and a merge conflict raise PreserveError;
  - prune removes old entries and their git refs.
"""
from __future__ import annotations

import os
import subprocess
import time

import pytest

from core import preserve


@pytest.fixture(autouse=True)
def _store(tmp_path, monkeypatch):
    monkeypatch.setenv("SWARM_PRESERVE_DIR", str(tmp_path / "store"))
    for k, v in {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
                 "GIT_COMMITTER_EMAIL": "t@t"}.items():
        monkeypatch.setenv(k, v)


def _g(repo, *a) -> str:
    return subprocess.run(["git", "-C", str(repo), "-c", "core.hooksPath=/dev/null", *a],
                          check=True, capture_output=True, text=True).stdout


@pytest.fixture
def repo(tmp_path):
    r = tmp_path / "repo"
    subprocess.run(["git", "init", "-q", "-b", "main", str(r)], check=True)
    (r / "t.txt").write_text("base\n")
    (r / "gone.txt").write_text("will be deleted\n")
    _g(r, "add", "-A")
    _g(r, "commit", "-qm", "init")
    return r


def _dirty(r):
    (r / "t.txt").write_text("unstaged edit\n")
    (r / "s.txt").write_text("staged new\n")
    _g(r, "add", "s.txt")
    (r / "u.txt").write_text("untracked\n")
    os.unlink(r / "gone.txt")


# ── files ────────────────────────────────────────────────────────────────────
def test_file_save_and_restore_keeps_the_current_content_first(tmp_path):
    f = tmp_path / "doc.md"
    f.write_text("original\n")
    e = preserve.preserve_file(f, why="t")
    f.write_text("overwritten\n")
    out = preserve.restore(e.id)
    assert f.read_text() == "original\n"
    assert "saved the current" in out
    # the overwritten content is itself an entry: the restore can be undone
    later = [m for m in preserve.list_entries() if m["id"] != e.id]
    assert len(later) == 1
    preserve.restore(later[0]["id"])
    assert f.read_text() == "overwritten\n"


def test_same_bytes_make_one_entry(tmp_path):
    f = tmp_path / "doc.md"
    f.write_text("x\n")
    a = preserve.preserve_file(f)
    b = preserve.preserve_file(f)
    assert a.id == b.id and len(preserve.list_entries()) == 1
    f.write_text("y\n")
    assert preserve.preserve_file(f).id != a.id


def test_restore_recreates_a_deleted_file(tmp_path):
    f = tmp_path / "sub" / "doc.md"
    f.parent.mkdir()
    f.write_text("keep\n")
    e = preserve.preserve_file(f)
    f.unlink()
    preserve.restore(e.id)
    assert f.read_text() == "keep\n"


def test_file_limits_raise(tmp_path, monkeypatch):
    f = tmp_path / "big.bin"
    f.write_bytes(b"0" * 100)
    monkeypatch.setattr(preserve, "MAX_FILE_BYTES", 10)
    with pytest.raises(preserve.PreserveError, match="limit"):
        preserve.preserve_file(f)
    monkeypatch.setattr(preserve, "MAX_FILE_BYTES", 1000)
    monkeypatch.setattr(preserve, "MAX_STORE_BYTES", 50)
    with pytest.raises(preserve.PreserveError, match="whole preserve store"):
        preserve.preserve_file(f)
    with pytest.raises(preserve.PreserveError):
        preserve.preserve_file(tmp_path / "missing")
    with pytest.raises(preserve.PreserveError):
        preserve.preserve_file(tmp_path)


def test_a_full_store_drops_the_oldest_copies_and_keeps_saving(tmp_path, monkeypatch):
    """Over MAX_STORE_BYTES the oldest copies go: the newest overwrite is still saved."""
    monkeypatch.setattr(preserve, "MAX_STORE_BYTES", 250)
    f = tmp_path / "doc.md"
    ids = []
    for i in range(5):
        f.write_bytes(bytes([65 + i]) * 100)
        ids.append(preserve.preserve_file(f).id)
    kept = [m["id"] for m in preserve.list_entries()]
    assert kept == ids[-2:]
    preserve.restore(ids[-1])
    assert f.read_bytes() == b"E" * 100


def test_copies_of_one_file_are_capped(tmp_path, monkeypatch):
    monkeypatch.setattr(preserve, "MAX_COPIES_PER_FILE", 3)
    f, g = tmp_path / "f.md", tmp_path / "g.md"
    g.write_text("g")
    gid = preserve.preserve_file(g).id
    ids = []
    for i in range(5):
        f.write_text(str(i))
        ids.append(preserve.preserve_file(f).id)
    assert [m["id"] for m in preserve.list_entries()] == [gid] + ids[-3:]


def test_a_restore_is_never_pruned_away(tmp_path, monkeypatch):
    """At the entry cap, the save a restore makes of the current file must not prune
    the very entry being restored."""
    monkeypatch.setattr(preserve, "MAX_ENTRIES", 1)
    f = tmp_path / "doc.md"
    f.write_text("old\n")
    e = preserve.preserve_file(f)
    f.write_text("new\n")
    preserve.restore(e.id)
    assert f.read_text() == "old\n"


def test_a_save_lists_the_store_once(tmp_path, monkeypatch):
    f = tmp_path / "doc.md"
    f.write_text("a")
    preserve.preserve_file(f)
    calls = []
    real = preserve.list_entries
    monkeypatch.setattr(preserve, "list_entries", lambda: calls.append(1) or real())
    f.write_text("b")
    preserve.preserve_file(f)
    assert len(calls) == 1


def test_a_failed_restore_leaves_no_temporary_copy(tmp_path, monkeypatch):
    f = tmp_path / "doc.md"
    f.write_text("old\n")
    e = preserve.preserve_file(f)
    f.write_text("new\n")

    real_replace = os.replace

    def refuse(src, dst):          # only the final move onto the person's file fails
        if os.fspath(dst) == str(f):
            raise PermissionError(13, "denied")
        return real_replace(src, dst)
    monkeypatch.setattr(preserve.os, "replace", refuse)
    with pytest.raises(preserve.PreserveError, match="denied"):
        preserve.restore(e.id)
    assert [p.name for p in tmp_path.iterdir() if ".swarm-restore-" in p.name] == []
    assert f.read_text() == "new\n"


def test_a_restore_whose_copy_fails_leaves_no_temporary_copy(tmp_path, monkeypatch):
    f = tmp_path / "doc.md"
    f.write_text("old\n")
    e = preserve.preserve_file(f)
    f.write_text("new\n")
    real_copy = preserve.shutil.copyfile

    def half_copy(src, dst):       # the disk fills up halfway through the restore copy
        if ".swarm-restore-" in os.fspath(dst):
            with open(dst, "wb") as fh:
                fh.write(b"ol")
            raise OSError(28, "No space left on device")
        return real_copy(src, dst)
    monkeypatch.setattr(preserve.shutil, "copyfile", half_copy)
    with pytest.raises(preserve.PreserveError, match="space"):
        preserve.restore(e.id)
    assert [p.name for p in tmp_path.iterdir() if ".swarm-restore-" in p.name] == []
    assert f.read_text() == "new\n"


def test_cli_restore_and_unknown_id(tmp_path, capsys):
    f = tmp_path / "doc.md"
    f.write_text("a\n")
    e = preserve.preserve_file(f)
    f.write_text("b\n")
    assert preserve.main(["restore", e.id]) == 0
    assert f.read_text() == "a\n"
    assert preserve.main(["restore", "nope"]) == 1
    f.write_text("c\n")
    assert preserve.main(["restore", e.id + "."]) == 0      # copied with its full stop
    assert f.read_text() == "a\n"
    assert preserve.main(["list"]) == 0
    assert e.id in capsys.readouterr().out


# ── git: the whole repository's uncommitted state ────────────────────────────
def test_git_save_touches_nothing_and_restores_everything(repo):
    _dirty(repo)
    before_status = _g(repo, "status", "--porcelain")
    e = preserve.preserve_git_worktree(str(repo), why="t")
    assert e is not None and e.refs == [preserve.REF_PREFIX + e.id]
    assert _g(repo, "status", "--porcelain") == before_status      # index + tree untouched
    assert _g(repo, "stash", "list") == ""                          # shared list untouched
    assert _g(repo, "rev-parse", e.refs[0]).strip() == e.detail["commit"]
    # git's own stash tooling reads it, untracked part included
    assert set(_g(repo, "stash", "show", "--include-untracked", "--name-only",
                  e.refs[0]).split()) == {"t.txt", "s.txt", "u.txt", "gone.txt"}
    _g(repo, "reset", "-q", "--hard")
    _g(repo, "clean", "-qfd")
    preserve.restore(e.id)
    assert (repo / "t.txt").read_text() == "unstaged edit\n"
    assert (repo / "s.txt").read_text() == "staged new\n"
    assert (repo / "u.txt").read_text() == "untracked\n"
    assert not (repo / "gone.txt").exists()


def test_git_save_after_a_partial_discard(repo):
    """`git checkout -- t.txt` reverts one file; restoring the whole save fixes that
    file and leaves the ones that still hold the saved content alone."""
    _dirty(repo)
    e = preserve.preserve_git_worktree(str(repo))
    _g(repo, "checkout", "--", "t.txt")
    out = preserve.restore(e.id)
    assert (repo / "t.txt").read_text() == "unstaged edit\n"
    assert "already matched" in out


def test_git_restore_refuses_a_file_changed_since_unless_forced(repo):
    _dirty(repo)
    e = preserve.preserve_git_worktree(str(repo))
    _g(repo, "reset", "-q", "--hard")
    (repo / "t.txt").write_text("newer work\n")
    out = preserve.restore(e.id)
    assert out.startswith("not restored") and (repo / "t.txt").read_text() == "newer work\n"
    out = preserve.restore(e.id, force=True)
    assert (repo / "t.txt").read_text() == "unstaged edit\n"
    assert "saved the current state" in out
    newer = [m for m in preserve.list_entries() if m["id"] != e.id][-1]
    assert _g(repo, "show", f"{newer['commit']}:t.txt") == "newer work\n"


def test_git_save_of_a_clean_repo_makes_nothing(repo):
    assert preserve.preserve_git_worktree(str(repo)) is None
    assert _g(repo, "for-each-ref", preserve.REF_PREFIX) == ""


def test_git_save_of_a_no_checkout_clone_does_not_raise(tmp_path, repo):
    """`git clone --no-checkout` (what a review tool may make before its own
    `reset --hard`) leaves an empty index and an empty work tree: the save must not fail on it, or
    the discard is refused although nothing would be lost."""
    clone = tmp_path / "clone"
    subprocess.run(["git", "clone", "-q", "--no-checkout", str(repo), str(clone)],
                   check=True)
    e = preserve.preserve_git_worktree(str(clone), why="t")
    assert e is not None                       # differs from HEAD: every file is absent
    assert _g(clone, "rev-parse", e.refs[0]).strip() == e.detail["commit"]
    assert _g(clone, "ls-tree", "-r", "--name-only", e.detail["commit"]) == ""
    assert _g(clone, "status", "--porcelain") == "D  gone.txt\nD  t.txt\n"   # untouched


def test_git_save_of_an_emptied_index_keeps_the_files(tmp_path, repo):
    """After `git rm -r --cached .` every file is untracked: the save (asked from a
    subdirectory) still keeps them, edits included, from the whole work tree."""
    (repo / "sub").mkdir()
    (repo / "sub" / "a.txt").write_text("a\n")
    _g(repo, "add", "sub")
    _g(repo, "commit", "-qm", "sub")
    _g(repo, "rm", "-q", "-r", "--cached", ".")
    (repo / "t.txt").write_text("edited after rm --cached\n")
    e = preserve.preserve_git_worktree(str(repo / "sub"))
    assert e is not None and e.detail["untracked"] == 3
    assert _g(repo, "show", f"{e.detail['commit']}^3:t.txt") == "edited after rm --cached\n"
    assert _g(repo, "show", f"{e.detail['commit']}^3:sub/a.txt") == "a\n"


def test_git_save_refusals(tmp_path, repo, monkeypatch):
    empty = tmp_path / "empty"
    subprocess.run(["git", "init", "-q", str(empty)], check=True)
    (empty / "f").write_text("x")
    with pytest.raises(preserve.PreserveError, match="no commit"):
        preserve.preserve_git_worktree(str(empty))
    with pytest.raises(preserve.PreserveError):
        preserve.preserve_git_worktree(str(tmp_path / "not-a-repo-dir"))
    (repo / "big.bin").write_bytes(b"0" * 100)
    monkeypatch.setattr(preserve, "MAX_UNTRACKED_BYTES", 10)
    with pytest.raises(preserve.PreserveError, match="limit"):
        preserve.preserve_git_worktree(str(repo))


def test_git_save_refuses_when_submodules_recurse(repo):
    (repo / ".gitmodules").write_text('[submodule "x"]\n\tpath = x\n\turl = ./x\n')
    _g(repo, "add", ".gitmodules")
    _g(repo, "commit", "-qm", "sm")
    # a length of its own: an edit of the same size within the commit's second is one git
    # may not see (racy timestamps), and the save then finds nothing to keep
    (repo / "t.txt").write_text("an edit of another length\n")
    assert preserve.preserve_git_worktree(str(repo)) is not None
    _g(repo, "config", "submodule.recurse", "true")
    with pytest.raises(preserve.PreserveError, match="submodule"):
        preserve.preserve_git_worktree(str(repo))


def test_git_save_of_a_merge_conflict_raises(repo):
    _g(repo, "checkout", "-qb", "other")
    (repo / "t.txt").write_text("other\n")
    _g(repo, "commit", "-qam", "o")
    _g(repo, "checkout", "-q", "main")
    (repo / "t.txt").write_text("main\n")
    _g(repo, "commit", "-qam", "m")
    subprocess.run(["git", "-C", str(repo), "merge", "-q", "other"], capture_output=True)
    with pytest.raises(preserve.PreserveError, match="write-tree"):
        preserve.preserve_git_worktree(str(repo))


# ── git: stash entries ───────────────────────────────────────────────────────
def test_stash_save_and_restore(repo):
    assert preserve.preserve_git_stashes(str(repo)) is None
    (repo / "t.txt").write_text("one\n")
    _g(repo, "stash", "push", "-qm", "one")
    (repo / "t.txt").write_text("two\n")
    _g(repo, "stash", "push", "-qm", "two")
    shas = _g(repo, "stash", "list", "--format=%H").split()
    e = preserve.preserve_git_stashes(str(repo))
    assert [_g(repo, "rev-parse", r).strip() for r in e.refs] == shas
    _g(repo, "stash", "drop", "-q")
    preserve.restore(e.id)
    assert _g(repo, "stash", "list", "--format=%H").split() == shas
    _g(repo, "stash", "clear")
    preserve.restore(e.id)
    assert _g(repo, "stash", "list", "--format=%H").split() == shas


# ── prune ────────────────────────────────────────────────────────────────────
def test_prune_removes_old_entries_and_their_refs(repo, tmp_path):
    _dirty(repo)
    e = preserve.preserve_git_worktree(str(repo))
    f = tmp_path / "x.md"
    f.write_text("x")
    fe = preserve.preserve_file(f)
    removed = preserve.prune(now=time.time() + (preserve.MAX_AGE_DAYS + 1) * 86400)
    assert set(removed) == {e.id, fe.id}
    assert _g(repo, "for-each-ref", preserve.REF_PREFIX) == ""
    assert preserve.list_entries() == []


def test_prune_keeps_the_newest_past_the_count(tmp_path, monkeypatch):
    monkeypatch.setattr(preserve, "MAX_ENTRIES", 2)
    f = tmp_path / "x.md"
    ids = []
    for i in range(4):
        f.write_text(str(i))
        ids.append(preserve.preserve_file(f).id)
    assert [m["id"] for m in preserve.list_entries()] == ids[-2:]
