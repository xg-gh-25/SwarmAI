"""What a Swarm Out run its live session was woken about again and again without moving shows
on Swarm Out's own surface (core/swarm_out ``stamp_needs_person``; design
docs/design/2026-12-27-hive-run-popup.md §3.1 point 6). Needs You never repeats it (AGENT.md
§ Escalation, Needs You admission). The wakes that lead there: test_swarm_out_hand_over.py."""
from __future__ import annotations

import pytest

from core import swarm_out, swarm_out_record, swarm_out_wake

HUB = "s-hub00001"


def _run(did, owner="s-old00001", **kw):
    return {"dispatch_id": did, "dispatched_from": owner, "project_agent": {}, **kw}


@pytest.fixture
def stamped(monkeypatch, tmp_path):
    def stamp(*rows, woken=True, hub=HUB):
        monkeypatch.setattr(swarm_out, "_state_dir", lambda: tmp_path)
        monkeypatch.setattr(swarm_out_record, "needs_person", lambda r, asks, *a: False)
        monkeypatch.setattr(swarm_out_wake, "exhausted", lambda data: [(r, {}) for r in data["runs"] if woken])
        monkeypatch.setattr(swarm_out_wake, "hub_session", lambda: hub)
        swarm_out.stamp_needs_person(list(rows), [])
        return [(r.get("stuck", False), r.get("needs_person")) for r in rows]
    return stamp


def test_who_is_shown_what_of_a_run_that_did_not_move(stamped):
    assert stamped(_run("d1", HUB), _run("d2"), _run("d3", dispatched_person="someone-else"),
                   _run("d4", dispatched_person="?unknown"), _run("d5", cleanup_soon=True),
                   _run("d6", HUB, cleanup_soon=True)) == [
        (True, False),                      # the Swarm Out session's: stuck, not the person's
        (False, False),                     # working, or about to move there: nothing
        (True, True), (True, True),         # cannot move: only the person can
        (True, True), (True, True)]         # its records go within days, whoever has it


def test_a_run_still_being_woken_or_with_no_brain_shows_nothing(stamped):
    assert stamped(_run("d1", HUB, cleanup_soon=True), woken=False) == [(False, False)]
    plain = {"dispatch_id": "d3", "dispatched_from": HUB}        # not a Project Agent row: untouched
    assert stamped(plain) == [(False, None)] and set(plain) == {"dispatch_id", "dispatched_from"}


def test_with_no_swarm_out_session_only_the_two_cases_wait(stamped):
    assert stamped(_run("d1", ""), _run("d5", cleanup_soon=True), hub=None) == [(False, False), (True, True)]
