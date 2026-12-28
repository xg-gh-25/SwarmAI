"""An installation that updates past a deleted system job (loops-health, 2026-12-28) goes on.

Its ``state.json`` still holds the job's record and its ``user-jobs.yaml`` may still name it
(``after:loops-health``). Run through the real ``load_jobs``, scheduler tick, weekly
maintenance and Jobs list: every other job runs, the user job loads with one warning that
names the missing one, and the record goes at the next maintenance without touching another.
"""
from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime, timedelta, timezone

import pytest
import yaml

import jobs.executor as executor
import jobs.scheduler as sch
from jobs.system_jobs import SYSTEM_JOB_IDS

GONE = "loops-health"
NOW = datetime.now(timezone.utc)


def _row(ago: timedelta, **kw) -> dict:
    at = (NOW - ago).isoformat()
    return {"last_run": at, "last_executed": at, "last_status": "success", "total_runs": 14, **kw}


@pytest.fixture
def updated(tmp_path, monkeypatch):
    """The files the previous version left, with maintenance the only system job in the tick."""
    monkeypatch.setattr("core.app_role.is_worker", lambda: False)
    monkeypatch.setattr(sch, "STATE_FILE", tmp_path / "state.json")
    monkeypatch.setattr(sch, "USER_JOBS_FILE", tmp_path / "user-jobs.yaml")
    monkeypatch.setattr(executor, "DB_PATH", tmp_path / "no.db")
    monkeypatch.setattr(executor, "JOB_RESULTS_DIR", tmp_path / "results")
    monkeypatch.setattr(executor, "JOB_RESULTS_JSONL", tmp_path / "results" / "index.jsonl")
    system = [j for j in sch.get_all_system_jobs() if j.id == "weekly-maintenance"]
    monkeypatch.setattr(sch, "get_all_system_jobs", lambda: system)
    monkeypatch.setattr(sch, "_unsaved", [])
    (tmp_path / "state.json").write_text(json.dumps({
        "jobs": {
            GONE: _row(timedelta(days=7), last_status="failed", consecutive_failures=5, total_tokens=9),
            "weekly-maintenance": _row(timedelta(days=8)),
            "report": _row(timedelta(days=6), after_run={GONE: (NOW - timedelta(days=7)).isoformat()}),
            "hourly": _row(timedelta(hours=3)),
        },
        "pending_events": [], "last_scheduler_run": None}), encoding="utf-8")
    script = {"type": "script", "config": {"command": "echo ran", "output_mode": "none"}}
    (tmp_path / "user-jobs.yaml").write_text(yaml.safe_dump({"jobs": [
        {"id": "report", "name": "Report", "schedule": f"after:{GONE}", **script},
        {"id": "hourly", "name": "Hourly", "schedule": "0 * * * *", **script},
    ]}), encoding="utf-8")


def test_the_job_and_its_skill_are_gone():
    from pathlib import Path
    assert GONE not in SYSTEM_JOB_IDS
    assert not (Path(sch.__file__).parents[1] / "skills" / "s_loops-health").exists()


def test_a_job_after_it_loads_with_a_warning_that_names_it(updated, caplog):
    with caplog.at_level(logging.WARNING, logger="swarm.jobs.scheduler"):
        ids = {j.id for j in sch.load_jobs()}
    assert {"report", "hourly", "weekly-maintenance"} <= ids and GONE not in ids
    said = [r.getMessage() for r in caplog.records if r.levelno >= logging.WARNING]
    assert len(said) == 1 and "'report'" in said[0] and f"'{GONE}'" in said[0]


def test_a_tick_runs_the_others_and_maintenance_drops_its_record(updated):
    sch.run_scheduler()
    jobs = sch.load_state().jobs
    assert set(jobs) == {"weekly-maintenance", "report", "hourly"}
    assert jobs["hourly"].last_status == "success" and jobs["hourly"].total_runs == 15
    assert jobs["weekly-maintenance"].total_runs == 15
    assert jobs["report"].total_runs == 14      # what it runs after never runs again
    sch.run_scheduler()                         # and once the record is gone, nothing changes
    assert sch.load_state().jobs["report"].total_runs == 14


def test_the_jobs_list_shows_the_person_what_is_left(updated):
    from routers.jobs import list_jobs
    rows = {r.id: r for r in asyncio.run(list_jobs())}
    assert set(rows) == {"weekly-maintenance", "report", "hourly"}
    assert rows["report"].schedule == f"after:{GONE}"
