"""A Swarm Out run its live session was woken about again and again without moving waits on
the person on Swarm Out's own surface (``needs_person`` and ``stuck``), where the tab counts
it; Needs You does not repeat it (AGENT.md § Escalation, Needs You admission)."""
from __future__ import annotations

from core import swarm_out, swarm_out_record, swarm_out_wake


def test_a_run_that_did_not_move_after_its_wakes_waits_on_the_person_on_its_card(monkeypatch):
    stuck = {"dispatch_id": "d1", "project_agent": {}}
    fine = {"dispatch_id": "d2", "project_agent": {}}
    plain = {"dispatch_id": "d3"}                       # not a Project Agent row: untouched
    monkeypatch.setattr(swarm_out_record, "needs_person", lambda r, asks, *a: False)
    monkeypatch.setattr(swarm_out_wake, "exhausted",
                        lambda data: [(r, {}) for r in data["runs"] if r["dispatch_id"] in ("d1", "d3")])
    swarm_out.stamp_needs_person([stuck, fine, plain], [])
    assert stuck["needs_person"] is True and stuck["stuck"] is True
    assert fine["needs_person"] is False and "stuck" not in fine
    assert "needs_person" not in plain and "stuck" not in plain
