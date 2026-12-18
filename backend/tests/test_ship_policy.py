"""Tests for core/ship_policy and its person-only routes (design
docs/design/2026-12-01-ship-loop.md §5.1, §8 invariants 7 and 8).

Questions answered:
- is the grant ``off`` with no answer, for a malformed file, an unknown value and on a Hive?
- is it written only by the person: ``set_grant`` and the routes refuse an agent, a job,
  the system and no caller before anything is written?
- does a file an older daemon wrote, with ``confirmed_ship_tables``, still load, and is
  the confirmation route gone?
- is the file on the protected-path list: a control file (so a sandboxed Bash, a job and
  a non-owner channel session are denied it), denied to every chat session's file tools
  (sandbox or not), and denied to a job's daemon writes?
Method: the real module and routes on a bare FastAPI app with the caller helper; a real
git checkout for the repository key; nothing else mocked.
"""
from __future__ import annotations

import json
import subprocess

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from core import caller_identity, protected_paths, ship_ledger, ship_policy
from core.caller_identity import PERSON
from tests.caller_helpers import AGENT, JOB, NOT_PERSON, with_caller


@pytest.fixture(autouse=True)
def _iso(tmp_path, monkeypatch):
    data = tmp_path / "appdata"
    data.mkdir()
    monkeypatch.setattr("config.get_app_data_dir", lambda: data)
    monkeypatch.delenv("SWARMAI_MODE", raising=False)


@pytest.fixture()
def repo(tmp_path, monkeypatch):
    r = tmp_path / "r"
    subprocess.run(["git", "init", "-q", "-b", "main", str(r)], check=True)
    subprocess.run(["git", "-C", str(r), "remote", "add", "origin",
                    "https://github.com/acme/widget.git"], check=True)
    r = r.resolve()
    monkeypatch.setattr(ship_ledger, "bound_repos", lambda: [(r, "main")])
    return r


def test_default_is_off(repo):
    assert ship_policy.ship_grant(repo) == "off"
    assert not ship_policy.policy_path().exists()


def test_person_grants_and_withdraws(repo, tmp_path):
    ship_policy.set_grant(PERSON, repo, "auto", "main", expect=ship_policy.grant_url(repo))
    assert ship_policy.ship_grant(repo) == "auto"
    # a worktree of the same origin reads the same grant
    wt = tmp_path / "wt"
    subprocess.run(["git", "init", "-q", str(wt)], check=True)
    subprocess.run(["git", "-C", str(wt), "remote", "add", "origin",
                    "git@github.com:acme/widget.git"], check=True)
    assert ship_policy.ship_grant(wt) == "auto"
    ship_policy.set_grant(PERSON, repo, "off")
    assert ship_policy.ship_grant(repo) == "off"


@pytest.mark.parametrize("caller", NOT_PERSON)
def test_nobody_but_the_person_writes_it(repo, caller):
    with pytest.raises(caller_identity.NotThePerson):
        ship_policy.set_grant(caller, repo, "auto", expect=ship_policy.grant_url(repo))
    assert not ship_policy.policy_path().exists()
    with pytest.raises(TypeError):
        ship_policy.set_grant(None, repo, "auto", expect=ship_policy.grant_url(repo))       # no caller is never the person


def test_bad_values_and_files_read_as_off(repo, monkeypatch):
    with pytest.raises(ship_policy.PolicyError):
        ship_policy.set_grant(PERSON, repo, "yes")
    path = ship_policy.policy_path()
    key = ship_ledger.repo_key(repo)
    path.write_text(json.dumps({"version": 1, "repos": {key: {"ship": "always"}}}))
    assert ship_policy.ship_grant(repo) == "off"
    path.write_text("{not json")
    assert ship_policy.ship_grant(repo) == "off"
    path.write_text(json.dumps({"version": 1, "repos": {key: {"ship": "auto"}}}))
    assert ship_policy.ship_grant(repo) == "auto"
    monkeypatch.setenv("SWARMAI_MODE", "hive")
    assert ship_policy.ship_grant(repo) == "off"


def test_an_unreadable_file_is_set_aside_never_overwritten(repo):
    path = ship_policy.policy_path()
    path.write_text("{garbage")
    ship_policy.set_grant(PERSON, repo, "auto", expect=ship_policy.grant_url(repo))
    asides = list(path.parent.glob(path.name + ".corrupt-*"))
    assert len(asides) == 1 and asides[0].read_text() == "{garbage"
    assert ship_policy.ship_grant(repo) == "auto"


def test_an_old_file_with_confirmed_ship_tables_loads(repo):
    """A policy file written while push-rule changes waited for the person's confirmation:
    the grant and the CI command read as before, the old field is ignored, and the next
    write by the person keeps the file readable."""
    path = ship_policy.policy_path()
    key = ship_ledger.repo_key(repo)
    path.write_text(json.dumps({"version": 1, "repos": {key: {
        "ship": "auto", "repo": str(repo), "branch": "main", "at": 1,
        "confirmed_ship_tables": [{"digest": "b" * 64, "landing": "l_x", "at": 1}],
        "ci_command": "ci-read --repo widget", "ci_command_at": 1}}}))
    assert ship_policy.ship_grant(repo) == "auto"
    assert ship_policy.grants_push(repo, "main") is True
    assert ship_policy.ci_command(repo) == "ci-read --repo widget"
    assert not hasattr(ship_policy, "confirmed_tables")
    assert not hasattr(ship_policy, "confirm_ship_table")
    ship_policy.set_grant(PERSON, repo, "off", "main")
    assert ship_policy.ship_grant(repo) == "off"
    assert not list(path.parent.glob(path.name + ".corrupt-*"))    # read, never set aside


def test_the_confirmation_route_is_gone(repo):
    client, _ = _client(PERSON)
    r = client.post("/api/ship/confirm-settings", json={"repo": str(repo), "landing": "l_x"})
    assert r.status_code in (404, 405)


# ── the routes ──────────────────────────────────────────────────────────────

def _client(caller):
    from routers.ship_push import router
    app = FastAPI()
    app.include_router(router)
    holder = with_caller(app, caller)
    return TestClient(app), holder


@pytest.mark.parametrize("caller", [AGENT, JOB, caller_identity.SYSTEM, caller_identity.NONE])
def test_grant_route_is_person_only(repo, caller):
    client, _ = _client(caller)
    r = client.put("/api/ship/grant", json={"repo": str(repo), "ship": "auto"})
    assert r.status_code == 403
    assert not ship_policy.policy_path().exists()


def test_grant_route_for_the_person(repo):
    client, _ = _client(PERSON)
    r = client.put("/api/ship/grant", json={"repo": str(repo), "ship": "auto",
                                            "url": ship_policy.grant_url(repo)})
    assert r.status_code == 200 and r.json()["ship"] == "auto"
    assert r.json()["url"] == "https://github.com/acme/widget.git"
    assert client.get("/api/ship/status", params={"repo": str(repo)}).json()["ship"] == "auto"
    assert client.put("/api/ship/grant", json={"repo": str(repo), "ship": "on"}).status_code == 422


def test_grant_route_refuses_a_url_other_than_the_origin(repo):
    client, _ = _client(PERSON)
    r = client.put("/api/ship/grant", json={"repo": str(repo), "ship": "auto",
                                            "url": "https://elsewhere.example.test/x.git"})
    assert r.status_code == 409 and "as shown" in r.json()["detail"]
    assert ship_policy.ship_grant(repo) == "off"


def test_grant_route_refuses_an_auto_grant_naming_no_url(repo):
    client, _ = _client(PERSON)
    r = client.put("/api/ship/grant", json={"repo": str(repo), "ship": "auto"})
    assert r.status_code == 409 and "none was given" in r.json()["detail"]
    assert ship_policy.ship_grant(repo) == "off"
    # turning it off needs no URL
    assert client.put("/api/ship/grant", json={"repo": str(repo), "ship": "off"}).status_code == 200


def test_routes_refuse_an_unbound_repo(repo, monkeypatch):
    monkeypatch.setattr(ship_ledger, "bound_repos", lambda: [])
    client, _ = _client(PERSON)
    assert client.put("/api/ship/grant", json={"repo": str(repo), "ship": "auto"}).status_code == 404


# ── the protected-path list ─────────────────────────────────────────────────

def test_policy_file_is_a_protected_control_file():
    rule = protected_paths.ship_policy_rule()
    assert rule == protected_paths.rule_path(ship_policy.policy_path())
    assert rule in protected_paths.control_rules()
    assert rule in protected_paths.job_write_denied_rules()
    assert protected_paths.job_denied(ship_policy.policy_path())


@pytest.mark.parametrize("sandbox", [False, True])
def test_every_chat_session_denies_its_file_tools_the_policy(sandbox):
    from unittest.mock import MagicMock

    from core.prompt_builder import PromptBuilder, restricted_session_policy
    cfg = MagicMock()
    values = {"sandbox_enabled_default": sandbox}
    cfg.get = MagicMock(side_effect=lambda key, default=None: values.get(key, default))
    want = f"Edit({protected_paths.ship_policy_rule()})"
    for kwargs in ({}, {"restricted": restricted_session_policy()}):
        s = PromptBuilder(config=cfg)._chat_cli_settings("claude-sonnet-4-6", None, **kwargs)
        deny = s["permissions"]["deny"]
        assert want in deny and deny.count(want) == 1


def test_a_grant_kept_under_the_path_key_still_holds_once_the_origin_is_read(tmp_path, monkeypatch):
    # an ssh:// origin was keyed by its checkout's path before core/task_repos read that
    # form: the grant given then still holds, and the person's next write moves it
    r = tmp_path / "internal"
    subprocess.run(["git", "init", "-q", "-b", "main", str(r)], check=True)
    r = r.resolve()
    # granted then (an earlier daemon needed no URL for it): written as it stored it
    with ship_policy._update() as data:
        data["repos"][ship_ledger.repo_key(r)] = {"ship": "auto", "repo": str(r), "branch": "main",
                                                  "at": 1}
    ship_policy.set_ci_command(PERSON, r, "ci-read --repo internal")
    path_key = ship_ledger.repo_key(r)
    assert path_key.startswith("local-internal-")
    subprocess.run(["git", "-C", str(r), "remote", "add", "origin",
                    "ssh://git.example.com:2222/pkg/Internal"], check=True)
    key = ship_ledger.repo_key(r)
    assert key != path_key and ship_ledger.earlier_key(r) == path_key
    assert ship_policy.ship_grant(r) == "auto" and ship_policy.grants_push(r, "main")
    assert ship_policy.ci_command(r) == "ci-read --repo internal"
    ship_policy.set_ci_command(PERSON, r, "ci-read --repo internal2")
    repos = json.loads(ship_policy.policy_path().read_text())["repos"]
    assert path_key not in repos and repos[key]["ship"] == "auto" and repos[key]["branch"] == "main"
    assert ship_policy.ship_grant(r) == "auto" and ship_policy.ci_command(r) == "ci-read --repo internal2"
    # an origin key's own entry is never shadowed by a path-keyed one
    ship_policy.set_grant(PERSON, r, "off")
    assert ship_policy.ship_grant(r) == "off"
