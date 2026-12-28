"""A commit of a checkout as it is, without touching it (core/checkout_snapshot).

Questions: (1) is not one byte of the checkout, its index, refs, stash or objects changed by a
snapshot and its bundle; (2) does the commit hold what the checkout holds, deletions, staged and
unstaged edits, new and executable files included; (3) do ignored files, new files named like a
credential and nested repositories stay out, and are they named; (4) is a clean checkout its own
HEAD and an equal state an equal commit?
"""
from __future__ import annotations

import hashlib
import os
import subprocess
from pathlib import Path

import pytest

from core import checkout_snapshot as cs, repo_ship
from tests._exec_pair import URL, git, make_checkout


@pytest.fixture
def repo(tmp_path, monkeypatch):
    repo, conf = make_checkout(tmp_path)
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(conf))
    return repo


def _bytes_of(root: Path) -> dict[str, tuple]:
    """Every path below *root* (``.git`` too) with its mode, time and content; an object's
    time is left out: git renews it on each object it finds it has already."""
    out = {}
    for d, dirs, files in os.walk(root):
        for n in dirs + files:
            p = Path(d) / n
            st = p.lstat()
            body = hashlib.sha256(p.read_bytes()).hexdigest() if p.is_file() and not p.is_symlink() else ""
            out[str(p.relative_to(root))] = (st.st_mode, 0 if ".git/objects/" in str(p) else st.st_mtime_ns, st.st_size, body)
    return out


def _listing(repo: Path, snap: cs.Snapshot) -> dict[str, str]:
    env = {**os.environ, "GIT_ALTERNATE_OBJECT_DIRECTORIES": str(snap.objects or "")}
    names = git(repo, "ls-tree", "-r", "--name-only", snap.sha, env=env).splitlines()
    return {n: subprocess.run(["git", "show", f"{snap.sha}:{n}"], cwd=repo, env=env, capture_output=True,
                              text=True).stdout for n in names}


def _dirty(repo: Path) -> None:
    (repo / "stashed.txt").write_text("s")
    git(repo, "stash", "push", "-u", "-m", "kept")
    (repo / "staged.txt").write_text("staged\n")
    git(repo, "add", "staged.txt")
    (repo / "tracked.txt").write_text("edited\n")
    (repo / "new file ü.txt").write_text("untracked\n")
    (repo / "ignored.txt").write_text("never\n")


def test_checkout_is_byte_identical_after_a_snapshot(repo):
    _dirty(repo)
    before = _bytes_of(repo)
    refs = git(repo, "for-each-ref")
    snap = cs.take(repo)
    bundle, base, size = repo_ship.pack(repo, URL, "main", snap.sha, objects=snap.objects, parent=snap.head)
    snap.remove()
    assert _bytes_of(repo) == before and git(repo, "for-each-ref") == refs
    assert base == snap.head and size == bundle.stat().st_size > 0        # thin: only what is new
    assert not snap.objects.exists()
    bundle.unlink()


def test_the_commit_is_what_the_checkout_holds(repo):
    _dirty(repo)
    (repo / "sub" / "here.txt").unlink()
    (repo / "run.sh").write_text("#!/bin/sh\n")
    (repo / "run.sh").chmod(0o755)
    (repo / "--odd").write_text("a name like an option\n")
    snap = cs.take(repo)
    env = {**os.environ, "GIT_ALTERNATE_OBJECT_DIRECTORIES": str(snap.objects)}
    out = Path(str(repo) + "-out")
    out.mkdir()
    tar = subprocess.run(["git", "archive", snap.sha], cwd=repo, env=env, capture_output=True, check=True).stdout
    subprocess.run(["tar", "x", "-C", str(out)], input=tar, check=True)
    assert sorted(p.name for p in out.rglob("*") if p.is_file()) == sorted(
        [".gitignore", "tracked.txt", "staged.txt", "new file ü.txt", "run.sh", "--odd"])
    assert (out / "tracked.txt").read_text() == "edited\n" and os.access(out / "run.sh", os.X_OK)
    assert git(repo, "rev-parse", f"{snap.sha}^", env=env) == snap.head == git(repo, "rev-parse", "HEAD")
    again = cs.take(repo)
    assert again.sha == snap.sha                                          # the same state, the same commit
    snap.remove(), again.remove()


def test_ignored_and_secret_files_never_go(repo):
    (repo / "ignored.txt").write_text("never")
    (repo / "build").mkdir()
    (repo / "build" / "out.o").write_text("never")
    (repo / ".env").write_text("KEY=1")
    (repo / "sub" / "server.pem").write_text("never")
    git(repo, "add", "-f", "ignored.txt", "sub/server.pem")               # added in spite of the rule
    nested = repo / "nested"
    nested.mkdir()
    git(nested, "init", "-q")
    (nested / "x").write_text("another repository's")
    (repo / "plain.txt").write_text("goes")
    snap = cs.take(repo)
    names = set(_listing(repo, snap))
    assert names == {".gitignore", "tracked.txt", "sub/here.txt", "plain.txt"}
    assert set(snap.left_out) == {".env", "ignored.txt", "sub/server.pem", "nested/"}
    # not even as an object the bundle could carry
    env = {**os.environ, "GIT_OBJECT_DIRECTORY": str(snap.objects)}
    kinds = git(repo, "cat-file", "--batch-check", "--batch-all-objects", env=env)
    held = [git(repo, "cat-file", "-p", x.split()[0], env=env) for x in kinds.splitlines() if " blob " in x]
    assert "KEY=1" not in held and "another repository's" not in held
    snap.remove()


def test_a_clean_checkout_is_its_head(repo):
    (repo / "ignored.txt").write_text("x")
    snap = cs.take(repo)
    assert snap.sha == snap.head and snap.objects is None and snap.left_out == ()
    assert repo_ship.pack(repo, URL, "main", snap.sha, objects=None, parent=snap.head)[0] is None


def test_in_the_middle_of_a_merge(repo):
    git(repo, "checkout", "-q", "-b", "other")
    (repo / "tracked.txt").write_text("theirs\n")
    git(repo, "commit", "-qam", "theirs")
    git(repo, "checkout", "-q", "main")
    (repo / "tracked.txt").write_text("ours\n")
    git(repo, "commit", "-qam", "ours")
    subprocess.run(["git", "merge", "other"], cwd=repo, capture_output=True)
    before = _bytes_of(repo)
    snap = cs.take(repo)
    assert "<<<<<<<" in _listing(repo, snap)["tracked.txt"]
    assert _bytes_of(repo) == before
    snap.remove()


def test_from_a_linked_worktree_and_a_directory_in_it(repo, tmp_path):
    wt = tmp_path / "wt"
    git(repo, "worktree", "add", "-q", "-b", "topic", str(wt))
    (wt / "only-here.txt").write_text("x")
    assert cs.toplevel(wt / "sub") == (wt, "sub") and cs.toplevel(wt) == (wt, "")
    snap = cs.take(wt)
    assert "only-here.txt" in _listing(repo, snap)
    snap.remove()
    with pytest.raises(repo_ship.ShipError):
        cs.toplevel(tmp_path)
