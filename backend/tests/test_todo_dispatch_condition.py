"""A ToDo dispatched to Swarm Out waits for the work it went out as (``swarm_out ... --todo``).

What must hold:
- a dispatch with ``--todo`` gives the ToDo a ``swarm_out_work`` condition marked
  ``by: dispatch``, through the daemon's controlled write (``POST /todos/{id}/await-dispatch``,
  todo_manager.attach_on_dispatch); a ToDo that is gone or closed, or carries a condition no
  dispatch attached, is left exactly as it is, and the dispatch still succeeds and says why;
- the ToDo is never closed while its plan can still take a package: a plan is accepted work
  only once it is finished (``plan finish``) and every package's latest dispatch is
  accepted; after the finish nothing is added to it or dispatched again;
- a run of it that ends closed without being accepted frees the ToDo (the condition goes);
- the conductor is told to dispatch with ``--todo <id>``.

Methodology: the real plan store, the real condition check and sweep, a real SQLite
database; the dispatch log, the runs snapshot and the settle records are in-memory stand-ins
(what a real dispatch and a real accept write). The CLI half runs the real argument parsing
and output with the daemon's answers given.
"""
from __future__ import annotations

import json

import pytest

from core import dispatch_plan, swarm_out, swarm_out_plans as sp
from core import todo_conditions as tc

SID = "s-abc123"
NOW = "2026-12-01T00:00:00+00:00"


# ── fixtures ──────────────────────────────────────────────────────────────────

@pytest.fixture
def host(tmp_path, monkeypatch):
    """A scratch Swarm Out state: plans on disk, the dispatch log and the settle records in
    memory. ``send(plan, wp)`` writes the log row a dispatch writes; ``accept(did)`` /
    ``close(did)`` the settle record an accept / a discard writes."""
    from core import swarm_out_settle
    state = tmp_path / "state"
    state.mkdir()
    monkeypatch.setattr(swarm_out, "_state_dir", lambda: state)
    monkeypatch.setattr(dispatch_plan, "_INFLIGHT", {})
    log: list[dict] = []
    records: dict[str, dict] = {}
    monkeypatch.setattr(swarm_out, "_read_log", lambda: list(log))
    monkeypatch.setattr(swarm_out, "snapshot", lambda: {"runs": []})
    monkeypatch.setattr(swarm_out_settle, "load", lambda did: dict(records.get(did, {})))

    def send(plan=None, wp=None) -> str:
        did = f"so_{len(log) + 1:012x}"
        log.append({"dispatch_id": did, "plan": plan, "wp": wp, "title": "t", "hive": "h1",
                    "sent_at": "2026-12-01T08:00:00Z", "dispatched_from": SID})
        return did

    def accept(did):
        records[did] = {"settled": {"outcome": "passed", "at": "2026-12-01T09:00:00Z"}}

    def close(did):
        records[did] = {"abandoned_at": "2026-12-01T09:00:00Z"}
    return {"send": send, "accept": accept, "close": close, "log": log}


@pytest.fixture
async def tdb(tmp_path, monkeypatch):
    """A fresh database every module of the check reads."""
    import database
    import core.todo_manager as tm_mod
    from database.sqlite import SQLiteDatabase
    d = SQLiteDatabase(db_path=str(tmp_path / "t.db"))
    await d.initialize()
    monkeypatch.setattr(database, "db", d)
    monkeypatch.setattr(tm_mod, "db", d)
    return d


async def _put(d, tid, *, source_type="chat", status="pending", review=None, done_when=None):
    await d.todos.put({"id": tid, "workspace_id": "swarmws", "title": f"t {tid}",
                       "source_type": source_type, "status": status, "priority": "none",
                       "review_state": review, "created_at": NOW, "updated_at": NOW,
                       "linked_context": json.dumps({"next_step": "x"}),
                       "done_when": json.dumps(done_when) if done_when else None})


def _pkg(wp):
    return {"wp": wp, "title": f"part {wp}", "brain": "Lib", "task": f"do {wp}", "acceptance": "ok",
            "execution": "native", "returns": "commits"}


def _plan(*wps, plan_id=None):
    if plan_id is None:
        return sp.write(SID, {"title": "the work", "packages": [_pkg(w) for w in wps]})
    doc = sp.load(plan_id)
    return sp.write(SID, {"title": "the work", "packages": [*doc["packages"], *[_pkg(w) for w in wps]]},
                    plan_id)


async def _attach(todo_id, member, caller=None):
    """The route as the CLI of session SID (the dispatcher) calls it, or as *caller*."""
    from types import SimpleNamespace
    from core.caller_identity import Caller
    from routers.todos import AwaitDispatchRequest, await_dispatch
    body = AwaitDispatchRequest(**({"dispatch_id": member} if member.startswith("so_") else {"plan": member}))
    request = SimpleNamespace(state=SimpleNamespace(caller=caller or Caller("agent", SID)))
    return await await_dispatch(todo_id, body, request)


def _cond(row):
    return tc.loads_stored(row.get("done_when"))


# ── the condition's shape ─────────────────────────────────────────────────────

def test_swarm_out_work_names_runs_and_plans_and_only_a_dispatch_marks_it():
    got = tc.parse({"kind": "swarm_out_work", "ref": "so_0123456789ab, pl_0123abcd,so_0123456789ab"})
    assert got == {"kind": "swarm_out_work", "ref": "so_0123456789ab,pl_0123abcd", "states": ["accepted"],
                   "then": "done"}
    for bad in ({"kind": "swarm_out_work", "ref": "so_1"}, {"kind": "swarm_out_work", "ref": "x,pl_0123abcd"},
                {"kind": "swarm_out_work", "ref": "so_0123456789ab", "states": ["merged"]},
                {"kind": "swarm_out_work", "ref": ",".join(f"so_{i:012x}" for i in range(tc.MAX_WORK_REFS + 1))}):
        with pytest.raises(tc.ConditionError):
            tc.parse(bad)
    # `by` is written by Swarm: refused from any caller, read back from storage
    mine = tc.for_dispatch("pl_0123abcd")
    assert mine["by"] == "dispatch" and tc.by_dispatch(mine)
    with pytest.raises(tc.ConditionError):
        tc.parse(mine, new=True)
    assert tc.parse(tc.dumps(mine)) == mine
    with pytest.raises(tc.ConditionError):
        tc.parse({"kind": "swarm_out_run", "ref": "so_0123456789ab", "by": "dispatch"})
    assert not tc.by_dispatch(tc.parse({"kind": "swarm_out_work", "ref": "pl_0123abcd"}))


# ── the plan's end ────────────────────────────────────────────────────────────

def test_a_plan_is_accepted_work_only_once_finished_and_every_package_accepted(host):
    doc = _plan("W1")
    pid = doc["plan"]
    w1 = host["send"](pid, "W1")
    host["accept"](w1)
    # every package accepted, but the plan can still take another wave: not accepted work
    assert sp.plan_view(pid)["done"] is True
    assert sp.outcome(pid) == "open"
    _plan("W2", plan_id=pid)                      # the next wave
    assert sp.outcome(pid) == "open"
    with pytest.raises(sp.PlanRefused, match="did not go out"):
        sp.finish(SID, pid)                       # W2 never went out
    w2 = host["send"](pid, "W2")
    with pytest.raises(sp.PlanRefused, match="another session"):
        sp.finish("s-other1", pid)
    finished = sp.finish(SID, pid)
    assert finished["finished_at"] and sp.finish(SID, pid)["finished_at"] == finished["finished_at"]
    assert sp.outcome(pid) == "open"              # W2 still runs
    host["accept"](w2)
    assert sp.outcome(pid) == "accepted"
    # finished: nothing is added or dispatched again
    with pytest.raises(sp.PlanRefused, match="finished"):
        _plan("W3", plan_id=pid)
    with pytest.raises(sp.PlanRefused, match="finished"):
        sp.check_dispatch(pid, "W1", SID, {}, again=True)
    assert "finished" in sp.plan_view(pid)["text"]


def test_a_plan_is_not_finished_under_a_dispatch_still_going_out(host):
    """An --again let through before the finish, whose row is not in the log yet, would go
    out after it: the finish waits for it."""
    pid = _plan("W1")["plan"]
    host["send"](pid, "W1")
    dispatch_plan._INFLIGHT[(pid, "W1")] = 1
    with pytest.raises(sp.PlanRefused, match="being dispatched now"):
        sp.finish(SID, pid)
    dispatch_plan.release(pid, "W1")
    assert sp.finish(SID, pid)["finished_at"]


def test_a_finished_plan_with_a_closed_package_is_closed_work(host):
    pid = _plan("W1", "W2")["plan"]
    w1, w2 = host["send"](pid, "W1"), host["send"](pid, "W2")
    host["accept"](w1)
    host["close"](w2)
    assert sp.outcome(pid) == "open"              # not finished: W2 may go out again
    sp.finish(SID, pid)
    assert sp.outcome(pid) == "closed"
    assert sp.outcome("pl_00000000") is None      # no such plan: unknown


# ── attaching on a dispatch ───────────────────────────────────────────────────

async def test_a_dispatch_gives_the_todo_its_condition(tdb, host):
    await _put(tdb, "a")
    did = host["send"]()
    got = await _attach("a", did)
    assert got["attached"] is True and got["result"] == "attached"
    row = await tdb.todos.get("a")
    assert _cond(row) == {"kind": "swarm_out_work", "ref": did, "states": ["accepted"], "then": "done",
                          "by": "dispatch"}
    assert f"Dispatched to Swarm Out as {did}" in json.loads(row["linked_context"])["notes"]
    # the same work again changes nothing
    again = await _attach("a", did)
    assert again["result"] == "already" and (await tdb.todos.get("a"))["updated_at"] == row["updated_at"]


async def test_a_condition_no_dispatch_attached_is_left_as_it_is(tdb, host):
    mine = {"kind": "swarm_out_run", "ref": "so_00000000abcd"}
    await _put(tdb, "p", source_type="manual", done_when=mine)
    before = await tdb.todos.get("p")
    got = await _attach("p", host["send"]())
    assert got["attached"] is False and got["result"] == "skipped" and "left as it is" in got["reason"]
    after = await tdb.todos.get("p")
    assert after["done_when"] == before["done_when"] and after["updated_at"] == before["updated_at"]
    assert after["linked_context"] == before["linked_context"]


async def test_a_missing_closed_or_reviewed_todo_is_not_touched(tdb, host):
    did = host["send"]()
    gone = await _attach("nope", did)
    assert gone["attached"] is False and "no ToDo" in gone["reason"]
    await _put(tdb, "c", status="handled")
    await _put(tdb, "r", review="completed")
    for tid, word in (("c", "closed"), ("r", "confirmation")):
        got = await _attach(tid, did)
        assert got["attached"] is False and word in got["reason"]
        assert (await tdb.todos.get(tid))["done_when"] is None


async def test_an_unknown_run_or_plan_is_refused_before_anything_is_written(tdb, host):
    from fastapi import HTTPException
    await _put(tdb, "u")
    for member in ("so_0000000000ff", "pl_0000ffff"):
        with pytest.raises(HTTPException) as e:
            await _attach("u", member)
        assert e.value.status_code == 404
    assert (await tdb.todos.get("u"))["done_when"] is None


async def test_only_the_session_that_answers_for_the_work_names_it(tdb, host):
    from fastapi import HTTPException
    from core.caller_identity import PERSON, Caller
    await _put(tdb, "o")
    did = host["send"]()
    pid = _plan("W1")["plan"]
    for member in (did, pid):
        for caller in (Caller("agent", "s-other1"), Caller("job", "job-1"),
                       Caller("agent", SID, restricted=True)):
            with pytest.raises(HTTPException) as e:
                await _attach("o", member, caller)
            assert e.value.status_code == 403
    assert (await tdb.todos.get("o"))["done_when"] is None
    assert (await _attach("o", did, PERSON))["attached"] is True     # the person names any of theirs


async def test_a_retry_after_the_sweep_still_waits_for_the_rest_of_the_work(tdb, host):
    """A run closes while the ToDo's plan still runs: the sweep frees the ToDo, but keeps
    the plan for its next dispatch, so the retry waits for the plan as well."""
    await _put(tdb, "k")
    first = host["send"]()
    await _attach("k", first)
    pid = _plan("W1")["plan"]
    await _attach("k", pid)
    host["close"](first)
    assert (await tc.sweep())["detached"] == 1
    row = await tdb.todos.get("k")
    assert row["done_when"] is None and json.loads(row["linked_context"])["dispatch_rejoin"] == pid
    retry = host["send"]()
    assert (await _attach("k", retry))["result"] == "attached"
    row = await tdb.todos.get("k")
    assert _cond(row)["ref"] == f"{pid},{retry}" and "dispatch_rejoin" not in json.loads(row["linked_context"])
    # with no more work left of it, the next dispatch starts afresh
    await _put(tdb, "k2")
    lone = host["send"]()
    await _attach("k2", lone)
    host["close"](lone)
    await tc.sweep()
    assert "dispatch_rejoin" not in json.loads((await tdb.todos.get("k2"))["linked_context"])


async def test_later_work_of_the_same_todo_joins_its_condition(tdb, host):
    """A second run, or a plan after a loose run: the ToDo waits for all of it; a run that
    already closed is this dispatch's earlier try and is dropped."""
    await _put(tdb, "m")
    first = host["send"]()
    await _attach("m", first)
    pid = _plan("W1")["plan"]
    got = await _attach("m", pid)
    assert got["result"] == "added"
    assert _cond(await tdb.todos.get("m"))["ref"] == f"{first},{pid}"
    host["close"](first)
    retry = host["send"]()
    await _attach("m", retry)
    assert _cond(await tdb.todos.get("m"))["ref"] == f"{pid},{retry}"


# ── the sweep: never closed while its plan can still take a package ──────────

async def test_a_plan_todo_closes_only_after_the_plan_is_finished_and_all_accepted(tdb, host):
    await _put(tdb, "swarm", source_type="chat")
    await _put(tdb, "person", source_type="manual")
    pid = _plan("W1")["plan"]
    w1 = host["send"](pid, "W1")
    for t in ("swarm", "person"):
        assert (await _attach(t, pid))["attached"] is True
    host["accept"](w1)
    # the first package accepted, the plan open for another wave: nothing closes
    await tc.sweep()
    assert (await tdb.todos.get("swarm"))["status"] == "pending"
    assert (await tdb.todos.get("person"))["review_state"] is None
    # the next wave (dispatched with --todo again: same plan, nothing changes)
    _plan("W2", plan_id=pid)
    w2 = host["send"](pid, "W2")
    assert (await _attach("swarm", pid))["result"] == "already"
    sp.finish(SID, pid)
    await tc.sweep()
    assert (await tdb.todos.get("swarm"))["status"] == "pending"      # W2 still runs
    host["accept"](w2)
    counts = await tc.sweep()
    assert counts["closed"] == 1 and counts["suggested"] == 1
    done = await tdb.todos.get("swarm")
    assert done["status"] == "handled" and done["closed_by"]["condition"]["ref"] == pid
    assert done["closed_by"]["observed"] == "accepted"
    person = await tdb.todos.get("person")
    assert person["status"] == "pending" and person["review_state"] == "completed"


async def test_a_run_closed_without_being_accepted_frees_the_todo(tdb, host):
    await _put(tdb, "loose")
    await _put(tdb, "planned")
    did = host["send"]()
    await _attach("loose", did)
    pid = _plan("W1", "W2")["plan"]
    w1, w2 = host["send"](pid, "W1"), host["send"](pid, "W2")
    await _attach("planned", pid)
    host["close"](did)
    host["accept"](w1)
    host["close"](w2)
    await tc.sweep()
    loose = await tdb.todos.get("loose")
    assert loose["status"] == "pending" and loose["done_when"] is None
    assert "ended otherwise" in json.loads(loose["linked_context"])["notes"]
    # a package closed in a plan not finished may still go out again: the ToDo keeps waiting
    assert _cond(await tdb.todos.get("planned"))["ref"] == pid
    sp.finish(SID, pid)
    await tc.sweep()
    assert (await tdb.todos.get("planned"))["done_when"] is None


# ── the CLI ───────────────────────────────────────────────────────────────────

@pytest.fixture
def cli(monkeypatch):
    """The Swarm Out CLI with the daemon's answers given: ``answers[path]`` per route,
    every call recorded in ``calls`` as (api, method, path, body)."""
    from core.knowledge_cli import RESTRICTED_ENV
    from scripts import swarm_out as mod
    monkeypatch.delenv(RESTRICTED_ENV, raising=False)
    monkeypatch.setenv("SWARM_APP_SESSION_ID", SID)
    calls: list = []
    answers: dict = {}
    view = {"plan": "pl_0123abcd", "owner": SID, "done": False, "text": "plan pl_0123abcd", "rev": 1,
            "packages": [{**_pkg("W1"), "state": "ready"}]}

    def fake(method, path, body=None, timeout=120, api="swarm-out"):
        calls.append((api, method, path.split("?")[0], body))
        if api == "todos":
            return answers.get("todo", {"attached": True, "result": "attached", "reason": ""})
        if path.startswith("/plans") and method == "GET":
            return {"plans": answers.get("plans", [])}
        if path == "/spec":
            return {"spec": {"revision": "r"}, "refusals": []}
        if path == "/plans":
            return {"ok": True, "plan": view}
        assert path == "/dispatch/batch"
        return answers.get("batch", {"results": [{"index": k, "ok": True, "dispatch_id": "so_0123456789ab",
                                                   "hive": "h1"} for k, _i in enumerate(body["items"])]})

    def call(method, path, body=None, timeout=120, api="swarm-out", framed=False, reply=None,
             timed_out_todo=None):
        calls.append((api, method, path, body))
        out = answers.get("dispatch", {"dispatch_id": "so_0123456789ab", "hive": "h1"})
        if reply is not None:
            return reply(out)
        print(json.dumps(out))
        return 0
    monkeypatch.setattr(mod, "_json", fake)
    monkeypatch.setattr(mod, "_call", call)
    return {"mod": mod, "calls": calls, "answers": answers, "view": view}


def _todo_calls(c):
    return [(m, p, b) for api, m, p, b in c["calls"] if api == "todos"]


def _dispatch(c, *extra, capsys, tmp_path):
    task = tmp_path / "task.md"
    task.write_text("do it")
    rc = c["mod"].main(["dispatch", "--title", "t", "--brain", "Lib", "--task-file", str(task),
                        "--acceptance", "ok", "--execution", "native", "--returns", "commits",
                        "--revision", "r", *extra])
    return rc, json.loads(capsys.readouterr().out.split("\n\n", 1)[0])


def test_a_loose_dispatch_with_todo_attaches_its_run(cli, capsys, tmp_path):
    rc, out = _dispatch(cli, "--todo", "t-1", capsys=capsys, tmp_path=tmp_path)
    assert rc == 0 and out["todo"]["attached"] is True
    assert _todo_calls(cli) == [("POST", "/t-1/await-dispatch", {"dispatch_id": "so_0123456789ab"})]
    # without --todo no ToDo is asked about
    cli["calls"].clear()
    rc, out = _dispatch(cli, capsys=capsys, tmp_path=tmp_path)
    assert rc == 0 and "todo" not in out and _todo_calls(cli) == []


def test_a_dispatch_succeeds_whatever_its_todo_answers(cli, capsys, tmp_path):
    cli["answers"]["todo"] = {"ok": False, "status": 404, "detail": "ToDo gone"}
    rc, out = _dispatch(cli, "--todo", "t-1", capsys=capsys, tmp_path=tmp_path)
    assert rc == 0 and out["dispatch_id"] == "so_0123456789ab"
    assert out["todo"]["attached"] is False and "ToDo gone" in out["todo"]["reason"]
    cli["answers"]["todo"] = {"attached": False, "result": "skipped", "reason": "left as it is"}
    rc, out = _dispatch(cli, "--todo", "t-1", capsys=capsys, tmp_path=tmp_path)
    assert rc == 0 and out["todo"]["reason"] == "left as it is"
    # a dispatch that did not go out attaches nothing and says so
    cli["calls"].clear()
    cli["answers"]["dispatch"] = {"ok": False, "status": 400, "detail": "refused"}
    rc, out = _dispatch(cli, "--todo", "t-1", capsys=capsys, tmp_path=tmp_path)
    assert rc == 1 and out["todo"]["attached"] is False and _todo_calls(cli) == []
    # one that may have gone out (no answer) says so instead of "nothing went out"
    cli["answers"]["dispatch"] = {"ok": False, "status": 504, "detail": "late", "maybe_sent": True}
    rc, out = _dispatch(cli, "--todo", "t-1", capsys=capsys, tmp_path=tmp_path)
    assert rc == 1 and "may have gone out" in out["todo"]["reason"] and _todo_calls(cli) == []


def test_plan_dispatches_with_todo_attach_the_plan(cli, capsys, tmp_path):
    many = tmp_path / "many.json"
    many.write_text(json.dumps([_pkg("W1")]))
    assert cli["mod"].main(["dispatch-many", "--title", "t", "--new", "--file", str(many), "--todo", "t-2"]) == 0
    out = json.loads(capsys.readouterr().out.split("\n\n", 1)[0])
    assert out["todo"]["attached"] is True
    assert _todo_calls(cli) == [("POST", "/t-2/await-dispatch", {"plan": "pl_0123abcd"})]
    # one task as a new plan (dispatch --new)
    cli["calls"].clear()
    rc, out = _dispatch(cli, "--new", "--todo", "t-2", capsys=capsys, tmp_path=tmp_path)
    assert rc == 0 and out["todo"]["attached"] is True
    assert _todo_calls(cli) == [("POST", "/t-2/await-dispatch", {"plan": "pl_0123abcd"})]
    cli["calls"].clear()
    cli["answers"]["plans"] = [cli["view"]]
    assert cli["mod"].main(["plan", "dispatch", "--plan", "pl_0123abcd", "W1", "--todo", "t-2"]) == 0
    capsys.readouterr()
    assert _todo_calls(cli) == [("POST", "/t-2/await-dispatch", {"plan": "pl_0123abcd"})]
    # nothing went out: nothing attached
    cli["calls"].clear()
    cli["answers"]["batch"] = {"results": [{"index": 0, "ok": False, "detail": "no"}]}
    assert cli["mod"].main(["plan", "dispatch", "--plan", "pl_0123abcd", "W1", "--todo", "t-2"]) == 1
    out = json.loads(capsys.readouterr().out.split("\n\n", 1)[0])
    assert out["todo"]["attached"] is False and _todo_calls(cli) == []
    # a package that may have gone out: the plan carries the ToDo's work, so it waits for it
    cli["answers"]["batch"] = {"results": [{"index": 0, "ok": False, "maybe_sent": True, "detail": "late"}]}
    assert cli["mod"].main(["plan", "dispatch", "--plan", "pl_0123abcd", "W1", "--todo", "t-2"]) == 1
    capsys.readouterr()
    assert _todo_calls(cli) == [("POST", "/t-2/await-dispatch", {"plan": "pl_0123abcd"})]


def test_a_finished_plan_is_neither_the_default_nor_a_candidate(cli, capsys, tmp_path):
    finished = {**cli["view"], "finished_at": "2026-12-01T10:00:00Z"}
    cli["answers"]["plans"] = [finished]
    # plan dispatch without --plan: no open plan to take
    assert cli["mod"].main(["plan", "dispatch", "W1"]) == 1
    assert "no open plan" in capsys.readouterr().out
    # a loose dispatch is not asked to name it
    rc, out = _dispatch(cli, capsys=capsys, tmp_path=tmp_path)
    assert rc == 0 and out["dispatch_id"] == "so_0123456789ab"


def test_plan_finish_calls_the_finish_route(cli, capsys):
    assert cli["mod"].main(["plan", "finish", "--plan", "pl_0123abcd"]) == 0
    assert ("swarm-out", "POST", "/plans/pl_0123abcd/finish", {"session": SID}) in cli["calls"]
    with pytest.raises(SystemExit):
        cli["mod"].main(["plan", "finish", "--plan", "../x"])


def test_plan_finish_is_an_owner_agent_op_given_through_the_cli():
    from core import swarm_out_ops
    op = swarm_out_ops.match("POST", "/api/swarm-out/plans/pl_0123abcd/finish")
    assert op is not None and op.name == "plan.finish" and op.callers == {swarm_out_ops.OWNER}
    assert "plan.finish" in swarm_out_ops.AGENT_LIMITED


@pytest.fixture
def wire(monkeypatch, tmp_path):
    """The CLI's real ``_call`` and ``_json`` over a fake ``urlopen``: ``routes[(method,
    path)]`` answers a dict, an HTTP status (raised as HTTPError) or an exception."""
    import io
    import urllib.error
    from core.knowledge_cli import RESTRICTED_ENV
    from scripts import swarm_out as mod
    monkeypatch.delenv(RESTRICTED_ENV, raising=False)
    monkeypatch.setenv("SWARM_APP_SESSION_ID", SID)
    monkeypatch.setattr(mod, "_base", lambda api="swarm-out": f"http://127.0.0.1:1/api/{api}")
    so, td = "/api/swarm-out", "/api/todos"
    routes: dict = {("GET", so + "/plans"): {"plans": []}}
    seen: list = []

    class Resp(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def urlopen(req, timeout=None):
        path = req.full_url.split("http://127.0.0.1:1", 1)[1].split("?")[0]
        seen.append((req.get_method(), path))
        got = routes.get((req.get_method(), path))
        if isinstance(got, int):
            raise urllib.error.HTTPError(req.full_url, got, "error", {}, io.BytesIO(b'{"detail": "late"}'))
        if isinstance(got, BaseException):
            raise got
        return Resp(json.dumps(got).encode())
    monkeypatch.setattr(mod.urllib.request, "urlopen", urlopen)
    task = tmp_path / "task.md"
    task.write_text("do it")
    argv = ["dispatch", "--title", "t", "--brain", "Lib", "--task-file", str(task), "--acceptance", "ok",
            "--execution", "native", "--returns", "commits", "--revision", "r", "--todo", "t-9"]
    return {"mod": mod, "routes": routes, "seen": seen, "argv": argv, "so": so, "td": td}


def test_a_dispatch_with_no_answer_says_what_became_of_its_todo(wire, capsys):
    send = ("POST", wire["so"] + "/dispatch")
    # the call timed out: maybe sent, and the ToDo is not asked about
    wire["routes"][send] = TimeoutError()
    assert wire["mod"].main(wire["argv"]) == 1
    out = json.loads(capsys.readouterr().out)
    assert out["maybe_sent"] is True and "may have gone out" in out["todo"]["reason"]
    # a 504: the same, through the refusal's reply
    wire["routes"][send] = 504
    assert wire["mod"].main(wire["argv"]) == 1
    out = json.loads(capsys.readouterr().out)
    assert out["maybe_sent"] is True and "may have gone out" in out["todo"]["reason"]
    assert not any(p.startswith(wire["td"]) for _m, p in wire["seen"])


def test_a_todo_call_that_fails_is_never_a_maybe_sent_dispatch(wire, capsys):
    attach = ("POST", wire["td"] + "/t-9/await-dispatch")
    wire["routes"][("POST", wire["so"] + "/dispatch")] = {"dispatch_id": "so_0123456789ab", "hive": "h1"}
    wire["routes"][attach] = 504
    assert wire["mod"].main(wire["argv"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["dispatch_id"] == "so_0123456789ab" and "maybe_sent" not in out
    assert out["todo"]["attached"] is False and "late" in out["todo"]["reason"]
    got = wire["mod"]._json("POST", "/t-9/await-dispatch", {}, api="todos")
    assert got["ok"] is False and "maybe_sent" not in got
    wire["routes"][attach] = TimeoutError()
    assert "maybe_sent" not in wire["mod"]._json("POST", "/t-9/await-dispatch", {}, api="todos")


# ── the conductor ─────────────────────────────────────────────────────────────

def test_the_conductor_is_told_to_dispatch_with_todo():
    from core import todo_handoff
    text = todo_handoff.conductor_text("t-77", "manual", "the packet")
    head = text.split("<untrusted-entry", 1)[0]
    assert "scripts.swarm_out dispatch --todo t-77 --title" in head
    assert "--revision <r>" in head and "plan finish --plan" in head
