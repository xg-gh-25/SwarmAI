"""A large new file never enters the workspace history (design
docs/design/2026-12-16-host-disk-growth.md §2.1, §4 item 1).

What is tested, on real temp git repositories:
- ``core.workspace_git.exclude_large_new`` writes an untracked file over
  ``NEW_FILE_MAX_MB`` into ``.git/info/exclude`` (one anchored line, no duplicates, one log
  line with path and size); small new files and tracked files are untouched.
- Each of the three staging paths runs it right before its ``git add -A``: the session-close
  auto-commit (hooks/auto_commit_hook), the backup (core/git_sync_engine ``git_add_all``)
  and the first commit (core/swarm_workspace_manager ``_ensure_git_repo``).
- Once excluded, the preserve gate's untracked listing (core/preserve) no longer has it.
- Two callers at once write each line once.
- The auto-commit's timeout log names the command that timed out.

Large files are sparse (``truncate``): their size is what counts, and git compresses zeros
fast.
"""
from __future__ import annotations

import logging
import subprocess
import threading
from pathlib import Path

import pytest

from core import workspace_git
from core.workspace_git import NEW_FILE_MAX_MB, exclude_large_new

MB = 1024 * 1024


def _git(repo, *args):
    return subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True, timeout=30)


def _big(path: Path, mb: int) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "wb") as f:
        f.truncate(mb * MB)
    return path


@pytest.fixture
def repo(tmp_path):
    r = tmp_path / "ws"
    r.mkdir()
    _git(r, "init", "-q")
    _git(r, "config", "user.email", "t@t.co")
    _git(r, "config", "user.name", "t")
    (r / "seed.txt").write_text("seed\n")
    _git(r, "add", "-A")
    _git(r, "commit", "-q", "-m", "seed")
    return r


def _exclude_lines(repo) -> list[str]:
    p = repo / ".git" / "info" / "exclude"
    return [ln for ln in p.read_text().splitlines() if ln and not ln.startswith("#")] \
        if p.exists() else []


def _tracked(repo) -> set[str]:
    return set(_git(repo, "ls-files").stdout.split())


def _workspace(repo):
    """A 50 MB new mp4, a 2 MB png and a small md, all new."""
    _big(repo / "Works" / "film" / "render.mp4", 50)
    _big(repo / "Works" / "film" / "poster.png", 2)
    (repo / "Works" / "film" / "notes.md").write_text("notes\n")


# ── the function ─────────────────────────────────────────────────────────────

def test_large_new_file_is_excluded_small_ones_are_not(repo, caplog):
    _workspace(repo)
    with caplog.at_level(logging.WARNING, logger="core.workspace_git"):
        got = exclude_large_new(repo)
    assert got == [("Works/film/render.mp4", 50 * MB)]
    assert _exclude_lines(repo) == ["/Works/film/render.mp4"]
    logged = [r.getMessage() for r in caplog.records if "render.mp4" in r.getMessage()]
    assert len(logged) == 1 and "50.0 MB" in logged[0]
    status = _git(repo, "status", "--porcelain", "-uall").stdout
    assert "render.mp4" not in status and "poster.png" in status and "notes.md" in status


def test_second_call_writes_and_logs_nothing(repo, caplog):
    _workspace(repo)
    exclude_large_new(repo)
    caplog.clear()
    with caplog.at_level(logging.WARNING, logger="core.workspace_git"):
        assert exclude_large_new(repo) == []
    assert _exclude_lines(repo) == ["/Works/film/render.mp4"]
    assert not [r for r in caplog.records if "render.mp4" in r.getMessage()]


def test_no_duplicate_when_a_gitignore_negation_keeps_it_visible(repo):
    # a .gitignore negation ranks above info/exclude: the person's rule decides, and the
    # line is not written again on every call
    (repo / ".gitignore").write_text("*.mp4\n!keep.mp4\n")
    _big(repo / "keep.mp4", 30)
    exclude_large_new(repo)
    exclude_large_new(repo)
    assert _exclude_lines(repo) == ["/keep.mp4"]


def test_tracked_file_that_grows_is_not_excluded(repo):
    big = repo / "data.bin"
    big.write_bytes(b"small")
    _git(repo, "add", "data.bin")
    _git(repo, "commit", "-q", "-m", "data")
    _big(big, 30)
    assert exclude_large_new(repo) == []
    assert _exclude_lines(repo) == []


def test_at_the_bound_is_kept_in(repo):
    with open(repo / "edge.bin", "wb") as f:
        f.truncate(NEW_FILE_MAX_MB * MB)
    assert exclude_large_new(repo) == []


@pytest.mark.parametrize("name", ["a[1]*?.mov", "back\\slash.wav", "trail.mov  ", "#hash.mov",
                                  "!bang.mov"])
def test_each_line_matches_that_file_only(repo, name):
    _big(repo / name, 21)
    (repo / "a1xy.mov").write_text("small sibling a glob would catch\n")
    exclude_large_new(repo)
    others = _git(repo, "ls-files", "-o", "--exclude-standard", "-z").stdout.split("\0")
    assert name not in others
    assert "a1xy.mov" in others


def test_existing_exclude_content_is_kept(repo):
    p = repo / ".git" / "info" / "exclude"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("# mine\n/private.txt")              # no newline at the end
    _big(repo / "big.mov", 25)
    exclude_large_new(repo)
    begin, end = workspace_git._BEGIN.decode(), workspace_git._END.decode()
    assert p.read_text() == f"# mine\n/private.txt\n{begin}\n/big.mov\n{end}\n"


def test_a_line_goes_once_its_file_is_gone_and_the_persons_lines_stay(repo):
    p = repo / ".git" / "info" / "exclude"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("# mine\n/private.txt\n")
    _big(repo / "a.mov", 25)
    _big(repo / "b.mov", 25)
    exclude_large_new(repo)
    (repo / "a.mov").unlink()
    exclude_large_new(repo)
    assert _exclude_lines(repo) == ["/private.txt", "/b.mov"]
    (repo / "b.mov").unlink()
    exclude_large_new(repo)
    assert p.read_text() == "# mine\n/private.txt\n"          # the empty block goes too


def test_a_small_file_later_put_at_an_excluded_path_is_committed(repo):
    from hooks.auto_commit_hook import WorkspaceAutoCommitHook
    big = _big(repo / "Works" / "clip.mp4", 50)
    exclude_large_new(repo)
    big.unlink()
    big.write_bytes(b"a short clip")
    WorkspaceAutoCommitHook()._smart_commit(str(repo), exclude=None)
    assert "Works/clip.mp4" in _tracked(repo)
    assert _exclude_lines(repo) == []


def test_two_callers_at_once_write_each_line_once(repo, monkeypatch):
    # e.g. a session's auto-commit and the backup: each reads info/exclude, then appends.
    # A pause between the read and the write makes the two overlap there every time; the
    # lock must keep the second reader out until the first has written.
    import time
    real = workspace_git._escape

    def slow(rel):
        time.sleep(0.05)
        return real(rel)

    monkeypatch.setattr(workspace_git, "_escape", slow)
    for i in range(8):
        _big(repo / f"clip{i}.mp4", 21)
    barrier = threading.Barrier(2)

    def run():
        barrier.wait()
        exclude_large_new(repo)

    threads = [threading.Thread(target=run) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(30)
    lines = _exclude_lines(repo)
    assert sorted(lines) == sorted(f"/clip{i}.mp4" for i in range(8))


def test_a_git_failure_is_logged_and_nothing_raised(tmp_path, caplog):
    with caplog.at_level(logging.WARNING, logger="core.workspace_git"):
        assert exclude_large_new(tmp_path) == []          # not a repository
    assert any("not excluded" in r.getMessage() for r in caplog.records)


def test_a_timeout_is_logged_with_its_command(repo, caplog, monkeypatch):
    def slow(*a, **k):
        raise subprocess.TimeoutExpired(["git", "ls-files", "-o"], 10)
    monkeypatch.setattr(workspace_git.subprocess, "run", slow)
    with caplog.at_level(logging.WARNING, logger="core.workspace_git"):
        assert exclude_large_new(repo) == []
    assert any("git ls-files -o" in r.getMessage() for r in caplog.records)


# ── the three staging paths ──────────────────────────────────────────────────

def _assert_staged_without_the_mp4(repo):
    tracked = _tracked(repo)
    assert "Works/film/poster.png" in tracked and "Works/film/notes.md" in tracked
    assert "Works/film/render.mp4" not in tracked
    assert _exclude_lines(repo) == ["/Works/film/render.mp4"]


def test_auto_commit_does_not_add_the_large_new_file(repo):
    from hooks.auto_commit_hook import WorkspaceAutoCommitHook
    _workspace(repo)
    WorkspaceAutoCommitHook()._smart_commit(str(repo), exclude=None)
    _assert_staged_without_the_mp4(repo)
    assert _git(repo, "status", "--porcelain").stdout.strip() == ""   # "no changes" again


def test_auto_commit_commits_a_tracked_file_that_grew(repo):
    from hooks.auto_commit_hook import WorkspaceAutoCommitHook
    big = repo / "data.bin"
    big.write_bytes(b"small")
    _git(repo, "add", "data.bin")
    _git(repo, "commit", "-q", "-m", "data")
    _big(big, 30)
    WorkspaceAutoCommitHook()._smart_commit(str(repo), exclude=None)
    assert "data.bin" in _git(repo, "show", "--name-only", "--format=", "HEAD").stdout
    assert _git(repo, "cat-file", "-s", "HEAD:data.bin").stdout.strip() == str(30 * MB)


def test_backup_does_not_add_the_large_new_file(repo):
    from core.git_sync_engine import GitSyncEngine
    _workspace(repo)
    engine = GitSyncEngine(workspace_dir=repo)
    assert engine.git_add_all()
    assert engine.git_commit("backup") is not None
    _assert_staged_without_the_mp4(repo)


def test_first_commit_does_not_add_the_large_new_file(tmp_path):
    from core.swarm_workspace_manager import SwarmWorkspaceManager
    ws = tmp_path / "SwarmWS"
    ws.mkdir()
    (ws / ".gitignore").write_text("")
    _workspace(ws)
    assert SwarmWorkspaceManager()._ensure_git_repo(str(ws)) is True
    _assert_staged_without_the_mp4(ws)


def test_preserve_no_longer_counts_the_excluded_file(repo):
    from core import preserve
    _workspace(repo)
    top = str(repo.resolve())
    assert "Works/film/render.mp4" in preserve._untracked(top, None)
    exclude_large_new(repo)
    left = preserve._untracked(top, None)
    assert "Works/film/render.mp4" not in left and "Works/film/poster.png" in left


def test_auto_commit_timeout_log_names_the_command(repo, caplog, monkeypatch):
    import hooks.auto_commit_hook as ach
    real = ach._git

    def git(args, cwd, timeout, text=False):
        if args[:1] == ["add"]:
            raise subprocess.TimeoutExpired(["git", *args], timeout)
        return real(args, cwd, timeout, text=text)

    monkeypatch.setattr(ach, "_git", git)
    (repo / "new.md").write_text("x\n")
    with caplog.at_level(logging.WARNING, logger="hooks.auto_commit_hook"):
        ach.WorkspaceAutoCommitHook()._smart_commit(str(repo), exclude=None)
    msgs = [r.getMessage() for r in caplog.records]
    assert any("`git add -A` timed out" in m for m in msgs), msgs
    assert not any("index.lock contention" in m for m in msgs)


@pytest.mark.parametrize("name", ["a[1]*.mov", "back\\slash.wav", "trail.mov  "])
def test_a_line_with_escapes_stays_while_its_file_is_large(repo, name):
    # each later call reads the block's lines back into paths to check them
    _big(repo / name, 21)
    exclude_large_new(repo)
    exclude_large_new(repo)
    others = _git(repo, "ls-files", "-o", "--exclude-standard", "-z").stdout.split("\0")
    assert name not in others and len(_exclude_lines(repo)) == 1


def test_the_block_is_rewritten_while_the_lock_is_held(repo, monkeypatch):
    # every writer (each session's auto-commit, the backup) reads, then rewrites the
    # block: another writer must not be able to take the lock in between
    import os
    from utils.file_lock import flock_exclusive_nb, flock_unlock
    real = workspace_git._update_block
    seen = []

    def check(exclude, *args, **kwargs):
        with open(os.path.join(os.path.dirname(exclude), workspace_git._LOCK_NAME), "w") as other:
            try:
                flock_exclusive_nb(other)
            except OSError:                   # BlockingIOError: held by the writer
                seen.append("held")
            else:
                seen.append("free")
                flock_unlock(other)
        return real(exclude, *args, **kwargs)

    monkeypatch.setattr(workspace_git, "_update_block", check)
    _big(repo / "clip.mp4", 21)
    assert exclude_large_new(repo)
    assert seen == ["held", "held"]                 # the size block, then the pass block


# ── many files each under the bound (NEW_PASS_MAX_MB) ───────────────────────

def _clips(repo, n=8, mb=15):
    """A video's scene clips: n new files of mb MB, each under NEW_FILE_MAX_MB, plus a small
    document."""
    for i in range(n):
        _big(repo / "Works" / "film" / "build" / f"S{i:02d}.mp4", mb)
    (repo / "Works" / "film" / "notes.md").write_text("notes\n")


def test_new_files_over_the_pass_budget_together_keep_the_largest_out(repo, caplog):
    from core.workspace_git import NEW_PASS_MAX_MB
    _clips(repo)
    _big(repo / "Works" / "film" / "build" / "S99.mp4", 5)      # the smallest clip
    with caplog.at_level(logging.WARNING, logger="core.workspace_git"):
        got = exclude_large_new(repo)
    assert got and all(size == 15 * MB for _, size in got)       # the largest go first
    status = _git(repo, "status", "--porcelain", "-uall").stdout
    shown = [ln.split()[-1] for ln in status.splitlines()]
    kept_mb = sum((repo / p).stat().st_size for p in shown) / MB
    assert kept_mb <= NEW_PASS_MAX_MB and "Works/film/notes.md" in shown
    assert "Works/film/build/S99.mp4" in shown
    assert len([r for r in caplog.records if "together" in r.getMessage()]) == len(got)


def test_files_kept_out_by_the_pass_budget_stay_out_on_the_next_call(repo):
    _clips(repo)
    first = exclude_large_new(repo)
    lines = _exclude_lines(repo)
    assert exclude_large_new(repo) == []                          # nothing re-added
    assert _exclude_lines(repo) == lines and len(lines) == len(first)
    _git(repo, "add", "-A")
    assert not {p for p, _ in first} & _tracked(repo)


def test_a_pass_budget_line_goes_once_its_file_is_gone(repo):
    _clips(repo)
    first = exclude_large_new(repo)
    gone = repo / first[0][0]
    gone.unlink()
    exclude_large_new(repo)
    assert "/" + first[0][0] not in _exclude_lines(repo)
    assert len(_exclude_lines(repo)) == len(first) - 1


def test_under_the_pass_budget_nothing_is_kept_out(repo):
    _clips(repo, n=3, mb=15)                                      # 45 MB together
    assert exclude_large_new(repo) == []
    assert _exclude_lines(repo) == []
