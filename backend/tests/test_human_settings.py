"""GET /api/human-settings (core/human_settings, routers/human_settings): every standing
setting only the person may change, with its current value and how to change it.

Method: a temp app config (AppConfigManager on a file in tmp_path), a temp ship policy (the
per-test data dir), a real checkout bound to a Brain, a Bot made the way the Bots tests make
one (tests/bots_fixtures), and the route served by a FastAPI app with only this router. The
toolkit is the per-test ``<data dir>/internal`` (conftest), with a made-up host.

Questions answered:
- each inventoried setting is returned with its current value, whether it is the default,
  where it comes from and the existing write route that changes it (the grant and CI reader
  command per repository, the delivery, the in-place markers, the toolkit, Elastic Workers,
  the resident Hives, the AWS account, each Bot's policy and pause, each Brain's visibility);
- a repository a toolkit profile delivers says so (grant and delivery from the toolkit);
- a part that cannot be read is named in ``problems`` and the others are still returned;
- a non-owner channel session is refused the route; an agent of the owner may read it;
- the reply is read only: reading it writes no policy and no config.
"""
from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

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


def test_each_setting_comes_with_its_value_and_how_to_change_it(ws, cfg, client, tmp_path):
    from core.bots import store
    repo = os.path.realpath(tmp_path / "widget")
    ship_policy.set_grant(PERSON, repo, "auto", "main")
    ship_policy.set_ci_command(PERSON, repo, "ci-read --repo widget")
    cfg.update({"worktree_inplace_markers": [{"parent": "src", "marker": "../ws.cfg"}],
                "hive_elastic_standby": False, "hive_agentcore_image": "example/image:1"})
    bf.ready_bot(ws)
    store.set_paused(bf.BOT, True)
    store.set_brain_visibility(ws, "Beta", "internal-ok")
    before_policy = ship_policy.policy_path().read_text()

    reply = _get(client)
    assert reply["problems"] == []
    assert reply["groups"] == ["delivery", "running", "hives", "aws", "bots", "inbox"]
    assert [r["group"] for r in reply["settings"]] == sorted(
        (r["group"] for r in reply["settings"]), key=reply["groups"].index)

    grant = _one(reply, "ship_grant", "widget")
    assert grant["value"] == "auto" and grant["source"] == "person" and not grant["is_default"]
    assert grant["scope"] == {"kind": "repository", "path": repo, "name": "widget",
                              "branch": "main", "brains": ["Alpha"]}
    assert grant["change"] == {"kind": "endpoint", "method": "PUT", "path": "/api/ship/grant",
                               "body": {"repo": repo, "ship": "auto | off"}}
    ci = _one(reply, "ci_command", "widget")
    assert ci["value"] == "ci-read --repo widget" and not ci["is_default"]
    assert ci["change"]["path"] == "/api/ship/ci-command"
    deliv = _one(reply, "delivery", "widget")
    assert deliv["value"] == {"method": "push"} and deliv["is_default"]

    markers = _one(reply, "worktree_inplace_markers")
    assert markers["value"] == [{"parent": "src", "marker": "../ws.cfg"}] and not markers["is_default"]
    assert markers["change"]["path"] == "/api/settings"
    toolkit = _one(reply, "internal_toolkit_dir")
    assert toolkit["is_default"] and toolkit["value"]["installed"] is False
    assert toolkit["change"] == {"kind": "file", "file": "config.json", "key": "internal_toolkit_dir"}

    standby = _one(reply, "hive_elastic_standby")
    assert standby["value"] is False and not standby["is_default"]
    assert standby["change"]["kind"] == "editor" and standby["change"]["editor"] == "swarm-out-settings"
    assert _one(reply, "hive_agentcore_image")["value"] == "example/image:1"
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
        assert r["what"].endswith(".") and r["change"]["kind"] in ("endpoint", "editor", "file")
    # read only
    assert ship_policy.policy_path().read_text() == before_policy


def test_a_repository_nobody_granted_reads_off_by_default(ws, client, tmp_path):
    reply = _get(client)
    grant = _one(reply, "ship_grant", "widget")
    assert grant["value"] == "off" and grant["is_default"] and grant["source"] == "default"
    assert _one(reply, "ci_command", "widget")["value"] is None
    assert not ship_policy.policy_path().exists()                  # nothing written


def test_a_toolkit_repository_says_its_grant_and_delivery_come_from_the_toolkit(ws, client, tmp_path):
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
    deliv = _one(reply, "delivery", "widget")
    assert deliv["source"] == "toolkit" and deliv["value"]["method"] == "command"
    assert deliv["toolkit_available"] is True
    # the person's own delivery hides the toolkit's: said as the person's, with the way back
    ship_policy.set_delivery(PERSON, os.path.realpath(tmp_path / "widget"), "push")
    deliv = _one(_get(client), "delivery", "widget")
    assert deliv["source"] == "person" and deliv["value"] == {"method": "push"}
    assert deliv["toolkit_available"] is True and not deliv["is_default"]
    profiles = _one(reply, "toolkit_profiles")
    assert profiles["value"] == [{"name": "example-internal", "hosts": ["git.example.test"],
                                  "kind": "internal", "delivers": True, "inplace_markers": []}]
    assert _one(reply, "internal_toolkit_dir")["value"]["installed"] is True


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
