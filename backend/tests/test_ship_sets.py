"""SHIP's delivery of a set across repositories and of a landing delivered by hand
(core/ship_sets, core/ship_engine ``_hand_stop`` / ``owner_delivered``, core/ship_ledger
``record_hand_delivery`` / ``reached_origin``; design
docs/design/2026-12-21-ship-delivery-sets.md).

Method: a temp toolkit (``<data dir>/internal``) with one profile for the made-up host
``git.example.test`` whose delivery takes several repositories in one review
(``multi_repo``), and two small fake commands under its ``bin/``: the deliver command
records each call (its arguments, the manifest it was handed, its working directory and
the reviewers in its environment) and prints a made-up review reference; the readback
answers as a mode file says. Two real checkouts (``core`` and ``svc``) whose origins name
that host (SHIP's own git reaches two local bare repositories through the test's seam),
bound in one Brain with the same ``delivery_group``; real landings stamped with a
session's key, as the landing code stamps them; the real policy file, ledgers and passes.
No test names a real code host or review tool.

Questions answered:
- one owner's landings in two repositories of one group go out in one deliver and one
  readback call, over one manifest holding both, and both ledgers record the one review;
  nothing is delivered again by either repository's later pass;
- a repository that links to nothing is a set of one, through the same manifest; a
  profile without ``multi_repo`` keeps the one-repository call;
- landings of different owners do not link, so an unrelated held landing stops nothing;
- the manifest, the arguments and the environment carry nothing read from a ledger;
- a set waits, sending nothing, while one member's landing of the set's owner is held,
  and while a dispatch owner still has returned code to land (bounded: it then stops at
  ``incomplete``; ``ship now`` delivers what landed);
- a member that cannot be rebased, or a readback missing a member's commits, sends
  nothing more for the set, records the failure on every member, raises one Needs You
  item and is not run again by the automatic pass;
- a landing recorded delivered by hand is never delivered; only its owner session or the
  person records it, never for a push repository, a landing on origin or one delivered;
- a landing above one delivered by hand waits until origin holds that change, then goes
  alone;
- the design doc states the command contract.
"""
from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from core import app_session_id as asi
from core import caller_identity, ship_engine, ship_ledger, ship_policy, ship_sets
from core.caller_identity import Caller
from tests.caller_helpers import NOT_PERSON, with_caller

SID = "11111111-2222-3333-4444-555555555555"
OTHER_SID = "99999999-2222-3333-4444-555555555555"
KEY = asi.session_key(SID)
OTHER_KEY = asi.session_key(OTHER_SID)
PERSON = caller_identity.PERSON
AGENT = Caller("agent", SID)
OTHER_AGENT = Caller("agent", OTHER_SID)
LATER = 10 ** 10
HOST = "ssh://git.example.test/team/{}.git"

DELIVER = r'''
import json, os, sys
from pathlib import Path
here = Path(sys.argv[0]).parent
state = here / "state.json"
data = json.loads(state.read_text()) if state.exists() else {"delivers": [], "readbacks": []}
args = sys.argv[1:]
row = {"args": args, "cwd": os.getcwd(), "reviewers": os.environ.get("SWARM_DELIVERY_REVIEWERS"),
       "env": {k: v for k, v in os.environ.items() if k.startswith("SWARM")}}
if "--set" in args:
    manifest = Path(args[args.index("--set") + 1])
    row["manifest_text"] = manifest.read_text()
    m = json.loads(row["manifest_text"])
    row["manifest"] = m
    row["desc"] = Path(m["description"]).read_text()
else:
    row["desc"], row["range"] = Path(args[-2]).read_text(), args[-1]
data["delivers"].append(row)
state.write_text(json.dumps(data))
print("delivering...")
print(f"review-{len(data['delivers'])}")
'''

READBACK = r'''
import json, subprocess, sys
from pathlib import Path
here = Path(sys.argv[0]).parent
state = here / "state.json"
data = json.loads(state.read_text())
args = sys.argv[1:]
data["readbacks"].append({"args": args})
state.write_text(json.dumps(data))
mode = (here / "mode").read_text().strip()
last = data["delivers"][-1]
if "--set" in args:
    m = json.loads(Path(args[-1]).read_text())
    repos = [{"checkout": r["checkout"], "commits": subprocess.run(
        ["git", "-C", r["checkout"], "rev-list", r["range"]], capture_output=True,
        text=True).stdout.split()} for r in m["repos"]]
    if mode == "missing_member":
        repos = repos[:-1]
    answer = {"state": "draft" if mode == "draft" else "published", "description": last["desc"],
              "repos": repos}
else:
    commits = subprocess.run(["git", "rev-list", args[-1]], capture_output=True,
                             text=True).stdout.split()
    answer = {"state": "draft" if mode == "draft" else "published", "description": last["desc"],
              "commits": commits}
print(json.dumps(answer))
'''


def _g(cwd, *a, env=None, check=True):
    return subprocess.run(["git", "-C", str(cwd), *a], check=check, capture_output=True,
                          text=True, env={**os.environ, **(env or {})}).stdout


def _script(path: Path, body: str) -> Path:
    path.write_text(f"#!{sys.executable}\n{body}")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return path


@pytest.fixture(autouse=True)
def _iso(tmp_path, monkeypatch):
    data = tmp_path / "appdata"
    ws = data / "SwarmWS"
    (ws / "Projects").mkdir(parents=True)
    monkeypatch.setattr("config.get_app_data_dir", lambda: data)
    monkeypatch.setenv("SWARM_WORKSPACE", str(ws))
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    (tmp_path / "home").mkdir()
    for k, v in {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
                 "GIT_COMMITTER_EMAIL": "t@t"}.items():
        monkeypatch.setenv(k, v)
    for k in ("SWARM_APP_SESSION_ID", "SWARM_TURN_ID", "GIT_REFLOG_ACTION", "SWARMAI_MODE",
              "SWARM_SHIP_REVIEW", "SWARM_DELIVERY_REVIEWERS"):
        monkeypatch.delenv(k, raising=False)
    getattr(ship_engine, "_RESULTS", {}).clear()
    monkeypatch.setattr(ship_engine, "SETTLE_S", 0)


def _kit() -> Path:
    from core import internal_toolkit as tk
    return tk.toolkit_dir()


def _profile(multi_repo: bool = True) -> None:
    d = _kit() / "code-host-profiles"
    d.mkdir(parents=True, exist_ok=True)
    lines = ["profiles:", "  - name: example-internal", '    hosts: ["git.example.test"]',
             "    kind: internal", "    delivery_contract: {remote_kind: self-hosted-main}",
             "    delivery:", '      deliver: "bin/deliver --team widgets"',
             '      readback: "bin/readback"']
    if multi_repo:
        lines.append("      multi_repo: true")
    (d / "example.yaml").write_text("\n".join(lines) + "\n", encoding="utf-8")


class Kit:
    def __init__(self, b: Path):
        self.bin = b

    def state(self) -> dict:
        p = self.bin / "state.json"
        return json.loads(p.read_text()) if p.exists() else {"delivers": [], "readbacks": []}

    def mode(self, m: str) -> None:
        (self.bin / "mode").write_text(m)


@pytest.fixture()
def kit():
    b = _kit() / "bin"
    b.mkdir(parents=True)
    _script(b / "deliver", DELIVER)
    _script(b / "readback", READBACK)
    (b / "mode").write_text("published")
    _profile()
    return Kit(b)


def _checkout(tmp_path: Path, name: str, monkeypatch) -> Path:
    origin = tmp_path / f"{name}-origin.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(origin)], check=True)
    r = tmp_path / name
    subprocess.run(["git", "clone", "-q", str(origin), str(r)], check=True, capture_output=True)
    _g(r, "checkout", "-q", "-B", "main")
    (r / "a.txt").write_text("a\n")
    _g(r, "add", "-A")
    _g(r, "-c", "core.hooksPath=/dev/null", "commit", "-qm", "init")
    _g(r, "-c", "core.hooksPath=/dev/null", "push", "-q", "origin", "main")
    _g(r, "branch", "-q", "--set-upstream-to=origin/main", "main")
    _g(r, "remote", "set-url", "origin", HOST.format(name))
    from core import ship_git
    monkeypatch.setattr(ship_git, "_FIXED",
                        (*ship_git._FIXED, f"url.{origin}.insteadOf={HOST.format(name)}"))
    return r.resolve()


def _bind(repos: "dict[str, Path]", group: "str | None" = "vs1", reviewers: str = "") -> None:
    d = Path(os.environ["SWARM_WORKSPACE"]) / "Projects" / "Widget"
    d.mkdir(parents=True, exist_ok=True)
    rows = ["bindings:"]
    for name, r in repos.items():
        rows += [f"  - repo: {name}", "    kind: internal", f"    clone: {HOST.format(name)}",
                 f"    worktree: {r}", "    delivery_contract:",
                 "      remote_kind: self-hosted-main", "      branch: main",
                 "      version_set: widgets/main"]
        if group:
            rows.append(f"      delivery_group: {group}")
        if reviewers:
            rows.append(f"      reviewers: [{reviewers}]")
    (d / "bindings.yaml").write_text("\n".join(rows) + "\n", encoding="utf-8")


@pytest.fixture()
def two(tmp_path, monkeypatch, kit):
    from core import ship_git
    monkeypatch.setattr(ship_git, "_FILE_NEVER", ship_git._FILE_OK)
    core_r = _checkout(tmp_path, "core", monkeypatch)
    svc_r = _checkout(tmp_path, "svc", monkeypatch)
    _bind({"core": core_r, "svc": svc_r})
    return core_r, svc_r


def _head(repo) -> str:
    return _g(repo, "rev-parse", "main").strip()


def _origin(repo) -> str:
    return _g(repo.parent / f"{repo.name}-origin.git", "rev-parse", "main").strip()


def _land(repo, name, *, key=KEY, files=None, message=None) -> str:
    """One session landing on main, made as the landing code makes it; the new tip."""
    onto = _head(repo)
    branch = f"session/{key}-{name}"
    _g(repo, "checkout", "-q", "-b", branch)
    for path, text in (files or {f"{name}.txt": name + "\n"}).items():
        (repo / path).write_text(text)
    _g(repo, "add", "-A")
    _g(repo, "-c", "core.hooksPath=/dev/null", "commit", "-q", "-m", message or f"Add {name}")
    _g(repo, "checkout", "-q", "main")
    action = f"swarm-land {branch} session={key} turn=none onto={onto}"
    _g(repo, "merge", "-q", "--ff-only", branch, env={"GIT_REFLOG_ACTION": action})
    return _head(repo)


def _pass(repo, **kw):
    return ship_engine.ship_pass(repo, "main", now=kw.pop("now", LATER), **kw)


def _landing(repo, new):
    ship_ledger.refresh(repo, "main")
    return next(lg for lg in ship_ledger.load(repo)["landings"] if lg["new"] == new)


def _items():
    from core import attention_authority as aa
    return aa._collect_ship_deliveries()


def _push_elsewhere(repo, name, files) -> str:
    other = repo.parent / f"other-{repo.name}-{name}"
    subprocess.run(["git", "clone", "-q", str(repo.parent / f"{repo.name}-origin.git"),
                    str(other)], check=True, capture_output=True)
    for path, text in files.items():
        (other / path).write_text(text)
    _g(other, "add", "-A")
    _g(other, "-c", "core.hooksPath=/dev/null", "commit", "-qm", f"elsewhere {name}")
    _g(other, "-c", "core.hooksPath=/dev/null", "push", "-q", "origin", "HEAD:main")
    return _origin(repo)


# ── a set ─────────────────────────────────────────────────────────────────────

def test_a_set_is_delivered_as_one_review(two, kit):
    core_r, svc_r = two
    _bind({"core": core_r, "svc": svc_r}, reviewers="alice")
    c_base, s_base = _origin(core_r), _origin(svc_r)
    c_tip = _land(core_r, "types", message="Add the new types")
    s_tip = _land(svc_r, "mapper", message="Map the new members")
    out = _pass(core_r)
    assert out["outcome"] == "delivered", out
    st = kit.state()
    assert len(st["delivers"]) == 1 and len(st["readbacks"]) == 1
    call = st["delivers"][0]
    assert call["args"][:3] == ["--team", "widgets", "--set"]
    m = call["manifest"]
    assert m["version"] == ship_sets.MANIFEST_VERSION
    repos = {r["name"]: r for r in m["repos"]}
    assert set(repos) == {"core", "svc"}
    assert repos["core"]["range"] == f"{c_base}..{c_tip}"
    assert repos["svc"]["range"] == f"{s_base}..{s_tip}"
    assert repos["core"]["commits"] == [c_tip] and repos["svc"]["commits"] == [s_tip]
    assert repos["core"]["checkout"] == str(core_r) and repos["core"]["branch"] == "main"
    assert repos["svc"]["contract"]["delivery_group"] == "vs1"
    assert repos["svc"]["contract"]["version_set"] == "widgets/main"   # as written
    assert "## core" in call["desc"] and "Map the new members" in call["desc"]
    assert call["reviewers"] == "alice"
    assert call["cwd"] != str(core_r) and call["cwd"] != str(svc_r)
    assert st["readbacks"][0]["args"][:2] == ["--set", "review-1"]
    for r, tip in ((core_r, c_tip), (svc_r, s_tip)):
        lg = _landing(r, tip)
        assert lg["delivered"]["review"] == "review-1"
        rows = ship_ledger.load(r)["deliveries"]["main"]
        assert rows[-1]["set"] == ["core", "svc"]
        assert _origin(r) == (c_base if r == core_r else s_base)        # a review, no push
    assert out["delivery"]["set"] == ["core", "svc"]
    # neither repository's later pass sends it again
    assert _pass(svc_r)["outcome"] in ("nothing", "up_to_date")
    assert _pass(core_r)["outcome"] in ("nothing", "up_to_date")
    assert len(kit.state()["delivers"]) == 1
    assert _items() == []


def test_a_repository_alone_is_a_set_of_one(tmp_path, monkeypatch, kit):
    from core import ship_git
    monkeypatch.setattr(ship_git, "_FILE_NEVER", ship_git._FILE_OK)
    core_r = _checkout(tmp_path, "core", monkeypatch)
    _bind({"core": core_r}, group=None)
    tip = _land(core_r, "one", message="Add one")
    out = _pass(core_r)
    assert out["outcome"] == "delivered", out
    call = kit.state()["delivers"][0]
    assert "--set" in call["args"] and [r["name"] for r in call["manifest"]["repos"]] == ["core"]
    assert call["desc"].strip() == "Add one"           # as one repository's delivery reads
    assert _landing(core_r, tip)["delivered"]["review"] == "review-1"


def test_a_profile_without_multi_repo_keeps_the_one_repository_call(two, kit):
    _profile(multi_repo=False)
    core_r, svc_r = two
    assert "multi_repo" not in ship_policy.delivery(core_r)
    c_tip = _land(core_r, "types")
    _land(svc_r, "mapper")
    assert _pass(core_r)["outcome"] == "delivered"
    assert _pass(svc_r)["outcome"] == "delivered"
    calls = kit.state()["delivers"]
    assert len(calls) == 2
    assert all("--set" not in c["args"] for c in calls)
    assert calls[0]["args"][:2] == ["--team", "widgets"] and len(calls[0]["args"]) == 4
    assert calls[0]["range"].endswith(c_tip)


def test_unlinked_repositories_are_separate_sets(two, kit):
    core_r, svc_r = two
    c_tip = _land(core_r, "types")
    s_tip = _land(svc_r, "other", key=OTHER_KEY)
    ship_engine.owner_hold(OTHER_AGENT, svc_r, _landing(svc_r, s_tip)["id"], "sure?")
    out = _pass(core_r)
    assert out["outcome"] == "delivered", out
    m = kit.state()["delivers"][0]["manifest"]
    assert [r["name"] for r in m["repos"]] == ["core"]
    assert _landing(core_r, c_tip)["delivered"]
    assert not _landing(svc_r, s_tip).get("delivered")


def test_the_manifest_carries_nothing_from_the_ledger(two, kit):
    core_r, svc_r = two
    c_tip = _land(core_r, "types")
    s_tip = _land(svc_r, "mapper")
    ship_ledger.refresh(core_r, "main")
    # a session's forged entries in the ledger it can write
    path = ship_ledger.ledger_path(core_r)
    led = json.loads(path.read_text())
    led.setdefault("deliveries", {})["main"] = [{"review": "FORGED-REVIEW", "landings": []}]
    led["pending_delivery"] = {"main": {"review": "FORGED-PENDING", "step": "deliver",
                                        "origin": "0" * 40, "tip": "0" * 40}}
    path.write_text(json.dumps(led))
    assert _pass(core_r)["outcome"] == "delivered"
    call = kit.state()["delivers"][0]
    blob = json.dumps(call)
    assert "FORGED" not in blob
    ids = [_landing(core_r, c_tip)["id"], _landing(svc_r, s_tip)["id"]]
    assert not any(i in blob for i in ids)
    assert KEY not in call["manifest_text"]
    assert set(call["manifest"]) == {"version", "description", "repos"}
    assert set(call["manifest"]["repos"][0]) == {"name", "checkout", "branch", "url", "origin",
                                                "tip", "range", "commits", "contract"}


def test_a_set_waits_while_a_member_is_not_ready(two, kit):
    core_r, svc_r = two
    c_tip = _land(core_r, "types")
    s_tip = _land(svc_r, "mapper")
    ship_engine.owner_hold(AGENT, svc_r, _landing(svc_r, s_tip)["id"], "not yet")
    out = _pass(core_r)
    assert out["outcome"] == "waiting", out
    assert "svc" in out["why"] and "held" in out["why"]
    assert out["set"]["waits_for"] == "svc"
    assert kit.state()["delivers"] == []
    assert not _landing(core_r, c_tip).get("delivered")
    assert _items() == []                              # waiting asks nothing of anyone
    ship_engine.owner_release(AGENT, svc_r, _landing(svc_r, s_tip)["id"])
    assert _pass(core_r)["outcome"] == "delivered"
    assert len(kit.state()["delivers"][0]["manifest"]["repos"]) == 2


def test_a_dispatch_still_landing_waits_then_stops_incomplete(two, kit, monkeypatch):
    core_r, svc_r = two
    c_tip = _land(core_r, "types")
    _land(svc_r, "mapper")
    asked = []
    monkeypatch.setattr(ship_sets, "_still_landing", lambda w: asked.append(w) or True)
    at = float(_landing(core_r, c_tip)["at"])
    out = _pass(core_r, now=at + 10)
    assert out["outcome"] == "waiting" and "still has returned code to land" in out["why"], out
    assert asked == [f"session:{KEY}"]
    assert kit.state()["delivers"] == []
    out = _pass(core_r, now=at + ship_sets.SET_WAIT_S + 1)
    assert out["outcome"] == "delivery_failed" and out["delivery"]["step"] == "incomplete", out
    svc_last = ship_ledger.load(svc_r)["pending_delivery"]["main"]
    assert svc_last["step"] == "incomplete" and svc_last["set"] == ["core", "svc"]
    items = _items()
    assert len(items) == 1 and "core" in items[0].dispatch["message"] \
        and "svc" in items[0].dispatch["message"]
    assert kit.state()["delivers"] == []
    # the person (or an owner session) says go: what has landed goes as one review
    out = ship_engine.ship_now(PERSON, core_r)
    assert out["outcome"] == "delivered", out
    assert len(kit.state()["delivers"]) == 1


def test_still_landing_reads_only_a_dispatchs_returned_code(monkeypatch):
    from core import swarm_out_settle
    seen = []
    monkeypatch.setattr(swarm_out_settle, "code_waiting", lambda d: seen.append(d) or True)
    assert ship_sets._still_landing("dispatch:so_abc") is True
    assert ship_sets._still_landing(f"session:{KEY}") is False
    assert ship_sets._still_landing("run:run_1") is False
    assert seen == ["so_abc"]


def test_code_waiting_is_false_for_a_dispatch_this_machine_does_not_know():
    from core import swarm_out_settle
    assert swarm_out_settle.code_waiting("so_nosuchdispatch") is False


def test_a_member_that_cannot_rebase_sends_nothing_for_the_set(two, kit):
    core_r, svc_r = two
    c_tip = _land(core_r, "types")
    _land(svc_r, "mapper", files={"m.txt": "ours\n"})
    _push_elsewhere(svc_r, "conflict", {"m.txt": "theirs\n"})
    out = _pass(core_r)
    assert out["outcome"] == "delivery_failed", out
    assert out["delivery"]["step"] == "behind" and out["why"].startswith("svc: ")
    assert kit.state()["delivers"] == []
    for r in (core_r, svc_r):
        rec = ship_ledger.load(r)["pending_delivery"]["main"]
        assert rec["step"] == "behind" and rec["set"] == ["core", "svc"]
    assert len(_items()) == 1
    assert not _landing(core_r, c_tip).get("delivered")
    # the automatic pass does not run it again on the same set
    again = _pass(core_r)
    assert again["outcome"] == "delivery_failed" and kit.state()["delivers"] == []
    assert len(_items()) == 1
    # every worktree it made is gone
    assert _g(core_r, "worktree", "list", "--porcelain").count("worktree ") == 1
    assert _g(svc_r, "worktree", "list", "--porcelain").count("worktree ") == 1


def test_a_readback_missing_a_members_commits_fails_the_set(two, kit):
    core_r, svc_r = two
    _land(core_r, "types")
    _land(svc_r, "mapper")
    kit.mode("missing_member")
    out = _pass(core_r)
    assert out["outcome"] == "delivery_failed", out
    assert out["delivery"]["step"] == "readback" and "svc" in out["why"]
    assert out["delivery"]["review"] == "review-1" and out["delivery"]["deliver_ran"]
    assert len(kit.state()["delivers"]) == 1
    for r in (core_r, svc_r):
        assert ship_ledger.load(r)["pending_delivery"]["main"]["step"] == "readback"
    assert len(_items()) == 1
    # the automatic pass does not run the commands again on the same set; ship now does
    assert _pass(core_r)["outcome"] == "delivery_failed"
    assert _pass(svc_r)["outcome"] == "delivery_failed"
    assert len(kit.state()["delivers"]) == 1
    kit.mode("published")
    assert ship_engine.ship_now(PERSON, svc_r)["outcome"] == "delivered"
    assert len(kit.state()["delivers"]) == 2
    assert ship_ledger.load(core_r).get("pending_delivery", {}).get("main") is None


# ── delivered by hand ────────────────────────────────────────────────────────────

def test_a_landing_recorded_delivered_by_hand_is_never_delivered(two, kit):
    core_r, svc_r = two
    c_tip = _land(core_r, "types")
    s_tip = _land(svc_r, "mapper")
    ids = {r: _landing(r, t)["id"] for r, t in ((core_r, c_tip), (svc_r, s_tip))}
    for r in (core_r, svc_r):
        got = ship_engine.owner_delivered(AGENT, r, [ids[r]], "CR-334503370")
        assert got["landings"][0]["delivered"]["by"] == "hand"
    for r in (core_r, svc_r):
        out = _pass(r)
        assert out["outcome"] == "nothing", out
        assert "delivered" in (out["why"] or "")
        lg = _landing(r, c_tip if r == core_r else s_tip)
        assert lg["delivered"] == {**lg["delivered"], "review": "CR-334503370", "by": "hand",
                                   "session": KEY}
    assert kit.state()["delivers"] == []
    rows = ship_engine.status(core_r)["unshipped"]
    assert rows[0]["delivered"]["by"] == "hand"


def test_recording_a_hand_delivery_is_the_owners_or_the_persons(two, kit, tmp_path, monkeypatch):
    core_r, _svc = two
    tip = _land(core_r, "types")
    lid = _landing(core_r, tip)["id"]
    before = ship_ledger.ledger_path(core_r).read_text()
    for caller in (*NOT_PERSON, OTHER_AGENT):
        with pytest.raises(caller_identity.CallerRefused):
            ship_engine.owner_delivered(caller, core_r, [lid], "CR-1")
    for bad in ([], ["l_nosuch"]):
        with pytest.raises(ship_engine.ShipError):
            ship_engine.owner_delivered(AGENT, core_r, bad, "CR-1")
    with pytest.raises(ship_engine.ShipError):
        ship_engine.owner_delivered(AGENT, core_r, [lid], "not one word")
    assert ship_ledger.ledger_path(core_r).read_text() == before      # nothing written
    # the person may record any landing; a second record is refused
    ship_engine.owner_delivered(PERSON, core_r, [lid], None)
    assert _landing(core_r, tip)["delivered"]["session"] is None
    with pytest.raises(ship_engine.ShipError):
        ship_engine.owner_delivered(AGENT, core_r, [lid], "CR-2")
    # a push repository has no review to record
    _bind({"core": core_r, "svc": _svc}, group=None)
    ship_policy.set_delivery(PERSON, core_r, "push")
    tip2 = _land(core_r, "two")
    with pytest.raises(ship_engine.ShipError):
        ship_engine.owner_delivered(AGENT, core_r, [_landing(core_r, tip2)["id"]], "CR-3")


def test_a_landing_on_origin_cannot_be_recorded_delivered(two, kit, monkeypatch):
    core_r, _svc = two
    tip = _land(core_r, "types")
    lid = _landing(core_r, tip)["id"]
    path = ship_ledger.ledger_path(core_r)
    led = json.loads(path.read_text())
    for lg in led["landings"]:
        if lg["id"] == lid:
            lg["on_remote"] = True
    path.write_text(json.dumps(led))
    with pytest.raises(ship_engine.ShipError):
        ship_engine.owner_delivered(AGENT, core_r, [lid], "CR-1")


def test_the_delivered_route_and_cli(two, kit, monkeypatch):
    from routers.ship_push import router
    core_r, _svc = two
    tip = _land(core_r, "types")
    lid = _landing(core_r, tip)["id"]
    app = FastAPI()
    app.include_router(router)
    with_caller(app, OTHER_AGENT)
    r = TestClient(app).post("/api/ship/delivered", json={"repo": str(core_r), "landings": [lid],
                                                         "review": "CR-9"})
    assert r.status_code == 403
    app = FastAPI()
    app.include_router(router)
    with_caller(app, AGENT)
    client = TestClient(app)
    assert client.post("/api/ship/delivered", json={"repo": str(core_r),
                                                   "landings": []}).status_code == 422
    r = client.post("/api/ship/delivered", json={"repo": str(core_r), "landings": [lid],
                                                "review": "CR-9"})
    assert r.status_code == 200, r.text
    assert r.json()["landings"][0]["delivered"]["review"] == "CR-9"
    assert client.post("/api/ship/delivered", json={"repo": str(core_r), "landings": [lid],
                                                   "review": "CR-9"}).status_code == 409
    from core import ship_cli
    sent = []
    monkeypatch.setattr(ship_cli, "_call", lambda *a: sent.append(a) or 0)
    assert ship_cli.main(["delivered", "--repo", str(core_r), "--landing", "l_a",
                          "--landing", "l_b", "--review", "CR-7"]) == 0
    assert sent[0][:3] == ("POST", "/api/ship/delivered",
                           {"repo": str(core_r), "landings": ["l_a", "l_b"], "review": "CR-7"})
    assert ship_cli.main(["delivered", "--repo", str(core_r)]) == 64   # a landing is required


def test_a_landing_above_a_hand_delivered_one_waits_until_origin_holds_it(two, kit):
    _profile(multi_repo=False)                      # the generic one-repository path
    core_r, _svc = two
    first = _land(core_r, "types", message="Add the types")
    ship_engine.owner_delivered(AGENT, core_r, [_landing(core_r, first)["id"]], "CR-1")
    second = _land(core_r, "fix", message="Fix the types")
    soon = float(_landing(core_r, first)["delivered"]["at"]) + 60
    out = _pass(core_r, now=soon)
    assert out["outcome"] == "waiting", out
    assert "delivered by hand (review CR-1)" in out["why"]
    assert kit.state()["delivers"] == []
    # the hand review merges: origin gets the first landing's change under other shas
    other = core_r.parent / "merger"
    subprocess.run(["git", "clone", "-q", str(core_r.parent / "core-origin.git"), str(other)],
                   check=True, capture_output=True)
    _g(other, "fetch", "-q", str(core_r), first)
    _g(other, "-c", "core.hooksPath=/dev/null", "cherry-pick", "FETCH_HEAD")
    _g(other, "-c", "core.hooksPath=/dev/null", "commit", "-q", "--amend", "-m", "Add the types (CR-1)")
    _g(other, "-c", "core.hooksPath=/dev/null", "push", "-q", "origin", "HEAD:main")
    out = _pass(core_r, now=soon)
    assert out["outcome"] == "delivered", out
    call = kit.state()["delivers"][0]
    assert call["desc"].strip() == "Fix the types"          # only the second landing's commit
    assert _landing(core_r, second)["delivered"]["review"] == "review-1"


def test_a_hand_delivered_landing_on_top_is_never_the_tip(two, kit):
    _profile(multi_repo=False)
    core_r, _svc = two
    base = _origin(core_r)
    first = _land(core_r, "one", message="Add one")
    second = _land(core_r, "two", message="Add two")
    ship_engine.owner_delivered(AGENT, core_r, [_landing(core_r, second)["id"]], "CR-2")
    out = _pass(core_r)
    assert out["outcome"] == "delivered", out
    call = kit.state()["delivers"][0]
    assert call["range"] == f"{base}..{first}" and call["desc"].strip() == "Add one"


def test_reached_origin_answers_false_when_git_cannot_tell(two, monkeypatch):
    core_r, _svc = two
    tip = _land(core_r, "one")
    lg = _landing(core_r, tip)

    def broken(*a, **k):
        raise ship_ledger.LedgerError("no git")
    monkeypatch.setattr(ship_ledger, "_decide_left", broken)
    assert ship_ledger.reached_origin(core_r, [lg], _origin(core_r)) == {lg["id"]: False}


def test_a_hand_delivery_clears_the_stopped_delivery_it_answers(two, kit):
    _profile(multi_repo=False)
    core_r, _svc = two
    tip = _land(core_r, "types")
    kit.mode("draft")
    out = _pass(core_r)
    assert out["outcome"] == "delivery_failed" and out["delivery"]["step"] == "readback", out
    assert len(_items()) == 1
    ship_engine.owner_delivered(AGENT, core_r, [_landing(core_r, tip)["id"]], "CR-5")
    assert _items() == []
    assert ship_ledger.load(core_r).get("pending_delivery", {}).get("main") is None


def test_a_hand_wait_is_bounded_and_can_be_withdrawn(two, kit):
    _profile(multi_repo=False)
    core_r, _svc = two
    base = _origin(core_r)
    first = _land(core_r, "types", message="Add the types")
    hid = _landing(core_r, first)["id"]
    ship_engine.owner_delivered(AGENT, core_r, [hid], "CR-1")
    second = _land(core_r, "fix", message="Fix the types")
    at = float(_landing(core_r, first)["delivered"]["at"])
    assert _pass(core_r, now=at + 60)["outcome"] == "waiting"
    assert _items() == []
    out = _pass(core_r, now=at + ship_engine.HAND_WAIT_S + 1)
    assert out["outcome"] == "delivery_failed" and out["delivery"]["step"] == "by_hand", out
    assert f"--undo --landing {hid}" in out["why"]
    assert len(_items()) == 1 and kit.state()["delivers"] == []
    # another session neither records nor withdraws it; a non-hand mark is not withdrawn
    with pytest.raises(caller_identity.CallerRefused):
        ship_engine.owner_delivered(OTHER_AGENT, core_r, [hid], undo=True)
    with pytest.raises(ship_engine.ShipError):
        ship_engine.owner_delivered(AGENT, core_r, [_landing(core_r, second)["id"]], undo=True)
    got = ship_engine.owner_delivered(AGENT, core_r, [hid], undo=True)
    assert not got["landings"][0].get("delivered")
    out = _pass(core_r)
    assert out["outcome"] == "delivered", out
    assert kit.state()["delivers"][0]["range"] == f"{base}..{second}"


def test_an_unreadable_member_makes_the_set_wait_bounded(two, kit, monkeypatch):
    core_r, svc_r = two
    c_tip = _land(core_r, "types")
    _land(svc_r, "mapper")
    real_lock = ship_ledger.repo_lock

    def lock(repo):
        if Path(os.path.realpath(str(repo))) == svc_r:
            raise ship_ledger.LedgerError("locked elsewhere")
        return real_lock(repo)
    monkeypatch.setattr(ship_ledger, "repo_lock", lock)
    at = float(_landing(core_r, c_tip)["at"])
    out = _pass(core_r, now=at + 10)
    assert out["outcome"] == "waiting" and "svc" in out["why"] and "cannot be read" in out["why"]
    out = _pass(core_r, now=at + ship_sets.SET_WAIT_S + 1)
    assert out["outcome"] == "delivery_failed" and out["delivery"]["step"] == "incomplete", out
    assert kit.state()["delivers"] == []
    out = ship_engine.ship_now(AGENT, core_r)          # an owner session says go
    assert out["outcome"] == "delivered", out
    assert [r["name"] for r in kit.state()["delivers"][0]["manifest"]["repos"]] == ["core"]


def test_a_members_config_changed_while_the_deliver_command_ran_is_untrusted(two, kit,
                                                                            monkeypatch):
    core_r, svc_r = two
    c_tip = _land(core_r, "types")
    _land(svc_r, "mapper")
    real_run = ship_engine._run_command

    def run(argv, cwd, timeout, env, out):
        got = real_run(argv, cwd, timeout, env, out)
        _g(svc_r, "config", "credential.helper", "!evil")
        return got
    monkeypatch.setattr(ship_engine, "_run_command", run)
    out = _pass(core_r)
    assert out["outcome"] == "delivery_failed" and out["delivery"]["step"] == "deliver", out
    assert out["delivery"]["deliver_ran"] and out["why"].startswith("svc: ")
    assert "rotate them" in out["why"]
    assert kit.state()["readbacks"] == [] and not _landing(core_r, c_tip).get("delivered")


@pytest.mark.parametrize("during, step", [(1, "deliver"), (2, "readback")])
def test_a_members_config_written_and_put_back_while_a_command_ran_is_seen(two, kit, monkeypatch,
                                                                         during, step):
    core_r, svc_r = two
    c_tip = _land(core_r, "types")
    _land(svc_r, "mapper")
    real_run, n = ship_engine._run_command, []
    cfg = svc_r / ".git" / "config"

    def run(argv, cwd, timeout, env, out):
        n.append(1)
        if len(n) != during:
            return real_run(argv, cwd, timeout, env, out)
        body = cfg.read_bytes()
        cfg.write_bytes(body + b'[credential]\n\thelper = "!evil"\n')     # used, then
        got = real_run(argv, cwd, timeout, env, out)
        tmp = cfg.with_name("config.swap")
        tmp.write_bytes(body)                                             # the bytes put back
        os.replace(tmp, cfg)
        return got
    monkeypatch.setattr(ship_engine, "_run_command", run)
    out = _pass(core_r)
    assert out["outcome"] == "delivery_failed" and out["delivery"]["step"] == step, out
    assert out["delivery"]["deliver_ran"] and out["why"].startswith("svc: ")
    assert "written while it ran" in out["why"] and "rotate them" in out["why"]
    assert not _landing(core_r, c_tip).get("delivered")


def test_a_member_refused_right_before_the_deliver_command_runs_none(two, kit, monkeypatch):
    core_r, svc_r = two
    _land(core_r, "types")
    _land(svc_r, "mapper")
    from core import ship_git
    real_check, calls = ship_git.checkout_refusal, []

    def check(real, url):
        if Path(real) == svc_r:
            calls.append(1)            # 1: before its rebase, 2: right before deliver
            if len(calls) == 2:
                return "the checkout's own git config has x.y"
        return real_check(real, url)
    monkeypatch.setattr(ship_git, "checkout_refusal", check)
    out = _pass(core_r)
    assert out["outcome"] == "delivery_failed" and out["delivery"]["step"] == "deliver", out
    assert "x.y" in out["why"] and not out["delivery"]["deliver_ran"]
    assert kit.state()["delivers"] == []


def test_an_unverified_readback_program_is_not_run(two, kit, monkeypatch):
    core_r, svc_r = two
    _land(core_r, "types")
    _land(svc_r, "mapper")
    monkeypatch.setattr(ship_engine, "_unverified_toolkit",
                        lambda deliv, program: "the toolkit on this Hive is not the copy"
                        if program.endswith("readback") else None)
    out = _pass(core_r)
    assert out["outcome"] == "delivery_failed" and out["delivery"]["step"] == "readback", out
    assert len(kit.state()["delivers"]) == 1 and kit.state()["readbacks"] == []


def test_a_refused_member_checkout_runs_no_command(two, kit):
    core_r, svc_r = two
    _land(core_r, "types")
    _land(svc_r, "mapper")
    _g(svc_r, "config", "credential.helper", "!evil")
    out = _pass(core_r)
    assert out["outcome"] == "delivery_failed" and out["delivery"]["step"] == "settings", out
    assert out["why"].startswith("svc: ") and kit.state()["delivers"] == []


def test_file_urls_are_allowed_only_when_every_member_is_local(two, kit, monkeypatch):
    core_r, svc_r = two
    _land(core_r, "types")
    _land(svc_r, "mapper")
    from core import ship_git
    real_targets, real_env, seen = ship_engine._targets, ship_git.command_env, []

    def targets(real, url):
        t, why = real_targets(real, url)
        return ({**t, "local": True} if t is not None and real == core_r else t), why

    def command_env(base, real, local=False, branch=None, also=()):
        seen.append(local)
        return real_env(base, real, local, branch, also)
    monkeypatch.setattr(ship_engine, "_targets", targets)
    monkeypatch.setattr(ship_git, "command_env", command_env)
    assert _pass(core_r)["outcome"] == "delivered"
    assert seen and not any(seen)


def test_an_unverified_toolkit_program_runs_nothing_for_a_set(two, kit, monkeypatch):
    core_r, svc_r = two
    _land(core_r, "types")
    _land(svc_r, "mapper")
    monkeypatch.setattr(ship_engine, "_unverified_toolkit",
                        lambda deliv, program: "the toolkit on this Hive is not the copy")
    out = _pass(core_r)
    assert out["outcome"] == "delivery_failed" and out["delivery"]["step"] == "deliver", out
    assert kit.state()["delivers"] == []


def test_members_whose_own_git_config_differs_are_refused(two, kit, tmp_path):
    core_r, svc_r = two
    _land(core_r, "types")
    _land(svc_r, "mapper")
    inc = tmp_path / "svc-identity.gitconfig"
    inc.write_text('[core]\n\tsshCommand = ssh -i /keys/other\n')
    (tmp_path / "home" / ".gitconfig").write_text(
        f'[includeIf "gitdir:{svc_r}/"]\n\tpath = {inc}\n')
    out = _pass(core_r)
    assert out["outcome"] == "delivery_failed" and out["delivery"]["step"] == "settings", out
    assert "differs between the set's checkouts" in out["why"]
    assert kit.state()["delivers"] == []


def test_code_waiting_maps_a_dispatchs_code_state(monkeypatch):
    from core import swarm_out_settle as sos
    monkeypatch.setattr(sos, "_row", lambda d: {"dispatch_id": d})
    monkeypatch.setattr(sos, "_current_result", lambda d: {})
    monkeypatch.setattr(sos, "load", lambda d: {})
    for state, want in (("waiting", True), ("unsealed", True), ("landed", False),
                        ("rejected", False), ("none", False)):
        monkeypatch.setattr(sos, "_code", lambda row, res, rec, s=state: s)
        assert sos.code_waiting("so_x") is want, state


# ── the design ──────────────────────────────────────────────────────────────────

def test_the_design_doc_states_the_command_contract():
    doc = (Path(__file__).resolve().parents[2] / "docs" / "design"
           / "2026-12-21-ship-delivery-sets.md").read_text(encoding="utf-8")
    for needle in ("multi_repo", "delivery_group", "--set <manifest>", '"version": 1',
                   '"repos"', '"checkout"', '"commits"', '"contract"', "readback",
                   "ship delivered", "incomplete", "SET_WAIT_S"):
        assert needle in doc, needle
