"""Regression tests for TSCC system-prompt metadata publication.

The panel must show the system prompt the model ACTUALLY received.
Publishing at build time broke that: ``send()`` rebuilds ``options`` on every
turn, but a warm subprocess reuse discards them, so from turn 2 onward the
registry held a prompt that was never sent (review run_abab234c, HIGH #1).

Publication now happens at DELIVERY — ``SessionUnit._spawn()``, the only
consumer of ``options.system_prompt``. These tests enter that path rather than
asserting on the pre-publication dict, which is how the previous version of
this feature stayed green while being inert.

Covers:
- ``_spawn`` publishes the delivered prompt's parts with those its message carries
- a process started without a transcript forgets what earlier messages carried
- a spawn with nothing pending never clobbers an earlier turn's entry
- the pending stash is one-shot, so a respawn cannot re-publish stale metadata
- the router seeds write-if-absent (reintroduction guard for the overwrite)

Testing methodology: real ``SessionUnit`` instances with the SDK client wrapper
and the spawn memory gate patched out. (The response model: test_tscc_router.py.)
"""

from __future__ import annotations

import inspect
from types import SimpleNamespace

import pytest

from core import prompt_parts
from tests.test_prompt_parts import sent_with
from core.session_unit import SessionState, SessionUnit


# ─────────────────────────────────────────────────────────────────────────
# Harness
# ─────────────────────────────────────────────────────────────────────────

def _opts(system_prompt: str):
    """A real ClaudeAgentOptions — _spawn reads several attrs off it."""
    from claude_agent_sdk import ClaudeAgentOptions
    return ClaudeAgentOptions(system_prompt=system_prompt)


class _FakeClient:
    """Stand-in for ClaudeSDKClient — _spawn only stores it."""


class _FakeWrapper:
    """Replaces _ClaudeClientWrapper so no subprocess is created."""

    pid = 4242

    def __init__(self, options=None):
        self.options = options

    async def __aenter__(self):
        return _FakeClient()


@pytest.fixture
def spawnable(monkeypatch):
    """Make ``_spawn`` runnable in-process: no subprocess, no memory gate.

    The gate is patched so the test cannot flake on the host's free RAM — this
    suite is about metadata publication, not admission control.
    """
    from core import claude_environment
    from core.resource_monitor import resource_monitor

    monkeypatch.setattr(claude_environment, "_ClaudeClientWrapper", _FakeWrapper)
    monkeypatch.setattr(
        resource_monitor,
        "spawn_budget",
        lambda *a, **k: SimpleNamespace(
            can_spawn=True, reason="", available_mb=8192.0,
            estimated_cost_mb=300.0, headroom_mb=4096.0,
        ),
    )
    yield


@pytest.fixture
def registry_clean():
    """Drop this session's registry entry before and after each test."""
    from core import session_registry
    sid = "tscc-delivery-test"
    session_registry.system_prompt_metadata.pop(sid, None)
    yield sid
    session_registry.system_prompt_metadata.pop(sid, None)


# ─────────────────────────────────────────────────────────────────────────
# Delivery-time publication
# ─────────────────────────────────────────────────────────────────────────

def _fixed(text: str) -> dict:
    return {"fixed": [prompt_parts.part("soul", text, file="SOUL.md")], "window": 200_000}


def _shown(sid: str) -> dict[str, str]:
    from core import session_registry
    return {p["id"]: p["text"] for p in session_registry.system_prompt_metadata[sid]["parts"]}


@pytest.mark.asyncio
async def test_spawn_publishes_the_prompt_and_what_its_message_carries(spawnable, registry_clean):
    """The prompt's own parts, and those riding the query this process is started for."""
    sid = registry_clean
    unit = SessionUnit(session_id=sid, agent_id="default")
    unit._pending_prompt_metadata = _fixed("SOUL")
    await unit._spawn(_opts("SOUL"), None)
    assert _shown(sid) == {"soul": "SOUL"}          # started; nothing is written to it yet

    sent_with(unit, [prompt_parts.part("looked", "FOUND")], first_query=True)
    assert _shown(sid) == {"looked": "FOUND", "soul": "SOUL"}


@pytest.mark.asyncio
async def test_a_process_with_no_transcript_sees_nothing_of_earlier_turns(spawnable, registry_clean):
    """A respawn that resumes the transcript goes on seeing what earlier messages carried; one
    that starts without it sees what the turn's message carries, and nothing else."""
    sid = registry_clean
    unit = SessionUnit(session_id=sid, agent_id="default")
    sent_with(unit, [prompt_parts.part("days", "DAYS")], first_query=True)
    sent_with(unit, [prompt_parts.part("terminal", "OLD TERMINAL")])
    sent_with(unit, [prompt_parts.part("ui", "SCREEN")])

    unit._pending_prompt_metadata = _fixed("SOUL")
    resumed = _opts("SOUL")
    resumed.resume = "sdk-1"
    await unit._spawn(resumed, None)
    assert set(_shown(sid)) == {"days", "terminal", "ui", "soul"}

    unit._client = None                         # that process is gone
    unit._transition(SessionState.COLD)
    unit._pending_prompt_metadata = _fixed("SOUL")
    await unit._spawn(_opts("SOUL"), None)
    assert set(_shown(sid)) == {"soul"}
    prompt_parts.carry(unit, prompt_parts.kept_block(unit))      # the respawn sends the context again
    prompt_parts.delivered(unit)
    assert set(_shown(sid)) == {"days", "ui", "soul"}


@pytest.mark.asyncio
async def test_spawn_with_nothing_pending_preserves_earlier_turn(
    spawnable, registry_clean,
):
    """A warm reuse leaves nothing pending. If such a turn were to reach spawn,
    it must not replace the entry published by the turn that really was sent —
    the exact clobber that made the panel show a never-sent prompt."""
    from core import session_registry

    sid = registry_clean
    turn1 = prompt_parts.publish(_fixed("TURN 1 REAL PROMPT"))
    session_registry.system_prompt_metadata[sid] = turn1

    unit = SessionUnit(session_id=sid, agent_id="default")
    assert unit._pending_prompt_metadata is None, "fresh unit has nothing pending"

    await unit._spawn(_opts("TURN 2 REBUILT PROMPT (never sent)"), None)

    assert _shown(sid) == {"soul": "TURN 1 REAL PROMPT"}, (
        "a spawn with no pending metadata must not overwrite a published prompt")


@pytest.mark.asyncio
async def test_pending_stash_is_one_shot(spawnable, registry_clean):
    """After publishing, the stash is cleared so a later respawn publishes ITS
    own turn's metadata instead of resurrecting this one."""
    from core import session_registry

    sid = registry_clean
    unit = SessionUnit(session_id=sid, agent_id="default")
    unit._pending_prompt_metadata = _fixed("built")

    await unit._spawn(_opts("delivered once"), None)
    assert unit._pending_prompt_metadata is None, "publish must consume the stash"

    # A respawn (self-heal / RSS / --resume) with no new stash must not
    # re-publish the consumed one over whatever is current.
    session_registry.system_prompt_metadata[sid] = prompt_parts.publish(_fixed("current"))
    await unit._spawn(_opts("respawn prompt"), None)
    assert _shown(sid) == {"soul": "current"}


@pytest.mark.asyncio
async def test_publish_failure_never_breaks_spawn(spawnable, registry_clean):
    """The publish is observability. A malformed stash must not stop a spawn —
    the session still comes up, just without panel metadata."""
    sid = registry_clean
    unit = SessionUnit(session_id=sid, agent_id="default")
    unit._pending_prompt_metadata = "not-a-dict"  # type: ignore[assignment]

    await unit._spawn(_opts("prompt"), None)  # must not raise

    assert unit._client is not None, "spawn completed despite the bad stash"


# ─────────────────────────────────────────────────────────────────────────
# Reintroduction guard for the build-time overwrite
# ─────────────────────────────────────────────────────────────────────────

def test_router_seeds_metadata_without_overwriting():
    """The router may SEED the registry (so a cold start's spawn window is not
    blank) but must never assign over an existing entry — an unconditional
    assignment here is what defeated the previous fix's gate."""
    from core import session_router

    src = inspect.getsource(session_router)
    assert "system_prompt_metadata.setdefault(session_id, _spm)" in src, (
        "build-time seed must be write-if-absent"
    )
    assert "system_prompt_metadata[session_id] = _spm" not in src, (
        "unconditional build-time assignment reintroduced — this overwrites the "
        "prompt that was actually sent with a rebuilt, discarded one"
    )
    assert "unit._pending_prompt_metadata = _spm" in src, (
        "router must hand the metadata to the unit for delivery-time publish"
    )


def test_delivery_publish_lives_in_spawn():
    """Publication must stay in the spawn's adoption (_adopt_client), the single
    point every spawned CLI passes through to become the unit's (a plain _spawn and an
    early spawn alike). Moving it back out reopens the never-sent-prompt class."""
    assert "self._adopt_client(" in inspect.getsource(SessionUnit._spawn)
    assert "_pending_prompt_metadata" in inspect.getsource(SessionUnit._adopt_client)
