"""A task that delivers commits whose result brought none back (core/swarm_out_settle
``derive``: stage ``stopped``, why ``nothing_to_land``; core/swarm_out_record ``funnel``).

Nothing came back to land, so nobody can accept it: the run is not "awaiting acceptance"
and no verdict holds it; re-running it (or discarding it) is the way on. Each test answers
one question:

- does derive give it stage stopped / nothing_to_land, no accept, re-run first and discard,
  and ``nothing_back`` where it said ``verdict``; does the funnel list no land or judge gate,
  open or settled (discarded); does a commits run that did bring commits still await;
- does every backend reader name it the same way: the ``/runs`` row (the CLI's ``runs``),
  the plan card's label, the agent's re-wake text and what counts as the agent's to act on.
"""
from __future__ import annotations

from datetime import datetime, timezone

import pytest

from core import dispatch_plan, hive_return, swarm_out, swarm_out_record, swarm_out_results
from core import swarm_out_settle as st
from core import swarm_out_wake

DID = "so_bbbbbbbbbbbb"
ENDED = "2026-12-01T00:30:00Z"


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(swarm_out, "_state_dir", lambda: tmp_path)
    rows: dict[str, dict] = {}

    def log_row(dispatch_id):
        if dispatch_id not in rows:
            raise swarm_out.SwarmOutError("no dispatch")
        return rows[dispatch_id]
    monkeypatch.setattr(swarm_out, "_log_row_of", log_row)
    monkeypatch.setattr(hive_return, "load", lambda d, k: None)
    monkeypatch.setattr(swarm_out_results, "load", lambda d: KEPT)
    return rows


KEPT = {"records": {"closed": True, "last_at": None},
        "result": {"ended": "completed", "provisional": False, "ended_at": ENDED}}


def _row(repos=None, returns="commits", **kw):
    r = {"dispatch_id": DID, "hive_id": "h1", "session_id": "s1", "sent_at": _now(),
         "project_agent": {"returns": returns, "brain": "Demo"}, "state": "stopped", "state_reason": "idle",
         "dispatched_from": "chat-1",
         "result": {"ended": "completed", "provisional": False, "ended_at": ENDED, "lessons": None,
                    "work": {"repos": repos if repos is not None else
                             [{"dir": "Hive/work/x/repos/a", "commits_total": 0, "head": None}]}}}
    r.update(kw)
    return r


def test_a_commits_task_with_nothing_back_is_stopped_with_nothing_to_land(env):
    row = _row()
    env[DID] = row
    d = st.derive(row, {**KEPT, "records": {**KEPT["records"], "last_at": _now()}})
    assert (d["stage"], d["why"], d["code"]) == ("stopped", "nothing_to_land", "none")
    keys = [(a["key"], a["primary"], a.get("variant")) for a in d["actions"]]
    assert keys == [("rerun", True, None), ("open_session", False, None), ("discard", False, None)]
    assert not any(a["key"] == "accept" for a in d["actions"])         # nobody can accept it
    assert "verdict" not in d["why_not"] and d["why_not"][0] == "nothing_back"
    assert not d["settles"]
    # no gate was reached: never a land or judge gate (nothing landed)
    assert d["funnel"]["gates"] == [] and d["funnel"]["current"] is None
    # discarded and settled: still no land or judge gate
    st.discard(DID, "nothing came back")
    rows = [dict(row)]
    st.annotate(rows, can_tell=False)
    assert rows[0]["stage"] == "closed"
    assert [g["key"] for g in rows[0]["funnel"]["gates"]] == []


def test_a_commits_task_that_brought_commits_still_awaits_landing(env, monkeypatch):
    row = _row(repos=[{"dir": "Hive/work/x/repos/a", "commits_total": 1, "head": "a" * 40,
                       "bundle": {"available": True}}])
    env[DID] = row
    d = st.derive(row, KEPT)
    assert (d["stage"], d["code"]) == ("awaiting", "waiting")
    assert d["actions"][0] == {"key": "accept", "primary": True, "variant": "land"}
    # an answer task with nothing in it is not this case: it awaits the verdict
    answer = _row(returns="answer", repos=[])
    env[DID] = answer
    d = st.derive(answer, KEPT)
    assert (d["stage"], d["why_not"][0]) == ("awaiting", "verdict")


def test_every_backend_reader_says_stopped_nothing_to_land(env):
    row = _row()
    env[DID] = row
    rows = [dict(row)]
    st.annotate(rows, can_tell=False)
    r = rows[0]
    # the /runs row the CLI's ``runs`` prints, and the panel reads
    assert (r["stage"], r["why"], r["settle"]["code"]) == ("stopped", "nothing_to_land", "none")
    assert r["settle"]["why_not"][0] == "nothing_back"
    # the plan card's package label (its fact is the row's stage)
    assert dispatch_plan.label({"wp": "W1", "state": "sent", "stage": r["stage"]}) == "W1 stopped"
    # the agent's re-wake text names the stage and why
    assert f"{DID} (stopped, nothing_to_land)" in swarm_out_wake._rewake_text({DID: r}, [DID])
    # and it is the agent's to act on: re-run or discard
    assert swarm_out_record.actionable(r, []) is True
