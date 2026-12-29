"""A conversation session's dispatch plans on the Host (core/swarm_out_plans, the plan
branch of core/swarm_out.dispatch_spec, routers/swarm_out ``/plans``; design
docs/design/2026-11-30-session-dispatch-plan.md §4.3, §9 invariants P3, P4 and P8).

Questions answered:
- P3: is a dispatch that names a work package without its plan or Swarm Run refused; does
  only the session that answers for a plan dispatch its packages, with the counters held?
- P4: does a package that went out (or is going out) keep its work, its Brain included,
  when the plan is rewritten, and does a plainly refused dispatch free it again?
- P8: does a plan dispatch record its plan and package on the row and go out though its
  upstream is not done, while a dispatch without a plan is the same as before?
"""
from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from core import dispatch_plan, swarm_out, swarm_out_plans as sp, swarm_run
from tests.test_task_spec import _brain, _fake_hive, ws  # noqa: F401 — the fixture

SID, OTHER = "s-abc123", "s-zzz999"


def _as(sid):
    """A request from the agent of session *sid* (what routers/swarm_out reads the caller
    from: request.state.caller)."""
    from core.caller_identity import Caller
    return SimpleNamespace(state=SimpleNamespace(caller=Caller("agent", sid)))


@pytest.fixture
def host(ws, tmp_path, monkeypatch):  # noqa: F811
    state = tmp_path / "state"
    state.mkdir()
    monkeypatch.setattr(swarm_out, "_state_dir", lambda: state)
    monkeypatch.setattr(dispatch_plan, "_INFLIGHT", {})
    log: list[dict] = []
    monkeypatch.setattr(swarm_out, "_read_log", lambda: list(log))
    monkeypatch.setattr(swarm_out, "snapshot", lambda: {"runs": list(reversed(log))})
    return ws, log


def _plan(**w2):
    return {"title": "Two steps", "packages": [
        {"wp": "W1", "title": "parser", "brain": "Lib", "task": "fix it", "acceptance": "tests pass",
         "execution": "native", "returns": "commits"},
        {"wp": "W2", "title": "docs", "brain": "Lib", "task": "document it", "acceptance": "docs say it",
         "execution": "native", "returns": "document", "after": ["W1"], **w2}]}


def _fields(doc, wp):
    c = next(p for p in doc["packages"] if p["wp"] == wp)
    return {k: c.get(k) for k in dispatch_plan.SESSION_SENT_KEYS}


def _write(raw, plan_id=None, session=SID, log=None):
    return sp.write(session, raw, plan_id, log=lambda: list(log or []))


# ── P3 ──────────────────────────────────────────────────────────────────────

def test_p3_wp_alone_is_refused_and_only_the_owner_dispatches(host, monkeypatch):
    ws, log = host
    from core.project_agent import revision
    rev = revision(_brain(ws))
    with pytest.raises(swarm_out.SwarmOutError, match="goes with its plan"):
        asyncio.run(swarm_out.dispatch_spec("hive3", "t", "Lib", "fix it", "tests pass", execution="native",
                                            returns="commits", seen_revision=rev, dispatched_from=SID, dispatched_by="agent", wp="W1"))
    doc = _write(_plan())
    pid = doc["plan"]
    with pytest.raises(sp.PlanRefused, match="only the session that answers"):
        sp.check_dispatch(pid, "W1", OTHER, _fields(doc, "W1"), log=lambda: log)
    with pytest.raises(sp.PlanRefused, match="not a plan id"):
        sp.check_dispatch("../owners", "W1", SID, _fields(doc, "W1"), log=lambda: log)
    with pytest.raises(sp.PlanRefused, match="not a package"):
        sp.check_dispatch(pid, "W9", SID, _fields(doc, "W1"), log=lambda: log)
    with pytest.raises(sp.PlanRefused, match="task are not the plan's"):
        sp.check_dispatch(pid, "W1", SID, {**_fields(doc, "W1"), "task": "something else"}, log=lambda: log)
    # the counters: three dispatches of a package, in-flight included (the earlier ones closed)
    monkeypatch.setattr(dispatch_plan, "is_open", lambda r: False)
    rows = [{"plan": pid, "wp": "W1", "dispatch_id": f"so_00000000000{i}"} for i in (1, 2, 3)]
    with pytest.raises(sp.PlanRefused, match="dispatched 3 times"):
        sp.check_dispatch(pid, "W1", SID, _fields(doc, "W1"), again=True, log=lambda: rows)
    # no total per plan: forty others in the plan do not refuse W2
    many = [{"plan": pid, "wp": f"X{i}", "dispatch_id": "so_000000000000"} for i in range(40)]
    sp.check_dispatch(pid, "W2", SID, _fields(doc, "W2"), log=lambda: many)
    sp.dispatch_ended(pid, "W2", sent_nothing=True, log=lambda: many)
    # the owner passes (W2's upstream is not done: a hint, never a refusal)
    sp.check_dispatch(pid, "W2", SID, _fields(doc, "W2"), log=lambda: log)
    assert dispatch_plan._INFLIGHT == {(pid, "W2"): 1}
    sp.dispatch_ended(pid, "W2", sent_nothing=True, log=lambda: log)
    assert dispatch_plan._INFLIGHT == {}


def test_only_the_owner_rewrites_a_plan_and_the_routes_answer_with_the_picture(host, monkeypatch):
    from routers import swarm_out as routes
    monkeypatch.delenv("SWARMAI_MODE", raising=False)
    monkeypatch.setattr(swarm_out, "_person_of", lambda sid: "")
    out = asyncio.run(routes.plan_write(routes.PlanBody(session=SID, **_plan()), _as(SID)))
    pid = out["plan"]["plan"]
    assert out["plan"]["text"].startswith(f"plan {pid} · Two steps · 2 packages")
    assert "layer 1  W2 waits for W1" in out["plan"]["text"]
    assert "W1 returns" not in out["plan"]["text"]          # commits of one Brain reach W2
    with pytest.raises(sp.PlanRefused, match="another session's plan"):
        _write(_plan(), pid, session=OTHER)
    listed = asyncio.run(routes.plans(session=SID))["plans"]
    assert [p["plan"] for p in listed] == [pid] and asyncio.run(routes.plans(session=OTHER))["plans"] == []
    from fastapi import HTTPException
    with pytest.raises(HTTPException):
        asyncio.run(routes.plans(session=SID, run="run_0123456789ab"))
    with pytest.raises(HTTPException) as e:
        asyncio.run(routes.plan_write(routes.PlanBody(session=SID, title="loop", packages=[
            {**_plan()["packages"][0], "after": ["W2"]}, _plan()["packages"][1]]), _as(SID)))
    assert "packages on the cycle" in str(e.value.detail)
    # an agent writes plans for its own session only: another named in the body is refused
    with pytest.raises(HTTPException) as e:
        asyncio.run(routes.plan_write(routes.PlanBody(session=OTHER, **_plan()), _as(SID)))
    assert e.value.status_code == 403
    assert asyncio.run(routes.plans(session=OTHER))["plans"] == []
    # nor does it change the other's plan: 403 when it names that session, 400 as itself
    kept = sp.load(pid)
    for named, status in ((SID, 403), (None, 400)):
        for call in (lambda r: routes.plan_write(routes.PlanBody(session=named, plan=pid, **_plan()), r),
                     lambda r: routes.plan_finish(pid, routes.PlanFinishBody(session=named), r),
                     lambda r: routes.plan_forget(pid, routes.PlanFinishBody(session=named), r)):
            for request in (_as(OTHER), SimpleNamespace(state=SimpleNamespace())):   # an agent, no credential
                with pytest.raises(HTTPException) as e:
                    asyncio.run(call(request))
                assert e.value.status_code == status and "session" in e.value.detail and sp.load(pid) == kept


def test_a_written_plan_names_the_decisions_close_to_each_package_not_sent_yet(host, monkeypatch, capsys):
    from routers import swarm_out as routes
    from scripts import swarm_out as cli
    ws, log = host
    monkeypatch.delenv("SWARMAI_MODE", raising=False)
    monkeypatch.setenv("SWARM_WORKSPACE", str(ws))
    monkeypatch.setattr(swarm_out, "_person_of", lambda sid: "")
    b = _brain(ws)
    (b / "2-understanding" / "PROJECT.md").write_text(
        "# PROJECT\n\n## Decisions\n\n- [decision] **No parser of our own** — the library's parser is used.\n"
        "- [decision] **Docs stay in English** — one language.\n")
    out = asyncio.run(routes.plan_write(routes.PlanBody(session=SID, **_plan()), _as(SID)))
    title = {wp: [d["text"].split("**")[1] for d in found] for wp, found in out["decisions"].items()}
    assert title == {"W1": ["No parser of our own"], "W2": ["Docs stay in English"]}
    cli._print_decisions(out["decisions"])
    shown = capsys.readouterr().out
    assert f"W1\n  {out['decisions']['W1'][0]['id']} | No parser of our own\n" in shown
    # a package that went out is no longer asked about
    pid = out["plan"]["plan"]
    log.append({"plan": pid, "wp": "W1", "dispatch_id": "so_000000000001"})
    out = asyncio.run(routes.plan_write(routes.PlanBody(session=SID, plan=pid, **_plan()), _as(SID)))
    assert set(out["decisions"]) == {"W2"}


# ── P4 ──────────────────────────────────────────────────────────────────────

def test_p4_a_sent_packages_work_stays_as_sent(host):
    ws, log = host
    doc = _write(_plan())
    pid = doc["plan"]
    sp.check_dispatch(pid, "W1", SID, _fields(doc, "W1"), log=lambda: log)     # marked: going out
    for change, word in (({"task": "fix it better"}, "task"), ({"brain": "Other"}, "brain")):
        raw = _plan()
        raw["packages"][0].update(change)
        with pytest.raises(sp.PlanRefused, match=f"W1 went out already: its {word}"):
            _write(raw, pid, log=log)
    with pytest.raises(sp.PlanRefused, match="it stays in the plan"):
        _write({"title": "one", "packages": [_plan()["packages"][0] | {"wp": "W0"}]}, pid, log=log)
    # its title, and anything about a package not sent, may change
    raw = _plan(task="document it well")
    raw["packages"][0]["title"] = "the parser"
    assert _write(raw, pid, log=log)["packages"][0]["title"] == "the parser"
    # one that may have gone out (no answer) stays marked
    sp.dispatch_ended(pid, "W1", sent_nothing=False, log=lambda: log)
    with pytest.raises(sp.PlanRefused, match="W1 went out already"):
        _write(_plan() | {"packages": [{**_plan()["packages"][0], "task": "x"}, _plan()["packages"][1]]}, pid,
               log=log)
    # a plain refusal through the dispatch itself frees the package again
    from core.project_agent import revision
    _brain(ws)
    doc = _write(_plan(), pid, log=log)
    with pytest.raises(swarm_out.SwarmOutError, match="changed since spec"):
        asyncio.run(swarm_out.dispatch_spec("hive3", "t", "Lib", "document it", "docs say it", execution="native",
                                            returns="document", seen_revision="not-the-revision",
                                            dispatched_from=SID, dispatched_by="agent", plan=pid, wp="W2"))
    assert "W2" not in sp._read_sent(pid) and "W1" in sp._read_sent(pid)
    assert dispatch_plan._INFLIGHT == {}
    raw = _plan(task="document it twice")
    assert _write(raw, pid, log=log)["packages"][1]["task"] == "document it twice"
    assert revision(ws / "Projects" / "Lib")          # the Brain is readable (the refusal was the revision)


# ── P8 ──────────────────────────────────────────────────────────────────────

def test_p8_plan_dispatch_records_plan_and_wp_and_goes_out_unready(host, monkeypatch):
    ws, log = host
    from core.project_agent import revision
    rev = revision(_brain(ws))
    calls = _fake_hive(monkeypatch, "0" * 64)
    doc = _write(_plan())
    pid = doc["plan"]
    # W2 waits for W1, which never went out: W2 goes out anyway
    asyncio.run(swarm_out.dispatch_spec("hive3", "W2 · docs", "Lib", "document it", "docs say it",
                                        execution="native", returns="document", seen_revision=rev,
                                        dispatched_from=SID, dispatched_by="agent", plan=pid, wp="W2"))
    extra = calls["dispatch"][-1]["extra"]
    assert (extra["plan"], extra["wp"], extra["dispatched_from"]) == (pid, "W2", SID)
    assert "parent_run" not in extra and "project" not in extra
    assert sp._read_sent(pid) == {"W2"} and dispatch_plan._INFLIGHT == {}
    # what the plan shows of it
    log.append({"dispatch_id": "so_000000000002", "plan": pid, "wp": "W2", "sent_at": "2026-11-30T08:00:00Z",
                "stage": "running"})
    v = sp.view(sp.load(pid), log, {"runs": log}, now="2026-11-30T08:30:00Z")
    w2 = next(i for i in v["packages"] if i["wp"] == "W2")
    assert w2["state"] == "sent" and w2["early"] == ["W1"] and "W2 running [sent before W1 was done]" in v["text"]
    # a dispatch without a plan carries neither field, as before
    asyncio.run(swarm_out.dispatch_spec("hive3", "t", "Lib", "fix it", "tests pass", execution="native",
                                        returns="commits", seen_revision=rev, dispatched_from=SID, dispatched_by="agent"))
    plain = calls["dispatch"][-1]["extra"]
    assert "plan" not in plain and "wp" not in plain and "parent_run" not in plain


def test_a_plan_and_a_swarm_run_at_once_is_refused(host):
    with pytest.raises(swarm_out.SwarmOutError, match="belongs to one plan"):
        asyncio.run(swarm_out.dispatch_spec("hive3", "t", "Lib", "x", "y", execution="native", returns="answer",
                                            seen_revision="r", dispatched_from=SID, dispatched_by="agent", plan="pl_0123abcd",
                                            parent_run="run_0123456789ab", wp="W1"))
    assert swarm_run.adopted("pl_0123abcd") is None


# ── the review's fixes ──────────────────────────────────────────────────────

def test_a_dispatch_that_ends_any_way_but_maybe_sent_frees_its_mark_unless_a_row_holds_it(host, monkeypatch):
    """A failure that is not a SwarmOutError (an OSError, a cancel) leaves no package stuck
    marked without a row; one that may be running (SwarmOutMaybeSent) keeps its mark."""
    ws, log = host
    doc = _write(_plan())
    pid = doc["plan"]

    async def boom(*a, **k):
        raise OSError("disk")
    monkeypatch.setattr(swarm_out, "_dispatch_spec", boom)
    with pytest.raises(OSError):
        asyncio.run(swarm_out.dispatch_spec("hive3", "t", "Lib", "fix it", "tests pass", execution="native",
                                            returns="commits", seen_revision="r", dispatched_from=SID, dispatched_by="agent",
                                            plan=pid, wp="W1"))
    assert sp._read_sent(pid) == set() and dispatch_plan._INFLIGHT == {}

    async def maybe(*a, **k):
        log.append({"dispatch_id": "so_000000000009", "plan": pid, "wp": "W1"})   # dispatch records it
        raise swarm_out.SwarmOutMaybeSent("no answer in time")
    monkeypatch.setattr(swarm_out, "_dispatch_spec", maybe)
    with pytest.raises(swarm_out.SwarmOutMaybeSent):
        asyncio.run(swarm_out.dispatch_spec("hive3", "t", "Lib", "fix it", "tests pass", execution="native",
                                            returns="commits", seen_revision="r", dispatched_from=SID, dispatched_by="agent",
                                            plan=pid, wp="W1"))
    assert sp._read_sent(pid) == {"W1"}


def test_a_done_plan_without_done_times_stays_listed_for_its_window(host):
    ws, log = host
    doc = _write({"title": "one", "packages": [_plan()["packages"][0]]})
    log.append({"dispatch_id": "so_000000000001", "plan": doc["plan"], "wp": "W1", "stage": "accepted"})
    got = sp.session_views(SID)
    assert [v["plan"] for v in got] == [doc["plan"]] and got[0]["done"] is True


def test_a_package_too_big_for_a_dispatch_is_refused_when_the_plan_is_written(host):
    raw = _plan()
    raw["packages"][0]["acceptance"] = "a" * 2001
    with pytest.raises(sp.PlanRefused, match="acceptance is longer than 2000"):
        _write(raw)


def test_the_plan_of_an_adopted_run_never_fails_the_adoption(host, monkeypatch):
    from routers import swarm_out as routes
    from core import swarm_out_actor, swarm_out_plans
    monkeypatch.delenv("SWARMAI_MODE", raising=False)
    row = {"dispatch_id": "so_000000000001", "plan": "pl_0123abcd", "dispatched_from": "gone"}

    async def run_row(did):
        return row
    monkeypatch.setattr(swarm_out, "run_row", run_row)
    monkeypatch.setattr(swarm_out, "_refresh_soon", lambda: None)
    monkeypatch.setattr(swarm_out_actor, "row_blocker", lambda *a: None)
    monkeypatch.setattr(swarm_out_actor, "adopt_blocker", lambda *a: None)
    monkeypatch.setattr(swarm_out_actor, "adopt", lambda *a: None)
    monkeypatch.setattr(swarm_run, "owner_of", lambda r: "gone")

    def broken(*a):
        raise OSError("owners.json")
    monkeypatch.setattr(swarm_out_plans, "adopt_plan", broken)
    out = asyncio.run(routes.run_adopt("so_000000000001", routes.ActorBody(session=SID, why="gone"),
                                     _as(SID)))
    assert out == {"adopted": True, "from_session": "gone"}


def test_v8_a_plan_is_read_by_its_id_also_once_handed_over(host, monkeypatch):
    """``?plan=<id>`` (design 2026-11-30-plan-dag-in-chat §4.2): the plan's view, [] for
    an id with no plan, 400 for a malformed id or with another parameter; a plan handed
    to another session is still found (``?session=`` of its writer no longer lists it)."""
    from fastapi import HTTPException
    from routers import swarm_out as routes
    monkeypatch.delenv("SWARMAI_MODE", raising=False)
    pid = _write(_plan())["plan"]
    (v,) = asyncio.run(routes.plans(plan=pid))["plans"]
    assert v["plan"] == pid and [p["wp"] for p in v["packages"]] == ["W1", "W2"] and v["owner"] == SID
    assert asyncio.run(routes.plans(plan="pl_deadbeef"))["plans"] == []
    for bad in ({"plan": "../owners"}, {"plan": "pl_XYZ"}, {"plan": pid, "session": SID}, {"plan": pid, "scope": "all"}):
        with pytest.raises(HTTPException) as e:
            asyncio.run(routes.plans(**bad))
        assert e.value.status_code == 400
    swarm_run.set_owner(pid, OTHER, SID, "person", "2026-11-30T11:00:00Z")
    assert asyncio.run(routes.plans(session=SID))["plans"] == []
    (moved,) = asyncio.run(routes.plans(plan=pid))["plans"]
    assert moved["owner"] == OTHER
