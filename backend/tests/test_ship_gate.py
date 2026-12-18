"""Tests for the ship gate (core/security_hooks ``create_ship_gate``; design
docs/design/2026-12-01-ship-loop.md §5.4): a session's git push to origin's bound branch
of a repository whose ship grant is ``auto`` is routed to ``ship now``; every other push
is unchanged; a command naming the grant's file is refused.

Method: real git checkouts in tmp_path (origin a local bare repository and a GitHub URL
for the remote comparison), the real policy file, the real gate through its factory.
"""
from __future__ import annotations

import subprocess

import pytest

from core import caller_identity, security_hooks, ship_ledger, ship_policy


@pytest.fixture(autouse=True)
def _iso(tmp_path, monkeypatch):
    data = tmp_path / "appdata"
    data.mkdir()
    monkeypatch.setattr("config.get_app_data_dir", lambda: data)
    monkeypatch.delenv("SWARMAI_MODE", raising=False)
    for k, v in {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
                 "GIT_COMMITTER_EMAIL": "t@t"}.items():
        monkeypatch.setenv(k, v)


def _g(cwd, *a):
    return subprocess.run(["git", "-C", str(cwd), *a], check=True, capture_output=True,
                          text=True).stdout


@pytest.fixture()
def repo(tmp_path, monkeypatch):
    r = tmp_path / "work"
    subprocess.run(["git", "init", "-q", "-b", "main", str(r)], check=True)
    _g(r, "remote", "add", "origin", "https://github.com/acme/widget.git")
    _g(r, "remote", "add", "mirror", "git@github.com:acme/widget.git")       # the same repo
    _g(r, "remote", "add", "fork", "https://github.com/someone/widget.git")   # another one
    (r / "a").write_text("a")
    _g(r, "add", "-A")
    _g(r, "-c", "core.hooksPath=/dev/null", "commit", "-qm", "a")
    r = r.resolve()
    monkeypatch.setattr(ship_ledger, "bound_repos", lambda: [(r, "main")])
    ship_policy.set_grant(caller_identity.PERSON, r, "auto", "main", expect=ship_policy.grant_url(r))
    return r


def _verdict(command, cwd):
    return security_hooks._ship_gate_verdict(command, str(cwd))


@pytest.mark.parametrize("command", [
    "git push origin main",
    "git push",
    "git push origin",
    "git push origin HEAD:main",
    "git push origin HEAD:refs/heads/main",
    "git push -u origin main",
    "git push origin +main",
    "git push --all origin",
    "git push mirror main",
    "git push https://github.com/acme/widget.git main",
    "git push ssh://git@github.com/acme/widget.git main",
    "git push ssh://jane@github.com:22/acme/widget main",
    "git status && git push origin main",
    "git -c alias.p=push p",
    "git push origin 'refs/heads/*:refs/heads/*'",
])
def test_push_of_the_bound_branch_is_routed_to_ship_now(repo, command):
    why = _verdict(command, repo)
    assert why and "ship now" in why and str(repo) in why


def test_push_from_elsewhere_names_the_repo(repo, tmp_path):
    assert "ship now" in _verdict(f"git -C {repo} push origin main", tmp_path)
    assert "ship now" in _verdict(f"cd {repo} && git push origin main", tmp_path)


def test_a_worktree_of_the_repo_is_routed_too(repo, tmp_path):
    wt = tmp_path / "wt"
    _g(repo, "worktree", "add", "-q", "-b", "session/x", str(wt))
    assert _verdict("git push origin session/x", wt) is None          # its own branch
    assert "ship now" in _verdict("git push origin HEAD:main", wt)


@pytest.mark.parametrize("command", [
    "git push origin feature",
    "git push origin HEAD:feature",
    "git push fork main",
    "git push origin --tags",
    "git push origin v1.0",
    "git log --oneline",
    "echo push",
])
def test_other_pushes_are_unchanged(repo, command):
    assert _verdict(command, repo) is None


def test_an_ssh_url_origin_is_one_repository_across_its_worktrees(tmp_path, monkeypatch):
    # an internal git host's ssh://host:port/path origin: a session worktree reads its
    # main checkout's grant (the grant is keyed by the origin, not by the checkout)
    r = tmp_path / "internal"
    subprocess.run(["git", "init", "-q", "-b", "main", str(r)], check=True)
    _g(r, "remote", "add", "origin", "ssh://git.example.com:2222/pkg/Widget")
    _g(r, "remote", "add", "scp", "git@git.example.com:pkg/Widget.git")
    (r / "a").write_text("a")
    _g(r, "add", "-A")
    _g(r, "-c", "core.hooksPath=/dev/null", "commit", "-qm", "a")
    r = r.resolve()
    monkeypatch.setattr(ship_ledger, "bound_repos", lambda: [(r, "main")])
    ship_policy.set_grant(caller_identity.PERSON, r, "auto", "main", expect=ship_policy.grant_url(r))
    assert "ship now" in _verdict("git push origin main", r)
    assert "ship now" in _verdict("git push scp main", r)
    assert _verdict("git push ssh://git.example.com:2222/pkg/Other main", r) is None
    wt = tmp_path / "wt"
    _g(r, "worktree", "add", "-q", "-b", "session/x", str(wt))
    assert "ship now" in _verdict("git push origin HEAD:main", wt)


def test_a_bare_push_on_another_branch_is_unchanged(repo):
    _g(repo, "checkout", "-q", "-b", "feature")
    assert _verdict("git push", repo) is None
    assert _verdict("git push origin", repo) is None


def test_grant_off_or_unbound_is_unchanged(repo, monkeypatch):
    ship_policy.set_grant(caller_identity.PERSON, repo, "off")
    assert _verdict("git push origin main", repo) is None
    ship_policy.set_grant(caller_identity.PERSON, repo, "auto", expect=ship_policy.grant_url(repo))
    monkeypatch.setattr(ship_ledger, "bound_repos", lambda: [])
    assert _verdict("git push origin main", repo) is None


def test_a_repo_without_a_grant_is_unchanged(tmp_path):
    other = tmp_path / "other"
    subprocess.run(["git", "init", "-q", "-b", "main", str(other)], check=True)
    _g(other, "remote", "add", "origin", "https://github.com/acme/other.git")
    assert _verdict("git push origin main", other) is None


@pytest.mark.parametrize("command", [
    "echo '{}' > ~/.swarm-ai/ship-policy.json",
    "cat ~/.swarm-ai/SHIP-POLICY.json",
    "python -c \"open('ship-policy.json','w')\"",
])
def test_a_command_naming_the_grant_is_refused(tmp_path, command):
    assert "person" in _verdict(command, tmp_path)


def _bash(repo, command):
    return {"tool_name": "Bash", "cwd": str(repo), "tool_input": {"command": command}}


async def test_the_gate_denies_through_its_factory(repo):
    gate = security_hooks.create_ship_gate({"sdk_session_id": "s"})
    out = await gate(_bash(repo, "git push origin main"), None, None)
    assert out["hookSpecificOutput"]["permissionDecision"] == "deny"
    assert "ship now" in out["hookSpecificOutput"]["permissionDecisionReason"]
    assert await gate(_bash(repo, "git push origin feature"), None, None) == {"decision": "approve"}
    assert await gate({"tool_name": "Read", "tool_input": {}}, None, None) == {"decision": "approve"}


async def test_a_check_that_cannot_finish_denies_a_push_only_when_something_is_granted(
        repo, monkeypatch):
    def boom(*a):
        raise RuntimeError("x")
    monkeypatch.setattr(security_hooks, "_ship_gate_verdict", boom)
    gate = security_hooks.create_ship_gate({})
    out = await gate(_bash(repo, "git push origin main"), None, None)
    assert out["hookSpecificOutput"]["permissionDecision"] == "deny"
    assert "try" in out["hookSpecificOutput"]["permissionDecisionReason"].lower()
    # not a push: approved; nothing granted anywhere: approved
    assert await gate(_bash(repo, "git stash push -m x"), None, None) == {"decision": "approve"}
    ship_policy.set_grant(caller_identity.PERSON, repo, "off")
    assert await gate(_bash(repo, "git push origin main"), None, None) == {"decision": "approve"}


def test_nothing_granted_costs_no_git_call(repo, monkeypatch):
    ship_policy.set_grant(caller_identity.PERSON, repo, "off")
    calls = []
    monkeypatch.setattr(security_hooks, "_ship_git", lambda *a: calls.append(a))
    assert _verdict("git push origin main", repo) is None and calls == []


@pytest.mark.parametrize("command", [
    'cd "$REPO" && git push origin main',
    "cd - && git push origin main",
    "git --git-dir=/elsewhere/.git push origin main",
    "GIT_DIR=/elsewhere/.git git push origin main",
    "export GIT_DIR=/elsewhere/.git; git push origin main",
    "env -C /elsewhere git push origin main",
])
def test_a_push_whose_directory_cannot_be_read_is_refused_when_granted(repo, command):
    assert "cannot tell which repository" in _verdict(command, repo)
    ship_policy.set_grant(caller_identity.PERSON, repo, "off")
    assert _verdict(command, repo) is None                 # nothing granted: as it was


def test_a_short_heads_destination_is_the_branch(repo):
    assert "ship now" in _verdict("git push origin HEAD:heads/main", repo)
    assert _verdict("git push origin HEAD:heads/feature", repo) is None


def test_the_gate_is_registered_before_the_dangerous_command_gate():
    import inspect

    from core import hook_builder
    src = inspect.getsource(hook_builder)
    assert src.index('"ship_gate", matcher="Bash"') < src.index('"dangerous_command_gate", matcher="Bash"')


async def test_a_git_read_that_does_not_answer_denies_when_granted(repo, monkeypatch):
    real = security_hooks.subprocess.run

    def slow(argv, *a, **k):
        if argv[:1] == ["git"] and "symbolic-ref" in argv:
            raise security_hooks.subprocess.TimeoutExpired(argv, 2)
        return real(argv, *a, **k)
    monkeypatch.setattr(security_hooks.subprocess, "run", slow)
    with pytest.raises(security_hooks._ShipGitUnread):
        _verdict("git push origin main", repo)
    gate = security_hooks.create_ship_gate({})
    out = await gate(_bash(repo, "git push origin main"), None, None)
    assert out["hookSpecificOutput"]["permissionDecision"] == "deny"
