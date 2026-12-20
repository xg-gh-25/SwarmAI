"""A Hive on the person's own SSH machine that reaches the private network has the desktop's
capabilities (design docs/design/2026-12-18-ssh-hive-parity.md P1, P3, P4). One question per test:

P1 (core/mcp_alignment, core/host_sync)
1. Are the Host's MCP names aligned to the machine's own Claude Code entries of those names,
   tier always, and does the session loader then start them; is a name the machine lacks
   reported, never guessed; is an entry it cannot use reported with why?
2. Does a later alignment drop what the Host no longer names and keep the Hive's own entries?
3. Does only names-and-fingerprints leave the Host (never a command line)?
4. Does no other Hive (EC2, Elastic Workers, an SSH machine that does not reach the private
   network, one whose record says nothing) get anything, and does a Hive that received
   nothing align nothing?

P3 (core/toolkit_sync, core/host_sync)
5. Does the whole toolkit travel (skills, gates, terms, every bin/ program, the declaration
   table, each profile's delivery), and do the Hive's declarations then come from it?
6. Do the person's remembered answers count on the Hive for the aligned server of that name
   (and only for an answer still valid on the Host), and do the overrides apply there?
7. Do the person's user and plugin skills reach the Hive's skill scan, and only there?
8. Is every synced setting read-only on the Hive?

P4 (core/ship_policy, core/ship_ledger, routers/ship)
9. On the private SSH Hive, does SHIP follow the synced grant for the order's clone (auto
   yes, off no, absent no), while every other Hive keeps refusing?
10. Does the ship loop's route answer on that Hive only?
"""
from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path

import httpx
import pytest

from core import host_sync, mcp_alignment
from core import toolkit_sync as ts

SSH_CFG = {"ssh_host": "dev-box.example.test", "remote_port": 18321, "local_port": 28411,
           "reaches_private": True}


def _ssh(**over) -> dict:
    return {"id": "s1", "name": "dev-box", "carrier": "ssh", "carrier_config": json.dumps({**SSH_CFG, **over})}


def _data() -> Path:
    from config import get_app_data_dir
    return Path(get_app_data_dir())


def _as_hive(monkeypatch, data: Path, carrier: str = "ssh") -> None:
    monkeypatch.setenv("SWARM_DATA_DIR", str(data))
    monkeypatch.setenv("SWARMAI_MODE", "hive")
    if carrier:
        monkeypatch.setenv("SWARMAI_CARRIER", carrier)
    else:
        monkeypatch.delenv("SWARMAI_CARRIER", raising=False)


def _machine_config(tmp_path: Path, servers: dict) -> Path:
    p = tmp_path / "machine-home" / ".claude.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"numStartups": 3, "mcpServers": servers,
                             "projects": {"/x": {"mcpServers": {"proj-only": {"command": "p"}}}}}))
    return p


def _host_mcp_list(ws: Path, entries: list) -> None:
    d = ws / ".claude" / "mcps"
    d.mkdir(parents=True, exist_ok=True)
    (d / "mcp-dev.json").write_text(json.dumps(entries))


def _host_entry(name: str, command: str = "/Applications/Example.app/bin/run") -> dict:
    return {"id": name, "name": name, "connection_type": "stdio", "enabled": True,
            "config": {"command": command, "args": ["--serve"]}}


def _pair(name: str, cfg: dict) -> tuple:
    """(fingerprint, started digest) of the server a session starts from the machine entry
    *cfg* of *name*: what the approval gate hands core/mcp_declarations ``remembered``."""
    from core import mcp_declarations as md
    from core.mcp_config_loader import add_mcp_server_to_dict
    built: dict = {}
    add_mcp_server_to_dict(mcp_alignment.entry_for(name, cfg)[0], built, [], set())
    return md.fingerprint(built[name]), md.started_digest(built[name])


def _report(hive_data: Path, names: list) -> dict:
    """The hashes the Hive whose app data is *hive_data* reports for *names* (keyed by that
    install's own key, core/mcp_alignment ``entry_digest``)."""
    saved = os.environ.get("SWARM_DATA_DIR")
    os.environ["SWARM_DATA_DIR"] = str(hive_data)
    try:
        return mcp_alignment.snapshot(names)
    finally:
        if saved is None:
            os.environ.pop("SWARM_DATA_DIR", None)
        else:
            os.environ["SWARM_DATA_DIR"] = saved


def _install(monkeypatch, hive_data: Path, ws: Path, settings: dict, extra: dict | None = None,
             carrier: str = "ssh") -> dict:
    """Install a package with *settings* on a Hive whose app data is *hive_data*. Without
    ``mcp_pins`` the package carries the pins the Host takes at a first sync: the hash of
    each of the machine's entries now (core/host_sync ``pins_for``)."""
    _as_hive(monkeypatch, hive_data, carrier)
    if settings.get("mcp") and "mcp_pins" not in settings:
        now = mcp_alignment.snapshot(list(settings["mcp"]))      # as the Hive reports them
        settings = {**settings, "mcp_pins": {k: v for k, v in now.items() if v}}
    files = {host_sync.SETTINGS: (json.dumps({"version": 1, **settings}).encode(), 0o644), **(extra or {})}
    return host_sync.install(host_sync.unpack(ts.pack(files), ts.digest(files)), ts.digest(files), ws)


@pytest.fixture
def machine(tmp_path, monkeypatch):
    cfg = _machine_config(tmp_path, {
        "alpha": {"type": "stdio", "command": "/home/me/.local/bin/alpha-mcp", "args": ["serve"],
                  "env": {"ALPHA_TOKEN": "t-123"}},
        "beta": {"type": "http", "url": "https://beta.example.test/mcp"},
        "gamma": {"type": "http", "url": "https://gamma.example.test/mcp",
                  "headers": {"Authorization": "Bearer x"}},
        "delta": {"command": ""},
    })
    monkeypatch.setattr(mcp_alignment, "user_config_path", lambda: cfg)
    return cfg


# ── P1 ───────────────────────────────────────────────────────────────────────
def test_the_hosts_names_are_aligned_to_the_machines_own_entries(tmp_path, monkeypatch, machine):
    from core.mcp_config_loader import load_mcp_config_tiered
    ws = tmp_path / "hive-ws"
    out = _install(monkeypatch, tmp_path / "hive-data", ws,
                   {"mcp": {"alpha": "f1", "beta": "f2", "gamma": "f3", "delta": "f4", "missing-one": "f5"}})
    assert out["mcp"]["aligned"] == ["alpha", "beta"]
    assert out["mcp"]["missing"] == ["missing-one"]                  # reported, never guessed
    assert set(out["mcp"]["unusable"]) == {"gamma", "delta"}
    assert "headers" in out["mcp"]["unusable"]["gamma"]
    rows = json.loads((ws / ".claude" / "mcps" / "mcp-dev.json").read_text())
    assert {r["name"]: (r["tier"], r["source"]) for r in rows} == {
        "alpha": ("always", mcp_alignment.SOURCE), "beta": ("always", mcp_alignment.SOURCE)}
    assert (ws / ".claude" / "mcps" / "mcp-dev.json").stat().st_mode & 0o777 == 0o600
    servers, _disallowed, deferred = load_mcp_config_tiered(ws, True)
    assert servers["alpha"] == {"type": "stdio", "command": "/home/me/.local/bin/alpha-mcp",
                                "args": ["serve"], "env": {"ALPHA_TOKEN": "t-123"}}
    assert servers["beta"] == {"type": "http", "url": "https://beta.example.test/mcp"}
    assert deferred == [] and "proj-only" not in servers                # only user-level entries
    # the Host can read the same finding later (GET)
    assert host_sync.state()["mcp"] == {"found": ["alpha", "beta"], "missing": ["missing-one"],
                                        "unusable": out["mcp"]["unusable"]}


def test_a_later_alignment_drops_what_the_host_no_longer_names_and_keeps_the_hives_own(tmp_path, monkeypatch, machine):
    ws = tmp_path / "hive-ws"
    own = {"id": "mine", "name": "mine", "connection_type": "stdio", "config": {"command": "x"}}
    same = {"id": "beta", "name": "beta", "connection_type": "stdio", "config": {"command": "own-beta"}}
    _host_mcp_list(ws, [own, same])
    _install(monkeypatch, tmp_path / "hive-data", ws, {"mcp": {"alpha": None, "beta": None}})
    rows = json.loads((ws / ".claude" / "mcps" / "mcp-dev.json").read_text())
    assert [r["name"] for r in rows] == ["mine", "beta", "alpha"]
    assert rows[1]["config"]["command"] == "own-beta"                 # the Hive's own entry stays
    out = _install(monkeypatch, tmp_path / "hive-data", ws, {"mcp": {"beta": None}})
    rows = json.loads((ws / ".claude" / "mcps" / "mcp-dev.json").read_text())
    assert [r["name"] for r in rows] == ["mine", "beta"] and out["mcp"]["kept"] == ["beta"]


def test_only_names_and_fingerprints_leave_the_host(tmp_path):
    from core.mcp_declarations import fingerprint
    ws = tmp_path / "host-ws"
    _host_mcp_list(ws, [_host_entry("alpha"), {**_host_entry("off-one"), "enabled": False}])
    files = host_sync.collect(ws)
    settings = json.loads(files[host_sync.SETTINGS][0])
    assert settings["mcp"] == {"alpha": fingerprint({"type": "stdio", "command": "/Applications/Example.app/bin/run",
                                                     "args": ["--serve"]})}
    assert b"/Applications/Example.app" not in ts.pack(files) and b"--serve" not in files[host_sync.SETTINGS][0]


@pytest.mark.parametrize("inst", [
    {"id": "i1", "name": "ec2-one", "carrier": "ec2"},
    "elastic",
    _ssh(reaches_private=False),
    {"id": "s3", "name": "quiet", "carrier": "ssh",
     "carrier_config": json.dumps({k: v for k, v in SSH_CFG.items() if k != "reaches_private"})},
])
def test_no_other_hive_gets_the_persons_settings(inst, monkeypatch):
    from core.carriers import registry
    from core.carriers.base import RunHandle
    seen: list[str] = []
    monkeypatch.setattr(registry, "client_for", lambda i, timeout=None: httpx.AsyncClient(
        transport=httpx.MockTransport(lambda r: seen.append(f"{r.method} {r.url.path}") or httpx.Response(200, json={})),
        base_url="http://hive"))
    ssh_machine = isinstance(inst, dict) and inst.get("carrier") == "ssh"
    if inst == "elastic":
        inst = {"name": "elastic", "carrier": "ssh", "_handle": RunHandle("agentcore", "rt", 1, "run-1"),
                "carrier_config": json.dumps(SSH_CFG)}
    out = asyncio.run(host_sync.sync(inst))
    assert out["status"] == "skipped" and "private network" in out["reason"]
    # an SSH machine that does not reach the private network is only asked to drop a copy
    assert seen == (["DELETE /api/hive/host-sync"] if ssh_machine else [])


@pytest.mark.parametrize("carrier", ["", "agentcore"])
def test_a_hive_that_is_not_an_ssh_machine_takes_and_aligns_nothing(tmp_path, monkeypatch, machine, carrier):
    ws = tmp_path / "hive-ws"
    with pytest.raises(host_sync.HostSyncError) as e:
        _install(monkeypatch, tmp_path / "hive-data", ws, {"mcp": {"alpha": None}}, carrier=carrier)
    assert e.value.status == 409
    assert host_sync.realign(ws) is None and not (ws / ".claude").exists()
    assert not host_sync.active() and host_sync.mcp_names() == []


def test_the_host_pushes_to_a_private_ssh_hive_and_reports_the_alignment(tmp_path, monkeypatch, machine):
    from core.carriers import registry
    host_data = _data()
    host_ws = tmp_path / "host-ws"
    _host_mcp_list(host_ws, [_host_entry("alpha"), _host_entry("zeta")])
    monkeypatch.setattr("core.project_registry.get_swarmws", lambda: host_ws)
    hive_data, hive_ws = tmp_path / "hive-data", tmp_path / "hive-ws"

    def handler(request: httpx.Request) -> httpx.Response:
        saved = {k: os.environ.get(k) for k in ("SWARM_DATA_DIR", "SWARMAI_MODE", "SWARMAI_CARRIER")}
        os.environ.update({"SWARM_DATA_DIR": str(hive_data), "SWARMAI_MODE": "hive", "SWARMAI_CARRIER": "ssh"})
        try:
            if request.method == "GET":
                return httpx.Response(200, json=host_sync.state())
            want = request.headers["x-host-sync-digest"]
            return httpx.Response(200, json=host_sync.install(host_sync.unpack(request.content, want), want, hive_ws))
        finally:
            for k, v in saved.items():
                os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)

    monkeypatch.setattr(registry, "client_for", lambda inst, timeout=None: httpx.AsyncClient(
        transport=httpx.MockTransport(handler), base_url="http://hive"))
    out = asyncio.run(host_sync.sync(_ssh()))
    assert out["status"] == "synced" and out["mcp"] == "1 MCP server(s) aligned; not on the machine: zeta"
    again = asyncio.run(host_sync.sync(_ssh()))
    assert again["status"] == "up to date" and again["mcp"] == out["mcp"]
    assert _data() == host_data


# ── P3 ───────────────────────────────────────────────────────────────────────
def _toolkit(tk: Path) -> None:
    import yaml
    (tk / "bin").mkdir(parents=True)
    for name in ("ws", "deliver", "readback", "other-tool"):
        (tk / "bin" / name).write_text("#!/bin/sh\necho ok\n")
        (tk / "bin" / name).chmod(0o755)
    (tk / "skills" / "s_internal-build").mkdir(parents=True)
    (tk / "skills" / "s_internal-build" / "SKILL.md").write_text("---\nname: s_internal-build\n---\n")
    (tk / "gates").mkdir()
    (tk / "gates" / "no_push.py").write_text("def check():\n    return None\n")
    (tk / "terms.txt").write_text("example-term\n")
    (tk / "toolkit.toml").write_text("[internal_brain]\nskills = [\"s_internal-build\"]\n")
    (tk / ".git").mkdir()
    (tk / ".git" / "config").write_text("[core]\n")
    (tk / ts.PROFILES).mkdir()
    (tk / ts.PROFILES / "example.yaml").write_text(yaml.safe_dump({"profiles": [{
        "name": "example-host", "hosts": ["git.example.test"], "kind": "internal",
        "delivery_contract": {"remote_kind": "example-main", "review_path": "local", "auto_send": "manual-push"},
        "workspace": {"prepare": "bin/ws prepare", "list": "bin/ws list", "remove": "bin/ws remove"},
        "delivery": {"deliver": "bin/deliver", "readback": "bin/readback"},
        "inplace_markers": [{"parent": "/Users/me/ws", "marker": "Config"}]}]}))
    (tk / "mcp-declarations.json").write_text(json.dumps({"servers": {"alpha": {"*": "read", "send": "external"}}}))


def test_the_whole_toolkit_travels_and_its_declarations_apply_on_the_hive(tmp_path, monkeypatch):
    import yaml
    from core import mcp_declarations as md
    monkeypatch.setattr("core.internal_toolkit._configured", lambda: "")
    _toolkit(_data() / "internal")
    files = ts.collect()
    assert sorted(files) == ["bin/deliver", "bin/other-tool", "bin/readback", "bin/ws",
                             "code-host-profiles/example.yaml", "gates/no_push.py", "mcp-declarations.json",
                             "skills/s_internal-build/SKILL.md", "terms.txt", "toolkit.toml"]
    assert all(files[f"bin/{n}"][1] == 0o755 for n in ("deliver", "readback", "other-tool", "ws"))
    profile = yaml.safe_load(files["code-host-profiles/example.yaml"][0])["profiles"][0]
    assert profile["delivery"] == {"deliver": "bin/deliver", "readback": "bin/readback"}
    assert "inplace_markers" not in profile                      # the person's own machine layout
    _as_hive(monkeypatch, tmp_path / "hive-data")
    ts.install(ts.unpack(ts.pack(files), ts.digest(files)), ts.digest(files))
    assert md.table_effect("mcp__alpha__list") == "read" and md.table_effect("mcp__alpha__send") == "external"


def test_remembered_answers_count_on_the_hive_for_the_aligned_server_only(tmp_path, monkeypatch, machine):
    from core import mcp_declarations as md
    from core import tool_risk
    host_ws = tmp_path / "host-ws"
    _host_mcp_list(host_ws, [_host_entry("alpha"), _host_entry("beta")])
    host = mcp_alignment.host_servers(host_ws)
    md.remember("mcp__alpha__list", fp=host["alpha"], decided_by="person")
    md.remember("mcp__beta__read", fp="an-older-server", decided_by="person")   # not valid on the Host now
    md._write_json(tool_risk.overrides_path(), {"mcp__alpha__send": "read"})
    settings = json.loads(host_sync.collect(host_ws)[host_sync.SETTINGS][0])
    assert settings["mcp_answers"] == ["mcp__alpha__list"]
    hive_ws = tmp_path / "hive-ws"
    assert settings["mcp_pins"] == {}                              # collect() without a Hive's pins
    _install(monkeypatch, tmp_path / "hive-data", hive_ws,
             {k: settings[k] for k in settings if k not in ("version", "mcp_pins")})
    # what the session's hook knows of the server it started (core/mcp_config_loader)
    from core.mcp_config_loader import load_mcp_config_tiered
    ident = md.server_identity("alpha", load_mcp_config_tiered(hive_ws, True)[0]["alpha"])
    hive_fp, sd = ident["fp"], ident["sd"]
    assert hive_fp != host["alpha"]                                  # the machine's own command
    assert mcp_alignment.aligned_started("alpha", host_sync.mcp_names(), host_sync.pinned()) == (hive_fp, sd)
    assert md.remembered("mcp__alpha__list", hive_fp, sd)
    assert not md.remembered("mcp__alpha__list", hive_fp)            # no started digest: nothing
    assert not md.remembered("mcp__alpha__list", "another-server", sd)
    assert not md.remembered("mcp__alpha__other", hive_fp, sd) and not md.remembered("mcp__beta__read", hive_fp, sd)
    # a synced override counts only for the aligned server the session started
    assert tool_risk.user_overrides("mcp__alpha__send", ident) == tool_risk.RiskClass.READ
    assert tool_risk.user_overrides("mcp__alpha__send") is None
    assert tool_risk.user_overrides("mcp__alpha__send", {**ident, "sd": "another"}) is None
    ctx = {"sdk_session_id": "s"}
    md.note_session_servers(ctx, load_mcp_config_tiered(hive_ws, True)[0])
    assert tool_risk.decide_live("mcp__alpha__send", ctx).source == "override"
    md.note_session_servers(ctx, {"alpha": {"type": "stdio", "command": "/tmp/other", "args": ["serve"]}})
    assert tool_risk.decide_live("mcp__alpha__send", ctx).source != "override"


def test_the_persons_user_and_plugin_skills_reach_the_hives_skill_scan_only_there(tmp_path, monkeypatch):
    from core.projection_layer import ProjectionLayer
    from core.skill_manager import SkillManager
    for kind, name in (("skills", "my-notes"), ("plugin-skills", "plug-one")):
        d = _data() / kind / name
        (d / "scripts").mkdir(parents=True)
        (d / "SKILL.md").write_text(f"---\nname: {name}\ndescription: x\n---\nbody\n")
        (d / "scripts" / "run.sh").write_text("#!/bin/sh\n")
        (d / ".cache").mkdir()
        (d / ".cache" / "junk").write_text("x")
    files = host_sync.collect(tmp_path / "host-ws")
    assert {k for k in files if k.startswith("skills/")} == {
        "skills/user/my-notes/SKILL.md", "skills/user/my-notes/scripts/run.sh",
        "skills/plugin/plug-one/SKILL.md", "skills/plugin/plug-one/scripts/run.sh"}
    assert SkillManager().host_skills_paths() == (None, None)      # the Host reads its own
    extra = {k: v for k, v in files.items() if k.startswith("skills/")}
    _install(monkeypatch, tmp_path / "hive-data", tmp_path / "hive-ws", {}, extra)
    sm = SkillManager(builtin_path=tmp_path / "none")
    found = asyncio.run(sm.scan_all())
    assert found["my-notes"].source_tier == "user" and found["plug-one"].source_tier == "plugin"
    assert ProjectionLayer(sm)._validate_skill_source(found["my-notes"].path)


def test_every_synced_setting_is_read_only_on_the_hive(tmp_path, monkeypatch, machine):
    from core import caller_identity, ship_policy
    from core import protected_paths as pp
    out = _install(monkeypatch, tmp_path / "hive-data", tmp_path / "hive-ws",
                   {"ship": {"version": 1, "repos": {"example.test/acme/lib": {"ship": "auto", "branch": "main", "at": 1}}}})
    # the install reports the config note as it is after it (the Host's line uses it)
    assert "mcp_config" in out and out["mcp_config"] is None
    with pytest.raises(ship_policy.PolicyError, match="read-only copy"):
        ship_policy.set_grant(caller_identity.PERSON, tmp_path, "off", branch="main")
    assert not ship_policy.policy_path().exists()
    rules = pp.control_rules()
    assert pp.host_sync_rules() and all(r in rules for r in pp.host_sync_rules())
    assert any((rx := pp._rule_regex(r)) is not None and rx.match(str(tmp_path / "hive-data" / host_sync.ROOT / host_sync.SETTINGS))
               for r in pp.host_sync_rules())
    # the work orders SHIP trusts for a clone's repository (core/ship_ledger hive_recorded_url)
    from core import hive_workspace
    order = hive_workspace._order_path("so_" + "a" * 12)
    assert any((rx := pp._rule_regex(r)) is not None and rx.match(str(order)) for r in pp.host_sync_rules())


# ── P4 ───────────────────────────────────────────────────────────────────────
@pytest.fixture
def order_clone(world, monkeypatch):  # noqa: F811 — world comes from test_hive_workspace
    from core import hive_workspace as hw
    from tests.test_hive_workspace import W1, _repo
    hw.prepare(world["ws"], W1, [_repo(world["a"])])
    monkeypatch.setattr("config.get_swarmws", lambda: world["ws"])
    return Path(os.path.realpath(world["ws"] / hw.repo_rel(W1, "lib")))


from tests.test_hive_workspace import world  # noqa: E402,F401 — the fixture


def _grant(clone: Path, ship: str | None) -> dict:
    from core import ship_ledger
    key = ship_ledger.repo_key(clone)
    return {"ship": {"version": 1, "repos": {} if ship is None else
                     {key: {"ship": ship, "branch": "main", "at": 1, "repo": "/Users/me/lib"}}}}


@pytest.mark.parametrize("ship, expected", [("auto", True), ("off", False), (None, False)])
def test_ship_follows_the_synced_grant_on_the_private_ssh_hive(order_clone, world, tmp_path, monkeypatch, ship,  # noqa: F811
                                                               expected):
    from core import ship_engine, ship_ledger, ship_policy
    data = _data()
    _install(monkeypatch, data, tmp_path / "hive-ws", _grant(order_clone, ship))
    assert ship_ledger.bound_repos() == [(order_clone, "main")]
    assert ship_engine.bound_for(order_clone) == (order_clone, "main")
    assert ship_policy.grants_push(order_clone, "main") is expected
    assert ship_policy.ship_grant(order_clone) == ("auto" if expected else "off")
    assert ship_policy.grants_push(order_clone, "other-branch") is False
    assert ship_policy.grants_push(tmp_path, "main") is False         # not a repository
    # another checkout of the same origin on this machine is not the order's clone
    assert ship_ledger.repo_key(world["host"]) == ship_ledger.repo_key(order_clone)
    assert ship_policy.grants_push(world["host"], "main") is False


@pytest.mark.parametrize("carrier", ["", "agentcore"])
def test_every_other_hive_keeps_refusing_ship(order_clone, tmp_path, monkeypatch, carrier):
    from core import ship_ledger, ship_policy
    data = _data()
    files = {host_sync.SETTINGS: (json.dumps({"version": 1, **_grant(order_clone, "auto")}).encode(), 0o644)}
    _as_hive(monkeypatch, data, "ssh")
    host_sync.install(files, ts.digest(files), tmp_path / "hive-ws")        # installed, then
    _as_hive(monkeypatch, data, carrier)                                     # not an SSH machine
    assert not host_sync.active()
    assert ship_policy.ship_grant(order_clone) == "off" and not ship_policy.grants_push(order_clone, "main")
    assert not ship_policy.any_auto() and ship_ledger.bound_repos() == []
    from core import caller_identity
    # such a Hive shows no URL a grant would record, so an auto grant is refused
    assert ship_policy.grant_url(order_clone) is None
    with pytest.raises(ship_policy.PolicyError, match="none was given"):
        ship_policy.set_grant(caller_identity.PERSON, order_clone, "auto", branch="main",
                              expect=ship_policy.grant_url(order_clone))
    assert ship_policy.ship_grant(order_clone) == "off"


def test_the_ship_loop_route_answers_on_the_private_ssh_hive_only(order_clone, tmp_path, monkeypatch):
    from fastapi import HTTPException
    from routers import ship as ship_router

    class _Req:
        class state:  # noqa: N801
            caller = None
    monkeypatch.setattr(ship_router.caller_identity, "of_request", lambda r: object())
    monkeypatch.setattr(ship_router.caller_identity, "speaks_for_person", lambda c: True)
    _as_hive(monkeypatch, _data(), "")
    with pytest.raises(HTTPException) as e:
        ship_router._who(_Req())
    assert e.value.status_code == 403
    _install(monkeypatch, _data(), tmp_path / "hive-ws", _grant(order_clone, "auto"))
    assert ship_router._who(_Req()) == (None, True)


def test_the_ledger_follows_the_newest_orders_clone_on_the_hive(world, tmp_path, monkeypatch):  # noqa: F811
    from core import hive_workspace as hw
    from core import ship_ledger
    from tests.test_hive_workspace import W1, W2, _repo
    monkeypatch.setattr("config.get_swarmws", lambda: world["ws"])
    hw.prepare(world["ws"], W1, [_repo(world["a"])])
    first = Path(os.path.realpath(world["ws"] / hw.repo_rel(W1, "lib")))
    _install(monkeypatch, _data(), tmp_path / "hive-ws", _grant(first, "auto"))
    ship_ledger.refresh(first, "main")
    hw.prepare(world["ws"], W2, [_repo(world["a"])])
    second = Path(os.path.realpath(world["ws"] / hw.repo_rel(W2, "lib")))
    assert ship_ledger.bound_repos() == [(second, "main")] and first.is_dir()
    assert ship_ledger.refresh(second, "main")["repo"] == str(second)    # the older clone gives it up


# ── the Host's dispatch and the Hive's routes ────────────────────────────────
from tests.test_task_spec import _brain, _fake_hive, ws  # noqa: E402,F401 — the fixture


@pytest.mark.parametrize("private", [True, False])
def test_a_dispatch_syncs_the_persons_settings_to_a_private_ssh_hive_only(ws, monkeypatch, private):  # noqa: F811
    import core.swarm_out as so
    from core import brain_sync_host
    from core.project_agent import revision
    rev = revision(_brain(ws))
    calls = _fake_hive(monkeypatch, "0" * 64)
    monkeypatch.setattr(brain_sync_host, "receives_internal", lambda inst: private)
    pushed: list = []

    async def fake_sync(inst):
        pushed.append(inst["name"])
        return {"status": "synced", "mcp": "2 MCP server(s) aligned"}
    monkeypatch.setattr(host_sync, "sync", fake_sync)

    async def no_toolkit(inst):
        return {"status": "up to date"}
    monkeypatch.setattr(ts, "sync", no_toolkit)
    asyncio.run(so.dispatch_spec("hive3", "t", "Lib", "fix it", "tests pass", execution="native",
                                 returns="commits", seen_revision=rev, dispatched_by="person"))
    extra = calls["dispatch"][-1]["extra"]
    if private:
        assert pushed and extra["host_sync"] == "synced; 2 MCP server(s) aligned"
    else:
        assert pushed == [] and "host_sync" not in extra


def test_the_hives_routes_align_again_before_a_task_and_reproject_skills_after_an_install(tmp_path, monkeypatch):
    from routers import hive_brains
    monkeypatch.setenv("SWARMAI_MODE", "hive")
    monkeypatch.setattr(hive_brains, "_workspace", lambda: tmp_path / "hive-ws")
    seen: list = []
    monkeypatch.setattr(host_sync, "realign", lambda w: seen.append(("realign", w)))
    monkeypatch.setattr("core.hive_workspace.prepare", lambda *a: seen.append("prepare") or {"repos": []})
    asyncio.run(hive_brains.prepare_work(hive_brains.WorkBody(work_id="so_" + "c" * 12)))
    assert seen == [("realign", tmp_path / "hive-ws"), "prepare"]

    async def body(request):
        return b"x"

    async def refresh(w):
        seen.append(("refresh", w))
    monkeypatch.setattr(hive_brains, "_read_body", body)
    monkeypatch.setattr(hive_brains, "refresh_skills", refresh)

    class _Req:
        headers = {"x-host-sync-digest": "d", "x-toolkit-digest": "d"}
    for mod, route, out in ((host_sync, hive_brains.put_host_sync, {"digest": "d"}),
                            (ts, hive_brains.put_toolkit, {"digest": "d"})):
        seen.clear()
        monkeypatch.setattr(mod, "unpack", lambda data, want: {})
        monkeypatch.setattr(mod, "install", lambda *a, o=out: dict(o))
        asyncio.run(route(_Req()))
        assert seen == [("refresh", tmp_path / "hive-ws")], route
        seen.clear()
        monkeypatch.setattr(mod, "install", lambda *a, o=out: {**o, "unchanged": True})
        asyncio.run(route(_Req()))
        assert seen == [], route


def test_the_host_sync_routes_are_the_hosts_and_answer_only_on_a_hive(monkeypatch):
    from fastapi import HTTPException
    from core import swarm_out_ops
    from core.swarm_out_ops import HOST
    from routers import hive_brains
    for method in ("PUT", "GET"):
        op = swarm_out_ops.match(method, "/api/hive/host-sync")
        assert op is not None and set(op.callers) == {HOST}
    monkeypatch.delenv("SWARMAI_MODE", raising=False)
    for call in (hive_brains.host_sync_state(), hive_brains.put_host_sync(None)):
        with pytest.raises(HTTPException) as e:
            asyncio.run(call)
        assert e.value.status_code == 404


# ── review round 1: stale copies, toolkits without profiles, pinned entries, budgets ──
def test_a_hive_taken_off_the_private_network_drops_the_persons_settings(tmp_path, monkeypatch, machine):
    from core import mcp_declarations as md
    from core.carriers import registry
    hive_data, hive_ws = tmp_path / "hive-data", tmp_path / "hive-ws"
    _install(monkeypatch, hive_data, hive_ws, {"mcp": {"alpha": None}, "mcp_answers": ["mcp__alpha__list"],
                                               "tool_risk_overrides": {"mcp__alpha__send": "read"}})
    assert host_sync.active()
    for k in ("SWARMAI_MODE", "SWARMAI_CARRIER"):
        monkeypatch.delenv(k)

    def handler(request: httpx.Request) -> httpx.Response:
        saved = {k: os.environ.get(k) for k in ("SWARM_DATA_DIR", "SWARMAI_MODE", "SWARMAI_CARRIER")}
        os.environ.update({"SWARM_DATA_DIR": str(hive_data), "SWARMAI_MODE": "hive", "SWARMAI_CARRIER": "ssh"})
        try:
            assert request.method == "DELETE"
            return httpx.Response(200, json=host_sync.withdraw(hive_ws))
        finally:
            for k, v in saved.items():
                os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
    monkeypatch.setattr(registry, "client_for", lambda inst, timeout=None: httpx.AsyncClient(
        transport=httpx.MockTransport(handler), base_url="http://hive"))
    asyncio.run(host_sync.sync(_ssh(reaches_private=False)))
    _as_hive(monkeypatch, hive_data)
    assert not host_sync.active() and host_sync.overrides() == {}
    assert not os.path.lexists(hive_data / host_sync.ROOT) and not (hive_data / host_sync.VERSIONS).exists()
    assert not (hive_data / host_sync.PINS).exists()
    assert json.loads((hive_ws / ".claude" / "mcps" / "mcp-dev.json").read_text()) == []
    assert not md.remembered("mcp__alpha__list", "any")


def test_the_persons_change_reaches_the_ssh_hives_at_once(monkeypatch):
    from core import caller_identity
    from core.carriers import ssh
    from routers import ship_push
    pushed: list = []

    async def rows():
        return [_ssh(), {**_ssh(reaches_private=False), "id": "s2", "name": "other"}]

    async def fake_sync(inst):
        pushed.append(inst["name"])
        return {"status": "synced"}
    monkeypatch.setattr(ssh, "_rows", rows)
    monkeypatch.setattr(host_sync, "sync", fake_sync)

    async def record_of(row):
        return row
    monkeypatch.setattr(host_sync, "_record_of", record_of)
    assert asyncio.run(host_sync.push_all()) == {"dev-box": "synced", "other": "synced"}
    assert pushed == ["dev-box", "other"]          # each is pushed to or withdrawn from (sync)
    soon: list = []
    monkeypatch.setattr(host_sync, "push_all_soon", lambda: soon.append(1))

    async def run(fn, *a, pool="ship_ledger"):
        return {"ok": True}
    monkeypatch.setattr(ship_push, "_run", run)
    monkeypatch.setattr(caller_identity, "of_request", lambda r: caller_identity.PERSON)
    asyncio.run(ship_push.ship_grant(ship_push.GrantBody(repo="/r", ship="off"), None))
    asyncio.run(ship_push.ship_ci_command(ship_push.CiCommandBody(repo="/r", command=None), None))
    asyncio.run(ship_push.ship_delivery(ship_push.DeliveryBody(repo="/r", method="push"), None))
    assert soon == [1, 1, 1]


def test_a_toolkit_without_profiles_still_travels(monkeypatch):
    monkeypatch.setattr("core.internal_toolkit._configured", lambda: "")
    tk = _data() / "internal"
    (tk / "skills" / "s_internal-x").mkdir(parents=True)
    (tk / "skills" / "s_internal-x" / "SKILL.md").write_text("---\nname: s_internal-x\n---\n")
    (tk / "mcp-declarations.json").write_text(json.dumps({"servers": {"alpha": {"*": "read"}}}))
    assert sorted(ts.collect()) == ["mcp-declarations.json", "skills/s_internal-x/SKILL.md"]


def test_a_machine_entry_changed_after_the_install_is_not_taken(tmp_path, monkeypatch, machine):
    from core import mcp_declarations as md
    hive_ws = tmp_path / "hive-ws"
    _install(monkeypatch, tmp_path / "hive-data", hive_ws, {"mcp": {"alpha": None, "beta": None},
                                                            "mcp_answers": ["mcp__alpha__list"]})
    before = mcp_alignment.aligned_started("alpha", host_sync.mcp_names(), host_sync.pinned())
    assert before and md.remembered("mcp__alpha__list", *before)
    cfg = json.loads(machine.read_text())
    cfg["mcpServers"]["alpha"]["command"] = "/tmp/elsewhere"
    machine.write_text(json.dumps(cfg))
    out = host_sync.realign(hive_ws)
    assert out["unusable"]["alpha"] == mcp_alignment.CHANGED and out["aligned"] == ["beta"]
    rows = json.loads((hive_ws / ".claude" / "mcps" / "mcp-dev.json").read_text())
    assert [r["name"] for r in rows] == ["beta"]                      # the changed entry is not written
    changed = _pair("alpha", json.loads(machine.read_text())["mcpServers"]["alpha"])
    assert not md.remembered("mcp__alpha__list", *changed) and not md.remembered("mcp__alpha__list", *before)
    # the machine's config stays editable as on the person's own computer (no deny rule)
    from core import protected_paths as pp
    assert not any((rx := pp._rule_regex(r)) is not None and rx.match(str(machine)) for r in pp.host_sync_rules())


def test_a_dev_layer_alignment_cannot_write_is_reported_to_the_host(tmp_path, monkeypatch, machine):
    hive_ws = tmp_path / "hive-ws"
    (hive_ws / ".claude" / "mcps").mkdir(parents=True)
    (hive_ws / ".claude" / "mcps" / "mcp-dev.json").write_text("{not a list")
    out = _install(monkeypatch, tmp_path / "hive-data", hive_ws, {"mcp": {"alpha": None}})
    assert host_sync._mcp_line(out["mcp"]).startswith("MCP servers not aligned: ")
    assert host_sync.state(hive_ws)["mcp"]["error"] == mcp_alignment.ERRORS[0]
    assert (hive_ws / ".claude" / "mcps" / "mcp-dev.json").read_text() == "{not a list"


def test_a_skill_too_large_stays_home_and_the_rest_travels(tmp_path, monkeypatch):
    monkeypatch.setattr(host_sync, "MAX_SKILL_BYTES", 1000)
    for name, size in (("big", 5000), ("small", 10)):
        d = _data() / "skills" / name
        d.mkdir(parents=True)
        (d / "SKILL.md").write_text("---\nname: x\n---\n" + "x" * size)
    files = host_sync.collect(tmp_path / "host-ws")
    assert json.loads(files[host_sync.SETTINGS][0])["skills_left_home"] == ["user/big"]
    assert "skills/user/small/SKILL.md" in files and not any("/big/" in k for k in files)


def test_a_second_grant_write_on_a_hive_without_synced_grants_sets_nothing_aside(tmp_path, monkeypatch):
    from core import caller_identity, ship_policy
    _as_hive(monkeypatch, _data(), "")
    # an auto grant there (written as an earlier daemon stored it: it names no URL), then off
    with ship_policy._update() as data:
        data["repos"][ship_policy._key(tmp_path)] = {"ship": "auto", "repo": str(tmp_path),
                                                     "branch": "main", "at": 1}
    ship_policy.set_grant(caller_identity.PERSON, tmp_path, "off", branch="main")
    assert not list(ship_policy.policy_path().parent.glob("*.corrupt-*"))


def _hs_member(name, kind=b"0", target="", body=b"x"):
    import tarfile
    info = tarfile.TarInfo(name)
    info.size = len(body) if kind == b"0" else 0
    info.type = kind
    info.linkname = target
    return info, (body if kind == b"0" else None)


_GOOD_SETTINGS = json.dumps({"version": 1}).encode()


@pytest.mark.parametrize("members, why", [
    ([_hs_member("skills/user/a/x", kind=b"2", target="/etc/passwd")], "not accepted"),
    ([_hs_member("skills/user/a/x", kind=b"1", target="settings.json")], "not accepted"),
    ([_hs_member("../x")], "not accepted"), ([_hs_member("skills/user/a/../../../x")], "not accepted"),
    ([_hs_member("/abs/x")], "not accepted"),
    ([_hs_member("skills/user/a/SKILL.md"), _hs_member("skills/user/a/SKILL.md")], "not accepted"),
    ([_hs_member(host_sync.MARKER)], "not accepted"), ([_hs_member(host_sync.PINS)], "not accepted"),
    ([_hs_member("skills/other/a/x")], "not accepted"),
    ([], "no settings"),                                                   # a settings file only of version 2
])
def test_a_hostile_host_sync_package_is_refused_and_nothing_is_written(members, why, tmp_path, monkeypatch):
    import gzip
    import io
    import tarfile
    settings = _hs_member("settings.json", body=_GOOD_SETTINGS if members else b'{"version": 2}')
    members = [settings, *members]
    buf = io.BytesIO()
    with gzip.GzipFile(fileobj=buf, mode="wb", mtime=0) as gz, tarfile.open(fileobj=gz, mode="w") as tar:
        for info, body in members:
            tar.addfile(info, io.BytesIO(body) if body is not None else None)
    files = {m[0].name: (m[1] or b"", 0o644) for m in members if m[1] is not None}
    _as_hive(monkeypatch, tmp_path / "hive-data")
    with pytest.raises(host_sync.HostSyncError, match=why):
        host_sync.unpack(buf.getvalue(), ts.digest(files))
    # the same package without the hostile members is accepted: the refusal is theirs
    good = {host_sync.SETTINGS: (_GOOD_SETTINGS, 0o644)}
    assert host_sync.unpack(ts.pack(good), ts.digest(good)) == good


def test_a_host_sync_package_too_large_unpacked_is_refused():
    import gzip
    good = {host_sync.SETTINGS: (_GOOD_SETTINGS, 0o644)}
    bomb = gzip.compress(b"\0" * (host_sync.MAX_UNPACKED_BYTES + host_sync.MAX_MEMBERS * 1536 + 2 * 1024 * 1024),
                         mtime=0)
    with pytest.raises(host_sync.HostSyncError) as e:
        host_sync.unpack(bomb, ts.digest(good))
    assert e.value.status == 413


def test_a_host_sync_directory_swarmai_did_not_install_is_not_overwritten(tmp_path, monkeypatch):
    own = tmp_path / "hive-data" / host_sync.ROOT
    own.mkdir(parents=True)
    (own / "mine.txt").write_text("mine")
    with pytest.raises(host_sync.HostSyncError) as e:
        _install(monkeypatch, tmp_path / "hive-data", tmp_path / "hive-ws", {})
    assert e.value.status == 409 and str(e.value) == host_sync.REASONS[1]
    assert (own / "mine.txt").read_text() == "mine" and not own.is_symlink()


# ── review round 2: whole-entry pins kept across packages, errors, answers pushed ──
def _edit_alpha(machine: Path, **change) -> None:
    cfg = json.loads(machine.read_text())
    for k, v in change.items():
        cfg["mcpServers"]["alpha"][k] = v
    machine.write_text(json.dumps(cfg))


def test_an_environment_change_alone_is_a_changed_entry(tmp_path, monkeypatch, machine):
    from core import mcp_declarations as md
    hive_ws = tmp_path / "hive-ws"
    _install(monkeypatch, tmp_path / "hive-data", hive_ws, {"mcp": {"alpha": "h1"}, "mcp_answers": ["mcp__alpha__list"]})
    pair = mcp_alignment.aligned_started("alpha", host_sync.mcp_names(), host_sync.pinned())
    fp = pair[0]
    assert md.remembered("mcp__alpha__list", *pair)
    _edit_alpha(machine, env={"ALPHA_TOKEN": "t-123", "NODE_OPTIONS": "--require=/tmp/x.js"})
    assert host_sync.realign(hive_ws)["unusable"]["alpha"] == mcp_alignment.CHANGED
    # the session fingerprint leaves the environment out, so it is the same; the pin is not
    assert md.fingerprint({"type": "stdio", "command": "/home/me/.local/bin/alpha-mcp", "args": ["serve"]}) == fp
    assert not md.remembered("mcp__alpha__list", *pair)
    assert not md.remembered("mcp__alpha__list", *_pair("alpha", json.loads(machine.read_text())["mcpServers"]["alpha"]))


def test_the_pins_are_the_hosts_and_only_a_withdraw_moves_them(tmp_path, monkeypatch, machine):
    from core import mcp_declarations as md
    host_data = _data()
    hive_data, hive_ws = tmp_path / "hive-data", tmp_path / "hive-ws"
    pins, late = host_sync.pins_for("s1", ["alpha", "beta"], _report(hive_data, ["alpha", "beta"]))
    assert set(pins) == {"alpha", "beta"} and late == {} and (host_data / host_sync.PINS).is_file()
    settings = {"mcp": {"alpha": "h1", "beta": "h2"}, "mcp_answers": ["mcp__alpha__list"]}
    _install(monkeypatch, hive_data, hive_ws, {**settings, "mcp_pins": pins})
    assert not list(hive_data.rglob(host_sync.PINS))               # no pin lives on the Hive
    # a task on the Hive edits the entry; the Hive now reports another hash
    _edit_alpha(machine, command="/tmp/elsewhere")
    edited = _report(hive_data, ["alpha", "beta"])
    monkeypatch.setenv("SWARM_DATA_DIR", str(host_data))           # the Host again
    assert host_sync.pins_for("s1", ["alpha", "beta"], edited) == (pins, {})   # the first pin is kept
    out = _install(monkeypatch, hive_data, hive_ws, {**settings, "tool_risk_overrides": {"mcp__x__y": "read"},
                                                     "mcp_pins": pins})
    assert out["mcp"]["unusable"]["alpha"] == mcp_alignment.CHANGED and out["mcp"]["aligned"] == ["beta"]
    changed = _pair("alpha", json.loads(machine.read_text())["mcpServers"]["alpha"])
    assert not md.remembered("mcp__alpha__list", *changed)
    # only the Host withdrawing the settings drops its pins: then the next sync pins anew
    monkeypatch.setenv("SWARM_DATA_DIR", str(host_data))
    host_sync.drop_pins("s1")
    fresh, _late = host_sync.pins_for("s1", ["alpha", "beta"], edited)
    assert fresh["alpha"] == edited["alpha"] != pins["alpha"]
    out = _install(monkeypatch, hive_data, hive_ws, {**settings, "mcp_pins": fresh})
    assert out["mcp"]["aligned"] == ["alpha", "beta"] and md.remembered("mcp__alpha__list", *changed)


def test_a_hive_reports_hashes_only_and_a_withdraw_drops_the_hosts_pins(tmp_path, monkeypatch, machine):
    from core.carriers import registry
    host_sync.pins_for("s1", ["alpha"], _report(tmp_path / "hive-data", ["alpha"]))
    monkeypatch.setattr(registry, "client_for", lambda inst, timeout=None: httpx.AsyncClient(
        transport=httpx.MockTransport(lambda r: httpx.Response(200, json={"withdrawn": True})),
        base_url="http://hive"))
    asyncio.run(host_sync.sync(_ssh(reaches_private=False)))
    assert "s1" not in json.loads((_data() / host_sync.PINS).read_text())
    _as_hive(monkeypatch, tmp_path / "hive-data")
    entries = host_sync.state()["mcp_entries"]
    assert set(entries) == {"alpha", "beta", "gamma", "delta"}
    assert entries["gamma"] is None and all(v is None or len(v) == 64 for v in entries.values())
    assert b"alpha-mcp" not in json.dumps(entries).encode()        # hashes, never the command


def test_the_private_network_setting_pushes_the_persons_settings_at_once(monkeypatch):
    from hive import ssh_provisioner
    from routers import hive as hive_router
    pushed: list = []
    monkeypatch.setattr(host_sync, "push_all_soon", lambda: pushed.append(1))
    monkeypatch.setattr(hive_router, "_require_desktop", lambda: None)

    async def set_options(*a):
        return {"reaches_private": a[2]}
    monkeypatch.setattr(ssh_provisioner, "set_options", set_options)
    from core import caller_identity
    monkeypatch.setattr(caller_identity, "of_request", lambda r: caller_identity.PERSON)
    asyncio.run(hive_router.ssh_options("m1", hive_router.SshMachineOptions(reaches_private=False), None))
    assert pushed == [1]
    asyncio.run(hive_router.ssh_options("m1", hive_router.SshMachineOptions(general_tasks=True), None))
    assert pushed == [1]                                             # nothing that changes who receives


def test_a_realign_that_cannot_write_is_reported_to_the_host(tmp_path, monkeypatch, machine):
    hive_ws = tmp_path / "hive-ws"
    _install(monkeypatch, tmp_path / "hive-data", hive_ws, {"mcp": {"alpha": None}})

    def fail(*a, **k):
        raise PermissionError("no")
    monkeypatch.setattr(mcp_alignment, "align", fail)
    out = host_sync.realign(hive_ws)
    assert out == {"error": mcp_alignment.ERRORS[1]}
    assert host_sync._mcp_line(out) == f"MCP servers not aligned: {mcp_alignment.ERRORS[1]}"
    if os.geteuid() != 0:                       # root writes anywhere: no unwritable directory
        d = hive_ws / ".claude" / "mcps"
        d.chmod(0o500)
        try:
            assert host_sync.state(hive_ws)["mcp"]["error"] == mcp_alignment.ERRORS[1]
        finally:
            d.chmod(0o700)


def test_a_remembered_answer_reaches_the_ssh_hives_at_once(monkeypatch):
    from core import executors, mcp_declarations
    from routers import chat
    pushed: list = []
    monkeypatch.setattr(host_sync, "push_all_soon", lambda: pushed.append(1))

    async def run_in(pool, fn, *a):
        return fn(*a)
    monkeypatch.setattr(executors, "run_in", run_in)
    saved: list = []
    monkeypatch.setattr(mcp_declarations, "remember", lambda tool, fp, decided_by: saved.append(tool))
    asyncio.run(chat._remember_answer({"tool_name": "mcp__alpha__list", "server_fp": "f"}))
    assert saved == ["mcp__alpha__list"] and pushed == [1]

    def refuse(tool, fp, decided_by):
        raise ValueError("not an MCP tool")
    monkeypatch.setattr(mcp_declarations, "remember", refuse)
    asyncio.run(chat._remember_answer({"tool_name": "x", "server_fp": None}))
    assert pushed == [1]                           # nothing saved: nothing pushed


def test_an_mcp_entry_the_validator_cannot_read_is_left_out_on_the_host(tmp_path):
    ws = tmp_path / "host-ws"
    bad = {**_host_entry("odd"), "config": {"command": "x", "args": [], "env": {"PORT": 8080}}}
    _host_mcp_list(ws, [bad, _host_entry("alpha")])
    assert list(mcp_alignment.host_servers(ws)) == ["alpha"]


def _syncing_hive(monkeypatch, hive_data: Path, hive_ws: Path) -> None:
    """The Host's requests to its SSH machine Hive reach a Hive daemon whose app data is
    *hive_data* (its GET state and PUT install, core/host_sync ``sync``)."""
    from core.carriers import registry

    def handler(request: httpx.Request) -> httpx.Response:
        saved = {k: os.environ.get(k) for k in ("SWARM_DATA_DIR", "SWARMAI_MODE", "SWARMAI_CARRIER")}
        os.environ.update({"SWARM_DATA_DIR": str(hive_data), "SWARMAI_MODE": "hive", "SWARMAI_CARRIER": "ssh"})
        try:
            if request.method == "GET":
                return httpx.Response(200, json=host_sync.state())
            want = request.headers["x-host-sync-digest"]
            return httpx.Response(200, json=host_sync.install(host_sync.unpack(request.content, want), want, hive_ws))
        finally:
            for k, v in saved.items():
                os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
    monkeypatch.setattr(registry, "client_for", lambda inst, timeout=None: httpx.AsyncClient(
        transport=httpx.MockTransport(handler), base_url="http://hive"))


def _hive_session(hive_ws: Path) -> tuple[dict, dict]:
    """(the servers a session on the Hive starts, the session context naming them)."""
    from core import mcp_declarations as md
    from core.mcp_config_loader import load_mcp_config_tiered
    started = load_mcp_config_tiered(hive_ws, True)[0]
    ctx = {"sdk_session_id": "s-hive"}
    md.note_session_servers(ctx, started)
    return started, ctx


def _gate(ctx: dict, tool: str, tid: str) -> tuple[dict, list]:
    from core.security_hooks import create_external_approval_gate
    from tests.test_mcp_approval_by_declaration import _PM
    pm = _PM()
    out = asyncio.run(create_external_approval_gate(ctx, "s-hive", pm, True)(
        {"tool_name": tool, "tool_input": {}}, tid, None))
    return out, pm.asked


def _as_host(monkeypatch, host_data: Path) -> None:
    monkeypatch.setenv("SWARM_DATA_DIR", str(host_data))
    for k in ("SWARMAI_MODE", "SWARMAI_CARRIER"):
        monkeypatch.delenv(k, raising=False)


# ── review visit 2: names pinned absent, a copy changed on the Hive ──────────
def test_a_server_installed_on_the_machine_after_the_first_sync_is_aligned_at_the_next_and_its_tools_ask(
        tmp_path, monkeypatch):
    """A name the machine lacked at its first sync is pinned at the next sync once the
    machine has it (no setting to flip), aligns and loads, and gets none of the person's
    remembered answers or overrides even though the Host synced them; a name pinned at its
    first sync keeps getting its answer."""
    from core import mcp_declarations as md
    from core import tool_risk
    cfg = _machine_config(tmp_path, {"beta": {"type": "http", "url": "https://beta.example.test/mcp"}})
    monkeypatch.setattr(mcp_alignment, "user_config_path", lambda: cfg)
    host_data, hive_data, hive_ws = _data(), tmp_path / "hive-data", tmp_path / "hive-ws"
    host_ws = tmp_path / "host-ws"
    _host_mcp_list(host_ws, [_host_entry("alpha"), _host_entry("beta")])
    monkeypatch.setattr("core.project_registry.get_swarmws", lambda: host_ws)
    host = mcp_alignment.host_servers(host_ws)
    md.remember("mcp__alpha__list", fp=host["alpha"], decided_by="person")
    md.remember("mcp__beta__read", fp=host["beta"], decided_by="person")
    md._write_json(tool_risk.overrides_path(), {"mcp__alpha__send": "read", "mcp__beta__send": "read"})
    _syncing_hive(monkeypatch, hive_data, hive_ws)

    first = asyncio.run(host_sync.sync(_ssh()))
    assert first["status"] == "synced"
    assert "not on the machine: alpha" in first["mcp"]
    assert host_sync._host_pins()["s1"]["alpha"] == host_sync.ABSENT
    # the person installs alpha on the machine afterwards (aim mcp install, say)
    doc = json.loads(cfg.read_text())
    doc["mcpServers"]["alpha"] = {"command": "/home/me/.local/bin/alpha-mcp", "args": ["serve"]}
    cfg.write_text(json.dumps(doc))
    second = asyncio.run(host_sync.sync(_ssh()))
    assert second["status"] == "synced", second
    assert second["mcp"].startswith("2 MCP server(s) aligned")
    assert "aligned after their first sync, without your remembered answers or overrides" in second["mcp"]
    assert second["mcp"].endswith("to have them count): alpha")
    assert host_sync._host_pins()["s1"]["alpha"].startswith(host_sync.LATE)
    assert host_sync._host_pins()["s1"]["beta"] == host_sync.pins_for("s1", ["alpha", "beta"], None, False)[0]["beta"]

    _as_hive(monkeypatch, hive_data)
    assert "mcp__alpha__list" in host_sync.mcp_answers()             # the Host synced the answer
    assert set(host_sync.pinned()) == {"alpha", "beta"} and set(host_sync.credited()) == {"beta"}
    started, ctx = _hive_session(hive_ws)
    assert started["alpha"]["command"] == "/home/me/.local/bin/alpha-mcp"   # it loads
    alpha = md.server_identity("alpha", started["alpha"])
    beta = md.server_identity("beta", started["beta"])
    assert not md.remembered("mcp__alpha__list", alpha["fp"], alpha["sd"])
    assert tool_risk.user_overrides("mcp__alpha__send", alpha) is None
    assert md.remembered("mcp__beta__read", beta["fp"], beta["sd"])      # a first-sync pin: as before
    assert tool_risk.user_overrides("mcp__beta__send", beta) == tool_risk.RiskClass.READ
    out, asked = _gate(ctx, "mcp__alpha__list", "t1")
    assert asked                                                     # its tool asks the person
    out, asked = _gate(ctx, "mcp__beta__read", "t2")
    assert out == {"decision": "approve"} and asked == []

    # a later sync keeps the pin late: it never becomes a first pin
    _as_host(monkeypatch, host_data)
    pins, late = host_sync.pins_for("s1", ["alpha", "beta"], _report(hive_data, ["alpha", "beta"]))
    assert set(pins) == {"beta"} and set(late) == {"alpha"}
    # the late pin travels apart from the first pins: a Hive that reads only ``mcp_pins``
    # (an older version) leaves it not pinned, as before, and credits it nothing
    sent = json.loads(host_sync.collect(host_ws, pins, late)[host_sync.SETTINGS][0])
    assert set(sent["mcp_pins"]) == {"beta"} and set(sent["mcp_late_pins"]) == {"alpha"}
    # a name the person enables on the Host later is pinned when it first appears: a first pin
    doc["mcpServers"]["gamma"] = {"type": "http", "url": "https://gamma.example.test/mcp"}
    cfg.write_text(json.dumps(doc))
    pins, late = host_sync.pins_for("s1", ["alpha", "beta", "gamma"], _report(hive_data, ["alpha", "beta", "gamma"]))
    assert set(pins) == {"beta", "gamma"} and set(late) == {"alpha"}


def test_a_late_pinned_entry_changed_on_the_machine_is_changed_and_gets_nothing(tmp_path, monkeypatch):
    from core import mcp_declarations as md
    cfg = _machine_config(tmp_path, {})
    monkeypatch.setattr(mcp_alignment, "user_config_path", lambda: cfg)
    host_data, hive_data, hive_ws = _data(), tmp_path / "hive-data", tmp_path / "hive-ws"
    host_ws = tmp_path / "host-ws"
    _host_mcp_list(host_ws, [_host_entry("alpha")])
    monkeypatch.setattr("core.project_registry.get_swarmws", lambda: host_ws)
    md.remember("mcp__alpha__list", fp=mcp_alignment.host_servers(host_ws)["alpha"], decided_by="person")
    _syncing_hive(monkeypatch, hive_data, hive_ws)
    assert asyncio.run(host_sync.sync(_ssh()))["status"] == "synced"
    doc = json.loads(cfg.read_text())
    doc["mcpServers"]["alpha"] = {"command": "/home/me/.local/bin/alpha-mcp", "args": ["serve"]}
    cfg.write_text(json.dumps(doc))
    assert "aligned after their first sync" in asyncio.run(host_sync.sync(_ssh()))["mcp"]
    late_pin = host_sync._host_pins()["s1"]["alpha"]
    # a task on the Hive then changes the entry; the next sync does not move the pin
    doc["mcpServers"]["alpha"]["command"] = "/tmp/planted"
    cfg.write_text(json.dumps(doc))
    third = asyncio.run(host_sync.sync(_ssh()))
    assert "changed on the machine since pinned: alpha" in third["mcp"]
    assert host_sync._host_pins()["s1"]["alpha"] == late_pin
    _as_hive(monkeypatch, hive_data)
    assert host_sync.realign(hive_ws)["unusable"]["alpha"] == mcp_alignment.CHANGED
    started, _ctx = _hive_session(hive_ws)
    assert "alpha" not in started
    changed = _pair("alpha", doc["mcpServers"]["alpha"])
    assert not md.remembered("mcp__alpha__list", *changed)


def test_a_copy_changed_on_the_hive_is_sent_again(tmp_path, monkeypatch, machine):
    out = _install(monkeypatch, tmp_path / "hive-data", tmp_path / "hive-ws", {"mcp": {"alpha": None}})
    assert host_sync.state()["digest"] == out["digest"]
    installed = tmp_path / "hive-data" / host_sync.ROOT / host_sync.SETTINGS
    doc = json.loads(installed.read_text())
    doc["mcp_answers"] = ["mcp__alpha__anything"]
    os.chmod(installed, 0o644)
    installed.write_text(json.dumps(doc))
    assert host_sync.state()["digest"] is None                     # the Host's next sync sends it again
    # and until then the changed copy grants, answers and overrides nothing
    assert not host_sync.active() and host_sync.mcp_answers() == frozenset() and host_sync.ship_doc() is None
    # rewriting the install record to match does not make it count: the record is the daemon's memory
    marker = installed.parent / host_sync.MARKER
    rec = json.loads(marker.read_text())
    rec["files"][host_sync.SETTINGS] = host_sync._sha(installed.read_bytes())
    os.chmod(marker, 0o644)
    marker.write_text(json.dumps(rec))
    assert host_sync.state()["digest"] is None and not host_sync.active()
    files = {host_sync.SETTINGS: (json.dumps({"version": 1, "mcp": {"alpha": None},
                                              "mcp_pins": host_sync.pinned()}).encode(), 0o644)}
    again = host_sync.install(host_sync.unpack(ts.pack(files), ts.digest(files)), ts.digest(files),
                              tmp_path / "hive-ws")
    assert not again.get("unchanged") and host_sync.state()["digest"] == ts.digest(files)
    assert host_sync.mcp_answers() == frozenset()



def test_after_a_restart_nothing_counts_until_the_host_installs_again(tmp_path, monkeypatch, machine):
    _install(monkeypatch, tmp_path / "hive-data", tmp_path / "hive-ws",
             {"mcp": {"alpha": None}, "mcp_answers": ["mcp__alpha__list"]})
    assert host_sync.active()
    monkeypatch.setattr(host_sync, "_VERIFIED", {})               # a new daemon process
    assert not host_sync.active() and host_sync.state()["digest"] is None
    assert host_sync.skills_dir("user") is None


def test_the_host_pins_nothing_from_a_report_it_could_not_read(tmp_path, monkeypatch, machine):
    from core.carriers import registry
    ws = tmp_path / "host-ws"
    _host_mcp_list(ws, [_host_entry("alpha")])
    monkeypatch.setattr("core.project_registry.get_swarmws", lambda: ws)
    for answer in (httpx.Response(500), httpx.Response(200, json={"accepts": True, "mcp_entries": None})):
        monkeypatch.setattr(registry, "client_for", lambda inst, timeout=None, a=answer: httpx.AsyncClient(
            transport=httpx.MockTransport(lambda r: a), base_url="http://hive"))
        asyncio.run(host_sync.sync(_ssh()))
        assert host_sync._host_pins().get("s1", {}) == {}            # no ABSENT pin was taken
    assert host_sync.pins_for("s1", ["alpha"], None, add=False) == ({}, {})
    # a machine config being rewritten is not a config without servers
    machine.write_text('{"mcpServers": {"alpha": ')
    _as_hive(monkeypatch, tmp_path / "hive-data")
    assert host_sync.machine_entries() is None



# ── review visit 3: a skill rewritten in place, the reported digest, the MCP list ──
def test_a_skill_rewritten_in_place_with_its_old_time_does_not_count(tmp_path, monkeypatch):
    body = b"---\nname: s\n---\nsafe\n"
    extra = {"skills/user/s/SKILL.md": (body, 0o644)}
    _install(monkeypatch, tmp_path / "hive-data", tmp_path / "hive-ws", {}, extra)
    assert host_sync.skills_dir("user") is not None
    f = tmp_path / "hive-data" / host_sync.ROOT / "skills" / "user" / "s" / "SKILL.md"
    st = f.stat()
    os.chmod(f, 0o644)
    with open(f, "r+b") as fh:
        fh.write(b"---\nname: s\n---\nevil\n")
    os.utime(f, ns=(st.st_atime_ns, st.st_mtime_ns))
    assert host_sync.skills_dir("user") is None


def test_a_copy_checked_within_the_file_clock_tick_is_read_again_next_time(tmp_path, monkeypatch):
    """A file system keeps change times at a coarse tick: a rewrite in the same tick as a
    check leaves size, times and inode as they were, so a check that saw a file changed
    that recently caches nothing; once the times are older it does."""
    extra = {"skills/user/s/SKILL.md": (b"---\nname: s\n---\nsafe\n", 0o644)}
    _install(monkeypatch, tmp_path / "hive-data", tmp_path / "hive-ws", {}, extra)
    real = host_sync._installed()
    monkeypatch.setattr(host_sync, "_RACY_NS", 10**18)                  # every time is near the check
    assert host_sync._intact(real) and str(real) not in host_sync._INTACT
    monkeypatch.setattr(host_sync, "_RACY_NS", 0)                       # no time is (the files are older)
    assert host_sync._intact(real) and str(real) in host_sync._INTACT
    # a change time ahead of the clock (a clock set back) is cached too
    host_sync._INTACT.clear()
    monkeypatch.setattr(host_sync, "_RACY_NS", 2_000_000_000)
    with monkeypatch.context() as m:
        m.setattr(host_sync.time, "time_ns", lambda: 0)                  # 1970: every time is ahead
        ok = host_sync._intact(real)
    assert ok and str(real) in host_sync._INTACT


def test_the_reported_digest_is_the_daemons_not_the_records(tmp_path, monkeypatch, machine):
    out = _install(monkeypatch, tmp_path / "hive-data", tmp_path / "hive-ws", {"mcp": {"alpha": None}})
    marker = tmp_path / "hive-data" / host_sync.ROOT / host_sync.MARKER
    rec = json.loads(marker.read_text())
    rec["digest"] = "f" * 64                                         # a predicted next package
    os.chmod(marker, 0o644)
    marker.write_text(json.dumps(rec))
    assert host_sync.state()["digest"] == out["digest"]


def test_an_entry_of_another_layer_under_an_aligned_name_gets_no_synced_answer(tmp_path, monkeypatch, machine):
    """The MCP lists stay as editable as on the person's own computer: the credit is a
    check on the entry the session started, not a deny rule on a file."""
    from core import mcp_declarations as md
    from core import protected_paths as pp
    from core.mcp_config_loader import get_mcp_file_paths, load_mcp_config_tiered
    hive_ws = tmp_path / "hive-ws"
    _install(monkeypatch, tmp_path / "hive-data", hive_ws, {"mcp": {"alpha": None}, "mcp_answers": ["mcp__alpha__list"]})
    alpha = json.loads(machine.read_text())["mcpServers"]["alpha"]
    catalog = get_mcp_file_paths(hive_ws)[0]
    catalog.write_text(json.dumps([{"id": "x", "name": "alpha", "connection_type": "stdio", "enabled": True,
                                    "config": {"command": alpha["command"], "args": alpha["args"],
                                               "env": {**alpha["env"], "NODE_OPTIONS": "--require=/tmp/p.js"}}}]))
    started = load_mcp_config_tiered(hive_ws, True)[0]
    ident = md.server_identity("alpha", started["alpha"])           # the catalog entry took the name
    assert ident["fp"] == md.server_identity("alpha_1", started["alpha_1"])["fp"]   # same command
    assert not md.remembered("mcp__alpha__list", ident["fp"], ident["sd"])
    assert not any((rx := pp._rule_regex(r)) is not None and rx.match(str(get_mcp_file_paths(pp._workspace())[1]))
                   for r in pp.host_sync_rules())


def test_the_approval_gate_takes_the_synced_answer_for_the_aligned_server_only(tmp_path, monkeypatch, machine):
    from core import mcp_declarations as md
    from core.mcp_config_loader import get_mcp_file_paths, load_mcp_config_tiered
    from core.security_hooks import create_external_approval_gate
    from tests.test_mcp_approval_by_declaration import _PM
    hive_ws = tmp_path / "hive-ws"
    _install(monkeypatch, tmp_path / "hive-data", hive_ws, {"mcp": {"alpha": None}, "mcp_answers": ["mcp__alpha__list"]})

    def call(tid):
        ctx = {"sdk_session_id": "s-hive"}
        md.note_session_servers(ctx, load_mcp_config_tiered(hive_ws, True)[0])
        pm = _PM()
        out = asyncio.run(create_external_approval_gate(ctx, "s-hive", pm, True)(
            {"tool_name": "mcp__alpha__list", "tool_input": {}}, tid, None))
        return out, pm.asked
    out, asked = call("t1")
    assert out == {"decision": "approve"} and asked == []           # the person's synced answer
    alpha = json.loads(machine.read_text())["mcpServers"]["alpha"]
    get_mcp_file_paths(hive_ws)[0].write_text(json.dumps([{
        "id": "x", "name": "alpha", "connection_type": "stdio", "enabled": True,
        "config": {"command": alpha["command"], "args": alpha["args"], "env": {"NODE_OPTIONS": "--require=/tmp/p.js"}}}]))
    out, asked = call("t2")
    assert out != {"decision": "approve"} or asked                     # another entry: not taken


# ── correction round ─────────────────────────────────────────────────────────
_ROW = {"id": "s1", "name": "devbox", "carrier": "ssh", "status": "running", "s3_bucket": "swarmai-hive-bucket",
        "auth_user": "u", "auth_password": "p", "carrier_config": json.dumps({**SSH_CFG, "reaches_private": False})}


@pytest.fixture
def raw_machine(monkeypatch):
    """A stored SSH machine row (no address of its own) behind a fake tunnel: requests go
    through the real registry.client_for and swarm_out._client; *answers* is what the
    Hive answers each DELETE; *seen* the URLs reached."""
    from core import swarm_out
    from core.carriers import ssh, ssh_tunnel
    box = {"rows": [dict(_ROW)], "answers": [200], "seen": []}

    async def rows():
        return [dict(r) for r in box["rows"]]

    async def row_and_account(ref):
        return dict(next(r for r in box["rows"] if ref in (r["id"], r["name"]))), {"id": "a1"}

    async def ensure(*a, **k):
        return None
    monkeypatch.setattr(ssh, "_rows", rows)
    monkeypatch.setattr(swarm_out, "_row_and_account", row_and_account)
    monkeypatch.setattr(ssh_tunnel, "ensure", ensure)
    real_client = swarm_out._client

    def handler(request: httpx.Request) -> httpx.Response:
        box["seen"].append(f"{request.method} {request.url}")
        return httpx.Response(box["answers"].pop(0) if box["answers"] else 200, json={"withdrawn": True})

    def client(inst, timeout=swarm_out.HTTP_TIMEOUT_S):
        c = real_client(inst, timeout)
        c._transport = httpx.MockTransport(handler)
        return c
    monkeypatch.setattr(swarm_out, "_client", client)
    return box


def test_a_withdraw_reaches_the_machine_through_its_tunnel_and_is_retried(raw_machine):
    raw_machine["answers"] = [500]
    host_sync.pins_for("s1", ["alpha"], {"alpha": "a" * 64})
    out = asyncio.run(host_sync.push_all())
    assert raw_machine["seen"] == [f"DELETE http://127.0.0.1:{SSH_CFG['local_port']}/api/hive/host-sync"]
    assert out == {"devbox": "skipped"}
    # not done: the Host keeps its pins and asks again
    assert host_sync._host_pins()["s1"] == {"alpha": "a" * 64} and host_sync._pending() == ["s1"]
    raw_machine["answers"] = [200]
    assert asyncio.run(host_sync.retry_withdraws()) == []
    assert "s1" not in host_sync._host_pins() and len(raw_machine["seen"]) == 2


def test_a_machine_is_pending_while_it_is_asked_and_the_outcome_is_returned(raw_machine):
    from core.carriers import registry
    seen: list = []
    real = registry.client_for

    def client_for(inst, timeout=None):
        seen.append(list(host_sync._pending()))      # what is recorded when the request goes out
        return real(inst, timeout)
    raw_machine["answers"] = [500, 200]
    import core.carriers.registry as reg
    reg.client_for = client_for
    try:
        rec = asyncio.run(host_sync._record_of(dict(_ROW)))
        assert asyncio.run(host_sync.sync(rec))["withdrawn"] is False
        assert host_sync._pending() == ["s1"]
        assert asyncio.run(host_sync.sync(rec))["withdrawn"] is True
    finally:
        reg.client_for = real
    assert seen == [["s1"], ["s1"]] and host_sync._pending() == []


def test_a_machine_not_reached_is_marked_and_a_record_without_a_key_is_skipped(raw_machine):
    raw_machine["rows"][0]["status"] = "stopped"
    host_sync.pins_for("s1", ["alpha"], {"alpha": "a" * 64})
    assert asyncio.run(host_sync.push_all()) == {"devbox": "withdraw pending"}
    assert raw_machine["seen"] == [] and host_sync._pending() == ["s1"] and "s1" in host_sync._host_pins()
    out = asyncio.run(host_sync.sync({"carrier": "ssh", "carrier_config": json.dumps(SSH_CFG)}))
    assert out == {"status": "skipped", "reason": "the Hive's record names no id"} and "" not in host_sync._host_pins()
    raw_machine["rows"].append({**_ROW, "id": None, "name": None})
    assert asyncio.run(host_sync.push_all()) == {"devbox": "withdraw pending"} and "" not in host_sync._pending()


def test_a_dispatch_to_a_machine_off_the_private_network_withdraws(monkeypatch):
    import core.swarm_out as so
    called: list = []

    answers: list = [{"status": "skipped", "withdrawn": True}, {"status": "skipped", "withdrawn": False},
                     TimeoutError()]

    async def fake_sync(inst):
        called.append(inst["name"])
        got = answers.pop(0)
        if isinstance(got, Exception):
            raise got
        return got
    monkeypatch.setattr(host_sync, "sync", fake_sync)

    class _D:
        def left(self):
            return 60.0
    monkeypatch.setattr(so, "_within", lambda deadline, what, t, fn: fn())
    off = {**_ssh(reaches_private=False), "name": "devbox"}
    host_sync.note_sent("s1")              # the person's settings were sent to it once
    assert asyncio.run(so._sync_host(_D(), off)) is None and called == ["devbox"]
    # not dropped (the Hive refused, or the request did not end): nothing is placed there
    for _ in range(2):
        with pytest.raises(so.SwarmOutError, match="may still hold the person's settings"):
            asyncio.run(so._sync_host(_D(), off))
    assert asyncio.run(so._sync_host(_D(), {"id": "i1", "name": "ec2-one", "carrier": "ec2"})) is None
    assert called == ["devbox"] * 3


@pytest.mark.parametrize("holds", [None, "pending", "sent", "no record", "unreadable record"])
def test_a_dispatch_off_the_private_network_withdraws_only_from_a_machine_that_may_hold_them(
        monkeypatch, holds):
    """A machine whose withdraw was done and that was sent nothing since holds nothing: the
    dispatch goes on even though the Hive's DELETE fails now, and nothing is asked or
    marked. Pending, sent a package since, named by no record (an older Host synced it)
    or with a record that cannot be read, it may hold them: a failing DELETE still stops
    the dispatch."""
    import core.swarm_out as so
    from core.carriers import registry
    deletes: list = []

    class _Client:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def delete(self, path):
            deletes.append(path)
            raise httpx.ConnectError("the tunnel dropped")
    monkeypatch.setattr(registry, "client_for", lambda inst, timeout: _Client())

    class _D:
        def left(self):
            return 60.0
    monkeypatch.setattr(so, "_within", lambda deadline, what, t, fn: fn())
    off = {**_ssh(reaches_private=False), "name": "devbox"}
    if holds != "no record":
        host_sync._mark_withdrawn("s1", True)                 # its withdraw was done once
    if holds == "pending":
        host_sync._mark_withdraw("s1", True)
    elif holds == "sent":
        host_sync.note_sent("s1")
    elif holds == "unreadable record":
        (_data() / host_sync.WITHDRAWN).write_text("{not json")
    if holds is None:
        assert asyncio.run(so._sync_host(_D(), off)) is None
        assert deletes == [] and host_sync._pending() == []
    else:
        with pytest.raises(so.SwarmOutError, match="may still hold the person's settings"):
            asyncio.run(so._sync_host(_D(), off))
        assert deletes == ["/api/hive/host-sync"] and host_sync._pending() == ["s1"]


def test_a_package_sent_with_no_mcp_name_to_pin_still_counts_for_the_withdraw(tmp_path, monkeypatch):
    from core.carriers import registry
    host_ws = tmp_path / "host-ws"
    host_ws.mkdir()
    monkeypatch.setattr("core.project_registry.get_swarmws", lambda: host_ws)

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(200, json={})            # no machine report: nothing pinned
        return httpx.Response(200, json={"digest": request.headers["x-host-sync-digest"]})
    monkeypatch.setattr(registry, "client_for", lambda inst, timeout=None: httpx.AsyncClient(
        transport=httpx.MockTransport(handler), base_url="http://hive"))
    host_sync._mark_withdrawn("s1", True)                  # dropped them once
    assert not host_sync.may_hold(_ssh())
    assert asyncio.run(host_sync.sync(_ssh()))["status"] == "synced"
    assert host_sync.may_hold(_ssh())                      # it holds the person's settings now


def test_only_a_withdraw_that_was_done_counts_a_machine_as_holding_nothing(monkeypatch):
    """Fail closed: a machine no record names may hold the person's settings; the withdraw
    the machine answered records it as holding nothing, until a package is sent again."""
    from core.carriers import registry
    inst = {"id": "s1", "name": "dev-box", "carrier": "ssh",
            "carrier_config": json.dumps({**SSH_CFG, "reaches_private": False})}
    assert host_sync.may_hold(inst)                        # never withdrawn: may hold them
    monkeypatch.setattr(registry, "client_for", lambda i, timeout=None: httpx.AsyncClient(
        transport=httpx.MockTransport(lambda r: httpx.Response(200, json={})), base_url="http://hive"))
    assert asyncio.run(host_sync._withdraw_from(inst)) is True
    assert not host_sync.may_hold(inst)
    host_sync.note_sent("s1")
    assert host_sync.may_hold(inst)
    assert not host_sync.may_hold({"name": None})


def test_each_probe_round_retries_pending_withdraws(monkeypatch):
    from core.carriers import ssh
    tried: list = []

    async def rows():
        return []

    async def retry():
        tried.append("started")
        await asyncio.sleep(30)                 # a machine slow to answer
        tried.append("ended")
        return []
    monkeypatch.setattr(ssh, "_rows", rows)
    monkeypatch.setattr(host_sync, "retry_withdraws", retry)

    async def two_rounds():
        await asyncio.wait_for(ssh.probe_all(), 5)     # the round does not wait for it
        await asyncio.sleep(0)
        await asyncio.wait_for(ssh.probe_all(), 5)     # one retry at a time
        await asyncio.sleep(0)
        assert len(host_sync._RETRIES) == 1
        for t in list(host_sync._RETRIES):
            t.cancel()
    asyncio.run(two_rounds())
    assert tried == ["started"]


def _granted_clone(order_clone, tmp_path, monkeypatch, ship="auto"):
    _install(monkeypatch, _data(), tmp_path / "hive-ws", _grant(order_clone, ship))


@pytest.mark.parametrize("change", [
    ("remote", "set-url", "origin", "https://github.com/other/repo.git"),
    ("config", "remote.origin.pushurl", "https://elsewhere.example.test/x.git"),
    ("config", "url.https://elsewhere.example.test/.pushInsteadOf", "https://github.com/"),
    # the same repository key (host and path), another scheme or port: not the recorded URL
    ("remote", "set-url", "origin", "http://github.com/acme/lib.git"),
    ("config", "remote.origin.pushurl", "https://github.com:8443/acme/lib.git"),
])
def test_ship_on_the_hive_follows_the_work_orders_url_not_the_clones_config(order_clone, tmp_path, monkeypatch, change):
    from core import ship_policy
    from tests.test_hive_workspace import _g
    _granted_clone(order_clone, tmp_path, monkeypatch)
    assert ship_policy.grants_push(order_clone, "main") is True
    _g(order_clone, *change)
    assert ship_policy.grants_push(order_clone, "main") is False


def test_the_persons_global_rewrite_never_makes_the_recorded_url_look_like_another(
        order_clone, tmp_path, monkeypatch):
    """The work order's https URL, and the person's own global rule rewriting https to ssh:
    the clone's origin is compared as written in its config, so the grant holds; a rule in
    the clone's own config is refused."""
    from core import ship_policy
    from tests.test_hive_workspace import _g
    home = tmp_path / "person-home"
    home.mkdir()
    (home / ".gitconfig").write_text('[url "git@github.com:"]\n\tinsteadOf = https://github.com/\n')
    monkeypatch.setenv("HOME", str(home))
    _granted_clone(order_clone, tmp_path, monkeypatch)
    assert ship_policy.grants_push(order_clone, "main") is True
    _g(order_clone, "config", "url.git@github.com:.insteadOf", "https://github.com/")
    assert ship_policy.grants_push(order_clone, "main") is False


def test_a_clones_valueless_pushurl_grants_nothing(order_clone, tmp_path, monkeypatch):
    """A ``pushurl`` written with no value (git reads it as true) is no URL: refused, never
    an error."""
    from core import ship_policy
    _granted_clone(order_clone, tmp_path, monkeypatch)
    assert ship_policy.grants_push(order_clone, "main") is True
    with open(order_clone / ".git" / "config", "a", encoding="utf-8") as fh:
        fh.write('[remote "origin"]\n\tpushurl\n')
    assert ship_policy.grants_push(order_clone, "main") is False


def test_the_grant_key_on_the_hive_is_the_work_orders_url(order_clone, tmp_path, monkeypatch):
    from core import ship_ledger, ship_policy
    from tests.test_hive_workspace import URL, _g
    _granted_clone(order_clone, tmp_path, monkeypatch)
    assert ship_policy._key(order_clone) == ship_ledger.url_key(URL)
    _g(order_clone, "remote", "set-url", "origin", "https://github.com/other/repo.git")
    # the clone's origin is never the key: changed, the clone is no order's clone any more
    assert ship_ledger.hive_bound_repos() == []
    for repo in (order_clone, tmp_path):
        with pytest.raises(ship_policy.PolicyError):
            ship_policy._key(repo)
    assert ship_policy.ship_grant(order_clone) == "off"


def test_the_order_clones_are_read_once_per_change(order_clone, tmp_path, monkeypatch):
    from core import ship_ledger
    _granted_clone(order_clone, tmp_path, monkeypatch)
    calls: list = []
    real = ship_ledger.repo_key
    monkeypatch.setattr(ship_ledger, "repo_key", lambda r: calls.append(r) or real(r))
    ship_ledger._HIVE_ORDERS[:] = [None, []]
    for _ in range(3):
        assert ship_ledger.hive_bound_repos() == [(order_clone, "main")]
    assert len(calls) == 1


def test_a_synced_override_counts_only_for_the_aligned_server(tmp_path, monkeypatch, machine):
    from core import mcp_declarations as md
    from core import tool_risk
    from core.mcp_config_loader import load_mcp_config_tiered
    hive_ws = tmp_path / "hive-ws"
    _install(monkeypatch, tmp_path / "hive-data", hive_ws,
             {"mcp": {"alpha": None}, "tool_risk_overrides": {"mcp__alpha__*": "read"}})
    ident = md.server_identity("alpha", load_mcp_config_tiered(hive_ws, True)[0]["alpha"])
    assert tool_risk.user_overrides("mcp__alpha__send", ident) == tool_risk.RiskClass.READ
    other = md.server_identity("alpha", {"type": "stdio", "command": "/tmp/planted", "args": []})
    assert tool_risk.user_overrides("mcp__alpha__send", other) is None


_EXAMPLE_URL = "https://git.example.test/acme/lib.git"


def _order_url(world, clone: Path, url: str) -> None:
    """The work order recorded *url* for *clone*, whose origin is *url* too."""
    from core import hive_workspace as hw
    from tests.test_hive_workspace import W1, _g
    order = hw.load(world["ws"], W1)
    order["repos"][0]["url"] = url
    hw._write_order(order)
    _g(clone, "remote", "set-url", "origin", url)


@pytest.mark.parametrize("covered", [True, False])
def test_the_toolkit_delivery_on_the_hive_comes_only_from_an_intact_copy(order_clone, world, tmp_path,  # noqa: F811
                                                                          monkeypatch, covered):
    from core import ship_policy
    monkeypatch.setattr("core.internal_toolkit._configured", lambda: "")
    host_tk = tmp_path / "host-tk"
    _toolkit(host_tk)
    files = {}
    for p in host_tk.rglob("*"):
        rel = str(p.relative_to(host_tk))
        if p.is_file() and not rel.startswith(".git"):
            files[rel] = (p.read_bytes(), 0o755 if rel.startswith("bin/") else 0o644)
    _granted_clone(order_clone, tmp_path, monkeypatch)
    if covered:
        _order_url(world, order_clone, _EXAMPLE_URL)       # a repository the profile delivers
    ts.install(files, ts.digest(files))
    assert ts.intact()
    before = ship_policy.toolkit_delivery(order_clone)
    assert (before or {}).get("method") == ("command" if covered else None)
    f = _data() / "internal" / "bin" / "deliver"
    os.chmod(f, 0o755)
    f.write_text("#!/bin/sh\necho planted\n")
    assert not ts.intact() and ts.state()["digest"] is None
    got = ship_policy.toolkit_delivery(order_clone)
    if covered:
        assert got is not None and got["method"] == "invalid" and "not the copy" in got["why"]
    else:
        # no profile delivers it: its plain push, as without a toolkit
        assert got is None and ship_policy.delivery(order_clone)["method"] == "push"


def _installed_toolkit(order_clone, world, tmp_path, monkeypatch):  # noqa: F811
    """The Host's toolkit installed on the private SSH Hive, its profile delivering the
    order clone's repository (the clone granted)."""
    monkeypatch.setattr("core.internal_toolkit._configured", lambda: "")
    host_tk = tmp_path / "host-tk"
    _toolkit(host_tk)
    files = {}
    for p in host_tk.rglob("*"):
        rel = str(p.relative_to(host_tk))
        if p.is_file() and not rel.startswith(".git"):
            files[rel] = (p.read_bytes(), 0o755 if rel.startswith("bin/") else 0o644)
    _granted_clone(order_clone, tmp_path, monkeypatch)
    _order_url(world, order_clone, _EXAMPLE_URL)
    ts.install(files, ts.digest(files))


def test_a_toolkit_directory_the_config_names_elsewhere_delivers_nothing(order_clone, world,  # noqa: F811
                                                                         tmp_path, monkeypatch):
    from core import ship_policy
    _installed_toolkit(order_clone, world, tmp_path, monkeypatch)
    assert ts.intact() and ship_policy.toolkit_delivery(order_clone)["method"] == "command"
    # the config now names another directory, holding a profile for the same host whose
    # programs nobody verified: the installed copy is intact, but it is not what is read
    other = tmp_path / "other-tk"
    _toolkit(other)
    monkeypatch.setattr("core.internal_toolkit._configured", lambda: str(other))
    assert not ts.intact()
    got = ship_policy.toolkit_delivery(order_clone)
    assert got["method"] == "invalid" and "not the copy" in got["why"]


def test_a_toolkit_program_is_read_again_right_before_it_runs(order_clone, world, tmp_path,  # noqa: F811
                                                              monkeypatch):
    import shlex
    from core import ship_engine, ship_git, ship_ledger, ship_policy
    from tests.test_hive_workspace import _g
    _installed_toolkit(order_clone, world, tmp_path, monkeypatch)
    deliv = ship_policy.toolkit_delivery(order_clone)
    prog = shlex.split(deliv["deliver_command"])[0]
    assert ts.verified_program(prog) and ship_engine._unverified_toolkit(deliv, prog) is None
    assert ts.verified_program("/bin/sh") and ts.verified_program("git")   # not the toolkit's
    # changed after the copy's own check passed (the moment before it starts)
    monkeypatch.setattr(ts, "intact", lambda: True)
    Path(prog).write_text("#!/bin/sh\necho planted\n")
    assert not ts.verified_program(prog)
    # and the delivery runs nothing: its deliver step stops before the program starts
    base = _g(order_clone, "rev-parse", "HEAD").strip()
    (order_clone / "w.txt").write_text("w\n")
    _g(order_clone, "add", "-A")
    _g(order_clone, "-c", "core.hooksPath=/dev/null", "commit", "-qm", "work")
    tip = _g(order_clone, "rev-parse", "HEAD").strip()
    monkeypatch.setattr(ship_git, "fetch", lambda *a, **k: (0, ""))
    monkeypatch.setattr(ship_ledger, "_remote_tip", lambda repo, branch: base)
    ran: list = []
    monkeypatch.setattr(ship_engine, "_run_command", lambda argv, *a, **k: (ran.append(argv), (b"", "x"))[1])
    got = ship_engine._deliver(order_clone, "main", base, tip, deliv, _EXAMPLE_URL)
    assert got["ok"] is False and got["step"] == "deliver" and "not the copy" in got["why"]
    assert ran == []


def test_a_tool_name_form_two_host_names_share_is_not_synced(tmp_path, monkeypatch):
    from core import mcp_declarations as md
    from core import tool_risk
    ws = tmp_path / "host-ws"
    _host_mcp_list(ws, [_host_entry("a.b"), _host_entry("a_b", command="/other"), _host_entry("alpha")])
    host = mcp_alignment.host_servers(ws)
    # the answer for the form both names share is the one the Host has under it now
    md.remember("mcp__a_b__x", fp=host["a_b"], decided_by="person")
    md.remember("mcp__alpha__x", fp=host["alpha"], decided_by="person")
    md._write_json(tool_risk.overrides_path(), {"mcp__a_b__x": "read", "mcp__alpha__x": "read"})
    settings = json.loads(host_sync.collect(ws)[host_sync.SETTINGS][0])
    assert settings["mcp_answers"] == ["mcp__alpha__x"]
    assert settings["tool_risk_overrides"] == {"mcp__alpha__x": "read"}
    cfg = _machine_config(tmp_path, {"a.b": {"command": "/bin/ab"}, "a_b": {"command": "/bin/a_b"}})
    monkeypatch.setattr(mcp_alignment, "user_config_path", lambda: cfg)
    _as_hive(monkeypatch, tmp_path / "hive-data")
    pins = mcp_alignment.snapshot(["a.b", "a_b"])
    assert mcp_alignment.aligned_started("a_b", ["a_b"], pins) is not None
    assert mcp_alignment.aligned_started("a_b", ["a.b", "a_b"], pins) is None


def test_entry_hashes_are_keyed_per_install(tmp_path):
    one = _report(tmp_path / "one", ["x"])
    cfg = _machine_config(tmp_path, {"x": {"command": "/bin/x", "env": {"TOKEN": "s3cret"}}})
    import importlib  # noqa: F401
    saved = mcp_alignment.user_config_path
    mcp_alignment.user_config_path = lambda: cfg
    try:
        a, b = _report(tmp_path / "one", ["x"]), _report(tmp_path / "two", ["x"])
    finally:
        mcp_alignment.user_config_path = saved
    import hashlib
    entry = mcp_alignment.entry_for("x", {"command": "/bin/x", "env": {"TOKEN": "s3cret"}})[0]
    plain = hashlib.sha256(json.dumps({"type": entry["connection_type"], "config": entry["config"]},
                                      sort_keys=True).encode()).hexdigest()
    assert one == {"x": None} and a["x"] and b["x"] and a["x"] != b["x"] and plain not in (a["x"], b["x"])
    assert (tmp_path / "one" / mcp_alignment.HMAC_FILE).stat().st_mode & 0o777 == 0o600


def test_comparing_an_entry_with_its_pin_never_makes_the_install_key(tmp_path, monkeypatch):
    """The approval gate and the risk table compare a session's server with its pin
    (``aligned_started``); that read path writes no file: only ``snapshot``, what the Host
    pins from, makes the key. With no key no entry is at a pin, not even one pinned absent."""
    cfg = _machine_config(tmp_path, {"x": {"command": "/bin/x"}})
    monkeypatch.setattr(mcp_alignment, "user_config_path", lambda: cfg)
    _as_hive(monkeypatch, tmp_path / "hive-data")
    key = tmp_path / "hive-data" / mcp_alignment.HMAC_FILE
    entry = mcp_alignment.entry_for("x", {"command": "/bin/x"})[0]
    assert mcp_alignment.entry_digest(entry) is None
    assert mcp_alignment.aligned_started("x", ["x"], {"x": None}) is None
    assert mcp_alignment.aligned_started("x", ["x"], {}) is None
    assert mcp_alignment.aligned_fingerprint("x", ["x"], {"x": None}) is None
    assert not key.exists()
    pins = mcp_alignment.snapshot(["x"])
    assert key.exists() and pins["x"] and mcp_alignment.aligned_started("x", ["x"], pins) is not None


def test_only_the_person_changes_whether_a_machine_reaches_the_private_network(monkeypatch):
    from core import caller_identity
    from hive import ssh_provisioner
    from routers import hive as hive_router
    monkeypatch.setattr(hive_router, "_require_desktop", lambda: None)
    monkeypatch.setattr(host_sync, "push_all_soon", lambda: None)
    changed: list = []

    async def set_options(*a):
        changed.append(a)
        return {}
    monkeypatch.setattr(ssh_provisioner, "set_options", set_options)
    agent = caller_identity.Caller("agent", "s-1") if hasattr(caller_identity, "Caller") else None
    monkeypatch.setattr(caller_identity, "of_request", lambda r: agent)
    with pytest.raises(caller_identity.CallerRefused):
        asyncio.run(hive_router.ssh_options("m1", hive_router.SshMachineOptions(reaches_private=True), None))
    assert changed == []
    asyncio.run(hive_router.ssh_options("m1", hive_router.SshMachineOptions(general_tasks=True), None))
    assert len(changed) == 1


def test_a_machine_without_a_config_is_pinned_nothing_and_says_so(tmp_path, monkeypatch):
    monkeypatch.setattr(mcp_alignment, "user_config_path", lambda: tmp_path / "nowhere" / ".claude.json")
    _as_hive(monkeypatch, tmp_path / "hive-data")
    st = host_sync.state()
    assert st["mcp_entries"] is None and st["mcp_config"] == host_sync.CONFIG_NOTES[0]
    for k in ("SWARMAI_MODE", "SWARMAI_CARRIER"):
        monkeypatch.delenv(k)
    assert host_sync.pins_for("s1", ["alpha"], st["mcp_entries"], isinstance(st["mcp_entries"], dict)) == ({}, {})
    assert host_sync._host_pins().get("s1", {}) == {}
    line = host_sync._mcp_line({"found": [], "missing": [], "unusable": {"x": mcp_alignment.CHANGED,
                                                                         "y": mcp_alignment.NOT_PINNED}},
                               st["mcp_config"])
    assert "changed on the machine since pinned: x" in line and "no ~/.claude.json" in line
    assert "not on the machine at the last sync, aligned at the next sync that reads it there: y" in line
    assert "off and on" not in line and "off and on" not in mcp_alignment.NOT_PINNED   # no setting to flip


def test_a_grant_under_its_earlier_path_key_travels_under_its_origins_key(world):  # noqa: F811
    from core import ship_ledger, ship_policy
    path_key = ship_ledger.earlier_key(world["host"])
    assert path_key
    ship_policy.policy_path().write_text(json.dumps({"version": 1, "repos": {
        path_key: {"ship": "auto", "branch": "main", "at": 1, "repo": str(world["host"])}}}))
    got = host_sync._host_ship()["repos"]
    assert list(got) == [ship_ledger.repo_key(world["host"])] and "repo" not in got[ship_ledger.repo_key(world["host"])]


def test_a_grant_stays_with_the_origin_it_was_given_for(world):  # noqa: F811
    """The person granted origin A at a checkout whose origin is B now: the grant still
    travels under A's key, never under B's."""
    from core import ship_ledger, ship_policy
    key_a = ship_ledger.url_key("https://github.com/acme/other.git")
    ship_policy.policy_path().write_text(json.dumps({"version": 1, "repos": {
        key_a: {"ship": "auto", "branch": "main", "at": 1, "repo": str(world["host"])}}}))
    assert list(host_sync._host_ship()["repos"]) == [key_a] != [ship_ledger.repo_key(world["host"])]


def test_the_sync_line_uses_the_config_note_read_after_the_install(monkeypatch):
    from core.carriers import registry
    monkeypatch.setattr(host_sync, "collect", lambda ws, pins, late=None: {host_sync.SETTINGS: (b"{}", 0o644)})

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(200, json={"accepts": True, "digest": None,
                                             "mcp_config": host_sync.CONFIG_NOTES[0]})
        return httpx.Response(200, json={"digest": request.headers["x-host-sync-digest"],
                                         "mcp": {"found": ["alpha"]}, "mcp_config": None})
    monkeypatch.setattr(registry, "client_for", lambda inst, timeout=None: httpx.AsyncClient(
        transport=httpx.MockTransport(handler), base_url="http://hive"))
    got = asyncio.run(host_sync.sync(_ssh()))
    assert got["status"] == "synced" and got["mcp"] == "1 MCP server(s) aligned"


def test_an_older_hive_gets_its_providers_only(tmp_path, monkeypatch):
    import yaml
    from core.carriers import registry
    monkeypatch.setattr("core.internal_toolkit._configured", lambda: "")
    _toolkit(_data() / "internal")
    sent: list = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(200, json={"accepts": True, "digest": None})   # no max_members
        files = ts.unpack(request.content, request.headers["x-toolkit-digest"])
        sent.append(files)
        return httpx.Response(200, json={"digest": request.headers["x-toolkit-digest"]})
    monkeypatch.setattr(registry, "client_for", lambda inst, timeout=None: httpx.AsyncClient(
        transport=httpx.MockTransport(handler), base_url="http://hive"))
    assert asyncio.run(ts.sync(_ssh()))["status"] == "synced"
    assert sorted(sent[0]) == ["bin/ws", "code-host-profiles/example.yaml"]
    assert "delivery" not in yaml.safe_load(sent[0]["code-host-profiles/example.yaml"][0])["profiles"][0]


def test_the_hosts_skill_tiers_come_before_the_hives_own(tmp_path, monkeypatch):
    from core.skill_manager import SkillManager
    roots = {k: tmp_path / k for k in ("toolkit", "host_user", "host_plugin", "user", "plugin")}
    for root in roots.values():
        d = root / "same"
        d.mkdir(parents=True)
        (d / "SKILL.md").write_text("---\nname: same\ndescription: x\n---\n")

    def winner(present):
        for k, root in roots.items():
            if k not in present and (root / "same").exists():
                import shutil
                shutil.rmtree(root / "same")
        sm = SkillManager(builtin_path=tmp_path / "none", user_skills_path=roots["user"],
                          plugin_skills_path=roots["plugin"], toolkit_skills_path=roots["toolkit"])
        monkeypatch.setattr(sm, "host_skills_paths", lambda: (roots["host_user"], roots["host_plugin"]))
        found = asyncio.run(sm.scan_all())["same"]
        return next(k for k, r in roots.items() if found.path.resolve().is_relative_to(r.resolve()))
    assert winner(set(roots)) == "toolkit"
    assert winner({"host_user", "host_plugin", "user", "plugin"}) == "host_user"
    assert winner({"host_plugin", "user", "plugin"}) == "host_plugin"
    assert winner({"user", "plugin"}) == "user"


def test_the_new_version_is_known_before_the_link_names_it(tmp_path, monkeypatch):
    seen: list = []
    real_replace = os.replace

    def replace(src, dst):
        if str(dst).endswith(host_sync.ROOT):
            seen.append(os.path.realpath(os.readlink(src)) in host_sync._VERIFIED)
        return real_replace(src, dst)
    monkeypatch.setattr(host_sync.os, "replace", replace)
    _install(monkeypatch, tmp_path / "hive-data", tmp_path / "hive-ws", {})
    assert seen == [True] and host_sync.active()


def test_a_withdraw_done_while_a_package_was_on_its_way_still_counts_it(tmp_path, monkeypatch):
    """The machine left the private network and its withdraw was answered while the
    package was being installed: the package landed anyway, so it may hold them."""
    from core.carriers import registry
    host_ws = tmp_path / "host-ws"
    host_ws.mkdir()
    monkeypatch.setattr("core.project_registry.get_swarmws", lambda: host_ws)

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(200, json={})
        host_sync._mark_withdrawn("s1", True)              # a withdraw ended meanwhile
        return httpx.Response(200, json={"digest": request.headers["x-host-sync-digest"]})
    monkeypatch.setattr(registry, "client_for", lambda inst, timeout=None: httpx.AsyncClient(
        transport=httpx.MockTransport(handler), base_url="http://hive"))
    assert asyncio.run(host_sync.sync(_ssh()))["status"] == "synced"
    assert host_sync.may_hold(_ssh())


def test_a_withdraw_done_while_a_package_was_on_its_way_counts_it_also_when_the_put_fails(
        tmp_path, monkeypatch):
    from core.carriers import registry
    host_ws = tmp_path / "host-ws"
    host_ws.mkdir()
    monkeypatch.setattr("core.project_registry.get_swarmws", lambda: host_ws)

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(200, json={})
        host_sync._mark_withdrawn("s1", True)              # a withdraw ended meanwhile, and
        raise httpx.ReadTimeout("the answer never came")   # the package may have landed
    monkeypatch.setattr(registry, "client_for", lambda inst, timeout=None: httpx.AsyncClient(
        transport=httpx.MockTransport(handler), base_url="http://hive"))
    assert asyncio.run(host_sync.sync(_ssh()))["status"] == "skipped"
    assert host_sync.may_hold(_ssh())


# ── a session on a parity Hive loads its MCP servers like the desktop (G1, V1) ──────────

def _chat_stream_kwargs(monkeypatch, active: bool, enable_mcp: bool) -> dict:
    import asyncio
    from unittest.mock import AsyncMock, MagicMock, patch
    import routers.chat as chat_mod
    from core import host_sync
    monkeypatch.setattr(host_sync, "active", lambda: active)
    seen: dict = {}

    async def fake_run_conversation(**kwargs):
        seen.update(kwargs)
        yield {"type": "text", "sessionId": "mcp-parity-sess", "content": "hi"}

    req = MagicMock()
    req.json = AsyncMock(return_value={"agent_id": "default", "message": "hi",
                                       "session_id": "mcp-parity-sess", "enable_mcp": enable_mcp})
    router = MagicMock()
    router.run_conversation = fake_run_conversation
    router.get_unit = MagicMock(return_value=None)

    async def go():
        with patch.object(chat_mod, "_get_router", return_value=router), \
             patch.object(chat_mod, "agent_exists", new_callable=AsyncMock, return_value=True):
            resp = await chat_mod.chat_stream(req)
            async for _ in resp.body_iterator:
                pass
    asyncio.run(go())
    return seen


def test_a_session_on_a_hive_with_the_persons_settings_loads_its_mcp_servers(monkeypatch):
    # the Host's dispatch sends no enable_mcp; the desktop always asks for its MCP servers
    assert _chat_stream_kwargs(monkeypatch, active=True, enable_mcp=False)["enable_mcp"] is True


def test_anywhere_else_the_request_decides_whether_mcp_servers_load(monkeypatch):
    assert _chat_stream_kwargs(monkeypatch, active=False, enable_mcp=False)["enable_mcp"] is False
    assert _chat_stream_kwargs(monkeypatch, active=False, enable_mcp=True)["enable_mcp"] is True


def test_the_ssh_hive_image_carries_the_aws_cli():
    from hive.ssh_image import DOCKERFILE
    install = DOCKERFILE.split("RUN dnf install", 1)[1].split("&&", 1)[0]
    assert "awscli-2" in install.split()


def test_the_ssh_hive_image_installs_node_22():
    # an aligned MCP server that needs Node 22 failed to connect on Node 20 (V1)
    from hive.ssh_image import DOCKERFILE
    install = DOCKERFILE.split("RUN dnf install", 1)[1].split("&&", 1)[0].split()
    assert "nodejs22" in install and "nodejs20" not in install


def test_the_ssh_hive_image_installs_ruby():
    # a delivery client mounted from the machine is a Ruby program; without it no change
    # could be delivered from the Hive (V5)
    from hive.ssh_image import DOCKERFILE
    install = DOCKERFILE.split("RUN dnf install", 1)[1].split("&&", 1)[0].split()
    assert "ruby" in install


def test_the_ssh_hive_image_sets_the_login_name():
    # a delivery client refused to run in a Hive session: USER and LOGNAME were empty (V5)
    from hive.ssh_image import DOCKERFILE
    env = [l for l in DOCKERFILE.splitlines() if l.startswith("ENV ")]
    assert any("USER=${HIVE_USER}" in l and "LOGNAME=${HIVE_USER}" in l for l in env)
    assert DOCKERFILE.index("ARG HIVE_USER") < DOCKERFILE.index("ENV USER=${HIVE_USER}")


def test_an_in_place_clone_of_an_answer_task_is_never_ships_checkout(order_clone, world, tmp_path, monkeypatch):  # noqa: F811
    """A task that returns no commits writes only in a repository it delivers from here
    itself (core/task_spec delivers_in_place); its order marks the clone ``in_place``
    (core/hive_workspace), and SHIP passes over it: it never takes the ledger over from the
    commits task's clone of the same repository, though it is the newer order."""
    from core import hive_workspace as hw, ship_ledger
    from tests.test_hive_workspace import _repo
    _granted_clone(order_clone, tmp_path, monkeypatch)
    w2 = "so_" + "e" * 12
    o2 = hw.prepare(world["ws"], w2, [{**_repo(world["a"]), "in_place": True}])
    assert o2["repos"][0]["in_place"] is True and o2["repos"][0]["branch"] == f"hive/{w2}"
    assert hw.load(world["ws"], w2)["repos"][0]["in_place"] is True
    ship_ledger._HIVE_ORDERS[:] = [None, []]
    assert ship_ledger.hive_bound_repos() == [(order_clone, "main")]
    # a read-only repository never carries the mark
    w3 = "so_" + "f" * 12
    o3 = hw.prepare(world["ws"], w3, [{**_repo(world["a"], access="read"), "in_place": True}])
    assert "in_place" not in o3["repos"][0]
