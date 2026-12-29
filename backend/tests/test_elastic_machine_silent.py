"""A run whose machine died in the middle and brought nothing back (core/carriers/agentcore
``silent_since``, core/swarm_out_results ``silence``, core/swarm_out_settle
``machine_silent``, core/swarm_out_actor ``discard_blocker``).

The case: the last heartbeat 23 minutes old, state.json still ``running``, no record, no
commits. The round read as stopped, but its run stayed ``running``: nobody was woken, the card
said it ran, and a discard was refused for up to eight hours.

Questions each test answers:
- does such a run, on the real refresh, become ``stopped`` / ``no_result`` once its store was
  read whole for INTERRUPTED_AFTER_S and not before, wake its session once, say so in its note
  and digest, offer the re-run, and may its agent discard it (which then settles it)?
- does it go back to ``running`` when the heartbeat comes back, with no end recorded, and is a
  second silence waited for anew and told as a change of its own?
- does a result that comes after all win, also when the heartbeat stays away?
- does it stay ``running`` with discard refused while what came back is not known: a read that
  failed, one that stopped short, or a store that still gains entries?
- is a round without a heartbeat that wrote nothing (``quiet``) read the same way, and does
  neither kind fall back to ``running`` as its lifetime passes?
- does a mark of an earlier round, or an end the round wrote itself, never count as silence?
"""
from __future__ import annotations

import asyncio
import dataclasses
import json
import time
from datetime import datetime, timezone

import pytest

from core import attention_authority, hive_records, session_pending, swarm_out, swarm_out_actor, swarm_out_follow
from core import swarm_out_results as sor
from core import swarm_out_settle as st
from core import swarm_out_wake
from core.carriers import agentcore as car
from tests.test_carriers_agentcore import DID, _to_s3, world  # noqa: F401
from tests.test_elastic_round_liveness import DONE, STALE_S, _beat, run  # noqa: F401

OWNER = "sess-agent"
WAIT = st.INTERRUPTED_AFTER_S


@pytest.fixture
def clock(monkeypatch):
    """The Host's own read times (``checked_at``), moved forward by *later*; the round's S3
    times stay real."""
    ahead = {"s": 0.0}
    monkeypatch.setattr(sor, "_now", lambda: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() + ahead["s"])))

    def later(seconds: float) -> None:
        ahead["s"] += seconds
    return later


@pytest.fixture
def refresh(world, monkeypatch):  # noqa: F811
    """One real refresh of the runs (``_compute_runs``), its due result check run to its end;
    then the refresh that shows it. The row as /runs has it."""
    async def statuses():
        return {"ac1": "running"}
    monkeypatch.setattr(swarm_out, "_hive_statuses", statuses)

    async def go(row: dict) -> dict:
        monkeypatch.setattr(swarm_out, "_read_log", lambda: [dict(row)])
        for _ in range(2):
            data = await swarm_out._compute_runs()
            while sor._tasks:
                await asyncio.gather(*list(sor._tasks))
        monkeypatch.setattr(swarm_out, "snapshot", lambda: data)
        [r] = data["runs"]
        return r
    return go


def _keys(r):
    return [a["key"] for a in r["actions"]]


def _nothing_written_since(world, monkeypatch, seconds):  # noqa: F811
    """S3 says every object of the round was last written *seconds* ago."""
    at, listed = datetime.fromtimestamp(time.time() - seconds, timezone.utc), world.s3.list_objects_v2

    def list_objects_v2(**kw):
        page = listed(**kw)
        return {**page, "Contents": [{**o, "LastModified": at} for o in page["Contents"]]}
    monkeypatch.setattr(world.s3, "list_objects_v2", list_objects_v2)


async def _silent(run, world, clock, refresh):  # noqa: F811
    """The run of the case, past the wait: (log row, handle, its /runs row)."""
    row, h, ws = await run(40 * 60)
    _beat(world, h, STALE_S + 30)
    await refresh(row)
    clock(WAIT)
    return row, h, ws, await refresh(row)


async def test_a_machine_that_died_with_nothing_back_is_stopped_after_a_short_wait(run, world, clock, refresh):  # noqa: F811
    row, h, _ws = await run(40 * 60)
    _beat(world, h, STALE_S + 30)
    r = await refresh(row)
    assert (r["state"], r["state_reason"], r["result_status"]) == ("stopped", "idle", "pending")
    assert r["stage"] == "running"                                   # just read: not told yet
    assert swarm_out_actor.discard_blocker(r) == "its final result is not here yet"
    clock(WAIT - 5)
    assert (await refresh(row))["stage"] == "running"
    clock(5)
    r = await refresh(row)
    assert (r["stage"], r["why"]) == ("stopped", "no_result")
    assert _keys(r) == ["rerun", "open_session", "discard"]
    assert r["end"] is None and "end" not in st.load(DID)            # an observation, no record
    since = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(r["silent_since"]))
    assert since in r["note"] and "What came back: nothing." in r["note"]
    assert swarm_out_follow.summary(r, {})["note"] == r["note"]
    # the session that answers for it may discard it, and it settles
    assert swarm_out_actor.discard_blocker(r) is None
    st.discard(DID, "its machine died")
    assert (await refresh(row))["settle"]["settled"]["outcome"] == "abandoned"


async def test_it_wakes_the_session_that_answers_for_it_once(run, world, clock, refresh, monkeypatch):  # noqa: F811
    monkeypatch.setattr(attention_authority, "session_confirmed", lambda sid: True)

    async def none(_sid):
        return 0
    monkeypatch.setattr(session_pending, "count_pending", none)
    sent = []

    class Router:
        def is_busy(self, _sid):
            return False

        def run_conversation(self, **kw):
            sent.append(kw["user_message"])

            async def gen():
                yield {"type": "accepted", "clientId": kw["client_id"]}
            return gen()
    row, h, _ws = await run(40 * 60)
    _beat(world, h, STALE_S + 30)
    await refresh(row)
    _block, shown = swarm_out_follow.digest(OWNER)
    swarm_out_follow.mark_seen(OWNER, shown)                          # it saw the run before
    assert await swarm_out_wake.wake_sessions(Router()) == []
    clock(WAIT)
    await refresh(row)
    assert await swarm_out_wake.wake_sessions(Router()) == [OWNER] and len(sent) == 1
    block, shown = swarm_out_follow.digest(OWNER)
    assert "no sign of life since" in block and f"swarm_out diagnose {DID}" in block
    swarm_out_follow.mark_seen(OWNER, shown)
    clock(60)
    await refresh(row)
    assert await swarm_out_wake.wake_sessions(Router()) == []         # one silence, one wake


async def test_a_heartbeat_that_comes_back_opens_the_run_again(run, world, clock, refresh):  # noqa: F811
    row, h, _ws, r = await _silent(run, world, clock, refresh)
    assert r["stage"] == "stopped"
    told = swarm_out_follow.fingerprint(r, {})
    _beat(world, h, 10)
    r = await refresh(row)
    assert (r["state"], r["stage"], r["why"], r["note"]) == ("running", "running", None, None)
    assert "silent_since" not in r and r["end"] is None
    assert "stop it first" in swarm_out_actor.discard_blocker(r)
    # silent again: waited for again, and a change of its own for whoever saw the first
    _beat(world, h, STALE_S + 5)
    assert (await refresh(row))["stage"] == "running"
    clock(WAIT)
    r = await refresh(row)
    assert r["stage"] == "stopped" and swarm_out_follow.fingerprint(r, {}) != told


async def test_a_result_that_comes_after_all_wins(run, world, clock, refresh, monkeypatch):  # noqa: F811
    row, h, ws, r = await _silent(run, world, clock, refresh)
    assert r["why"] == "no_result"
    hive_records.append(ws, h.run_ref, "turn", data=json.dumps({"rows": [{"id": "r1"}], "first_turn": True}).encode())
    _to_s3(world, ws, h.run_ref)
    monkeypatch.setattr(sor, "summarize", lambda *a, **k: dict(DONE))
    row["project_agent"] = {"returns": "answer"}
    r = await refresh(row)                                            # the heartbeat stays away
    assert (r["stage"], r["why"], r["note"]) == ("awaiting", None, None)
    assert not r["settle"]["machine_silent"]


@pytest.mark.parametrize("what", ["failed", "short", "growing"])
async def test_what_came_back_is_not_known_yet(run, world, clock, refresh, monkeypatch, what):  # noqa: F811
    row, h, ws = await run(40 * 60)
    _beat(world, h, STALE_S + 30)
    outputs = world.carrier.outputs

    async def read(*a, **kw):
        if what == "growing":
            hive_records.append(ws, h.run_ref, "file", data=b"x", path=f"Outputs/{DID}/r.md", listed=f"Outputs/{DID}/r.md")
            _to_s3(world, ws, h.run_ref)
        got = await outputs(*a, **kw)
        return {**got, **{"failed": {"error": "hive_silent", "drained": False}, "short": {"drained": False}}.get(what, {})}
    monkeypatch.setattr(world.carrier, "outputs", read)
    for _ in range(4):
        r = await refresh(row)
        assert r["stage"] == "running" and r["why"] is None
        assert swarm_out_actor.discard_blocker(r) == "its final result is not here yet"
        clock(WAIT)


async def test_a_round_that_wrote_nothing_reads_the_same_way(run, world, clock, refresh, monkeypatch):  # noqa: F811
    row, _h, _ws = await run(3 * 3600)                                # an image older than the heartbeat
    _nothing_written_since(world, monkeypatch, car.QUIET_END_S + 60)
    await refresh(row)
    clock(WAIT)
    r = await refresh(row)
    assert (r["state_reason"], r["stage"], r["why"]) == ("idle", "stopped", "no_result")


@pytest.mark.parametrize("beats", [True, False])
async def test_it_stays_stopped_as_the_lifetime_passes(run, world, clock, refresh, monkeypatch, beats):  # noqa: F811
    """Past the lifetime ``quiet`` is not looked for, and the round reads as expired some
    minutes before its result counts as lost: the run never reads as running in between."""
    row, h, _ws = await run(3 * 3600)
    if beats:
        _beat(world, h, STALE_S + 30)
    else:
        _nothing_written_since(world, monkeypatch, car.QUIET_END_S + 60)
    await refresh(row)
    clock(WAIT)
    assert (await refresh(row))["why"] == "no_result"
    monkeypatch.setattr(car, "MAX_RUN_S", 3 * 3600)                   # now past it, inside the grace
    r = await refresh(row)
    assert (r["stage"], r["why"], r["settle"]["result_lost"]) == ("stopped", "no_result", None)
    told = swarm_out_follow.fingerprint(r, {})
    row["rounds"] = [dataclasses.replace(h, opened_at=h.opened_at - car.WRITE_GRACE_S - 60).to_row()]
    r = await refresh(row)
    assert r["settle"]["result_lost"] and "nothing more will arrive" in r["note"]
    if beats:                                                         # the same silence: told once
        assert swarm_out_follow.fingerprint(r, {}) == told


async def test_a_turn_cut_off_keeps_its_own_reason(run, world, clock, refresh):  # noqa: F811
    _row, _h, _ws, r = await _silent(run, world, clock, refresh)
    kept = {**sor.load(DID), "no_record_since": "2026-12-01T00:00:00Z"}
    cut = {**r, "result": {"ended": "no_record", "provisional": True}}

    def shown(kept):
        d = st.derive(cut, kept)
        return {**cut, "stage": d["stage"], "why": d["why"],
                "settle": {k: d[k] for k in ("why_not", "machine_silent", "result_lost", "settled")}}
    now, before = shown(kept), shown({**kept, "silence": None})
    assert (now["stage"], now["why"]) == ("stopped", "no_record")
    # its silence is confirmed a look later: no second change to be told of, and nothing holds a discard
    assert now["settle"]["machine_silent"] and not before["settle"]["machine_silent"]
    assert swarm_out_follow.fingerprint(now, {}) == swarm_out_follow.fingerprint(before, {})
    assert swarm_out_actor.discard_blocker(now) is None


async def test_only_this_rounds_silence_counts(run, world, clock, refresh):  # noqa: F811
    row, h, _ws, r = await _silent(run, world, clock, refresh)
    kept = sor.load(DID)
    assert st.machine_silent(r, kept)
    # silent anew since then, its store not read again yet: what the first silence showed is no proof
    assert st.machine_silent({**r, "silent_since": r["silent_since"] + 60}, kept) is None
    later = dataclasses.replace(h, round=2, run_ref=car.session_id_for(DID, 2))
    assert st.machine_silent({**r, "rounds": [h.to_row(), later.to_row()]}, kept) is None
    # the round says itself that it ended: its result is on its way, however long it was silent
    world.s3.put(f"bridge/{h.run_ref}/state.json", {"state": "ended"})
    assert await world.carrier.state(h) == ("stopped", "idle")
    assert world.carrier.silent_since(h) is None
