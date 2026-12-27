"""A run that reads as running while its Hive reports no new event wakes the session that
dispatched it (core/swarm_out_silence ``is_quiet``, core/swarm_out_wake ``run_quiet``).

Each test answers one question:
- does a running run whose reported last event is QUIET_AFTER_S old wake its idle owner
  once, with fixed text naming the run and the minutes, telling it to diagnose first and
  not to stop the run, kind ``run_quiet``, recognised as a wake, and never touching the run?
- does a run whose Hive keeps reporting new events, one under the threshold, one with no
  reported time (an older Hive) or a time that is not one, or a waiting or settled run,
  wake no one?
- is the time without a new event counted on this Host's clock only, so a Hive clock
  behind or ahead of it never makes a run read as quiet sooner or later?
- is a seen quiet run woken again only after REWAKE_AFTER_S, MAX_REWAKES times, then once a
  day, ``stuck`` while the Swarm Out session has it?
- does a machine that slept, or a daemon that was down, never read as hours without events
  (the snapshot from before is no evidence, the first read after is not enough), and does
  a Hive that moved on meanwhile wake no one?
- does a pending message written into the session, or a retry notice, leave the Hive's
  time where it is (core/session_events NOT_PROGRESS_TYPES)?
- does the fingerprint change once per stall (and again for a later stall), no other run's?
- does a wake about a quiet run and another run keep its kind and add the quiet note?
- does every refresh of the runs put the Hive's reported time on a running row only?
- is the threshold above the Hive's own bound on one tool call?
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
AFTER = silence.QUIET_AFTER_S


class _Router:
    """The session router the wake talks to: it may only ask whether a session is busy
    and start a turn. Anything else it touches (a stop, an interrupt) is recorded."""

    def __init__(self):
        self.busy, self.sent, self.other = False, [], []

    def is_busy(self, sid):
        return self.busy

    def run_conversation(self, **kw):
        self.sent.append(kw)

        async def gen():
            yield {"type": "accepted", "clientId": kw["client_id"]}
        return gen()

    def __getattr__(self, name):
        self.other.append(name)
        raise AttributeError(name)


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
    def at(t: float) -> float:
        monkeypatch.setattr(time, "time", lambda: t)
        return t
    return at


def _row(did=DID, state="running", reason="streaming", event_at=None, **kw):
    r = {"dispatch_id": did, "hive_id": "h1", "session_id": "hs-" + did[-4:], "dispatched_from": SID,
         "title": "W1 the task", "project_agent": {"returns": "commits"}, "stage": "running",
         "state": state, "state_reason": reason, "settle": {"why_not": ["verdict"], "settled": None}, **kw}
    if event_at is not None:
        r["last_event_at"] = event_at
    return r


def _refresh_until(env, clock, t_end, t_start=None):
    """The refresh loop, a refresh a minute, until *t_end*; each stamps the rows as
    core/swarm_out._compute_runs does."""
    t = time.time() if t_start is None else t_start
    clock(t)
    silence.stamp(env["runs"])
    while t < t_end:
        t = min(t + 60, t_end)
        clock(t)
        silence.stamp(env["runs"])


def _quiet_run(env, clock, t0, minutes, **kw):
    """A running run whose Hive reports the same last event, first read at *t0* and on
    every refresh since (the Hive's time itself, on its own clock, says nothing of how
    long ago: only that it has not changed)."""
    run = _row(event_at=t0 - 1234.5, **kw)
    env["runs"][:] = [run]
    _refresh_until(env, clock, t0 + minutes * 60, t_start=t0)
    return run


def _digest_seen():
    _block, shown = swarm_out_follow.digest(SID)
    swarm_out_follow.mark_seen(SID, shown)
    return shown


def test_a_quiet_run_past_the_threshold_wakes_the_idle_owner_once(env, clock):
    t0 = time.time()
    run = _quiet_run(env, clock, t0, AFTER // 60 + 1)
    assert silence.is_quiet(run) and rc.actionable(run, [])
    assert not silence.is_silent(run)
    router = _Router()
    assert asyncio.run(wake.wake_sessions(router)) == [SID]
    sent = router.sent[-1]
    text = sent["user_message"]
    # fixed text over Host fields only: the run's id and the minutes since its last event
    assert text == wake.QUIET_WAKE_TEXT.format(runs=f"{DID} (no new event for {AFTER // 60 + 1} minutes)")
    assert "swarm_out diagnose" in text and "do not stop" in text and "W1 the task" not in text
    assert wake.is_wake_text(text)
    assert sent["input_origin"] == "system"
    meta = sent["row_metadata"]["wake"]
    assert meta["kind"] == "run_quiet" and meta["kind"] != "hive_silent"
    assert meta["dispatches"] == [{"id": DID, "title": "W1 the task", "stage": "running"}]
    assert wake.wake_metadata(env, [DID], "run_quiet")["wake"]["kind"] == "run_quiet"
    # the wake only starts a turn: nothing stops, interrupts or touches the run
    assert router.other == []
    assert run["state"] == "running" and run["last_event_at"] == t0 - 1234.5
    # the woken turn's digest lists the run with the diagnose hint and marks it seen
    block, shown = swarm_out_follow.digest(SID)
    assert DID in block and f"run `swarm_out diagnose {DID}` first" in block and "no new event" in block
    swarm_out_follow.mark_seen(SID, shown)
    n = len(router.sent)
    for _ in range(3):
        assert asyncio.run(wake.wake_sessions(router)) == []
    assert len(router.sent) == n


@pytest.mark.parametrize("case", ["moving", "under", "no_time", "bad_time", "waiting", "settled", "unknown"])
def test_a_recent_event_or_no_reported_time_wakes_no_one(env, clock, case):
    t0 = time.time()
    if case == "moving":
        # the Hive keeps reporting new events: one every half hour, for five hours
        run = _row(event_at=t0)
        env["runs"][:] = [run]
        for k in range(10):
            _refresh_until(env, clock, t0 + (k + 1) * 1800, t_start=t0 + k * 1800)
            run["last_event_at"] = t0 + (k + 1) * 1800
    elif case == "under":
        run = _quiet_run(env, clock, t0, AFTER // 60 - 1)
    elif case in ("no_time", "bad_time"):
        # an older Hive (no field), a value that is not a time
        run = _row()
        if case == "bad_time":
            run["last_event_at"] = "an hour ago"
        env["runs"][:] = [run]
        _refresh_until(env, clock, t0 + 5 * 3600, t_start=t0)
    else:
        kw = {"waiting": {"state": "waiting", "reason": "waiting_input"},
              "settled": {"settle": {"why_not": [], "settled": {"outcome": "passed"}}},
              "unknown": {"state": "unknown", "reason": "hive_updating"}}[case]
        run = _quiet_run(env, clock, t0, 5 * 60, **kw)
    assert not silence.is_quiet(run) and not rc.actionable(run, [])
    assert "quiet" not in swarm_out_follow.fingerprint(run, env)
    if case in ("no_time", "bad_time", "settled", "waiting", "unknown"):
        assert not silence.quiet_counted(run)
        kept = swarm_out._state_dir() / "quiet_since.json"
        assert not kept.exists() or json.loads(kept.read_text()) == {}
    router = _Router()
    assert asyncio.run(wake.wake_sessions(router)) == [] and router.sent == []


@pytest.mark.parametrize("skew", [-20 * 60, 0, 20 * 60, 10 * 3600])
def test_the_count_is_on_this_hosts_clock_only(env, clock, skew):
    """The Hive's clock is *skew* seconds ahead of this one (negative: behind). A run whose
    events come every five minutes is never quiet; when they stop, it is quiet exactly
    QUIET_AFTER_S after this Host first read the last one, never sooner nor later."""
    t0 = time.time()
    run = _row(event_at=t0 + skew)
    env["runs"][:] = [run]
    for k in range(1, 25):                                    # two hours of events
        _refresh_until(env, clock, t0 + k * 300, t_start=t0 + (k - 1) * 300)
        assert not silence.is_quiet(run)
        run["last_event_at"] = t0 + k * 300 + skew
    stop = time.time()
    _refresh_until(env, clock, stop + AFTER - 60, t_start=stop)
    assert run["quiet_since"] == stop and not silence.is_quiet(run)
    _refresh_until(env, clock, stop + AFTER)
    assert silence.is_quiet(run) and silence.quiet_minutes(run) == AFTER // 60
    router = _Router()
    assert asyncio.run(wake.wake_sessions(router)) == [SID]
    assert f"{DID} (no new event for {AFTER // 60} minutes)" in router.sent[-1]["user_message"]


def test_a_pending_message_or_a_retry_notice_leaves_the_hives_time(monkeypatch):
    from core import session_events
    h = session_events.SessionEventHub()
    t = {"now": 1_700_000_000.0}
    monkeypatch.setattr(session_events.time, "time", lambda: t["now"])
    h.publish("S", {"type": "tool_use", "name": "Bash"}, turn_id="t1")
    for k, ev in enumerate(({"type": "transcript_row", "op": "insert", "row": {"id": "m1"}, "rev": 1,
                             "pending": True},
                            {"type": "transcript_delete", "rowId": "m1", "rev": 2},
                            {"type": "status", "message": "Reconnecting (attempt 1/3)...", "code": "RETRY_SPAWN"},
                            {"type": "status", "message": "Memory pressure", "code": "OOM_DETECTED"}), start=1):
        t["now"] += 600
        h.publish("S", ev, turn_id="" if ev["type"].startswith("transcript") else "t1")
        assert h.last_event_at("S") == 1_700_000_000.0, ev


def test_a_seen_quiet_run_is_woken_again_after_three_hours_then_daily(env, clock, monkeypatch):
    t0 = time.time()
    run = _quiet_run(env, clock, t0, AFTER // 60 + 2)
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
        assert "no new event" in text and "do not stop" in text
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
    assert router.other == []


def test_a_sleep_or_stopped_daemon_is_no_false_alarm(env, clock):
    """The Host read a running run for ten minutes, then slept (or its daemon was down) for
    three hours while the Hive reported nothing new."""
    t0 = time.time()
    run = _quiet_run(env, clock, t0, 10)
    assert not silence.is_quiet(run)
    t1 = clock(t0 + 3 * 3600)
    # the snapshot from before the gap: no evidence for any reader of it
    assert silence.quiet_pending(run) and not silence.is_quiet(run) and not rc.actionable(run, [])
    router = _Router()
    assert asyncio.run(wake.wake_sessions(router)) == [] and router.sent == []
    # the daemon restarts: only the file survives; the first refresh after the gap is no evidence either
    importlib.reload(silence)
    fresh = _row(event_at=run["last_event_at"])              # the Hive still reports the same event
    env["runs"][:] = [fresh]
    _refresh_until(env, clock, t1, t_start=t1)
    assert fresh["quiet_since"] == t0 and fresh["quiet_read_from"] == t1   # kept, not reset
    assert not silence.is_quiet(fresh)
    assert asyncio.run(wake.wake_sessions(router)) == [] and router.sent == []
    # a Hive that really had no event all along: quiet once read so for CONFIRM_S again
    _refresh_until(env, clock, t1 + silence.CONFIRM_S)
    assert silence.is_quiet(fresh) and silence.quiet_minutes(fresh) == 180 + silence.CONFIRM_S // 60
    assert asyncio.run(wake.wake_sessions(router)) == [SID]
    assert router.sent[-1]["row_metadata"]["wake"]["kind"] == "run_quiet"


def test_a_hive_that_moved_on_while_the_host_slept_wakes_no_one(env, clock):
    t0 = time.time()
    run = _quiet_run(env, clock, t0, 10)
    t1 = clock(t0 + 3 * 3600)
    # the first refresh after waking reads a newer event: counted from that read, nothing said
    moved = _row(event_at=run["last_event_at"] + 3 * 3600 - 120)
    env["runs"][:] = [moved]
    _refresh_until(env, clock, t1 + AFTER - 60, t_start=t1)
    assert moved["quiet_since"] == t1 and not silence.is_quiet(moved) and not rc.actionable(moved, [])
    router = _Router()
    assert asyncio.run(wake.wake_sessions(router)) == [] and router.sent == []


def test_a_sleep_keeps_the_re_wake_count_of_one_stall(env, clock):
    t0 = time.time()
    _quiet_run(env, clock, t0, AFTER // 60 + 1)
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


@pytest.mark.parametrize("state, reason", [("unknown", "hive_updating"), ("unknown", "hive_silent"),
                                           ("running", "streaming")])      # its heartbeat was not read
def test_a_refresh_that_did_not_read_the_last_event_keeps_the_re_wake_count_of_one_stall(env, clock, state, reason):
    t0 = time.time()
    run = _quiet_run(env, clock, t0, AFTER // 60 + 1)
    router = _Router()
    assert asyncio.run(wake.wake_sessions(router)) == [SID]
    _digest_seen()
    assert asyncio.run(wake.wake_sessions(router)) == []
    _refresh_until(env, clock, time.time() + wake.REWAKE_AFTER_S + 1)
    assert asyncio.run(wake.wake_sessions(router)) == [SID]
    assert wake._load_rewake()[DID]["wakes"] == 1

    def refresh(event_at=run["last_event_at"], **kw):        # one refresh, its rows made anew
        env["runs"][:] = [_row(event_at=event_at, **kw)]
        clock(time.time() + 60)
        silence.stamp(env["runs"])
        assert asyncio.run(wake.wake_sessions(router)) == []
        return env["runs"][0]
    missed = refresh(None, state=state, reason=reason)
    if state == "running":                                   # nothing newer is known: the stall goes on
        assert missed["last_event_at"] == run["last_event_at"] and silence.is_quiet(missed)
        assert swarm_out_follow.digest(SID) == (None, {})    # and is no news
    else:
        assert "quiet_since" not in missed
    back = refresh()                                         # the same last event: the same stall
    assert back["quiet_since"] == t0 and silence.is_quiet(back)
    assert wake._load_rewake()[DID]["wakes"] == 1
    # an event it reported meanwhile is another matter
    refresh(None, state=state, reason=reason)
    assert not silence.is_quiet(refresh(event_at=run["last_event_at"] + 5))
    assert DID not in wake._load_rewake()
    # and a run that stopped, or settled, keeps nothing
    assert silence._load("quiet_since.json")
    env["runs"][0].update(state="stopped", state_reason="idle", last_event_at=None)
    silence.stamp(env["runs"])
    assert silence._load("quiet_since.json") == {}
    refresh()
    refresh(None, state=state, reason=reason, settle={"why_not": [], "settled": {"outcome": "expired"}})
    assert silence._load("quiet_since.json") == {}


def test_a_last_event_not_read_for_long_is_no_evidence_of_a_stall(env, clock):
    """The run reads as running, but no refresh reads its heartbeat any more: unknown is not
    "no event", so it is never told as quiet on the time read long ago."""
    t0 = time.time()
    run = _quiet_run(env, clock, t0, 30)
    event_at = run["last_event_at"]
    for _ in range(AFTER // 60 + 10):
        env["runs"][:] = [_row()]
        clock(time.time() + 60)
        silence.stamp(env["runs"])
        assert not silence.is_quiet(env["runs"][0])
    # read again, the same event: quiet once it was read so for CONFIRM_S
    env["runs"][:] = [_row(event_at=event_at)]
    _refresh_until(env, clock, time.time() + silence.CONFIRM_S + 60)
    assert silence.is_quiet(env["runs"][0])


@pytest.mark.parametrize("known", [False, True])
@pytest.mark.parametrize("first", ["stopped", "silent"])
def test_a_run_that_resumed_does_not_keep_the_count_of_what_ended(env, clock, first, known):
    """Woken three times for one state, then it runs again (its Hive reports no event time,
    or the heartbeat is not read), then the same state again: that is a new one to count."""
    t0 = time.time()
    if known:                                                # a last event was read before
        _quiet_run(env, clock, t0, 2)
    kw = {"stopped": {"state": "stopped", "reason": "idle", "stage": "stopped"},
          "silent": {"state": "unknown", "reason": "hive_silent"}}[first]

    def in_state(seconds, **row):
        env["runs"][:] = [_row(**row)]
        _refresh_until(env, clock, time.time() + seconds)
    router = _Router()
    in_state(silence.SILENT_AFTER_S + 300, **kw)
    assert asyncio.run(wake.wake_sessions(router)) == [SID]
    _digest_seen()
    asyncio.run(wake.wake_sessions(router))
    for n in range(1, 4):
        in_state(wake.REWAKE_AFTER_S + 1, **kw)
        assert asyncio.run(wake.wake_sessions(router)) == [SID], n
    assert wake._load_rewake()[DID]["wakes"] == 3
    in_state(120)                                            # it runs again
    asyncio.run(wake.wake_sessions(router))
    assert DID not in wake._load_rewake()
    in_state(silence.SILENT_AFTER_S + 300, **kw)
    assert wake.exhausted(env) == []


def test_the_fingerprint_changes_once_per_stall(env, clock):
    t0 = time.time()
    other = _row(DID2)                                         # an older Hive's run: no time
    run = _row(event_at=t0 - 99.0)
    env["runs"][:] = [run, other]
    _refresh_until(env, clock, t0 + AFTER - 60, t_start=t0)
    before = swarm_out_follow.fingerprint(run, env)
    other_fp = swarm_out_follow.fingerprint(other, env)
    assert "quiet" not in before and "quiet" not in other_fp
    _refresh_until(env, clock, t0 + AFTER)
    after = swarm_out_follow.fingerprint(run, env)
    assert after == {**before, "quiet": int(t0 - 99.0)}
    assert swarm_out_follow._hash(after) != swarm_out_follow._hash(before)
    _refresh_until(env, clock, t0 + 3 * AFTER)
    assert swarm_out_follow.fingerprint(run, env) == after    # the minutes are not in it
    assert swarm_out_follow.fingerprint(other, env) == other_fp
    # events come again, then a later stall: a change of its own
    t1 = time.time()
    run["last_event_at"] = t1 - 7.0
    _refresh_until(env, clock, t1 + 60)
    assert "quiet" not in swarm_out_follow.fingerprint(run, env)
    _refresh_until(env, clock, t1 + AFTER)
    assert swarm_out_follow.fingerprint(run, env) == {**before, "quiet": int(t1 - 7.0)}


def test_a_wake_about_a_quiet_run_and_another_keeps_its_kind_and_adds_the_note(env, clock):
    t0 = time.time()
    quiet_run = _quiet_run(env, clock, t0, AFTER // 60 + 5)
    back = _row(DID2, state="stopped", reason="idle", stage="awaiting")
    env["runs"][:] = [quiet_run, back]
    router = _Router()
    assert asyncio.run(wake.wake_sessions(router)) == [SID]
    sent = router.sent[-1]
    assert sent["user_message"] == wake.WAKE_TEXT + wake.QUIET_NOTE.format(
        runs=f"{DID} (no new event for {AFTER // 60 + 5} minutes)")
    assert sent["row_metadata"]["wake"]["kind"] == "runs"


def test_every_refresh_puts_the_hives_time_on_a_running_row(tmp_path, monkeypatch, clock):
    """_compute_runs, with its readers replaced: the Hive's session report gives the time
    of a running session's last event; a waiting one, and an older Hive's, give none."""
    from core import machine_cost, swarm_out_live, swarm_out_results, swarm_out_settle
    monkeypatch.setattr(swarm_out, "_state_dir", lambda: tmp_path)
    monkeypatch.setattr(swarm_out, "_read_log", lambda: [
        {"dispatch_id": DID, "hive_id": "h1", "session_id": "hs1", "title": "W1"},
        {"dispatch_id": DID2, "hive_id": "h1", "session_id": "hs2", "title": "W2"},
        {"dispatch_id": "so_cccccccccccc", "hive_id": "h1", "session_id": "hs3", "title": "W3"}])
    monkeypatch.setattr(swarm_out, "_with_rounds", lambda r: r)
    monkeypatch.setattr(swarm_out, "_with_owners", lambda rows: rows)
    monkeypatch.setattr(swarm_out, "_run_scoped", lambda r: None)
    t0 = clock(time.time())

    async def statuses(errors):
        return {"h1": "running"}

    def entry(**kw):
        return {"streaming": False, "waiting_input": False, "activity": "streaming", "background_work": False,
                "last_event_at": None, **kw}

    async def hive(hive_id):
        return [], {"hs1": entry(last_event_at=t0 - AFTER), "hs2": entry(waiting_input=True,
                                                                           last_event_at=t0 - AFTER),
                    "hs3": entry()}, []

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
    rows = {r["dispatch_id"]: r for r in asyncio.run(swarm_out._compute_runs())["runs"]}
    assert rows[DID]["state"] == "running" and rows[DID]["last_event_at"] == t0 - AFTER
    assert rows[DID]["quiet_since"] == t0
    assert rows[DID2]["state"] == "waiting" and "last_event_at" not in rows[DID2]
    assert rows["so_cccccccccccc"]["state"] == "running" and "last_event_at" not in rows["so_cccccccccccc"]
    for k in range(1, AFTER // 60 + 1):
        clock(t0 + k * 60)
        rows = {r["dispatch_id"]: r for r in asyncio.run(swarm_out._compute_runs())["runs"]}
        assert silence.is_quiet(rows[DID]) is (k * 60 >= AFTER), k
    assert rc.actionable(rows[DID], [])
    assert not rc.actionable(rows["so_cccccccccccc"], [])


def test_the_quiet_threshold_is_above_the_silent_one():
    """A foreground tool call publishes only its start and its result; a foreground
    Bash call is capped at ten minutes by the CLI. Quiet comes well after silent."""
    assert silence.QUIET_AFTER_S > silence.SILENT_AFTER_S
