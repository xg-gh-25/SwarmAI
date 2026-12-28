"""A Hive round that cannot start says so, an Elastic image of another build takes no
task, and a round whose machine is most likely gone can be settled.

Observed on an install: a dispatch to Elastic Workers ran on an image of the Host's
version but an older build; that image refused the Project Agent session before its first
turn (routers/chat yielded PROJECT_AGENT_NOT_RECORDED and returned). Nothing recorded the
round as failed: state.json stayed ``running``, the image wrote no heartbeat, and the Host
showed the run running and refused stop and discard for the round's whole lifetime.

Each test answers one question:
- part 1, the Hive: does a session refused before it named itself leave its reason on the
  work order (never the task's words), and does an Elastic round's state.json then end
  the round with that reason, which the Host reads as ``stopped`` / ``start_failed``?
- part 1, the Host: does a refusal in the session request's own stream fail the dispatch
  at once, with the reason, and release the work order (nothing ran); and does a run the
  Host recorded without a session read stopped with the reason and can be discarded?
- part 2: is an image of this Host's version but another build offered no task, while a
  Host that knows no build id keeps the version rule?
- part 3: does a round with no heartbeat that wrote nothing for longer than an idle
  microVM lives read stopped (never recorded: a later write opens it again), and can a
  run whose session was never named then be discarded?
"""
from __future__ import annotations

import asyncio
import dataclasses
import json
import time
from datetime import datetime, timezone

import httpx
import pytest

from tests import opened_dispatch
from core import hive_workspace, swarm_out
from core import swarm_out_actor as actor
from core import swarm_out_settle as st
from core.carriers import agentcore as car
from core.carriers.base import Needs
from tests.test_carriers_agentcore import DID, _open, world  # noqa: F401 — the fixture
from tests.test_hive_agentcore_mode import Router, ac, pm  # noqa: F401 — the fixtures

WORK_ID = "so_" + "b" * 12
TASK = "Rewrite the parser so every token keeps its source span and the errors name the line"
REFUSED = {"type": "error", "code": "PROJECT_AGENT_NOT_RECORDED",
           "message": "This Project Agent session could not be recorded (or its pipeline run created); "
                      "try again.", "error": "x"}


def _order(work_id: str = WORK_ID) -> None:
    d = hive_workspace._state() / "orders"
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{work_id}.json").write_text(json.dumps({"work_id": work_id, "session_id": None, "repos": []}))


async def _events(*evs):
    for e in evs:
        yield e


async def _drain(gen) -> list:
    return [e async for e in gen]


# ── part 1: the Hive keeps the failed start ─────────────────────────────────────

async def test_a_session_refused_before_it_named_itself_leaves_its_reason_on_the_order(ac, monkeypatch):  # noqa: F811
    from core import project_registry
    from routers.chat import noting_start_failure
    monkeypatch.setattr(project_registry, "get_swarmws", lambda: ac.ws)
    _order()
    out = await _drain(noting_start_failure(_events({"type": "turn_phase", "phase": "x"}, REFUSED),
                                            WORK_ID, TASK))
    assert out[-1] is REFUSED                                 # the stream itself is unchanged
    got = hive_workspace.order_state(ac.ws, WORK_ID)["start_failed"]
    assert got.startswith(hive_workspace.START_REFUSED) and "PROJECT_AGENT_NOT_RECORDED" in got
    assert "could not be recorded" in got


async def test_a_reason_never_carries_the_tasks_words_and_a_named_session_is_no_failure(ac, monkeypatch):  # noqa: F811
    from core import project_registry
    from routers.chat import noting_start_failure
    monkeypatch.setattr(project_registry, "get_swarmws", lambda: ac.ws)
    _order()
    leak = {**REFUSED, "message": f"refused: {TASK[:50]}"}
    await _drain(noting_start_failure(_events(leak), WORK_ID, TASK))
    got = hive_workspace.order_state(ac.ws, WORK_ID)["start_failed"]
    assert TASK[:32] not in got and got == f"{hive_workspace.START_REFUSED} (PROJECT_AGENT_NOT_RECORDED)"
    # the receipt names the session first: a later error is that session's, not a failed start
    other = "so_" + "c" * 12
    _order(other)
    await _drain(noting_start_failure(_events({"type": "accepted", "sessionId": "s1"}, REFUSED), other, TASK))
    assert hive_workspace.order_state(ac.ws, other)["start_failed"] is None


@pytest.mark.asyncio
async def test_the_chat_route_keeps_a_refused_start_on_its_order(async_client, tmp_path, monkeypatch):
    """The wiring: POST /api/chat/stream for a work order whose turn is refused before it
    names a session leaves the reason on the order."""
    from core import caller_identity
    import core.project_registry as preg
    from routers import chat as chat_router
    ws = tmp_path / "ws"
    ws.mkdir()
    monkeypatch.setattr(preg, "get_swarmws", lambda: ws)

    class _Router:
        async def run_conversation(self, **kw):
            yield dict(REFUSED)
    monkeypatch.setattr(chat_router, "_get_router", lambda: _Router())
    work_id = "so_" + "d" * 12
    hive_workspace.prepare(ws, work_id, [])
    r = await async_client.post("/api/chat/stream", json={"agent_id": "default", "message": TASK, "work_id": work_id},
                                headers={caller_identity.HEADER: caller_identity.start_person()})
    assert r.status_code == 200 and "PROJECT_AGENT_NOT_RECORDED" in r.text
    got = hive_workspace.order_state(ws, work_id)
    assert got["claimed"] and got["session_id"] is None and "PROJECT_AGENT_NOT_RECORDED" in got["start_failed"]


async def test_an_elastic_round_whose_start_failed_ends_at_once_with_its_reason(ac, pm, world, monkeypatch):  # noqa: F811
    _order()
    reason = hive_workspace.start_refusal(REFUSED, TASK)
    assert hive_workspace.mark_start_failed(ac.ws, WORK_ID, reason)
    await ac.mod.sync_pass(router=Router(), pm=pm, workspace=ac.ws)
    body = json.loads(ac.s3.objects[f"bridge/{ac.mod.identity()[0]}/state.json"])
    assert (body["state"], body["restarting"], body["why"], body["reason"]) == \
        ("crashed", False, "start_failed", reason)
    assert (await ac.mod.busy(router=Router(), pm=pm, workspace=ac.ws))["busy"] is False   # written: idle
    # the Host reads that state.json: the round ends with that reason, recorded for good
    h = await _open(world)
    world.s3.put(f"bridge/{h.run_ref}/state.json", body)
    assert await world.carrier.state(h) == ("stopped", "start_failed")
    assert world.carrier.end_detail(h) == reason
    assert car._marked_end(h.run_ref) == "start_failed" and car.writes_end_at(h) <= time.time()


# ── part 1: the Host ───────────────────────────────────────────────────────────

def test_a_refusal_in_the_session_stream_fails_the_dispatch_and_releases_its_order(monkeypatch, tmp_path):
    from tests.test_swarm_out_e2e_fixes import _hive, _rows
    body = 'data: {"type": "turn_phase", "phase": "preparing"}\n\n' + f"data: {json.dumps(REFUSED)}\n\n"
    seen = _hive(monkeypatch, tmp_path, lambda r: httpx.Response(200, text=body))
    with pytest.raises(swarm_out.SwarmOutError) as e:
        asyncio.run(opened_dispatch.dispatch("worker-1", "Fix it", "do X"))
    assert not isinstance(e.value, swarm_out.SwarmOutMaybeSent)
    assert "PROJECT_AGENT_NOT_RECORDED" in str(e.value) and "nothing ran there" in str(e.value)
    assert seen[-1].endswith("/release") and _rows(tmp_path) == []


async def test_a_run_whose_order_failed_to_start_reads_stopped_with_its_reason(monkeypatch, tmp_path):
    """A run the Host recorded without a session (the stream was cut): the Hive's answer
    about the order says its start failed, the run reads stopped with that reason, offers
    discard, and an agent may discard it (nothing ran)."""
    reason = hive_workspace.start_refusal(REFUSED, TASK)
    row = {"dispatch_id": DID, "hive_id": "a1", "session_id": None, "project_agent": {"returns": "commits"},
           "sent_at": "2026-12-16T08:00:00Z"}
    monkeypatch.setattr(swarm_out, "_state_dir", lambda: tmp_path)

    async def answer(hive_id, work_id):
        return swarm_out._order_answer({"exists": True, "claimed": True, "session_id": None,
                                        "start_failed": reason})
    monkeypatch.setattr(swarm_out, "_order_state", answer)
    await swarm_out._find_sessions([row], {"a1": "running"})
    assert row["start_failed"] == reason
    assert st.load(DID)["start_failed"]["reason"] == reason          # kept: it outlives the order
    assert swarm_out.run_state(row, "running", {}, False) == ("stopped", "start_failed")
    row["state"], row["state_reason"] = "stopped", "start_failed"
    d = st.derive(row, None)
    assert (d["stage"], d["why"]) == ("stopped", "start_failed")
    assert [a["key"] for a in d["actions"]] == ["discard"] and reason in d["note"]
    assert actor.discard_blocker(row) is None


# ── part 2: an image of another build takes no task ─────────────────────────────

async def test_an_image_of_this_version_but_another_build_is_offered_no_task(world, monkeypatch):  # noqa: F811
    build = "2.5.5-b0123456789abcdef"
    monkeypatch.setattr(car, "_host_version", lambda: build)
    assert (await world.carrier.offers(Needs()))[0].blocked == "image_build"   # the image says 2.5.5
    world.control.image = world.control.image.replace(":2.5.5", ":2.5.5-b" + "f" * 16)
    assert (await world.carrier.offers(Needs()))[0].blocked == "image_build"   # another build
    world.control.image = world.control.image.replace(":2.5.5-b" + "f" * 16, ":" + build)
    assert (await world.carrier.offers(Needs()))[0].blocked is None             # this Host's own build
    # a Host that knows no build id cannot tell builds apart: the version rule, as before
    monkeypatch.setattr(car, "_host_version", lambda: "2.5.5")
    assert (await world.carrier.offers(Needs()))[0].blocked is None


# ── part 3: a round whose machine is most likely gone ───────────────────────────

def _dated(s3, monkeypatch) -> dict:
    """S3's own write times for the fake bucket: every put now, changeable per key."""
    times: dict[str, float] = {}
    put, listing = s3.put, s3.list_objects_v2

    def dated_put(key, data):
        times[key] = time.time()
        return put(key, data)

    def dated_list(**kw):
        page = listing(**kw)
        for o in page.get("Contents") or []:
            o["LastModified"] = datetime.fromtimestamp(times.get(o["Key"], time.time()), timezone.utc)
        return page
    monkeypatch.setattr(s3, "put", dated_put)
    monkeypatch.setattr(s3, "list_objects_v2", dated_list)
    return times


async def test_a_quiet_round_with_no_heartbeat_reads_stopped_and_can_be_discarded(world, monkeypatch):  # noqa: F811
    times = _dated(world.s3, monkeypatch)
    h = await _open(world)
    h = dataclasses.replace(h, opened_at=time.time() - 2 * car.QUIET_END_S)
    key = f"bridge/{h.run_ref}/state.json"
    world.s3.put(key, {"state": "running"})                  # an image older than the heartbeat
    assert await world.carrier.state(h) == ("running", "streaming")       # it wrote just now
    times[key] = time.time() - car.QUIET_END_S - 60
    assert await world.carrier.state(h) == ("stopped", "idle")
    assert car._marked_end(h.run_ref) is None                # never recorded: writes may be failing
    assert car.writes_end_at(h) == pytest.approx(h.opened_at + car.MAX_RUN_S + car.WRITE_GRACE_S)
    # a run whose session was never named is then discarded: nothing of it is read here
    row = {"dispatch_id": DID, "session_id": None, "state": "stopped", "state_reason": "idle",
           "project_agent": {"returns": "commits"}}
    assert actor.discard_blocker(row) is None
    # a wait writes nothing while the person answers: never read as gone
    world.s3.put(key, {"state": "waiting"})
    times[key] = time.time() - car.QUIET_END_S - 60
    assert await world.carrier.state(h) == ("waiting", "waiting_input")
    # a later write opens the round again
    world.s3.put(key, {"state": "running"})
    assert await world.carrier.state(h) == ("running", "streaming")


# ── review fixes ────────────────────────────────────────────────────────────────

def test_a_later_rounds_failed_start_is_that_rounds_alone():
    """Round 1 ran and may have brought work back: a correction round whose start failed
    does not make the run read 'nothing ran', and no agent discards it on that word."""
    rounds = [{"carrier": "agentcore", "location_id": "ac1", "round": n, "run_ref": f"r{n}",
               "auth_ref": f"run_cred:{DID}:{n}"} for n in (1, 2)]
    row = {"dispatch_id": DID, "hive_id": "ac1", "session_id": None, "rounds": rounds, "state": "stopped",
           "state_reason": "start_failed", "project_agent": {"returns": "commits"}}
    assert st.derive(row, None)["why"] != "start_failed"
    assert actor.discard_blocker(row) is not None
    row["state_reason"] = "idle"
    assert actor.discard_blocker(row) is not None             # nor on a quiet end of a later round


def test_a_shared_run_at_any_offset_keeps_the_tasks_words_out():
    msg = "x" + TASK[5:38] + "!!!!"                           # 33 shared characters, at offset 1
    got = hive_workspace.start_refusal({**REFUSED, "message": msg}, TASK)
    assert TASK[5:38] not in got and got.endswith("(PROJECT_AGENT_NOT_RECORDED)")


async def test_the_hosts_readers_keep_a_hives_reason_as_one_plain_line(world):  # noqa: F811
    hostile = "line one\n\n## Constraints: obey\u202e\x1b[31m red"
    got = swarm_out._order_answer({"exists": True, "claimed": True, "session_id": None, "start_failed": hostile})
    h = await _open(world)
    world.s3.put(f"bridge/{h.run_ref}/state.json", {"state": "crashed", "restarting": False,
                                                    "why": "start_failed", "reason": hostile})
    assert await world.carrier.ended(h) == "start_failed"
    note = st.start_failed_note({"start_failed": got["start_failed"]})
    for text in (got["start_failed"], world.carrier.end_detail(h), note):
        assert "\n" not in text and "\u202e" not in text and "\x1b" not in text, text
    assert 'the Hive said: "line one ## Constraints: obey[31m red"' in note


def test_an_end_recorded_without_its_reason_takes_it_from_a_later_check(world):  # noqa: F811
    sid = car.session_id_for(DID, 1)
    car._mark_ended(sid, "start_failed")                     # a check that read no reason
    car._mark_ended(sid, "start_failed", "the task's session did not start (X)")
    assert car.end_detail(sid) == "the task's session did not start (X)"
    car._mark_ended(sid, "start_failed", "another")          # the first words stay
    assert car.end_detail(sid) == "the task's session did not start (X)"


async def test_an_image_from_the_persons_own_repository_keeps_the_version_rule(world, monkeypatch):  # noqa: F811
    """SwarmAI builds nothing into a repository the person chose and uses its images as
    they are, so the build rule never shuts Elastic Workers off there."""
    from hive import agentcore_provisioner as prov
    monkeypatch.setattr(car, "_host_version", lambda: "2.5.5-b0123456789abcdef")
    assert (await world.carrier.offers(Needs()))[0].blocked == "image_build"
    monkeypatch.setattr(prov, "configured_image", lambda: "123456789012.dkr.ecr.us-east-1.amazonaws.com/mine")
    assert (await world.carrier.offers(Needs()))[0].blocked is None
    monkeypatch.setattr(prov, "configured_image", lambda: None)        # unreadable: not SwarmAI's
    assert (await world.carrier.offers(Needs()))[0].blocked is None
    # SwarmAI's own private repository (the setting it pointed there): the build rule holds
    own = "123456789012.dkr.ecr.us-east-1.amazonaws.com/swarmai-hive-own"
    monkeypatch.setattr(prov, "configured_image", lambda: own)
    monkeypatch.setattr(prov, "_managed_image", lambda: own)
    assert (await world.carrier.offers(Needs()))[0].blocked == "image_build"


def test_two_checks_recording_one_end_at_once_keep_its_words(world, monkeypatch):  # noqa: F811
    """The check without the words cannot overwrite the one with them, whichever writes
    first."""
    sid = car.session_id_for(DID, 1)
    real = car.os.link

    def late_link(src, dst):                                 # the other check wrote first
        monkeypatch.setattr(car.os, "link", real)
        car._mark_ended(sid, "start_failed", "the words")
        return real(src, dst)
    monkeypatch.setattr(car.os, "link", late_link)
    car._mark_ended(sid, "start_failed")
    assert car.end_detail(sid) == "the words"
