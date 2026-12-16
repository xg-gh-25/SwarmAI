"""The one plan format (core/dispatch_plan; design docs/design/2026-11-30-session-dispatch-plan.md
§4.1, §9 invariants P1, P3 and P5).

Questions answered:
- P1: is a package that waits for itself, or a cycle, refused when the plan is written,
  by both doors (a session plan, a lead run's ``child plan``), naming the packages on the
  cycle, while a valid graph passes with its layers?
- P3: do the dispatch counters hold three per package and the plan's total, in-flight
  dispatches included?
- P5: are each package's state, the marks "sent before its upstream" and "upstream closed
  later", and the longest chain computed from the plan, the dispatch rows and their facts
  alone?
"""
from __future__ import annotations

import pytest

from core import dispatch_plan as dp


def _pkg(wp, after=(), **kw):
    return {"wp": wp, "title": f"title {wp}", "task": f"do {wp}", "acceptance": "done",
            "execution": "native", "returns": "commits", **({"after": list(after)} if after else {}), **kw}


def _session(wp, after=(), **kw):
    return _pkg(wp, after, brain="Lib", **kw)


# ── P1: the graph is checked when it is written ─────────────────────────────

def test_p1_self_dependency_and_cycles_are_refused_naming_the_cycle():
    for session, make in ((False, _pkg), (True, _session)):
        with pytest.raises(dp.PlanError, match="W1 itself"):
            dp.validate([make("W1", ["W1"])], session=session)
        loop = [make("W1", ["W3"]), make("W2", ["W1"]), make("W3", ["W2"]), make("W4", ["W3"])]
        with pytest.raises(dp.PlanError) as e:
            dp.validate(loop, session=session)
        msg = str(e.value)
        assert "cycle" in msg and "packages on the cycle: W1, W3, W2" in msg
        assert "W4" not in msg                         # waits on the cycle, is not on it
        ok = dp.validate([make("W1"), make("W2"), make("W6", ["W1"]), make("W8", ["W6", "W2"])],
                         session=session)
        assert dp.layers(ok) == {"W1": 0, "W2": 0, "W6": 1, "W8": 2}


def test_p1_the_lead_runs_plan_door_refuses_a_cycle_too():
    """``child plan`` checks through the same function (core/run_protocol/child_cli)."""
    from core.run_protocol import child_cli
    with pytest.raises(child_cli.ChildError, match="packages on the cycle: W1, W2"):
        child_cli._clean_plan({"children": [_pkg("W1", ["W2"]), _pkg("W2", ["W1"])]})
    assert [c["wp"] for c in child_cli._clean_plan({"children": [_pkg("W1"), _pkg("W2", ["W1"])]})] == ["W1", "W2"]


def test_a_session_package_names_its_brain_and_never_the_lead_runs_worktree():
    with pytest.raises(dp.PlanError, match="brain is required"):
        dp.validate([_pkg("W1")], session=True)
    with pytest.raises(dp.PlanError, match="@worktree"):
        dp.validate([_session("W1", base=["@worktree"])], session=True)
    with pytest.raises(dp.PlanError, match="unknown field"):
        dp.validate([_pkg("W1", brain="Lib")])            # a lead run's packages go under its project


# ── P3: the counters ────────────────────────────────────────────────────────

@pytest.fixture
def flights(monkeypatch):
    monkeypatch.setattr(dp, "_INFLIGHT", {})


def _reserve(rows, wp, again=False, key="pl_0000aaaa", is_open=lambda r: False, **kw):
    dp.reserve(key, wp, rows, belongs=lambda r: r.get("plan") == key, again=again, is_open=is_open, **kw)


def test_p3_three_per_package_and_the_plans_total_in_flight_included(flights):
    rows = [{"plan": "pl_0000aaaa", "wp": "W1"}, {"plan": "pl_0000aaaa", "wp": "W1"}]
    with pytest.raises(dp.CountRefused, match="went out already"):
        _reserve(rows, "W1")                               # a first dispatch of one that went out
    _reserve(rows, "W1", again=True)                       # the third: in flight now
    with pytest.raises(dp.CountRefused, match="being dispatched now"):
        _reserve(rows, "W1", again=True)
    dp.release("pl_0000aaaa", "W1")
    rows.append({"plan": "pl_0000aaaa", "wp": "W1"})       # it went out
    with pytest.raises(dp.CountRefused, match="dispatched 3 times already"):
        _reserve(rows, "W1", again=True)
    with pytest.raises(dp.CountRefused, match="still has an open dispatch"):
        _reserve([{"plan": "pl_0000aaaa", "wp": "W2"}], "W2", again=True, is_open=lambda r: True)
    # a session plan has no total of its own: 60 in the log, two more go out
    log = [{"plan": "pl_0000aaaa", "wp": f"X{i}"} for i in range(60)]
    _reserve(log, "Z1")
    _reserve(log, "Z2")
    # a lead run's total is given (max_plan): 39 in the log and one in flight (another
    # plan's rows do not count)
    log = [{"plan": "pl_0000bbbb", "wp": f"X{i}"} for i in range(39)] + [{"plan": "pl_ffff0000", "wp": "Y"}]
    _reserve(log, "Z1", key="pl_0000bbbb", max_plan=40)
    with pytest.raises(dp.CountRefused, match="has dispatched 40 packages"):
        _reserve(log, "Z2", key="pl_0000bbbb", max_plan=40)
    assert dp.MAX_WP_DISPATCHES == 3


# ── P5: what the plan looks like is computed ────────────────────────────────

T0 = "2026-11-30T08:00:00Z"


def _at(minutes: int) -> str:
    from datetime import datetime, timedelta, timezone
    return (datetime(2026, 11, 30, 8, 0, tzinfo=timezone.utc) + timedelta(minutes=minutes)).strftime(
        "%Y-%m-%dT%H:%M:%SZ")


def test_p5_states_marks_and_longest_chain_are_derived():
    packages = dp.validate([_pkg("W1"), _pkg("W2"), _pkg("W6", ["W1"]), _pkg("W7", ["W2"]),
                            _pkg("W8", ["W6"]), _pkg("W9", ["W2"]), _pkg("W5", ["W1"])])
    rows = [{"dispatch_id": "so_1", "wp": "W1", "sent_at": _at(0)},
            {"dispatch_id": "so_2", "wp": "W2", "sent_at": _at(0)},
            {"dispatch_id": "so_9", "wp": "W9", "sent_at": _at(5)},
            {"dispatch_id": "so_6", "wp": "W6", "sent_at": _at(10)}]
    facts = {"so_1": {"stage": "accepted", "done_at": _at(35)},
             "so_2": {"stage": "closed", "closed_at": _at(20)},
             "so_9": {"stage": "running"},
             "so_6": {"stage": "running"}}
    v = dp.derive(packages, rows, facts, now=_at(82))
    by = {i["wp"]: i for i in v["packages"]}
    assert by["W1"]["state"] == "done" and by["W1"]["seconds"] == 35 * 60 and by["W1"]["layer"] == 0
    assert by["W2"]["state"] == "closed"
    # sent at 08:10, W1 accepted at 08:35: sent before its upstream
    assert by["W6"]["state"] == "sent" and by["W6"]["stage"] == "running" and by["W6"]["early"] == ["W1"]
    assert by["W6"]["closed_later"] == [] and by["W6"]["seconds"] == 72 * 60
    # sent at 08:05, W2 closed at 08:20: both marks
    assert by["W9"]["early"] == ["W2"] and by["W9"]["closed_later"] == ["W2"]
    assert by["W7"]["state"] == "upstream_closed" and by["W7"]["closed_upstream"] == ["W2"]
    assert by["W8"]["state"] == "waiting" and by["W8"]["waits_for"] == ["W6"]
    assert by["W5"]["state"] == "ready" and v["ready"] == ["W5"]
    assert v["layers"] == [["W1", "W2"], ["W6", "W7", "W9", "W5"], ["W8"]]
    assert [c["wp"] for c in v["longest"]["chain"]] == ["W1", "W6", "W8"]
    assert v["longest"]["seconds"] == (35 + 72) * 60 and v["done"] is False
    # the same inputs, the same picture: nothing else is read
    assert dp.derive(packages, rows, facts, now=_at(82)) == v
    text = dp.render_text({**v, "plan": "pl_3f9a1c2e", "title": "Elastic Hive"})
    assert text.splitlines()[0] == "plan pl_3f9a1c2e · Elastic Hive · 7 packages"
    assert "layer 2  W8 waits for W6" in text
    assert "longest chain  W1 35m → W6 1h12m… → W8    elapsed 1h47m" in text
    assert "W6 running [sent before W1 was done]" in text and "ready  W5" in text
    line = dp.summary_line({**v, "title": "Elastic Hive"})
    assert line.startswith("plan Elastic Hive: ") and "W5 ready" in line and "W8 waits for W6" in line


def test_a_package_dispatched_again_is_judged_by_its_latest_dispatch():
    packages = dp.validate([_pkg("W1"), _pkg("W2", ["W1"])])
    rows = [{"dispatch_id": "so_a", "wp": "W1", "sent_at": _at(0)},
            {"dispatch_id": "so_b", "wp": "W1", "sent_at": _at(30)}]
    v = dp.derive(packages, rows, {"so_a": {"stage": "closed", "closed_at": _at(20)},
                                   "so_b": {"stage": "accepted", "done_at": _at(50)}}, now=_at(60))
    by = {i["wp"]: i for i in v["packages"]}
    assert by["W1"]["state"] == "done" and by["W1"]["dispatches"] == 2 and by["W1"]["seconds"] == 20 * 60
    assert by["W2"]["state"] == "ready"


def test_an_upstream_dispatched_again_after_it_was_done_does_not_mark_its_downstream_early():
    packages = dp.validate([_pkg("U"), _pkg("P", ["U"])])
    rows = [{"dispatch_id": "so_u1", "wp": "U", "sent_at": _at(0)},
            {"dispatch_id": "so_p", "wp": "P", "sent_at": _at(10)},
            {"dispatch_id": "so_u2", "wp": "U", "sent_at": _at(20)}]
    facts = {"so_u1": {"stage": "accepted", "done_at": _at(5)}, "so_p": {"stage": "running"},
             "so_u2": {"stage": "running"}}
    p = next(i for i in dp.derive(packages, rows, facts, now=_at(30))["packages"] if i["wp"] == "P")
    assert p["early"] == []


def test_a_package_field_is_capped_where_a_dispatch_refuses_it():
    # Question: is a package's acceptance capped at what dispatch admission takes, so a
    # package that writes into a plan can also be dispatched (not kept, shown ready, then
    # refused at every dispatch)?
    from core import dispatch_plan, task_spec
    assert dispatch_plan.FIELD_CAPS["acceptance"] == task_spec.MAX_ACCEPTANCE_CHARS

