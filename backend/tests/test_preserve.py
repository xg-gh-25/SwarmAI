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
    --force (which saves the current state first);
  - the git save is read-only on the repository in every state a discard can meet
    (a missing or empty index, no commit yet, a merge conflict, a linked worktree, a
    detached HEAD, the untracked cache on): it adds objects and its own ref and changes
    no other byte under the repository, and a discard after it is undone by a restore;
  - a save in a merge conflict keeps every version git holds of the conflicted paths, and a
    restore makes them conflicted again, never over a resolution staged since; a repository
    with nothing in it has nothing to save;
  - a stash save keeps every entry's commit; a restore stores the dropped ones back;
  - only what cannot be kept raises PreserveError: not a repository, the untracked
    limit, submodule.recurse;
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
    # in a SwarmAI session `git` is the installed app's shim, which saves (or refuses) the
    # discards these tests run themselves: they are about this module, so git is git
    monkeypatch.setenv("PATH", os.pathsep.join(
        d for d in os.environ.get("PATH", "").split(os.pathsep) if "exec-shims" not in d))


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


def _tree_bytes(root, skip=()) -> dict:
    """Every file under *root* as {relative path: bytes}; a symlink as its target."""
    out = {}
    for d, dirs, files in os.walk(root):
        for name in files:
            full = os.path.join(d, name)
            rel = os.path.relpath(full, root)
            if any(part in rel for part in skip):
                continue
            out[rel] = (os.readlink(full).encode() if os.path.islink(full)
                        else open(full, "rb").read())
    return out


def _work_files(target) -> dict:
    """The work tree a discard changes: every file but git's own."""
    return {k: v for k, v in _tree_bytes(target).items()
            if k != ".git" and not k.startswith(".git" + os.sep)}


# What a save may add under a repository: objects, its own ref (and that ref's log).
_SAVE_ADDS = (os.sep + "objects" + os.sep, "refs" + os.sep + "swarm-preserved")


def _conflict(repo):
    _g(repo, "checkout", "-qb", "other")
    (repo / "t.txt").write_text("other\n")
    _g(repo, "commit", "-qam", "o")
    _g(repo, "checkout", "-q", "main")
    (repo / "t.txt").write_text("main\n")
    _g(repo, "commit", "-qam", "m")
    subprocess.run(["git", "-C", str(repo), "merge", "-q", "other"], capture_output=True)
    (repo / "u.txt").write_text("untracked during the merge\n")


def _state(name, tmp_path, repo):
    """Build one repository state; return (the directory the save is asked for, the
    discard that a save must make undoable)."""
    def reset_clean(d):
        _g(d, "reset", "-q", "--hard")
        _g(d, "clean", "-qfd")
    if name == "dirty":
        _dirty(repo)
        return repo, reset_clean
    if name == "no-checkout clone":
        clone = tmp_path / "clone"
        subprocess.run(["git", "clone", "-q", "--no-checkout", str(repo), str(clone)],
                       check=True)
        assert not (clone / ".git" / "index").exists()
        return clone, reset_clean
    if name == "emptied index":
        _g(repo, "rm", "-q", "-r", "--cached", ".")
        (repo / "t.txt").write_text("edited after rm --cached\n")
        return repo, reset_clean
    if name == "no commit yet":
        fresh = tmp_path / "fresh"
        subprocess.run(["git", "init", "-q", "-b", "main", str(fresh)], check=True)
        (fresh / "a.txt").write_text("staged in a repository with no commit\n")
        _g(fresh, "add", "a.txt")
        (fresh / "b.txt").write_text("untracked\n")

        def wipe(d):
            _g(d, "rm", "-q", "-r", "-f", "--cached", ".")
            _g(d, "clean", "-qfd")
        return fresh, wipe
    if name == "merge conflict":
        _conflict(repo)
        return repo, reset_clean
    if name == "linked worktree":
        wt = tmp_path / "wt"
        _g(repo, "worktree", "add", "-q", "-b", "wt", str(wt))
        _dirty(wt)
        return wt, reset_clean
    if name == "detached HEAD":
        _g(repo, "checkout", "-q", "--detach")
        _dirty(repo)
        return repo, reset_clean
    if name == "split index":
        _g(repo, "config", "core.splitIndex", "true")
        _g(repo, "config", "splitIndex.maxPercentChange", "0")   # every write rewrites it
        _g(repo, "update-index", "--split-index")
        _dirty(repo)
        _g(repo, "status", "--porcelain")
        return repo, reset_clean
    if name == "untracked cache":
        _g(repo, "config", "core.untrackedCache", "true")
        _g(repo, "update-index", "--untracked-cache")
        _dirty(repo)
        _g(repo, "status", "--porcelain")             # fills the cache in the index
        return repo, reset_clean
    raise AssertionError(name)


@pytest.mark.parametrize("name", ["dirty", "no-checkout clone", "emptied index",
                                  "no commit yet", "merge conflict", "linked worktree",
                                  "detached HEAD", "split index", "untracked cache"])
def test_git_save_is_read_only_and_undoes_a_discard_in_every_state(name, tmp_path, repo):
    target, discard = _state(name, tmp_path, repo)
    # what the index part must hold: every staged entry, and our side of a conflict
    indexed = {line.split("\t", 1)[1] for line in _g(target, "ls-files", "-s").splitlines()
               if line.split()[2] in ("0", "2")}
    before_repo = _tree_bytes(tmp_path, skip=_SAVE_ADDS + ("store" + os.sep,))
    before_work = _work_files(target)
    e = preserve.preserve_git_worktree(str(target), why=name)
    assert e is not None, "this state holds work a discard would lose"
    # not one byte changed under the repository but the objects and the save's own ref
    assert _tree_bytes(tmp_path, skip=_SAVE_ADDS + ("store" + os.sep,)) == before_repo
    assert _g(target, "rev-parse", e.refs[0]).strip() == e.detail["commit"]
    assert e.detail.get("conflicted", False) == (name == "merge conflict")
    assert set(_g(target, "ls-tree", "-r", "--name-only",
                  e.detail["commit"] + "^2").split()) == indexed
    discard(target)
    assert _work_files(target) != before_work
    preserve.restore(e.id)
    assert _work_files(target) == before_work


def test_git_save_of_a_merge_keeps_a_staged_resolution_even_when_the_files_match_head(repo):
    """Mid-merge, a resolution staged and then reverted in the work tree, and a conflicted
    file whose work tree equals HEAD: nothing in the work tree differs from HEAD, yet the
    discard throws away the staged resolution and the merge. The save is made and holds
    the resolution in its index part."""
    (repo / "g.txt").write_text("g base\n")
    _g(repo, "add", "g.txt")
    _g(repo, "commit", "-qm", "g")
    _g(repo, "checkout", "-qb", "other")
    (repo / "t.txt").write_text("other\n")
    (repo / "g.txt").write_text("g other\n")
    _g(repo, "commit", "-qam", "o")
    _g(repo, "checkout", "-q", "main")
    (repo / "t.txt").write_text("main\n")
    (repo / "g.txt").write_text("g main\n")
    _g(repo, "commit", "-qam", "m")
    subprocess.run(["git", "-C", str(repo), "merge", "-q", "other"], capture_output=True)
    (repo / "g.txt").write_text("g resolved\n")
    _g(repo, "add", "g.txt")
    (repo / "g.txt").write_text("g main\n")            # work tree back to HEAD
    (repo / "t.txt").write_text("main\n")              # conflicted, work tree == HEAD
    e = preserve.preserve_git_worktree(str(repo))
    assert e is not None and e.detail["conflicted"] is True
    assert _g(repo, "show", e.detail["commit"] + "^2:g.txt") == "g resolved\n"
    assert _g(repo, "show", e.detail["commit"] + "^2:t.txt") == "main\n"   # our side


def _stages(repo) -> list:
    return _g(repo, "ls-files", "-u").splitlines()


def test_a_repository_with_nothing_in_it_has_nothing_to_save(tmp_path):
    fresh = tmp_path / "fresh"
    subprocess.run(["git", "init", "-q", "-b", "main", str(fresh)], check=True)
    assert preserve.preserve_git_worktree(str(fresh)) is None
    assert preserve.list_entries() == []


@pytest.mark.parametrize("discard", [
    ["reset", "-q", "--hard"], ["checkout", "-q", "--ours", "t.txt"],
    ["checkout", "-q", "HEAD", "--", "t.txt"], ["merge", "--abort"]])
def test_git_restore_makes_the_paths_conflicted_again(repo, discard):
    _conflict(repo)
    stages, text = _stages(repo), (repo / "t.txt").read_text()
    assert len(stages) == 3 and "<<<<<<<" in text
    e = preserve.preserve_git_worktree(str(repo))
    assert _stages(repo) == stages                             # the save changes nothing
    _g(repo, *discard)
    said = preserve.restore(e.id)
    assert _stages(repo) == stages and (repo / "t.txt").read_text() == text
    # a reset ends the merge, and a commit after the restore would be no merge commit
    assert ("merge itself has ended" in said) == (discard[0] in ("reset", "merge"))
    # the conflict can be resolved from it like any other
    _g(repo, "checkout", "-q", "--theirs", "t.txt")
    assert (repo / "t.txt").read_text() == "other\n"


def test_git_stages_outlive_a_garbage_collection_and_go_with_the_entry(repo):
    """The versions of a conflict may be on no branch (a stash that was dropped): the save
    itself keeps them, and stays one ref a stash command reads."""
    (repo / "t.txt").write_text("stashed\n")
    _g(repo, "stash", "push", "-q")
    (repo / "t.txt").write_text("main\n")
    _g(repo, "commit", "-qam", "m")
    subprocess.run(["git", "-C", str(repo), "stash", "pop", "-q"], capture_output=True)
    stages = _stages(repo)
    assert len(stages) == 3
    e = preserve.preserve_git_worktree(str(repo))
    assert len(e.refs) == 1
    _g(repo, "reset", "-q", "--hard")
    _g(repo, "stash", "drop", "-q")
    _g(repo, "reflog", "expire", "--expire=now", "--all")
    _g(repo, "gc", "-q", "--prune=now")
    _g(repo, "stash", "show", e.detail["commit"])
    preserve.restore(e.id)
    assert _stages(repo) == stages


def test_git_save_keeps_a_deleted_side_and_any_path_name(repo):
    names = ['"quoted.txt', "with space.txt", "dir/new\nline.txt"]
    (repo / "dir").mkdir()
    for n in names:
        (repo / n).write_text("base\n")
    _g(repo, "add", "-A")
    _g(repo, "commit", "-qm", "n")
    _g(repo, "checkout", "-qb", "other")
    for n in names:
        (repo / n).write_text("other\n")
    _g(repo, "commit", "-qam", "o")
    _g(repo, "checkout", "-q", "main")
    (repo / names[0]).write_text("main\n")
    _g(repo, "rm", "-q", *names[1:])
    _g(repo, "commit", "-qam", "m")
    subprocess.run(["git", "-C", str(repo), "merge", "-q", "other"], capture_output=True)
    stages = _stages(repo)
    assert len(stages) == 3 + 2 + 2                # changed on both sides; deleted on ours
    before = _work_files(repo)
    e = preserve.preserve_git_worktree(str(repo))
    _g(repo, "reset", "-q", "--hard")
    preserve.restore(e.id)
    assert _stages(repo) == stages and _work_files(repo) == before


def test_git_save_of_a_conflict_whose_files_all_match_head(repo):
    """Nothing but the conflict itself differs from HEAD: a discard still loses it."""
    _conflict(repo)
    os.unlink(repo / "u.txt")
    (repo / "t.txt").write_text("main\n")
    stages = _stages(repo)
    e = preserve.preserve_git_worktree(str(repo))
    assert e is not None
    _g(repo, "reset", "-q", "--hard")
    preserve.restore(e.id)
    assert _stages(repo) == stages


def test_git_restore_does_not_undo_a_resolution_staged_since_unless_forced(repo):
    _conflict(repo)
    stages, text = _stages(repo), (repo / "t.txt").read_text()
    e = preserve.preserve_git_worktree(str(repo))
    (repo / "t.txt").write_text("resolved\n")
    _g(repo, "add", "t.txt")
    (repo / "t.txt").write_text(text)              # only the index holds the resolution now
    said = preserve.restore(e.id)
    assert said.startswith("not restored") and "t.txt" in said
    assert _g(repo, "show", ":t.txt") == "resolved\n"
    said = preserve.restore(e.id, force=True)
    assert "saved the current state as" in said and _stages(repo) == stages
    newest = preserve.list_entries()[-1]
    assert _g(repo, "show", newest["commit"] + "^2:t.txt") == "resolved\n"


def test_git_restore_does_not_undo_a_conflict_resolved_by_deleting_unless_forced(repo):
    _conflict(repo)
    stages = _stages(repo)
    e = preserve.preserve_git_worktree(str(repo))
    _g(repo, "rm", "-q", "-f", "t.txt")
    said = preserve.restore(e.id)
    assert said.startswith("not restored") and "t.txt" in said
    assert not (repo / "t.txt").exists() and _stages(repo) == []
    preserve.restore(e.id, force=True)
    assert _stages(repo) == stages and "<<<<<<<" in (repo / "t.txt").read_text()


def test_git_save_refuses_a_head_whose_commit_is_missing(repo):
    """A detached HEAD naming a commit the repository lacks is a broken repository, not a
    repository with no commit yet."""
    (repo / ".git" / "HEAD").write_text("1" * 40 + "\n")
    (repo / "t.txt").write_text("an edit\n")
    with pytest.raises(preserve.PreserveError, match="does not have"):
        preserve.preserve_git_worktree(str(repo))


def test_git_save_refusals(tmp_path, repo, monkeypatch):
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
