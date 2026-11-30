"""A run's landing holds only what git was told, and never a credential the run adds.

Before: the code tree was ``read-tree HEAD`` + ``add -A``, so every untracked file in the
run's worktree (build output, a download, a stray key file) went into the landing, and
no landing path scanned for secrets.
"""
from __future__ import annotations

import subprocess

import pytest

from core.run_protocol import git_tree, landing
from core.run_protocol.git_tree import list_reserved, write_tree
from core.run_protocol.tree import build_code_trees

KEY = "AKIA" + "Q7ZT4M2RXV3PLW8N"           # an AWS access key id shape, not the docs example


def _git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], check=True,
                          stdout=subprocess.PIPE, text=True).stdout.strip()


@pytest.fixture
def repo(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q")
    _git(repo, "config", "user.email", "a@b.c")
    _git(repo, "config", "user.name", "T")
    (repo / "app.py").write_text("x = 1\n")
    (repo / "old_fixture.py").write_text(f"KEY = '{KEY}'\n")
    (repo / "gone.py").write_text("y = 2\n")
    _git(repo, "add", ".")
    _git(repo, "commit", "-qm", "base")
    return repo


def _names(repo, tree):
    return _git(repo, "ls-tree", "-r", "--name-only", tree).splitlines()


def test_untracked_file_left_out(repo):
    (repo / "app.py").write_text("x = 2\n")
    (repo / "gone.py").unlink()
    (repo / "dump.txt").write_text("stray output\n")
    (repo / "new_test.py").write_text("def test(): pass\n")
    _git(repo, "add", "-N", "new_test.py")
    tree = build_code_trees({"repo": str(repo)}, "run_one", write_tree, list_reserved)["repo"]
    assert _names(repo, tree) == ["app.py", "new_test.py", "old_fixture.py"]
    assert git_tree.untracked_files(str(repo), ()) == ["dump.txt"]


def _bindings(repo, tree):
    return {"repo": {"delivery_tree": tree}}


def test_secret_in_added_line_refuses_landing(repo):
    base = _git(repo, "rev-parse", "HEAD")
    (repo / "creds.env").write_text(f"AWS_ACCESS_KEY_ID={KEY}\n")
    _git(repo, "add", "creds.env")
    tree = write_tree(str(repo), (), {})
    assert git_tree.added_secrets(str(repo), base, tree) == [("creds.env", 1, "AWS access key")]
    with pytest.raises(landing.LandingError) as err:
        landing.refuse_staged_secrets("run_one", {"repo": str(repo)}, {"repo": base},
                                      _bindings(repo, tree))
    assert "creds.env:1" in str(err.value)


def test_existing_or_allowlisted_lines_do_not_refuse(repo):
    base = _git(repo, "rev-parse", "HEAD")
    (repo / "old_fixture.py").write_text(f"KEY = '{KEY}'\nOTHER = 1\n")    # key already at base
    (repo / "fixture.py").write_text(f"KEY = '{KEY}'  # pragma: allowlist secret\n"
                                     "DOC = '" + "AKIA" + "IOSFODNN7EXAMPLE'\n")   # the AWS docs' example
    _git(repo, "add", "fixture.py")
    tree = write_tree(str(repo), (), {})
    assert git_tree.added_secrets(str(repo), base, tree) == []
    landing.refuse_staged_secrets("run_one", {"repo": str(repo)}, {"repo": base},
                                  _bindings(repo, tree))


def test_commit_repos_refuses_before_any_commit(repo, tmp_path):
    base = _git(repo, "rev-parse", "HEAD")
    (repo / "id_rsa").write_text("-----BEGIN OPENSSH " + "PRIVATE KEY-----\nabc\n")
    _git(repo, "add", "id_rsa")
    tree = write_tree(str(repo), (), {})
    with pytest.raises(landing.LandingError, match="id_rsa:1"):
        landing.commit_repos(run_id="run_one", integration_roots={"repo": str(repo)},
                             bases={"repo": base}, bindings=_bindings(repo, tree),
                             message="m", progress_path=tmp_path / "progress.json")
    assert _git(repo, "rev-parse", "HEAD") == base
    assert not (tmp_path / "progress.json").exists()


def test_run_intent_adds_a_file_the_write_tool_creates(repo, monkeypatch, tmp_path):
    from core import run_intent, run_worktree
    root = tmp_path / "wts"
    wt = root / "run_abcdef12" / "repo"
    wt.parent.mkdir(parents=True)
    _git(repo, "worktree", "add", "-q", str(wt))
    monkeypatch.setenv("SWARM_WORKTREE_ROOT", str(root))
    (wt / "new.py").write_text("z = 3\n")
    (wt / "made_by_bash.txt").write_text("not a file tool\n")
    assert run_intent.mark_intent(str(wt / "new.py")) is True
    assert run_intent.mark_intent(str(wt / "app.py")) is False          # already tracked
    assert run_intent.mark_intent(str(repo / "app.py")) is False        # not a run worktree
    tree = write_tree(str(wt), (), {})
    assert "new.py" in _names(wt, tree) and "made_by_bash.txt" not in _names(wt, tree)
    assert run_worktree.run_for_path(str(wt / "new.py")) == ("run_abcdef12", "repo")


def test_a_same_size_edit_right_after_an_index_write_is_in_the_tree(repo):
    """A file edited in the instant the index was written ("racily clean": same size,
    same mtime as its index entry) is still read by content in the private copy."""
    import os
    import time
    _git(repo, "config", "core.trustctime", "false")
    path = repo / "app.py"
    path.write_text("x = 5\n")
    stamp = path.stat().st_mtime_ns
    _git(repo, "add", "app.py")                       # entry: size 6, mtime = stamp
    path.write_text("x = 7\n")                        # same size...
    os.utime(path, ns=(stamp, stamp))                 # ...same mtime as the entry
    index = repo / ".git" / "index"
    os.utime(index, ns=(stamp, stamp))                # the index written in that instant
    time.sleep(0.05)
    tree = write_tree(str(repo), (), {})
    assert _git(repo, "show", f"{tree}:app.py") == "x = 7"


def test_scan_reads_quoted_paths_and_dash_lines(repo):
    """A file name git quotes, and a removed ``-- x`` line next to an added ``++ y`` line,
    do not hide the file's added lines from the scan."""
    base = _git(repo, "rev-parse", "HEAD")
    (repo / "app.py").write_text("-- dashes\n")
    _git(repo, "add", "app.py")
    _git(repo, "commit", "-qm", "dashes")
    base = _git(repo, "rev-parse", "HEAD")
    (repo / "app.py").write_text(f"++ plus\nKEY = '{KEY}'\n")
    odd = 'we\tird "name".env'
    (repo / odd).write_text(f"K={KEY}\n")
    _git(repo, "add", "app.py", odd)
    tree = write_tree(str(repo), (), {})
    hits = git_tree.added_secrets(str(repo), base, tree)
    assert ("app.py", 2, "AWS access key") in hits
    assert (odd, 1, "AWS access key") in hits


def test_next_names_the_files_the_landing_leaves_out(repo, monkeypatch):
    """A file a command created (a shell mv's target) is named in every code stage's
    `next`, with what to do; a warning, never a block."""
    from types import SimpleNamespace
    from core.run_protocol import next_step
    (repo / "moved.py").write_text("x = 1\n")
    engine = SimpleNamespace(run_id="run_one", effective_repos=lambda: {"repo": str(repo)})
    monkeypatch.setattr(next_step, "_next_step",
                        lambda *a, **k: {"stage": "build", "status": "active", "why": "go"})
    out = next_step.next_step(engine)
    assert out["left_out"] == {"repo": ["moved.py"]}
    assert "moved.py" in out["why"] and "git add" in out["why"] and out["why"].startswith("go")
    monkeypatch.setattr(next_step, "_next_step",
                        lambda *a, **k: {"stage": "evaluate", "status": "active", "why": "go"})
    assert "left_out" not in next_step.next_step(engine)
