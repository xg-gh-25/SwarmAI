"""The product's own SwarmWS commits on a machine with no git identity.

A Hive has no git ``user.name`` / ``user.email``; every commit there failed with
"Author identity unknown" while the session-close auto-commit still logged
success. These tests run git with HOME and GIT_CONFIG_GLOBAL pointing at an
empty config (no system config), drive the real commit paths against real temp
repos, and check the committed author, the failure report, and that nothing was
written into a config file or pushed anywhere.
"""
import logging
import os
import stat
import subprocess

import pytest

from core.git_identity import fallback_identity_args
from core.git_sync_engine import GitSyncEngine
from core.repo_pipeline_config import SWARM_IDENTITY
from hooks.auto_commit_hook import WorkspaceAutoCommitHook

FALLBACK = f"{SWARM_IDENTITY[0]} <{SWARM_IDENTITY[1]}>"
NO_IDENTITY = "[user]\n\tuseConfigOnly = true\n"
OWNER = NO_IDENTITY + "\tname = Owner\n\temail = owner@example.invalid\n"


def _git(repo, *args):
    return subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True, timeout=10)


@pytest.fixture
def no_identity(tmp_path, monkeypatch):
    """git sees no identity anywhere: empty HOME, empty global config, no system config."""
    home = tmp_path / "home"
    home.mkdir()
    gc = home / "gitconfig"
    gc.write_text(NO_IDENTITY)  # useConfigOnly: git must not guess one from the host
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(gc))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    for var in ("GIT_AUTHOR_NAME", "GIT_AUTHOR_EMAIL", "GIT_COMMITTER_NAME",
                "GIT_COMMITTER_EMAIL", "EMAIL", "GIT_DIR", "GIT_WORK_TREE"):
        monkeypatch.delenv(var, raising=False)
    return gc


@pytest.fixture
def repo(tmp_path, no_identity):
    """A SwarmWS-like repo with one commit made by the test's own -c identity."""
    r = tmp_path / "ws"
    r.mkdir()
    _git(r, "init", "-q")
    (r / "seed.txt").write_text("seed\n")
    _git(r, "add", "-A")
    p = _git(r, "-c", "user.name=seed", "-c", "user.email=seed@example.invalid",
             "commit", "-q", "-m", "seed")
    assert p.returncode == 0, p.stderr
    return r


def _head_author(repo) -> str:
    return _git(repo, "log", "-1", "--format=%an <%ae>|%cn <%ce>").stdout.strip()


def _commit_count(repo) -> int:
    return int(_git(repo, "rev-list", "--count", "HEAD").stdout.strip())


def _failing_pre_commit(repo) -> None:
    hook = repo / ".git" / "hooks" / "pre-commit"
    hook.parent.mkdir(parents=True, exist_ok=True)
    hook.write_text("#!/bin/sh\necho 'pre-commit refused this commit' >&2\nexit 1\n")
    hook.chmod(hook.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


class TestFallbackIdentityArgs:
    def test_no_identity_gives_both_keys(self, repo):
        assert fallback_identity_args(repo) == [
            "-c", f"user.name={SWARM_IDENTITY[0]}", "-c", f"user.email={SWARM_IDENTITY[1]}"]

    def test_configured_identity_gives_nothing(self, repo, no_identity):
        no_identity.write_text(OWNER)
        assert fallback_identity_args(repo) == []

    def test_only_the_missing_key_is_filled(self, repo):
        _git(repo, "config", "user.name", "Owner")
        assert fallback_identity_args(repo) == ["-c", f"user.email={SWARM_IDENTITY[1]}"]

    def test_identity_from_env_gives_nothing(self, repo, monkeypatch):
        for role in ("AUTHOR", "COMMITTER"):
            monkeypatch.setenv(f"GIT_{role}_NAME", "Env Owner")
            monkeypatch.setenv(f"GIT_{role}_EMAIL", "env@example.invalid")
        assert fallback_identity_args(repo) == []

    def test_author_and_committer_keys_give_nothing(self, repo):
        for key, value in (("author.name", "A"), ("author.email", "a@example.invalid"),
                           ("committer.name", "C"), ("committer.email", "c@example.invalid")):
            _git(repo, "config", key, value)
        assert fallback_identity_args(repo) == []

    def test_email_env_counts_as_configured(self, repo, monkeypatch):
        monkeypatch.setenv("EMAIL", "owner@example.invalid")
        assert fallback_identity_args(repo) == ["-c", f"user.name={SWARM_IDENTITY[0]}"]


class TestAutoCommitHookWithoutIdentity:
    def test_auto_commit_uses_fallback_author(self, repo):
        (repo / "note.md").write_text("new\n")
        WorkspaceAutoCommitHook()._smart_commit(str(repo), exclude=set())
        assert _commit_count(repo) == 2
        assert _head_author(repo) == f"{FALLBACK}|{FALLBACK}"

    def test_auto_commit_keeps_a_configured_identity(self, repo, no_identity):
        no_identity.write_text(OWNER)
        (repo / "note.md").write_text("new\n")
        WorkspaceAutoCommitHook()._smart_commit(str(repo), exclude=set())
        assert _head_author(repo) == "Owner <owner@example.invalid>|Owner <owner@example.invalid>"

    def test_auto_commit_failure_is_logged(self, repo, caplog):
        _failing_pre_commit(repo)
        (repo / "note.md").write_text("new\n")
        with caplog.at_level(logging.INFO, logger="hooks.auto_commit_hook"):
            WorkspaceAutoCommitHook()._smart_commit(str(repo), exclude=set())
        assert _commit_count(repo) == 1
        warnings = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
        assert any("pre-commit refused this commit" in m for m in warnings), warnings
        assert not any("Auto-committed workspace" in r.getMessage() for r in caplog.records)

    def test_unborn_head_commit_leaves_out_what_is_now_ignored(self, tmp_path, no_identity):
        from core.swarm_workspace_manager import GITIGNORE_CONTENT
        ws = tmp_path / "unborn"
        ws.mkdir()
        _git(ws, "init", "-q")
        private = ws / "Hive" / "pre-worker" / "t" / ".context" / "USER.md"
        private.parent.mkdir(parents=True)
        private.write_text("owner\n")
        (ws / "notes.md").write_text("hello\n")
        assert _git(ws, "add", "-A").returncode == 0  # a failed attempt staged it
        (ws / ".gitignore").write_text(GITIGNORE_CONTENT)
        WorkspaceAutoCommitHook()._smart_commit(str(ws), exclude=set())
        tracked = _git(ws, "ls-files").stdout.split()
        assert "notes.md" in tracked and ".gitignore" in tracked
        assert not [p for p in tracked if p.startswith("Hive/")], tracked
        assert _head_author(ws) == f"{FALLBACK}|{FALLBACK}"

    def test_backup_on_unborn_head_leaves_out_what_is_now_ignored(self, tmp_path, no_identity):
        ws = tmp_path / "unborn"
        ws.mkdir()
        _git(ws, "init", "-q")
        (ws / "big.bundle").write_text("x\n")
        (ws / "dump.sql").write_text("-- dump\n")
        assert _git(ws, "add", "-A").returncode == 0
        (ws / ".gitignore").write_text("*.bundle\n")
        engine = GitSyncEngine(ws)
        assert engine.git_add_all()
        assert engine.git_commit("backup: now")
        tracked = _git(ws, "ls-files").stdout.split()
        assert "dump.sql" in tracked and "big.bundle" not in tracked

    def test_everything_excluded_makes_no_commit_and_no_warning(self, repo, caplog):
        sibling = repo / "sibling_wip.md"
        sibling.write_text("in progress\n")
        with caplog.at_level(logging.INFO, logger="hooks.auto_commit_hook"):
            WorkspaceAutoCommitHook()._smart_commit(str(repo), exclude={str(sibling)})
        assert _commit_count(repo) == 1
        assert not [r for r in caplog.records if r.levelno >= logging.WARNING]
        assert not any("Auto-committed workspace" in r.getMessage() for r in caplog.records)


class TestGitSyncEngineWithoutIdentity:
    def test_backup_commit_uses_fallback_author(self, repo):
        (repo / "dump.sql").write_text("-- dump\n")
        engine = GitSyncEngine(repo)
        assert engine.git_add_all()
        sha = engine.git_commit("backup: now")
        assert sha and _commit_count(repo) == 2
        assert _head_author(repo) == f"{FALLBACK}|{FALLBACK}"

    def test_nothing_staged_returns_none_quietly(self, repo, caplog):
        with caplog.at_level(logging.WARNING, logger="core.git_sync_engine"):
            assert GitSyncEngine(repo).git_commit("backup: now") is None
        assert not caplog.records

    def test_backup_commit_failure_is_logged(self, repo, caplog):
        _failing_pre_commit(repo)
        (repo / "dump.sql").write_text("-- dump\n")
        engine = GitSyncEngine(repo)
        engine.git_add_all()
        with caplog.at_level(logging.WARNING, logger="core.git_sync_engine"):
            assert engine.git_commit("backup: now") is None
        assert any("pre-commit refused this commit" in r.getMessage() for r in caplog.records)


def test_no_identity_written_and_no_remote(repo, no_identity, tmp_path):
    """Every SwarmWS commit path leaves the global and repo config without an
    identity, adds no remote and pushes nothing."""
    from core.swarm_workspace_manager import SwarmWorkspaceManager

    fresh = tmp_path / "fresh"
    fresh.mkdir()
    assert SwarmWorkspaceManager()._ensure_git_repo(str(fresh)) is True
    (repo / "a.md").write_text("a\n")
    WorkspaceAutoCommitHook()._smart_commit(str(repo), exclude=set())
    (repo / "b.md").write_text("b\n")
    engine = GitSyncEngine(repo)
    engine.git_add_all()
    assert engine.git_commit("backup: now")

    assert no_identity.read_text() == NO_IDENTITY
    for r in (repo, fresh):
        assert _git(r, "config", "--local", "--get-regexp", r"^user\.(name|email)$").stdout == ""
        assert _git(r, "remote").stdout == ""
        assert not os.path.exists(r / ".git" / "refs" / "remotes")
