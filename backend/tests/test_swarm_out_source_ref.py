"""One open dispatch per outside object (``source_ref``).

Questions:
1. which values are kept (trimmed, at most 200 characters, no control character or line
   break), and is a bad one refused before anything is asked of a Hive?
2. is a second dispatch of the same ``source_ref`` refused while the first is open, naming
   the first (its id, title, the session that answers for it, its machine by its alias);
   does it go out once the first is discarded; do two different values both go out; is a
   dispatch with none never checked?
3. can two dispatches of one value racing (two tasks of one batch, two threads at once
   against the same log) both pass? Exactly one is recorded.
4. does ``dispatch-many`` of three items, one whose value is open elsewhere, send two and
   list the third with ``duplicate_of``; is a single ``dispatch``'s refusal a 409 the CLI
   prints with ``duplicate_of`` and exit 1?
5. is ``plan dispatch --again W`` refused while W's run is open, and sent with the same
   value once it closed?
6. does ``dispatch --todo <id>`` without ``--source-ref`` record ``todo:<id>``?

Methodology: questions 1-3 run the real dispatch (``dispatch_spec`` on the Elastic Workers
fixture: the real dispatch log, settle records and claim); 4-6 run the CLI against the real
routes, plan store and claim, with the part that reaches a Hive a stand-in that writes the
row a real dispatch writes.
"""
from __future__ import annotations

import asyncio
import io
import json
import threading
import time
import urllib.error

import pytest

from core import dispatch_plan, source_ref, swarm_out as so, swarm_out_settle
from tests.test_elastic_dispatch_e2e import world  # noqa: F401 — the elastic fixture
from tests.test_task_spec import ws  # noqa: F401 — the Brain fixture

SID = "s-abc123"


def _rows(w) -> list[dict]:
    p = w.state / "dispatches.jsonl"
    return [json.loads(x) for x in p.read_text().splitlines()] if p.exists() else []


def _spec(w, title, **kw):
    from core.project_agent import revision
    rev = revision(w.ws / "Projects" / "Lib")
    return {"hive_ref": None, "title": title, "brain": "Lib", "task": f"fix the signer ({title})",
            "acceptance": "tests pass", "execution": "native", "returns": "commits",
            "seen_revision": rev, "dispatched_by": "person", **kw}


def _go(w, title, **kw):
    return asyncio.run(so.dispatch_spec(**_spec(w, title, **kw)))


@pytest.fixture(autouse=True)
def _no_claims(monkeypatch):
    monkeypatch.setattr(so, "_SOURCE_CLAIMS", {})
    monkeypatch.setattr(so, "_ROWS_COMING", set())


# ── 1. the value ─────────────────────────────────────────────────────────────

def test_the_value_is_trimmed_bounded_and_has_no_control_character():
    assert source_ref.clean("  github:owner/repo#123 \n") == "github:owner/repo#123"
    assert source_ref.clean(None) is None and source_ref.clean("   ") is None
    assert source_ref.clean("x" * 200) == "x" * 200
    for bad in ("x" * 201, "taskei#1\x00", "a\tb", "a\u2028b", "a\u200bb", 12):
        with pytest.raises(source_ref.SourceRefError):
            source_ref.clean(bad)


def test_a_bad_value_is_refused_before_a_hive_is_asked(world):
    with pytest.raises(so.SwarmOutError, match="at most 200 characters; nothing was sent"):
        _go(world, "long", source_ref="x" * 201)
    with pytest.raises(so.SwarmOutError, match="control characters"):
        _go(world, "ctl", source_ref="taskei#1\x07")
    assert world.data.invokes == [] and _rows(world) == []


# ── 2. one open dispatch per value ───────────────────────────────────────────

def test_a_second_dispatch_of_an_open_value_is_refused_naming_the_first(world, monkeypatch):
    import sqlite3
    with sqlite3.connect(world.db) as c:
        cols = {r[1] for r in c.execute("PRAGMA table_info(hive_instances)")}
        if "alias" not in cols:
            c.execute("ALTER TABLE hive_instances ADD COLUMN alias TEXT")
        c.execute("UPDATE hive_instances SET alias = 'Burst' WHERE id = 'ac1'")
    first = _go(world, "fix #123", source_ref=" github:owner/repo#123 ", dispatched_from=None)
    assert first["source_ref"] == "github:owner/repo#123"
    assert _rows(world)[0]["source_ref"] == "github:owner/repo#123"
    from core import swarm_run
    monkeypatch.setattr(swarm_run, "owner_of", lambda r: "sess-owner-1")
    invokes = len(world.data.invokes)
    with pytest.raises(so.SwarmOutDuplicate) as e:
        _go(world, "again", source_ref="github:owner/repo#123")
    msg = str(e.value)
    assert e.value.dispatch_id == first["dispatch_id"]
    for part in (first["dispatch_id"], '"fix #123"', "session sess-owner-1", "on Burst",
                 "follow it, or discard it first", "Nothing was sent"):
        assert part in msg, (part, msg)
    assert len(world.data.invokes) == invokes and len(_rows(world)) == 1      # nothing sent
    # what /spec shows before a dispatch
    shown = asyncio.run(so.source_ref_open("github:owner/repo#123"))
    assert shown["dispatch_id"] == first["dispatch_id"]
    # closed: the same work may go out again
    swarm_out_settle.discard(first["dispatch_id"])
    second = _go(world, "again", source_ref="github:owner/repo#123")
    assert second["dispatch_id"] != first["dispatch_id"]
    assert asyncio.run(so.source_ref_open("github:owner/repo#123"))["dispatch_id"] == second["dispatch_id"]


def test_an_accepted_run_frees_its_value(world, monkeypatch):
    first = _go(world, "one", source_ref="taskei#abc")
    real = swarm_out_settle.closed_state
    monkeypatch.setattr(swarm_out_settle, "closed_state",
                        lambda rec, did=None: "accepted" if did == first["dispatch_id"] else real(rec, did))
    assert _go(world, "two", source_ref="taskei#abc")["dispatch_id"] != first["dispatch_id"]


def test_different_values_and_no_value_all_go_out(world, monkeypatch):
    _go(world, "a", source_ref="taskei#a")
    _go(world, "b", source_ref="taskei#b")
    looked: list = []
    monkeypatch.setattr(so, "_claim_source_ref", lambda *a: looked.append(a))
    _go(world, "c")
    _go(world, "c again")
    assert looked == []                                    # no value: no check at all
    rows = _rows(world)
    assert [r["title"] for r in rows] == ["a", "b", "c", "c again"]
    assert "source_ref" not in rows[2] and "source_ref" not in rows[3]
    assert so._SOURCE_CLAIMS == {}                          # every claim ended with its row


def test_a_dispatch_that_fails_before_its_row_frees_its_value(world):
    with pytest.raises(so.SwarmOutError, match="changed since spec"):
        _go(world, "stale", source_ref="taskei#x", seen_revision="0" * 16)
    assert so._SOURCE_CLAIMS == {}
    assert _go(world, "fresh", source_ref="taskei#x")["source_ref"] == "taskei#x"


# ── 3. racing ────────────────────────────────────────────────────────────────

def test_two_tasks_of_one_batch_with_one_value_send_one(world):
    got = asyncio.run(so.dispatch_batch([_spec(world, "one", source_ref="taskei#race"),
                                         _spec(world, "two", source_ref="taskei#race")]))
    sent = [g for g in got if isinstance(g, dict)]
    dup = [g for g in got if isinstance(g, so.SwarmOutDuplicate)]
    assert len(sent) == 1 and len(dup) == 1, got
    assert dup[0].dispatch_id == sent[0]["dispatch_id"] and "Nothing was sent" in str(dup[0])
    assert [r["source_ref"] for r in _rows(world)] == ["taskei#race"]


def test_two_threads_claiming_one_value_at_once_pass_one(world, monkeypatch):
    # the log read is slow, so both threads are inside the check at the same time
    real = so._read_log

    def slow():
        time.sleep(0.2)
        return real()
    monkeypatch.setattr(so, "_read_log", slow)
    start = threading.Barrier(2)
    got: list = []

    def claim(did):
        start.wait()
        got.append((did, so._claim_source_ref("taskei#t", did, did, None)))
    threads = [threading.Thread(target=claim, args=(d,)) for d in ("so_000000000001", "so_000000000002")]
    for t in threads:
        t.start()
    for t in threads:
        t.join(5)
    passed = [d for d, held in got if held is None]
    refused = [held for _d, held in got if held is not None]
    assert len(passed) == 1 and len(refused) == 1
    assert refused[0]["dispatch_id"] == passed[0] and refused[0]["in_flight"] is True


def test_a_claim_is_held_until_the_row_is_in_the_log(world, monkeypatch):
    """The dispatch's own end (a cancel) can come before its row's write: the claim stays
    until that write, never a moment without either."""
    assert so._claim_source_ref("taskei#w", "so_00000000000a", "t", None) is None
    so._ROWS_COMING.add("so_00000000000a")
    so._release_source_ref("taskei#w", "so_00000000000a")       # the request went away first
    assert so._claim_source_ref("taskei#w", "so_00000000000b", "t", None)["in_flight"] is True
    so._append(json.dumps({"dispatch_id": "so_00000000000a", "title": "t", "hive": "elastic",
                           "source_ref": "taskei#w"}) + "\n")
    assert so._SOURCE_CLAIMS == {} and so._ROWS_COMING == set()
    held = so._claim_source_ref("taskei#w", "so_00000000000b", "t", None)
    assert held["dispatch_id"] == "so_00000000000a" and "in_flight" not in held   # now the log's row


# ── 4-6: the CLI against the routes ──────────────────────────────────────────

class _Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


@pytest.fixture
def daemon(tmp_path, monkeypatch):
    """The routes with a scratch state, an in-memory dispatch log, a stand-in Task Spec and
    a stand-in for what reaches a Hive (it writes the row a real dispatch writes, with its
    ``source_ref``). The CLI's ``urlopen`` goes to these routes."""
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from core import task_spec
    from core.caller_identity import Caller
    from core.carriers import ssh as ssh_carrier
    from middleware.error_handler import setup_error_handlers
    from routers.swarm_out import router
    from scripts import swarm_out as cli
    from tests.caller_helpers import with_caller
    state = tmp_path / "state"
    state.mkdir()
    monkeypatch.setattr(so, "_state_dir", lambda: state)
    monkeypatch.setattr(dispatch_plan, "_INFLIGHT", {})
    monkeypatch.delenv("SWARMAI_MODE", raising=False)
    monkeypatch.setenv("SWARM_APP_SESSION_ID", SID)
    log: list[dict] = []
    monkeypatch.setattr(so, "_read_log", lambda: list(log))
    monkeypatch.setattr(so, "snapshot", lambda: {"runs": list(reversed(log))})
    monkeypatch.setattr(so, "_person_of", lambda sid: "")
    monkeypatch.setattr(task_spec, "build", lambda *a, **k: {"revision": "rev1", "task": a[2], "private": []})
    monkeypatch.setattr(task_spec, "admit", lambda s: [])
    monkeypatch.setattr(task_spec, "segment", lambda *a, **k: "")

    async def reach():
        return False
    monkeypatch.setattr(ssh_carrier, "private_reach", reach)
    closed: set[str] = set()
    monkeypatch.setattr(swarm_out_settle, "load",
                        lambda did: {"abandoned_at": "2026-12-01T00:00:00Z"} if did in closed else {})

    async def hive_side(deadline, ws, lead, hive_ref, title, brain, task, acceptance, mode, execution, origin, *,
                        seen_revision, brief, why, returns, needs_private, dispatched_from, base, wp, plan=None,
                        dispatched_by, repos=None, dispatch_id=None, source_ref=None, needs=None, page_for=""):
        did = dispatch_id or f"so_{len(log) + 1:012x}"
        log.append({"dispatch_id": did, "plan": plan, "wp": wp, "title": title, "hive": hive_ref or "h1",
                    "sent_at": "2026-12-01T08:00:00Z", "dispatched_from": dispatched_from,
                    **({"source_ref": source_ref} if source_ref else {})})
        return {"dispatch_id": did, "hive": hive_ref or "h1", **({"source_ref": source_ref} if source_ref else {})}
    monkeypatch.setattr(so, "_dispatch_spec", hive_side)
    app = FastAPI()
    setup_error_handlers(app)
    with_caller(app, Caller("agent", SID))
    app.include_router(router, prefix="/api/swarm-out")
    client = TestClient(app)
    calls: list[tuple[str, str, dict]] = []

    def urlopen(req, timeout=None):
        if "/api/todos/" in req.full_url:
            calls.append((req.get_method(), req.full_url.split("/api", 1)[1], json.loads(req.data)))
            return _Resp(json.dumps({"attached": True, "result": "attached"}).encode())
        path = req.full_url.split("/api/swarm-out", 1)[1]
        calls.append((req.get_method(), path.split("?")[0], json.loads(req.data) if req.data else None))
        r = client.request(req.get_method(), "/api/swarm-out" + path, content=req.data,
                           headers={"Content-Type": "application/json"})
        if r.status_code >= 400:
            raise urllib.error.HTTPError(req.full_url, r.status_code, "error", r.headers, io.BytesIO(r.content))
        return _Resp(r.content)
    monkeypatch.setattr(cli.urllib.request, "urlopen", urlopen)
    return {"cli": cli, "log": log, "calls": calls, "tmp": tmp_path, "closed": closed}


def _item(title, **over):
    return {"title": title, "brief": "b", "brain": "Lib", "task": f"do {title}", "acceptance": "tests pass",
            "execution": "native", "why": "small", "returns": "commits", **over}


def _out(capsys):
    out = capsys.readouterr().out
    head = out.split("\n\n", 1)[0]
    return json.loads(head)


def _dispatch_args(*extra):
    return ["dispatch", "--title", "Fix it", "--brain", "Lib", "--task", "do it", "--acceptance", "tests pass",
            "--execution", "native", "--returns", "commits", "--revision", "rev1", *extra]


def test_dispatch_many_sends_two_and_lists_the_open_one_with_duplicate_of(daemon, capsys):
    d = daemon
    assert d["cli"].main(_dispatch_args("--source-ref", "taskei#open")) == 0
    open_id = _out(capsys)["dispatch_id"]
    f = d["tmp"] / "many.json"
    f.write_text(json.dumps([_item("one", source_ref="taskei#1"), _item("two"),
                             _item("three", source_ref="taskei#open")]))
    rc = d["cli"].main(["dispatch-many", "--title", "Three", "--file", str(f), "--new"])
    out = _out(capsys)
    assert rc == 1
    one, two, three = out["results"]
    assert one["ok"] is True and two["ok"] is True
    assert three["ok"] is False and three["duplicate_of"] == open_id
    assert open_id in three["detail"] and "Nothing was sent" in three["detail"]
    assert d["log"][0]["source_ref"] == "taskei#open"            # the batch's items in any order
    assert sorted(str(r.get("source_ref")) for r in d["log"][1:]) == ["None", "taskei#1"]
    # the plan keeps each package's value
    from core import swarm_out_plans
    doc = swarm_out_plans.load(out["plan"])
    assert [c.get("source_ref") for c in doc["packages"]] == ["taskei#1", None, "taskei#open"]


def test_a_single_dispatch_refused_prints_duplicate_of_and_exits_1(daemon, capsys):
    d = daemon
    assert d["cli"].main(_dispatch_args("--source-ref", "github:o/r#9")) == 0
    first = _out(capsys)["dispatch_id"]
    assert d["cli"].main(_dispatch_args("--source-ref", "github:o/r#9")) == 1
    out = _out(capsys)
    assert out["ok"] is False and out["status"] == 409 and out["duplicate_of"] == first
    assert first in out["detail"] and len(d["log"]) == 1
    # spec says so before a dispatch
    assert d["cli"].main(["spec", "--brain", "Lib", "--task", "do it", "--acceptance", "a", "--execution", "native",
                          "--returns", "commits", "--source-ref", "github:o/r#9"]) == 0
    spec = json.loads(capsys.readouterr().out)
    assert spec["source_ref"] == "github:o/r#9" and spec["open_dispatch"]["dispatch_id"] == first
    # closed: it goes out
    d["closed"].add(first)
    assert d["cli"].main(_dispatch_args("--source-ref", "github:o/r#9")) == 0
    assert len(d["log"]) == 2


def test_the_cli_refuses_a_bad_value_before_calling_the_daemon(daemon, capsys):
    d = daemon
    with pytest.raises(SystemExit):
        d["cli"].main(_dispatch_args("--source-ref", "x" * 201))
    with pytest.raises(SystemExit):
        d["cli"].main(_dispatch_args("--source-ref", "a\nb"))
    assert d["calls"] == []


def test_plan_dispatch_again_is_refused_while_open_and_sent_with_the_same_value_once_closed(daemon, capsys, monkeypatch):
    d = daemon
    f = d["tmp"] / "one.json"
    f.write_text(json.dumps([_item("one", source_ref="taskei#again")]))
    assert d["cli"].main(["dispatch-many", "--title", "One", "--file", str(f), "--new"]) == 0
    out = _out(capsys)
    pid, first = out["plan"], out["results"][0]["dispatch_id"]
    # the plan's own open check passes (isolating the source_ref rule)
    monkeypatch.setattr(dispatch_plan, "is_open", lambda r: False)
    note = d["tmp"] / "note.txt"
    note.write_text("do it better")
    rc = d["cli"].main(["plan", "dispatch", "--plan", pid, "--again", "W1", "--note-file", str(note)])
    out = _out(capsys)
    assert rc == 1 and out["dispatched"][0]["duplicate_of"] == first and len(d["log"]) == 1
    d["closed"].add(first)
    rc = d["cli"].main(["plan", "dispatch", "--plan", pid, "--again", "W1", "--note-file", str(note)])
    out = _out(capsys)
    assert rc == 0, out
    assert [r.get("source_ref") for r in d["log"]] == ["taskei#again", "taskei#again"]
    batch = [b for m, p, b in d["calls"] if p == "/dispatch/batch"][-1]
    assert batch["items"][0]["source_ref"] == "taskei#again" and batch["items"][0]["again"] is True


def test_a_plan_package_dispatched_without_its_value_is_refused(daemon):
    from core import swarm_out_plans
    doc = swarm_out_plans.write(SID, {"title": "P", "packages": [{"wp": "W1", **_item("one", source_ref="taskei#p")}]},
                                log=lambda: list(daemon["log"]))
    with pytest.raises(swarm_out_plans.PlanRefused, match="source_ref are not the plan's"):
        swarm_out_plans.check_dispatch(doc["plan"], "W1", SID, {k: doc["packages"][0].get(k)
                                                               for k in dispatch_plan.SESSION_SENT_KEYS}
                                       | {"source_ref": None}, log=lambda: list(daemon["log"]))


def test_a_plan_package_value_is_checked_and_trimmed():
    [c] = dispatch_plan.validate({"packages": [{"wp": "W1", **_item("one", source_ref="  todo:x  ")}]}, session=True)
    assert c["source_ref"] == "todo:x"
    with pytest.raises(dispatch_plan.PlanError, match="W1: source_ref is at most 200"):
        dispatch_plan.validate({"packages": [{"wp": "W1", **_item("one", source_ref="y" * 201)}]}, session=True)


def test_dispatch_with_a_todo_and_no_source_ref_records_todo_id(daemon, capsys):
    d = daemon
    assert d["cli"].main(_dispatch_args("--todo", "td_42")) == 0
    out = _out(capsys)
    assert out["source_ref"] == "todo:td_42" and d["log"][0]["source_ref"] == "todo:td_42"
    # the same ToDo is not sent twice while its run is open
    assert d["cli"].main(_dispatch_args("--todo", "td_42")) == 1
    assert _out(capsys)["duplicate_of"] == out["dispatch_id"]
    # an explicit value wins over the ToDo's
    assert d["cli"].main(_dispatch_args("--todo", "td_43", "--source-ref", "taskei#z")) == 0
    assert d["log"][-1]["source_ref"] == "taskei#z"


def test_a_todo_plan_takes_its_next_wave_and_refuses_the_todo_elsewhere(daemon, capsys):
    d = daemon
    assert d["cli"].main(_dispatch_args("--todo", "td_7", "--new")) == 0
    first = _out(capsys)
    pid = first["plan"]
    assert d["log"][0]["source_ref"] == "todo:td_7"
    # the next wave of the same ToDo joins its plan while the first is open
    assert d["cli"].main(_dispatch_args("--todo", "td_7", "--plan", pid)) == 0
    capsys.readouterr()
    assert [r["source_ref"] for r in d["log"]] == ["todo:td_7", "todo:td_7"]
    # another plan, or a loose dispatch, of the same ToDo is refused
    assert d["cli"].main(_dispatch_args("--todo", "td_7", "--new")) == 1
    out = _out(capsys)
    assert out["dispatched"][0].get("duplicate_of") == d["log"][-1]["dispatch_id"], out
    assert len(d["log"]) == 2


def test_dispatch_many_with_a_todo_gives_each_new_package_its_value(daemon, capsys):
    d = daemon
    f = d["tmp"] / "todo-many.json"
    f.write_text(json.dumps([_item("one"), _item("two"), _item("three", source_ref="taskei#own")]))
    assert d["cli"].main(["dispatch-many", "--title", "T", "--file", str(f), "--new", "--todo", "td_9"]) == 0
    assert sorted(r["source_ref"] for r in d["log"]) == ["taskei#own", "todo:td_9", "todo:td_9"]


def test_two_packages_of_one_plan_with_one_value_both_go_out_at_once(world):
    from core import swarm_out_plans
    doc = swarm_out_plans.write(SID, {"title": "P", "packages": [
        {"wp": "W1", "title": "a", "brain": "Lib", "task": "fix the signer (a)", "acceptance": "tests pass",
         "execution": "native", "returns": "commits", "source_ref": "github:o/r#5"},
        {"wp": "W2", "title": "b", "brain": "Lib", "task": "fix the signer (b)", "acceptance": "tests pass",
         "execution": "native", "returns": "commits", "source_ref": "github:o/r#5"}]}, log=so._read_log)
    got = asyncio.run(so.dispatch_batch([
        _spec(world, "a", plan=doc["plan"], wp="W1", source_ref="github:o/r#5", dispatched_from=SID),
        _spec(world, "b", plan=doc["plan"], wp="W2", source_ref="github:o/r#5", dispatched_from=SID)]))
    assert all(isinstance(g, dict) for g in got), got
    # outside the plan it is held
    with pytest.raises(so.SwarmOutDuplicate):
        _go(world, "c", source_ref="github:o/r#5")


def test_two_spellings_of_one_object_are_two_values(world):
    """Compared exactly, never parsed (core/source_ref): the skill names each kind one way."""
    _go(world, "a", source_ref="github:owner/repo#1")
    _go(world, "b", source_ref="github:Owner/Repo#1")
    _go(world, "c", source_ref="https://github.com/owner/repo/issues/1")
    assert len(_rows(world)) == 3


def test_the_refusal_says_still_open_not_running(world):
    first = _go(world, "one", source_ref="taskei#s")
    with pytest.raises(so.SwarmOutDuplicate, match=f"still open as {first['dispatch_id']}"):
        _go(world, "two", source_ref="taskei#s")


def test_a_claim_seen_in_flight_names_the_open_run_when_there_is_one(world):
    first = _go(world, "one", source_ref="taskei#n")
    going = {"dispatch_id": "so_00000000dead", "title": "x", "dispatched_from": None, "plan": None, "wp": None}
    so._SOURCE_CLAIMS["taskei#n"] = [dict(going)]
    held = so._claim_source_ref("taskei#n", "so_00000000beef", "y", None)
    assert held["dispatch_id"] == first["dispatch_id"]
    assert so._SOURCE_CLAIMS["taskei#n"] == [going]                              # not taken over
    # with no open row, the claim going out is what holds it
    swarm_out_settle.discard(first["dispatch_id"])
    held = so._claim_source_ref("taskei#n", "so_00000000beef", "y", None)
    assert held["dispatch_id"] == "so_00000000dead" and held["in_flight"] is True
    assert so._SOURCE_CLAIMS["taskei#n"] == [going]


def test_an_open_row_found_after_the_claim_gives_the_claim_back(world):
    first = _go(world, "one", source_ref="taskei#g")
    held = so._claim_source_ref("taskei#g", "so_00000000beef", "y", None)
    assert held["dispatch_id"] == first["dispatch_id"] and so._SOURCE_CLAIMS == {}


def test_a_row_is_written_while_the_log_is_being_read(world, monkeypatch):
    """The log is read outside the dispatch log's lock: a row written meanwhile does not wait."""
    real = so._read_log
    entered, release = threading.Event(), threading.Event()

    def slow():
        entered.set()
        release.wait(5)
        return real()
    monkeypatch.setattr(so, "_read_log", slow)
    t = threading.Thread(target=so._claim_source_ref, args=("taskei#r", "so_00000000c1a1", "t", None))
    t.start()
    assert entered.wait(5)
    started = time.monotonic()
    so._append(json.dumps({"dispatch_id": "so_00000000aaaa", "title": "other", "hive": "elastic"}) + "\n")
    assert time.monotonic() - started < 1.0
    release.set()
    t.join(5)


def test_one_package_ending_leaves_the_other_packages_claim(world):
    assert so._claim_source_ref("taskei#p2", "so_0000000000a1", "a", SID, "pl_00000001", "W1") is None
    assert so._claim_source_ref("taskei#p2", "so_0000000000a2", "b", SID, "pl_00000001", "W2") is None
    so._release_source_ref("taskei#p2", "so_0000000000a1")              # W1 ended, W2 still going out
    held = so._claim_source_ref("taskei#p2", "so_0000000000b1", "c", "other", None, None)
    assert held["dispatch_id"] == "so_0000000000a2" and held["in_flight"] is True
    so._release_source_ref("taskei#p2", "so_0000000000a2")
    assert so._SOURCE_CLAIMS == {}


def test_a_refusal_by_a_plan_package_names_the_plan_to_join(daemon, capsys):
    d = daemon
    assert d["cli"].main(_dispatch_args("--todo", "td_8", "--new")) == 0
    pid = _out(capsys)["plan"]
    assert d["cli"].main(_dispatch_args("--todo", "td_8", "--new")) == 1         # another plan
    detail = _out(capsys)["dispatched"][0]["detail"]
    assert f"W1 of plan {pid}" in detail and f"--plan {pid}" in detail


def test_spec_names_the_plan_whose_package_holds_the_value(daemon, capsys):
    d = daemon
    assert d["cli"].main(_dispatch_args("--source-ref", "taskei#sp", "--new")) == 0
    pid = _out(capsys)["plan"]
    assert d["cli"].main(["spec", "--brain", "Lib", "--task", "do it", "--acceptance", "a", "--execution", "native",
                          "--returns", "commits", "--source-ref", "taskei#sp"]) == 0
    shown = json.loads(capsys.readouterr().out)["open_dispatch"]
    assert shown["dispatch_id"] == d["log"][0]["dispatch_id"] and f"--plan {pid}" in shown["detail"]


def test_plan_dispatch_with_a_todo_sends_the_package_as_written(daemon, capsys):
    """A package's value is part of its work: plan dispatch --todo adds none (the skill says so)."""
    from core import swarm_out_plans
    d = daemon
    doc = swarm_out_plans.write(SID, {"title": "P", "packages": [{"wp": "W1", **_item("one")}]},
                                log=lambda: list(d["log"]))
    assert d["cli"].main(["plan", "dispatch", "--plan", doc["plan"], "W1", "--todo", "td_5"]) == 0
    assert "source_ref" not in d["log"][0]


def test_a_new_batch_whose_only_item_is_a_duplicate_keeps_no_plan(daemon, capsys):
    """The two rules meet in dispatch-many: an item refused as a duplicate did not go out,
    so a new plan of only such items is not kept (core/swarm_out_plans.forget_unsent)."""
    d = daemon
    assert d["cli"].main(_dispatch_args("--source-ref", "taskei#dup")) == 0
    _out(capsys)
    f = d["tmp"] / "dup.json"
    f.write_text(json.dumps([_item("again", source_ref="taskei#dup")]))
    rc = d["cli"].main(["dispatch-many", "--title", "Dup", "--file", str(f), "--new"])
    out = _out(capsys)
    assert rc == 1 and out["plan_kept"] is False and out["plan"] is None
    assert out["results"][0]["duplicate_of"] and len(d["log"]) == 1
