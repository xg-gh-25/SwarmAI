"""A round whose backend crashed for good reads ``crashed``, never a normal end.

The supervisor writes state.json ``{"state": "crashed", "restarting": false}`` when the
backend died and was not started again (hive/agentcore/supervisor.py). The Host mapped
that end to the reason ``idle``, so the run's card said "ended" and hid the crash.

Questions each test answers:
- does such a round read ``("stopped", "crashed")``, is its result still checked
  (``check_due``), and do its lost note and its recorded end say crashed?
- do the other ends keep the reasons they had?
"""
from __future__ import annotations

import pytest

from core import swarm_out_results as sor
from core import swarm_out_settle as st
from core.carriers import agentcore as car
from tests.test_carriers_agentcore import world  # noqa: F401 — the fixture
from tests.test_elastic_round_liveness import _refresh, run  # noqa: F401 — the fixture


async def test_a_crashed_round_reads_crashed_and_its_lost_result_says_so(run, world):  # noqa: F811
    row, h, _ws = await run(40 * 60)
    world.s3.put(f"bridge/{h.run_ref}/state.json", {"state": "crashed", "exit": 137, "restarting": False,
                                                    "rescue": {"ok": True}, "log_tail": "Killed"})
    got = await _refresh(world, row, h)
    assert got["state"] == ("stopped", "crashed")
    assert got["kept"]["round_end"]["run_ref"] == h.run_ref     # its result was read: due
    row["state"], row["state_reason"] = got["state"]
    lost = st.result_lost(row, got["kept"])
    assert lost and lost["why"] == "crashed"
    assert "crashed" in st.lost_note(row, lost) and "ended" not in st.lost_note(row, lost).split(".")[0]
    assert st.end_of(row, {}, got["kept"])["reason"] == "crashed"


@pytest.mark.parametrize("reason", ["idle", "crashed"])
def test_a_stopped_crashed_row_is_due_like_an_idle_one(reason):
    row = {"session_id": "chat-0000000001", "state": "stopped", "state_reason": reason}
    assert sor.check_due(row, "running", None) is True


def test_the_other_ends_keep_their_reasons():
    assert {k: v for k, v in car._END_REASONS.items() if k != "crashed"} == {
        "closed": "closed", "ended": "idle", "carrier_expired": "carrier_expired",
        "carrier_replaced": "carrier_replaced", "released": "released",
        "expired_sealed": "carrier_expired", "heartbeat_lost": "idle",
        "start_failed": "start_failed", "quiet": "idle"}
