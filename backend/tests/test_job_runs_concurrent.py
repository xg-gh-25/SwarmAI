"""Jobs that run at the same time (jobs/scheduler.py): a long job beside the ticks, Run now
beside both, and a second process.

What is tested: a long job holds no other job; each job's record is on disk when that job
ended and no path overwrites another job's; one job never runs twice at once; ``after:`` and
``on:`` jobs answer each run and each event once, also when they overlap; a job broken off by
a shutdown is due again.

Method: the real ``run_scheduler`` / ``run_job`` / ``execute_job`` and a real state file, with
the script handler replaced by a function per job. ``clock`` is what the cron check takes as
now and what a run is stamped with, so a later tick is a later clock, never a sleep. A handler
that must still be running waits on a ``threading.Event``.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
import yaml

from jobs import executor, scheduler as sched
from jobs.cron_utils import is_cron_due
from jobs.models import Job, JobResult, JobState, SchedulerState

WAIT = 20   # seconds: a hang guard for a thread, never a pace
T0 = datetime(2026, 12, 25, 6, 0, 30, tzinfo=timezone.utc)
BACKEND = Path(__file__).resolve().parents[1]


def _job(job_id, schedule="*/5 * * * *", **kw):
    return Job(id=job_id, name=job_id, type=kw.pop("type", "script"), schedule=schedule,
               category="user", **kw)


def _event(event_id, name="git_commit"):
    return {"event_id": event_id, "event_name": name, "emitted_at": T0.isoformat(), "data": {}}


def _until(condition, what):
    end = time.monotonic() + WAIT
    while not condition():
        assert time.monotonic() < end, f"timed out waiting: {what}"
        time.sleep(0.005)


class Rig:
    """The jobs, what each one's handler does, and the order they ran in."""

    def __init__(self):
        self.clock, self.jobs, self.does, self.runs = T0, [], {}, []
        self.notified: list[str] = []
        self.gates: list[threading.Event] = []
        self.threads: list[threading.Thread] = []

    def handle(self, job, state):
        self.runs.append(job.id)
        started = self.clock
        out = self.does.get(job.id, lambda: "success")()
        status, at = out if isinstance(out, tuple) else (out, started)
        return JobResult(job_id=job.id, timestamp=at, status=status or "success", summary="x",
                         error="boom" if status == "failed" else None)

    def blocks(self, job_id, status="success", stamp_end=False):
        """The job's handler waits; returns (started, release)."""
        started, release = threading.Event(), threading.Event()
        self.gates.append(release)

        def body():
            started.set()
            assert release.wait(WAIT)
            return (status, self.clock) if stamp_end else status
        self.does[job_id] = body
        return started, release

    def tick(self, minutes=0):
        self.clock += timedelta(minutes=minutes)
        sched.run_scheduler()

    def thread(self, fn, *args):
        t = threading.Thread(target=fn, args=args, daemon=True)
        self.threads.append(t)
        t.start()
        return t

    def idle(self):
        _until(lambda: not sched._queued and not sched._running, "every job ended")

    def disk(self, job_id):
        return sched.load_state().jobs.get(job_id)

    def seed(self, **records):
        sched.save_state(SchedulerState(jobs=records))


@pytest.fixture
def rig(tmp_path, monkeypatch):
    r = Rig()
    monkeypatch.setattr(sched, "STATE_FILE", tmp_path / "state.json")
    monkeypatch.setattr(sched, "USER_JOBS_FILE", tmp_path / "user-jobs.yaml")
    monkeypatch.setattr(sched, "load_jobs", lambda: list(r.jobs))
    monkeypatch.setattr(sched, "is_cron_due", lambda expr, last: is_cron_due(expr, last, r.clock))
    monkeypatch.setattr(executor, "_handle_script", r.handle)
    monkeypatch.setattr(executor, "send_post_job_notification",
                        lambda job, result: r.notified.append(job.id))
    monkeypatch.setattr(executor, "JOB_RESULTS_JSONL", tmp_path / "results.jsonl")
    monkeypatch.setattr(sched, "_unsaved", [])
    monkeypatch.setattr(executor, "_stopping", False)
    yield r
    for gate in r.gates:
        gate.set()
    for t in r.threads:
        t.join(WAIT)
    r.idle()


# ── a long job holds no other ─────────────────────────────────────────

def test_a_short_job_runs_at_every_tick_while_a_long_one_runs(rig):
    rig.jobs = [_job("audit", "0 6 * * *", long_running=True), _job("probe")]
    started, release = rig.blocks("audit")
    rig.tick()
    assert started.wait(WAIT)
    rig.tick(5)
    rig.tick(5)
    assert rig.runs.count("probe") == 3
    assert rig.runs.count("audit") == 1, "still running: not due again"
    assert rig.disk("audit") is None and rig.disk("probe").total_runs == 3
    release.set()
    rig.idle()
    assert rig.disk("audit").last_status == "success"
    assert rig.disk("probe").total_runs == 3, "the long job's end left the short one's record"
    rig.tick(5)
    assert rig.runs.count("audit") == 1


def test_long_jobs_run_one_at_a_time_and_a_waiting_one_is_not_handed_over_twice(rig):
    rig.jobs = [_job("a", long_running=True), _job("b", long_running=True)]
    started, release = rig.blocks("a")
    rig.tick()
    assert started.wait(WAIT)
    rig.tick(1)
    rig.tick(1)
    assert rig.runs == ["a"] and sched._long_worker._work_queue.qsize() == 1
    release.set()
    rig.idle()
    assert rig.runs == ["a", "b"]


def test_a_job_paused_while_it_waits_for_the_long_worker_does_not_run(rig):
    rig.jobs = [_job("a", long_running=True), _job("b", long_running=True)]
    started, release = rig.blocks("a")
    rig.tick()
    assert started.wait(WAIT)
    rig.jobs = [rig.jobs[0], _job("b", long_running=True, enabled=False)]
    release.set()
    rig.idle()
    assert rig.runs == ["a"]


def test_a_script_created_with_a_long_limit_is_long(tmp_path, monkeypatch, capsys):
    from jobs import job_manager
    path = tmp_path / "user-jobs.yaml"
    for module in (sched, job_manager):
        monkeypatch.setattr(module, "USER_JOBS_FILE", path)
    job_manager.cmd_create(json.dumps({
        "name": "nightly", "type": "script", "schedule": "0 6 * * 1", "config": {"command": "x"},
        "safety": {"timeout_seconds": 3600}}))
    job = next(j for j in sched.load_jobs() if j.id == "uj-nightly")
    assert job.long_running and job.safety.timeout_seconds == 3600


def test_the_cli_runs_a_long_job_and_its_dependent_before_it_returns(rig):
    rig.jobs = [_job("next", "after:big"), _job("big", long_running=True)]
    sched.run_scheduler(one_shot=True)
    assert rig.runs == ["big", "next"]


def test_which_jobs_are_long(tmp_path, monkeypatch):
    path = tmp_path / "user-jobs.yaml"
    monkeypatch.setattr(sched, "USER_JOBS_FILE", path)
    base = {"name": "n", "schedule": "*/5 * * * *"}
    path.write_text(yaml.safe_dump({"jobs": [
        {**base, "id": "agent", "type": "agent_task"},
        {**base, "id": "agent-limited", "type": "agent_task", "safety": {"timeout_seconds": 120}},
        {**base, "id": "script", "type": "script"},
        {**base, "id": "script-short", "type": "script", "safety": {"timeout_seconds": 300}},
        {**base, "id": "script-long", "type": "script", "safety": {"timeout_seconds": 3600}},
        {**base, "id": "note", "type": "notify", "safety": {"timeout_seconds": 3600}},
    ]}))
    long_ones = {j.id for j in sched.load_jobs() if j.long_running}
    assert long_ones == {"agent", "agent-limited", "script-long",
                         "brain-mistake-audit", "ddd-corrections", "ddd-refresh", "eval-scheduled",
                         "cdf-health", "session-quality"}


# ── each record as soon as its job ended ──────────────────────────────

def test_a_restart_after_the_first_of_three_jobs_repeats_only_the_other_two(rig):
    rig.jobs = [_job("one"), _job("two"), _job("three")]

    def dies():
        raise SystemExit   # passes every `except Exception`, as a killed process would
    rig.does["two"] = dies
    with pytest.raises(SystemExit):
        rig.tick()
    assert rig.disk("one").total_runs == 1 and rig.disk("two") is None
    del rig.does["two"]
    rig.tick()
    assert rig.runs == ["one", "two", "two", "three"]


def test_run_now_ending_after_a_tick_keeps_the_ticks_records(rig):
    rig.jobs = [_job("mine", "0 0 1 1 *"), _job("probe")]
    rig.seed(mine=JobState(last_run=T0, total_runs=7))
    started, release = rig.blocks("mine")
    run_now = rig.thread(sched.run_job, "mine")
    assert started.wait(WAIT)
    rig.tick()
    release.set()
    run_now.join(WAIT)
    assert rig.disk("probe").total_runs == 1
    assert rig.disk("mine").total_runs == 8
    rig.tick()
    assert rig.runs.count("probe") == 1, "not due again: its record was kept"


def test_a_tick_ending_after_run_now_keeps_run_nows_record(rig):
    rig.jobs = [_job("probe"), _job("mine", "0 0 1 1 *")]
    rig.seed(mine=JobState(last_run=T0, total_runs=7))
    started, release = rig.blocks("probe")
    tick = rig.thread(rig.tick)
    assert started.wait(WAIT)
    assert sched.run_job("mine").status == "success"
    release.set()
    tick.join(WAIT)
    assert rig.disk("mine").total_runs == 8
    assert rig.disk("probe").total_runs == 1


def test_a_due_job_run_now_ran_before_its_turn_does_not_run_again(rig):
    rig.jobs = [_job("first"), _job("second"), _job("big", long_running=True),
                _job("bigger", long_running=True)]
    first, release_first = rig.blocks("first")
    big, release_big = rig.blocks("big")
    rig.jobs = rig.jobs[2:] + rig.jobs[:2]
    tick = rig.thread(rig.tick)
    assert first.wait(WAIT) and big.wait(WAIT)
    sched.run_job("second")
    sched.run_job("bigger")       # waiting for the long worker
    release_first.set()
    release_big.set()
    tick.join(WAIT)
    rig.idle()
    assert sorted(rig.runs) == ["big", "bigger", "first", "second"]


# ── one run at a time ─────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_run_now_of_a_running_job_answers_409_and_starts_nothing(rig):
    from fastapi import HTTPException
    from routers.jobs import RunJobRequest, run_job
    rig.jobs = [_job("audit", long_running=True)]
    started, release = rig.blocks("audit")
    rig.tick()
    assert started.wait(WAIT)
    with pytest.raises(HTTPException) as e:
        await run_job(RunJobRequest(job_id="audit"))
    assert e.value.status_code == 409 and "already running" in e.value.detail
    assert rig.runs == ["audit"]
    release.set()
    rig.idle()
    assert (await run_job(RunJobRequest(job_id="audit"))).status == "success"


def test_a_tick_starts_no_second_run_of_a_job_run_now_is_running(rig):
    rig.jobs = [_job("probe"), _job("big", long_running=True)]
    a, release_a = rig.blocks("probe")
    b, release_b = rig.blocks("big")
    for job_id in ("probe", "big"):
        rig.thread(sched.run_job, job_id)
    assert a.wait(WAIT) and b.wait(WAIT)
    rig.tick()
    release_a.set()
    release_b.set()
    for t in rig.threads:
        t.join(WAIT)
    rig.idle()
    assert sorted(rig.runs) == ["big", "probe"]


# ── after: ────────────────────────────────────────────────────────────

@pytest.mark.parametrize("child_long", [False, True])
def test_a_dependent_of_a_long_parent_runs_once_per_run_in_order(rig, child_long):
    rig.jobs = [_job("child", "after:big", long_running=child_long), _job("big", long_running=True)]
    for _ in range(2):
        started, release = rig.blocks("big")
        rig.tick(5)
        assert started.wait(WAIT)
        n = len(rig.runs)
        rig.tick(1)
        assert len(rig.runs) == n, "the parent has not ended: nothing to answer"
        release.set()
        rig.idle()
        del rig.does["big"]
        rig.tick()
        rig.idle()
        rig.tick()
        rig.idle()
    assert rig.runs == ["big", "child", "big", "child"]


def test_the_dependent_answers_a_run_before_its_parent_runs_again(rig):
    """The parent took longer than its own interval, so it is due again at the tick that
    finds the dependent due."""
    rig.jobs = [_job("big", long_running=True), _job("child", "after:big", long_running=True)]
    rig.tick()
    rig.idle()
    rig.tick(5)
    rig.idle()
    assert rig.runs == ["big", "child", "big"]


def test_a_run_that_ended_during_a_tick_is_answered_before_its_parent_runs_again(rig):
    """The long parent, due again at once, ends while the tick runs a short dependent."""
    rig.jobs = [_job("other", "0 0 1 1 *"), _job("after-other", "after:other"),
                _job("big", long_running=True), _job("child", "after:big", long_running=True)]
    big, release_big = rig.blocks("big")
    rig.seed(other=JobState(last_run=T0, last_executed=T0, last_status="success"),
             **{"after-other": JobState(last_run=T0, after_run={"other": T0})})
    rig.tick()
    assert big.wait(WAIT)
    rig.seed(other=JobState(last_run=T0 + timedelta(minutes=1), last_executed=T0 + timedelta(minutes=1),
                            last_status="success"), **{"after-other": JobState(after_run={"other": T0})})

    def ends_big():
        release_big.set()
        _until(lambda: rig.disk("big"), "the parent's record")
        rig.does.pop("big", None)
        return "success"
    rig.does["after-other"] = ends_big
    rig.tick(10)
    rig.idle()
    rig.tick()
    rig.idle()
    assert [r for r in rig.runs if r in ("big", "child")] == ["big", "child", "big"]


def test_a_parent_run_that_ended_while_the_dependent_ran_is_answered_too(rig):
    """The dependent is stamped at its end, after the parent's second run: only what its
    record says it answered can tell that run apart."""
    rig.jobs = [_job("parent", "0 0 1 1 *"), _job("child", "after:parent")]
    rig.seed(parent=JobState(last_run=T0, last_executed=T0, last_status="success"))
    started, release = rig.blocks("child", stamp_end=True)
    tick = rig.thread(rig.tick)
    assert started.wait(WAIT)
    rig.clock += timedelta(minutes=1)
    sched.run_job("parent")
    rig.clock += timedelta(minutes=1)
    release.set()
    tick.join(WAIT)
    del rig.does["child"]
    rig.tick()
    rig.tick()
    assert rig.runs == ["child", "parent", "child"]


def test_run_now_of_a_dependent_during_the_parents_first_run_does_not_answer_that_run(rig):
    """Script and agent runs are stamped with their start, so the parent's run is older than
    the dependent's although it ended later."""
    rig.jobs = [_job("big", "0 6 * * *", long_running=True), _job("child", "after:big")]
    started, release = rig.blocks("big")
    rig.tick()
    assert started.wait(WAIT)
    rig.clock += timedelta(minutes=1)
    sched.run_job("child")
    release.set()
    rig.idle()
    rig.tick()
    rig.tick()
    assert rig.runs == ["big", "child", "child"]


def test_a_dependent_moved_to_another_parent_waits_for_that_parents_next_run(rig):
    rig.jobs = [_job("a", "0 0 1 1 *"), _job("b", "0 0 1 1 *"), _job("child", "after:b")]
    rig.seed(a=JobState(last_run=T0, last_executed=T0, last_status="success"),
             b=JobState(last_run=T0 + timedelta(minutes=1), last_executed=T0 + timedelta(minutes=1)),
             child=JobState(last_run=T0 + timedelta(minutes=2), after_run={"a": T0}))
    rig.tick()
    assert rig.runs == []


def test_a_skipped_parent_triggers_nothing_and_hides_no_earlier_run(rig):
    rig.jobs = [_job("parent"), _job("child", "after:parent", long_running=True),
                _job("other", long_running=True)]
    rig.does["parent"] = lambda: "skipped"
    rig.jobs[2].enabled = False
    rig.tick()
    rig.idle()
    assert rig.runs == ["parent"]
    # a real run whose dependent has to wait; the parent's next run is skipped meanwhile
    rig.jobs[2].enabled = True
    started, release = rig.blocks("other")
    rig.does["parent"] = lambda: "success"
    rig.tick(5)
    assert started.wait(WAIT)
    rig.does["parent"] = lambda: "skipped"
    rig.tick(5)
    release.set()
    rig.idle()
    assert rig.runs.count("child") == 1


def test_records_written_before_this_version_trigger_no_dependent_twice(rig):
    rig.jobs = [_job("parent", "0 0 1 1 *"), _job("child", "after:parent")]
    rig.seed(parent=JobState(last_run=T0, last_status="success"),
             child=JobState(last_run=T0, last_status="success"))
    rig.tick()
    assert rig.runs == []
    rig.seed(parent=JobState(last_run=T0 + timedelta(minutes=1), last_status="success"),
             child=JobState(last_run=T0, last_status="success"))
    rig.tick()
    assert rig.runs == ["child"]


# ── events ────────────────────────────────────────────────────────────

def _pending():
    return [e["event_name"] + ":" + str(e["data"].get("n", "")) for e in sched.load_state().pending_events]


def test_an_event_appended_during_a_run_is_kept_and_answered_at_the_next_tick(rig):
    rig.jobs = [_job("on-commit", "on:git_commit")]
    sched.emit_event_atomic("git_commit", {"n": 1})

    def body():
        if rig.runs.count("on-commit") == 1:
            sched.emit_event_atomic("git_commit", {"n": 2})
            sched.emit_event_atomic("other", {"n": 3})
        return "success"
    rig.does["on-commit"] = body
    rig.tick()
    assert _pending() == ["git_commit:2", "other:3"]
    rig.tick()
    assert _pending() == ["other:3"]
    rig.tick()
    assert rig.runs == ["on-commit"] * 2


def test_two_jobs_on_one_event_each_answer_it_once_though_one_is_long(rig):
    rig.jobs = [_job("quick", "on:git_commit"), _job("slow", "on:git_commit", long_running=True)]
    sched.emit_event_atomic("git_commit", {"n": 1})
    started, release = rig.blocks("slow")
    rig.tick()
    assert started.wait(WAIT)
    assert _pending() == ["git_commit:1"], "a restart now must leave the event for the long job"
    rig.tick(1)
    release.set()
    rig.idle()
    assert _pending() == []
    rig.tick(1)
    assert sorted(rig.runs) == ["quick", "slow"]


def test_an_event_goes_when_the_last_job_that_had_to_answer_it_is_paused(rig):
    rig.jobs = [_job("quick", "on:git_commit"), _job("slow", "on:git_commit", long_running=True),
                _job("busy", long_running=True), _job("probe")]
    started, release = rig.blocks("busy")
    rig.tick()
    assert started.wait(WAIT)
    sched.emit_event_atomic("git_commit", {"n": 1})
    rig.tick()
    assert _pending() == ["git_commit:1"]
    rig.jobs[1] = _job("slow", "on:git_commit", long_running=True, enabled=False)
    rig.tick(5)
    release.set()
    rig.idle()
    assert _pending() == [] and "slow" not in rig.runs


@pytest.mark.parametrize("status, left", [("failed", []), ("auth_failed", ["git_commit:1"])])
def test_only_an_auth_failure_keeps_its_event(rig, status, left):
    rig.jobs = [_job("on-commit", "on:git_commit")]
    sched.emit_event_atomic("git_commit", {"n": 1})
    rig.does["on-commit"] = lambda: status
    rig.tick()
    assert _pending() == left


def test_run_now_leaves_the_event_for_the_tick(rig):
    rig.jobs = [_job("on-commit", "on:git_commit")]
    sched.emit_event_atomic("git_commit", {"n": 1})
    sched.run_job("on-commit")
    assert _pending() == ["git_commit:1"]


# ── who else writes the state ─────────────────────────────────────────

def test_a_job_deleted_while_it_runs_gets_no_record_back(rig):
    gone, stays = _job("gone", long_running=True), _job("stays")
    rig.jobs = [gone, stays]
    started, release = rig.blocks("gone")
    rig.tick()
    assert started.wait(WAIT)
    # as core/brain_teardown: the jobs file first, then the record
    sched.USER_JOBS_FILE.write_text(yaml.safe_dump({"jobs": [{"id": "stays"}]}))
    rig.jobs = [stays]
    release.set()
    rig.idle()
    assert rig.runs.count("gone") == 1
    assert set(sched.load_state().jobs) == {"stays"}


@pytest.mark.parametrize("content", ["", "jobs: [unclosed"])
def test_a_jobs_file_that_cannot_be_read_costs_no_record(rig, content):
    rig.jobs = [_job("mine")]
    started, release = rig.blocks("mine")
    tick = rig.thread(rig.tick)
    assert started.wait(WAIT)
    sched.USER_JOBS_FILE.write_text(content)
    rig.jobs = []       # what load_jobs returns of such a file
    release.set()
    tick.join(WAIT)
    assert rig.disk("mine").total_runs == 1


@pytest.mark.parametrize("jobs_file", [True, False])
def test_maintenance_drops_orphaned_records_on_disk_and_no_other(rig, monkeypatch, jobs_file):
    rig.jobs = [_job("upkeep", type="maintenance"), _job("other", "0 0 1 1 *")]
    if jobs_file:
        sched.USER_JOBS_FILE.write_text(yaml.safe_dump({"jobs": [{"id": "upkeep"}, {"id": "other"}]}))
    rig.seed(orphan=JobState(total_runs=1), other=JobState(last_run=T0, total_runs=1))

    def purge(**kw):
        sched.run_job("other")      # another job ends while maintenance runs
        return {"purged_count": 0}
    monkeypatch.setattr(executor, "_purge_terminal_todos", purge)
    rig.tick()
    assert set(sched.load_state().jobs) == {"upkeep", "other"}
    assert rig.disk("other").total_runs == 2


# ── a state that cannot be read or written ────────────────────────────

@pytest.mark.parametrize("fails", ["read", "write"])
def test_a_record_that_cannot_be_saved_counts_and_is_saved_later(rig, monkeypatch, fails):
    rig.jobs = [_job("mine"), _job("other", "0 0 1 1 *")]
    rig.seed(other=JobState(last_run=T0, total_runs=1))
    real_load, broken = sched.load_state, []

    def refuse(real):
        def call(*a):
            if broken:
                raise OSError(24, "Too many open files")
            return real(*a)
        return call
    name = "_parse_state" if fails == "read" else "save_state"
    monkeypatch.setattr(sched, name, refuse(getattr(sched, name)))
    rig.does["mine"] = lambda: broken.append(1) or "success"
    if fails == "read":     # the tick stops at its next look at the state, and starts nothing
        with pytest.raises(OSError):
            rig.tick()
    else:
        rig.tick()
    broken.clear()
    assert set(real_load().jobs) == {"other"}, "the others' records were left alone"
    if fails == "write":
        broken.append(1)
        rig.tick()          # still failing: the run counts from memory
        broken.clear()
    rig.tick()
    assert rig.runs == ["mine"]
    assert set(real_load().jobs) == {"mine", "other"} and sched._unsaved == []


def test_a_record_saved_late_does_not_replace_the_one_of_a_later_run(rig, monkeypatch):
    rig.jobs = [_job("mine")]
    real, full = sched.save_state, [1]

    def save(state):
        if full:
            raise OSError(28, "No space left on device")
        real(state)
    monkeypatch.setattr(sched, "save_state", save)
    rig.tick()
    full.clear()
    later = rig.clock + timedelta(minutes=1)
    rig.seed(mine=JobState(last_run=later, total_runs=2))      # --run-now in another process
    rig.tick()
    assert rig.disk("mine").total_runs == 2 and rig.disk("mine").last_run == later


def test_without_file_locks_a_job_still_counts_and_is_recorded(rig, monkeypatch):
    def no_locks(fd):
        raise OSError(37, "No locks available")
    monkeypatch.setattr(executor, "flock_exclusive", no_locks)
    rig.jobs = [_job("mine")]
    rig.does["mine"] = lambda: "failed"
    rig.tick()
    assert rig.disk("mine").last_error == "boom"
    assert "mine" in executor.JOB_RESULTS_JSONL.read_text()


def test_a_state_file_that_cannot_be_read_makes_no_job_due(rig, monkeypatch):
    rig.jobs = [_job("mine")]
    rig.seed(mine=JobState(last_run=T0))
    real = Path.read_text

    def read_text(path, *a, **k):
        if path == sched.STATE_FILE:
            raise OSError(24, "Too many open files")
        return real(path, *a, **k)
    monkeypatch.setattr(Path, "read_text", read_text)
    with pytest.raises(OSError):
        rig.tick()
    assert rig.runs == []


def test_a_corrupt_state_file_is_kept_aside_when_it_is_replaced(rig):
    sched.STATE_FILE.write_text('{"jobs": {"a"')
    assert sched.load_state().jobs == {}
    assert not list(sched.STATE_FILE.parent.glob("*.corrupt-*")), "a reader writes nothing"
    sched.emit_event_atomic("e")
    kept = list(sched.STATE_FILE.parent.glob("state.json.corrupt-*"))
    assert [p.read_text() for p in kept] == ['{"jobs": {"a"']


def test_the_run_history_is_not_trimmed_under_an_append(rig, tmp_path):
    """The file's lock, which a second process takes too."""
    rig.does["mine"] = lambda: "failed"         # a first failure writes an alert line
    rig.jobs = [_job("mine")]
    with executor._history_lock():
        run = rig.thread(sched.run_job, "mine")
        run.join(0.3)
        assert run.is_alive() and not executor.JOB_RESULTS_JSONL.exists()
    run.join(WAIT)
    assert "mine" in executor.JOB_RESULTS_JSONL.read_text()


# ── shutdown ──────────────────────────────────────────────────────────

def test_a_job_the_shutdown_broke_off_has_no_record_and_nothing_else_starts(rig):
    rig.jobs = [_job("big", long_running=True), _job("waiting", long_running=True),
                _job("cut"), _job("later")]
    big, release_big = rig.blocks("big")                    # completes all the same
    cut, release_cut = rig.blocks("cut", status="failed")   # its child process was ended
    tick = rig.thread(rig.tick)
    assert big.wait(WAIT) and cut.wait(WAIT)
    executor.stop_jobs()
    release_big.set()
    release_cut.set()
    tick.join(WAIT)
    rig.idle()
    assert sorted(rig.runs) == ["big", "cut"]
    assert set(sched.load_state().jobs) == {"big"}
    assert rig.notified == ["big"] and not executor.JOB_RESULTS_JSONL.exists(), (
        "the person is not told a job failed that will simply run again")
    rig.does.clear()
    rig.tick()              # a tick that begins during the teardown
    assert sched.run_job("later").broken_off
    rig.idle()
    assert sorted(rig.runs) == ["big", "cut"] and set(sched.load_state().jobs) == {"big"}
    executor.accept_jobs()  # the next start
    rig.tick()
    rig.idle()
    assert sorted(rig.runs) == ["big", "cut", "cut", "later", "waiting"]


def test_a_long_job_still_waiting_when_the_teardown_ends_does_not_start(rig):
    """The process waits for its threads at its exit, after the teardown."""
    rig.jobs = [_job("big", long_running=True), _job("waiting", long_running=True)]
    big, release = rig.blocks("big")
    rig.tick()
    assert big.wait(WAIT)
    executor.stop_jobs()
    executor.accept_jobs()
    release.set()
    rig.idle()
    assert rig.runs == ["big"]


def test_a_job_whose_run_was_about_to_start_when_the_shutdown_came_does_not_start(rig, monkeypatch):
    rig.jobs = [_job("mine")]
    load = sched.load_jobs

    def stop_while_reading():
        if sched._running:
            executor.stop_jobs()
        return load()
    monkeypatch.setattr(sched, "load_jobs", stop_while_reading)
    rig.tick()
    assert rig.runs == [] and sched.load_state().jobs == {}


def test_a_broken_off_refresh_leaves_no_row_in_the_history(rig, monkeypatch):
    from jobs.handlers import ddd_refresh
    rig.jobs = [_job("refresh", type="ddd_refresh")]
    monkeypatch.setattr(executor, "JOB_RESULTS_DIR", executor.JOB_RESULTS_JSONL.parent)

    def ended():
        executor.stop_jobs()
        return {"status": "error", "summary": "git was ended"}
    monkeypatch.setattr(ddd_refresh, "run_ddd_refresh", ended)
    rig.tick()
    assert not executor.JOB_RESULTS_JSONL.exists() and sched.load_state().jobs == {}


def test_the_stop_signal_itself_reaches_the_jobs_before_the_servers_handler(monkeypatch):
    """On a Hive the jobs' child processes get SIGTERM with the backend, long before its
    teardown runs."""
    import signal
    import main
    seen, before = [], executor.shutdown_count()
    original = signal.signal(signal.SIGTERM, lambda *a: seen.append(executor.shutdown_count()))
    try:
        put_back = main._stop_jobs_on_sigterm()
        signal.raise_signal(signal.SIGTERM)
        assert seen == [before + 1]
        put_back()
        signal.raise_signal(signal.SIGTERM)
        assert seen == [before + 1] * 2
    finally:
        signal.signal(signal.SIGTERM, original)
        executor.accept_jobs()


# ── two processes ─────────────────────────────────────────────────────

_WRITER = """
import sys
from pathlib import Path
from datetime import datetime, timezone
from jobs import scheduler as s
from jobs.models import Job, JobResult, JobState, SchedulerState
s.STATE_FILE, s.USER_JOBS_FILE = Path(sys.argv[1]), Path(sys.argv[1] + ".none")
me = sys.argv[2]
job = Job(id=me, name=me, type="script", schedule="* * * * *")
s.load_jobs = lambda: [job]
print("ready", flush=True); sys.stdin.readline()
for n in range(1, 41):
    s._record_end(job, SchedulerState(jobs={me: JobState(total_runs=n)}),
                  JobResult(job_id=me, status="success"), seen=None, event_ids=set(), jobs=[job], pruned=set())
    if n % 4 == 0:
        s.emit_event_atomic("e", {"from": me, "n": n})
"""


def test_two_processes_writing_their_records_lose_none_and_no_read_is_torn(rig):
    rig.seed(seed=JobState(total_runs=1))
    env = {**os.environ, "PYTHONPATH": str(BACKEND)}
    procs = [subprocess.Popen([sys.executable, "-c", _WRITER, str(sched.STATE_FILE), me], cwd=BACKEND,
                              env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
             for me in ("p1", "p2")]
    try:
        for p in procs:
            assert p.stdout.readline().strip() == "ready"
        for p in procs:
            p.stdin.write("go\n")
            p.stdin.flush()
        reads = 0
        while any(p.poll() is None for p in procs):
            assert "seed" in sched.load_state().jobs, "half a file was read as a fresh state"
            reads += 1
        assert reads > 10 and [p.returncode for p in procs] == [0, 0]
    finally:
        for p in procs:
            p.kill()
            p.wait()
    state = sched.load_state()
    assert {k: v.total_runs for k, v in state.jobs.items()} == {"seed": 1, "p1": 40, "p2": 40}
    assert len(state.pending_events) == 20


def test_the_cli_in_a_process_of_its_own_and_a_running_job_keep_each_others_record(rig, tmp_path):
    data = tmp_path / "data"
    jobs_dir = data / "SwarmWS" / "Services" / "swarm-jobs"
    jobs_dir.mkdir(parents=True)
    (jobs_dir / "user-jobs.yaml").write_text(yaml.safe_dump({"jobs": [
        {"id": "cli-job", "name": "c", "type": "script", "schedule": "0 0 1 1 *",
         "config": {"command": "echo hi"}}]}))
    sched.STATE_FILE = jobs_dir / "state.json"      # the rig's monkeypatch restores it
    rig.jobs = [_job("mine")]
    started, release = rig.blocks("mine")
    tick = rig.thread(rig.tick)
    assert started.wait(WAIT)
    env = {**os.environ, "SWARM_DATA_DIR": str(data), "PYTHONPATH": str(BACKEND)}
    env.pop("SWARM_WORKSPACE", None)
    done = subprocess.run([sys.executable, "-m", "jobs.scheduler", "--run-now", "cli-job"],
                          cwd=BACKEND, env=env, capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout.splitlines()[-1])["status"] == "success"
    release.set()
    tick.join(WAIT)
    assert {k: v.total_runs for k, v in sched.load_state().jobs.items()} == {"cli-job": 1, "mine": 1}


# ── a long job outlives who started it ───────────────────────────────────────

def test_a_job_started_in_the_background_runs_though_it_is_not_due(rig):
    rig.jobs = [_job("long", schedule="0 6 1 * *", long_running=True)]
    started, release = rig.blocks("long")
    sched.start_job("long")             # returns while it runs
    assert started.wait(WAIT)
    with pytest.raises(sched.JobAlreadyRunning):
        sched.start_job("long")
    release.set()
    _until(lambda: "long" not in sched._queued and "long" not in sched._running, "the job ends")
    rig.does["long"] = lambda: "success"
    sched.start_job("long")             # it just ran: not due before next month
    _until(lambda: rig.runs == ["long", "long"], "it runs again")


@pytest.mark.parametrize("code, err, long, ended, here", [
    (0, "", True, 0, []),                               # the backend has it
    (1, "HTTP 409: already running", True, 1, []),
    (1, "HTTP 403: no caller", True, None, ["j"]),      # a plain terminal: run here
    (2, "cannot reach the daemon", True, None, ["j"]),
    (0, "", False, None, ["j"]),                        # a short job is run and answered here
])
def test_run_now_of_a_long_job_is_the_backends(rig, monkeypatch, code, err, long, ended, here):
    from core import daemon_api
    rig.jobs = [_job("j", long_running=long)]
    asked = []

    def api(argv):
        asked.append(json.loads(argv[3]))
        print('{"status": "started"}' if not code else err, file=sys.stdout if not code else sys.stderr)
        return code
    monkeypatch.setattr(daemon_api, "main", api)
    monkeypatch.setattr(sys, "argv", ["scheduler", "--run-now", "j"])
    if ended is None:
        sched.main()
    else:
        with pytest.raises(SystemExit) as e:
            sched.main()
        assert e.value.code == ended
    assert rig.runs == here
    assert asked == ([{"job_id": "j", "background": True}] if long else [])
