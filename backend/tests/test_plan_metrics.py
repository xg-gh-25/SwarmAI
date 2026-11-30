"""scripts.plan_metrics: the four measures of the session dispatch plan (design
docs/design/2026-11-30-session-dispatch-plan.md §14.3), on a fixture dispatch log, plans
and settle records in a scratch data directory.

Questions answered:
- of the sessions with two or more ordinary dispatches, what share used a plan (a lead
  run's children and a single dispatch do not count; ``--days`` narrows the window)?
- how many plan packages are marked sent before their upstream and upstream closed later
  (the marks ``dispatch_plan.derive`` sets)?
- how long from the last upstream done to the package's dispatch (median, max; a
  correction sent later is not the wait, an early package has none)?
- each plan's wall-clock time (first dispatch to last acceptance, or to now while open)
  and its longest chain's time?
- is nothing written: no file changes, and no state directory is created when none exists?
"""
from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from scripts import plan_metrics

NOW = "2026-11-29T20:00:00Z"
PA, PB, PC, PD = "pl_0000000a", "pl_0000000b", "pl_0000000c", "pl_0000000d"


def _pkg(wp, after=(), returns="commits"):
    return {"wp": wp, "title": f"{wp} work", "brain": "Lib", "task": f"do {wp}", "acceptance": "tests pass",
            "execution": "native", "returns": returns, **({"after": list(after)} if after else {})}


def _row(n, sent_at, session, **extra):
    return {"dispatch_id": f"so_{n:012x}", "sent_at": sent_at, "dispatched_from": session, **extra}


def _settle(state, did, rec):
    p = state / "settle" / f"{did}.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(rec), encoding="utf-8")


def _passed(at):
    return {"settled": {"at": at, "outcome": "passed"}}


@pytest.fixture
def data(tmp_path, monkeypatch):
    """Plan A (session s-one): W1; W2 and W4 after W1; W3 after W2 (sent early), W4 sent
    again later; W5 after W1 and W2; all done. Plan C: written ten days ago, nothing sent. Plan B (session s-two): W1 discarded, W2 after W1 sent before it
    and still running; W0 done, W3 after W0 and W1 sent once W0 was done (early all the same:
    W1 was never accepted). Plan D (s-one): W1 done, W2 after it sent, then W1 sent
    again and still running; W3 after W0, whose acceptance time does not read. s-three: two dispatches, no plan; s-four: one; a lead run's two
    children."""
    root = tmp_path / "data"
    state = root / "state" / "swarm-out"
    (state / "plans").mkdir(parents=True)
    monkeypatch.setenv("SWARM_DATA_DIR", str(root))
    rows = [
        _row(14, "2026-11-29T08:55:00Z", "s-two", plan=PB, wp="W0"),
        _row(1, "2026-11-29T09:00:00Z", "s-two", plan=PB, wp="W1"),
        _row(2, "2026-11-29T09:10:00Z", "s-two", plan=PB, wp="W2"),
        _row(15, "2026-11-29T09:30:00Z", "s-two", plan=PB, wp="W3"),
        _row(3, "2026-11-29T10:00:00Z", "s-one", plan=PA, wp="W1"),
        _row(4, "2026-11-29T10:40:00Z", "s-one", plan=PA, wp="W4"),
        _row(5, "2026-11-29T10:45:00Z", "s-one", plan=PA, wp="W2"),
        _row(6, "2026-11-29T11:00:00Z", "s-one", plan=PA, wp="W3"),
        _row(7, "2026-11-29T13:00:00Z", "s-one", plan=PA, wp="W4"),
        _row(13, "2026-11-29T12:05:00Z", "s-one", plan=PA, wp="W5"),
        _row(16, "2026-11-29T14:00:00Z", "s-one", plan=PD, wp="W1"),
        _row(17, "2026-11-29T14:00:00Z", "s-one", plan=PD, wp="W0"),
        _row(18, "2026-11-29T14:45:00Z", "s-one", plan=PD, wp="W2"),
        _row(19, "2026-11-29T15:00:00Z", "s-one", plan=PD, wp="W1"),
        _row(20, "2026-11-29T15:10:00Z", "s-one", plan=PD, wp="W3"),
        _row(8, "2026-11-19T10:00:00Z", "s-three"),
        _row(9, "2026-11-19T11:00:00Z", "s-three"),
        _row(10, "2026-11-29T12:00:00Z", "s-four"),
        _row(11, "2026-11-29T12:00:00Z", "s-five", parent_run="run_x", wp="G1"),
        _row(12, "2026-11-29T12:05:00Z", "s-five", parent_run="run_x", wp="G2"),
    ]
    (state / "dispatches.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    plan_a = {"plan": PA, "session": "s-one", "person": "", "title": "Four steps",
              "packages": [_pkg("W1"), _pkg("W2", ["W1"]), _pkg("W3", ["W2"]), _pkg("W4", ["W1"]),
                           _pkg("W5", ["W1", "W2"])],
              "task_at": {}, "created_at": "2026-11-29T09:50:00Z", "updated_at": "2026-11-29T09:50:00Z"}
    plan_b = {"plan": PB, "session": "s-two", "person": "", "title": "Two steps",
              "packages": [_pkg("W0"), _pkg("W1"), _pkg("W2", ["W1"]), _pkg("W3", ["W0", "W1"])],
              "task_at": {}, "created_at": "2026-11-29T08:50:00Z", "updated_at": "2026-11-29T08:50:00Z"}
    plan_c = {"plan": PC, "session": "s-six", "person": "", "title": "Old", "packages": [_pkg("W1")],
              "task_at": {}, "created_at": "2026-11-19T08:00:00Z", "updated_at": "2026-11-19T08:00:00Z"}
    plan_d = {"plan": PD, "session": "s-one", "person": "", "title": "Again",
              "packages": [_pkg("W0"), _pkg("W1"), _pkg("W2", ["W1"]), _pkg("W3", ["W0"])],
              "task_at": {}, "created_at": "2026-11-29T13:50:00Z", "updated_at": "2026-11-29T13:50:00Z"}
    for doc in (plan_a, plan_b, plan_c, plan_d):
        (state / "plans" / f"{doc['plan']}.json").write_text(json.dumps(doc), encoding="utf-8")
    (state / "plans" / f"{PA}.sent.json").write_text(json.dumps(["W1", "W2", "W3", "W4"]), encoding="utf-8")
    _settle(state, "so_000000000003", _passed("2026-11-29T10:30:00Z"))      # A.W1 30m
    _settle(state, "so_000000000005", _passed("2026-11-29T11:45:00Z"))      # A.W2 1h
    _settle(state, "so_000000000006", _passed("2026-11-29T12:00:00Z"))      # A.W3 1h
    _settle(state, "so_000000000004", {"abandoned_at": "2026-11-29T11:00:00Z"})
    _settle(state, "so_000000000007", _passed("2026-11-29T13:30:00Z"))      # A.W4 again, 30m
    _settle(state, "so_00000000000d", _passed("2026-11-29T12:35:00Z"))      # A.W5 30m
    _settle(state, "so_000000000001", {"abandoned_at": "2026-11-29T09:20:00Z"})  # B.W1 discarded
    _settle(state, "so_00000000000e", _passed("2026-11-29T09:05:00Z"))      # B.W0 10m
    _settle(state, "so_000000000010", _passed("2026-11-29T14:30:00Z"))      # D.W1, then sent again
    _settle(state, "so_000000000011", _passed("garbage"))                   # D.W0: no time that reads
    return root


def _plan(m, pid):
    return next(p for p in m["plans"] if p["plan"] == pid)


def test_share_of_multi_dispatch_sessions_that_used_a_plan(data):
    m = plan_metrics.compute(now=NOW)
    # s-one, s-two (plans) and s-three (none); s-four has one, s-five's are a lead run's
    assert m["sessions"] == {"multi_dispatch": 3, "used_plan": 2, "share": 0.667}
    # s-three dispatched ten days ago: outside the last day
    assert plan_metrics.compute(days=1, now=NOW)["sessions"] == {"multi_dispatch": 2, "used_plan": 2,
                                                                  "share": 1.0}


def test_sent_before_upstream_and_upstream_closed_later(data):
    m = plan_metrics.compute(now=NOW)
    # A.W3 sent at 11:00, W2 accepted 11:45; B.W2 sent before B.W1, which was discarded later;
    # B.W3 waits for W1, never accepted (discarded before B.W3 went out: not "later")
    assert m["packages"] == {"sent": 13, "early": 3, "closed_later": 1}


def test_upstream_done_to_downstream_dispatch(data):
    u = plan_metrics.compute(now=NOW)["upstream_to_dispatch"]
    # A.W2: W1 done 10:30, sent 10:45 (15m); A.W4: first send after 10:30 is 10:40 (10m), not
    # its correction at 13:00; A.W5: from W2 done 11:45 (the later upstream) to 12:05 (20m);
    # D.W2: W1's first acceptance 14:30 to 14:45 (15m), though W1 went out again since;
    # A.W3, B.W2 and B.W3 went out early (B.W3 after W0 was done, but W1 never was);
    # D.W3's upstream has no acceptance time that reads: left out, not a wait from 1970
    assert u == {"count": 4, "median_seconds": 900, "max_seconds": 1200}


def test_each_plan_wall_clock_and_longest_chain(data):
    m = plan_metrics.compute(now=NOW)
    a, b = _plan(m, PA), _plan(m, PB)
    # 10:00 to W4's acceptance at 13:30; the chain W1 30m + W2 1h + W3 1h
    assert (a["done"], a["wall_clock_seconds"]) == (True, 3 * 3600 + 1800)
    assert (a["longest_chain"], a["longest_chain_seconds"]) == (["W1", "W2", "W3"], 9000)
    # still open: 08:55 to now; the chain W1 20m + W2 running since 09:10
    assert (b["done"], b["wall_clock_seconds"]) == (False, 11 * 3600 + 5 * 60)
    assert (b["longest_chain"], b["longest_chain_seconds"]) == (["W1", "W2"], 1200 + 10 * 3600 + 50 * 60)
    assert "pl_0000000a · Four steps · 5 packages, 5 sent · done · wall clock 3h30m" in plan_metrics.render(m)
    # nothing sent: no wall clock
    assert _plan(m, PC)["wall_clock_seconds"] is None


def test_days_narrows_the_plans(data):
    assert [p["plan"] for p in plan_metrics.compute(now=NOW)["plans"]] == [PA, PB, PC, PD]
    # PC was written ten days ago and dispatched nothing
    assert [p["plan"] for p in plan_metrics.compute(days=1, now=NOW)["plans"]] == [PA, PB, PD]


def _tree(root: Path):
    return {str(p): (p.stat().st_size, p.stat().st_mtime_ns) for p in root.rglob("*")}


def test_nothing_is_written(data, capsys):
    before = _tree(data)
    assert plan_metrics.main(["--json"]) == 0
    assert json.loads(capsys.readouterr().out)["sessions"]["multi_dispatch"] == 3
    assert _tree(data) == before


def test_no_state_creates_nothing(tmp_path, monkeypatch, capsys):
    root = tmp_path / "fresh"
    root.mkdir()
    monkeypatch.setenv("SWARM_DATA_DIR", str(root))
    assert plan_metrics.main([]) == 0
    assert "no plans" in capsys.readouterr().out
    assert os.listdir(root) == []
