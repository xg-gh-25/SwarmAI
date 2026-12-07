"""CDF holds the units bound for a Brain that is still being set up, and writes them once
it is ready (design 2026-12-07-brain-setup-systematic §3.2, §7 invariants 6 and 7).

- A unit for a ``setting-up`` Brain's DDD is parked ``brain_setting_up``: unretried, the
  file unchanged, outside CDF health's C4 and Need You; the Brain turning ready releases
  it and it is written once. One that says what the setup already wrote is the same
  entry (it reinforces it), not a second copy.
- A unit for a ready Brain is written at once, as before.
- A Brain whose automatic resumes are spent, or a unit parked 7 days, is released by
  CDF's maintenance pass and written (never parked again).
- Brain Hub's being-born card counts what is parked.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

TITLE = "Verify current state before editing"
WHAT = "Read the file again before an edit: another session may have changed it since."


def _iso(delta: timedelta = timedelta()) -> str:
    return (datetime.now(timezone.utc) + delta).isoformat()


@pytest.fixture
def cdf(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """A workspace with the Brain Widget (TECH.md with its Runtime Traps section and one
    entry the setup wrote), the CDF store and its owner."""
    from core.ddd_entry_lifecycle import render_ddd_unit
    from core.ingestion.owner import acquire
    from core.ingestion.store import connect_rw

    workspace = tmp_path / "workspace"
    (workspace / ".context").mkdir(parents=True)
    (workspace / ".context" / "MEMORY.md").write_text("# Memory\n", encoding="utf-8")
    brain = workspace / "Projects" / "Widget"
    tech = brain / "2-understanding" / "TECH.md"
    tech.parent.mkdir(parents=True)
    written = render_ddd_unit({"type": "pitfall", "title": "Rebuild the graph after a rename",
                               "what": "A renamed module keeps its old node until the code "
                                       "graph is rebuilt; rebuild it before trusting impact."},
                              date_str="2026-12-07", source="bootstrap")
    tech.write_text(f"# TECH\n\n## Runtime Traps\n\n{written}\n", encoding="utf-8")
    monkeypatch.setenv("SWARM_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("SWARM_WORKSPACE", str(workspace))
    monkeypatch.setattr("core.ingestion.pipeline_v2._user_texts", lambda unit, row: [])
    monkeypatch.setattr("core.ingestion.api.wake", lambda lane=None: None)
    # the worker admits a lane by this machine's live memory pressure: a loaded test
    # machine would refuse the pass and leave the unit queued, so admit every lane
    from core.ingestion.worker import Admission
    monkeypatch.setattr("core.ingestion.worker.ingestion_admission",
                        lambda lane, **kw: Admission(True, True))
    owner = acquire()
    assert owner is not None
    conn = connect_rw()
    conn.execute("INSERT INTO evidence_roots(root_id,root_kind,locator,content_hash,trust,"
                 "parent_root_ids,observed_at,created_at) VALUES('root-1','session_event',"
                 "'event:one','h','inferred','[]',?,?)", (_iso(), _iso()))
    conn.commit()
    yield {"workspace": workspace, "brain": brain, "tech": tech, "conn": conn, "owner": owner}
    conn.close()
    owner.release()


def _enqueue(conn, cid: str, *, title: str = TITLE, what: str = WHAT,
             created_at: str | None = None):
    envelope = json.dumps({"root_ids": ["root-1"], "lineage_root_ids": ["root-1"],
                           "strength": "agent_inferred", "read_external": False,
                           "cited_external": False})
    payload = {"kind": "cognition", "type": "pitfall", "scope": "project:Widget",
               "topic": "architecture", "title": title, "what": what,
               "applicability": "When editing a shared file.", "evidence": ["event:one"]}
    conn.execute(
        """INSERT INTO ingestion_inbox(
             id,idem_key,source,source_ref,lane,payload,payload_schema,content_hash,
             envelope,project_snapshot,project_candidates,state,created_at,unit_kind,
             source_v2,evidence_root_ids
           ) VALUES(?,?,'S2','session','session',?,'cognition:v2','h',
                    ?,'{}','[]','queued',?,'cognition','S2','["root-1"]')""",
        (cid, cid, json.dumps(payload), envelope, created_at or _iso()))
    conn.commit()
    return conn.execute("SELECT * FROM ingestion_inbox WHERE id=?", (cid,)).fetchone()


def _process(env, cid: str) -> None:
    from core.ingestion.worker import process_candidate
    conn = env["conn"]
    process_candidate(conn, env["owner"],
                      conn.execute("SELECT * FROM ingestion_inbox WHERE id=?", (cid,)).fetchone(),
                      env["workspace"])


def _unit(conn, cid: str) -> tuple:
    return tuple(conn.execute(
        "SELECT state,reason,defer_reason,attempts,next_attempt_at FROM ingestion_units "
        "WHERE candidate_id=?", (cid,)).fetchone())


def _parked(conn, cid: str) -> bool:
    return _unit(conn, cid) == ("deferred", "brain_setting_up", "brain_setting_up", 0, None)


def test_a_unit_for_a_brain_being_set_up_waits_and_is_written_once_it_is_ready(cdf):
    """Invariant 6: the main file is unchanged while the unit is parked; turning ready
    writes it once; a unit saying what the setup wrote is that entry, not a copy."""
    from core.ddd_setup_state import write_setup_state
    from core.ingestion.health import run_checks
    from core.attention_auto import _unit_through

    conn, tech = cdf["conn"], cdf["tech"]
    write_setup_state(cdf["brain"], "setting-up")
    before = tech.read_bytes()
    _enqueue(conn, "lesson")
    _enqueue(conn, "again", title="Rebuild the graph after a rename",
             what="A renamed module keeps its old node until the code graph is rebuilt; "
                  "rebuild it before trusting impact.")
    _process(cdf, "lesson")
    _process(cdf, "again")
    assert _parked(conn, "lesson") and _parked(conn, "again")
    assert tech.read_bytes() == before                      # nothing beside the setup's entries
    # waiting on purpose: neither late in CDF health nor an open cause for Need You
    unit_id = conn.execute("SELECT unit_id FROM ingestion_units WHERE candidate_id='lesson'").fetchone()[0]
    assert _unit_through(unit_id)
    conn.execute("UPDATE ingestion_inbox SET created_at=? WHERE id IN ('lesson','again')",
                 (_iso(-timedelta(days=2)),))
    conn.commit()
    c4 = next(c for c in run_checks(conn, None, cdf["workspace"], datetime.now(timezone.utc))
              if c["id"] == "C4")
    assert c4["value"]["waiting"] == 0
    conn.execute("UPDATE ingestion_inbox SET created_at=? WHERE id IN ('lesson','again')", (_iso(),))
    conn.commit()
    # a parked unit is never picked up again on its own
    _process(cdf, "lesson")
    assert _parked(conn, "lesson") and tech.read_bytes() == before

    write_setup_state(cdf["brain"], "ready", {"PASS": 9})
    assert _unit(conn, "lesson")[0] == "queued" and _unit(conn, "again")[0] == "queued"
    _process(cdf, "lesson")
    _process(cdf, "again")
    assert _unit(conn, "lesson")[0] == "written"
    # the same entry as the setup's (restated): it reinforces that entry, no second copy
    assert _unit(conn, "again")[:2] == ("reinforced", "reinforced")
    text = tech.read_text(encoding="utf-8")
    assert text.count(TITLE) == 1
    assert text.count("Rebuild the graph after a rename") == 1


def test_a_unit_for_a_ready_brain_is_written_at_once(cdf):
    """A ready Brain, and one made before setup tracking (no record), take a unit as
    before parking existed."""
    from core.ddd_setup_state import write_setup_state
    conn = cdf["conn"]
    write_setup_state(cdf["brain"], "ready")
    _enqueue(conn, "ready")
    _process(cdf, "ready")
    assert _unit(conn, "ready")[0] == "written"
    (cdf["brain"] / ".artifacts" / "setup.json").unlink()
    _enqueue(conn, "old", title="Close the database after every read",
             what="A connection left open keeps the WAL from being checkpointed; close it.")
    _process(cdf, "old")
    assert _unit(conn, "old")[0] == "written"
    assert TITLE in cdf["tech"].read_text(encoding="utf-8")


def test_spent_resumes_release_the_parked_units(cdf):
    """Invariant 7: a setup no automatic resume continues any more does not hold its
    units: CDF's maintenance pass releases them and they are written."""
    from core.ddd_setup_state import MAX_RESUMES, RESUME_GAP_S, record_resume, write_setup_state
    from core.ingestion.pipeline_v2 import release_setup_parked
    import time

    conn = cdf["conn"]
    write_setup_state(cdf["brain"], "setting-up")
    _enqueue(conn, "lesson")
    _process(cdf, "lesson")
    assert _parked(conn, "lesson")
    now = time.time()
    for i in range(MAX_RESUMES):
        record_resume(cdf["brain"], now - RESUME_GAP_S * (MAX_RESUMES - i) - 60)
    assert release_setup_parked(cdf["workspace"]) == 1
    _process(cdf, "lesson")
    assert _unit(conn, "lesson")[0] == "written"
    assert TITLE in cdf["tech"].read_text(encoding="utf-8")


def test_a_unit_parked_seven_days_is_released_and_written(cdf):
    """Invariant 7: a unit waits at most 7 days for its Brain's setup."""
    from core.ddd_setup_state import write_setup_state
    from core.ingestion.pipeline_v2 import release_setup_parked

    conn = cdf["conn"]
    write_setup_state(cdf["brain"], "setting-up")
    _enqueue(conn, "lesson")
    _enqueue(conn, "young", title="Close the database after every read",
             what="A connection left open keeps the WAL from being checkpointed; close it.")
    _process(cdf, "lesson")
    _process(cdf, "young")
    assert _parked(conn, "lesson") and _parked(conn, "young")
    assert release_setup_parked(cdf["workspace"]) == 0       # still being set up, both young
    conn.execute("UPDATE ingestion_inbox SET created_at=? WHERE id='lesson'",
                 (_iso(-timedelta(days=7, minutes=1)),))
    conn.commit()
    assert release_setup_parked(cdf["workspace"]) == 1
    _process(cdf, "lesson")
    assert _unit(conn, "lesson")[0] == "written"
    assert _parked(conn, "young")


def test_the_maintenance_pass_releases_a_ready_brains_units(cdf, monkeypatch):
    """A ready written by a path that does not release (P6 off a SwarmAI host writes the
    file itself) is caught by CDF's own maintenance pass."""
    from core.ddd_setup_state import SETUP_FILE, write_setup_state
    from core.ingestion.worker import IngestionWorker

    conn = cdf["conn"]
    write_setup_state(cdf["brain"], "setting-up")
    _enqueue(conn, "lesson")
    _process(cdf, "lesson")
    assert _parked(conn, "lesson")
    (cdf["brain"] / SETUP_FILE).write_text(json.dumps({"state": "ready"}), encoding="utf-8")
    worker = IngestionWorker(cdf["owner"], cdf["workspace"])
    monkeypatch.setattr("core.ingestion.worker._apply_overrides", lambda conn: None)
    monkeypatch.setattr("core.ingestion.worker._withdraw_ticked", lambda root: None)
    worker._maintain(conn)
    assert _unit(conn, "lesson")[0] == "queued"


def test_a_ready_written_between_judgment_and_park_does_not_strand_the_unit(cdf, monkeypatch):
    """The Brain turns ready after the unit was judged (setting-up) and before its park
    is committed: write_setup_state's release finds it still queued, so the worker looks
    at the Brain again once the park is in and releases it."""
    from core.ddd_setup_state import write_setup_state
    from core.ingestion import worker

    conn = cdf["conn"]
    write_setup_state(cdf["brain"], "setting-up")
    _enqueue(conn, "lesson")
    real = worker._defer_or_poison

    def ready_then_park(*args, **kwargs):
        write_setup_state(cdf["brain"], "ready")           # releases nothing: still queued
        return real(*args, **kwargs)

    monkeypatch.setattr(worker, "_defer_or_poison", ready_then_park)
    _process(cdf, "lesson")
    assert _unit(conn, "lesson")[0] == "queued"
    monkeypatch.setattr(worker, "_defer_or_poison", real)
    _process(cdf, "lesson")
    assert _unit(conn, "lesson")[0] == "written"


def test_the_worker_releases_held_units_hourly_not_only_daily(cdf, monkeypatch):
    """A hold that ends with time (resumes spent, 7 days) or a ready whose own release
    failed is caught within the hour by the worker's pass, not the next day's maintenance."""
    from core.ddd_setup_state import SETUP_FILE, write_setup_state
    from core.ingestion.worker import SETUP_RELEASE_EVERY, IngestionWorker

    conn = cdf["conn"]
    write_setup_state(cdf["brain"], "setting-up")
    _enqueue(conn, "lesson")
    _process(cdf, "lesson")
    assert _parked(conn, "lesson")
    (cdf["brain"] / SETUP_FILE).write_text(json.dumps({"state": "ready"}), encoding="utf-8")
    worker = IngestionWorker(cdf["owner"], cdf["workspace"])
    later = datetime.now(timezone.utc) + timedelta(days=1)
    worker._maintenance_due = worker._summary_due = later       # neither is due
    worker.run_once(conn)                                        # released, then judged
    assert _unit(conn, "lesson")[0] == "written"
    assert worker._setup_release_due > datetime.now(timezone.utc) + SETUP_RELEASE_EVERY - timedelta(minutes=1)


def test_brain_hub_counts_what_waits_for_the_setup(cdf, monkeypatch):
    """The being-born card's count: the units parked for this Brain, none once ready."""
    from core.ddd_setup_state import write_setup_state
    from routers import ddd_brain as m

    conn = cdf["conn"]
    monkeypatch.setattr(m, "_pending_by_source", lambda name: {})
    write_setup_state(cdf["brain"], "setting-up")
    assert m._brain_summary(cdf["brain"])["setupParked"] == 0
    _enqueue(conn, "lesson")
    _process(cdf, "lesson")
    assert m._brain_summary(cdf["brain"])["setupParked"] == 1
    write_setup_state(cdf["brain"], "ready")
    assert m._brain_summary(cdf["brain"])["setupParked"] is None


def test_holds_cdf_is_the_one_rule_for_parking_and_release(tmp_path):
    from core.ddd_setup_state import (MAX_RESUMES, PARK_MAX_S, RESUME_GAP_S, holds_cdf,
                                      record_resume, write_setup_state)
    now = 1_000_000_000.0
    assert not holds_cdf(tmp_path, now, now)                         # no record: an older Brain
    write_setup_state(tmp_path, "setting-up")
    assert holds_cdf(tmp_path, now, now)
    assert not holds_cdf(tmp_path, None, now)                        # arrival unknown: written
    assert holds_cdf(tmp_path, now - PARK_MAX_S + 60, now)
    assert not holds_cdf(tmp_path, now - PARK_MAX_S, now)
    for i in range(MAX_RESUMES):
        record_resume(tmp_path, now - 3600 * (MAX_RESUMES - i))
    assert holds_cdf(tmp_path, now, now)                             # the last resume is running
    assert not holds_cdf(tmp_path, now, now + RESUME_GAP_S)          # no further resume comes
