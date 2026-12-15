"""A Brain's harness setting and SHIP's harness-identity check (the SwarmAI Brain's design
2026-12-15-brain-publication, D2 and D3).

What is tested (the real Bots store in a temp app-data dir, a real workspace with
bindings.yaml, real git repositories with a local bare ``origin``, the real SHIP pass):
- D2, the setting: a Brain with no row reads ``shown``; an unknown stored value, or a
  record that is not an object, reads ``hidden``; the person's PUT is accepted and an
  agent's (or any other non-person caller's) is refused with 403, writing nothing; the GET
  lists every Brain; Human settings has one row per Brain;
- D2, what it drives: a repository a hidden Brain binds reads attribution off, one a shown
  Brain binds does not, and one bound by a shown and a hidden Brain is hidden;
- D3, the literals: each ``exposure_rules`` harness literal equals the constant it mirrors;
  a Brain's name matches standing alone, never inside a longer word;
- D3, the check: a range carrying the co-author line in a hidden Brain's repository is held
  (``by="scan"``) with facts naming the commit, ``path:line`` and the rule id, and nothing
  is pushed; the same range in a repository no hidden Brain binds is pushed; a clean range
  in a hidden repository is pushed; the message, author and the Brain's own name are read
  too; the hold goes once the person sets the Brain ``shown``; a delivery by command is
  held the same way, its command never run.
Mutation: make ``ship_engine._harness`` return ``(prefix, None)`` -> the hold tests go red;
make ``store.harness_of`` read every value as ``shown`` -> the unknown-value and predicate
tests go red.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml
from fastapi import FastAPI
from fastapi.testclient import TestClient

from core import exposure_rules, ship_engine, ship_ledger
from core.bots import store
from tests.caller_helpers import AGENT, NOT_PERSON, PERSON, with_caller
from tests.test_ship_engine import (KEY, _g, _grant, _head, _iso, _land, _landing,  # noqa: F401
                                    _origin, _pass, repo)

CO_AUTHOR = "Co-Authored-By: Swarm <swarm@swarmai.dev>"


def _ws(tmp_path, monkeypatch, brains=("Alpha", "Beta")) -> Path:
    ws = tmp_path / "ws"
    for b in brains:
        (ws / "Projects" / b / "2-understanding").mkdir(parents=True, exist_ok=True)
        (ws / "Projects" / b / "2-understanding" / "PRODUCT.md").write_text(f"# {b}\n\nThe {b} product.\n")
    monkeypatch.setenv("SWARM_WORKSPACE", str(ws))
    return ws


def _bind(ws: Path, brain: str, checkout: Path) -> None:
    (ws / "Projects" / brain).mkdir(parents=True, exist_ok=True)
    (ws / "Projects" / brain / "bindings.yaml").write_text(yaml.safe_dump({"bindings": [{
        "repo": checkout.name, "kind": "external", "clone": "https://example.com/r.git",
        "worktree": str(checkout),
        "delivery_contract": {"remote_kind": "github-pr", "branch": "main",
                              "review_path": "github-pr", "auto_send": "manual-push"}}]}))


# ── D2: the setting ────────────────────────────────────────────────────────────

def test_a_brain_with_no_row_reads_shown(tmp_path, monkeypatch):
    _ws(tmp_path, monkeypatch)
    assert store.brain_harness("Alpha") == "shown"
    assert store.all_harness() == {}


def _stored(rows) -> None:
    """Write the harness record as another daemon's route would have (its hash noted)."""
    from core.bots import record_hashes
    (store.bots_root() / store.HARNESS_FILE).write_text(json.dumps(rows))
    record_hashes.note(record_hashes.GLOBAL, "harness")


def test_an_unknown_value_or_record_reads_hidden(tmp_path, monkeypatch, caplog):
    ws = _ws(tmp_path, monkeypatch)
    store.set_brain_harness(ws, "Alpha", "shown")
    assert store.brain_harness("Alpha") == "shown" and store.brain_harness("Beta") == "shown"
    _stored({"Alpha": "shown", "Beta": "off"})
    assert store.brain_harness("Alpha") == "shown"
    assert store.brain_harness("Beta") == "hidden"
    assert "reads as hidden" in caplog.text
    _stored([1, 2])                                    # not an object: nothing is known
    assert store.brain_harness("Alpha") == "hidden" and store.brain_harness("Gamma") == "hidden"
    path = store.bots_root() / store.HARNESS_FILE
    path.write_text("{not json")
    from core.bots import record_hashes
    record_hashes.note(record_hashes.GLOBAL, "harness")
    assert store.brain_harness("Alpha") == "hidden"
    # the person's write keeps the unreadable record beside it and changes only that Brain
    store.set_brain_harness(ws, "Alpha", "shown")
    assert store.brain_harness("Alpha") == "shown" and store.brain_harness("Beta") == "hidden"
    assert list(path.parent.glob(f"{store.HARNESS_FILE}.corrupt-*"))


def test_an_edit_outside_the_route_reads_every_brain_hidden(tmp_path, monkeypatch):
    """A Bash write into the protected store (no hash row for it) can only hide SwarmAI."""
    ws = _ws(tmp_path, monkeypatch)
    store.set_brain_harness(ws, "Alpha", "hidden")
    (store.bots_root() / store.HARNESS_FILE).write_text(json.dumps({"Alpha": "shown"}))
    assert store.brain_harness("Alpha") == "hidden" and store.brain_harness("Beta") == "hidden"
    store.set_brain_harness(ws, "Beta", "shown")      # the person sets one again
    assert store.brain_harness("Beta") == "shown" and store.brain_harness("Alpha") == "hidden"


def test_a_failed_write_while_recovering_leaves_every_brain_hidden(tmp_path, monkeypatch):
    ws = _ws(tmp_path, monkeypatch)
    store.set_brain_harness(ws, "Alpha", "shown")
    (store.bots_root() / store.HARNESS_FILE).write_text("{broken")

    def boom(*_a, **_k):
        raise OSError("disk full")
    monkeypatch.setattr(store, "_write_json", boom)
    with pytest.raises(OSError):
        store.set_brain_harness(ws, "Alpha", "shown")
    assert store.brain_harness("Alpha") == "hidden" and store.brain_harness("Beta") == "hidden"


def test_the_general_brain_has_no_harness(tmp_path, monkeypatch):
    from core import human_settings
    from core.project_agent import GENERAL_BRAIN, general_brain_dir
    ws = _ws(tmp_path, monkeypatch)
    general_brain_dir(ws).mkdir(parents=True, exist_ok=True)
    with pytest.raises(ValueError, match="General Brain"):
        store.set_brain_harness(ws, GENERAL_BRAIN, "hidden")
    assert GENERAL_BRAIN not in store.harness_brains(ws)
    assert all(r["scope"]["id"] != GENERAL_BRAIN for r in human_settings._bots()
               if r["key"] == "brain_harness")


def test_the_store_refuses_an_unknown_brain_or_value(tmp_path, monkeypatch):
    ws = _ws(tmp_path, monkeypatch)
    with pytest.raises(ValueError):
        store.set_brain_harness(ws, "Nope", "hidden")
    with pytest.raises(ValueError):
        store.set_brain_harness(ws, "Alpha", "off")
    assert store.all_harness() == {}


@pytest.fixture
def client(tmp_path, monkeypatch):
    from routers import bots as bots_router
    ws = _ws(tmp_path, monkeypatch)
    app = FastAPI()
    app.include_router(bots_router.router)
    tc = TestClient(app)
    tc.caller = with_caller(app)
    return tc, ws


@pytest.mark.parametrize("who", NOT_PERSON, ids=lambda c: c.kind)
def test_only_the_person_changes_a_brains_harness(client, who):
    c, _ws_dir = client
    c.caller["caller"] = who
    r = c.put("/api/bots/brain-harness/Alpha", json={"harness": "hidden"})
    assert r.status_code == 403 and "the person's decision" in r.json()["detail"]
    assert store.all_harness() == {}                   # nothing was written
    c.caller["caller"] = PERSON
    r = c.put("/api/bots/brain-harness/Alpha", json={"harness": "hidden"})
    assert r.status_code == 200 and r.json() == {"brain": "Alpha", "harness": "hidden"}
    assert store.brain_harness("Alpha") == "hidden"


def test_the_routes_read_every_brain_and_refuse_bad_bodies(client):
    c, _ws_dir = client
    brains = c.get("/api/bots/brain-harness").json()["brains"]
    assert brains["Alpha"] == "shown" and brains["Beta"] == "shown"
    assert c.put("/api/bots/brain-harness/Beta", json={"harness": "hidden"}).status_code == 200
    assert c.get("/api/bots/brain-harness").json()["brains"]["Beta"] == "hidden"
    assert c.put("/api/bots/brain-harness/Nope", json={"harness": "hidden"}).status_code == 404
    assert c.put("/api/bots/brain-harness/Alpha", json={"harness": "none"}).status_code == 422
    c.caller["caller"] = AGENT
    assert c.get("/api/bots/brain-harness").status_code == 200       # reading is anyone's


def test_human_settings_has_one_harness_row_per_brain(tmp_path, monkeypatch):
    from core import human_settings
    ws = _ws(tmp_path, monkeypatch)
    store.set_brain_harness(ws, "Beta", "hidden")
    rows = [r for r in human_settings._bots() if r["key"] == "brain_harness"]
    by = {r["scope"]["id"]: r for r in rows}
    assert by["Alpha"]["value"] == "shown" and by["Alpha"]["is_default"]
    assert by["Beta"]["value"] == "hidden" and not by["Beta"]["is_default"]
    assert by["Beta"]["change"]["path"] == "/api/bots/brain-harness/Beta"


# ── D2: what the setting drives ───────────────────────────────────────────────

def _git_repo(path: Path) -> Path:
    path.mkdir(parents=True)
    _g(path, "init", "-q", "-b", "main")
    return path.resolve()


def test_a_hidden_brains_repository_reads_attribution_off(tmp_path, monkeypatch):
    from core import repo_attribution as ra
    from core.repo_changes import hidden_brains
    ws = _ws(tmp_path, monkeypatch, brains=())
    hidden, shown, both = (_git_repo(tmp_path / n) for n in ("hidden", "shown", "both"))
    _bind(ws, "Quiet", hidden)
    _bind(ws, "Loud", shown)
    _bind(ws, "Other", both)
    # a second Brain binding ``both``, hidden
    doc = yaml.safe_load((ws / "Projects" / "Loud" / "bindings.yaml").read_text())
    doc["bindings"].append({**doc["bindings"][0], "repo": "both", "worktree": str(both)})
    (ws / "Projects" / "Loud" / "bindings.yaml").write_text(yaml.safe_dump(doc))
    assert not ra.attribution_off(hidden)
    store.set_brain_harness(ws, "Quiet", "hidden")
    store.set_brain_harness(ws, "Other", "hidden")
    assert ra.attribution_off(hidden)
    assert not ra.attribution_off(shown)
    assert ra.attribution_off(both)                    # any binding Brain hidden: hidden
    assert hidden_brains()[str(both)] == ["Other"]
    store.set_brain_harness(ws, "Quiet", "shown")
    assert not ra.attribution_off(hidden)


# ── D3: the literals ──────────────────────────────────────────────────────────

def test_the_harness_literals_equal_the_constants_they_mirror(monkeypatch):
    import config
    from core import hive_return
    from core.prompt_builder import SWARM_ATTRIBUTION
    from core.repo_pipeline_config import SWARM_IDENTITY
    from core.run_protocol.landing import run_trailer
    assert exposure_rules.HARNESS_CO_AUTHOR == SWARM_ATTRIBUTION["commit"]
    assert exposure_rules.HARNESS_PR_FOOTER == SWARM_ATTRIBUTION["pr"]
    assert exposure_rules.HARNESS_EMAIL == SWARM_IDENTITY[1]
    assert hive_return.dispatch_trailer("so_x") == f"{exposure_rules.HARNESS_DISPATCH_KEY} so_x"
    assert run_trailer("run_x") == f"{exposure_rules.HARNESS_RUN_KEY} run_x"
    assert SWARM_ATTRIBUTION["pr"].endswith(exposure_rules.HARNESS_PRODUCT)
    assert exposure_rules.HARNESS_DATA_DIR == config.default_app_data_dir().name + "/"
    for var in ("SWARM_WORKSPACE", "SWARMWS", "SWARM_DATA_DIR"):
        monkeypatch.delenv(var, raising=False)
    assert config.get_swarmws().name == exposure_rules.HARNESS_WORKSPACE
    assert set(exposure_rules.HARNESS_IDENTITY) == {
        SWARM_ATTRIBUTION["commit"], SWARM_ATTRIBUTION["pr"], SWARM_IDENTITY[1],
        exposure_rules.HARNESS_DISPATCH_KEY, exposure_rules.HARNESS_RUN_KEY, "SwarmAI",
        ".swarm-ai/", "SwarmWS"}


def test_harness_identity_matches_literals_and_a_standing_brain_name():
    hit = exposure_rules.harness_identity
    assert hit("see ~/.swarm-ai/SwarmWS/Projects") and hit("hive-dispatch: so_1")
    assert hit("built with swarmai") and not hit("a plain line about swarms")
    assert hit("the Lib brain", ["Lib"]) and hit("Lib: notes", ["Lib"])
    assert not hit("the Library", ["Lib"]) and not hit("the lib brain", ["Lib"])


# ── D3: SHIP holds what carries it ────────────────────────────────────────────

def _hidden(tmp_path, monkeypatch, checkout: Path, brain: str = "Quiet") -> Path:
    ws = _ws(tmp_path, monkeypatch, brains=())
    _bind(ws, brain, checkout)
    store.set_brain_harness(ws, brain, "hidden")
    return ws


def test_a_range_with_the_co_author_line_is_held_in_a_hidden_repository(repo, tmp_path, monkeypatch):
    ws = _hidden(tmp_path, monkeypatch, repo)
    _grant(repo)
    clean = _land(repo, "clean")
    leak = _land(repo, "leak", files={"notes/a.md": "one\ntwo\n" + CO_AUTHOR + "\n"})
    _land(repo, "above")
    out = _pass(repo)
    assert out["outcome"] == "pushed" and out["pushed"] == clean          # only below it
    assert _origin(repo) == clean
    held = _landing(repo, leak)
    assert held["state"] == "held" and held["hold"]["by"] == "scan"
    facts = held["hold"]["facts"]
    assert facts["rule"] == "harness-identity" and facts["count"] == 1
    assert facts["findings"] == [{"commit": leak, "where": "notes/a.md:3", "rule": "harness-identity"}]
    assert leak[:12] in held["hold"]["why"] and "notes/a.md:3" in held["hold"]["why"]
    assert "harness-identity" in held["hold"]["why"]
    assert "in the lines they add." in held["hold"]["why"]
    log = Path(facts["logs"][0]).read_text()
    assert log == f"{leak} notes/a.md:3: harness-identity\n"
    assert ship_engine.scan_found(facts) == facts["logs"]
    # the next pass holds it again and pushes nothing; a later clean landing does not clear it
    _land(repo, "remove", files={"notes/a.md": "one\ntwo\n"})
    assert _pass(repo)["outcome"] == "scan_failed" and _origin(repo) == clean
    # the person shows the harness again: the hold goes and the range ships
    store.set_brain_harness(ws, "Quiet", "shown")
    out = _pass(repo)
    assert out["outcome"] == "pushed" and _origin(repo) == _head(repo)
    assert _landing(repo, leak)["hold"] is None


def test_the_same_range_in_another_repository_is_pushed(repo, tmp_path, monkeypatch):
    ws = _ws(tmp_path, monkeypatch, brains=())
    _bind(ws, "Loud", repo)                            # bound, harness shown
    _grant(repo)
    _land(repo, "leak", files={"notes/a.md": CO_AUTHOR + "\n"}, body="\n\n" + CO_AUTHOR)
    out = _pass(repo)
    assert out["outcome"] == "pushed" and _origin(repo) == _head(repo)


def test_a_clean_range_in_a_hidden_repository_is_pushed(repo, tmp_path, monkeypatch):
    _hidden(tmp_path, monkeypatch, repo)
    _grant(repo)
    _land(repo, "one", files={"src/a.py": "x = 1\n"})
    _land(repo, "two", files={"src/a.py": "x = 2\n", "docs/b.md": "the Library\n"})
    out = _pass(repo)
    assert out["outcome"] == "pushed" and _origin(repo) == _head(repo)


def test_the_message_author_and_brain_name_are_read_too(repo, tmp_path, monkeypatch):
    _hidden(tmp_path, monkeypatch, repo)
    _grant(repo)
    by_msg = _land(repo, "msg", body="\n\nHive-Dispatch: so_aaaaaaaaaaaa")
    out = _pass(repo)
    assert out["outcome"] == "scan_failed" and out["pushed"] is None
    assert _landing(repo, by_msg)["hold"]["facts"]["findings"][0]["where"] == "message line 3"
    assert "in their messages." in _landing(repo, by_msg)["hold"]["why"]
    _g(repo, "reset", "-q", "--hard", _origin(repo))      # the owner rewrites the branch
    monkeypatch.setenv("GIT_AUTHOR_EMAIL", "swarm@swarmai.dev")
    by_author = _land(repo, "author")
    monkeypatch.setenv("GIT_AUTHOR_EMAIL", "t@t")
    assert _pass(repo)["outcome"] == "scan_failed"
    assert _landing(repo, by_author)["hold"]["facts"]["findings"][0]["where"] == "author"
    assert "in their author or committer fields." in _landing(repo, by_author)["hold"]["why"]
    _g(repo, "reset", "-q", "--hard", _origin(repo))
    by_name = _land(repo, "name", files={"README.md": "Kept in the Quiet brain.\n"})
    assert _pass(repo)["outcome"] == "scan_failed"
    assert _landing(repo, by_name)["hold"]["facts"]["findings"][0]["where"] == "README.md:1"
    _g(repo, "reset", "-q", "--hard", _origin(repo))
    both = _land(repo, "both", files={"b.md": CO_AUTHOR + "\n"}, body="\n\nbuilt in SwarmWS")
    assert _pass(repo)["outcome"] == "scan_failed"
    assert "in their messages and the lines they add." in _landing(repo, both)["hold"]["why"]


def test_a_delivery_by_command_is_held_and_its_command_never_runs(repo, tmp_path, monkeypatch):
    from core import ship_policy
    _hidden(tmp_path, monkeypatch, repo)
    _grant(repo)
    ran = tmp_path / "ran"
    deliver = tmp_path / "deliver.sh"
    deliver.write_text(f"#!/bin/sh\ntouch {ran}\necho r1\n")
    deliver.chmod(0o755)
    monkeypatch.setattr(ship_policy, "delivery", lambda _repo: {
        "method": "command", "deliver_command": [str(deliver)],
        "readback_command": [str(deliver)], "source": "person"})
    leak = _land(repo, "leak", files={"a.md": CO_AUTHOR + "\n"})
    out = _pass(repo)
    assert out["outcome"] == "scan_failed" and not ran.exists()
    assert _landing(repo, leak)["hold"]["facts"]["findings"][0]["where"] == "a.md:1"
    assert ship_ledger.load(repo)["landings"][0]["state"] == "held"


def test_new_paths_renames_and_binary_content_are_read(repo, tmp_path, monkeypatch):
    _hidden(tmp_path, monkeypatch, repo)
    _grant(repo)
    by_path = _land(repo, "path", files={"SwarmWS/notes.md": "clean\n"})
    assert _pass(repo)["outcome"] == "scan_failed"
    assert [f["where"] for f in _landing(repo, by_path)["hold"]["facts"]["findings"]] == [
        "SwarmWS/notes.md (its path)"]
    assert "in the paths of files they add or rename." in _landing(repo, by_path)["hold"]["why"]
    _g(repo, "reset", "-q", "--hard", _origin(repo))
    (repo / "plain.md").write_text("clean and long enough to be seen as the same file\n")
    _g(repo, "add", "-A")
    _g(repo, "-c", "core.hooksPath=/dev/null", "commit", "-qm", "plain")
    _g(repo, "-c", "core.hooksPath=/dev/null", "push", "-q", "origin", "main")
    renamed = _land(repo, "rename", files={
        "plain.md": None, "docs/SwarmAI-setup.md": "clean and long enough to be seen as the same file\n"})
    assert _pass(repo)["outcome"] == "scan_failed"
    assert [f["where"] for f in _landing(repo, renamed)["hold"]["facts"]["findings"]] == [
        "docs/SwarmAI-setup.md (its path)"]
    _g(repo, "reset", "-q", "--hard", _origin(repo))
    (repo / "blob.bin").write_bytes(b"\x00\x01" + b"x" * 3000 + CO_AUTHOR.encode() + b"\x00")
    binary = _land(repo, "binary", files={"keep.txt": "k\n"})
    assert _pass(repo)["outcome"] == "scan_failed"
    assert [f["where"] for f in _landing(repo, binary)["hold"]["facts"]["findings"]] == [
        "blob.bin (binary content)"]
    assert "in their binary files' content." in _landing(repo, binary)["hold"]["why"]


def test_a_hidden_brain_whose_bindings_cannot_be_read_holds_every_delivery(repo, tmp_path, monkeypatch):
    ws = _hidden(tmp_path, monkeypatch, repo)
    _grant(repo)
    leak = _land(repo, "leak", files={"a.md": CO_AUTHOR + "\n"})
    assert _pass(repo)["outcome"] == "scan_failed"
    (ws / "Projects" / "Quiet" / "bindings.yaml").write_text("bindings: 7\n")      # cannot load
    before = _origin(repo)
    out = _pass(repo)
    assert out["outcome"] == "scan_failed" and _origin(repo) == before
    hold = _landing(repo, leak)["hold"]
    assert hold["by"] == "scan" and hold["facts"]["unresolved"] and hold["facts"]["brains"] == ["Quiet"]
    assert "could not run" in hold["why"]
    from core.swarm_out_wake import scan_not_run
    assert scan_not_run(hold["facts"])[1] is True       # read as a scan that could not run
    # a shown Brain's broken bindings hold nothing
    store.set_brain_harness(ws, "Quiet", "shown")
    out = _pass(repo)
    assert out["outcome"] == "pushed" and _origin(repo) == _head(repo)


def test_an_owner_cannot_release_a_harness_hold_and_is_told_how_it_clears(repo, tmp_path, monkeypatch):
    from core.caller_identity import Caller
    from tests.test_ship_engine import SID
    _hidden(tmp_path, monkeypatch, repo)
    _grant(repo)
    leak = _land(repo, "leak", files={"a.md": CO_AUTHOR + "\n"})
    _pass(repo)
    with pytest.raises(ship_engine.ShipError, match="Rewrite them"):
        ship_engine.owner_release(Caller("agent", SID), repo, _landing(repo, leak)["id"])


def test_an_unlistable_workspace_leaves_the_hidden_brains_unresolved(tmp_path, monkeypatch):
    from core import repo_changes
    ws = _ws(tmp_path, monkeypatch)
    real_listdir = repo_changes.os.listdir

    def refuse(path):
        if str(path).endswith("Projects"):
            raise PermissionError(path)
        return real_listdir(path)
    monkeypatch.setattr(repo_changes.os, "listdir", refuse)
    assert repo_changes.harness_state() == ({}, [])          # nobody hidden: nothing unknown
    monkeypatch.setattr(repo_changes.os, "listdir", real_listdir)
    store.set_brain_harness(ws, "Alpha", "hidden")
    monkeypatch.setattr(repo_changes.os, "listdir", refuse)
    assert repo_changes.harness_state() == ({}, ["*"])
