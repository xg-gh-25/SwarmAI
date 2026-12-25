"""Runs grouped by plan, the backend half (design
docs/design/2026-11-30-runs-grouped-by-plan.md §4.1, §4.2; the invariants of §5).

The CLI runs against the real routes (a TestClient behind ``urlopen``), the real plan
store and the real plan check; only what reaches a Hive (``swarm_out._dispatch_spec``)
and the Task Spec build are stand-ins.

Questions answered:
- I1: is a ``dispatch-many`` without a title refused with nothing sent, and does one with a
  title write one plan and call ``/dispatch/batch`` exactly once, every item with that
  plan's ``plan`` and its own ``wp``?
- I2: do ``dispatch-many`` and ``plan dispatch`` go through one counter: the 4th dispatch
  of a package and the 41st of a plan refused?
- I3: does one bad item (in the file, or refused by its spec) refuse the whole plan,
  naming it by its index in the file, with nothing written or sent?
- I4: do a package's ``hive`` and ``needs_private`` reach the dispatch, and is a rewrite
  that changes a sent package's ``needs_private`` refused (its ``hive`` may change)?
- I7 (the data): does each package list every attempt, by id, in the log's order?
- I10: does ``GET /plans?scope=all`` answer this person's plans only (and the lead runs
  with a live child of theirs), reading the log once, skipping old plan files, and from
  its cache the second time?
- does a batch call with no answer say "may have been sent" for every package?
"""
from __future__ import annotations

import io
import json
import os
import time
import urllib.error

import pytest

from core import dispatch_plan, swarm_out, swarm_out_plans as sp

SID = "s-abc123"


class _Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def _app(caller=None):
    """The routes as *caller* calls them (default the person, as the App does); the CLI
    runs as the agent of session SID (routers/swarm_out._session_of)."""
    from fastapi import FastAPI

    from core.caller_identity import PERSON
    from middleware.error_handler import setup_error_handlers
    from routers.swarm_out import router
    from tests.caller_helpers import with_caller
    app = FastAPI()
    setup_error_handlers(app)
    with_caller(app, caller or PERSON)
    app.include_router(router, prefix="/api/swarm-out")
    return app


@pytest.fixture
def daemon(tmp_path, monkeypatch):
    """The daemon's routes with a scratch state, an in-memory dispatch log, a stand-in
    Task Spec (revision ``rev1``; a task containing ``REFUSE`` is refused at admission)
    and a stand-in for the part of a dispatch that reaches a Hive (it records its
    arguments and writes the log row a real dispatch writes). The CLI's ``urlopen`` goes
    to these routes; ``calls`` lists every (method, path, body) it made."""
    from fastapi.testclient import TestClient

    from core import task_spec
    from core.carriers import ssh as ssh_carrier
    from scripts import swarm_out as cli
    state = tmp_path / "state"
    state.mkdir()
    monkeypatch.setattr(swarm_out, "_state_dir", lambda: state)
    monkeypatch.setattr(dispatch_plan, "_INFLIGHT", {})
    monkeypatch.delenv("SWARMAI_MODE", raising=False)
    monkeypatch.setenv("SWARM_APP_SESSION_ID", SID)
    log: list[dict] = []
    monkeypatch.setattr(swarm_out, "_read_log", lambda: list(log))
    monkeypatch.setattr(swarm_out, "snapshot", lambda: {"runs": list(reversed(log))})
    monkeypatch.setattr(swarm_out, "_person_of", lambda sid: "")
    monkeypatch.setattr(dispatch_plan, "is_open", lambda r: False)   # every earlier attempt closed
    monkeypatch.setattr(task_spec, "build", lambda *a, **k: {"revision": "rev1", "task": a[2], "private": []})
    monkeypatch.setattr(task_spec, "admit", lambda s: ["private: it needs the VPN"] if "REFUSE" in s["task"] else [])
    monkeypatch.setattr(task_spec, "segment", lambda *a, **k: "")

    async def reach():
        return False
    monkeypatch.setattr(ssh_carrier, "private_reach", reach)
    sent: list[dict] = []

    async def hive_side(deadline, ws, lead, hive_ref, title, brain, task, acceptance, mode, execution, origin, *,
                        seen_revision, brief, why, returns, needs_private, dispatched_from, base, wp, plan=None,
                        dispatched_by, repos=None, needs=None):
        did = f"so_{len(log) + 1:012x}"
        sent.append({"dispatch_id": did, "hive_ref": hive_ref, "title": title, "needs_private": needs_private,
                     "plan": plan, "wp": wp, "revision": seen_revision, "session": dispatched_from, "task": task,
                     "by": dispatched_by})
        log.append({"dispatch_id": did, "plan": plan, "wp": wp, "title": title, "hive": hive_ref or "h1",
                    "sent_at": "2026-11-30T08:00:00Z", "stage": "running", "dispatched_from": dispatched_from})
        return {"dispatch_id": did, "hive": hive_ref or "h1"}
    monkeypatch.setattr(swarm_out, "_dispatch_spec", hive_side)
    from core.caller_identity import Caller
    client = TestClient(_app(Caller("agent", SID)))
    calls: list[tuple[str, str, dict]] = []

    def urlopen(req, timeout=None):
        path = req.full_url.split("/api/swarm-out", 1)[1]
        body = json.loads(req.data) if req.data else None
        calls.append((req.get_method(), path.split("?")[0], body))
        r = client.request(req.get_method(), "/api/swarm-out" + path, content=req.data,
                           headers={"Content-Type": "application/json"})
        if r.status_code >= 400:
            raise urllib.error.HTTPError(req.full_url, r.status_code, "error", r.headers, io.BytesIO(r.content))
        return _Resp(r.content)
    monkeypatch.setattr(cli.urllib.request, "urlopen", urlopen)
    return {"cli": cli, "log": log, "sent": sent, "calls": calls, "tmp": tmp_path}


def _item(title, **over):
    return {"title": title, "brief": "b", "brain": "Lib", "task": f"do {title}", "acceptance": "tests pass",
            "execution": "native", "why": "small", "returns": "commits", **over}


def _many(d, items, *extra, capsys):
    f = d["tmp"] / f"many-{len(d['calls'])}.json"
    f.write_text(json.dumps(items))
    rc = d["cli"].main(["dispatch-many", "--file", str(f), *extra])
    out = capsys.readouterr().out
    head = out.split("\n\n", 1)[0] if out.lstrip().startswith("{") else out
    return rc, json.loads(head) if head.strip().startswith("{") else head, out


def _paths(d):
    return [(m, p) for m, p, _b in d["calls"]]


# ── I1 ──────────────────────────────────────────────────────────────────────

def test_i1_dispatch_many_needs_a_title_and_sends_one_batch_with_plan_and_wp(daemon, capsys):
    d = daemon
    rc, out, _ = _many(d, [_item("parser"), _item("docs")], capsys=capsys)
    assert rc == 1 and out["ok"] is False and "needs a title" in out["detail"]
    assert d["calls"] == [] and d["sent"] == []                      # nothing at all asked of the daemon
    rc, out, text = _many(d, [_item("parser"), _item("docs", wp="D9")], "--title", "Two fixes", capsys=capsys)
    assert rc == 0, out
    pid = out["plan"]
    assert sp.valid_id(pid) and sp.load(pid)["title"] == "Two fixes"
    assert [p for m, p in _paths(d)].count("/dispatch/batch") == 1
    # this session's plans asked (it has none: no --plan or --new needed), written, then shown
    assert _paths(d).count(("GET", "/plans")) == 2 and _paths(d).count(("POST", "/plans")) == 1
    [batch] = [b for m, p, b in d["calls"] if p == "/dispatch/batch"]
    assert [(i["plan"], i["wp"]) for i in batch["items"]] == [(pid, "W1"), (pid, "D9")]
    assert batch["session"] == SID and all(i["revision"] == "rev1" for i in batch["items"])
    assert [(s["plan"], s["wp"]) for s in d["sent"]] == [(pid, "W1"), (pid, "D9")]
    assert {(s["session"], s["by"]) for s in d["sent"]} == {(SID, "agent")}    # the agent of its own key
    # the results in the file's order, the plan's id and its graph
    assert [(r["index"], r["wp"], r["ok"]) for r in out["results"]] == [(0, "W1", True), (1, "D9", True)]
    assert all(r["dispatch_id"].startswith("so_") for r in out["results"])
    assert f"plan {pid} · Two fixes · 2 packages" in text
    # the file's own {"title", "items"} names the work too
    rc, out, _ = _many(d, {"title": "Third", "items": [_item("more")]}, "--new", capsys=capsys)
    assert rc == 0 and sp.load(out["plan"])["title"] == "Third"


# ── I2 ──────────────────────────────────────────────────────────────────────

def test_i2_both_commands_go_through_one_counter(daemon, capsys, tmp_path):
    d = daemon
    rc, out, _ = _many(d, [_item("parser"), _item("docs")], "--title", "Counted", capsys=capsys)
    pid = out["plan"]
    note = tmp_path / "note.md"
    note.write_text("use the new API")
    for n in (2, 3):                                                   # W1's 2nd and 3rd dispatch
        assert d["cli"].main(["plan", "dispatch", "--plan", pid, "--again", "W1", "--note-file", str(note)]) == 0
        capsys.readouterr()
        assert len([s for s in d["sent"] if s["wp"] == "W1"]) == n
    assert "Correction after the previous attempt" in d["sent"][-1]["task"]
    # the 4th: refused by the daemon's counter, what dispatch-many sent counted with it
    rc = d["cli"].main(["plan", "dispatch", "--plan", pid, "--again", "W1", "--note-file", str(note)])
    got = json.loads(capsys.readouterr().out.split("\n\n", 1)[0])
    assert rc == 1 and got["dispatched"][0]["ok"] is False
    assert "dispatched 3 times already (at most 3)" in got["dispatched"][0]["detail"]
    assert len([s for s in d["sent"] if s["wp"] == "W1"]) == 3
    # a session plan has no total of its own: with 40 of its dispatches logged, W2's next goes out
    d["log"].extend({"dispatch_id": f"so_{900 + i:012x}", "plan": pid, "wp": f"X{i}"} for i in range(40 - 4))
    assert len([r for r in d["log"] if r.get("plan") == pid]) == 40
    rc = d["cli"].main(["plan", "dispatch", "--plan", pid, "--again", "W2", "--note-file", str(note)])
    got = json.loads(capsys.readouterr().out.split("\n\n", 1)[0])
    assert rc == 0 and got["dispatched"][0]["ok"] is True, got


# ── I3 ──────────────────────────────────────────────────────────────────────

def test_i3_one_bad_item_refuses_the_whole_plan_by_its_index(daemon, capsys):
    d = daemon
    bad = _item("docs")
    del bad["acceptance"]
    rc, out, _ = _many(d, [_item("parser"), bad, _item("tests")], "--title", "Three", capsys=capsys)
    assert rc == 1 and out["index"] == 1 and out["wp"] == "W2" and "acceptance is required" in out["detail"]
    assert d["calls"] == [] and d["sent"] == []
    long = _item("big", task="x" * (dispatch_plan.MAX_TASK_CHARS + 1))
    rc, out, _ = _many(d, [_item("parser"), _item("docs"), long], "--title", "Three", capsys=capsys)
    assert rc == 1 and out["index"] == 2 and "longer than 20000" in out["detail"]
    rc, out, _ = _many(d, [_item("parser"), _item("bad base", base={"x": 1})], "--title", "Base", capsys=capsys)
    assert rc == 1 and out["index"] == 1 and "base is a list" in out["detail"]
    rc, out, _ = _many(d, [_item("parser"), {"title": "nothing", "task_file": str(d["tmp"] / "missing.md")}],
                       "--title", "File", capsys=capsys)
    assert rc == 1 and out["index"] == 1 and "missing.md" in out["detail"]
    assert d["calls"] == [] and d["sent"] == []
    # one whose spec is refused at admission: every spec asked, then nothing written or sent
    rc, out, _ = _many(d, [_item("parser"), _item("vpn", task="REFUSE: it needs the VPN")], "--title", "Spec",
                       capsys=capsys)
    assert rc == 1 and out["index"] == 1 and "VPN" in out["detail"] and "nothing was sent" in out["detail"]
    assert set(_paths(d)) == {("GET", "/plans"), ("POST", "/spec")} and d["sent"] == []
    assert not list((swarm_out._state_dir() / "plans").glob("pl_*.json"))


# ── I4 ──────────────────────────────────────────────────────────────────────

def test_i4_hive_and_needs_private_reach_dispatch_and_needs_private_is_frozen(daemon, capsys):
    d = daemon
    rc, out, _ = _many(d, [_item("vpn job", hive="hive-x", needs_private="it reads the build farm"),
                           _item("plain")], "--title", "Where", capsys=capsys)
    assert rc == 0, out
    pid = out["plan"]
    # the batch's items go out at once, so in no fixed order: each is matched by its wp
    assert {s["wp"]: (s["hive_ref"], s["needs_private"]) for s in d["sent"]} == {
        "W1": ("hive-x", "it reads the build farm"), "W2": (None, "")}
    doc = sp.load(pid)
    raw = {"title": "Where", "packages": [dict(c) for c in doc["packages"]]}
    raw["packages"][0]["needs_private"] = "something else"
    with pytest.raises(sp.PlanRefused, match="W1 went out already: its needs_private stay as sent"):
        sp.write(SID, raw, pid, log=lambda: list(d["log"]))
    raw["packages"][0]["needs_private"] = "it reads the build farm"
    raw["packages"][0]["hive"] = "hive-y"                              # another Hive for the next attempt
    assert sp.write(SID, raw, pid, log=lambda: list(d["log"]))["packages"][0]["hive"] == "hive-y"
    # and a plan's needs_private is the plan check's: a dispatch without it is not the package
    with pytest.raises(sp.PlanRefused, match="needs_private are not the plan's"):
        c = sp.load(pid)["packages"][0]
        sp.check_dispatch(pid, "W1", SID, {k: c.get(k) for k in dispatch_plan.SESSION_SENT_KEYS} | {"needs_private": ""},
                          again=True, log=lambda: list(d["log"]))


# ── I7: the attempts of a package ───────────────────────────────────────────

def test_i7_each_package_lists_its_attempts_by_id(daemon, capsys, tmp_path):
    d = daemon
    rc, out, _ = _many(d, [_item("parser"), _item("docs")], "--title", "Tries", capsys=capsys)
    pid = out["plan"]
    note = tmp_path / "note.md"
    note.write_text("again")
    d["log"][0]["stage"] = "closed"
    assert d["cli"].main(["plan", "dispatch", "--plan", pid, "--again", "W1", "--note-file", str(note)]) == 0
    capsys.readouterr()
    # a loose dispatch with the same title is no attempt of it: ids link, never titles
    d["log"].append({"dispatch_id": "so_0000000000ff", "title": "W1 · parser", "sent_at": "2026-11-30T09:00:00Z"})
    v = sp.view(sp.load(pid), d["log"], {"runs": d["log"]}, records=False)
    w1 = next(p for p in v["packages"] if p["wp"] == "W1")
    assert [(a["dispatch_id"], a["stage"], a["hive"]) for a in w1["attempts"]] == [
        (d["log"][0]["dispatch_id"], "closed", "h1"), (d["log"][2]["dispatch_id"], "running", "h1")]
    assert set(w1["attempts"][0]) == {"dispatch_id", "sent_at", "hive", "stage", "ended"}
    assert len(next(p for p in v["packages"] if p["wp"] == "W2")["attempts"]) == 1


# ── I10: every plan of this person ──────────────────────────────────────────

def _doc(pid, session, person, updated=None):
    # written now (a plan nothing went out of is listed for DONE_SHOWN_DAYS after its last write)
    updated = updated or time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    return {"plan": pid, "session": session, "person": person, "title": f"plan {pid}", "created_at": updated,
            "updated_at": updated, "task_at": {},
            "packages": [{"wp": "W1", "title": "one", "brain": "Lib", "task": "t", "acceptance": "a",
                          "execution": "native", "returns": "answer"}]}


def test_i10_scope_all_is_this_persons_plans_read_once_and_cached(daemon, monkeypatch):
    from fastapi.testclient import TestClient
    d = daemon
    plans = swarm_out._state_dir() / "plans"
    plans.mkdir(parents=True, exist_ok=True)
    mine, other_s, theirs, old, old_live = "pl_0000000a", "pl_0000000b", "pl_0000000c", "pl_0000000d", "pl_0000000e"
    for pid, session, person in ((mine, SID, ""), (other_s, "s-other1", ""), (theirs, "s-them01", "u-2"),
                                 (old, SID, ""), (old_live, SID, "")):
        (plans / f"{pid}.json").write_text(json.dumps(_doc(pid, session, person)))
    ten_days = time.time() - 10 * 86400
    for pid in (old, old_live):
        os.utime(plans / f"{pid}.json", (ten_days, ten_days))
    d["log"].append({"dispatch_id": "so_000000000071", "plan": old_live, "wp": "W1", "stage": "running"})
    # a lead run with a live child of this person, and one of another person's
    d["log"].append({"dispatch_id": "so_000000000072", "parent_run": "run_0000000000aa", "wp": "W1",
                     "stage": "running"})
    d["log"].append({"dispatch_id": "so_000000000073", "parent_run": "run_0000000000bb", "wp": "W1",
                     "stage": "running", "dispatched_person": "u-2"})
    monkeypatch.setattr(sp, "run_view", lambda run_id, **k: {"kind": "run", "plan": run_id, "title": run_id,
                                                             "owner": SID, "packages": [{"wp": "W1"}]})
    monkeypatch.setattr(sp, "_session_titles", lambda ids: {SID: "Pollinate 发版阻断项"} if SID in ids else {})
    reads, loaded = [], []
    real_load = sp.load
    monkeypatch.setattr(swarm_out, "_read_log", lambda: reads.append(1) or list(d["log"]))
    monkeypatch.setattr(sp, "load", lambda pid: loaded.append(pid) or real_load(pid))
    monkeypatch.setattr(sp, "_ALL", {"key": None, "snap": None, "value": None})
    snap = {"runs": list(reversed(d["log"]))}
    monkeypatch.setattr(swarm_out, "snapshot", lambda: snap)
    client = TestClient(_app())
    got = client.get("/api/swarm-out/plans", params={"scope": "all"}).json()["plans"]
    assert sorted(v["plan"] for v in got) == sorted([mine, other_s, old_live, "run_0000000000aa"])
    assert old not in loaded and theirs in loaded                      # the old file is not even read
    assert len(reads) == 1                                             # one read of the log for all
    assert next(v for v in got if v["plan"] == mine)["owner_title"] == "Pollinate 发版阻断项"
    assert all("attempts" in p for v in got if v["kind"] == "plan" for p in v["packages"])
    # the same inputs: the cache answers, nothing is read again
    reads.clear(), loaded.clear()
    assert client.get("/api/swarm-out/plans", params={"scope": "all"}).json()["plans"] == got
    assert reads == [] and loaded == []
    # Canvas asks for its session's plans only
    own = client.get("/api/swarm-out/plans", params={"session": SID}).json()["plans"]
    assert {v["plan"] for v in own} <= {mine, old, old_live} and other_s not in {v["plan"] for v in own}
    assert client.get("/api/swarm-out/plans", params={"scope": "mine"}).status_code == 400
    assert client.get("/api/swarm-out/plans", params={"scope": "all", "session": SID}).status_code == 400


# ── a batch with no answer ──────────────────────────────────────────────────

def test_a_batch_that_times_out_says_maybe_sent_for_every_item():
    items = [{"wp": w, "title": w, "task": "t", "acceptance": "a", "execution": "native", "returns": "answer"}
             for w in ("W1", "W2")]
    asked = []

    def http(method, path, body=None, timeout=120):
        asked.append(path)
        if path == "/spec":
            return {"spec": {"revision": "r"}, "refusals": []}
        return {"ok": False, "status": None, "detail": "no answer", "maybe_sent": True}
    got = dispatch_plan.send_batch(http, items, brain_of=lambda c: "Lib", session=SID, link={"plan": "pl_00000001"})
    assert asked.count("/dispatch/batch") == 1
    assert [(r["wp"], r["ok"], r.get("maybe_sent")) for r in got] == [("W1", False, True), ("W2", False, True)]


# ── the review's fixes ──────────────────────────────────────────────────────

def test_the_specs_of_one_send_share_one_budget(monkeypatch):
    """The specs run before the batch within one SPECS_BUDGET_S, each call waiting only
    for what is left of it, so the whole command stays under the agent's Bash timeout; a
    package whose turn comes after it is refused as not sent."""
    monkeypatch.setattr(dispatch_plan, "SPECS_BUDGET_S", 0.3)
    items = [{"wp": f"W{i}", "title": "t", "task": "t", "acceptance": "a", "execution": "native",
              "returns": "answer"} for i in range(12)]
    waits = []

    def http(method, path, body=None, timeout=120):
        waits.append(timeout)
        time.sleep(0.2)
        return {"spec": {"revision": "r"}, "refusals": []}
    got = dispatch_plan.spec_all(http, items, brain_of=lambda c: "Lib")
    assert all(0 < w <= 0.3 for w in waits) and len(waits) == 8    # two rounds of four answered
    late = [g["failure"] for g in got if "failure" in g]
    assert len(late) == 4 and all("did not get its turn" in f["detail"] and "nothing was sent" in f["detail"]
                                  for f in late)


def test_the_scope_all_cache_follows_a_lead_runs_plan(daemon, monkeypatch, tmp_path):
    d = daemon
    kids = tmp_path / "children.json"
    kids.write_text("{}")
    d["log"].append({"dispatch_id": "so_000000000072", "parent_run": "run_0000000000aa", "wp": "W1",
                     "stage": "running"})
    snap = {"runs": list(d["log"])}
    monkeypatch.setattr(swarm_out, "snapshot", lambda: snap)
    monkeypatch.setattr(sp, "_children_path", lambda run_id: kids)
    calls = []
    monkeypatch.setattr(sp, "run_view", lambda run_id, **k: calls.append(run_id) or {
        "kind": "run", "plan": run_id, "title": kids.read_text(), "owner": SID, "packages": [{"wp": "W1"}]})
    monkeypatch.setattr(sp, "_ALL", {"key": None, "snap": None, "value": None})
    first = sp.all_views("")
    assert sp.all_views("") is first and calls == ["run_0000000000aa"]
    kids.write_text('{"children": []}')                               # the lead run rewrote its plan
    os.utime(kids, (time.time() + 5, time.time() + 5))
    assert sp.all_views("")[0]["title"] == '{"children": []}' and len(calls) == 2


# ── after: a package that waits is written, not sent ────────────────────────

def test_dispatch_many_sends_only_the_ready_packages_and_accept_names_the_next(daemon, capsys):
    """an item whose `after` names a package not done stays in the plan unsent (its result says what it waits
    for); once that upstream is accepted, the accept names it ready; a later wave whose upstream is done goes
    out at once"""
    d = daemon
    rc, out, _ = _many(d, [_item("design", wp="W1"), _item("build", wp="W2", after=["W1"]),
                           _item("docs", wp="W3")], "--title", "Ordered", capsys=capsys)
    assert rc == 0, out
    pid = out["plan"]
    [batch] = [b for m, p, b in d["calls"] if p == "/dispatch/batch"]
    assert [i["wp"] for i in batch["items"]] == ["W1", "W3"]              # W2 waits for W1
    assert [s["wp"] for s in d["sent"]] == ["W1", "W3"]
    w2 = out["results"][1]
    assert (w2["wp"], w2["ok"], w2["sent"], w2["waits_for"]) == ("W2", True, False, ["W1"])
    assert f"plan dispatch --plan {pid} W2" in w2["next"]
    assert [c["wp"] for c in sp.load(pid)["packages"]] == ["W1", "W2", "W3"]   # the plan holds all three
    # W1 accepted: the accept's hint names W2
    w1 = out["results"][0]["dispatch_id"]
    next(r for r in d["log"] if r["dispatch_id"] == w1)["stage"] = "accepted"
    d["cli"]._say_ready(w1)
    err = capsys.readouterr().err
    assert f"plan {pid}: W2 ready now: `plan dispatch --plan {pid} W2`" in err
    # the next wave of the plan, waiting on the done W1: sent at once
    rc, out, _ = _many(d, [_item("follow-up", after=["W1"])], "--plan", pid, capsys=capsys)
    assert rc == 0 and out["results"][0]["ok"] is True and out["results"][0].get("sent") is not False
    assert d["sent"][-1]["wp"] == out["results"][0]["wp"]


def test_dispatch_many_with_every_item_waiting_sends_no_batch(daemon, capsys):
    """nothing ready: the plan is written and no batch is called"""
    d = daemon
    rc, out, _ = _many(d, [_item("a", wp="W1")], "--title", "Wave", capsys=capsys)
    pid = out["plan"]
    before = [p for m, p in _paths(d)].count("/dispatch/batch")
    rc, out, _ = _many(d, [_item("b", after=["W1"])], "--plan", pid, capsys=capsys)   # W1 still running
    assert rc == 0 and out["results"][0]["sent"] is False
    assert [p for m, p in _paths(d)].count("/dispatch/batch") == before
