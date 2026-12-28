"""
Tests for backend/jobs/ — the product-level job system.

Covers: models, cron_utils, system_jobs, scheduler, paths, API router.
"""

from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest
import yaml


# ── Models ──────────────────────────────────────────────────────────────

class TestModels:
    def test_job_defaults(self):
        from jobs.models import Job
        job = Job(id="test", name="Test", type="script", schedule="0 * * * *")
        assert job.enabled is True
        assert job.category == "system"
        assert not hasattr(job.safety, "max_budget_usd")      # no per-job spend cap

    def test_job_time_limit_defaults_to_the_hang_guard(self):
        """A job's time limit only catches a hang: by default it is the unattended hang
        guard, not a few minutes that cut a slow real run. A value a jobs file sets stays."""
        from core.attention_auto import HANG_GUARD_S
        from jobs.models import Job, JobSafety
        assert JobSafety().timeout_seconds == HANG_GUARD_S
        job = Job.model_validate({"id": "t", "name": "T", "type": "agent_task",
                                  "schedule": "0 * * * *", "safety": {"timeout_seconds": 900}})
        assert job.safety.timeout_seconds == 900

    def test_scheduler_state_empty(self):
        from jobs.models import SchedulerState
        state = SchedulerState()
        assert state.jobs == {}

    def test_job_result_fields(self):
        from jobs.models import JobResult
        result = JobResult(job_id="test", status="success", summary="OK")
        assert result.tokens_used == 0
        assert result.error is None

    def test_feed_types(self):
        from jobs.models import FeedType
        assert FeedType.RSS == "rss"
        assert FeedType.HACKER_NEWS == "hacker-news"
        assert FeedType.GITHUB_RELEASES == "github-releases"

    def test_scheduler_state_serialization(self):
        from jobs.models import SchedulerState, JobState
        state = SchedulerState(
            jobs={"test": JobState(last_run=datetime(2026, 3, 24, tzinfo=timezone.utc), last_status="success")},
        )
        data = json.loads(state.model_dump_json())
        restored = SchedulerState.model_validate(data)
        assert restored.jobs["test"].last_status == "success"

    def test_scheduler_state_loads_retired_counter_keys(self):
        """An old state.json with the retired monthly counters still loads."""
        from jobs.models import SchedulerState
        old = {"jobs": {}, "monthly_tokens_used": 7, "monthly_spend_usd": 1.23,
               "monthly_reset_date": "2026-03"}
        assert SchedulerState.model_validate(old).jobs == {}


# ── Cron Utils ──────────────────────────────────────────────────────────

class TestCronUtils:
    def test_never_run_is_always_due(self):
        from jobs.cron_utils import is_cron_due
        last_run = datetime(2020, 1, 1, tzinfo=timezone.utc)
        now = datetime(2026, 3, 24, 10, 0, tzinfo=timezone.utc)
        assert is_cron_due("0 * * * *", last_run, now) is True

    def test_hourly_after_one_hour(self):
        from jobs.cron_utils import is_cron_due
        last_run = datetime(2026, 3, 24, 9, 0, tzinfo=timezone.utc)
        now = datetime(2026, 3, 24, 10, 5, tzinfo=timezone.utc)
        assert is_cron_due("0 * * * *", last_run, now) is True

    def test_hourly_within_same_hour(self):
        from jobs.cron_utils import is_cron_due
        last_run = datetime(2026, 3, 24, 10, 0, tzinfo=timezone.utc)
        now = datetime(2026, 3, 24, 10, 30, tzinfo=timezone.utc)
        assert is_cron_due("0 * * * *", last_run, now) is False

    def test_daily_at_8am(self):
        from jobs.cron_utils import is_cron_due
        last_run = datetime(2026, 3, 23, 8, 0, tzinfo=timezone.utc)
        now = datetime(2026, 3, 24, 8, 5, tzinfo=timezone.utc)
        assert is_cron_due("0 8 * * *", last_run, now) is True

    def test_weekdays_only(self):
        from jobs.cron_utils import is_cron_due
        last_run = datetime(2026, 3, 22, 9, 0, tzinfo=timezone.utc)  # Sunday
        now = datetime(2026, 3, 23, 9, 5, tzinfo=timezone.utc)  # Monday
        assert is_cron_due("0 9 * * 1-5", last_run, now) is True

    def test_weekend_skip(self):
        from jobs.cron_utils import is_cron_due
        last_run = datetime(2026, 3, 21, 9, 0, tzinfo=timezone.utc)  # Friday
        now = datetime(2026, 3, 22, 9, 5, tzinfo=timezone.utc)  # Saturday
        assert is_cron_due("0 9 * * 1-5", last_run, now) is False

    def test_multiple_hours(self):
        from jobs.cron_utils import is_cron_due
        last_run = datetime(2026, 3, 24, 8, 5, tzinfo=timezone.utc)
        now = datetime(2026, 3, 24, 14, 5, tzinfo=timezone.utc)
        assert is_cron_due("0 8,14,20 * * *", last_run, now) is True

    @pytest.mark.parametrize("expr,last,now,due", [
        # a monthly job comes due again a month after its last run, not only within a week of it
        ("0 6 1 * *", (2026, 3, 1, 6, 5), (2026, 3, 31, 23, 59), False),
        ("0 6 1 * *", (2026, 3, 1, 6, 5), (2026, 4, 1, 6, 1), True),
        # missed while the machine was off: caught up later
        ("0 6 1 * *", (2026, 3, 1, 6, 5), (2026, 4, 20, 9, 0), True),
        ("0 6 1 1 *", (2025, 1, 1, 6, 5), (2025, 12, 31, 9, 0), False),
        ("0 6 1 1 *", (2025, 1, 1, 6, 5), (2026, 1, 1, 6, 0), True),
        ("0 6 31 2 *", (2020, 1, 1, 0, 0), (2026, 1, 1, 0, 0), False),   # no such date
        ("0 6 * * *", (2026, 3, 2, 6, 0), (2026, 3, 1, 6, 0), False),     # a last run ahead of the clock
    ])
    def test_schedules_rarer_than_weekly(self, expr, last, now, due):
        from jobs.cron_utils import is_cron_due
        at = lambda t: datetime(*t, tzinfo=timezone.utc)  # noqa: E731
        assert is_cron_due(expr, at(last), at(now)) is due

    def test_step_every_15_min(self):
        from jobs.cron_utils import is_cron_due
        last_run = datetime(2026, 3, 24, 10, 0, tzinfo=timezone.utc)
        now = datetime(2026, 3, 24, 10, 16, tzinfo=timezone.utc)
        assert is_cron_due("*/15 * * * *", last_run, now) is True

    def test_invalid_expression(self):
        from jobs.cron_utils import is_cron_due
        with pytest.raises(ValueError, match="expected 5 fields"):
            is_cron_due("bad", datetime(2026, 1, 1, tzinfo=timezone.utc))

    @pytest.mark.parametrize("expr", ["*/0 * * * *", "0 */0 * * *", "5,*/0 * * * *", "0 9 * * */-1"])
    def test_a_step_below_one_is_an_invalid_expression(self, expr):
        """It used to divide by zero: validate-cron and create ended in a traceback
        instead of the message their callers show."""
        from jobs.cron_utils import is_cron_due
        from jobs.job_manager import _validate_cron
        with pytest.raises(ValueError, match="step"):
            is_cron_due(expr, datetime(2026, 1, 1, tzinfo=timezone.utc))
        valid, message = _validate_cron(expr)
        assert valid is False and message.startswith("Invalid cron expression")

    def test_matches_wildcard(self):
        from jobs.cron_utils import _matches
        assert _matches("*", 5) is True

    def test_matches_exact(self):
        from jobs.cron_utils import _matches
        assert _matches("5", 5) is True
        assert _matches("5", 6) is False

    def test_matches_range(self):
        from jobs.cron_utils import _matches
        assert _matches("1-5", 3) is True
        assert _matches("1-5", 6) is False

    def test_matches_step(self):
        from jobs.cron_utils import _matches
        assert _matches("*/15", 0) is True
        assert _matches("*/15", 15) is True
        assert _matches("*/15", 7) is False

    def test_matches_comma(self):
        from jobs.cron_utils import _matches
        assert _matches("8,14,20", 14) is True
        assert _matches("8,14,20", 10) is False


# ── System Jobs ────────────────────────────────────────────────────────

class TestSystemJobs:
    def test_system_jobs_count(self):
        from jobs.system_jobs import SYSTEM_JOBS
        assert len(SYSTEM_JOBS) >= 14

    def test_system_job_ids_unique(self):
        from jobs.system_jobs import SYSTEM_JOBS
        ids = [j.id for j in SYSTEM_JOBS]
        assert len(ids) == len(set(ids))

    def test_system_jobs_all_enabled(self):
        """All system jobs should be enabled (pre-flight handles missing config)."""
        from jobs.system_jobs import SYSTEM_JOBS
        assert all(j.enabled for j in SYSTEM_JOBS)

    def test_system_jobs_all_system_category(self):
        from jobs.system_jobs import SYSTEM_JOBS
        assert all(j.category == "system" for j in SYSTEM_JOBS)

    def test_standalone_jobs_have_weekly_schedule(self):
        """ddd-refresh runs on its own weekly schedule."""
        from jobs.system_jobs import SYSTEM_JOBS
        ddd = next(j for j in SYSTEM_JOBS if j.id == "ddd-refresh")
        assert "* * 1" in ddd.schedule   # Mondays (day 1)

    def test_memory_health_job_is_gone(self):
        """The weekly memory-health job (model-proposed "stale" removals) is deleted."""
        import importlib.util
        from jobs.models import JobType
        from jobs.system_jobs import SYSTEM_JOB_IDS
        assert "memory-health" not in SYSTEM_JOB_IDS
        assert "memory_health" not in {t.value for t in JobType}
        assert importlib.util.find_spec("jobs.handlers.memory_health") is None

    def test_new_job_types_in_enum(self):
        """All new job types are registered in JobType enum."""
        from jobs.models import JobType
        assert JobType("ddd_refresh") == JobType.DDD_REFRESH

    def test_get_all_returns_copy(self):
        from jobs.system_jobs import get_all_system_jobs, SYSTEM_JOBS
        copy = get_all_system_jobs()
        assert copy == SYSTEM_JOBS
        assert copy is not SYSTEM_JOBS


# ── Paths ──────────────────────────────────────────────────────────────

class TestPaths:
    def test_paths_are_absolute(self):
        from jobs.paths import SWARMWS, STATE_FILE, CONFIG_FILE
        assert SWARMWS.is_absolute()
        assert STATE_FILE.is_absolute()
        assert CONFIG_FILE.is_absolute()

    def test_jobs_data_under_swarmws(self):
        from jobs.paths import SWARMWS, JOBS_DATA_DIR
        assert str(JOBS_DATA_DIR).startswith(str(SWARMWS))

    def test_state_file_in_data_dir(self):
        from jobs.paths import JOBS_DATA_DIR, STATE_FILE
        assert STATE_FILE.parent == JOBS_DATA_DIR


# ── Migration ─────────────────────────────────────────────────────────

class TestMigrateLegacyStateDir:
    """Tests for _migrate_legacy_state_dir — runs on every startup for existing users."""

    def test_migrates_files_from_old_to_new(self, tmp_path, monkeypatch):
        """Old dir exists with known files → files move to STATE_DIR."""
        from jobs import paths

        old_dir = tmp_path / ".context"
        old_dir.mkdir()
        (old_dir / "session_checkpoint.json").write_text('{"test": 1}')

        state_dir = tmp_path / "state"
        monkeypatch.setattr(paths, "APP_DATA_DIR", tmp_path)
        monkeypatch.setattr(paths, "STATE_DIR", state_dir)

        paths._migrate_legacy_state_dir()

        assert (state_dir / "session_checkpoint.json").read_text() == '{"test": 1}'
        assert not old_dir.exists()  # empty dir removed

    def test_noop_when_old_dir_missing(self, tmp_path, monkeypatch):
        """Old dir doesn't exist → no-op, no error."""
        from jobs import paths

        monkeypatch.setattr(paths, "APP_DATA_DIR", tmp_path)
        monkeypatch.setattr(paths, "STATE_DIR", tmp_path / "state")

        paths._migrate_legacy_state_dir()  # should not raise
        assert not (tmp_path / "state").exists()

    def test_skips_if_target_exists(self, tmp_path, monkeypatch):
        """New file already exists → don't overwrite (no data loss)."""
        from jobs import paths

        old_dir = tmp_path / ".context"
        old_dir.mkdir()
        (old_dir / "session_checkpoint.json").write_text("old")

        state_dir = tmp_path / "state"
        state_dir.mkdir()
        (state_dir / "session_checkpoint.json").write_text("new")

        monkeypatch.setattr(paths, "APP_DATA_DIR", tmp_path)
        monkeypatch.setattr(paths, "STATE_DIR", state_dir)

        paths._migrate_legacy_state_dir()

        # New file preserved, old file untouched (not moved)
        assert (state_dir / "session_checkpoint.json").read_text() == "new"
        assert (old_dir / "session_checkpoint.json").exists()

    def test_old_dir_kept_if_has_unexpected_files(self, tmp_path, monkeypatch):
        """Old dir has extra files → dir NOT removed (rmdir fails on non-empty)."""
        from jobs import paths

        old_dir = tmp_path / ".context"
        old_dir.mkdir()
        (old_dir / "session_checkpoint.json").write_text("data")
        (old_dir / "unknown_file.txt").write_text("surprise")

        state_dir = tmp_path / "state"
        monkeypatch.setattr(paths, "APP_DATA_DIR", tmp_path)
        monkeypatch.setattr(paths, "STATE_DIR", state_dir)

        paths._migrate_legacy_state_dir()

        # Known file migrated, but dir stays because unknown_file.txt remains
        assert (state_dir / "session_checkpoint.json").exists()
        assert old_dir.exists()
        assert (old_dir / "unknown_file.txt").exists()


# ── Scheduler ──────────────────────────────────────────────────────────

class TestScheduler:
    def test_load_jobs_includes_system(self):
        from jobs.scheduler import load_jobs
        jobs = load_jobs()
        ids = {j.id for j in jobs}
        assert "weekly-maintenance" in ids
        assert "ddd-refresh" in ids

    def test_is_job_due_disabled(self):
        from jobs.models import Job, SchedulerState
        from jobs.scheduler import is_job_due
        job = Job(id="test", name="Test", type="script", schedule="0 * * * *", enabled=False)
        state = SchedulerState()
        assert is_job_due(job, state) is False

    def test_is_job_due_never_run(self):
        from jobs.models import Job, SchedulerState
        from jobs.scheduler import is_job_due
        job = Job(id="test", name="Test", type="script", schedule="0 * * * *", enabled=True)
        state = SchedulerState()
        assert is_job_due(job, state) is True

    def test_is_job_due_dependency(self):
        from jobs.models import Job, JobState, SchedulerState
        from jobs.scheduler import is_job_due
        dep_time = datetime(2026, 3, 24, 10, 0, tzinfo=timezone.utc)
        state = SchedulerState(
            jobs={"fetch": JobState(last_run=dep_time, last_status="success")}
        )
        job = Job(id="digest", name="Digest", type="script", schedule="after:fetch")
        assert is_job_due(job, state) is True

    def test_is_job_due_dependency_failed_still_runs(self):
        """Dependent job runs after dep completes — even on failure.
        The dependent job handles missing data, not the scheduler."""
        from jobs.models import Job, JobState, SchedulerState
        from jobs.scheduler import is_job_due
        dep_time = datetime(2026, 3, 24, 10, 0, tzinfo=timezone.utc)
        state = SchedulerState(
            jobs={"fetch": JobState(last_run=dep_time, last_status="failed")}
        )
        job = Job(id="digest", name="Digest", type="script", schedule="after:fetch")
        assert is_job_due(job, state) is True

    def test_is_job_due_dependency_skipped_does_not_run(self):
        """Skipped deps (a gate declined the run) don't trigger dependents."""
        from jobs.models import Job, JobState, SchedulerState
        from jobs.scheduler import is_job_due
        dep_time = datetime(2026, 3, 24, 10, 0, tzinfo=timezone.utc)
        state = SchedulerState(
            jobs={"fetch": JobState(last_run=dep_time, last_status="skipped")}
        )
        job = Job(id="digest", name="Digest", type="script", schedule="after:fetch")
        assert is_job_due(job, state) is False

    def test_job_manager_pauses_and_resumes_a_user_job(self, monkeypatch, tmp_path):
        """The one command that turns a user job off and on (the scheduler's own
        ``--enable`` / ``--disable`` did the same and is gone)."""
        from jobs import job_manager as jm
        path = tmp_path / "user-jobs.yaml"
        path.write_text(yaml.dump({"jobs": [{"id": "mine", "name": "Mine", "type": "script",
                                             "schedule": "0 9 * * *", "enabled": True}]}))
        monkeypatch.setattr(jm, "USER_JOBS_FILE", path)
        for command, enabled in (("pause", False), ("resume", True)):
            monkeypatch.setattr(sys, "argv", ["job_manager", command, "mine"])
            jm.main()
            assert yaml.safe_load(path.read_text())["jobs"][0]["enabled"] is enabled

    @pytest.mark.parametrize("command", ["pause", "edit", "delete"])
    def test_job_manager_refuses_a_system_job_and_an_unknown_one(self, monkeypatch, tmp_path, capsys, command):
        from jobs import job_manager as jm
        monkeypatch.setattr(jm, "USER_JOBS_FILE", tmp_path / "user-jobs.yaml")
        rest = ["--json", "{}"] if command == "edit" else []
        for job_id in ("weekly-maintenance", "nope"):
            monkeypatch.setattr(sys, "argv", ["job_manager", command, job_id, *rest])
            with pytest.raises(SystemExit) as e:
                jm.main()
            assert e.value.code == 1
        out = capsys.readouterr().out
        assert "system job 'weekly-maintenance'" in out and "'nope' not found" in out
        assert "jobs.yaml" not in out       # there is no such file: system jobs are code

    def test_failing_job_runs_at_its_next_scheduled_time(self, monkeypatch):
        """A job that failed many runs in a row is not held back: it is due at its next
        cron time and the scheduler runs it."""
        from datetime import timedelta
        import jobs.scheduler as sch
        from jobs.models import Job, JobResult, JobState, SchedulerState
        assert not hasattr(sch, "check_circuit_breaker")
        job = Job(id="flaky", name="Flaky", type="script", schedule="0 * * * *")
        state = SchedulerState(jobs={"flaky": JobState(
            last_run=datetime.now(timezone.utc) - timedelta(hours=2),
            last_status="failed", consecutive_failures=9, last_error="boom")})
        assert sch.is_job_due(job, state) is True
        ran = []
        monkeypatch.setattr(sch, "load_config", lambda: {})
        monkeypatch.setattr(sch, "load_jobs", lambda: [job])
        monkeypatch.setattr(sch, "load_state", lambda: state)
        monkeypatch.setattr(sch, "save_state", lambda state: None)
        monkeypatch.setattr(sch, "execute_job", lambda j, *a, **k: ran.append(j.id) or JobResult(
            job_id=j.id, status="failed", summary="boom"))
        sch.run_scheduler()
        assert ran == ["flaky"]


# ── Tier System ──────────────────────────────────────────────────────

class TestTierSystem:
    """Tests for the per-feed tier field."""

    def test_tier_type_enum_values(self):
        from jobs.models import TierType
        assert TierType.FRONTIER == "frontier"
        assert TierType.RESEARCH == "research"
        assert TierType.ENGINEERING == "engineering"
        assert TierType.OPINION == "opinion"
        assert TierType.AGGREGATE == "aggregate"

    def test_feed_default_tier(self):
        from jobs.models import Feed, TierType
        feed = Feed(id="test", name="Test", type="rss")
        assert feed.tier == TierType.ENGINEERING

    def test_feed_custom_tier(self):
        from jobs.models import Feed, TierType
        feed = Feed(id="test", name="Test", type="rss", tier="frontier")
        assert feed.tier == TierType.FRONTIER

    def test_raw_signal_default_tier(self):
        from jobs.models import RawSignal
        sig = RawSignal(feed_id="test", title="Test", url="https://example.com")
        assert sig.tier == "engineering"

    def test_raw_signal_custom_tier(self):
        from jobs.models import RawSignal
        sig = RawSignal(feed_id="test", title="Test", url="https://example.com", tier="frontier")
        assert sig.tier == "frontier"

    def test_config_yaml_has_tiers(self):
        """config.yaml should have tier field on every feed."""
        import yaml
        config_path = Path(__file__).parent.parent.parent.parent / ".swarm-ai" / "SwarmWS" / "Services" / "swarm-jobs" / "config.yaml"
        if not config_path.exists():
            pytest.skip("config.yaml not found (not running from full workspace)")
        config = yaml.safe_load(config_path.read_text())
        for feed in config.get("feeds", []):
            assert "tier" in feed, f"Feed '{feed['id']}' missing tier field"
            assert feed["tier"] in ("frontier", "research", "engineering", "opinion", "aggregate"), \
                f"Feed '{feed['id']}' has invalid tier: {feed['tier']}"


# ── Workspace Provisioning ─────────────────────────────────────────────

class TestJobProvisioning:
    def test_provision_creates_default_config(self, tmp_path):
        """Verify _provision_job_system creates config files."""
        from core.swarm_workspace_manager import SwarmWorkspaceManager
        mgr = SwarmWorkspaceManager()
        mgr._provision_job_system(tmp_path)

        config_file = tmp_path / "Services" / "swarm-jobs" / "config.yaml"
        assert config_file.exists()
        config = yaml.safe_load(config_file.read_text())
        assert "feeds" in config
        assert len(config["feeds"]) >= 3  # ai-engineering, tool-releases, hn-ai

    def test_provision_creates_user_jobs(self, tmp_path):
        from core.swarm_workspace_manager import SwarmWorkspaceManager
        mgr = SwarmWorkspaceManager()
        mgr._provision_job_system(tmp_path)

        user_jobs = tmp_path / "Services" / "swarm-jobs" / "user-jobs.yaml"
        assert user_jobs.exists()
        data = yaml.safe_load(user_jobs.read_text())
        assert data["jobs"] == []

    def test_provision_creates_state(self, tmp_path):
        from core.swarm_workspace_manager import SwarmWorkspaceManager
        mgr = SwarmWorkspaceManager()
        mgr._provision_job_system(tmp_path)

        state_file = tmp_path / "Services" / "swarm-jobs" / "state.json"
        assert state_file.exists()

    def test_provision_creates_no_signals_dir(self, tmp_path):
        # the signal digest is gone (design 2026-11-20-inbox §10): nothing writes there
        from core.swarm_workspace_manager import SwarmWorkspaceManager
        mgr = SwarmWorkspaceManager()
        mgr._provision_job_system(tmp_path)

        assert not (tmp_path / "Services" / "signals").exists()

    def test_provision_idempotent(self, tmp_path):
        from core.swarm_workspace_manager import SwarmWorkspaceManager
        mgr = SwarmWorkspaceManager()
        mgr._provision_job_system(tmp_path)

        # Modify config to verify it's not overwritten
        config_file = tmp_path / "Services" / "swarm-jobs" / "config.yaml"
        config_file.write_text("custom: true\n")

        mgr._provision_job_system(tmp_path)

        # Should NOT overwrite existing config
        assert config_file.read_text() == "custom: true\n"


# ── API Router ─────────────────────────────────────────────────────────

class TestJobsAPI:
    @pytest.fixture(autouse=True)
    def _seed_jobs_config(self):
        """Give the jobs API its own config.yaml inside the sandboxed app-data dir.

        POST /api/jobs/run → scheduler.load_config(), which `sys.exit(1)`s when
        CONFIG_FILE is missing. These tests used to pass only because CONFIG_FILE
        resolved to the USER'S REAL ~/.swarm-ai/.../swarm-jobs/config.yaml — a hidden
        dependency on production state that made the result machine-specific (and
        empty on any fresh checkout / CI box). Now that conftest roots app-data at a
        sandbox, the file has to be seeded here, explicitly.
        """
        import yaml
        from jobs.paths import CONFIG_FILE
        CONFIG_FILE.parent.mkdir(parents=True, exist_ok=True)
        if not CONFIG_FILE.exists():
            CONFIG_FILE.write_text(
                yaml.safe_dump({"feeds": [], "defaults": {}, "user_context": {}}),
                encoding="utf-8",
            )

    @pytest.fixture
    def client(self):
        from fastapi.testclient import TestClient
        from routers.jobs import router
        from fastapi import FastAPI
        app = FastAPI()
        app.include_router(router)
        return TestClient(app)

    def test_list_jobs(self, client):
        response = client.get("/api/jobs/")
        assert response.status_code == 200
        data = response.json()
        assert isinstance(data, list)
        assert len(data) >= 5  # At least system jobs
        ids = {j["id"] for j in data}
        assert "weekly-maintenance" in ids

    def test_scheduler_status(self, client):
        response = client.get("/api/jobs/status")
        assert response.status_code == 200
        data = response.json()
        # Unified status returns 4 categories
        assert "scheduled_jobs" in data
        assert "session_hooks" in data
        assert "services" in data
        assert "overview" in data
        assert data["scheduled_jobs"].get("total", 0) >= 5
        assert data["overview"]["total_components"] > 0

    def test_the_counts_put_a_job_that_could_not_sign_in_under_failing(self, client, monkeypatch):
        """Its failure is not in consecutive_failures; it was counted as "never run"."""
        from types import SimpleNamespace as NS
        states = {"ok": ("success", 0), "part": ("partial", 0), "skip": ("skipped", 0), "bad": ("failed", 2),
                  "auth": ("auth_failed", 0), "new": ("never", 0), "held": ("skipped", 0)}
        jobs = [NS(id=i, enabled=True) for i in (*states, "unseen")] + [NS(id="off", enabled=False)]
        state = NS(jobs={i: NS(last_status=s, consecutive_failures=n,
                                    last_executed=None if i in ("new", "held") else 1)
                              for i, (s, n) in states.items()})
        monkeypatch.setattr("jobs.scheduler.load_jobs", lambda: jobs)
        monkeypatch.setattr("jobs.scheduler.load_state", lambda: state)
        got = client.get("/api/jobs/status").json()["scheduled_jobs"]
        assert {k: got[k] for k in ("total", "enabled", "healthy", "failing", "never_run")} == {
            "total": 9, "enabled": 8, "healthy": 3, "failing": 2, "never_run": 3}

    def test_run_nonexistent_job(self, client):
        response = client.post("/api/jobs/run", json={"job_id": "nonexistent"})
        assert response.status_code == 404

    def test_run_in_the_background_answers_before_the_job_ends(self, client, monkeypatch):
        from types import SimpleNamespace as NS

        from jobs import scheduler
        started = []
        monkeypatch.setattr(scheduler, "load_jobs", lambda: [NS(id="j", enabled=True)])
        monkeypatch.setattr(scheduler, "start_job", started.append)
        got = client.post("/api/jobs/run", json={"job_id": "j", "background": True})
        assert got.status_code == 200 and got.json()["status"] == "started" and started == ["j"]

        def busy(_job_id):
            raise scheduler.JobAlreadyRunning("j")
        monkeypatch.setattr(scheduler, "start_job", busy)
        assert client.post("/api/jobs/run", json={"job_id": "j", "background": True}).status_code == 409

    def test_run_dry_run(self, client):
        response = client.post("/api/jobs/run", json={"job_id": "weekly-maintenance", "dry_run": True})
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "dry_run"


class TestJobRunsEndpoint:
    """GET /api/jobs/{job_id}/runs — per-job run history (hybrid JSONL index + latest .md body).

    The endpoint reads the .job-results.jsonl index (real per-run status/tokens/
    duration, keyed by exact job_id) and reads ONLY the latest matched run's
    <date>-<slug>.md for the full last_output body. Paths come from jobs.paths,
    never from the raw param — a traversal job_id must NOT escape JOB_RESULTS_DIR.
    """

    @pytest.fixture
    def job_results(self, tmp_path, monkeypatch):
        """A tmp JobResults dir with a jsonl index + one .md, patched into routers.jobs."""
        jr = tmp_path / "JobResults"
        jr.mkdir()
        jsonl = jr / ".job-results.jsonl"
        # Two job_ids; 'alpha' has 2 runs (newest 2026-07-31), 'beta' has 1.
        records = [
            {"job_id": "beta", "job_name": "Beta", "run_at": "2026-07-29T05:00:00+00:00",
             "status": "failed", "summary": "boom", "tokens_used": 10, "duration_seconds": 2.0},
            {"job_id": "alpha", "job_name": "Alpha", "run_at": "2026-07-30T06:00:00+00:00",
             "status": "success", "summary": "old", "tokens_used": 100, "duration_seconds": 5.0},
            {"job_id": "alpha", "job_name": "Alpha", "run_at": "2026-07-31T06:00:00+00:00",
             "status": "success", "summary": "new", "tokens_used": 200, "duration_seconds": 6.0},
        ]
        jsonl.write_text("\n".join(json.dumps(r) for r in records) + "\n")
        # Full last-output body for alpha's latest run (filename mirrors executor: <date>-<slug>.md)
        (jr / "2026-07-31-alpha.md").write_text(
            "---\njob_id: alpha\nstatus: success\n---\n\n## Alpha\n\nFULL ALPHA OUTPUT BODY line1\nline2\n"
        )
        import routers.jobs as jobs_mod
        monkeypatch.setattr(jobs_mod, "JOB_RESULTS_DIR", jr, raising=False)
        monkeypatch.setattr(jobs_mod, "JOB_RESULTS_JSONL", jsonl, raising=False)
        return jr

    @pytest.fixture
    def client(self, job_results):
        from fastapi.testclient import TestClient
        from routers.jobs import router
        from fastapi import FastAPI
        app = FastAPI()
        app.include_router(router)
        return TestClient(app)

    def test_job_with_runs_returns_history_and_full_output(self, client):
        r = client.get("/api/jobs/alpha/runs")
        assert r.status_code == 200
        d = r.json()
        assert d["job_id"] == "alpha"
        # recent[] is newest-first, real per-run status/tokens/duration from the JSONL
        assert len(d["recent"]) == 2
        assert d["recent"][0]["date"] == "2026-07-31"
        assert d["recent"][0]["status"] == "success"
        assert d["recent"][0]["tokens"] == 200
        assert d["recent"][0]["duration"] == 6.0
        # last_output = the FULL .md body, not the 300-char jsonl summary
        assert "FULL ALPHA OUTPUT BODY" in d["last_output"]

    def test_job_without_md_still_returns_recent(self, client):
        # beta has a jsonl record but no .md file → recent present, last_output null
        r = client.get("/api/jobs/beta/runs")
        assert r.status_code == 200
        d = r.json()
        assert len(d["recent"]) == 1
        assert d["recent"][0]["status"] == "failed"
        assert d["last_output"] is None

    def test_never_run_job_is_empty_not_500(self, client):
        r = client.get("/api/jobs/ghost/runs")
        assert r.status_code == 200
        d = r.json()
        assert d["recent"] == []
        assert d["last_output"] is None

    def test_traversal_job_id_does_not_escape(self, client, job_results):
        # A path-traversal job_id must NOT leak a file outside JOB_RESULTS_DIR and
        # must NOT 500. Two safe outcomes are acceptable: FastAPI never routes a
        # slash-containing path to /{job_id}/runs (404), OR the handler runs and
        # returns empty (exact JSONL match fails + containment guard). Either way:
        # no secret content, no server error.
        secret = job_results.parent / "secret.md"
        secret.write_text("TOP SECRET")
        r = client.get("/api/jobs/..%2F..%2Fsecret/runs")
        assert r.status_code in (200, 404)  # never 500
        assert "TOP SECRET" not in r.text
        if r.status_code == 200:
            d = r.json()
            assert d["recent"] == []
            assert d["last_output"] is None

    def test_traversal_single_segment_job_id_is_contained(self, client, job_results):
        # A single-segment id that DOES route to the handler but isn't a real job:
        # exercises the handler's own guard (exact JSONL match fails → empty), and
        # even a crafted id can't build a path outside JOB_RESULTS_DIR.
        secret = job_results.parent / "secret.md"
        secret.write_text("TOP SECRET")
        r = client.get("/api/jobs/..%2E/runs")  # single segment, no real match
        assert r.status_code in (200, 404)
        assert "TOP SECRET" not in r.text


def test_scheduler_validate_checks_cron_jobs(monkeypatch, capsys):
    """`jobs.scheduler --validate` reaches the cron check of a cron job (it once failed
    on every cron job with an import error before checking anything)."""
    from jobs import scheduler
    from jobs.models import Job, SchedulerState
    monkeypatch.setattr(scheduler, "load_config", lambda: {})
    monkeypatch.setattr(scheduler, "load_feeds", lambda config: [])
    monkeypatch.setattr(scheduler, "load_state", lambda: SchedulerState())
    monkeypatch.setattr(scheduler, "load_jobs", lambda: [Job(id="j", name="J", type="agent_task", schedule="0 * * * *",
                                                       enabled=True, config={"prompt": "hi"})])
    scheduler.validate_config()  # exits 1 on any error
    assert "All configuration valid" in capsys.readouterr().out


# ── job_manager: what a created or edited job keeps ──────────────────────────

@pytest.fixture
def user_jobs(tmp_path, monkeypatch):
    from jobs import job_manager
    path = tmp_path / "user-jobs.yaml"
    monkeypatch.setattr(job_manager, "USER_JOBS_FILE", path)
    return path


def _saved(path):
    import yaml
    from jobs.models import Job
    (job,) = yaml.safe_load(path.read_text())["jobs"]
    return Job(**job)


def test_a_created_job_keeps_every_safety_setting(user_jobs):
    import json
    from jobs import job_manager
    from jobs.executor import _job_settings
    job_manager.cmd_create(json.dumps({
        "name": "offline", "schedule": "0 1 * * *", "prompt": "p",
        "safety": {"allow_network": False, "timeout_seconds": 60, "retryable": True, "allowed_tools": ["Bash"]}}))
    safety = _saved(user_jobs).safety
    assert safety.allow_network is False and safety.retryable is True
    assert safety.timeout_seconds == 60 and safety.allowed_tools == ["Bash"]
    assert _job_settings(safety, sandboxed=True)["sandbox"]["network"]["allowedDomains"] == []


@pytest.mark.parametrize("off", [False, "false", 0])
def test_a_script_that_must_stay_offline_is_refused(user_jobs, capsys, off):
    """Only an agent_task runs in the sandbox: a script would go online all the same."""
    import json
    from jobs import job_manager
    spec = {"name": "s", "type": "script", "schedule": "0 1 * * *", "config": {"command": "true"}}
    with pytest.raises(SystemExit):
        job_manager.cmd_create(json.dumps({**spec, "safety": {"allow_network": off}}))
    assert "allow_network" in json.loads(capsys.readouterr().out)["error"] and not user_jobs.exists()
    job_manager.cmd_create(json.dumps({**spec, "safety": {"timeout_seconds": 600}}))
    made = json.loads(capsys.readouterr().out)["job"]
    assert made["safety"] == {"timeout_seconds": 600}
    with pytest.raises(SystemExit):
        job_manager.cmd_edit(made["id"], json.dumps({"safety": {"allow_network": off}}))
    assert "allow_network" in json.loads(capsys.readouterr().out)["error"]
    assert _saved(user_jobs).safety.allow_network is True
