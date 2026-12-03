"""A Swarm Run's children on the Host: who answers for them and what no one may do with
them (design docs/design/2026-10-31-swarm-run.md §5.3, §5.6, §6; impl
docs/design/2026-11-03-swarm-run-impl.md step 2-3; invariants I2, I3, I6).

The lead run is faked at ``core.swarm_run.lead`` (its owner and status as the audit log
would say); the children are dispatch-log rows with ``parent_run``.
"""
from __future__ import annotations

import asyncio
import json

import pytest

from core import dispatch_plan, swarm_out, swarm_out_actor as act, swarm_run
from tests.test_task_spec import ws  # noqa: F401 — the fixture

RUN = "run_0123456789ab"
LEAD = "s-lead01"
DID = "so_cccccccccccc"


@pytest.fixture
def leads(monkeypatch):
    """run_id -> Lead; tests change the owner or status in place."""
    table = {RUN: swarm_run.Lead(RUN, "Lib", LEAD, "active", "build")}
    monkeypatch.setattr(swarm_run, "lead", lambda run_id: table.get(run_id))
    monkeypatch.setattr(dispatch_plan, "_INFLIGHT", {})
    from core import swarm_run_conductor
    monkeypatch.setattr(swarm_run_conductor, "_UNREADABLE_SINCE", {})
    return table


def _child(**kw):
    r = {"dispatch_id": DID, "state": "stopped", "stage": "awaiting", "parent_run": RUN, "wp": "W1",
         "project": "Lib", "dispatched_from": LEAD,
         "result": {"ended": "completed", "provisional": False, "ended_at": "2026-11-03T00:00:00Z"},
         "settle": {"why_not": ["verdict"]},
         "actions": [{"key": "discard"}, {"key": "stop"}],
         "lead_actions": [{"key": "accept", "variant": "child"}, {"key": "rerun"}, {"key": "discard"},
                          {"key": "stop"}]}
    r.update(kw)
    return r


# ── who answers for a child ─────────────────────────────────────────────────

def test_a_child_is_its_lead_runs_current_owners(leads):
    assert swarm_run.owner_of(_child()) == LEAD
    # the lead run was taken over: responsibility follows the run, not the dispatch
    leads[RUN] = swarm_run.Lead(RUN, "Lib", "s-new002", "active", "build")
    assert swarm_run.owner_of(_child()) == "s-new002"
    # a lead run that cannot be read: nobody answers for the child
    leads.clear()
    assert swarm_run.owner_of(_child()) is None
    # an ordinary run: the session that dispatched it
    assert swarm_run.owner_of({"dispatched_from": "s-abc123"}) == "s-abc123"
    assert swarm_run.owner_of({}) is None


def test_commands_on_a_child_follow_the_lead_runs_owner(leads):
    lead, old = act.actor("agent", LEAD, "w"), act.actor("agent", "s-new002", "w")
    assert act.row_blocker(lead, "stop", _child()) is None
    assert "another session answers for this run" in act.row_blocker(old, "stop", _child())
    leads[RUN] = swarm_run.Lead(RUN, "Lib", "s-new002", "active", "build")
    assert act.row_blocker(old, "stop", _child()) is None
    assert "another session answers for this run" in act.row_blocker(lead, "stop", _child())
    leads.clear()
    assert "cannot be read" in act.row_blocker(lead, "stop", _child())


def test_no_one_lands_a_child_and_its_commits_may_still_be_taken_back(leads):
    """I3: return-land and manual-landed are refused on a child, for the person too;
    return-prepare (only into refs/hive) stays the lead run's."""
    person, lead = act.actor("person", None, ""), act.actor("agent", LEAD, "w")
    for who in (person, lead):
        for cmd in ("return_land", "manual_landed"):
            assert "child of Swarm Run" in act.row_blocker(who, cmd, _child()), (who, cmd)
    assert act.row_blocker(lead, "return_prepare", _child()) is None
    # an ordinary run is not affected
    assert act.row_blocker(person, "return_land", _child(parent_run=None)) is None


def test_a_child_is_never_handed_to_the_person(leads, monkeypatch):
    from core import swarm_out_record
    with pytest.raises(swarm_out_record.RecordError, match="child of a Swarm Run"):
        swarm_out_record.ask_person(DID, _child(stage="judging"), LEAD, "keep it?", "fine", "taste")


# ── dispatching a child ─────────────────────────────────────────────────────

def test_only_the_lead_runs_owner_dispatches_its_children_and_at_most_three_times(leads, monkeypatch):
    monkeypatch.setattr(swarm_run, "_open", lambda r: False)       # the earlier ones are closed
    rows = []
    with pytest.raises(swarm_run.ChildRefused, match="only the session that drives"):
        swarm_run.check_child_dispatch(RUN, "W1", "s-other", rows)
    with pytest.raises(swarm_run.ChildRefused, match="work package id"):
        swarm_run.check_child_dispatch(RUN, "W 1", LEAD, rows)
    with pytest.raises(swarm_run.ChildRefused, match="not a pipeline run"):
        swarm_run.check_child_dispatch("run_ffffffffffff", "W1", LEAD, rows)
    # two logged dispatches of W1 and one in flight: a fourth is refused until one ends
    rows = [{"parent_run": RUN, "wp": "W1"}, {"parent_run": RUN, "wp": "W1"}, {"parent_run": RUN, "wp": "W2"}]
    swarm_run.check_child_dispatch(RUN, "W1", LEAD, rows, again=True)
    with pytest.raises(swarm_run.ChildRefused, match="being dispatched now"):
        swarm_run.check_child_dispatch(RUN, "W1", LEAD, rows, again=True)
    swarm_run.release(RUN, "W1")
    rows.append({"parent_run": RUN, "wp": "W1"})                    # it went out
    with pytest.raises(swarm_run.ChildRefused, match="dispatched 3 times"):
        swarm_run.check_child_dispatch(RUN, "W1", LEAD, rows, again=True)
    swarm_run.check_child_dispatch(RUN, "W3", LEAD, rows)          # another package counts alone
    leads[RUN] = swarm_run.Lead(RUN, "Lib", LEAD, "completed", "reflect")
    with pytest.raises(swarm_run.ChildRefused, match="has ended"):
        swarm_run.check_child_dispatch(RUN, "W4", LEAD, rows)


def test_a_package_goes_out_once_unless_dispatched_again_and_the_run_has_a_total(leads, monkeypatch):
    """F: a first dispatch of a package that went out, or is going out, is refused (two
    concurrent calls, or one call naming it twice, send it once); --again needs one that
    went out; the run's dispatches in all are capped, renamed packages included."""
    with pytest.raises(swarm_run.ChildRefused, match="went out already"):
        swarm_run.check_child_dispatch(RUN, "W1", LEAD, [{"parent_run": RUN, "wp": "W1"}])
    swarm_run.check_child_dispatch(RUN, "W1", LEAD, [])
    with pytest.raises(swarm_run.ChildRefused, match="went out already"):
        swarm_run.check_child_dispatch(RUN, "W1", LEAD, [])          # the first is still in flight
    with pytest.raises(swarm_run.ChildRefused, match="never went out"):
        swarm_run.check_child_dispatch(RUN, "W2", LEAD, [], again=True)
    monkeypatch.setattr(swarm_run, "MAX_RUN_DISPATCHES", 3)
    log = [{"parent_run": RUN, "wp": f"X{i}"} for i in range(2)] + [{"parent_run": "run_other", "wp": "Y"}]
    with pytest.raises(swarm_run.ChildRefused, match="has dispatched 3 children"):
        swarm_run.check_child_dispatch(RUN, "X9", LEAD, log)        # 2 logged + W1 in flight


def test_the_dispatch_log_is_counted_under_the_dispatch_lock(leads):
    """D: the log is read while the count's lock is held, so two dispatches of a package
    cannot both count it before either row is written."""
    held = []

    def rows():
        held.append(dispatch_plan._DISPATCH_LOCK.locked())
        return []
    swarm_run.check_child_dispatch(RUN, "W1", LEAD, rows)
    assert held == [True]


def test_packaging_the_freeze_does_not_hold_the_lead_runs_lock(leads, ws, monkeypatch):
    """D: lead() (every permission check, the wake) does not wait while a Brain is packaged."""
    import threading
    from core import brain_sync_host
    started, go = threading.Event(), threading.Event()

    def slow(*a):
        started.set()
        go.wait(5)
        return b"pkg", "d" * 64, 1
    from core import swarm_out_model
    monkeypatch.setattr(brain_sync_host, "_package", slow)
    monkeypatch.setattr(swarm_out_model, "host_model", lambda: "m")
    monkeypatch.setattr(swarm_out, "_state_dir", lambda: ws / "state" / "swarm-out")
    t = threading.Thread(target=swarm_run.freeze, args=(ws, RUN, "Lib", "rev"))
    t.start()
    try:
        assert started.wait(5)
        got = swarm_run._LOCK.acquire(timeout=1)
        assert got
        swarm_run._LOCK.release()
    finally:
        go.set()
        t.join(5)
    assert swarm_run.frozen(RUN)["digest"] == "d" * 64


def test_a_child_dispatch_is_recorded_with_its_lead_run_and_package(leads, ws, monkeypatch):  # noqa: F811
    """I1: a child's dispatch record is the standard one plus parent_run, wp, project."""
    from core.project_agent import revision
    from tests.test_task_spec import _brain, _fake_hive
    rev = revision(_brain(ws))
    calls = _fake_hive(monkeypatch, "0" * 64)
    monkeypatch.setattr(swarm_out, "_read_log", lambda: [])
    asyncio.run(swarm_out.dispatch_spec("hive3", "t", "Lib", "fix it", "tests pass", execution="native",
                                        returns="commits", seen_revision=rev, dispatched_from=LEAD, dispatched_by="agent",
                                        parent_run=RUN, wp="W1"))
    extra = calls["dispatch"][-1]["extra"]
    assert (extra["parent_run"], extra["wp"], extra["project"], extra["dispatched_from"]) == (RUN, "W1", "Lib", LEAD)
    assert dispatch_plan._INFLIGHT == {}                                  # released when it ended
    with pytest.raises(swarm_out.SwarmOutError, match="only the session that drives"):
        asyncio.run(swarm_out.dispatch_spec("hive3", "t", "Lib", "fix it", "tests pass", execution="native",
                                            returns="commits", seen_revision=rev, dispatched_from="s-other", dispatched_by="agent",
                                            parent_run=RUN, wp="W1"))
    leads[RUN] = swarm_run.Lead(RUN, "Other", LEAD, "active", "build")
    with pytest.raises(swarm_out.SwarmOutError, match="its children go under that Brain"):
        asyncio.run(swarm_out.dispatch_spec("hive3", "t", "Lib", "fix it", "tests pass", execution="native",
                                            returns="commits", seen_revision=rev, dispatched_from=LEAD, dispatched_by="agent",
                                            parent_run=RUN, wp="W1"))
    assert dispatch_plan._INFLIGHT == {}


# ── following and waking a child ────────────────────────────────────────────

def test_the_lead_runs_owner_is_woken_for_its_children(leads, monkeypatch):
    from core import swarm_out_record, swarm_out_wake
    monkeypatch.setattr(swarm_out_record, "owner_alive", lambda r: True)
    monkeypatch.setattr(swarm_out_record, "actionable", lambda r, asks: True)
    data = {"runs": [_child(), _child(dispatch_id="so_dddddddddddd", parent_run=None,
                                      dispatched_from="s-abc123")], "asks": []}
    assert swarm_out_wake.candidates(data) == {LEAD: [DID], "s-abc123": ["so_dddddddddddd"]}
    leads[RUN] = swarm_run.Lead(RUN, "Lib", "s-new002", "active", "build")
    assert swarm_out_wake.candidates(data)["s-new002"] == [DID]


def test_the_lead_run_is_read_from_its_audit_log_and_follows_a_takeover(tmp_path, monkeypatch):
    """``swarm_run.lead`` on a real v1 run: the creator owns it, a logged takeover moves
    it, and the read is cached until the log changes."""
    from tests.pipeline_v1_rig import PROJECT, SESSION, Rig
    rig = Rig(tmp_path, monkeypatch, profile="direct")
    rig.create()
    monkeypatch.setattr(swarm_run, "_CACHE", {})
    found = swarm_run.lead(rig.run_id)
    assert (found.project, found.owner, found.status, found.ended) == (PROJECT, SESSION, "active", False)
    assert swarm_run.lead(rig.run_id) is found                          # cached: the log did not change
    assert rig.engine().transfer_owner("bbbbbbbb-1111-2222-3333-444444444444", reason="takeover") is True
    assert swarm_run.lead(rig.run_id).owner == "bbbbbbbb-1111-2222-3333-444444444444"
    assert swarm_run.lead("run_ffffffffffff") is None and swarm_run.lead("../x") is None


# ── a child's outcome: handled by its Swarm Run (§5.7, I10, I12) ────────────

from tests.test_swarm_out_settle import A, K, env, _row as _srow, _with_bundle, _code_state  # noqa: E402,F401
from core import swarm_out_settle as st  # noqa: E402

SDID = "so_aaaaaaaaaaaa"
ENDED = "2026-10-30T10:00:00Z"


def _schild(returns="commits", **kw):
    return _srow(returns, parent_run=RUN, wp="W1", dispatched_from=LEAD, **kw)


def test_the_person_is_not_offered_taking_or_correcting_a_child_and_the_lead_run_is(leads, env):
    rows, _ = env
    # a child that brought commits back (one that brought none has nothing to land:
    # stopped · nothing_to_land, core/swarm_out_settle)
    rows[SDID] = _with_bundle(_schild())
    d = st.derive(_with_bundle(_schild()), K(True))
    assert d["stage"] == "awaiting" and A(d) == ["open_session", "discard"]
    assert [a["key"] + (":" + a["variant"] if a.get("variant") else "") for a in d["lead_actions"]] == \
        ["accept:child", "rerun", "open_session", "discard"]
    row = {**_with_bundle(_schild()), **d}
    person, lead = act.actor("person", None, ""), act.actor("agent", LEAD, "w")
    assert "lead run takes or corrects it" in act.row_blocker(person, "accept", row, ENDED)
    assert "lead run takes or corrects it" in act.row_blocker(person, "rerun", row)
    assert act.row_blocker(person, "discard", row) is None
    assert act.row_blocker(lead, "accept", row, ENDED) is None
    assert act.row_blocker(lead, "rerun", row) is None
    # an ordinary commits run is unchanged: the person is offered no accept until it lands
    plain = st.derive(_srow("commits"), K(True))
    assert "lead_actions" not in plain


def test_taking_a_child_needs_its_commits_here_and_then_settles_it_as_handled(leads, env, monkeypatch):
    rows, returns = env
    rows[SDID] = _with_bundle(_schild())
    monkeypatch.setattr(act, "commits_here", lambda d, res: False)
    monkeypatch.setattr(st, "_brought_commits", lambda d: True)
    with pytest.raises(st.SettleError, match="take them back first"):
        st.set_verdict(SDID, "pass", "W1 is what the run needs", ENDED)
    monkeypatch.setattr(act, "commits_here", lambda d, res: True)
    with pytest.raises(st.SettleError, match="result changed"):
        st.set_verdict(SDID, "pass", "W1", "2026-10-29T00:00:00Z")
    assert st.set_verdict(SDID, "pass", "W1 is what the run needs", ENDED) == {"handled": True}
    rec = st.load(SDID)
    assert rec["handled"]["by"] == "lead" and st.closed_state(rec) == "accepted"
    d = st.derive(_with_bundle(_schild()), K(True))          # its commits never land here
    assert (d["stage"], d["why"], d["verdict"], d["why_not"]) == ("accepted", "swarm_run", "handled", [])
    assert d["settles"]
    tell = st.annotate([_with_bundle(_schild())])
    assert st.load(SDID)["settled"]["outcome"] == "handled" and len(tell) == 1
    # an ordinary run cannot be handled
    rows[SDID] = _srow("answer")
    with pytest.raises(st.SettleError, match="only a Swarm Run's child"):
        st.set_handled(SDID, "x", ENDED)


def test_the_children_of_an_ended_lead_run_are_stopped_and_handled(leads, env, monkeypatch):
    from core import swarm_run_conductor
    rows, _ = env
    rows[SDID] = _schild(state="running")
    rows["so_bbbbbbbbbbbb"] = _schild(dispatch_id="so_bbbbbbbbbbbb")
    stopped = []

    async def stop(did):
        stopped.append(did)
        return {"stopped": True}
    monkeypatch.setattr(swarm_out, "stop_turn", stop)
    data = {"runs": list(rows.values())}
    assert asyncio.run(swarm_run_conductor.end_children(data)) == []          # the run is still going
    leads[RUN] = swarm_run.Lead(RUN, "Lib", LEAD, "completed", "reflect")
    assert sorted(asyncio.run(swarm_run_conductor.end_children(data))) == ["so_aaaaaaaaaaaa", "so_bbbbbbbbbbbb"]
    assert stopped == [SDID]                                                    # only the running one
    assert st.load(SDID)["handled"]["by"] == "run_end"
    assert asyncio.run(swarm_run_conductor.end_children(data)) == []          # once


# ── the freeze: one Brain, one definition, one model per Swarm Run (§5.1, I7, I15) ──

def _child_dispatch(rev, **kw):
    return asyncio.run(swarm_out.dispatch_spec("hive3", "t", "Lib", "fix it", "tests pass", execution="native",
                                               returns="commits", seen_revision=rev, dispatched_from=LEAD, dispatched_by="agent",
                                               parent_run=RUN, **kw))


def test_every_child_gets_the_brain_and_model_frozen_at_the_first(leads, ws, monkeypatch):
    from core import swarm_out_model
    from core.project_agent import revision
    from tests.test_task_spec import _brain, _fake_hive
    b = _brain(ws)
    rev = revision(b)
    calls = _fake_hive(monkeypatch, "0" * 64)
    monkeypatch.setattr(swarm_out, "_read_log", lambda: [])
    monkeypatch.setattr(swarm_out_model, "host_model", lambda: "model-a")
    first = _child_dispatch(rev, wp="W1")
    assert first["frozen"]["revision"] == rev and first["frozen"]["model"] == "model-a"
    pkg = calls["packages"][-1]
    assert pkg is not None and pkg[1] == first["frozen"]["digest"]
    # the host learns more and changes its model: the next child still gets the frozen ones
    (b / "2-understanding" / "PRODUCT.md").write_text("# PRODUCT\nlearned since\n")
    monkeypatch.setattr(swarm_out_model, "host_model", lambda: "model-b")
    second = _child_dispatch(rev, wp="W2")
    assert calls["packages"][-1] == pkg and second["frozen"]["digest"] == first["frozen"]["digest"]
    assert calls["dispatch"][-1]["model"] == "model-a"
    # the Project Agent changed during the run: a child is refused, not sent on another one
    (b / "project-agent.yaml").write_text((b / "project-agent.yaml").read_text() + "\n# changed\n")
    with pytest.raises(swarm_out.SwarmOutError, match="changed during Swarm Run"):
        _child_dispatch(revision(b), wp="W3")


def test_another_version_of_a_frozen_brain_is_not_put_where_the_run_uses_it(leads, ws, monkeypatch):
    from core.project_agent import revision
    from tests.test_task_spec import _brain, _fake_hive
    b = _brain(ws)
    rev = revision(b)
    _fake_hive(monkeypatch, "0" * 64)
    monkeypatch.setattr(swarm_out, "_read_log", lambda: [])
    _child_dispatch(rev, wp="W1")
    log = [{"dispatch_id": DID, "parent_run": RUN, "wp": "W1", "project": "Lib", "hive_id": "i1"}]
    monkeypatch.setattr(swarm_out, "_read_log", lambda: log)
    (b / "2-understanding" / "PRODUCT.md").write_text("# PRODUCT\nanother version\n")
    plain = dict(execution="native", returns="commits", seen_revision=rev, dispatched_from="s-abc123",
                 dispatched_by="agent")
    with pytest.raises(swarm_out.SwarmOutError, match="holds Lib for a running Swarm Run"):
        asyncio.run(swarm_out.dispatch_spec("hive3", "t", "Lib", "x", "y", **plain))
    # the run's own children may go there, and once it has ended anyone may
    _child_dispatch(rev, wp="W2")
    leads[RUN] = swarm_run.Lead(RUN, "Lib", LEAD, "completed", "reflect")
    asyncio.run(swarm_out.dispatch_spec("hive3", "t", "Lib", "x", "y", **plain))
    # pick_hive leaves the held Hives out, and says so when nothing else is left
    hives = [{"id": "i1", "name": "a", "status": "running", "reachable": True, "saturated": False,
              "streaming": 0, "capable": True},
             {"id": "i2", "name": "b", "status": "running", "reachable": True, "saturated": False,
              "streaming": 3, "capable": True}]
    assert swarm_out.pick_hive(hives, exclude=frozenset({"i1"}))[0] == "b"
    with pytest.raises(swarm_out.SwarmOutError, match="holds this Brain"):
        swarm_out.pick_hive(hives, exclude=frozenset({"i1", "i2"}))


def test_an_ended_runs_freeze_is_dropped(leads, env, monkeypatch, tmp_path):
    from core import swarm_run_conductor
    d = swarm_run._freeze_dir(RUN)
    d.mkdir(parents=True)
    (d / "freeze.json").write_text('{"brain": "Lib", "digest": "x", "revision": "r"}')
    rows, _ = env
    rows[SDID] = _schild(state="stopped")
    leads[RUN] = swarm_run.Lead(RUN, "Lib", LEAD, "abandoned", "build")
    asyncio.run(swarm_run_conductor.end_children({"runs": list(rows.values())}))
    assert swarm_run.frozen(RUN) is None and not d.exists()


# ── the lead run's wake and the host's own messages (§5.5, §5.10, I9, I13) ──

def test_a_lead_run_is_woken_with_the_swarm_run_marker(leads, monkeypatch, tmp_path):
    from core import session_pending, swarm_out_record, swarm_out_wake as wake
    from tests.test_hive_run_funnel import _Router
    monkeypatch.setattr(swarm_out, "_state_dir", lambda: tmp_path)
    monkeypatch.setattr(swarm_out_record, "owner_alive", lambda r: True)
    child = {"dispatch_id": DID, "parent_run": RUN, "wp": "W1", "dispatched_from": LEAD, "stage": "awaiting",
             "state": "idle", "session_id": "hs1", "title": "W1 · parser", "settle": {"why_not": ["verdict"]}}
    data = {"runs": [child], "asks": [], "answered": []}
    monkeypatch.setattr(swarm_out, "snapshot", lambda: data)

    async def none(sid):
        return 0
    monkeypatch.setattr(session_pending, "count_pending", none)
    router = _Router()
    assert asyncio.run(wake.wake_sessions(router)) == [LEAD]
    assert router.sent[-1]["user_message"].startswith(wake.RUN_MARKER)
    assert router.sent[-1]["input_origin"] == "system"
    # an ordinary run's session gets the Swarm Out wake
    data["runs"] = [{**child, "dispatch_id": "so_dddddddddddd", "parent_run": None, "dispatched_from": "s-abc123"}]
    asyncio.run(wake.wake_sessions(router))
    assert router.sent[-1]["user_message"].startswith(wake.MARKER)
    # M: both at once, a child and a run of its own: one wake that says both
    data["runs"] = [{**child, "dispatch_id": "so_eeeeeeeeeeee"},
                    {**child, "dispatch_id": "so_ffffffffffff", "parent_run": None}]
    asyncio.run(wake.wake_sessions(router))
    text = router.sent[-1]["user_message"]
    assert text.startswith(wake.RUN_MARKER) and "Runs you dispatched yourself" in text


def test_a_message_the_host_sent_is_never_counted_as_the_persons():
    from core import hive_records, swarm_out_results
    rows = [{"id": "u1", "role": "user", "content": "the task"},
            {"id": "u2", "role": "user", "content": "fix the edge case", "metadata": {"origin": "host"}},
            {"id": "u3", "role": "user", "content": "a word from the person"}]
    projected = json.loads(hive_records.turn_projection(rows).decode())
    kept = {r["id"]: r.get("metadata") for r in projected["rows"]}
    assert kept["u2"] == {"origin": "host"} and kept["u1"] is None
    s = swarm_out_results.summarize(rows)
    assert s["work"]["human"]["said"] == 1 and s["work"]["host_said"] == 1


def test_an_agents_correction_goes_to_the_hive_as_the_hosts(monkeypatch):
    sent = {}

    class _Stream:
        status_code = 200

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def aiter_lines(self):
            yield 'data: {"type": "session_start", "sessionId": "hs1"}'

    class _Client:
        def stream(self, method, url, json=None, timeout=None):
            sent.update(json)
            return _Stream()
    asyncio.run(swarm_out._start_session(_Client(), "fix it", session_id="hs1", origin="host"))
    assert sent["origin"] == "host"
    sent.clear()
    asyncio.run(swarm_out._start_session(_Client(), "fix it", session_id="hs1"))
    assert "origin" not in sent
    from schemas.message import ChatRequest
    assert ChatRequest(agent_id="default", message="x", origin="host").origin == "host"
    assert ChatRequest(agent_id="default", message="x").origin is None
    with pytest.raises(Exception):
        ChatRequest(agent_id="default", message="x", origin="person")   # the person is never claimed


def test_a_hosts_user_row_is_marked_and_a_persons_is_not():
    from core.session_router import user_row_metadata
    assert user_row_metadata("c1", "host") == {"client_id": "c1", "origin": "host"}
    assert user_row_metadata(None, "host") == {"origin": "host"}
    assert user_row_metadata("c1", "person") == {"client_id": "c1"}
    assert user_row_metadata(None, "system") is None


# ── the first review's fixes: the person's path, the spec, a lead run that ended ──

def _client(monkeypatch, row):
    """The routes as the person calls them from the App."""
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from routers import swarm_out as route
    from tests.caller_helpers import with_caller

    async def run_row(did):
        return row if did == row["dispatch_id"] else None
    monkeypatch.setattr(swarm_out, "run_row", run_row)
    monkeypatch.setattr(route, "_require_desktop", lambda: None)
    app = FastAPI()
    with_caller(app)
    app.include_router(route.router, prefix="/api/swarm-out")
    return TestClient(app)


def test_the_person_cannot_land_take_or_correct_a_child_through_the_routes(leads, monkeypatch):
    """A: the routes apply the child refusals to the person too (not only to agents)."""
    c = _client(monkeypatch, _child())
    for path, body in (("return/land", {"url": "https://github.com/acme/r.git", "key": "k1", "tip": "a" * 40}),
                       ("manual-landed", {}), ("verdict", {"value": "pass", "ended_at": "2026-11-03T00:00:00Z"}),
                       ("rerun", {"text": "again"})):
        r = c.post(f"/api/swarm-out/runs/{DID}/{path}", json=body)
        assert r.status_code == 403 and "child of Swarm Run" in r.json()["detail"], (path, r.text)


def test_spec_hands_a_childs_run_to_admission(monkeypatch):
    """B: /spec takes parent_run and gives it to task_spec.build (a child's base may be off
    this machine's branch); /dispatch then checks the run and the session."""
    from core import task_spec
    seen = {}

    def build(*a, **kw):
        seen.update(kw)
        raise task_spec.SpecError("stop here")
    monkeypatch.setattr(task_spec, "build", build)
    c = _client(monkeypatch, _child())
    r = c.post("/api/swarm-out/spec", json={"brain": "Lib", "task": "t", "parent_run": RUN, "base": ["main"]})
    assert r.status_code == 400 and seen["parent_run"] == RUN and seen["base"] == ["main"]
    with pytest.raises(task_spec.SpecError, match="at most 300"):
        task_spec._bases(["repo=" + "x" * 400])


def test_after_its_run_ended_the_lead_session_no_longer_takes_corrects_or_takes_back_a_child(leads):
    """E: an ended run's children are closed by the Conductor, not taken into a run that
    has its delivery; stopping or discarding one stays possible."""
    lead = act.actor("agent", LEAD, "w")
    row = _child(lead_actions=[{"key": "accept", "variant": "child"}, {"key": "rerun"},
                               {"key": "stop"}, {"key": "discard"}])
    assert act.row_blocker(lead, "rerun", row) is None
    leads[RUN] = swarm_run.Lead(RUN, "Lib", LEAD, "abandoned", "build")
    for cmd in ("accept", "rerun", "return_prepare"):
        assert "has ended" in act.row_blocker(lead, cmd, row, "2026-11-03T00:00:00Z"), cmd
    assert act.row_blocker(lead, "stop", row) is None


def test_the_wake_leaves_out_an_ended_runs_children_and_says_both_when_both_changed(leads, monkeypatch):
    from core import swarm_out_record, swarm_out_wake as wake
    monkeypatch.setattr(swarm_out_record, "owner_alive", lambda r: True)
    monkeypatch.setattr(swarm_out_record, "actionable", lambda r, asks: True)
    kid, mine = _child(), {"dispatch_id": "so_dddddddddddd", "dispatched_from": LEAD, "stage": "awaiting"}
    assert wake.candidates({"runs": [kid, mine]}) == {LEAD: [DID, "so_dddddddddddd"]}
    leads[RUN] = swarm_run.Lead(RUN, "Lib", LEAD, "completed", "reflect")
    assert wake.candidates({"runs": [kid, mine]}) == {LEAD: ["so_dddddddddddd"]}
    assert wake.MIXED_WAKE_TEXT.startswith(wake.RUN_MARKER) and "swarm_out accept" in wake.MIXED_WAKE_TEXT


def test_a_child_closed_by_its_runs_end_settles_though_a_wait_stays_open(leads, env):
    """E: like a discard, a wait left open on its Hive does not keep it from settling;
    one its lead run took still settles only once stopped."""
    rows, _ = env
    rows[SDID] = _schild(state="waiting")
    st.set_handled(SDID, "its run ended", None, by="run_end")
    d = st.derive(_schild(state="waiting"), K(True))
    assert d["why_not"] == [] and d["settles"] is True
    st._update(SDID, lambda rec: rec["handled"].update(by="lead"))
    assert st.derive(_schild(state="waiting"), K(True))["settles"] is False


def test_the_conductor_does_not_close_a_child_whose_hive_does_not_answer(leads, env, monkeypatch):
    """E: state unknown (a turn may still be going) waits for a refresh that knows it;
    a waiting child is stopped, then handled."""
    from core import swarm_run_conductor
    rows, _ = env
    rows[SDID] = _schild(state="unknown")
    rows["so_bbbbbbbbbbbb"] = _schild(dispatch_id="so_bbbbbbbbbbbb", state="waiting")
    stopped = []

    async def stop(did):
        stopped.append(did)
        return {"stopped": True}
    monkeypatch.setattr(swarm_out, "stop_turn", stop)
    leads[RUN] = swarm_run.Lead(RUN, "Lib", LEAD, "completed", "reflect")
    assert asyncio.run(swarm_run_conductor.end_children({"runs": list(rows.values())})) == ["so_bbbbbbbbbbbb"]
    assert stopped == ["so_bbbbbbbbbbbb"] and not st.load(SDID).get("handled_at")


def test_a_child_is_the_persons_only_for_a_wait_of_theirs_whether_its_lead_lives_or_not(leads, monkeypatch):
    """K: a child never falls back to the older rules (None: "the person's") when its
    lead session is gone."""
    from core import approval_class, swarm_out_record
    monkeypatch.setattr(swarm_out_record, "owner_alive", lambda r: False)
    row = _child(session_id="hs1")
    assert swarm_out_record.needs_person(row, []) is False
    assert swarm_out_record.needs_person({"dispatch_id": "so_dddddddddddd", "dispatched_from": "s-x"}, []) is None
    person_class = next(c for c in ("person", "human", "secret") if c not in approval_class.HOST_CLASSES)
    assert swarm_out_record.needs_person(row, [{"session_id": "hs1", "approval_class": person_class}]) is True


# ── the second review's fixes (impl §5: P, R, S, T, V, W) ───────────────────

def test_release_never_waits_for_a_count_reading_the_log(leads):
    """P: release (on the event loop) does not take the lock held while the log is read."""
    import threading
    swarm_run.check_child_dispatch(RUN, "W1", LEAD, [])
    reading, go, done = threading.Event(), threading.Event(), threading.Event()

    def slow_log():
        reading.set()
        go.wait(5)
        return []
    t = threading.Thread(target=lambda: (swarm_run.check_child_dispatch(RUN, "W2", LEAD, slow_log), done.set()))
    t.start()
    try:
        assert reading.wait(5)
        r = threading.Thread(target=swarm_run.release, args=(RUN, "W1"))
        r.start()
        r.join(1)
        assert not r.is_alive()                       # it did not wait for the log read
    finally:
        go.set()
        t.join(5)
    assert done.is_set() and dispatch_plan._INFLIGHT == {(RUN, "W2"): 1}


def test_again_is_refused_while_the_package_has_an_open_child(leads, env):
    """T: the daemon agrees with the CLI: no second open child of one package."""
    rows, _ = env
    rows[SDID] = _schild()
    log = [{"dispatch_id": SDID, "parent_run": RUN, "wp": "W1"}]
    with pytest.raises(swarm_run.ChildRefused, match="still has an open child"):
        swarm_run.check_child_dispatch(RUN, "W1", LEAD, log, again=True)
    st.set_handled(SDID, "taken", None, by="run_end")
    swarm_run.check_child_dispatch(RUN, "W1", LEAD, log, again=True)


def test_the_persons_refusal_reads_the_log_when_the_snapshot_lacks_the_row(leads, monkeypatch):
    """R: a child missing from the runs snapshot is still a child for the person."""
    c = _client(monkeypatch, {"dispatch_id": "so_000000000000"})
    monkeypatch.setattr(swarm_out, "_log_row_of", lambda did: _child() if did == DID else {})
    r = c.post(f"/api/swarm-out/runs/{DID}/manual-landed", json={})
    assert r.status_code == 403 and "child of Swarm Run" in r.json()["detail"]


def test_a_child_whose_hive_named_no_session_is_handled_with_nothing_to_stop(leads, env, monkeypatch):
    """S: unknown because its Hive named no session for it: closed by the run's end."""
    from core import swarm_run_conductor
    rows, _ = env
    rows[SDID] = _schild(state="unknown", state_reason="no_session_id")
    stopped = []

    async def stop(did):
        stopped.append(did)
    monkeypatch.setattr(swarm_out, "stop_turn", stop)
    leads[RUN] = swarm_run.Lead(RUN, "Lib", LEAD, "completed", "reflect")
    assert asyncio.run(swarm_run_conductor.end_children({"runs": list(rows.values())})) == [SDID]
    assert stopped == [] and st.load(SDID)["handled"]["by"] == "run_end"


def test_a_child_whose_lead_run_cannot_be_read_is_never_handed_to_the_person(leads, monkeypatch):
    """Execution is the agents': a child nobody can command is the Conductor's to close,
    not the person's to clean up (XG 2026-11-03)."""
    from core import swarm_out_record
    monkeypatch.setattr(swarm_out_record, "owner_alive", lambda r: False)
    leads.clear()
    assert swarm_out_record.needs_person(_child(), []) is False


def test_the_children_of_a_lead_run_that_stays_unreadable_are_closed(leads, env, monkeypatch):
    """A lead run whose log is gone or damaged for ORPHAN_AFTER_S: its children are
    stopped and handled; a read that fails once does not close them."""
    from core import swarm_run_conductor as cond
    rows, _ = env
    rows[SDID] = _schild(state="running")
    data = {"runs": list(rows.values())}
    leads.clear()
    assert cond._children_to_close(data, now=1000.0)[0] == []                 # first seen unreadable
    assert cond._children_to_close(data, now=1000.0 + cond.ORPHAN_AFTER_S - 1)[0] == []
    leads[RUN] = swarm_run.Lead(RUN, "Lib", LEAD, "active", "build")
    assert cond._children_to_close(data, now=1000.0 + cond.ORPHAN_AFTER_S + 1)[0] == []  # read again: forgotten
    leads.clear()
    assert cond._children_to_close(data, now=2000.0)[0] == []                 # counted from now, not 1000
    rows_, _, closed = cond._children_to_close(data, now=2000.0 + cond.ORPHAN_AFTER_S)
    assert [r["dispatch_id"] for r in rows_] == [SDID] and closed == {RUN: "orphaned"}
    stopped = []

    async def stop(did):
        stopped.append(did)
    monkeypatch.setattr(swarm_out, "stop_turn", stop)
    monkeypatch.setattr(cond, "ORPHAN_AFTER_S", 0.0)
    assert asyncio.run(cond.end_children(data)) == [SDID] and stopped == [SDID]
    assert "can no longer be read" in st.load(SDID)["handled"]["note"]


def test_a_child_its_run_closed_is_stopped_again_when_it_runs_again(leads, env, monkeypatch):
    """An answer sent before the run ended and taken afterwards resumes a turn: the
    Conductor stops it again, so it settles; nobody is asked to discard it."""
    from core import swarm_run_conductor as cond
    rows, _ = env
    rows[SDID] = _schild(state="stopped")
    leads[RUN] = swarm_run.Lead(RUN, "Lib", LEAD, "completed", "reflect")
    stopped = []

    async def stop(did):
        stopped.append(did)
    monkeypatch.setattr(swarm_out, "stop_turn", stop)
    assert asyncio.run(cond.end_children({"runs": [rows[SDID]]})) == [SDID] and stopped == []
    resumed = _schild(state="running", state_reason="answer_sent")
    assert asyncio.run(cond.end_children({"runs": [resumed]})) == [] and stopped == [SDID]
    asyncio.run(cond.end_children({"runs": [_schild(state="stopped")]}))
    assert stopped == [SDID]                                                  # stopped: left alone


def test_the_freeze_lock_of_an_ended_run_stays(leads, ws, monkeypatch):
    """V: dropping a freeze keeps the run's lock: a freeze still being made holds it."""
    from core import brain_sync_host, swarm_out_model
    monkeypatch.setattr(brain_sync_host, "_package", lambda *a: (b"p", "e" * 64, 1))
    monkeypatch.setattr(swarm_out_model, "host_model", lambda: "m")
    monkeypatch.setattr(swarm_out, "_state_dir", lambda: ws / "state" / "swarm-out")
    swarm_run.freeze(ws, RUN, "Lib", "rev")
    lock = swarm_run._FREEZE_LOCKS[RUN]
    swarm_run.drop_freeze(RUN)
    assert swarm_run._FREEZE_LOCKS.get(RUN) is lock and swarm_run.frozen(RUN) is None


def test_a_spec_for_a_child_does_not_let_another_session_or_a_fake_run_dispatch(leads, ws, monkeypatch):
    """W: /spec takes parent_run for admission only; /dispatch rechecks run and session."""
    from core.project_agent import revision
    from tests.test_task_spec import _brain, _fake_hive
    b = _brain(ws)
    _fake_hive(monkeypatch, "0" * 64)
    monkeypatch.setattr(swarm_out, "_read_log", lambda: [])
    c = _client(monkeypatch, _child())
    spec = c.post("/api/swarm-out/spec", json={"brain": "Lib", "task": "fix it", "acceptance": "tests pass",
                                                "execution": "native", "returns": "commits", "parent_run": RUN})
    assert spec.status_code == 200, spec.text
    body = {"brain": "Lib", "title": "W1 · x", "task": "fix it", "acceptance": "tests pass", "execution": "native",
            "returns": "commits", "revision": revision(b), "hive": "hive3", "wp": "W1"}
    for over, word in (({"session": "s-other", "parent_run": RUN}, "only the session that drives"),
                       ({"session": LEAD, "parent_run": "run_ffffffffffff"}, "not a pipeline run")):
        r = c.post("/api/swarm-out/dispatch", json={**body, **over})
        assert r.status_code == 400 and word in r.json()["detail"], r.text
    leads[RUN] = swarm_run.Lead(RUN, "Lib", LEAD, "abandoned", "build")
    r = c.post("/api/swarm-out/dispatch", json={**body, "session": LEAD, "parent_run": RUN})
    assert r.status_code == 400 and "has ended" in r.json()["detail"]
