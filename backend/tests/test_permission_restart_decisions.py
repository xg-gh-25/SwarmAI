"""A decided external-tool approval keeps its decision across a daemon restart.

The real external_approval_gate runs against the real PermissionManager and its durable
store: the call is asked, decided (approve / deny) or left to time out, the gate retires
the request, and then the daemon "restarts" (a new PermissionManager reading the same
file) and the CLI replays the same tool call. Before the fix the replay was approved for
any decided record (denied and expired included): the record's status was not read.
"""
from __future__ import annotations

import asyncio

import pytest

from core.permission_manager import PermissionManager
from core.security_hooks import create_external_approval_gate

TOOL = "mcp__slack-mcp__post_message"


class _QuickPM(PermissionManager):
    """The real manager with a short answer timeout, so an expiry happens in the test."""

    async def request_decision(self, session_id, item, timeout=None):
        return await super().request_decision(session_id, item, timeout=0.05)


def _call(gate, tool_use_id="toolu_r1"):
    return gate({"tool_name": TOOL, "tool_input": {"text": "hi"}}, tool_use_id, None)


def _denied(result) -> bool:
    return (result.get("hookSpecificOutput") or {}).get("permissionDecision") == "deny"


async def _decide(pm: PermissionManager, decision: str) -> None:
    """What session_unit does when the person answers: status first, then the signal."""
    for _ in range(200):
        open_ids = [rid for rid in list(pm._pending_requests) if pm.is_open(rid)]
        if open_ids:
            pm.update_pending_request(open_ids[0], {"status": decision})
            pm.set_permission_decision(open_ids[0], decision, "person")
            return
        await asyncio.sleep(0.005)
    raise AssertionError("the gate never asked")


async def _first_call(pm: PermissionManager, decision: str | None):
    gate = create_external_approval_gate({}, "sess1", pm)
    task = asyncio.ensure_future(_call(gate))
    if decision is not None:
        await _decide(pm, decision)
    return await task


def _restart_and_replay(path):
    pm2 = PermissionManager(persist_path=path)
    asked = []
    original = pm2.request_decision

    async def spy(session_id, item, timeout=None):
        asked.append(item)
        pm2.set_permission_decision(item["requestId"], "approve", "person")   # would approve if asked
        return "approve"

    pm2.request_decision = spy  # type: ignore[method-assign]
    result = asyncio.run(_call(create_external_approval_gate({}, "sess1", pm2)))
    pm2.request_decision = original  # type: ignore[method-assign]
    return result, asked


@pytest.fixture
def path(tmp_path):
    return tmp_path / "pending_approvals.json"


def test_denied_and_expired_stay_denied_after_restart(path):
    first = asyncio.run(_first_call(PermissionManager(persist_path=path), "deny"))
    assert _denied(first)
    replay, asked = _restart_and_replay(path)
    assert _denied(replay), "a denied call must stay denied after a restart"
    assert asked == [], "a decided call is not asked again"


def test_expired_stays_denied_after_restart(path):
    first = asyncio.run(_first_call(_QuickPM(persist_path=path), None))
    assert _denied(first)
    replay, asked = _restart_and_replay(path)
    assert _denied(replay), "an expired approval must stay denied after a restart"
    assert asked == []


def test_approved_stays_approved_after_restart(path):
    first = asyncio.run(_first_call(PermissionManager(persist_path=path), "approve"))
    assert first.get("decision") == "approve"
    replay, asked = _restart_and_replay(path)
    assert replay.get("decision") == "approve"
    assert asked == []


def test_gate_denies_replayed_call_after_restart(path):
    """A record retired without a decision ('resolved') is asked again, never approved
    unasked; a later decision on an already decided request does not change it."""
    pm = PermissionManager(persist_path=path)
    pm.store_pending_request({"id": "perm_1", "session_id": "sess1", "tool_call_id": "toolu_r1",
                              "status": "pending", "created_at": "2026-11-30T00:00:00"})
    pm.update_pending_request("perm_1", {"status": "deny"})
    pm.update_pending_request("perm_1", {"status": "approve"})     # late decision: ignored
    replay, asked = _restart_and_replay(path)
    assert _denied(replay) and asked == []

    other = path.parent / "other.json"
    pm = PermissionManager(persist_path=other)
    pm.store_pending_request({"id": "perm_2", "session_id": "sess1", "tool_call_id": "toolu_r1",
                              "status": "pending"})
    pm.remove_pending_request("perm_2")                            # retired, no decision
    replay, asked = _restart_and_replay(other)
    assert len(asked) == 1, "a call retired without a decision is asked again"


def test_denial_survives_a_later_save_before_restart(path):
    """The store is rewritten from memory on every save: a decided record must still be
    in memory when another request is stored after it, or the denial is lost on disk."""
    pm = PermissionManager(persist_path=path)
    assert _denied(asyncio.run(_first_call(pm, "deny")))
    pm.store_pending_request({"id": "perm_later", "session_id": "sess2", "tool_call_id": "t2",
                              "status": "pending"})
    replay, asked = _restart_and_replay(path)
    assert _denied(replay) and asked == []
