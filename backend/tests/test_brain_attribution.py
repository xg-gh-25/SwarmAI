"""A Brain's ``attribution: none`` drives SHIP's harness-identity check, and the person-only
harness switch that once stood in for it is gone (the SwarmAI Brain's designs
2026-12-15-brain-attribution-off and 2026-12-15-brain-publication D3).

What is tested (a real workspace with bindings.yaml, real git repositories with a local bare
``origin``, the real SHIP pass):
- the switch is gone: no ``/api/bots/brain-harness`` route, no store functions or record kind,
  no Human settings row; ``brain-harness`` is not a reserved Bot id any more;
- the declaration: ``attribution: none`` makes the repositories the Brain binds
  attribution-off, ``swarm`` (or none said) does not, and a repository bound by one Brain
  saying it and one not is attribution-off;
- the literals: each ``exposure_rules`` harness literal equals the constant it mirrors; a
  Brain's name matches standing alone, never inside a longer word;
- the check: a range carrying the co-author line in such a repository is held
  (``by="scan"``) with facts naming the commit, ``path:line`` and the rule id, and nothing is
  pushed; the same range in a repository whose Brain does not say it is pushed; a clean range
  is pushed; the message, author and the Brain's own name are read too; the hold goes once
  the Brain's bindings.yaml stops saying it; a delivery by command is held the same way, its
  command never run;
- a Brain whose bindings.yaml cannot be loaded while it says ``attribution: none``: every
  delivery waits; one whose broken file says nothing about attribution holds nothing;
- the earlier switch's record is carried into the declaration once: a Brain it hid gets
  ``attribution: none`` (its file otherwise unchanged), one whose file already says
  something keeps it, and the record is moved aside, never deleted.
Mutation: make ``repo_changes.harness_state`` skip the ``attribution`` check (read every Brain
as ``swarm``) -> the hold and predicate tests go red; make ``_may_hide`` return False -> the
unreadable-bindings test goes red.
"""
from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from core import exposure_rules, ship_engine, ship_ledger
from tests.test_ship_engine import (KEY, _g, _grant, _head, _iso, _land, _landing,  # noqa: F401
                                    _origin, _pass, repo)

CO_AUTHOR = "Co-Authored-By: Swarm <swarm@swarmai.dev>"


def _ws(tmp_path, monkeypatch) -> Path:
    ws = tmp_path / "ws"
    (ws / "Projects").mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("SWARM_WORKSPACE", str(ws))
    return ws


def _bind(ws: Path, brain: str, checkout: Path, attribution: "str | None" = None) -> Path:
    doc: dict = {"bindings": [{
        "repo": checkout.name, "kind": "external", "clone": "https://example.com/r.git",
        "worktree": str(checkout),
        "delivery_contract": {"remote_kind": "github-pr", "branch": "main",
                              "review_path": "github-pr", "auto_send": "manual-push"}}]}
    if attribution is not None:
        doc["attribution"] = attribution
    path = ws / "Projects" / brain / "bindings.yaml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(doc))
    return path


def _say(ws: Path, brain: str, attribution: "str | None") -> None:
    path = ws / "Projects" / brain / "bindings.yaml"
    doc = yaml.safe_load(path.read_text())
    doc.pop("attribution", None)
    if attribution is not None:
        doc["attribution"] = attribution
    path.write_text(yaml.safe_dump(doc))


# ── the switch is gone ────────────────────────────────────────────────────────

def test_no_brain_harness_route_store_record_or_row_remains():
    from core import human_settings
    from core.bots import record_hashes, store
    from core.bots.definition import valid_bot_id
    from routers.bots import router
    paths = {getattr(r, "path", "") for r in router.routes}
    assert not [p for p in paths if "harness" in p], paths
    for name in ("brain_harness", "all_harness", "harness_of", "harness_brains",
                 "set_brain_harness", "HARNESS_FILE", "HARNESS_VALUES"):
        assert not hasattr(store, name), name
    assert not hasattr(record_hashes, "OTHER_GLOBAL_KINDS") and not hasattr(record_hashes, "matches")
    assert "harness" not in record_hashes._FILES and "harness" not in record_hashes.KINDS
    assert "brain_harness" not in human_settings.SETTINGS
    assert valid_bot_id("brain-harness")


# ── the declaration and what it drives ────────────────────────────────────────

def _git_repo(path: Path) -> Path:
    path.mkdir(parents=True)
    _g(path, "init", "-q", "-b", "main")
    return path.resolve()


def test_attribution_none_makes_its_repositories_attribution_off(tmp_path, monkeypatch):
    from core import repo_attribution as ra
    from core.repo_changes import hidden_brains
    ws = _ws(tmp_path, monkeypatch)
    hidden, shown, both = (_git_repo(tmp_path / n) for n in ("hidden", "shown", "both"))
    _bind(ws, "Quiet", hidden)
    _bind(ws, "Loud", shown, "swarm")
    _bind(ws, "Other", both)
    # a second Brain binding ``both``, saying nothing
    doc = yaml.safe_load((ws / "Projects" / "Loud" / "bindings.yaml").read_text())
    doc["bindings"].append({**doc["bindings"][0], "repo": "both", "worktree": str(both)})
    (ws / "Projects" / "Loud" / "bindings.yaml").write_text(yaml.safe_dump(doc))
    assert not ra.attribution_off(hidden)
    _say(ws, "Quiet", "none")
    _say(ws, "Other", "none")
    assert ra.attribution_off(hidden)
    assert not ra.attribution_off(shown)
    assert ra.attribution_off(both)                    # any binding Brain saying it
    assert hidden_brains()[str(both)] == ["Other"]
    _say(ws, "Quiet", "swarm")
    assert not ra.attribution_off(hidden)


# ── the literals ──────────────────────────────────────────────────────────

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


# ── SHIP holds what carries it ────────────────────────────────────────────

def _hidden(tmp_path, monkeypatch, checkout: Path, brain: str = "Quiet") -> Path:
    ws = _ws(tmp_path, monkeypatch)
    _bind(ws, brain, checkout, "none")
    return ws


def test_a_range_with_the_co_author_line_is_held_where_attribution_is_none(repo, tmp_path, monkeypatch):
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
    # the Brain no longer says attribution: none: the hold goes and the range ships
    _say(ws, "Quiet", None)
    out = _pass(repo)
    assert out["outcome"] == "pushed" and _origin(repo) == _head(repo)
    assert _landing(repo, leak)["hold"] is None


def test_the_same_range_in_another_repository_is_pushed(repo, tmp_path, monkeypatch):
    ws = _ws(tmp_path, monkeypatch)
    _bind(ws, "Loud", repo)                            # bound, attribution not off
    _grant(repo)
    _land(repo, "leak", files={"notes/a.md": CO_AUTHOR + "\n"}, body="\n\n" + CO_AUTHOR)
    out = _pass(repo)
    assert out["outcome"] == "pushed" and _origin(repo) == _head(repo)


def test_a_clean_range_where_attribution_is_none_is_pushed(repo, tmp_path, monkeypatch):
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


def test_a_hiding_brain_whose_bindings_cannot_be_read_holds_every_delivery(repo, tmp_path, monkeypatch):
    ws = _hidden(tmp_path, monkeypatch, repo)
    _grant(repo)
    leak = _land(repo, "leak", files={"a.md": CO_AUTHOR + "\n"})
    assert _pass(repo)["outcome"] == "scan_failed"
    path = ws / "Projects" / "Quiet" / "bindings.yaml"
    path.write_text("attribution: none\nbindings: 7\n")               # cannot load
    before = _origin(repo)
    out = _pass(repo)
    assert out["outcome"] == "scan_failed" and _origin(repo) == before
    hold = _landing(repo, leak)["hold"]
    assert hold["by"] == "scan" and hold["facts"]["unresolved"] and hold["facts"]["brains"] == ["Quiet"]
    assert "could not run" in hold["why"] and "attribution: none" in hold["why"]
    from core.swarm_out_wake import scan_not_run
    assert scan_not_run(hold["facts"])[1] is True       # read as a scan that could not run
    # not YAML at all, with the line still there: still unknown
    path.write_text("attribution: none\nbindings: [\n")
    assert _pass(repo)["outcome"] == "scan_failed" and _origin(repo) == before
    # a broken file that says nothing about attribution holds nothing
    path.write_text("bindings: 7\n")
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


def test_an_unlistable_workspace_leaves_the_hiding_brains_unresolved(tmp_path, monkeypatch):
    from core import repo_changes
    _ws(tmp_path, monkeypatch)
    assert repo_changes.harness_state() == ({}, [])          # nobody hides: nothing unknown
    real_listdir = repo_changes.os.listdir

    def refuse(path):
        if str(path).endswith("Projects"):
            raise PermissionError(path)
        return real_listdir(path)
    monkeypatch.setattr(repo_changes.os, "listdir", refuse)
    assert repo_changes.harness_state() == ({}, ["*"])


# ── the earlier switch, carried into the declaration once ──────────────────────
