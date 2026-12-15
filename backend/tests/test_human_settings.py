"""GET /api/human-settings (core/human_settings, routers/human_settings): the standing
decisions only the person makes, with their current value and how to change them.

Method: a temp app config (AppConfigManager on a file in tmp_path), a temp ship policy (the
per-test data dir), real checkouts bound to a Brain, a Bot made the way the Bots tests make
one (tests/bots_fixtures), a Hive row in the per-test database, and the route served by a
FastAPI app with only this router. The toolkit is the per-test ``<data dir>/internal``
(conftest), with a made-up host.

Questions answered:
- each listed setting is returned with its current value, whether it is the default, where
  it comes from and the existing write route that changes it (the grant per repository,
  Elastic Workers, the resident Hives, the AWS account, each Bot's policy and pause, each
  Brain's visibility);
- none of the six configuration settings (CI reader command, delivery, internal toolkit
  folder, its code hosts, in-place markers, Elastic Workers image) is listed, and an agent's
  write to each is still refused;
- a group whose feature is not in use (no Bot, no Inbox channel, no Hive) is absent;
- the ship grant comes with the rule most repositories follow, each row saying whether it
  follows it;
- a repository a toolkit profile delivers says its grant comes from the toolkit;
- a part that cannot be read is named in ``problems`` and the others are still returned;
- a non-owner channel session is refused the route; an agent of the owner may read it;
- the reply is read only: reading it writes no policy and no config.
"""
from __future__ import annotations

import json
import os
import subprocess

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from core import caller_identity, ship_policy
from core.caller_identity import Caller
from tests import bots_fixtures as bf

PERSON = caller_identity.PERSON


def _g(cwd, *a):
    return subprocess.run(["git", "-C", str(cwd), *a], check=True, capture_output=True,
                          text=True).stdout


@pytest.fixture()
def cfg(tmp_path, monkeypatch):
    from core.app_config_manager import AppConfigManager
    mgr = AppConfigManager(config_path=tmp_path / "cfg" / "config.json")
    monkeypatch.setattr(AppConfigManager, "_instance", mgr)
    return mgr


@pytest.fixture()
def ws(tmp_path, monkeypatch, cfg):
    """A workspace with the Brains Alpha and Beta, the Bot of tests/bots_fixtures, and a
    checkout ``widget`` bound to Alpha."""
    w = bf.make_workspace(tmp_path, monkeypatch)
    monkeypatch.delenv("SWARMWS", raising=False)
    origin = tmp_path / "origin.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(origin)], check=True)
    r = tmp_path / "widget"
    subprocess.run(["git", "clone", "-q", str(origin), str(r)], check=True, capture_output=True)
    (w / "Projects" / "Alpha" / "bindings.yaml").write_text(f"""bindings:
  - repo: widget
    kind: external
    clone: {origin}
    worktree: {r}
    delivery_contract: {{remote_kind: self-hosted-main, branch: main, review_path: local, auto_send: manual-push}}
""", encoding="utf-8")
    return w


@pytest.fixture()
def client():
    from routers.human_settings import router
    app = FastAPI()
    app.include_router(router)
    return TestClient(app)


def _get(client) -> dict:
    res = client.get("/api/human-settings")
    assert res.status_code == 200, res.text
    return res.json()


def _one(reply: dict, key: str, scope_name: str | None = None) -> dict:
    rows = [r for r in reply["settings"] if r["key"] == key
            and (scope_name is None or r["scope"].get("name") == scope_name)]
    assert len(rows) == 1, (key, scope_name, [r["id"] for r in reply["settings"]])
    return rows[0]


#: the person-only configuration values the tab does not list (module doc)
REMOVED = ("ci_command", "delivery", "internal_toolkit_dir", "toolkit_profiles",
           "worktree_inplace_markers", "hive_agentcore_image")


async def _add_hive(carrier: str = "ec2", name: str = "hive-1") -> None:
    from routers.hive import _conn
    async with _conn() as c:
        await c.execute("INSERT OR IGNORE INTO hive_accounts (id, account_id, label, auth_method, "
                        "auth_config, default_region, created_at) VALUES ('swarmai', '123456789012', "
                        "'test', 'swarmai', '{}', 'us-east-1', '2026-12-16T00:00:00')")
        await c.execute("INSERT INTO hive_instances (id, name, account_ref, status, carrier, created_at, "
                        "updated_at) VALUES (?, ?, 'swarmai', 'running', ?, ?, ?)",
                        (f"id-{name}", name, carrier, "2026-12-16T00:00:00", "2026-12-16T00:00:00"))
        await c.commit()


async def test_each_setting_comes_with_its_value_and_how_to_change_it(ws, cfg, tmp_path):
    from core import human_settings as hs
    from core.bots import store
    repo = os.path.realpath(tmp_path / "widget")
    ship_policy.set_grant(PERSON, repo, "auto", "main")
    ship_policy.set_ci_command(PERSON, repo, "ci-read --repo widget")
    cfg.update({"worktree_inplace_markers": [{"parent": "src", "marker": "../ws.cfg"}],
                "hive_elastic_standby": False, "hive_agentcore_image": "example/image:1"})
    bf.ready_bot(ws)
    store.set_paused(bf.BOT, True)
    store.set_brain_visibility(ws, "Beta", "internal-ok")
    await _add_hive()
    before_policy = ship_policy.policy_path().read_text()

    reply = await hs.collect()
    assert reply["problems"] == []
    assert reply["groups"] == ["delivery", "hives", "aws", "bots", "inbox"]
    assert [r["group"] for r in reply["settings"]] == sorted(
        (r["group"] for r in reply["settings"]), key=reply["groups"].index)
    assert {r["key"] for r in reply["settings"]} <= set(hs.SETTINGS)

    grant = _one(reply, "ship_grant", "widget")
    assert grant["value"] == "auto" and grant["source"] == "person" and not grant["is_default"]
    assert grant["scope"] == {"kind": "repository", "path": repo, "name": "widget",
                              "branch": "main", "brains": ["Alpha"]}
    assert grant["change"] == {"kind": "endpoint", "method": "PUT", "path": "/api/ship/grant",
                               "body": {"repo": repo, "ship": "auto | off"}}
    assert grant["follows_rule"] is True
    assert reply["rules"] == {"ship_grant": {"key": "ship_grant", "value": "auto", "source": "person",
                                            "count": 1, "total": 1}}

    standby = _one(reply, "hive_elastic_standby")
    assert standby["value"] is False and not standby["is_default"]
    assert standby["change"]["kind"] == "editor" and standby["change"]["editor"] == "swarm-out-settings"
    assert _one(reply, "hive_fleet")["is_default"]
    aws = _one(reply, "aws_account")
    assert aws["value"] is None and aws["change"]["editor"] == "aws-account"

    policy = _one(reply, "bot_policy", bf.BOT)
    assert "draft_reply" in policy["value"]["automatic"]
    assert "send_reply" not in policy["value"]["automatic"]
    assert policy["change"]["editor"] == "bot-settings" and policy["change"]["bot"] == bf.BOT
    assert policy["change"]["path"] == f"/api/bots/{bf.BOT}/policy"
    assert _one(reply, "bot_paused", bf.BOT)["value"] is True
    beta = _one(reply, "brain_visibility", "Beta")
    assert beta["value"] == "internal-ok" and not beta["is_default"]
    assert beta["change"]["path"] == "/api/bots/brain-visibility/Beta"
    assert _one(reply, "brain_visibility", "Alpha")["is_default"]

    # every row says what it is in one sentence, and names a way to change it
    for r in reply["settings"]:
        assert r["what"].endswith(".") and r["change"]["kind"] in ("endpoint", "editor")
    # read only
    assert ship_policy.policy_path().read_text() == before_policy


async def test_the_configuration_settings_are_not_listed(ws, cfg, tmp_path):
    from core import human_settings as hs
    from core import internal_toolkit as tk
    repo = os.path.realpath(tmp_path / "widget")
    ship_policy.set_ci_command(PERSON, repo, "ci-read --repo widget")
    cfg.update({"worktree_inplace_markers": [{"parent": "src", "marker": "../ws.cfg"}],
                "hive_agentcore_image": "example/image:1"})
    (tk.toolkit_dir() / "code-host-profiles").mkdir(parents=True)
    bf.ready_bot(ws)
    await _add_hive()
    reply = await hs.collect()
    keys = {r["key"] for r in reply["settings"]}
    assert keys and not keys & set(REMOVED), keys & set(REMOVED)
    assert not set(REMOVED) & set(hs.SETTINGS)
    assert "running" not in reply["groups"]
    assert "ci-read" not in json.dumps(reply) and "example/image" not in json.dumps(reply)


def _agent_client(router_module: str, monkeypatch):
    import importlib
    from tests.caller_helpers import AGENT, with_caller
    app = FastAPI()
    module = importlib.import_module(router_module)
    app.include_router(module.router, **({"prefix": "/api/settings"} if module.router.prefix == "" else {}))
    with_caller(app, AGENT)
    return TestClient(app)


def test_an_agents_write_to_each_unlisted_setting_is_still_refused(ws, cfg, tmp_path, monkeypatch):
    from core import internal_toolkit as tk
    from core import protected_paths as pp
    repo = str(os.path.realpath(tmp_path / "widget"))
    ship = _agent_client("routers.ship_push", monkeypatch)
    assert ship.put("/api/ship/ci-command", json={"repo": repo, "command": "ci-read"}).status_code == 403
    assert ship.put("/api/ship/delivery", json={"repo": repo, "method": "push"}).status_code == 403
    assert ship_policy.ci_command(repo) is None and not ship_policy.policy_path().exists()
    settings = _agent_client("routers.settings", monkeypatch)
    before = cfg.get("worktree_inplace_markers", [])
    for key, value in (("internal_toolkit_dir", str(tmp_path / "mine")),
                       ("worktree_inplace_markers", [{"parent": "src", "marker": "x"}]),
                       ("hive_agentcore_image", "example/other:2")):
        r = settings.put("/api/settings", json={key: value})
        assert r.status_code == 403, (key, r.status_code, r.text)
    assert cfg.get("worktree_inplace_markers", []) == before
    assert cfg.get("hive_agentcore_image", "") == ""
    # the toolkit's code host profiles are files no agent's file tool may write
    profile = (tk.toolkit_dir() / "code-host-profiles" / "example.yaml").as_posix()
    rules = [pp._rule_regex(r) for r in pp.toolkit_rules()]
    assert any(rx is not None and rx.match(profile) for rx in rules)


async def test_a_group_whose_feature_is_not_in_use_is_absent(ws, tmp_path):
    import shutil
    from core import human_settings as hs
    shutil.move(str(ws / "Bots"), str(tmp_path / "bots-aside"))     # no Bot
    reply = await hs.collect()
    groups = {r["group"] for r in reply["settings"]}
    assert groups == {"delivery", "aws"}, groups        # no Bot, no Inbox channel, no Hive
    assert reply["problems"] == []
    # each comes once its feature is in use
    shutil.move(str(tmp_path / "bots-aside"), str(ws / "Bots"))
    await _add_hive(carrier="ssh", name="desk")
    reply = await hs.collect()
    groups = {r["group"] for r in reply["settings"]}
    assert {"bots", "hives"} <= groups and "inbox" not in groups
    assert _one(reply, "ssh_machine", "desk")["change"]["path"] == "/api/hive/ssh/id-desk"


async def test_an_elastic_workers_row_alone_shows_the_hives(ws):
    from core import human_settings as hs
    await _add_hive(carrier="agentcore", name="elastic")
    reply = await hs.collect()
    assert _one(reply, "hive_elastic_standby")["group"] == "hives"


def test_the_grant_rule_is_the_one_most_repositories_follow():
    from core.human_settings import ship_grant_rule

    def g(name, value, source):
        return {"key": "ship_grant", "value": value, "source": source, "scope": {"name": name}}
    rows = [g("a", "auto", "toolkit"), g("b", "off", "person"), g("c", "auto", "toolkit"),
            g("d", "auto", "person"), {"key": "aws_account", "value": None, "source": "default"}]
    assert ship_grant_rule(rows) == {"key": "ship_grant", "value": "auto", "source": "toolkit",
                                     "count": 2, "total": 4}
    assert [r["follows_rule"] for r in rows[:4]] == [True, False, True, False]
    assert "follows_rule" not in rows[4]
    # a tie goes to the first repository's grant; no repository, no rule
    tie = [g("a", "off", "default"), g("b", "auto", "toolkit")]
    assert ship_grant_rule(tie)["value"] == "off"
    assert ship_grant_rule([]) is None


async def test_the_reply_carries_the_rule_and_only_the_differing_repositories_differ(ws, cfg, tmp_path):
    from core import human_settings as hs
    for name in ("gadget", "sprocket"):
        r = tmp_path / name
        subprocess.run(["git", "init", "-q", "-b", "main", str(r)], check=True)
        ship_policy.set_grant(PERSON, os.path.realpath(r), "off", "main")
    ship_policy.set_grant(PERSON, os.path.realpath(tmp_path / "widget"), "auto", "main")
    reply = await hs.collect()
    assert reply["rules"]["ship_grant"] == {"key": "ship_grant", "value": "off", "source": "person",
                                            "count": 2, "total": 3}
    differ = [r["scope"]["name"] for r in reply["settings"]
              if r["key"] == "ship_grant" and not r["follows_rule"]]
    assert differ == ["widget"]


def test_a_repository_nobody_granted_reads_off_by_default(ws, client, tmp_path):
    reply = _get(client)
    grant = _one(reply, "ship_grant", "widget")
    assert grant["value"] == "off" and grant["is_default"] and grant["source"] == "default"
    assert not ship_policy.policy_path().exists()                  # nothing written


def test_a_toolkit_repository_says_its_grant_comes_from_the_toolkit(ws, client, tmp_path):
    from core import internal_toolkit as tk
    kit = tk.toolkit_dir()
    (kit / "bin").mkdir(parents=True)
    (kit / "bin" / "deliver").write_text("#!/bin/sh\n")
    (kit / "bin" / "readback").write_text("#!/bin/sh\n")
    (kit / "code-host-profiles").mkdir()
    (kit / "code-host-profiles" / "example.yaml").write_text("""profiles:
  - name: example-internal
    hosts: ["git.example.test"]
    kind: internal
    delivery_contract: {remote_kind: self-hosted-main, review_path: example-review, auto_send: manual-push}
    delivery: {deliver: bin/deliver, readback: bin/readback}
""", encoding="utf-8")
    _g(tmp_path / "widget", "remote", "set-url", "origin", "ssh://git.example.test/team/widget.git")
    reply = _get(client)
    grant = _one(reply, "ship_grant", "widget")
    assert grant["value"] == "auto" and grant["source"] == "toolkit" and not grant["is_default"]
    assert reply["rules"]["ship_grant"]["source"] == "toolkit"
    assert not [r for r in reply["settings"] if r["key"] in REMOVED]


def test_a_part_that_cannot_be_read_is_named_and_the_rest_returned(ws, client, monkeypatch):
    from core import human_settings as hs

    def broken():
        raise RuntimeError("the account record cannot be read")
    monkeypatch.setattr(hs, "_BLOCKING", tuple((g, broken if g == "aws" else fn)
                                               for g, fn in hs._BLOCKING))
    reply = _get(client)
    # a fixed text: the exception's own words (paths, file excerpts) stay in the log
    assert {"group": "aws", "why": hs.UNREADABLE} in reply["problems"]
    assert "account record" not in json.dumps(reply)
    assert not [r for r in reply["settings"] if r["group"] == "aws"]
    assert _one(reply, "ship_grant", "widget")


def test_a_non_owner_channel_session_is_refused_and_an_owner_agent_may_read():
    from middleware.caller_identity import refusal
    restricted = Caller("agent", "s1", restricted=True)
    status, _detail = refusal("GET", "/api/human-settings", restricted)
    assert status == 403
    assert refusal("GET", "/api/human-settings", Caller("agent", "s1")) is None
    assert refusal("GET", "/api/human-settings", PERSON) is None


async def test_an_inbox_channel_is_listed_with_whether_it_is_read(ws):
    from core import human_settings as hs
    from database import db
    stamp = "2026-12-01T00:00:00Z"
    await db.inbox_put_source({
        "id": "feed-1", "kind": "feed", "backend": "feed", "category": "feed", "config": "{}",
        "enabled": 0, "interval_s": 3600, "cursor": None, "me": None, "can_send": 0,
        "health": "ok", "fix": "", "last_pull_at": None, "last_attempt_at": None,
        "last_error": "", "created_at": stamp, "updated_at": stamp})
    try:
        rows = [r for r in await hs._inbox() if r["scope"]["id"] == "feed-1"]
        assert len(rows) == 1 and rows[0]["value"] is False and not rows[0]["is_default"]
        assert rows[0]["change"] == {"kind": "editor", "editor": "bot-settings", "method": "PATCH",
                                     "path": "/api/inbox/sources/feed-1",
                                     "body": {"enabled": "true | false"}, "bot": "inbox"}
    finally:
        await db.inbox_delete_source("feed-1")
