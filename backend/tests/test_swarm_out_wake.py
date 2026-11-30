"""A person's decision on a dispatched run wakes the session that owns it, once (design
docs/design/2026-11-30-session-dispatch-plan.md §4.4, P2).

Each test answers one question:
- does the person's pass, discard or stop wake the idle owner, and only once: the same
  state is the same send until the woken turn's digest marks it seen, then nothing more;
- is a busy owner left alone (it learns it in the digest before its next message);
- does a decision the agent made itself, or the person only steering the run or handing
  it to a new session, wake nobody;
- does a seen person-decided run stay out of the re-wake count and out of Needs You, and
  does a later change to it (its Hive stopping) wake no one: once per decision;
- is the decision read with the rest of the row (a snapshot from before it wakes no one).
"""
from __future__ import annotations

import asyncio

import pytest

from core import (attention_authority as aa, session_pending, swarm_out, swarm_out_follow,
                  swarm_out_record as rc, swarm_out_settle as st, swarm_out_wake as wake)

DID = "so_cccccccccccc"
SID = "s-owner42"
ENDED = "2026-11-30T05:00:00Z"


class _Router:
    def __init__(self):
        self.busy, self.sent = False, []

    def is_busy(self, sid):
        return self.busy

    def run_conversation(self, **kw):
        self.sent.append(kw)

        async def gen():
            yield {"type": "accepted", "clientId": kw["client_id"]}
        return gen()


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(swarm_out, "_state_dir", lambda: tmp_path)
    monkeypatch.setattr(aa, "session_confirmed", lambda sid: True)

    async def none(sid):
        return 0
    monkeypatch.setattr(session_pending, "count_pending", none)
    data: dict = {"runs": [], "asks": [], "answered": []}
    monkeypatch.setattr(swarm_out, "snapshot", lambda: data)
    return data


def _result():
    return {"ended": "completed", "provisional": False, "ended_at": ENDED, "work": {"repos": []}}


#: each of the person's three decisions on the panel, and the row the snapshot then shows
#: (none of them ``actionable``: a settled run, or one that still reads as running)
DECISIONS = {
    "pass": ("accept", {"stage": "accepted", "state": "idle", "why": None, "result": _result(),
                        "settle": {"why_not": [], "settled": {"outcome": "passed"}}}, True),
    "discard": ("discard", {"stage": "closed", "state": "idle", "why": "discarded", "result": _result(),
                            "settle": {"why_not": [], "settled": {"outcome": "abandoned"}}}, True),
    # stopped on the panel; the next probe has not read the Hive's stopped turn yet
    "stop": ("stop", {"stage": "running", "state": "running", "state_reason": "activity",
                      "settle": {"why_not": ["verdict"], "settled": None}}, False),
}


def _run(data, row, entries):
    """The run in the snapshot, and its decision record: (by, decision) oldest first."""
    run = {"dispatch_id": DID, "hive_id": "h1", "session_id": "hs1", "dispatched_from": SID,
           "title": "W5 upstream", "project_agent": {"returns": "answer"}, **row}
    data["runs"][:] = [run]
    _decide(run, entries)
    return run


def _decide(run, entries):
    """Append the entries to the run's record; the row then carries ``person_handled`` as
    the refresh puts it there (core/swarm_out_settle annotate)."""
    for by, decision in entries:
        rc.append(DID, by, decision, "", SID if by == "agent" else None, decision, None, {})
    run["person_handled"] = rc.person_handled(st.load(DID))


def _person_decided(data, kind):
    decision, row, settles = DECISIONS[kind]
    entries = [("agent", "dispatch"), ("agent", "said"), ("person", decision)]
    if settles:
        entries.append(("product", "settle"))     # the product's own line follows a settle
    run = _run(data, row, entries)
    assert not rc.actionable(run, data["asks"])   # what did not wake anyone before
    return run


def _digest_seen():
    """What the woken turn does (core/session_router): its digest marks the shown runs seen."""
    _block, shown = swarm_out_follow.digest(SID)
    swarm_out_follow.mark_seen(SID, shown)
    return shown


@pytest.mark.parametrize("kind", sorted(DECISIONS))
def test_a_persons_decision_wakes_the_idle_owner_once(env, kind):
    _person_decided(env, kind)
    router = _Router()
    assert asyncio.run(wake.wake_sessions(router)) == [SID]
    sent = router.sent[-1]
    assert sent["session_id"] == SID and sent["input_origin"] == "system"
    assert sent["user_message"] == wake.WAKE_TEXT                    # the fixed wake, no new text
    assert sent["row_metadata"]["wake"]["dispatches"][0]["id"] == DID
    # the woken turn has not started: the same state is the same send (client id)
    asyncio.run(wake.wake_sessions(router))
    assert len(router.sent) == 2 and router.sent[-1]["client_id"] == sent["client_id"]
    # its digest marks the state seen (the existing seen record, keyed by dispatch id)
    assert set(_digest_seen()) == {DID}
    assert set(swarm_out_follow._load_seen(SID)) == {DID}
    n = len(router.sent)
    for _ in range(3):
        assert asyncio.run(wake.wake_sessions(router)) == []
    assert len(router.sent) == n


@pytest.mark.parametrize("kind", sorted(DECISIONS))
def test_a_busy_owner_is_not_woken(env, kind):
    _person_decided(env, kind)
    router = _Router()
    router.busy = True
    assert asyncio.run(wake.wake_sessions(router)) == [] and router.sent == []
    # its next turn's digest shows the run and marks it seen: nothing wakes it after that
    _digest_seen()
    router.busy = False
    assert asyncio.run(wake.wake_sessions(router)) == [] and router.sent == []


def test_a_queued_message_is_busy_too(env, monkeypatch):
    _person_decided(env, "pass")

    async def one(sid):
        return 1
    monkeypatch.setattr(session_pending, "count_pending", one)
    router = _Router()
    assert asyncio.run(wake.wake_sessions(router)) == [] and router.sent == []


@pytest.mark.parametrize("kind", sorted(DECISIONS))
def test_the_agents_own_decision_wakes_nobody(env, kind):
    decision, row, settles = DECISIONS[kind]
    entries = [("agent", "dispatch"), ("person", "said"), ("agent", decision)]
    if settles:
        entries.append(("product", "settle"))
    _run(env, row, entries)
    router = _Router()
    assert asyncio.run(wake.wake_sessions(router)) == [] and router.sent == []


@pytest.mark.parametrize("decision", ["said", "answer_wait", "adopt", "dispatch"])
def test_the_person_steering_or_handing_over_wakes_nobody(env, decision):
    # the person writing in the run's Hive tab, answering its wait, or handing the run to a
    # new session (hand_over) is not passing, discarding or stopping it
    _run(env, DECISIONS["stop"][1], [("agent", "dispatch"), ("person", decision)])
    router = _Router()
    assert asyncio.run(wake.wake_sessions(router)) == [] and router.sent == []


def test_a_later_agent_decision_ends_it(env):
    _run(env, DECISIONS["stop"][1], [("agent", "dispatch"), ("person", "stop"), ("agent", "rerun")])
    router = _Router()
    assert asyncio.run(wake.wake_sessions(router)) == [] and router.sent == []


def test_a_seen_persons_decision_is_never_woken_again(env, monkeypatch):
    _person_decided(env, "pass")
    router = _Router()
    assert asyncio.run(wake.wake_sessions(router)) == [SID]
    _digest_seen()
    # however long it stays unchanged: no re-wake, no Needs You item
    import time as _time
    start = _time.time()
    for k in range(1, wake.MAX_REWAKES + 3):
        monkeypatch.setattr(wake.time, "time", lambda k=k: start + k * (wake.REWAKE_AFTER_S + 1))
        assert asyncio.run(wake.wake_sessions(router)) == []
    assert len(router.sent) == 1
    assert wake.exhausted(env, start + 100 * wake.REWAKE_AFTER_S) == []


def test_another_session_is_not_woken_for_it(env):
    run = _person_decided(env, "discard")
    run["dispatched_from"] = "s-other77"
    assert wake.candidates(env) == {"s-other77": [DID]}
    router = _Router()
    assert asyncio.run(wake.wake_sessions(router)) == ["s-other77"]
    assert router.sent[-1]["session_id"] == "s-other77"


def test_an_unanswered_probe_waits_for_the_hive(env, monkeypatch):
    # one slow probe is not news: the digest leaves the run out, so no wake (and no re-wake
    # count) until its Hive answers; then the owner is woken once
    run = _person_decided(env, "discard")
    run.update(state="unknown", state_reason="probe_failed")
    assert wake.candidates(env) == {}
    router = _Router()
    assert asyncio.run(wake.wake_sessions(router)) == [] and router.sent == []
    # however long the probe keeps failing, it is never re-woken for it
    import time as _time
    later = _time.time() + 2 * (wake.REWAKE_AFTER_S + 1)
    monkeypatch.setattr(wake.time, "time", lambda: later)
    assert asyncio.run(wake.wake_sessions(router)) == [] and router.sent == []
    run.update(state="idle", state_reason="idle")
    assert asyncio.run(wake.wake_sessions(router)) == [SID]


def test_a_later_change_to_a_handled_run_wakes_no_one(env):
    # its Hive stops when idle, starts again, the run is released: none of it is news
    run = _person_decided(env, "pass")
    router = _Router()
    assert asyncio.run(wake.wake_sessions(router)) == [SID]
    _digest_seen()
    assert asyncio.run(wake.wake_sessions(router)) == []          # the owner has seen it
    for state, reason in (("stopped", "hive_stopped"), ("stopped", "not_held"), ("idle", "idle")):
        run.update(state=state, state_reason=reason)
        assert asyncio.run(wake.wake_sessions(router)) == [], reason
    assert len(router.sent) == 1


def test_a_busy_owner_told_by_its_digest_is_not_woken_later(env):
    run = _person_decided(env, "discard")
    router = _Router()
    router.busy = True
    assert asyncio.run(wake.wake_sessions(router)) == []
    _digest_seen()                                                 # its next turn's digest
    router.busy = False
    assert asyncio.run(wake.wake_sessions(router)) == []
    run.update(state="stopped", state_reason="hive_stopped")
    assert asyncio.run(wake.wake_sessions(router)) == [] and router.sent == []


def test_a_new_decision_of_the_persons_wakes_it_again(env, monkeypatch):
    run = _person_decided(env, "stop")
    router = _Router()
    assert asyncio.run(wake.wake_sessions(router)) == [SID]
    _digest_seen()
    assert asyncio.run(wake.wake_sessions(router)) == []
    monkeypatch.setattr(rc, "_now", lambda: "2026-11-30T06:00:00Z")
    run.update(DECISIONS["discard"][1])
    _decide(run, [("person", "discard"), ("product", "settle")])
    assert asyncio.run(wake.wake_sessions(router)) == [SID] and len(router.sent) == 2


def test_settling_without_files_is_the_persons_too(env):
    _run(env, DECISIONS["pass"][1], [("agent", "dispatch"), ("person", "accept"),
                                     ("person", "settle_without_files"), ("product", "settle")])
    router = _Router()
    assert asyncio.run(wake.wake_sessions(router)) == [SID]


def test_a_snapshot_from_before_the_decision_wakes_no_one(env):
    # the person decided while a refresh was computing: the snapshot still shows the run
    # as it was (an open ask, not actionable), the record already has the decision
    run = _run(env, {"stage": "awaiting", "state": "idle", "why": "ask_person", "result": _result(),
                     "funnel": {"ask": {"state": "open"}}, "settle": {"why_not": ["verdict"], "settled": None}},
               [("agent", "dispatch"), ("agent", "ask_person")])
    rc.append(DID, "person", "keep", "", None, None, None, {})
    assert run.get("person_handled") is None and rc.person_handled(st.load(DID))
    router = _Router()
    assert asyncio.run(wake.wake_sessions(router)) == [] and router.sent == []


def test_the_refresh_puts_the_decision_on_the_row(env, monkeypatch):
    from core import swarm_out_results
    monkeypatch.setattr(swarm_out_results, "load", lambda d: None)
    row = {"dispatch_id": DID, "hive_id": "h1", "session_id": "hs1", "dispatched_from": SID,
           "project_agent": {"returns": "answer"}, "state": "running", "state_reason": "activity",
           "result": None}
    rc.append(DID, "agent", "dispatch", "", SID, "dispatch", None, {})
    assert st.derive(row, None)["person_handled"] is None
    e = rc.append(DID, "person", "stop", "", None, "stop", None, {})
    assert st.derive(row, None)["person_handled"] == e["at"]
    rc.append(DID, "agent", "rerun", "", SID, "rerun", None, {})
    assert st.derive(row, None)["person_handled"] is None


def test_a_handled_run_the_digest_left_out_is_never_rewoken(env, monkeypatch):
    # the digest names at most MAX_DIGEST runs: one it left out goes to no re-wake count
    _person_decided(env, "pass")
    monkeypatch.setattr(swarm_out_follow, "digest", lambda s: (None, {}))
    router = _Router()
    import time as _time
    start = _time.time()
    for k in range(wake.MAX_REWAKES + 2):
        monkeypatch.setattr(wake.time, "time", lambda k=k: start + k * (wake.REWAKE_AFTER_S + 1))
        assert asyncio.run(wake.wake_sessions(router)) == []
    assert router.sent == [] and DID not in wake._load_rewake()


def test_told_while_still_actionable_then_settled_wakes_no_one_again(env):
    # the person stopped it and the probe already reads it stopped (actionable): the
    # owner is woken for that; once it settles it is not woken about the stop again
    stopped = {"stage": "stopped", "state": "stopped", "state_reason": "not_held", "why": "interrupted",
               "result": _result(), "settle": {"why_not": ["verdict"], "settled": None}}
    run = _run(env, stopped, [("agent", "dispatch"), ("person", "stop")])
    assert rc.actionable(run, [])
    router = _Router()
    assert asyncio.run(wake.wake_sessions(router)) == [SID]
    _digest_seen()
    assert asyncio.run(wake.wake_sessions(router)) == []
    run.update(stage="closed", why="expired", settle={"why_not": [], "settled": {"outcome": "expired"}})
    _decide(run, [("product", "settle")])
    assert not rc.actionable(run, []) and run["person_handled"]
    assert asyncio.run(wake.wake_sessions(router)) == [] and len(router.sent) == 1
