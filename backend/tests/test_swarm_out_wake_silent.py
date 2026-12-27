"""A run whose Hive has stopped answering wakes the session that dispatched it
(core/swarm_out_silence, core/swarm_out_wake).

Each test answers one question:
- does a run read as ``unknown`` for SILENT_AFTER_S, measured from the Host's first such
  read, wake its idle owner once, with fixed text naming the run and the minutes, telling
  it to diagnose first, kind ``hive_silent``, recognised as a wake;
- does a shorter silence, an updating Hive or a session not named yet wake no one;
- is a seen silent run woken again only after REWAKE_AFTER_S, MAX_REWAKES times, then once a
  day, ``stuck`` while the Swarm Out session has it;
- does the first unknown time survive a daemon restart, and does any other read (or a
  settled run, or one no longer listed) clear it; is a broken record read as no record;
- after a gap in the Host's own reads (the machine slept), is the kept time held back
  until the run reads unknown for CONFIRM_S again, never reset to zero;
- does the fingerprint change only when the threshold is crossed (no other run's does);
- does a wake about a silent run and another run keep its kind and add the silent note;
- does every refresh of the runs (``_compute_runs``) stamp the rows.
"""
from __future__ import annotations

import asyncio
import importlib
import json
import time

import pytest

from core import (attention_authority as aa, session_pending, swarm_out, swarm_out_follow,
                  swarm_out_record as rc, swarm_out_silence as silence, swarm_out_wake as wake)

DID = "so_aaaaaaaaaaaa"
DID2 = "so_bbbbbbbbbbbb"
SID = "s-owner42"
AFTER = silence.SILENT_AFTER_S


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


@pytest.fixture
def clock(monkeypatch):
    """Set this machine's clock (every module reads ``time.time``)."""
    def at(t: float) -> float:
        monkeypatch.setattr(time, "time", lambda: t)
        return t
    return at


def _row(did=DID, state="unknown", reason="hive_silent", **kw):
    return {"dispatch_id": did, "hive_id": "h1", "session_id": "hs-" + did[-4:], "dispatched_from": SID,
            "title": "W1 the task", "project_agent": {"returns": "commits"}, "stage": "running",
            "state": state, "state_reason": reason, "settle": {"why_not": ["verdict"], "settled": None},
            **kw}


def _refresh_every_minute(env, clock, t0, minutes):
    """The refresh loop from *t0* for *minutes*: each refresh stamps the rows, as
    core/swarm_out._compute_runs does."""
    for k in range(minutes + 1):
        clock(t0 + k * 60)
        silence.stamp(env["runs"])


def _refresh_until(env, clock, t_end):
    """The refresh loop goes on, a refresh a minute, from the last one until *t_end*."""
    t = time.time()
    while t < t_end:
        t = min(t + 60, t_end)
        clock(t)
        silence.stamp(env["runs"])


def _silent_run(env, clock, t0, minutes_later):
    """A run read as unknown first at *t0*, and on every refresh for *minutes_later*."""
    run = _row()
    env["runs"][:] = [run]
    _refresh_every_minute(env, clock, t0, minutes_later)
    return run


def _digest_seen():
    """What the woken turn does (core/session_router): its digest marks the shown runs seen."""
    _block, shown = swarm_out_follow.digest(SID)
    swarm_out_follow.mark_seen(SID, shown)
    return shown


def test_a_silent_hive_past_the_threshold_wakes_the_idle_owner_once(env, clock):
    t0 = time.time()
    run = _silent_run(env, clock, t0, 17)
    assert run["unknown_since"] == t0                      # the first read's time, kept
    assert rc.actionable(run, [])
    router = _Router()
    assert asyncio.run(wake.wake_sessions(router)) == [SID]
    sent = router.sent[-1]
    text = sent["user_message"]
    # fixed text over Host fields only: the run's id and the minutes this Host counted
    assert text == wake.SILENT_WAKE_TEXT.format(runs=f"{DID} (no answer from its Hive for 17 minutes)")
    assert "swarm_out diagnose" in text and "W1 the task" not in text
    assert wake.is_wake_text(text)
    assert sent["input_origin"] == "system"
    assert sent["row_metadata"]["wake"]["kind"] == "hive_silent"
    assert sent["row_metadata"]["wake"]["dispatches"][0]["id"] == DID
    # the woken turn's digest lists the run with the diagnose hint and marks it seen
    block, shown = swarm_out_follow.digest(SID)
    assert DID in block and f"run `swarm_out diagnose {DID}` first" in block
    swarm_out_follow.mark_seen(SID, shown)
    n = len(router.sent)
    for _ in range(3):
        assert asyncio.run(wake.wake_sessions(router)) == []
    assert len(router.sent) == n


def test_under_the_threshold_no_one_is_woken(env, clock):
    t0 = time.time()
    run = _silent_run(env, clock, t0, AFTER // 60 - 1)
    assert run["unknown_since"] == t0
    assert not silence.is_silent(run) and not rc.actionable(run, [])
    router = _Router()
    assert asyncio.run(wake.wake_sessions(router)) == [] and router.sent == []
    assert swarm_out_follow.digest(SID) == (None, {})       # one slow probe is not news


@pytest.mark.parametrize("reason", ["hive_updating", "no_session_id"])
def test_an_updating_or_unnamed_run_is_never_counted(env, clock, reason):
    t0 = time.time()
    run = _row(reason=reason)
    env["runs"][:] = [run]
    _refresh_every_minute(env, clock, t0, 600)
    assert "unknown_since" not in run and silence.since(run) is None
    assert not (swarm_out._state_dir() / "unknown_since.json").exists()
    assert not rc.actionable(run, [])
    router = _Router()
    assert asyncio.run(wake.wake_sessions(router)) == [] and router.sent == []
    # a time put on such a row by anything else is not read either
    run["unknown_since"] = t0
    assert not silence.is_silent(run, t0 + 10 * 3600)


def test_a_seen_silent_run_is_woken_again_after_three_hours_then_daily(env, clock, monkeypatch):
    t0 = time.time()
    run = _silent_run(env, clock, t0, 20)
    router = _Router()
    assert asyncio.run(wake.wake_sessions(router)) == [SID]
    _digest_seen()
    t1 = time.time()
    assert asyncio.run(wake.wake_sessions(router)) == []    # seen: the re-wake clock starts
    _refresh_until(env, clock, t1 + wake.REWAKE_AFTER_S - 60)
    assert asyncio.run(wake.wake_sessions(router)) == []    # not three hours yet
    assert len(router.sent) == 1
    for k in range(1, wake.MAX_REWAKES + 1):
        _refresh_until(env, clock, t1 + k * (wake.REWAKE_AFTER_S + 1))
        assert asyncio.run(wake.wake_sessions(router)) == [SID], k
        text = router.sent[-1]["user_message"]
        assert wake.is_wake_text(text) and DID in text and "swarm_out diagnose" in text
        assert "has not answered" in text
    n = len(router.sent)
    monkeypatch.setattr(wake, "hub_session", lambda: SID)      # the Swarm Out session: nobody takes over
    t2 = t1 + wake.MAX_REWAKES * (wake.REWAKE_AFTER_S + 1)
    _refresh_until(env, clock, t2 + 3 * (wake.REWAKE_AFTER_S + 1))
    assert asyncio.run(wake.wake_sessions(router)) == []    # now once a day
    assert len(router.sent) == n
    _refresh_until(env, clock, t2 + wake.DAILY_REWAKE_AFTER_S + 1)
    assert asyncio.run(wake.wake_sessions(router)) == [SID]
    [(r, _e)] = wake.exhausted(env)
    assert r is run
    from core import swarm_out as so
    so.stamp_needs_person(env["runs"], env.get("asks") or [])
    assert run["stuck"] is True and run["needs_person"] is False


def test_the_first_unknown_time_survives_a_restart(env, clock):
    t0 = time.time()
    env["runs"][:] = [_row()]
    _refresh_every_minute(env, clock, t0, 10)
    # the daemon restarts: nothing of this module's survives but the file, and the next
    # refresh (a minute later) builds its rows anew
    importlib.reload(silence)
    fresh = _row()
    env["runs"][:] = [fresh]
    _refresh_every_minute(env, clock, t0 + 11 * 60, AFTER // 60 - 10)
    assert fresh["unknown_since"] == t0                     # not restarted from zero
    assert silence.is_silent(fresh) and rc.actionable(fresh, [])
    router = _Router()
    assert asyncio.run(wake.wake_sessions(router)) == [SID]
    assert router.sent[-1]["row_metadata"]["wake"]["kind"] == "hive_silent"


def _slept(env, clock):
    """A run read unknown for two minutes, then the machine slept two hours, then the
    first refresh after waking read it unknown again (often one slow probe)."""
    t0 = time.time()
    run = _silent_run(env, clock, t0, 2)
    t1 = t0 + 2 * 3600
    _refresh_every_minute(env, clock, t1, 0)
    return t0, t1, run


def test_after_a_gap_in_the_hosts_reads_one_read_is_not_silence(env, clock):
    t0, t1, run = _slept(env, clock)
    assert run["unknown_since"] == t0 and run["unknown_read_from"] == t1   # kept, not reset
    assert not silence.is_silent(run) and not rc.actionable(run, [])
    router = _Router()
    assert asyncio.run(wake.wake_sessions(router)) == [] and router.sent == []
    # the Hive answers on the next refresh: nothing was ever said, and the time is gone
    env["runs"][:] = [_row(state="running", reason="streaming")]
    _refresh_every_minute(env, clock, t1 + 60, 0)
    assert json.loads((swarm_out._state_dir() / "unknown_since.json").read_text()) == {}
    assert asyncio.run(wake.wake_sessions(router)) == [] and router.sent == []


def test_a_snapshot_from_before_a_sleep_is_no_silence(env, clock):
    """The machine slept with a silent run in its last snapshot: until a refresh reads the
    runs again, every reader of that snapshot (the wake, the digest, Needs You) sees no
    silence, and nothing is sent."""
    t0 = time.time()
    run = _silent_run(env, clock, t0, 16)
    assert silence.is_silent(run)
    clock(t0 + 2 * 3600)                                     # woken; no refresh yet
    assert not silence.is_silent(run) and not rc.actionable(run, [])
    router = _Router()
    assert asyncio.run(wake.wake_sessions(router)) == [] and router.sent == []
    assert swarm_out_follow.digest(SID) == (None, {})


def test_after_a_gap_a_hive_still_silent_wakes_with_the_kept_minutes(env, clock):
    t0, t1, run = _slept(env, clock)
    _refresh_every_minute(env, clock, t1, silence.CONFIRM_S // 60)
    assert run["unknown_since"] == t0 and silence.is_silent(run)
    router = _Router()
    assert asyncio.run(wake.wake_sessions(router)) == [SID]
    assert f"{DID} (no answer from its Hive for 123 minutes)" in router.sent[-1]["user_message"]


@pytest.mark.parametrize("change", ["answers", "settled", "gone"])
def test_any_other_read_clears_the_time(env, clock, change):
    t0 = time.time()
    env["runs"][:] = [_row()]
    clock(t0)
    silence.stamp(env["runs"])
    clock(t0 + 600)
    if change == "answers":
        env["runs"][:] = [_row(state="running", reason="streaming")]
    elif change == "settled":
        env["runs"][:] = [_row(settle={"why_not": [], "settled": {"outcome": "passed"}})]
    else:
        env["runs"][:] = []
    silence.stamp(env["runs"])
    assert json.loads((swarm_out._state_dir() / "unknown_since.json").read_text()) == {}
    # silent again later: counted from that later first read
    t1 = clock(t0 + 1200)
    env["runs"][:] = [_row()]
    silence.stamp(env["runs"])
    assert env["runs"][0]["unknown_since"] == t1
    assert not silence.is_silent(env["runs"][0])


@pytest.mark.parametrize("body", ["not json", "[1, 2]", "future", "abc", True, 12.5, "partial"])
def test_a_corrupt_record_starts_the_time_now(env, clock, body):
    t0 = clock(time.time())
    p = swarm_out._state_dir() / "unknown_since.json"
    old = t0 - 2 * AFTER
    if body in ("not json", "[1, 2]"):
        p.write_text(body)
    elif body == "future":
        # a time after now (the clock moved back): never a silence
        p.write_text(json.dumps({DID: {"since": t0 + 3600, "last": t0 + 3600, "from": t0 + 3600}}))
    elif body == "partial":
        p.write_text(json.dumps({DID: {"since": old, "last": old}}))
    else:
        # an entry that is no time, or a bare number: not an entry
        p.write_text(json.dumps({DID: body if body != "abc" else {"since": "abc", "last": old, "from": old}}))
    run = _row()
    env["runs"][:] = [run]
    silence.stamp(env["runs"])
    assert run["unknown_since"] == t0
    assert json.loads(p.read_text()) == {DID: {"since": t0, "last": t0, "from": t0}}
    assert not silence.is_silent(run)


def test_the_fingerprint_changes_only_when_the_threshold_is_crossed(env, clock):
    t0 = time.time()
    running = _row(DID2, state="running", reason="streaming")
    run = _row()
    env["runs"][:] = [run, running]
    clock(t0)
    silence.stamp(env["runs"])
    before = swarm_out_follow.fingerprint(run, env)
    assert "silent" not in before and "silent" not in swarm_out_follow.fingerprint(running, env)
    _refresh_until(env, clock, t0 + AFTER - 1)
    assert swarm_out_follow.fingerprint(run, env) == before
    _refresh_until(env, clock, t0 + AFTER)
    after = swarm_out_follow.fingerprint(run, env)
    assert after == {**before, "silent": True}
    assert swarm_out_follow._hash(after) != swarm_out_follow._hash(before)
    _refresh_until(env, clock, t0 + 5 * AFTER)
    assert swarm_out_follow.fingerprint(run, env) == after   # the minutes are not in it


def test_a_wake_about_a_silent_run_and_another_keeps_its_kind_and_adds_the_note(env, clock):
    t0 = time.time()
    silent_run = _silent_run(env, clock, t0, 30)
    back = _row(DID2, state="stopped", reason="idle", stage="awaiting")
    env["runs"][:] = [silent_run, back]
    router = _Router()
    assert asyncio.run(wake.wake_sessions(router)) == [SID]
    sent = router.sent[-1]
    assert sent["user_message"] == wake.WAKE_TEXT + wake.SILENT_NOTE.format(
        runs=f"{DID} (no answer from its Hive for 30 minutes)")
    assert sent["row_metadata"]["wake"]["kind"] == "runs"
    assert {d["id"] for d in sent["row_metadata"]["wake"]["dispatches"]} == {DID, DID2}


def test_every_refresh_stamps_the_rows(tmp_path, monkeypatch, clock):
    """_compute_runs, with its readers replaced: a Hive whose session states do not come
    is read as unknown, and the row carries the Host's first unknown time."""
    from core import machine_cost, swarm_out_live, swarm_out_results, swarm_out_settle
    monkeypatch.setattr(swarm_out, "_state_dir", lambda: tmp_path)
    monkeypatch.setattr(swarm_out, "_read_log", lambda: [{"dispatch_id": DID, "hive_id": "h1",
                                                          "session_id": "hs1", "title": "W1"}])
    monkeypatch.setattr(swarm_out, "_with_rounds", lambda r: r)
    monkeypatch.setattr(swarm_out, "_with_owners", lambda rows: rows)
    monkeypatch.setattr(swarm_out, "_run_scoped", lambda r: None)

    async def statuses(errors):
        return {"h1": "running"}

    async def hive(hive_id):
        return [], None, []                        # the Hive did not say: no session states

    async def nothing(*a, **k):
        return None
    monkeypatch.setattr(swarm_out, "_statuses_or_none", statuses)
    monkeypatch.setattr(swarm_out, "_read_hive", hive)
    monkeypatch.setattr(swarm_out, "_find_sessions", nothing)
    monkeypatch.setattr(swarm_out_results, "attach", nothing)
    monkeypatch.setattr(swarm_out_live, "attach", lambda rows, st: None)
    monkeypatch.setattr(swarm_out_settle, "annotate", lambda rows, may_tell: [])
    monkeypatch.setattr(swarm_out, "refusal_counts", lambda: {})
    monkeypatch.setattr(machine_cost, "attach", lambda rows: None)
    monkeypatch.setattr(machine_cost, "machines", lambda db: {})
    t0 = clock(time.time())
    [r] = asyncio.run(swarm_out._compute_runs())["runs"]
    assert (r["state"], r["state_reason"]) == ("unknown", "hive_silent") and r["unknown_since"] == t0
    assert not rc.actionable(r, [])
    for k in range(1, AFTER // 60 + 1):
        clock(t0 + k * 60)
        [r] = asyncio.run(swarm_out._compute_runs())["runs"]
    assert r["unknown_since"] == t0 and rc.actionable(r, [])


def test_a_persons_decision_seen_while_the_hive_was_silent_is_told(env, clock):
    """The person stopped the run, its Hive then went silent: the silent wake's digest shows
    the run as it is after the decision, so the decision is told then, and the Hive
    answering later wakes no one about it (core/swarm_out_wake ``_person_handled_unseen``)."""
    from core import swarm_out_settle as st
    t0 = time.time()
    run = _silent_run(env, clock, t0, 16)
    for by, decision in (("agent", "dispatch"), ("person", "stop")):
        rc.append(DID, by, decision, "", SID if by == "agent" else None, decision, None, {})
    run["person_handled"] = rc.person_handled(st.load(DID))
    router = _Router()
    assert asyncio.run(wake.wake_sessions(router)) == [SID]
    _digest_seen()
    assert asyncio.run(wake.wake_sessions(router)) == []
    # its Hive answers: the run reads as running, a state the owner has not seen
    run.update(state="running", state_reason="streaming")
    assert asyncio.run(wake.wake_sessions(router)) == []
    assert len(router.sent) == 1


def test_a_sleep_keeps_the_re_wake_count_of_one_silence(env, clock):
    """Woken, seen and woken again once; then the machine sleeps and the wake pass reads
    the snapshot from before (no silence on it), and after waking the run reads unknown
    again: the count goes on from one, it does not start over."""
    t0 = time.time()
    _silent_run(env, clock, t0, 16)
    router = _Router()
    assert asyncio.run(wake.wake_sessions(router)) == [SID]
    _digest_seen()
    t1 = time.time()
    assert asyncio.run(wake.wake_sessions(router)) == []
    _refresh_until(env, clock, t1 + wake.REWAKE_AFTER_S + 1)
    assert asyncio.run(wake.wake_sessions(router)) == [SID]
    assert wake._load_rewake()[DID]["wakes"] == 1
    t2 = clock(t1 + wake.REWAKE_AFTER_S + 2 * 3600)          # slept: the old snapshot
    assert asyncio.run(wake.wake_sessions(router)) == []
    _refresh_until(env, clock, t2 + 60)                       # one read after waking
    assert asyncio.run(wake.wake_sessions(router)) == []
    assert wake._load_rewake()[DID]["wakes"] == 1
    _refresh_until(env, clock, t2 + silence.CONFIRM_S + 60)   # silent again: still seen
    assert asyncio.run(wake.wake_sessions(router)) == []
    assert wake._load_rewake()[DID]["wakes"] == 1 and len(router.sent) == 2
