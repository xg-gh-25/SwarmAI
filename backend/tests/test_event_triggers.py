"""Tests for event-driven job triggers.

Validates:
- AC1: Job with on:git_commit schedule executes on next scheduler tick
- AC2: emit_event_atomic creates pending event in state
- AC4: Code_intel reindex handler works
- AC6: Existing cron/after:X unchanged (regression-free)

What a run does to the queue (an event answered once, one appended meanwhile kept) is
tested with the real scheduler in test_job_runs_concurrent.py.
"""

import uuid
from datetime import datetime, timezone

import pytest

from jobs.models import Job, SchedulerState


# ── AC1: on:git_commit job becomes due after event emitted ──────────


class TestEventTriggeredJobDue:
    """A job with schedule 'on:git_commit' should be due when a matching
    pending event exists in state, and not due otherwise."""

    def test_event_job_not_due_without_pending_event(self):
        """Job with on:X is NOT due when no matching event is pending."""
        from jobs.scheduler import is_job_due

        job = Job(
            id="code-intel-reindex", name="Reindex", type="script",
            schedule="on:git_commit", config={},
        )
        state = SchedulerState()
        assert is_job_due(job, state) is False

    def test_event_job_due_with_matching_pending_event(self):
        """Job with on:X IS due when a matching event is pending."""
        from jobs.scheduler import is_job_due

        job = Job(
            id="code-intel-reindex", name="Reindex", type="script",
            schedule="on:git_commit", config={},
        )
        state = SchedulerState()
        # Simulate a pending event
        state.pending_events.append({
            "event_id": str(uuid.uuid4()),
            "event_name": "git_commit",
            "emitted_at": datetime.now(timezone.utc).isoformat(),
            "data": {"files": ["Knowledge/Notes/test.md"]},
        })
        assert is_job_due(job, state) is True

    def test_event_job_not_due_for_wrong_event_name(self):
        """Job with on:git_commit is NOT due for on:file_change events."""
        from jobs.scheduler import is_job_due

        job = Job(
            id="code-intel-reindex", name="Reindex", type="script",
            schedule="on:git_commit", config={},
        )
        state = SchedulerState()
        state.pending_events.append({
            "event_id": str(uuid.uuid4()),
            "event_name": "file_change",  # different event
            "emitted_at": datetime.now(timezone.utc).isoformat(),
            "data": {},
        })
        assert is_job_due(job, state) is False


# ── AC2: emit_event_atomic creates pending event in state ───────────


class TestEmitEvent:
    """emit_event_atomic() should add an entry to the on-disk pending_events."""

    @pytest.fixture
    def sched(self, tmp_path, monkeypatch):
        import jobs.scheduler as sched
        monkeypatch.setattr(sched, "STATE_FILE", tmp_path / "state.json")
        return sched

    def test_emit_event_adds_to_pending(self, sched):
        """Calling emit_event_atomic adds one entry to pending_events."""
        sched.emit_event_atomic("git_commit", data={"message": "chore: test"})

        state = sched.load_state()
        assert len(state.pending_events) == 1
        event = state.pending_events[0]
        assert event["event_name"] == "git_commit"
        assert event["data"]["message"] == "chore: test"
        assert "event_id" in event
        assert "emitted_at" in event

    def test_emit_event_generates_unique_ids(self, sched):
        """Each emit produces a unique event_id."""
        sched.emit_event_atomic("git_commit", data={})
        sched.emit_event_atomic("git_commit", data={})

        ids = [e["event_id"] for e in sched.load_state().pending_events]
        assert ids[0] != ids[1]


# ── AC6: Existing cron/after:X unchanged (regression-free) ──────────


class TestRegressionExistingSchedules:
    """Existing cron and after:X schedules must continue working."""

    def test_cron_job_still_due(self):
        """A standard cron job that's never run is still due."""
        from jobs.scheduler import is_job_due

        job = Job(
            id="fetch", name="Fetch", type="script",
            schedule="0 2,8,14 * * *", config={},
        )
        state = SchedulerState()
        assert is_job_due(job, state) is True

    def test_after_dependency_still_works(self):
        """after:X job is due when dependency just ran."""
        from jobs.scheduler import is_job_due
        from jobs.models import JobState

        job = Job(
            id="digest", name="Digest", type="script",
            schedule="after:fetch", config={},
        )
        state = SchedulerState()
        state.jobs["fetch"] = JobState(
            last_run=datetime.now(timezone.utc),
            last_status="success",
        )
        assert is_job_due(job, state) is True

    def test_disabled_job_not_due(self):
        """Disabled jobs are never due regardless of schedule type."""
        from jobs.scheduler import is_job_due

        job = Job(
            id="test", name="Test", type="script",
            schedule="on:git_commit", enabled=False, config={},
        )
        state = SchedulerState()
        state.pending_events.append({
            "event_id": "x", "event_name": "git_commit",
            "emitted_at": datetime.now(timezone.utc).isoformat(),
            "data": {},
        })
        assert is_job_due(job, state) is False


# ── AC7: the queue stays bounded ────────────────────────────────────


def test_pending_events_are_capped(tmp_path, monkeypatch):
    """However many events nobody answers, the queue stays at its cap, newest kept."""
    import jobs.scheduler as sched
    monkeypatch.setattr(sched, "STATE_FILE", tmp_path / "state.json")
    for i in range(sched._MAX_PENDING_EVENTS + 20):
        sched.emit_event_atomic("x", {"n": i})
    pending = sched.load_state().pending_events
    assert len(pending) <= sched._MAX_PENDING_EVENTS
    assert pending[-1]["data"]["n"] == sched._MAX_PENDING_EVENTS + 19


class TestFailedEventJobWaitsForItsNextEvent:
    """A failing event job is not retried on every hourly tick: its run consumes the
    events it was triggered by, so it runs again at its next event (the scheduler's
    circuit breaker that used to stop it after 3 failures is gone)."""

    def _run(self, tmp_path, monkeypatch, status):
        import jobs.scheduler as sched
        from jobs.models import Job, JobResult
        monkeypatch.setattr(sched, "STATE_FILE", tmp_path / "state.json")
        job = Job(id="on-commit", name="on commit", type="script", schedule="on:git_commit",
                  category="user")
        monkeypatch.setattr(sched, "load_jobs", lambda: [job])
        monkeypatch.setattr(sched, "execute_job",
                            lambda j, s, ids=None: JobResult(job_id=j.id, status=status))
        sched.save_state(SchedulerState(pending_events=[{
            "event_id": "c1", "event_name": "git_commit",
            "emitted_at": datetime.now(timezone.utc).isoformat(), "data": {},
        }]))
        sched.run_scheduler()
        return [e["event_name"] for e in sched.load_state().pending_events]

    def test_a_failed_run_consumes_its_event(self, tmp_path, monkeypatch):
        assert self._run(tmp_path, monkeypatch, "failed") == []

    def test_an_auth_failure_keeps_its_event_for_the_fast_retry(self, tmp_path, monkeypatch):
        assert self._run(tmp_path, monkeypatch, "auth_failed") == ["git_commit"]
