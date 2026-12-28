"""What a session is told about where its work can run (core/placement_state).

Questions: (1) does one read of the machines, made in the refresh loop with or without a
dispatch log, give every reader the machines with room, by one predicate; (2) does the Hive line
come on the first query, not again while the set is the same, again when it changes, and once
when none has room; (3) do another tab's words and the Hives' names stay out of a group channel,
another person's DM, a worker and a session nobody watches; (4) does a person without a Hive see
nothing new; (5) does building a turn or a prompt read memory only; (6) does ``swarm_out stay``
record the calling session's turn?
"""
from __future__ import annotations

import asyncio
import json
import sqlite3
import time
import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from core import placement_record, placement_state as ps, prompt_parts, session_registry, session_router as sr, swarm_out
from core.awake_clock import awake_time
from core.extraction_patterns import is_noise_entry
from core.injected_blocks import SESSION_CONTEXT_HEADER, strip_injected_blocks
from core.placement_state import Machine
from core.session_unit import SessionState, SessionUnit
from tests import _ssh_machine_store as hive_store

OWNER_DM = {"channel_type": "slack", "is_owner": True, "chat_type": "im",
            "sender_identity": {"permission_tier": "owner"}}
GROUP = {**OWNER_DM, "chat_type": "channel", "is_group": True}
OTHER_DM = {"channel_type": "slack", "is_owner": False, "chat_type": "im",
            "sender_identity": {"permission_tier": "trusted", "external_id": "U2"}}


@pytest.fixture(autouse=True)
def _no_facts(monkeypatch):
    monkeypatch.setattr(ps, "_FACTS", None)
    monkeypatch.setattr(ps, "_CHANNELS", set())


def _facts(monkeypatch, *machines, runs=0, age=0.0, has_hive=True, channels=()):
    monkeypatch.setattr(ps, "_FACTS", ps.Facts(time.time() - age, tuple(machines), runs, has_hive,
                                               frozenset(channels)))


ELASTIC, DESK = Machine("elastic", "agentcore", False), Machine("desk-1", "ssh", True)


# ── one read, one predicate ──────────────────────────────────────────────────

ROWS = [
    {"name": "h-room", "alias": "Big One", "status": "running", "carrier": "ec2", "load_runs": 1, "capacity": 2},
    {"name": "h-full", "status": "running", "carrier": "ec2", "load_runs": 2, "capacity": 2},
    {"name": "h-off", "status": "stopped", "carrier": "ec2"},
    {"name": "elastic", "status": "ready", "carrier": "agentcore"},
    {"name": "desk", "status": "running", "carrier": "ssh", "private": True},
    {"name": "desk-lapsed", "status": "running", "carrier": "ssh", "private": True, "blocked": "signin_expired"},
    {"name": "desk-down", "status": "running", "carrier": "ssh", "private": True, "blocked": "unreachable"},
]


def test_the_hint_and_the_facts_use_one_predicate(monkeypatch):
    from core.run_protocol import child_cli, cli_commands
    monkeypatch.setattr(child_cli, "_http", lambda *a, **kw: {"hives": ROWS})
    ps.note({"hives": ROWS, "open_runs": 3})
    assert cli_commands._running_hives() == ["h-room", "elastic", "desk", "desk-lapsed"]
    assert [m.name for m in ps.current().machines] == ["Big One", "elastic", "desk", "desk-lapsed"]
    # a lapsed sign-in keeps private work away: such a machine is not named as reaching it
    assert [m.name for m in ps.current().machines if m.private] == ["desk"]
    monkeypatch.setattr(ps, "can_take", lambda row: row["name"] == "h-off")
    ps.note({"hives": ROWS})
    assert cli_commands._running_hives() == ["h-off"] == [m.name for m in ps.current().machines]


def test_old_facts_say_nothing(monkeypatch):
    _facts(monkeypatch, ELASTIC, age=ps.FRESH_S - 5)
    assert ps.current() is not None
    _facts(monkeypatch, ELASTIC, age=ps.FRESH_S + 5)
    assert ps.current() is None


def _one_pass(monkeypatch):
    async def stop(_s):
        raise asyncio.CancelledError
    from core import ship_ledger, swarm_out_wake, swarm_run_conductor
    for mod, name in ((swarm_out_wake, "wake_sessions"), (ship_ledger, "refresh_bound"),
                      (swarm_run_conductor, "end_children")):
        monkeypatch.setattr(mod, name, AsyncMock(return_value=False))
    monkeypatch.setattr(swarm_out, "_WAKE", None)
    monkeypatch.setattr(swarm_out, "_SHIP", None)
    monkeypatch.setattr(swarm_out.asyncio, "sleep", stop)
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(swarm_out.run_refresh_loop())


def test_the_loop_reads_the_machines_of_a_person_who_never_dispatched(tmp_path, monkeypatch):
    from core.carriers import ssh
    db = hive_store.make(tmp_path, monkeypatch)
    with sqlite3.connect(db) as c:
        c.execute("CREATE TABLE channel_sessions (id TEXT, session_id TEXT)")
        c.execute("INSERT INTO channel_sessions VALUES ('c1', 'sess-slack')")
    monkeypatch.setattr(ssh, "machine_reason", lambda _id, now=None: None)
    hive_store.add(db, "s1", "desk", carrier="ssh", instance_type="x86_64 · 4 vCPU · 15 GB",
                   carrier_config=hive_store.ssh_config())
    hive_store.add(db, "s2", "lab", carrier="ssh", instance_type="x86_64 · 4 vCPU · 15 GB",
                   carrier_config=hive_store.ssh_config(28412, reaches_private=False))
    hive_store.add(db, "e1", "elastic", carrier="agentcore", instance_type="agentcore", status="ready")
    assert not swarm_out._log_path().exists()
    _one_pass(monkeypatch)
    got = {m.name: (m.carrier, m.private) for m in ps.current().machines}
    assert got == {"desk": ("ssh", True), "lab": ("ssh", False), "elastic": ("agentcore", False)}
    assert ps.current().channel_sessions == {"sess-slack"}


def test_a_failing_refresh_of_the_runs_does_not_keep_the_machines_from_being_read(monkeypatch, tmp_path):
    monkeypatch.setattr(swarm_out, "_state_dir", lambda: tmp_path)
    swarm_out._log_path().write_text("{}\n")
    monkeypatch.setattr(swarm_out, "refresh_runs", AsyncMock(side_effect=OSError("disk")))
    monkeypatch.setattr(swarm_out, "hives", AsyncMock(return_value={"hives": ROWS[:1], "open_runs": 1}))
    monkeypatch.setattr(swarm_out, "_channel_sessions", AsyncMock(return_value=[]))
    _one_pass(monkeypatch)
    assert [m.name for m in ps.current().machines] == ["Big One"]
    # and the other way round: a failing read leaves the last facts and the loop alive
    monkeypatch.setattr(swarm_out, "hives", AsyncMock(side_effect=sqlite3.OperationalError("locked")))
    _one_pass(monkeypatch)
    assert [m.name for m in ps.current().machines] == ["Big One"]
    # one that hangs is given up, and which sessions are a channel's must be known to say anything
    monkeypatch.setattr(swarm_out, "FACTS_TIMEOUT_S", 0.05)
    monkeypatch.setattr(ps, "_FACTS", None)
    monkeypatch.setattr(swarm_out, "hives", lambda: asyncio.Event().wait())
    _one_pass(monkeypatch)
    monkeypatch.setattr(swarm_out, "hives", AsyncMock(return_value={"hives": ROWS[:1]}))
    monkeypatch.setattr(swarm_out, "_channel_sessions", AsyncMock(side_effect=sqlite3.OperationalError("x")))
    _one_pass(monkeypatch)
    assert ps.current() is None


def test_hives_counts_this_hosts_runs(tmp_path, monkeypatch):
    hive_store.make(tmp_path, monkeypatch)
    monkeypatch.setattr(swarm_out, "open_runs_by_hive", lambda strict=False, executing=False: {"a": 2, "b": 1})
    assert asyncio.run(swarm_out.hives())["open_runs"] == 3


# ── the Hive line ────────────────────────────────────────────────────────────

def test_the_line_is_said_when_the_set_changes_and_only_then(monkeypatch):
    u = SessionUnit(session_id="s", agent_id="default")
    _facts(monkeypatch, ELASTIC, DESK, runs=3)
    at = time.strftime("%H:%M", time.localtime(ps._FACTS.at))
    first = sr._decide_hive_block(u, True, first_query=True)
    assert first == (f"Hives with room (as of {at}): elastic; desk-1 (private network). 3 runs out. "
                     "Where a task runs: AGENT R1.")
    _facts(monkeypatch, DESK, ELASTIC, runs=9)                               # load and order: no news
    assert sr._decide_hive_block(u, True, first_query=False) is None
    _facts(monkeypatch, ELASTIC, Machine("desk-1", "ssh", False), runs=1)    # its private access went
    assert "elastic; desk-1. 1 run out." in sr._decide_hive_block(u, True, first_query=False)
    _facts(monkeypatch)
    assert sr._decide_hive_block(u, True, first_query=False).startswith("No Hive has room now (as of ")
    assert sr._decide_hive_block(u, True, first_query=False) is None         # once
    _facts(monkeypatch, ELASTIC)
    assert "elastic" in sr._decide_hive_block(u, True, first_query=False)
    assert "elastic" in sr._decide_hive_block(u, True, first_query=True)     # a new subprocess


def test_unknown_or_old_facts_change_nothing(monkeypatch):
    u = SessionUnit(session_id="s", agent_id="default")
    assert sr._decide_hive_block(u, True, first_query=True) is None
    _facts(monkeypatch, ELASTIC)
    assert sr._decide_hive_block(u, True, first_query=False)
    _facts(monkeypatch, age=ps.FRESH_S + 5)
    assert sr._decide_hive_block(u, True, first_query=False) is None         # not "none has room"
    _facts(monkeypatch, ELASTIC)
    assert sr._decide_hive_block(u, True, first_query=False) is None


def test_a_compaction_forgets_the_line(monkeypatch):
    from core.streaming_orchestrator import StreamingOrchestrator
    u = SessionUnit(session_id="s", agent_id="default")
    u.state = SessionState.STREAMING
    u._hook_session_context = {}
    _facts(monkeypatch, ELASTIC)
    sr._decide_hive_block(u, True, first_query=True)

    def compact():
        StreamingOrchestrator(u)._compaction_events("compact_boundary", {"compact_metadata": {"trigger": "auto"}})
    compact()
    assert "elastic" in sr._decide_hive_block(u, True, first_query=False)
    compact()
    _facts(monkeypatch)                     # it filled up since: the summary may still name it
    assert sr._decide_hive_block(u, True, first_query=False).startswith("No Hive has room now")
    assert sr._decide_hive_block(u, True, first_query=False) is None
    new = SessionUnit(session_id="s2", agent_id="default")
    new.state, new._hook_session_context = SessionState.STREAMING, {}
    StreamingOrchestrator(new)._compaction_events("compact_boundary", {"compact_metadata": {"trigger": "auto"}})
    assert sr._decide_hive_block(new, True, first_query=False) is None      # never told: nothing to take back


@pytest.mark.asyncio
async def test_a_compaction_the_app_asks_for_forgets_it_too(monkeypatch):
    from tests.test_context_usage_authority import _Script, _sys, _unit
    unit = _unit()
    unit.state = SessionState.IDLE
    _facts(monkeypatch, ELASTIC)
    assert sr._decide_hive_block(unit, True, first_query=True)
    unit._last_ui_block = "## Current UI State\nx"
    client = MagicMock(query=AsyncMock())
    client.receive_response = lambda: _Script([_sys("compact_boundary", compact_metadata={"post_tokens": 9})])
    unit._client = client
    assert (await unit.compact())["success"] is True
    assert "elastic" in sr._decide_hive_block(unit, True, first_query=False) and unit._last_ui_block is None


def test_the_line_is_not_taken_for_what_the_person_typed(monkeypatch):
    u = SessionUnit(session_id="s", agent_id="default")
    _facts(monkeypatch, ELASTIC)
    line = sr._decide_hive_block(u, True, first_query=True)
    _facts(monkeypatch)
    none = sr._decide_hive_block(u, True, first_query=False)
    for block in (line, none):
        assert "\n" not in block and strip_injected_blocks(f"{block}\n\nfix the build") == "fix the build"
        assert is_noise_entry(block)                            # nor kept as knowledge
    assert not is_noise_entry("Hives with room take a run at once; a stopped one starts first")


# ── through the real run_conversation ────────────────────────────────────────

SESSION_BLOCK = "## My North Star\nNS\n\n`agent=A`"


def _router():
    def build(**kw):
        if kw.get("cached_system_prompt") is None:
            kw["agent_config"]["_session_context_block"] = SESSION_BLOCK
        return MagicMock(model="test", system_prompt="STABLE")
    pb = MagicMock()
    pb.build_options = AsyncMock(side_effect=build)
    return sr.SessionRouter(prompt_builder=pb, config=MagicMock())


async def _turn(router, sid, text, during=None, ends_in=SessionState.IDLE, **kw):
    """One real send with only the CLI scripted; returns the query it was given."""
    unit = router.get_or_create_unit(sid, "default")
    sent = []

    async def gen(query_content, options, *_a, **_k):
        sent.append(query_content)
        unit._spawned_sender_key = _k["sender_key"]         # what a spawn records
        if unit.state == SessionState.COLD:
            unit._transition(SessionState.IDLE)
        unit._reset_turn_state()
        unit._transition(SessionState.STREAMING)
        prompt_parts.begin_turn(unit, _k.get("carries"))
        prompt_parts.delivered(unit)              # the query is written
        yield {"type": "session_start", "sessionId": sid}
        if during:
            during(unit)
        yield {"type": "result", "sessionId": sid, "durationMs": 1, "totalCostUsd": 0}
        unit._client = object()
        unit._last_turn_clean = True
        unit._transition(ends_in)

    with patch.object(SessionUnit, "send", side_effect=gen), \
            patch.object(sr, "_maybe_inject_recall", AsyncMock(return_value=None)), \
            patch.object(sr, "_dispatch_digest", lambda s: (None, {})):
        async for _ in router.run_conversation(agent_id="default", user_message=text, session_id=sid,
                                               client_id=f"c-{uuid.uuid4()}", **kw):
            pass
    return sent[0]


@pytest.mark.asyncio
async def test_the_first_query_carries_the_line_and_the_next_only_a_change(monkeypatch):
    _facts(monkeypatch, ELASTIC)
    router, sid = _router(), f"place-{uuid.uuid4()}"
    q1 = await _turn(router, sid, "first")
    unit = router.get_unit(sid)
    assert q1.startswith("Hives with room (as of ") and strip_injected_blocks(q1) == "first"
    assert q1.startswith(prompt_parts.given(unit)["hives"]["text"])      # the prompt panel shows it too
    assert await _turn(router, sid, "second") == "second"
    _facts(monkeypatch, ELASTIC, DESK)
    q3 = await _turn(router, sid, "third")
    assert "desk-1 (private network)" in q3 and q3.endswith("\n\nthird")


@pytest.mark.asyncio
@pytest.mark.parametrize("where,told", [(None, True), (OWNER_DM, True), (GROUP, False), (OTHER_DM, False)])
async def test_only_the_owners_own_chats_get_the_line(monkeypatch, where, told):
    from core.placement_nudge import AUDIENCE_KEY
    _facts(monkeypatch, ELASTIC)
    router, sid = _router(), f"place-{uuid.uuid4()}"
    q = await _turn(router, sid, "hello", **({"channel_context": where} if where else {}))
    assert ("elastic" in str(q)) is told
    assert router.get_unit(sid)._hook_session_context[AUDIENCE_KEY] is told     # the reminder's audience too


@pytest.mark.asyncio
async def test_a_session_nobody_watches_and_a_worker_are_told_nothing(monkeypatch):
    _facts(monkeypatch, ELASTIC, has_hive=True)
    router = _router()
    q = await _turn(router, f"place-{uuid.uuid4()}", "go", agent_config={"id": "default", "unattended": True})
    assert "elastic" not in str(q)
    unit = SessionUnit(session_id="s", agent_id="default")
    assert sr._placement_audience(unit, None, {}) is True
    monkeypatch.setenv("SWARMAI_MODE", "hive")
    assert sr._placement_audience(unit, None, {}) is False
    assert "elastic" not in str(await _turn(router, f"place-{uuid.uuid4()}", "go"))


@pytest.mark.asyncio
@pytest.mark.parametrize("origin", ["system", "person"])
async def test_a_channels_session_is_told_nothing_on_a_message_that_names_no_channel(monkeypatch, origin):
    """A wake, a drained message or the person typing in the app goes into the transcript the
    group's next reply is made from. The session is known as a channel's from this process, and
    after a restart from the last facts."""
    from core.placement_nudge import AUDIENCE_KEY
    _facts(monkeypatch, ELASTIC)
    router, sid = _router(), f"place-{uuid.uuid4()}"
    await _turn(router, sid, "send this out", channel_context=GROUP)
    q = await _turn(router, sid, "a run needs you", input_origin=origin)
    assert SESSION_CONTEXT_HEADER in q and "elastic" not in q        # a first query, nothing told
    told = router._prompt_builder.build_options.await_args.kwargs["agent_config"][sr.TELL_HIVES_KEY]
    assert told is False and router.get_unit(sid)._hook_session_context[AUDIENCE_KEY] is False
    again = _router()                                                  # a restart: a new unit
    _facts(monkeypatch, ELASTIC, channels=[sid])
    assert "elastic" not in await _turn(again, sid, "a run needs you", input_origin=origin)
    monkeypatch.setattr(ps, "_FACTS", None)                            # not known yet: no
    assert sr._placement_audience(SessionUnit(session_id="s", agent_id="default"), None, {}) is False


@pytest.mark.asyncio
@pytest.mark.parametrize("rotated", [False, True])
async def test_a_session_the_gateway_just_made_is_a_channels_before_any_read_finds_it(monkeypatch, rotated):
    """A group message the bot only records makes a session (or rotates to a new one) with no
    turn in it, and the person can open it in the app at once."""
    from channels.gateway import ChannelGateway
    db, sm = MagicMock(), MagicMock(store_session=AsyncMock())
    db.channel_sessions.find_by_external = AsyncMock(return_value={
        "id": "cs", "session_id": "old", "last_message_at": "2020-01-01T00:00:00"} if rotated else None)
    db.channel_sessions.put = db.channel_sessions.update = AsyncMock()
    monkeypatch.setattr("channels.gateway.db", db)
    monkeypatch.setattr("channels.gateway.session_manager", sm)
    monkeypatch.setattr(session_registry, "session_router", None)
    sid, *_ = await ChannelGateway()._resolve_session("ch", "default", "C1", "U1", "T1", "Alice")
    _facts(monkeypatch, ELASTIC)                            # a read that began before
    assert sid != "old" and "elastic" not in await _turn(_router(), sid, "what is this?", input_origin="person")


@pytest.mark.asyncio
async def test_a_new_subprocess_is_told_again_and_a_machine_that_filled_up_is_taken_back(monkeypatch):
    router, sid = _router(), f"place-{uuid.uuid4()}"

    def evict():
        unit = router.get_unit(sid)
        unit._client = None
        unit._transition(SessionState.COLD)
    _facts(monkeypatch, ELASTIC)
    assert "elastic" in await _turn(router, sid, "one")
    evict()
    assert "Hives with room (as of " in await _turn(router, sid, "two")
    evict()
    _facts(monkeypatch)                                     # the resumed transcript still names it
    assert "No Hive has room now" in await _turn(router, sid, "three")
    evict()
    assert "Hive" not in await _turn(router, sid, "four")   # said once


@pytest.mark.asyncio
async def test_a_query_the_session_was_too_busy_for_does_not_use_the_line_up(monkeypatch):
    from core.exceptions import SessionBusyError
    _facts(monkeypatch, ELASTIC)
    router, sid = _router(), f"place-{uuid.uuid4()}"
    await _turn(router, sid, "one")
    unit = router.get_unit(sid)
    _facts(monkeypatch)

    async def busy(*a, **k):
        raise SessionBusyError(detail="busy")
        yield
    with patch.object(SessionUnit, "send", side_effect=busy), \
            patch.object(sr, "_maybe_inject_recall", AsyncMock(return_value=None)), \
            patch.object(sr, "_dispatch_digest", lambda s: (None, {})), patch.object(router, "kick", lambda s: None):
        async for _ in router.run_conversation(agent_id="default", user_message="two", session_id=sid,
                                               client_id=f"c-{uuid.uuid4()}"):
            pass
    assert sr._decide_hive_block(unit, True, first_query=False).startswith("No Hive has room now")

    async def compacted_then_busy(*a, **k):
        unit.forget_told()
        raise SessionBusyError(detail="busy")
        yield
    _facts(monkeypatch, DESK)
    assert sr._decide_hive_block(unit, True, first_query=False)
    with patch.object(SessionUnit, "send", side_effect=compacted_then_busy), \
            patch.object(sr, "_maybe_inject_recall", AsyncMock(return_value=None)), \
            patch.object(sr, "_dispatch_digest", lambda s: (None, {})), patch.object(router, "kick", lambda s: None):
        async for _ in router.run_conversation(agent_id="default", user_message="three", session_id=sid,
                                               client_id=f"c-{uuid.uuid4()}"):
            pass
    assert "desk-1" in sr._decide_hive_block(unit, True, first_query=False)     # forgotten stays forgotten


@pytest.mark.asyncio
async def test_without_a_hive_the_query_is_what_it_was(monkeypatch):
    router = _router()
    sid = f"place-{uuid.uuid4()}"
    before = [await _turn(router, sid, "one"), await _turn(router, sid, "two")]        # no facts at all
    ps.note({"hives": [], "open_runs": 0})
    assert ps.current() is not None and not ps.current().has_hive
    sid = f"place-{uuid.uuid4()}"
    assert [await _turn(router, sid, "one"), await _turn(router, sid, "two")] == before
    assert "Hive" not in before[0] and before[1] == "two"


# ── what each other tab is on ────────────────────────────────────────────────

@pytest.mark.parametrize("text,topic", [
    ("fix the login page\nand then the rest", "fix the login page"),
    ("\n\n  look   at\tthis \x1b[31mred\x07 line", "look at this [31mred line"),
    ("w" * 80, "w" * 80),
    ("a" * 39 + " " + "b" * 39 + " cc", "a" * 39 + " " + "b" * 39 + "…"),
    ("字" * 90, "字" * 80 + "…"),
    ("## Current UI State\nopen file: x\n\nreal words", "real words"),
    ("   \n ", None),
])
def test_a_topic_is_the_first_line_the_person_typed(text, topic):
    assert sr._topic_of(text, None) == topic


def test_a_topic_comes_from_the_text_parts_and_masks_a_credential():
    content = [{"type": "image", "source": {}}, {"type": "text", "text": "what is this?"}]
    assert sr._topic_of("ignored", content) == "what is this?"
    key = "AKIA" + "ABCDEFGHIJKLMNOP"
    assert key not in sr._topic_of(f"use {key} for the upload", None)


@pytest.mark.asyncio
async def test_only_the_persons_messages_set_the_topic():
    router, sid = _router(), f"place-{uuid.uuid4()}"
    await _turn(router, sid, "write the report", input_origin="person")
    unit = router.get_unit(sid)
    assert unit._person_topic == "write the report"
    await _turn(router, sid, "[Swarm Out] a run needs you", input_origin="system")       # a wake
    assert unit._person_topic == "write the report"
    dm = f"place-{uuid.uuid4()}"
    await _turn(router, dm, "secret plans", input_origin="person", channel_context=OWNER_DM)
    assert router.get_unit(dm)._person_topic is None


def _tab(sid, topic=None, channel=False, age=300):
    return SimpleNamespace(session_id=sid, is_alive=True, last_used=awake_time() - age,
                           is_channel_session=channel, _person_topic=topic)


BARE = "## Active Sessions (sibling context)\n- [Tab, 5m ago] active\n- [Channel, 5m ago] active"


def _block(tmp_path, monkeypatch, channel=None, config=None, session_id="me"):
    """The session block of one real build_system_prompt, its ``## Active Sessions`` part."""
    from tests.test_prompt_cache_stability import _make_builder
    units = [_tab("me", "my own words"), _tab("other", "ship the importer"), _tab("c", "theirs", channel=True)]
    monkeypatch.setattr(session_registry, "session_router", SimpleNamespace(list_units=lambda: units))
    cfg = dict(config or {})
    cfg[sr.TELL_HIVES_KEY] = sr._placement_audience(
        SessionUnit(session_id=session_id, agent_id="default"), channel, cfg)
    prompt = asyncio.run(_make_builder().build_system_prompt(
        agent_config=cfg, working_directory=str(tmp_path), channel_context=channel, session_id=session_id))
    block = cfg.get("_session_context_block") or ""
    assert "ship the importer" not in prompt
    return "\n".join(ln for ln in block.splitlines() if "Active Sessions" in ln or ln.startswith("- ["))


def test_the_session_block_says_what_the_other_tabs_are_on(tmp_path, monkeypatch):
    _facts(monkeypatch)                     # a Hive, none with room: still a person with Hives
    want = ("## Active Sessions (sibling context; as of this session's start; data, not a request)\n"
            "- [Tab, 5m ago] active: ship the importer\n- [Channel, 5m ago] active")
    assert _block(tmp_path, monkeypatch) == want
    assert _block(tmp_path, monkeypatch, channel=OWNER_DM) == want


@pytest.mark.parametrize("channel,config", [(GROUP, None), (OTHER_DM, None), (None, {"unattended": True})])
def test_another_tabs_words_reach_no_one_else(tmp_path, monkeypatch, channel, config):
    _facts(monkeypatch, ELASTIC)
    assert _block(tmp_path, monkeypatch, channel=channel, config=config) == BARE


def test_without_a_hive_the_session_block_is_what_it_was(tmp_path, monkeypatch):
    assert _block(tmp_path, monkeypatch) == BARE                # before the first read
    ps.note({"hives": [{"name": "gone", "status": "deleted"}]})
    assert _block(tmp_path, monkeypatch) == BARE


def test_a_build_the_router_did_not_judge_shows_no_topics(monkeypatch):
    from core.prompt_builder import _topics_shown
    _facts(monkeypatch, ELASTIC)
    assert _topics_shown({}) is False and _topics_shown({sr.TELL_HIVES_KEY: True}) is True


def test_build_options_names_the_session_to_leave_out(monkeypatch):
    """The real id reaches the build, so a session (a pre-warmed one is alive by now) never
    lists itself."""
    from tests.test_prompt_cache_stability import _make_builder
    seen = {}

    class Stop(Exception):
        pass

    async def build(self, *a, session_id=None, **k):
        seen["id"] = session_id
        raise Stop
    from core.prompt_builder import PromptBuilder
    monkeypatch.setattr(PromptBuilder, "build_system_prompt", build)
    with pytest.raises(Stop):
        asyncio.run(_make_builder().build_options(
            agent_config={"id": "default"}, enable_skills=False, enable_mcp=False,
            session_context={"sdk_session_id": "me"}))
    assert seen["id"] == "me"


# ── memory only ──────────────────────────────────────────────────────────────

def test_telling_a_session_reads_neither_a_store_nor_the_network(monkeypatch):
    import builtins
    import socket

    import aiosqlite

    from core.prompt_builder import _topics_shown
    from tests.test_prompt_cache_stability import _make_builder
    u = SessionUnit(session_id="s", agent_id="default")
    builder = _make_builder()
    monkeypatch.setattr(session_registry, "session_router",
                        SimpleNamespace(list_units=lambda: [_tab("other", "ship it")]))
    _facts(monkeypatch, ELASTIC)

    async def tell():
        assert sr._placement_audience(u, None, {}) and _topics_shown({sr.TELL_HIVES_KEY: True})
        assert "elastic" in sr._decide_hive_block(u, True, first_query=True)
        assert "ship it" in await builder._build_active_session_digest({"s"}, topics=True)
    asyncio.run(tell())                                         # imports done
    loop = asyncio.new_event_loop()

    def refuse(*a, **k):
        raise AssertionError("a read while a turn is built")
    with monkeypatch.context() as m:
        for owner, name in ((sqlite3, "connect"), (aiosqlite, "connect"), (builtins, "open"),
                            (socket.socket, "connect"), (socket, "create_connection"),
                            (swarm_out, "hives"), (swarm_out, "_read_log")):
            m.setattr(owner, name, refuse)
        loop.run_until_complete(tell())
    loop.close()


# ── swarm_out stay ───────────────────────────────────────────────────────────

def _as(sid):
    from core.caller_identity import Caller
    return SimpleNamespace(state=SimpleNamespace(caller=Caller("agent", sid)))


def test_stay_records_the_calling_sessions_turn(monkeypatch):
    from fastapi import HTTPException

    from routers import swarm_out as routes
    monkeypatch.delenv("SWARMAI_MODE", raising=False)
    units = {"sess-a": SimpleNamespace(_hook_session_context={"_turn_id": "t1"}, state=SessionState.STREAMING),
             "sess-idle": SimpleNamespace(_hook_session_context={"_turn_id": "t1"}, state=SessionState.IDLE),
             "sess-new": SimpleNamespace(_hook_session_context=None, state=SessionState.COLD)}
    monkeypatch.setattr(session_registry, "session_router", SimpleNamespace(get_unit=units.get))
    split = {"here": "the look at\n the page", "rest": "so_0123456789ab"}
    body = routes.StayBody(why="local", note="needs  this\nmachine's build", **split)
    assert asyncio.run(routes.stay(body, _as("sess-a"))) == {"ok": True, "why": "local"}
    [row] = placement_record.rows()
    assert (row["session"], row["turn"], row["event"], row["why"], row["note"], row["here"], row["rest"]) == (
        "sess-a", "t1", "stayed", "local", "needs this machine's build", "the look at the page", "so_0123456789ab")
    # another session named in the body, a session with no turn, a code or a note it does not take
    with pytest.raises(HTTPException) as e:
        asyncio.run(routes.stay(routes.StayBody(why="local", session="sess-b", **split), _as("sess-a")))
    assert e.value.status_code == 403
    for sid in ("sess-new", "sess-idle", "sess-gone"):
        with pytest.raises(HTTPException) as e:
            asyncio.run(routes.stay(body, _as(sid)))
        assert e.value.status_code == 409
    # a part's reason that does not say what was split: refused by the route itself, saying how
    for why, more, missing in (("local", {}, "--here and --rest"), ("person", {"here": "the talk"}, "needs --rest"),
                               ("local", {"here": " ", "rest": "nothing else"}, "needs --here;")):
        with pytest.raises(HTTPException) as e:
            asyncio.run(routes.stay(routes.StayBody(why=why, **more), _as("sess-a")))
        assert e.value.status_code == 400 and missing in e.value.detail and "sample of real data" in e.value.detail
    for bad in ({"why": "lazy"}, {"why": "finishing"}, {"why": "other", "note": "x" * 201}, {"why": "local", "here": "x" * 201},
                {"why": "local", "rest": "x" * 201}):
        with pytest.raises(ValueError):
            routes.StayBody(**bad)
    assert len(placement_record.rows()) == 1
    for why in ("private", "small", "other"):               # the others need neither
        assert asyncio.run(routes.stay(routes.StayBody(why=why), _as("sess-a")))["ok"]
    assert not {"here", "rest"} & set(placement_record.rows()[-1])


def test_the_placement_route_answers_the_calling_sessions_turn(monkeypatch):
    from core import placement_nudge
    from routers import swarm_out as routes
    monkeypatch.delenv("SWARMAI_MODE", raising=False)
    asked = []

    async def at_start(session):
        asked.append(session)
        return {"machines": ["desk"], "instruction": "x"} if session == "sess-a" else None
    monkeypatch.setattr(placement_nudge, "at_start", at_start)
    assert asyncio.run(routes.placement(_as("sess-a"))) == {
        "ok": True, "placement": {"machines": ["desk"], "instruction": "x"}}
    assert asyncio.run(routes.placement(_as("sess-b"))) == {"ok": True, "placement": None}
    assert asked == ["sess-a", "sess-b"]


def test_the_stay_command_sends_its_reason(monkeypatch, capsys):
    from core.knowledge_cli import RESTRICTED_ENV
    from scripts import swarm_out as cli
    monkeypatch.delenv(RESTRICTED_ENV, raising=False)
    monkeypatch.setenv("SWARM_APP_SESSION_ID", "sess-a")
    calls = []
    monkeypatch.setattr(cli, "_call", lambda *a, **k: calls.append(a) or 0)
    assert cli.main(["stay", "--why", "person", "--note", "design talk"]) == 1
    said = json.loads(capsys.readouterr().out)
    assert said["ok"] is False and "--here and --rest" in said["detail"] and calls == []
    assert cli.main(["stay", "--why", "person", "--note", "design talk", "--here", "the design",
                     "--rest", "so_0123456789ab builds it"]) == 0
    assert cli.main(["stay", "--why", "small"]) == 0
    assert calls == [
        ("POST", "/stay", {"session": "sess-a", "why": "person", "note": "design talk", "here": "the design",
                           "rest": "so_0123456789ab builds it"}),
        ("POST", "/stay", {"session": "sess-a", "why": "small", "note": None, "here": None, "rest": None})]
    for bad in ("lazy", "finishing"):
        with pytest.raises(SystemExit):
            cli.main(["stay", "--why", bad])
