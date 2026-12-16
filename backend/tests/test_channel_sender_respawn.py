"""A channel session's subprocess serves only the sender it was spawned for.

prompt_builder.build_options fixes a channel sender's tier into the subprocess at
spawn: a non-owner sender gets its own sandbox folder, the restricted policy and an
MCP allowlist (mcps_for_tier). One channel session serves a whole thread, so a turn
from a different sender must not warm-reuse a subprocess spawned for another (an
owner-spawned one would hand a public sender the owner's tools). The router passes
the turn's key by value (to the warm-reuse decision, the early spawn and send());
every adoption records the key its options were built for (_spawn, the early
spawn's record), and the recycle predicate (the exact complement of
session_router._is_warm_reuse) respawns when they differ.
"""
import asyncio
from unittest.mock import AsyncMock

import pytest

from core.session_router import _channel_sender_key, _is_warm_reuse
from core.session_unit import SessionState, SessionUnit, _EarlySpawn

OWNER = {"sender_identity": {"external_id": "U-OWNER", "permission_tier": "owner"}}
PUBLIC_A = {"sender_identity": {"external_id": "U-A", "permission_tier": "public"}}
PUBLIC_B = {"sender_identity": {"external_id": "U-B", "permission_tier": "public"}}


def _unit(*, clean: bool, spawned, turn, session_id: str = "normal-sess") -> SessionUnit:
    unit = SessionUnit.__new__(SessionUnit)
    unit.session_id = session_id
    unit.state = SessionState.IDLE
    unit._client = object()
    unit._last_turn_clean = clean
    unit._adopted_prewarm_fresh = False
    unit._spawned_sender_key = _channel_sender_key(spawned)
    unit._turn_sender_key = _channel_sender_key(turn)
    return unit


def test_sender_key_names_the_owner_or_the_tier_and_sender():
    assert _channel_sender_key(None) is None
    assert _channel_sender_key({}) is None
    assert _channel_sender_key(OWNER) == ("owner",)
    assert _channel_sender_key(PUBLIC_A) == ("public", "U-A")
    assert _channel_sender_key({"sender_identity": {}}) == ("public", "anonymous")


def test_a_public_turn_never_reuses_an_owner_spawned_subprocess():
    unit = _unit(clean=True, spawned=OWNER, turn=PUBLIC_A)
    assert unit._should_poison_guard_recycle()
    assert not _is_warm_reuse(unit, unit._turn_sender_key)


def test_two_public_senders_do_not_share_a_subprocess():
    unit = _unit(clean=True, spawned=PUBLIC_A, turn=PUBLIC_B)
    assert unit._should_poison_guard_recycle()
    assert not _is_warm_reuse(unit, unit._turn_sender_key)


def test_the_same_sender_keeps_the_warm_fast_path():
    for ctx in (OWNER, PUBLIC_A, None):
        unit = _unit(clean=True, spawned=ctx, turn=ctx)
        assert not unit._should_poison_guard_recycle()
        assert _is_warm_reuse(unit, unit._turn_sender_key)


@pytest.mark.parametrize("clean", [True, False])
@pytest.mark.parametrize("session_id", ["normal-sess", "prewarm-abc"])
@pytest.mark.parametrize("pair", [(OWNER, OWNER), (OWNER, PUBLIC_A), (PUBLIC_A, PUBLIC_B), (None, None)])
def test_recycle_is_the_exact_complement_of_warm_reuse(clean, session_id, pair):
    unit = _unit(clean=clean, spawned=pair[0], turn=pair[1], session_id=session_id)
    assert unit._should_poison_guard_recycle() != _is_warm_reuse(unit, unit._turn_sender_key)


def test_spawn_records_the_turn_sender():
    unit = SessionUnit.__new__(SessionUnit)
    unit._turn_sender_key = ("public", "U-A")
    unit._spawned_sender_key = ("owner",)
    unit._spawn_client = AsyncMock(return_value=None)
    asyncio.run(unit._spawn(options=None))
    assert unit._spawned_sender_key == ("public", "U-A")


def _staged(sender_key):
    unit = SessionUnit.__new__(SessionUnit)
    unit.session_id = "normal-sess"
    unit._sdk_session_id = None
    unit._spawned_sender_key = None
    unit._adopt_client = AsyncMock()
    unit.release_early_spawn = lambda why="": setattr(unit, "_early_spawn", None)

    async def _go(turn_key):
        loop = asyncio.get_running_loop()
        fut = loop.create_future()
        fut.set_result(object())
        unit._early_spawn = _EarlySpawn(resume=None, options=None, task=fut, started=0.0,
                                        sender_key=sender_key)
        unit._turn_sender_key = turn_key
        return await unit._adopt_early_spawn(None)
    return unit, _go


def test_an_early_spawn_built_for_another_sender_is_not_adopted():
    unit, go = _staged(("owner",))
    assert asyncio.run(go(("public", "U-A"))) is False
    unit._adopt_client.assert_not_called()
    assert unit._spawned_sender_key is None


def test_adopting_an_early_spawn_records_the_sender_it_was_built_for():
    unit, go = _staged(("public", "U-A"))
    assert asyncio.run(go(("public", "U-A"))) is True
    assert unit._spawned_sender_key == ("public", "U-A")
