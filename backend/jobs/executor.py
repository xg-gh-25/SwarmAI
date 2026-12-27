"""
Job Executor

Routes jobs to their handlers with error isolation.
Each job runs in a try/except — one failure never affects another.

Handlers:
  agent_task      — Headless Claude CLI subprocess with MCP tools
  script          — Deterministic subprocess (no AI, no tokens)
  maintenance     — Prune orphaned state, purge old todos, trim logs (no LLM)
  ddd_refresh     — Weekly read of bound repos' new commits, handed to CDF (S4)
  ddd_corrections — DDD entries those commits made untrue, corrected or retired
"""

from __future__ import annotations

import contextlib
import json
import logging
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from .models import (
    Job,
    JobResult,
    JobSafety,
    JobState,
    SchedulerState,
)

logger = logging.getLogger("swarm.jobs.executor")

from .paths import SWARMWS, JOB_RESULTS_DIR, JOB_RESULTS_JSONL, DB_PATH


# ── Job model resolution ─────────────────────────────────────────────
# The implementation lives in the SIDE-EFFECT-FREE leaf module
# `jobs.model_resolve` (see its docstring for the 400-Input-too-long history and
# why it is not a function in this file: importing THIS module runs a login-shell
# subprocess and rewrites os.environ["PATH"], which must not be dragged into a
# handler's import path). Re-exported under the original private name so the two
# call sites below read unchanged.
from .model_resolve import resolve_job_model as _resolve_job_model  # noqa: F401
from .cli_result import cli_api_error, cli_too_old_message, parse_cli_version

from core import process_group
from utils.file_lock import flock_exclusive, flock_unlock


# ── Module-level PATH fix ────────────────────────────────────────────
# GUI apps (Tauri) and launchd/systemd daemons don't inherit the login shell's PATH:
# credential_process tools, mise shims and npm globals are invisible. Resolve once at
# import time so ALL functions (pre-flight boto3 check, CLI subprocess, script jobs)
# see the person's PATH. The probe runs the person's OWN shell (never a hard-coded
# one: a bash user's PATH is not zsh's), is skipped on Windows (no login shell to ask),
# and a probe that fails in any way leaves PATH exactly as it was.

# Printed in front of the probed value, so banners an interactive login shell prints
# (motd, rc-file echoes) are never taken for it.
_LOGIN_SHELL_MARK = "__SWARMAI_LOGIN_SHELL__="


def _account_login_shell() -> str | None:
    """The account's login shell from the password database (Unix), or None."""
    try:
        import pwd  # Unix-only
        return pwd.getpwuid(os.getuid()).pw_shell or None
    except (ImportError, KeyError, AttributeError, OSError):
        return None


def _login_shells() -> list[str]:
    """The shells to ask, in order: ``$SHELL``, the account's login shell, /bin/bash,
    /bin/sh, each once and only when it is an executable file. Empty on Windows (no
    login shell to ask) or when none exists (the probe then runs nothing)."""
    if sys.platform == "win32":
        return []
    shells: list[str] = []
    for shell in (os.environ.get("SHELL"), _account_login_shell(), "/bin/bash", "/bin/sh"):
        if (shell and shell not in shells and os.path.isabs(shell)
                and os.path.isfile(shell) and os.access(shell, os.X_OK)):
            shells.append(shell)
    return shells


def _ask_login_shell(shell: str, expr: str) -> str | None:
    """*expr* as *shell*, run as an interactive login shell, expands it; None when it
    fails, exits non-zero or prints no marked value."""
    try:
        result = process_group.run(
            [shell, "-lic", f'echo "{_LOGIN_SHELL_MARK}"{expr}'],
            capture_output=True, text=True, timeout=10, stdin=subprocess.DEVNULL,
        )
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        logger.debug("login shell probe (%s) failed: %s", shell, exc)
        return None
    if result.returncode != 0:
        logger.debug("login shell probe (%s) exited %s", shell, result.returncode)
        return None
    for line in reversed((result.stdout or "").splitlines()):
        at = line.find(_LOGIN_SHELL_MARK)  # a startup file may print without a newline
        if at >= 0:
            return line[at + len(_LOGIN_SHELL_MARK):].strip() or None
    return None


def _login_shell_value(expr: str) -> str | None:
    """*expr* (shell syntax, double-quoted) as the person's interactive login shell
    expands it: the first shell of ``_login_shells`` that answers (a shell that cannot
    run ``-lic``, csh for one, hands over to the next). None when none answers.
    ``"$PATH"`` quoted prints colon-joined in bash, zsh, sh and fish."""
    for shell in _login_shells():
        value = _ask_login_shell(shell, expr)
        if value:
            return value
    return None


def _fix_path_from_login_shell() -> None:
    """Merge the login shell's PATH into os.environ: its entries first, then the
    inherited entries it lacks (a daemon-set entry such as the backend's venv is kept).
    Nothing changes when the probe fails or there is no shell to ask."""
    shell_path = _login_shell_value('"$PATH"')
    if not shell_path:
        return
    login = [p for p in shell_path.split(os.pathsep) if p]
    if not any(os.path.isabs(p) for p in login):
        return  # not a PATH
    merged = list(dict.fromkeys(
        login + [p for p in os.environ.get("PATH", "").split(os.pathsep) if p]))
    os.environ["PATH"] = os.pathsep.join(merged)

_fix_path_from_login_shell()

# ── MCP Auth Failure Detection ──────────────────────────────────────
# Generic patterns — catches any MCP auth failure (SSO expiry, token
# revocation, OAuth redirect, etc.) without being provider-specific.
_AUTH_FAIL_PATTERNS = [
    re.compile(r"(?:authentication|auth)\s+(?:error|failed|required)", re.I),
    re.compile(r"(?:token|oauth)\s+(?:expired|revoked|invalid)", re.I),
    re.compile(r"(?:failed to refresh|refresh\s+failed)", re.I),
    re.compile(r"re-?authenticate", re.I),
    re.compile(r"\b(?:401|403)\b.*(?:error|unauth)", re.I),
    re.compile(r"\b302\b.*(?:redirect|token|auth)", re.I),
]


def _detect_auth_failure(result_text: str) -> bool:
    """Return True if agent output indicates MCP auth failure.

    Requires 2+ distinct pattern hits to avoid false positives (e.g. an
    agent discussing auth topics without actually failing).
    """
    if not result_text:
        return False
    hits = sum(1 for p in _AUTH_FAIL_PATTERNS if p.search(result_text))
    return hits >= 2


def _monitor_result_status(
    handler_status: str,
    *,
    ok: set[str],
    benign: set[str],
) -> str:
    """Classify a MONITOR handler's domain verdict into a JobResult status.

    Monitor-type jobs (eval_scheduled, session_health_probe, ddd_refresh) run a
    check and return a *domain verdict*, not an execution outcome. A verdict of
    "the thing I monitor is unhealthy" (regression, degraded, drift) means the
    JOB SUCCEEDED at its purpose — the finding is
    alerted independently inside the handler (e.g. eval_scheduled Slack alert).
    Collapsing such a finding into JobResult "failed" wrongly increments
    consecutive_failures and pins the job in the 🔔 Needs-You queue forever
    (run_89d7b5b8 DoD2; the original bug: eval "regression" -> "failed").

    Mapping:
      - status in `ok`     -> "success"  (ran + verdict is a real result, incl. a finding)
      - status in `benign` -> "skipped"  (ran + no-op / gate-skip; real enum,
                                           resets consecutive_failures at _update_job_state,
                                           and preserves after:/last_run semantics —
                                           NOT "success", which would misreport a dependency)
      - anything else      -> "failed"   (genuine EXECUTION failure: error/crash/unknown —
                                           a real failure MUST stay visible)
    """
    if handler_status in ok:
        return "success"
    if handler_status in benign:
        return "skipped"
    return "failed"


#: the backend is shutting down: no run starts (``stop_jobs`` .. ``accept_jobs``)
_stopping = False
#: how many times that happened. A run that started before the last one and failed after it
#: was broken off by the shutdown; a run planned before it does not start later either.
_shutdowns = 0


def stop_jobs() -> None:
    """The backend shuts down: no job starts from now on, and a run that fails from now on was
    broken off. The shutdown ends the job's child processes, so the run comes back as failed
    though the job is not: it leaves no record, alert or notification and is due again after
    the restart. A run that completes all the same counts. Takes no lock: main.py calls it
    from a signal handler too."""
    global _stopping, _shutdowns
    _stopping = True        # first: execute_job reads them in the opposite order
    _shutdowns += 1


def accept_jobs() -> None:
    """The shutdown is over and the process lives on (tests run several backends in one):
    runs planned from now on may start."""
    global _stopping
    _stopping = False


def shutdown_count() -> int:
    return _shutdowns


def not_started(job_id: str) -> JobResult:
    """The result of a run the shutdown came before."""
    return JobResult(job_id=job_id, status="skipped", broken_off=True,
                     summary="Not started: the backend is shutting down")


def _broken_off(result: JobResult, shutdowns: int) -> bool:
    """Whether the shutdown broke off this run, which started at ``shutdowns``."""
    return shutdowns != _shutdowns and result.status not in ("success", "skipped")


def _left_alone(result: JobResult) -> JobResult:
    result.broken_off = True
    logger.warning(f"Job '{result.job_id}' was broken off by the shutdown ({result.status}): "
                   "not recorded, due again at the next start")
    return result


@contextlib.contextmanager
def file_lock(lock_file: Path):
    """An exclusive lock across threads and processes, for a file next to ``lock_file``. On a
    file system without locks the caller goes on without one: what it writes matters more."""
    with contextlib.ExitStack() as held:
        try:
            lock_file.parent.mkdir(parents=True, exist_ok=True)
            lock = held.enter_context(open(lock_file, "w"))
            flock_exclusive(lock)
            held.callback(flock_unlock, lock)
        except OSError as e:
            logger.warning(f"Going on without the lock {lock_file.name}: {e}")
        yield


def _history_lock():
    """The lock of the run history: jobs that run at the same time (a long one beside the
    short ones, a Run now, the CLI) append to it, and maintenance trims it."""
    return file_lock(JOB_RESULTS_JSONL.with_suffix(".lock"))


def execute_job(
    job: Job,
    state: SchedulerState,
    known_job_ids: set[str] | None = None,
) -> JobResult:
    """
    Dispatch a job to its handler. Fully isolated — catches all exceptions.

    Args:
        job: Job definition from jobs.yaml
        state: The state read when the run started; the job's record in it is updated,
            and the scheduler writes that record (scheduler._record_end)
        known_job_ids: All valid job IDs (for maintenance orphan cleanup)

    Returns:
        JobResult — always returns, never raises. ``broken_off``: the backend shut down
        before or under the run, and ``state`` was left alone (``stop_jobs``)
    """
    # the count, then the flag: a shutdown before the first line is seen by the second, one
    # after it by the count at the end
    shutdowns = _shutdowns
    if _stopping:
        return not_started(job.id)
    logger.info(f"Executing job '{job.id}' (type: {job.type})")
    start = datetime.now(timezone.utc)

    try:
        if job.type == "agent_task":
            # RAM admission gate (run_409392d4): defer the CLI spawn if system
            # memory can't safely host another subprocess, so job bursts don't
            # starve chat-tab spawns (retry next tick).
            mem_err = _check_spawn_ram_budget()
            if mem_err:
                result = JobResult(
                    job_id=job.id, timestamp=start,
                    status="skipped", summary=mem_err,
                    duration_seconds=0,
                )
            else:
                result = _handle_agent_task(job, state)
                # P0-1 (run_d383e9a0): bounded in-tick retry for a TRANSIENT
                # failure — ONLY when the job opted in (safety.retryable) AND the
                # failure is a retryable class (timeout / CLI-exit-nonzero). A
                # single fresh attempt, never a loop (PIT01: a loop reuses a
                # poisoned subprocess). Non-retryable jobs (the default) and
                # auth_failed / skipped / partial are untouched — auth_failed has
                # its own next-tick fast-retry, and retrying a side-effecting,
                # non-idempotent cycle risks double-acting.
                if job.safety.retryable and _is_retryable_failure(result):
                    # Re-check the RAM admission gate before the retry spawn — the
                    # retry is a SECOND CLI subprocess, so it must not escape the
                    # memory check the first attempt passed. If it now declines,
                    # skip the retry and keep the original failure.
                    retry_gate_err = _check_spawn_ram_budget()
                    if retry_gate_err:
                        logger.warning(
                            "Job '%s' failed transiently (%s) but retry gate "
                            "declined (%s) — keeping original failure.",
                            job.id, result.error or "failed", retry_gate_err,
                        )
                    else:
                        logger.warning(
                            "Job '%s' failed transiently (%s) — retrying once "
                            "(retryable=true).", job.id, result.error or "failed",
                        )
                        retry_result = _handle_agent_task(job, state)
                        if retry_result.status != "failed":
                            result = retry_result

        elif job.type == "script":
            result = _handle_script(job, state)

        elif job.type in ("ddd_refresh", "ddd_corrections"):
            if job.type == "ddd_refresh":
                from .handlers.ddd_refresh import run_ddd_refresh
                ddd_result = run_ddd_refresh()
            else:
                from .handlers.ddd_corrections import run_ddd_corrections
                ddd_result = run_ddd_corrections()
            duration = (datetime.now(timezone.utc) - start).total_seconds()
            # Monitor verdict: success = ran + found/refreshed; skipped/no_changes
            # = ran + benign no-op; error/parse_error/crash = real failure (DoD2).
            result = JobResult(
                job_id=job.id, timestamp=datetime.now(timezone.utc),
                status=_monitor_result_status(
                    ddd_result.get("status", ""),
                    ok={"success"}, benign={"skipped", "no_changes"},
                ),
                summary=ddd_result.get("summary", "DDD refresh completed"),
                output_path=ddd_result.get("output_path"),
                duration_seconds=duration,
            )
            if result.status == "failed" and not _broken_off(result, shutdowns):
                # the repositories that failed and why, in the job history as a crash is
                # (state.json and the alert keep only the start of it)
                try:
                    result.output_path = str(_write_job_result(
                        job, result.summary, start, tokens=0, duration=duration, status="failed"))
                except OSError:
                    logger.warning("Failed to persist the %s failure (non-blocking)",
                                   job.id, exc_info=True)

        elif job.type == "brain_mistake_audit":
            from .handlers.brain_mistake_audit import run_brain_mistake_audit
            audit = run_brain_mistake_audit(config=job.config)
            duration = (datetime.now(timezone.utc) - start).total_seconds()
            result = JobResult(
                job_id=job.id, timestamp=datetime.now(timezone.utc),
                status=_audit_status(audit),
                summary=audit.get("summary", "Brain mistake audit"),
                output_path=audit.get("output_path"),
                duration_seconds=duration,
                error=audit.get("error"),
                unreached=bool(audit.get("unreached")),
            )

        elif job.type == "brain_setup_resume":
            # a New Brain whose setup session ended: continued in an ordinary chat
            # session on this daemon, with every hook (zero-touch §1)
            from .handlers.brain_setup_resume import run as run_resume
            from .paths import PROJECTS_DIR
            out = run_resume(PROJECTS_DIR)
            result = JobResult(job_id=job.id, timestamp=start, status=out["status"],
                               summary=out["summary"][:500],
                               duration_seconds=(datetime.now(timezone.utc) - start).total_seconds())

        elif job.type == "library_freshness":
            from .handlers.library_freshness import run_library_freshness
            fresh_result = run_library_freshness()
            duration = (datetime.now(timezone.utc) - start).total_seconds()
            f_status = fresh_result.get("status", "unknown")
            summary = (
                fresh_result.get("error")
                if f_status == "error"
                else f"mounts: {fresh_result.get('scanned', 0)} scanned "
                     f"({fresh_result.get('fresh', 0)}🟢 {fresh_result.get('stale', 0)}🟡 "
                     f"{fresh_result.get('missing', 0)}🔴)"
            )
            result = JobResult(
                job_id=job.id, timestamp=datetime.now(timezone.utc),
                status=_monitor_result_status(f_status, ok={"success"}, benign=set()),
                summary=summary,
                duration_seconds=duration,
            )

        elif job.type == "worktree_sweep":
            from .handlers.worktree_sweep import run_worktree_sweep
            sw = run_worktree_sweep()
            duration = (datetime.now(timezone.utc) - start).total_seconds()
            result = JobResult(
                job_id=job.id, timestamp=datetime.now(timezone.utc),
                status=_monitor_result_status(sw.get("status", "unknown"), ok={"success"},
                                              benign=set()),
                summary=(sw.get("error") or f"released {sw.get('released', 0)}, quarantined "
                         f"{sw.get('quarantined', 0)}, branches {sw.get('branches', 0)}"),
                duration_seconds=duration,
            )

        elif job.type == "records_sweep":
            from .handlers.records_sweep import run_records_sweep
            rs = run_records_sweep()
            duration = (datetime.now(timezone.utc) - start).total_seconds()
            result = JobResult(
                job_id=job.id, timestamp=datetime.now(timezone.utc),
                status=_monitor_result_status(rs.get("status", "unknown"), ok={"success"}, benign=set()),
                summary=rs.get("error") or f"removed {rs.get('removed', 0)}, tmp {rs.get('tmp', 0)}",
                duration_seconds=duration,
            )

        elif job.type == "log_patrol":
            from .handlers.log_patrol import run_log_patrol
            lp = run_log_patrol(dry_run=bool((job.config or {}).get("dry_run", False)))
            duration = (datetime.now(timezone.utc) - start).total_seconds()
            result = JobResult(
                job_id=job.id, timestamp=datetime.now(timezone.utc),
                # findings are the patrol succeeding (they are notified inside)
                status=_monitor_result_status(lp.get("status", "unknown"), ok={"success"},
                                              benign=set()),
                summary=(lp.get("error") or ("baseline recorded" if lp.get("baseline_only") else
                         f"{len(lp.get('findings', []))} new/growing of {lp.get('kinds', 0)} kinds")),
                duration_seconds=duration,
            )

        elif job.type == "library_health":
            from .handlers.library_health import run_library_health
            health_result = run_library_health()
            duration = (datetime.now(timezone.utc) - start).total_seconds()
            h_status = health_result.get("status", "unknown")
            archived = health_result.get("archived", 0)
            summary = (
                health_result.get("error")
                if h_status == "error"
                else ((f"archived {archived} old log(s); " if archived else "")
                      + ("Knowledge/ healthy — nothing to clean"
                         if health_result.get("clean")
                         else f"{health_result.get('findings', 0)} cleanup finding(s)"))
            )
            result = JobResult(
                job_id=job.id, timestamp=datetime.now(timezone.utc),
                status=_monitor_result_status(h_status, ok={"success"}, benign=set()),
                summary=summary,
                duration_seconds=duration,
            )

        elif job.type == "session_health_probe":
            from .handlers.session_health_probe import run_session_health_probe
            probe_result = run_session_health_probe(
                expected_commit=job.config.get("expected_commit") if job.config else None,
            )
            duration = (datetime.now(timezone.utc) - start).total_seconds()
            p_status = probe_result.get("probe_status", "unknown")
            result = JobResult(
                job_id=job.id, timestamp=datetime.now(timezone.utc),
                # Monitor verdict: healthy/degraded both = the PROBE ran fine (a
                # 'degraded' verdict is the probe succeeding + Slack-alerting the
                # system problem, NOT the probe job failing). unknown/missing =
                # the probe itself failed = real failure. (DoD2; runs q15min so
                # any residue self-clears fast regardless.)
                status=_monitor_result_status(
                    p_status, ok={"healthy", "degraded"}, benign=set(),
                ),
                summary=probe_result.get("summary", "runtime health probe"),
                duration_seconds=duration,
            )

        elif job.type == "eval_scheduled":
            from .handlers.eval_scheduled import run_eval_scheduled, summary_line
            eval_result = run_eval_scheduled(
                dry_run=bool(job.config.get("dry_run", False)) if job.config else False,
            )
            duration = (datetime.now(timezone.utc) - start).total_seconds()
            e_status = eval_result.get("status", "unknown")
            # Monitor verdict (DoD2 — THE flagship bug): healthy/regression both
            # mean the eval RAN and produced a verdict — "regression" is a drift
            # FINDING (alerted to Slack inside the handler at eval_scheduled.py),
            # NOT a job failure. skipped = biweekly-gate no-op (benign). error =
            # the eval infra itself failed = real failure. Was: regression->failed
            # -> pinned eval-scheduled in 🔔 Needs-You permanently.
            result = JobResult(
                job_id=job.id, timestamp=datetime.now(timezone.utc),
                status=_monitor_result_status(
                    e_status, ok={"healthy", "regression"}, benign={"skipped"},
                ),
                summary=summary_line(eval_result),
                duration_seconds=duration,
            )

        elif job.type == "session_quality":
            from .handlers.session_quality import run_session_quality
            sq_result = run_session_quality(
                config=job.config or {},
                dry_run=bool(job.config.get("dry_run", False)) if job.config else False,
            )
            duration = (datetime.now(timezone.utc) - start).total_seconds()
            # Map the handler's internal "degraded" (a broken sampler faulted, but
            # the job didn't crash) → the valid JobResult Literal "partial". Passing
            # "degraded" straight through would ValidationError (models.py status
            # Literal has no "degraded") → swallowed → misreported as "failed" with
            # the sampler_error lost (adversarial catch). Surface the fault in summary.
            sq_err = sq_result.get("sampler_error") or sq_result.get("judge_error")
            result = JobResult(
                job_id=job.id, timestamp=datetime.now(timezone.utc),
                status="partial" if sq_err else "success",
                summary=(f"session-quality: {sq_result.get('sessions_checked', 0)} session(s) "
                         f"checked, {len(sq_result.get('low_details') or [])} low"
                         + (f" — SAMPLER FAULT: {sq_err}" if sq_err else "")),
                duration_seconds=duration,
            )

        elif job.type == "cdf_health":
            from core.ingestion.health import run as run_cdf_health
            ch = run_cdf_health()
            duration = (datetime.now(timezone.utc) - start).total_seconds()
            ch_status = ch.get("status")
            result = JobResult(
                job_id=job.id, timestamp=datetime.now(timezone.utc),
                status=_monitor_result_status(ch_status, ok={"success"}, benign={"busy", "skipped"}),
                summary=(f"cdf-health: {ch.get('scored', 0)} scored, {ch.get('judge_failed', 0)} "
                         f"left by a failed judge call, {ch.get('checks_failed', 0)} check(s) failing"
                         if ch_status == "success" else f"cdf-health: {ch_status}"),
                duration_seconds=duration,
            )

        elif job.type == "maintenance":
            result = _handle_maintenance(job, state, known_job_ids=known_job_ids)

        elif job.type == "notify":
            result = _handle_notify(job, state)

        else:
            result = JobResult(
                job_id=job.id, timestamp=start,
                status="skipped",
                summary=f"Unknown job type: {job.type}",
                duration_seconds=0,
            )

        if _broken_off(result, shutdowns):
            return _left_alone(result)
        _update_job_state(state, job.id, result)

        # Post-job notification (if configured via config.notify)
        if result.status in ("success", "failed"):
            try:
                send_post_job_notification(job, result)
            except Exception as notify_err:
                logger.warning(f"Post-job notification failed for '{job.id}': {notify_err}")

        return result

    except Exception as e:
        duration = (datetime.now(timezone.utc) - start).total_seconds()
        error_msg = f"Job '{job.id}' crashed: {type(e).__name__}: {e}"
        logger.error(error_msg, exc_info=True)

        result = JobResult(
            job_id=job.id,
            timestamp=datetime.now(timezone.utc),
            status="failed",
            summary=error_msg,
            duration_seconds=duration,
            error=str(e),
        )
        if _broken_off(result, shutdowns):
            return _left_alone(result)
        _update_job_state(state, job.id, result)

        # Persist failure to JSONL + markdown so it appears in briefing
        # and job history — not just state.json.
        try:
            _write_job_result(
                job, error_msg, start, tokens=0, duration=duration,
                status="failed",
            )
        except Exception:
            logger.warning("Failed to persist crash result to JSONL (non-blocking)")

        return result


# ── Agent Task Handler ───────────────────────────────────────────────


def _check_claude_auth(claude_path: str) -> str | None:
    """Verify Claude CLI is authenticated before running an agent task.

    Returns None if auth is good, error string if auth is broken.
    Fast check (~2s) that prevents wasting a 300s timeout on dead credentials.
    """
    try:
        env = os.environ.copy()
        # Strip proxy vars — same as _build_cli_env (Claude sandbox proxy poisons child processes)
        for key in list(env.keys()):
            if "proxy" in key.lower():
                del env[key]
        env["CLAUDE_CODE_USE_BEDROCK"] = "true"
        from core import aws_account
        # the region the job itself runs in (_build_cli_env): the main region
        env.setdefault("AWS_REGION", aws_account.region())
        # the same credentials the job itself gets (_build_cli_env)
        key = _bedrock_api_key()
        if key:
            env["AWS_BEARER_TOKEN_BEDROCK"] = key

        result = process_group.run(
            [claude_path, "auth", "status"],
            capture_output=True, text=True, timeout=15, env=env,
        )
        if result.returncode != 0:
            return f"claude auth status exit {result.returncode}: {result.stderr[:200]}"

        auth_data = json.loads(result.stdout)
        if not auth_data.get("loggedIn"):
            return "CLI not logged in — run 'claude auth login' or refresh SSO IdC tokens"

        logger.info("Auth pre-check passed: %s via %s",
                     auth_data.get("apiProvider", "?"),
                     auth_data.get("authMethod", "?"))
        return None

    except subprocess.TimeoutExpired:
        return "claude auth status timed out (15s) — CLI may be broken"
    except json.JSONDecodeError:
        # Non-JSON output but exit 0 — probably fine
        logger.debug("Auth check returned non-JSON, assuming OK")
        return None
    except Exception as e:
        return f"Auth pre-check error: {e}"


def _get_aws_credentials() -> dict[str, str]:
    """Try to get temporary AWS credentials via boto3 (credential_process → ada).

    With chat on a saved Bedrock API key this returns nothing (the run signs with the
    key). With a SwarmAI AWS account (core/aws_account) it returns nothing either: the CLI
    gets the pinned account through awsCredentialExport instead. The rest of this
    docstring is the path without one.

    Returns a dict of env vars (AWS_ACCESS_KEY_ID, etc.) if boto3 resolves.
    Returns empty dict if boto3 fails — caller falls through to CLI's own auth
    (SSO IdC tokens), which works even when ada/Isengard is unreachable.

    Two credential chains coexist on this machine:
      1. boto3 → credential_process → ada → Isengard (needs VPN/DNS)
      2. Claude CLI → AWS SSO IdC tokens (local files, auto-refreshed)

    We try to inject boto3 creds so the CLI uses the same chain as the backend's boto3 calls.
    If boto3 fails (VPN off, Isengard unreachable), the CLI still works via its
    own SSO IdC tokens. Best of both worlds — no single point of failure.
    """
    if _bedrock_api_key():
        return {}  # the run signs with the saved Bedrock API key (_build_cli_env)
    from core import aws_account
    if aws_account.cli_settings(bedrock=True):
        # The CLI gets the pinned SwarmAI account through awsCredentialExport
        # (_aws_settings_args); nothing is frozen into its environment.
        return {}
    try:
        import boto3

        session = boto3.Session()
        credentials = session.get_credentials()
        if credentials is None:
            logger.debug("boto3: no credentials found, CLI will use its own auth")
            return {}

        frozen = credentials.get_frozen_credentials()
        if not frozen.access_key:
            logger.debug("boto3: empty access_key, CLI will use its own auth")
            return {}

        creds = {
            "AWS_ACCESS_KEY_ID": frozen.access_key,
            "AWS_SECRET_ACCESS_KEY": frozen.secret_key,
        }
        if frozen.token:
            creds["AWS_SESSION_TOKEN"] = frozen.token

        logger.info("boto3 credentials resolved — injecting into CLI env")
        return creds

    except Exception as e:
        logger.debug("boto3 credential resolution failed (%s), CLI will use its own auth", e)
        return {}


def _bundled_claude_cli() -> str | None:
    """The CLI claude-agent-sdk ships, which chat runs (the SDK's own first choice); None
    on a platform whose SDK package carries none."""
    try:
        import claude_agent_sdk
    except ImportError:
        return None
    cli = Path(claude_agent_sdk.__file__).parent / "_bundled" / (
        "claude.exe" if platform.system() == "Windows" else "claude")
    return str(cli) if cli.is_file() else None


def _resolve_claude_cli() -> str | None:
    """The claude CLI a job or a session review runs: the bundled one, as chat, so it knows
    every model the registry offers (``model_registry.MIN_CLI_VERSION`` is tested against
    it). The person's own install is any version, or absent: with one older than the
    session's model, every review of those sessions was refused.

    Only without a bundled one: the person's, on PATH or, since GUI apps (Tauri) don't
    inherit the shell's, as their login shell finds it (none on Windows).
    """
    bundled = _bundled_claude_cli()
    if bundled:
        return bundled
    path = shutil.which("claude")
    if path:
        return path

    # Ask the person's own login shell (_login_shell_value)
    resolved = _login_shell_value('"$(command -v claude)"')
    if resolved and os.path.isfile(resolved):
        return resolved
    return None


def _cli_version(claude_path: str) -> tuple[int, int, int] | None:
    """``claude --version`` as a tuple (``"2.1.85 (Claude Code)"`` -> (2, 1, 85)).

    None when the probe fails or prints something unparseable — callers treat
    that as "unknown": it never stops a job, but a job then runs without Bash, since
    no sandbox can be assumed (``_sandbox_unavailable``).
    """
    try:
        result = process_group.run(
            [claude_path, "--version"],
            capture_output=True, text=True, timeout=5,
        )
    except (OSError, subprocess.SubprocessError, ValueError) as e:  # ValueError: undecodable output
        logger.debug("claude --version probe failed: %s", e)
        return None
    return parse_cli_version(result.stdout)


def _cli_supports_bare(claude_path: str, version: tuple[int, int, int] | None = None) -> bool:
    """Check if the resolved CLI supports --bare (>= 2.1.81).

    Pass an already-probed ``version`` to avoid a second ``--version`` spawn.
    Returns False when the version is unknown (safe default).
    """
    if version is None:
        version = _cli_version(claude_path)
    return version is not None and version >= (2, 1, 81)


def _load_mcp_config() -> dict:
    """Load MCP config in Claude CLI ``--mcp-config`` format.

    Delegates to the shared ``mcp_config_loader.load_mcp_config_for_cli()``
    which performs the canonical two-layer merge (catalog + dev overlay).

    Returns empty dict if no MCP files exist (graceful no-op).
    """
    from core.mcp_config_loader import load_mcp_config_for_cli

    return load_mcp_config_for_cli(SWARMWS)


def _handle_agent_task(job: Job, state: SchedulerState) -> JobResult:
    """Execute a job via headless Claude CLI subprocess (``_run_agent_task``); a note the
    run made about its own protection (Bash withheld, and why) leads the summary."""
    notes: list[str] = []
    result = _run_agent_task(job, state, notes)
    if notes:
        result.summary = " ".join([*notes, result.summary]).strip()
    return result


def _run_agent_task(job: Job, state: SchedulerState, notes: list[str]) -> JobResult:
    """Execute a job via headless Claude CLI subprocess.

    Uses `claude --print` (non-interactive, stdout output) in ``bypassPermissions``, so
    nobody is asked anything; what limits the job is what the CLI enforces:

    - ``--tools``: the built-in tools the job declares in ``allowed_tools`` are the only
      ones it has (``--allowedTools`` only pre-approves and limits nothing in this mode;
      measured: a job allowed only ``Read`` still ran Bash), never a file-writing tool
      (``FILE_WRITE_TOOLS``, also in ``--disallowedTools``): a job writes through its
      result, which the executor stores, or through sandboxed Bash. Only the MCP servers its
      ``mcp__<server>__…`` entries name are started; every tool of such a server is
      callable, since nothing in this mode limits within a server.
    - ``_job_settings``: the CLI sandbox for Bash (writes only to the workspace and the
      temp dir, credential variables unset, network per ``allow_network``), Edit denies
      for what inside the workspace runs later and for SwarmAI's config and secrets there,
      a second layer of denies for credential stores and protected paths, and the
      file-writing tools denied by name. Where the sandbox cannot run, Bash
      is withheld and ``notes`` says why. ``_cli_settings_problem`` checks the settings
      with the CLI first: it drops a whole settings value it cannot parse and runs anyway.

    The sandbox does not hide the login keychain (measured), so a job that reads text
    someone else wrote should not declare Bash.
    MCP config loaded from SwarmWS .claude/mcps/ (same two-layer merge as chat sessions).
    """
    start = datetime.now(timezone.utc)
    safety = job.safety

    # Pre-flight: CLI must exist
    claude_path = _resolve_claude_cli()
    if not claude_path:
        return JobResult(
            job_id=job.id, timestamp=start,
            status="failed",
            summary="Claude CLI not found. Install: npm i -g @anthropic-ai/claude-code",
            duration_seconds=0,
            error="cli_not_found",
        )

    # Pre-flight: verify CLI auth before committing to a long timeout.
    # `claude auth status` returns JSON with loggedIn: true/false.
    # If auth is dead, fail fast instead of wasting 300s on a doomed timeout.
    #
    # status="auth_failed" (NOT "failed"): a dead SSO/IdC token is TRANSIENT and
    # not the job's bug — the same class as the mid-run MCP auth failure at ~L857.
    # Routing it through auth_failed means _update_job_state does NOT count it in
    # consecutive_failures (so it raises no failure alert), and should_run_job
    # auto-retries it on the next scheduler tick once auth is restored.
    auth_err = _check_claude_auth(claude_path)
    if auth_err:
        return JobResult(
            job_id=job.id, timestamp=start,
            status="auth_failed",
            summary=(
                f"Auth pre-check failed: {auth_err}. "
                f"Will retry on next scheduler tick after auth is restored."
            ),
            duration_seconds=(datetime.now(timezone.utc) - start).total_seconds(),
            error="auth_preflight_failed",
        )

    # Credential resolution: try boto3 first (same chain as the backend's boto3 calls),
    # fall through to CLI's own SSO IdC auth if boto3 fails.
    # No hard-fail — at least one chain should work.
    aws_creds = _get_aws_credentials()

    prompt = job.config.get("prompt", "")
    if not prompt:
        return JobResult(
            job_id=job.id, timestamp=start,
            status="failed", summary="No prompt configured",
            duration_seconds=0,
        )

    # One version probe serves both the --bare decision and the model's CLI floor.
    cli_version = _cli_version(claude_path)

    # Build CLI command (use resolved absolute path, not bare "claude")
    use_bare = _cli_supports_bare(claude_path, cli_version)
    cmd = [
        claude_path,
        "--print",
        *(["--bare"] if use_bare else []),  # skip hooks/LSP (>= 2.1.81)
        "--output-format", "json",
        "--no-session-persistence",
        "--model", _resolve_job_model(),
        # Headless: nobody to ask. The limits are --tools and _job_settings (docstring).
        "--permission-mode", "bypassPermissions",
    ]
    declared = _builtin_tools(safety.allowed_tools)
    builtin = [t for t in declared if t not in FILE_WRITE_TOOLS]
    if safety.allowed_tools:
        cmd.extend(["--tools", ",".join(builtin)])  # "" = no built-in tool at all
    # No file-writing tool for a job nobody watches: headless mode has no per-path
    # allowlist for them (measured: a path-scoped allow drops the tool in dontAsk, a
    # root-wide deny drops it too), so only a deny list that is never complete could
    # bound them. A job writes through its result or through sandboxed Bash.
    withheld = list(FILE_WRITE_TOOLS)
    dropped = [t for t in declared if t in FILE_WRITE_TOOLS]
    if dropped:
        notes.append(f"{', '.join(dropped)} withheld: a job writes through its result "
                     "or through sandboxed Bash.")
    bash_possible = not safety.allowed_tools or "Bash" in builtin
    no_sandbox = _sandbox_unavailable(cli_version)
    if no_sandbox and bash_possible:
        withheld.append("Bash")
        notes.append(f"Bash withheld: {no_sandbox}.")
    cmd.extend(["--disallowedTools", ",".join(withheld)])

    # Refuse to start a CLI that is too old for the model it was just given
    # (it may 400 — or hang — instead of running the job).
    too_old = cli_too_old_message(cli_version, cmd[cmd.index("--model") + 1])
    if too_old:
        return JobResult(
            job_id=job.id, timestamp=start,
            status="failed", summary=too_old,
            duration_seconds=(datetime.now(timezone.utc) - start).total_seconds(),
            error=f"cli_too_old: {too_old}",
        )

    # MCP config: load from SwarmWS .claude/mcps/ (same merge as chat sessions)
    # Write to temp file for --mcp-config, use --strict-mcp-config to ignore
    # user-level Claude settings and only use our consolidated config.
    mcp_config = _load_mcp_config()
    mcp_config_file = None

    # Only the MCP servers the job names (mcp__<server>__<tool>) start: --allowedTools
    # limits nothing in this mode, so an unnamed server's tools would all be callable,
    # outside the sandbox. --strict-mcp-config always: no user-level MCP config.
    scoped = _scoped_mcp_config(mcp_config, safety.allowed_tools)
    if scoped:
        mcp_config_file = tempfile.NamedTemporaryFile(
            mode="w", suffix=".json", prefix="swarm-mcp-",
            delete=False,
        )
        json.dump(scoped, mcp_config_file)
        mcp_config_file.close()
        cmd.extend(["--mcp-config", mcp_config_file.name])
    elif _declared_mcp_servers(safety.allowed_tools):
        logger.warning("Job '%s' names MCP tools but none of their servers is configured", job.id)
    cmd.append("--strict-mcp-config")
    if safety.allowed_tools:
        cmd.extend(["--allowedTools", ",".join(safety.allowed_tools)])

    # --add-dir grants read access to SwarmWS files if needed
    cmd.extend(["--add-dir", str(SWARMWS)])

    # System prompt: minimal context for headless execution
    system = (
        f'You are SwarmAI running scheduled job: "{job.name}".\n'
        f"Execute concisely. Results matter, not explanations.\n"
        f"Time: {start.isoformat()}"
    )
    cmd.extend(["--system-prompt", system])
    job_settings = _job_settings(safety, sandboxed=no_sandbox is None)
    cmd.extend(["--settings", json.dumps(job_settings)])
    cmd.extend(["-p", prompt])

    env = _build_cli_env(aws_creds)
    logger.info(f"CLI command: {' '.join(cmd[:6])}... (timeout={safety.timeout_seconds}s)")

    try:
        # The CLI ignores a whole settings value it cannot parse and runs anyway (measured:
        # no sandbox, no deny rules); so a job runs only on settings the CLI accepted.
        problem = _cli_settings_problem(claude_path, job_settings, env)
        if problem:
            return JobResult(
                job_id=job.id, timestamp=start, status="failed",
                summary=f"The CLI rejected the job's protection settings: {problem[:200]}",
                duration_seconds=(datetime.now(timezone.utc) - start).total_seconds(),
                error=f"cli_settings_rejected: {problem[:300]}",
            )
        with _job_caller_key(env, job.id):
            proc = process_group.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=safety.timeout_seconds,
                env=env,
                cwd=str(SWARMWS),
            )

        duration = (datetime.now(timezone.utc) - start).total_seconds()

        # What the run spent goes to the usage ledger whatever its exit code: a failed
        # run spent tokens too (core/usage_accounting). A run killed by the timeout
        # prints no JSON, so its spend is not known here.
        _ledger_cli_run(proc.stdout, surface="job", run_key=f"job:{job.id}:{start.isoformat()}", job_id=job.id)

        # A job's CLI runs --bare (no hooks), so a credential a tool printed reaches the
        # model unmasked (core/tool_output_redaction cannot run there) and may come
        # back in what the run prints: masked before any of it is kept or shown.
        from core.tool_summarizer import redact_tool_text

        if proc.returncode != 0:
            error_text = redact_tool_text(proc.stderr or proc.stdout or "", keep_identifiers=False)
            return JobResult(
                job_id=job.id, timestamp=start,
                status="failed",
                summary=f"CLI exit code {proc.returncode}: {error_text[:200]}",
                duration_seconds=duration,
                error=error_text[:500],
            )

        # Parse structured output
        output = _parse_cli_output(proc.stdout)

        # Extract token usage — CLI nests it differently than raw API
        usage = output.get("usage", {})
        tokens_in = usage.get("input_tokens", 0)
        tokens_out = usage.get("output_tokens", 0)
        # modelUsage covers every model the process used: their sum, not the largest
        model_usage = output.get("modelUsage", {})
        if model_usage:
            tokens_in = sum(m.get("inputTokens", 0) for m in model_usage.values())
            tokens_out = sum(m.get("outputTokens", 0) for m in model_usage.values())

        # Extract result text — CLI puts agent output in "result" field
        result_text = output.get("result", "")
        if not result_text or result_text.startswith("API Error"):
            # No usable result — an error
            result_text = ""
        result_text = redact_tool_text(result_text, keep_identifiers=False)

        if (api_err := cli_api_error(output)) is not None:
            # The CLI exited 0 but the run was an API error (is_error / "API
            # Error: ..." result). Never a success: auth-like errors take the
            # transient auth path (not counted in consecutive_failures),
            # throttling/overload is a retryable failure, anything else fails.
            kind, detail = api_err
            detail = redact_tool_text(detail, keep_identifiers=False)
            if kind == "auth":
                status = "auth_failed"
                summary = f"API auth error: {detail[:200]}. Will retry on next scheduler tick."
            else:
                status = "failed"
                summary = f"CLI returned an API error: {detail[:200]}"
            # ``error`` carries the code AND the detail: it is what the 🔔 card
            # and the failure-streak alert show (they read error before summary).
            code = {"transient": "api_transient", "auth": "api_auth"}.get(kind, "api_error")
            return JobResult(
                job_id=job.id, timestamp=start,
                status=status, summary=summary,
                tokens_used=tokens_in + tokens_out,
                duration_seconds=duration,
                error=f"{code}: {detail[:300]}",
            )
        elif _detect_auth_failure(result_text):
            status = "auth_failed"
            summary = (
                f"MCP auth failure — agent ran but tools couldn't authenticate. "
                f"Will retry on next scheduler tick after auth is restored."
            )
        else:
            status = "success"
            summary = result_text[:200] if result_text else f"Completed in {duration:.0f}s"

        # Write results (even partial ones are useful)
        output_path = None
        if result_text:
            output_path = _write_job_result(
                job, result_text, start, tokens_in + tokens_out, duration,
                status=status,
            )

        return JobResult(
            job_id=job.id, timestamp=start,
            status=status,
            summary=summary,
            output_path=str(output_path) if output_path else None,
            tokens_used=tokens_in + tokens_out,
            duration_seconds=duration,
        )

    except subprocess.TimeoutExpired:
        duration = (datetime.now(timezone.utc) - start).total_seconds()

        return JobResult(
            job_id=job.id, timestamp=start,
            status="failed",
            summary=f"Timeout after {safety.timeout_seconds}s",
            duration_seconds=duration,
            error="timeout",
        )

    finally:
        # Clean up temp MCP config file
        if mcp_config_file is not None:
            try:
                os.unlink(mcp_config_file.name)
            except OSError:
                pass


# ── Script Handler ───────────────────────────────────────────────────


def _handle_script(job: Job, state: SchedulerState) -> JobResult:
    """Execute a script job via subprocess. No AI, no tokens."""
    start = datetime.now(timezone.utc)

    command = job.config.get("command")
    if not command:
        return JobResult(
            job_id=job.id, timestamp=start,
            status="failed", summary="No command configured",
            duration_seconds=0,
        )
    # Expand env vars in command and cwd. launchd daemons don't inherit HOME,
    # so os.path.expandvars('${HOME}') returns the literal string. We resolve
    # HOME via Path.home() (pwd.getpwuid — always works) and do a targeted
    # replacement instead of mutating os.environ process-wide.
    home = str(Path.home())
    if "HOME" not in os.environ:
        # Targeted expansion: only replace HOME, don't pollute process env.
        # Other env vars (if any) are expanded by shell=True in subprocess.
        command = command.replace("${HOME}", home).replace("$HOME", home)
    else:
        command = os.path.expandvars(command)

    timeout = job.safety.timeout_seconds or 120

    # A script job runs in config.cwd; without one, in the app data dir -- the same
    # directory every product script job uses (system_jobs._JOB_CWD). It used to fall
    # back to the SwarmAI source checkout, which only XG has (usable-by-anyone P7).
    if not (raw_cwd := job.config.get("cwd")):
        from config import get_app_data_dir
        raw_cwd = str(get_app_data_dir())
    if "HOME" not in os.environ:
        script_cwd = raw_cwd.replace("${HOME}", home).replace("$HOME", home)
    else:
        script_cwd = os.path.expandvars(raw_cwd)

    script_env = _build_script_env()
    # Let the script know its wall-clock budget so it can arm a pre-timeout
    # stack dump (code_intel_reindex uses faulthandler.dump_traceback_later).
    script_env["SWARM_JOB_TIMEOUT_S"] = str(timeout)
    try:
        with _job_caller_key(script_env, job.id, script=True):
            result = process_group.run(
                command,
                shell=True,
                capture_output=True,
                text=True,
                timeout=timeout,
                cwd=script_cwd,
                env=script_env,
            )

        duration = (datetime.now(timezone.utc) - start).total_seconds()
        output = result.stdout[-2000:] if result.stdout else ""
        stderr = result.stderr[-500:] if result.stderr else ""

        if result.returncode != 0:
            return JobResult(
                job_id=job.id, timestamp=start,
                status="failed",
                summary=f"Exit code {result.returncode}: {stderr or output[:200]}",
                duration_seconds=duration,
                error=f"exit={result.returncode}",
            )

        # Write result if output mode is "report"
        if job.config.get("output_mode", "report") == "report" and output.strip():
            _write_job_result(job, output, start, tokens=0, duration=duration)

        return JobResult(
            job_id=job.id, timestamp=start,
            status="success",
            summary=f"Script completed ({duration:.1f}s): {output[:200]}",
            duration_seconds=duration,
        )

    except subprocess.TimeoutExpired as e:
        duration = (datetime.now(timezone.utc) - start).total_seconds()
        # Keep what the killed script printed: without it a hang leaves no trace
        # of WHERE it was stuck (phase logs / faulthandler dump go to stderr).
        stderr_tail = _output_tail(e.stderr, 3000)
        stdout_tail = _output_tail(e.stdout, 1000)
        summary = f"Script timed out after {timeout}s"
        if stderr_tail:
            summary += f"\n--- stderr (tail) ---\n{stderr_tail}"
        if stdout_tail:
            summary += f"\n--- stdout (tail) ---\n{stdout_tail}"
        # error feeds JobState.last_error (truncated to 500) — keep a short tail.
        # Safe vs _is_retryable_failure's exact `== "timeout"` match: that retry
        # path only wraps _handle_agent_task, never script jobs.
        short = _output_tail(e.stderr, 400) or _output_tail(e.stdout, 400)
        return JobResult(
            job_id=job.id, timestamp=start,
            status="failed",
            summary=summary,
            duration_seconds=duration,
            error=f"timeout: {short}" if short else "timeout",
        )


def _output_tail(data: bytes | str | None, limit: int) -> str:
    """Last ``limit`` chars of captured subprocess output, or "".

    ``TimeoutExpired.stdout/stderr`` is None (nothing captured), or bytes even
    when ``text=True`` was passed (CPython docs), or str — handle all three.
    """
    if not data:
        return ""
    if isinstance(data, bytes):
        data = data.decode("utf-8", errors="replace")
    return data[-limit:].strip()


# ── Maintenance Handler ──────────────────────────────────────────────


def _handle_maintenance(
    job: Job, state: SchedulerState, known_job_ids: set[str] | None = None,
) -> JobResult:
    """Maintenance job: prune old state, purge old terminal todos, trim the results index."""
    start = datetime.now(timezone.utc)
    actions = []

    # Prune orphaned job state (jobs removed from yaml but state lingers). ``state`` is this
    # run's own copy: the scheduler drops the same records on disk when the run ends
    # (scheduler._record_end).
    if known_job_ids:
        orphaned = [jid for jid in state.jobs if jid not in known_job_ids]
        for jid in orphaned:
            del state.jobs[jid]
        if orphaned:
            actions.append(f"Pruned orphaned state: {', '.join(orphaned)}")

    # An open ToDo is never closed for its age (design 2026-10-31-continue-lookback-todo
    # r3); only a completion condition it carries closes one Swarm made (core/
    # todo_conditions, in the lifecycle sweep). One untouched for long is shown in Needs
    # You instead (core.attention_authority._collect_stale_todos).
    from schemas.todo import TODO_LIFECYCLE

    # Purge terminal todos (handled/cancelled/deleted) older than 14 days
    purge_result = _purge_terminal_todos(
        retention_days=TODO_LIFECYCLE["purge_retention_days"],
        archive_before_purge=TODO_LIFECYCLE["archive_before_purge"],
    )
    if purge_result["purged_count"] > 0:
        actions.append(f"Purged {purge_result['purged_count']} old terminal todos")

    # Trim JSONL file (cap at 500 entries)
    if JOB_RESULTS_JSONL.exists():
        with _history_lock():
            lines = JOB_RESULTS_JSONL.read_text().strip().split("\n")
            if len(lines) > 500:
                kept = JOB_RESULTS_JSONL.with_suffix(".tmp")
                kept.write_text("\n".join(lines[-500:]) + "\n")
                os.replace(kept, JOB_RESULTS_JSONL)
                actions.append(f"Trimmed job results JSONL: {len(lines)} → 500")

    # NOTE: ddd_refresh is a standalone system job with its own schedule, extracted
    # from maintenance for independent monitoring, scheduling and failure isolation.
    # See system_jobs.py for its definition.

    summary = "; ".join(actions) if actions else "No maintenance needed"
    duration = (datetime.now(timezone.utc) - start).total_seconds()

    return JobResult(
        job_id=job.id,
        timestamp=datetime.now(timezone.utc),
        status="success",
        summary=summary,
        duration_seconds=duration,
    )


# ── Notify Handler ──────────────────────────────────────────────────


def _handle_notify(job: Job, state: SchedulerState) -> JobResult:
    """Send a notification via Slack DM.

    Config:
      channel: "slack" (only supported channel for now)
      message: text to send (static message)
      job_ref: optional job_id whose last result to include
    """
    start = datetime.now(timezone.utc)
    channel = job.config.get("channel", "slack")
    message = job.config.get("message", "")

    if channel != "slack":
        return JobResult(
            job_id=job.id, timestamp=start, status="failed",
            summary=f"Unsupported notify channel: {channel}",
            duration_seconds=0,
        )

    # Pre-flight: verify notify config exists and Slack is enabled.
    # Slack not enabled: the job is skipped, not failed.
    try:
        from skills.s_notify.notify import load_notify_config
        config = load_notify_config()
        slack_cfg = config.get("channels", {}).get("slack", {})
        if not slack_cfg.get("enabled", False):
            return JobResult(
                job_id=job.id, timestamp=start, status="skipped",
                summary="Slack not enabled in notify-channels.yaml",
                duration_seconds=0,
            )
    except Exception:
        pass  # Non-blocking — CLI fallback doesn't need config

    # If job_ref is set, include that job's last result
    job_ref = job.config.get("job_ref")
    if job_ref and not message:
        js = state.jobs.get(job_ref)
        if js:
            message = f"Job '{job_ref}' last ran at {js.last_run} — status: {js.last_status}"
        else:
            message = f"Job '{job_ref}' has no run history yet."

    if not message:
        return JobResult(
            job_id=job.id, timestamp=start, status="skipped",
            summary="No message to send", duration_seconds=0,
        )

    result = _send_slack_dm(message)
    duration = (datetime.now(timezone.utc) - start).total_seconds()

    if result:
        return JobResult(
            job_id=job.id, timestamp=start, status="success",
            summary=f"Slack DM sent: {message[:100]}", duration_seconds=duration,
        )
    else:
        return JobResult(
            job_id=job.id, timestamp=start, status="failed",
            summary="Failed to send Slack DM", duration_seconds=duration,
            error="slack_send_failed",
        )


def _get_slack_dm_channel() -> str | None:
    """Read the owner's Slack DM channel from config.json in workspace.

    Previously read from Services/slack-bot/config.json (removed).
    Now reads from the general SwarmWS config.json, falling back to None.
    """
    config_path = SWARMWS / "config.json"
    try:
        if config_path.exists():
            data = json.loads(config_path.read_text(encoding="utf-8"))
            return data.get("owner_dm_channel") or None
    except (json.JSONDecodeError, OSError):
        pass
    return None


def _send_slack_dm_webhook(message: str) -> bool:
    """Send a Slack DM via incoming webhook — cheap, no subprocess.

    Reads the Slack webhook URL from notify-channels.yaml.
    Returns True on success, False if webhook not configured or fails.
    """
    try:
        from skills.s_notify.notify import load_notify_config

        config = load_notify_config()
        slack_cfg = config.get("channels", {}).get("slack", {})
        webhook_url = slack_cfg.get("webhook_url", "")

        if not webhook_url or not slack_cfg.get("enabled", False):
            return False

        import httpx
        payload = {
            "blocks": [
                {
                    "type": "section",
                    "text": {"type": "mrkdwn", "text": message.replace("**", "*")},
                },
            ],
            "unfurl_links": False,
            "unfurl_media": False,
        }
        with httpx.Client(timeout=10, trust_env=False) as client:
            resp = client.post(webhook_url, json=payload)
            if resp.status_code == 200:
                logger.info("Slack DM sent via webhook")
                return True
            logger.warning(f"Slack webhook failed: {resp.status_code}")
            return False
    except Exception as e:
        logger.debug(f"Slack webhook path unavailable: {e}")
        return False


def _send_slack_dm_bot_api(message: str) -> bool:
    """Send a Slack DM via Slack Web API using the channel adapter's bot token.

    Reads bot_token from the channels DB table.  Direct HTTP POST to
    chat.postMessage — ~200ms, $0, no subprocess, works regardless of
    Slack Desktop state.
    """
    try:
        import sqlite3
        import httpx

        dm_channel = _get_slack_dm_channel()
        if not dm_channel:
            return False

        # Read bot_token from channels table (same source as channel adapter)
        db_path = DB_PATH
        if not db_path.exists():
            return False
        conn = sqlite3.connect(str(db_path), timeout=5)
        conn.row_factory = sqlite3.Row
        try:
            row = conn.execute(
                "SELECT config FROM channels WHERE channel_type = 'slack' LIMIT 1"
            ).fetchone()
        finally:
            conn.close()

        if not row:
            return False
        config = json.loads(row["config"] or "{}")
        bot_token = config.get("bot_token", "")
        if not bot_token or not bot_token.startswith("xoxb-"):
            return False

        # Convert markdown bold to Slack mrkdwn
        mrkdwn_msg = message.replace("**", "*")

        with httpx.Client(timeout=10, trust_env=False) as client:
            resp = client.post(
                "https://slack.com/api/chat.postMessage",
                headers={"Authorization": f"Bearer {bot_token}"},
                json={
                    "channel": dm_channel,
                    "text": mrkdwn_msg,
                    "unfurl_links": False,
                    "unfurl_media": False,
                },
            )
            data = resp.json()
            if data.get("ok"):
                logger.info("Slack DM sent via bot API (~200ms, $0)")
                return True
            logger.warning(f"Slack bot API failed: {data.get('error', 'unknown')}")
            return False

    except Exception as e:
        logger.debug(f"Slack bot API unavailable: {e}")
        return False


#: the only tools the Slack DM fallback run may call
_SLACK_DM_TOOLS = ["mcp__slack-mcp__post_message", "mcp__slack-mcp__open_dm_channel"]


def _send_slack_dm(message: str) -> bool:
    """Send a Slack DM to the user.

    Strategy (fastest to slowest):
      1. Webhook — HTTP POST (~50ms, $0). Needs webhook_url in config.
      2. MCP stdio — JSON-RPC to slack-mcp binary (~2s, $0). Needs Slack Desktop.
      3. Claude CLI — full agent subprocess (~10-30s, ~$0.01). Last resort.
    """
    # Tier 1: direct webhook (no subprocess, no model inference)
    if _send_slack_dm_webhook(message):
        return True

    # Tier 2: Slack Web API with bot token from channels DB (~200ms, $0)
    if _send_slack_dm_bot_api(message):
        return True

    # Tier 3: Claude CLI with slack-mcp (heavy, last resort)
    claude_path = _resolve_claude_cli()
    if not claude_path:
        logger.warning("Slack DM: all paths exhausted (no webhook, no MCP, no CLI)")
        return False

    mcp_config = _load_mcp_config()
    if not mcp_config or "slack-mcp" not in mcp_config.get("mcpServers", {}):
        logger.warning("Slack DM: slack-mcp not in MCP config, cannot send")
        return False

    mcp_config_file = None
    try:
        mcp_config_file = tempfile.NamedTemporaryFile(
            mode="w", suffix=".json", prefix="swarm-notify-",
            delete=False,
        )
        # only slack-mcp: --allowedTools limits nothing in bypassPermissions, and the
        # message carries job output someone else may have written
        json.dump(_scoped_mcp_config(mcp_config, _SLACK_DM_TOOLS), mcp_config_file)
        mcp_config_file.close()

        # Read owner DM channel from Slack bot config
        dm_channel = _get_slack_dm_channel()
        if not dm_channel:
            logger.warning("Slack DM: no owner_dm_channel in config")
            return False
        prompt = (
            f'Send this message as a Slack DM to channel {dm_channel}: '
            f'"{message}"'
        )
        cli_version = _cli_version(claude_path)
        use_bare = _cli_supports_bare(claude_path, cli_version)
        cmd = [
            claude_path, "--print",
            *(["--bare"] if use_bare else []),
            # json: the reply plus what the run spent (written to the usage ledger)
            "--output-format", "json",
            "--no-session-persistence",
            "--model", _resolve_job_model(),
            "--permission-mode", "bypassPermissions",
            "--mcp-config", mcp_config_file.name,
            "--strict-mcp-config",
            # no built-in tool (a message carries job output); the two MCP tools only
            "--tools", "",
            "--allowedTools", ",".join(_SLACK_DM_TOOLS),
            *_aws_settings_args(),
            "-p", prompt,
        ]

        too_old = cli_too_old_message(cli_version, cmd[cmd.index("--model") + 1])
        if too_old:
            logger.warning("Slack DM: %s", too_old)
            return False

        env = _build_cli_env()
        proc = process_group.run(
            cmd, capture_output=True, text=True, timeout=30,
            env=env, cwd=str(SWARMWS),
        )

        _ledger_cli_run(proc.stdout, surface="job", feature="job.slack_dm")
        output = _parse_cli_output(proc.stdout or "")
        reply = str((output.get("result") if isinstance(output, dict) else None) or proc.stdout or "")
        if proc.returncode == 0 and reply.lstrip().startswith("API Error"):
            # Exit 0 but the CLI never reached the model — nothing was sent. (Any
            # other is_error, e.g. the budget, may come after post_message ran.)
            logger.warning("Slack DM failed: CLI returned %s", reply.strip()[:200])
            return False
        if proc.returncode == 0:
            logger.info("Slack DM sent via CLI")
            return True
        else:
            logger.warning(f"Slack DM failed: exit {proc.returncode}: {proc.stderr[:200]}")
            return False

    except subprocess.TimeoutExpired:
        logger.warning("Slack DM timed out after 30s")
        return False
    except Exception as e:
        logger.warning(f"Slack DM error: {e}")
        return False
    finally:
        if mcp_config_file:
            try:
                os.unlink(mcp_config_file.name)
            except OSError:
                pass


def send_post_job_notification(job: Job, result: JobResult) -> None:
    """Send a notification after job completion if configured.

    Jobs can opt into post-completion notifications:
      config:
        notify: slack     # Send result summary as Slack DM
    """
    notify_channel = job.config.get("notify")
    if not notify_channel:
        return

    status_icon = "✅" if result.status == "success" else "❌"
    message = (
        f"{status_icon} Job '{job.name}' completed: {result.status}\n"
        f"{result.summary[:200]}"
    )

    if notify_channel == "slack":
        _send_slack_dm(message)
    else:
        logger.warning(f"Unknown notify channel: {notify_channel}")


# ── Helpers ──────────────────────────────────────────────────────────


def _check_spawn_ram_budget() -> str | None:
    """Return a defer-reason if system RAM can't safely host another CLI, else None.

    A scheduled agent_task spawns a `claude --print` CLI (~1-1.5GB). Before
    run_409392d4 these spawned OUTSIDE the chat spawn_budget gate, so a job burst
    starved chat-tab spawns. This reuses the EXISTING central
    resource_monitor.spawn_budget() (NOT a new per-call cost cap — STEERING #2)
    and merely DEFERS the job to the next scheduler tick (skip, not truncate) when
    memory is tight. alive_count is read from the live session_router when present
    (same process, thread-safe module singleton) so the concurrent-spawn penalty
    is accurate; falls back to 0 (still reads real memory) if the router isn't up.
    Never raises — a gate that crashes the scheduler is worse than one that passes.
    """
    try:
        from core.resource_monitor import resource_monitor
        from core import session_registry
        router = getattr(session_registry, "session_router", None)
        alive = router.alive_count if router is not None else 0
        budget = resource_monitor.spawn_budget(alive_count=alive)
        if not budget.can_spawn:
            return f"deferred: memory pressure ({budget.reason}) — retry next tick"
        return None
    except Exception as exc:  # never block the scheduler on a gate error
        logger.debug("spawn RAM budget check skipped (non-fatal): %s", exc)
        return None


def _bedrock_api_key() -> str | None:
    """The saved Bedrock API key when chat runs on one (``get_chat_via() ==
    "bedrock_key"``), else None: the same reader jobs/bedrock.py's clients use."""
    from .bedrock import chat_api_key
    return chat_api_key()


@contextlib.contextmanager
def _job_caller_key(env: dict, job_id: str, *, script: bool = False):
    """``SWARM_CALLER_KEY`` = a fresh ``job:<id>`` key in *env* for one run of the job
    (``core/caller_identity.py``: SwarmAI's CLIs the job runs send it to the daemon), revoked
    when the run's process has ended. Environment only, never the command line. *script*:
    a script job's run (``_handle_script``), the only job key that may hand work to the
    Swarm Out session (``caller_identity.is_script_job``); an agent task's run is not one."""
    from core import caller_identity
    key = caller_identity.issue_job(job_id, script=script)
    env[caller_identity.ENV] = key
    try:
        yield key
    finally:
        caller_identity.revoke(key)


def _build_cli_env(aws_creds: dict[str, str] | None = None) -> dict:
    """Build clean environment for Claude CLI subprocess.

    PATH is already fixed at module level (_fix_path_from_login_shell).
    This adds Bedrock config, the credentials, and strips problematic vars.

    Credential strategy: chat on a Bedrock API key → the saved key as
    ``AWS_BEARER_TOKEN_BEDROCK``, read from the config every time (os.environ holds it
    only after a chat spawn or the model-access warmer ran, so a job right after a daemon
    restart would have none), and *aws_creds* is not injected. Otherwise: if boto3
    resolved credentials, inject them so the CLI uses the same chain as the backend's
    boto3 calls; if boto3 failed, aws_creds is empty and the CLI falls through to its own
    chain. The key goes into this dict only, never into os.environ.
    """
    env = os.environ.copy()

    # Bedrock config
    env["CLAUDE_CODE_USE_BEDROCK"] = "true"
    from core import aws_account
    # the main region, whether or not an account is connected: the job's model id takes
    # its profile geography from the same reader (config.get_bedrock_model_id)
    _region = aws_account.region()
    env.setdefault("AWS_REGION", _region)
    env.setdefault("AWS_DEFAULT_REGION", _region)

    # Chat on a Bedrock API key: the job signs with that key, never with the machine's
    # sigv4 credentials. Otherwise, without a SwarmAI account: inject pre-resolved AWS
    # credentials from boto3, overriding the chain the CLI would resolve on its own. With
    # one, aws_creds is empty and the CLI uses awsCredentialExport (_aws_settings_args).
    bedrock_key = _bedrock_api_key()
    if bedrock_key:
        env["AWS_BEARER_TOKEN_BEDROCK"] = bedrock_key
    elif aws_creds:
        env.update(aws_creds)
        # Remove credential_process config — we already resolved credentials.
        # Prevents the CLI from trying its own (potentially different) resolution.
        env.pop("AWS_PROFILE", None)

    # MCP servers (aws-outlook-mcp, etc.) require Node >= 22 but mise
    # defaults to Node 20. Find the newest Node >= 22 and prepend to PATH: in the
    # person's mise, or (a Hive) the one hive/bin/task-tools installs into the replay
    # user's shared location.
    from core.feature_map.replay_user import shared_dir
    shared = shared_dir()
    node22_dirs = []
    for mise_node_dir in (Path.home() / ".local/share/mise/installs/node",
                          *([shared / "mise" / "installs" / "node"] if shared else [])):
        if mise_node_dir.is_dir():
            node22_dirs += [d for d in mise_node_dir.iterdir()
                            if d.is_dir() and d.name.split(".")[0].isdigit()
                            and int(d.name.split(".")[0]) >= 22]
    node22_dirs.sort(key=lambda d: d.name, reverse=True)
    if node22_dirs:
        node_bin = node22_dirs[0] / "bin"
        if node_bin.is_dir():
            env["PATH"] = f"{node_bin}:{env.get('PATH', '')}"

    # Strip ALL proxy vars — Claude CLI manages its own proxy internally.
    # External proxy vars (especially Claude's own localhost proxy re-inherited
    # from a parent Claude process) cause MCP tools to route through the wrong
    # proxy and get blocked.
    for key in list(env.keys()):
        if "proxy" in key.lower():
            del env[key]

    # Disable CLI auto-memory (SwarmAI owns the memory pipeline)
    env["CLAUDE_CODE_DISABLE_AUTO_MEMORY"] = "1"
    # the run's Bash goes through the exec-time git / rm shims (core/exec_shims), as a
    # chat session's does
    from core import exec_shims
    return exec_shims.agent_env(env)


def _aws_settings() -> dict:
    """The settings of a headless CLI run: awsCredentialExport on the pinned SwarmAI
    account (core/aws_account), or nothing when there is none, and nothing when chat
    runs on a saved Bedrock API key: the run then signs with that key
    (``_build_cli_env``), as chat does (``cli_settings`` leaves the export out for it)."""
    if _bedrock_api_key():
        return {}
    from core import aws_account
    return aws_account.cli_settings(bedrock=True)  # a job always runs on Bedrock


#: the CLI version the job sandbox was measured on; an older CLI ignores the settings
#: keys it does not know, so its Bash would run with no sandbox at all
_SANDBOX_MIN_CLI = (2, 1, 301)


def _sandbox_unavailable(cli_version: "tuple[int, int, int] | None") -> "str | None":
    """Why a job's Bash cannot run in the CLI sandbox here, or None when it can."""
    system = platform.system()
    if system == "Windows":
        return "the Claude CLI sandbox does not run on Windows"
    if system == "Linux" and not (shutil.which("bwrap") and shutil.which("socat")):
        return "the Claude CLI sandbox needs bubblewrap (bwrap) and socat on Linux"
    if system not in ("Darwin", "Linux"):
        return f"the Claude CLI sandbox does not run on {system}"
    known = isinstance(cli_version, tuple) and all(isinstance(n, int) for n in cli_version)
    if not known or cli_version < _SANDBOX_MIN_CLI:
        floor = ".".join(map(str, _SANDBOX_MIN_CLI))
        return f"the Claude CLI is older than {floor}, or its version is unknown"
    return None


_ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")


def _cli_settings_problem(claude_path: str, settings: dict, env: dict) -> "str | None":
    """What the CLI says is wrong with *settings*, or None when it accepted them.

    ``claude --settings <file> doctor`` (no model call, under a second) lists every
    settings source it could not load under "Invalid settings", each line naming the
    file. *settings* go in a temp file of their own, so a problem in the person's own
    settings files never blocks a job, and only a line naming that file counts. Fail
    closed: a check that cannot run, exits non-zero or does not print doctor's own
    heading is a problem too, since the job must not run on settings nobody checked."""
    path = None
    try:
        with tempfile.NamedTemporaryFile(
                mode="w", suffix=".json", prefix="swarm-job-settings-", delete=False) as f:
            json.dump(settings, f)
            path = f.name
        proc = process_group.run(
            [claude_path, "--settings", path, "doctor"],
            capture_output=True, text=True, timeout=60, env=env,
            stdin=subprocess.DEVNULL, cwd=str(SWARMWS),
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return f"the settings check could not run: {exc}"
    finally:
        if path:
            with contextlib.suppress(OSError):
                os.unlink(path)
    text = _ANSI.sub("", f"{proc.stdout or ''}\n{proc.stderr or ''}")
    if proc.returncode != 0:
        return f"the settings check exited {proc.returncode}: {text.strip()[:200]}"
    if "Claude Code doctor" not in text:
        return "the settings check printed nothing it could be read from"
    name = os.path.basename(path)
    lines = text.splitlines()
    for i, line in enumerate(lines):
        if line.strip().lower().rstrip(":") == "invalid settings":
            for item in lines[i + 1:]:
                if not item.strip():
                    break
                if name in item:
                    return item.strip().lstrip("-").strip()
    return None


def _declared_mcp_servers(allowed: "list[str]") -> "set[str]":
    """The MCP servers a job's ``mcp__<server>__<tool>`` entries name."""
    return {t.split("__")[1] for t in allowed if t.startswith("mcp__") and t.count("__") >= 2}


def _scoped_mcp_config(mcp_config: "dict | None", allowed: "list[str]") -> dict:
    """*mcp_config* cut down to the servers the job names; {} when it names none."""
    servers = (mcp_config or {}).get("mcpServers", {})
    keep = {name: cfg for name, cfg in servers.items() if name in _declared_mcp_servers(allowed)}
    return {**mcp_config, "mcpServers": keep} if keep else {}


def _builtin_tools(allowed: "list[str]") -> "list[str]":
    """The built-in tool names in a job's ``allowed_tools`` (``Bash(git *)`` -> ``Bash``),
    each once; ``mcp__`` tools are not built-in."""
    names: list[str] = []
    for tool in allowed:
        name = tool.split("(", 1)[0].strip()
        if name and not name.startswith("mcp__") and name not in names:
            names.append(name)
    return names


#: tools no agent job gets (``_run_agent_task``)
FILE_WRITE_TOOLS = ("Write", "Edit", "MultiEdit", "NotebookEdit")


def _job_settings(safety: "JobSafety", *, sandboxed: bool) -> dict:
    """``--settings`` of an agent job: its credentials (``_aws_settings``), deny rules no
    mode lifts (the file-writing tools by name; credential stores unreadable; the
    workspace paths that run later, SwarmAI's config and secrets there, credential stores
    and protected paths unwritable, ``core.protected_paths``) and, when *sandboxed*,
    the CLI sandbox for Bash: writes only to the workspace and the temp dir (the deny
    rules carve their exceptions out of those), no credential variable, and
    no network unless ``allow_network`` (then any host, through the sandbox's proxy)."""
    from config import get_swarmws  # the same workspace the deny rules name
    from core import protected_paths as pp

    settings = dict(_aws_settings() or {})
    # The sandbox's write allowlist (workspace, temp dir) is what bounds Bash. Inside it,
    # the workspace paths that run later and SwarmAI's config and secrets need an Edit
    # deny; the fixed lists of credential stores and protected paths (startup hooks,
    # control files) stay denied as a second layer should a CLI ever widen that
    # allowlist. The file-writing tools are denied by name too: deny rules bind
    # sub-agents, which --disallowedTools may not reach.
    creds = pp.credential_rules()
    settings["permissions"] = {"deny": [*FILE_WRITE_TOOLS, *pp.deny_rules(
        read=creds,
        edit=[*pp.runs_later_rules(), *pp.workspace_settings_rules(),
              *creds, *pp.protected_write_rules()])]}
    if sandboxed:
        sandbox: dict = {
            "enabled": True,
            "allowUnsandboxedCommands": False,
            "autoAllowBashIfSandboxed": True,
            # not the app data dir: it holds the skill folders an owner session loads
            # and the run worktrees, which would hand a later run new code
            "filesystem": {"allowWrite": [str(get_swarmws()), tempfile.gettempdir()]},
            "credentials": {"envVars": [
                {"name": name, "mode": "deny"} for name in pp.CREDENTIAL_ENV_VARS]},
        }
        # The sandbox sends a command's traffic through its own proxy, which refuses a
        # host not listed (measured: CONNECT 403 with no list). Known limit, measured on
        # macOS with CLI 2.1.302: for listed hosts the proxy terminates TLS, git trusts it
        # but curl fails certificate verification.
        sandbox["network"] = (
            {"allowedDomains": ["*"]} if safety.allow_network
            else {"allowedDomains": [], "strictAllowlist": True})
        settings["sandbox"] = sandbox
    return settings


def _aws_settings_args() -> "list[str]":
    """``--settings`` for a headless CLI run (``_aws_settings``), or nothing."""
    settings = _aws_settings()
    return ["--settings", json.dumps(settings)] if settings else []


def _build_script_env() -> dict:
    """Minimal env for script jobs. Inherits PATH, strips sensitive vars.

    Ensures HOME is always set — launchd daemons don't inherit it,
    which breaks os.path.expandvars('${HOME}') in job configs.
    """
    env = os.environ.copy()
    # Guarantee HOME — launchd daemon doesn't set it
    if "HOME" not in env:
        env["HOME"] = str(Path.home())
    # Strip AWS creds — scripts that need them should use credential_process
    for key in ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN"):
        env.pop(key, None)
    return env


def _ledger_cli_run(stdout: str | None, *, surface: str, run_key: str | None = None, **refs) -> None:
    """Write one ``claude --print --output-format json`` run's usage to the ledger
    (core/usage_accounting.rows_from_cli_json); nothing when the output is not JSON."""
    try:
        output = json.loads(stdout or "")
    except (json.JSONDecodeError, TypeError):
        return
    if not isinstance(output, dict):
        return
    try:
        from core import usage_accounting
        usage_accounting.record_sync(usage_accounting.rows_from_cli_json(output, surface=surface, run_key=run_key, **refs))
    except Exception:  # noqa: BLE001 — accounting never breaks the run
        logger.debug("usage ledger not written for a CLI run", exc_info=True)


def _parse_cli_output(stdout: str) -> dict:
    """Parse Claude CLI --output-format json response."""
    try:
        return json.loads(stdout)
    except json.JSONDecodeError:
        return {"result": stdout}


# ── Todo Lifecycle: Expiration, Escalation, Purge ────────────────────


def _purge_terminal_todos(
    retention_days: int = 14,
    archive_before_purge: bool = True,
    db_path: Path | None = None,
    archive_dir: Path | None = None,
) -> dict:
    """Hard-delete terminal-state todos older than retention_days.

    Terminal states: handled, cancelled, deleted.
    Active states (pending, overdue, in_discussion) are NEVER purged.

    Optionally archives purged todos to a JSONL file before deletion.

    Args:
        retention_days: Days to keep terminal todos before purging.
        archive_before_purge: If True, append to todo-archive.jsonl before delete.
        db_path: Override DB path for testing.
        archive_dir: Override archive directory for testing.

    Returns:
        Dict with purged_count and archive_path (if archived).
    """
    import sqlite3
    from datetime import timedelta

    _db = db_path or DB_PATH
    if not _db.exists():
        return {"purged_count": 0}

    cutoff = (datetime.now(timezone.utc) - timedelta(days=retention_days)).strftime(
        "%Y-%m-%dT%H:%M:%S+00:00"
    )

    terminal_states = ("handled", "cancelled", "deleted")
    placeholders = ",".join("?" for _ in terminal_states)

    try:
        with sqlite3.connect(str(_db), timeout=5.0) as conn:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.row_factory = sqlite3.Row

            # Fetch rows to archive before deleting.
            # Review-window protection (run_d28de5fd, Gate-1 E): NEVER hard-delete a
            # todo still awaiting human review (review_state='completed'), even if it
            # crossed retention_days: only the person resolves a review, so a
            # terminal-status row whose review was never resolved stays. Uses COALESCE
            # so rows predating the migration (NULL review_state) are unaffected.
            rows = conn.execute(
                f"""SELECT * FROM todos
                    WHERE status IN ({placeholders}) AND updated_at < ?
                      AND COALESCE(review_state, '') != 'completed'""",
                (*terminal_states, cutoff),
            ).fetchall()

            if not rows:
                return {"purged_count": 0}

            # Archive to JSONL if enabled
            archive_path = None
            if archive_before_purge:
                _archive_dir = archive_dir or (SWARMWS / "Knowledge" / "Archives")
                _archive_dir.mkdir(parents=True, exist_ok=True)
                archive_path = _archive_dir / "todo-archive.jsonl"
                with open(archive_path, "a", encoding="utf-8") as f:
                    for row in rows:
                        entry = dict(row)
                        entry["_purged_at"] = datetime.now(timezone.utc).isoformat()
                        f.write(json.dumps(entry) + "\n")

            # Hard delete
            row_ids = [dict(row)["id"] for row in rows]
            id_placeholders = ",".join("?" for _ in row_ids)
            conn.execute(
                f"DELETE FROM todos WHERE id IN ({id_placeholders})",
                row_ids,
            )

            # Cascade the on-disk attachment dirs (run_162b8817). The
            # todo_attachments ROWS cascade via FK ON DELETE; the FILES do not, so
            # sweep <workspace>/Attachments/todos/<id>/ here — the ONLY place a todo
            # is hard-deleted (soft-delete keeps files for the ≤retention_days
            # recovery window, by design). Per-dir try/except: one bad dir must
            # never abort the purge. Guard: only rmtree a dir that resolves to
            # exactly Attachments/todos/<id> (never escapes the tree).
            import shutil as _shutil
            _att_base = (SWARMWS / "Attachments" / "todos").resolve()
            for _tid in row_ids:
                try:
                    _d = (_att_base / str(_tid)).resolve()
                    if _d.parent == _att_base and _d.is_dir():
                        _shutil.rmtree(_d, ignore_errors=True)
                except OSError as _exc:
                    logger.warning("todo purge: attachment dir cleanup failed for %s: %s", _tid, _exc)

            count = len(rows)
            logger.info(
                "Purged %d terminal todos (>%dd)%s",
                count, retention_days,
                f", archived to {archive_path}" if archive_path else "",
            )
            return {"purged_count": count, "archive_path": str(archive_path) if archive_path else None}

    except Exception as exc:
        logger.warning("Todo purge failed: %s", exc)
        return {"purged_count": 0}


def _write_job_result(
    job: Job, result_text: str, run_at: datetime,
    tokens: int, duration: float, status: str = "success",
) -> Path:
    """Write job result as markdown + append to the .job-results.jsonl index.

    Args:
        status: Actual job status — "success", "failed", "auth_failed",
                "partial", etc. Persisted to both markdown and JSONL.
    """
    JOB_RESULTS_DIR.mkdir(parents=True, exist_ok=True)

    # Markdown report
    date_str = run_at.strftime("%Y-%m-%d")
    slug = job.id.replace(" ", "-").lower()
    md_path = JOB_RESULTS_DIR / f"{date_str}-{slug}.md"

    md_content = f"""---
job_id: {job.id}
job_name: {job.name}
run_at: {run_at.isoformat()}
status: {status}
tokens_used: {tokens}
duration: {duration:.1f}s
---

## {job.name}

{result_text}
"""
    md_path.write_text(md_content)

    # JSONL for L4 machine reading (briefing endpoint)
    jsonl_entry = {
        "job_id": job.id,
        "job_name": job.name,
        "run_at": run_at.isoformat(),
        "status": status,
        "summary": result_text[:300],
        "tokens_used": tokens,
        "duration_seconds": duration,
    }
    with _history_lock(), open(JOB_RESULTS_JSONL, "a") as f:
        f.write(json.dumps(jsonl_entry) + "\n")

    return md_path


_FAILURE_ALERT_THRESHOLD = 3  # alert after N consecutive failures


def _is_retryable_failure(result: JobResult) -> bool:
    """Is this a TRANSIENT agent_task failure worth one bounded retry?

    True ONLY for a plain `failed` whose error is exactly "timeout" — the
    subprocess was killed at the wall clock (the observed transient class,
    run_d383e9a0: two community jobs hit ONE timeout each on 2026-08-14) — or
    "api_transient": the CLI reported a throttling / overload / 5xx API error
    (classified by ``cli_result.cli_api_error``), which a fresh attempt can clear.

    Deliberately NARROW — NOT retried:
    - `auth_failed` — has its own next-tick fast-retry.
    - `skipped` — a gate (the RAM admission gate) declined it; a retry hits the same gate.
    - `partial` — budget exceeded; a retry would burn budget again.
    - a CLI exit-nonzero `failed` — its `error` is raw stderr (a DETERMINISTIC
      bug in the agent's own commands, usually); retrying re-runs the same broken
      cycle. Only a wall-clock timeout, or an API error the CLI reported as
      throttling / overload / 5xx (``api_transient``), is a safe transient-retry signal.
    """
    err = (result.error or "").lower()
    return result.status == "failed" and (err == "timeout" or err.startswith("api_transient"))


def _update_job_state(state: SchedulerState, job_id: str, result: JobResult) -> None:
    """Update persistent job state after execution.

    Tracks consecutive failures and writes a high-visibility alert to
    .job-results.jsonl when the streak hits _FAILURE_ALERT_THRESHOLD.
    This surfaces in the Jobs & Runs history so the user notices.
    """
    if job_id not in state.jobs:
        state.jobs[job_id] = JobState()

    js = state.jobs[job_id]
    js.last_run = result.timestamp
    if result.status != "skipped":
        js.last_executed = result.timestamp
    js.last_status = result.status
    js.total_runs += 1
    js.total_tokens += result.tokens_used or 0

    if result.status == "failed":
        js.consecutive_failures += 1
        js.consecutive_auth_failures = 0  # a real failure clears the auth streak
        # Persist WHY it failed so the 🔔 Needs-You queue is diagnosable
        # (was always empty → "failed" with no reason). Prefer error, fall
        # back to summary; truncate to keep state.json small.
        js.last_error = (result.error or result.summary or "")[:500] or None
        # Alerting (run_d383e9a0 P0-3): a single true failure is already worth
        # surfacing — the community-job silence went unnoticed for days precisely
        # because a lone failure wrote NO alert (only the >=3 streak did). So:
        #  - first failure (streak just became 1) → single-failure alert (no
        #    "consecutive"/"cooldown" wording — it is not a streak, not in cooldown).
        #  - streak reaches the threshold → the existing streak alert (24h cooldown).
        # Fires once at each of the two boundaries, never on every failure between.
        # (P0-1's opt-in retry absorbs a genuinely transient blip BEFORE it reaches
        # here, so a `failed` that lands here is one a retry could not save.)
        if js.consecutive_failures == 1:
            _write_failure_streak_alert(job_id, 1, result, single=True)
        elif js.consecutive_failures == _FAILURE_ALERT_THRESHOLD:
            _write_failure_streak_alert(job_id, js.consecutive_failures, result)
    elif result.status == "auth_failed":
        # Transient by default — don't touch consecutive_failures (would hide real
        # failures / raise the failure alert on a blip). But track auth failures separately:
        # a PERSISTENT auth failure must not retry invisibly forever. Persist the
        # reason and, once the streak crosses the threshold, write a streak alert so
        # it surfaces in the briefing + the BLOCKING Need-You queue (see
        # attention_authority._collect_jobs) — instead of disappearing entirely.
        js.last_error = (result.error or result.summary or "")[:500] or None
        if result.unreached:
            # nothing answered (the sign-in's own item says so, or the network is down): no
            # word against the job, so its hourly retries go on until the model is reached
            return
        js.consecutive_auth_failures += 1
        if js.consecutive_auth_failures == _FAILURE_ALERT_THRESHOLD:
            _write_failure_streak_alert(
                job_id, js.consecutive_auth_failures, result, is_auth=True
            )
    else:
        # A real success clears both streaks + the stale error.
        js.consecutive_failures = 0
        js.consecutive_auth_failures = 0
        js.last_error = None


def _write_failure_streak_alert(
    job_id: str, streak: int, last_result: JobResult,
    is_auth: bool = False, single: bool = False,
) -> None:
    """Write a high-visibility alert entry to .job-results.jsonl.

    This entry appears in the Jobs & Runs history (routers/jobs.py) alongside
    normal job results, making failures impossible to miss. Fires at two boundaries: the FIRST
    failure (`single=True`, run_d383e9a0 P0-3) and again when a streak hits
    _FAILURE_ALERT_THRESHOLD — not on every failure between.

    `single`: this is a lone failure, NOT a streak and NOT in 24h cooldown yet.
    The history renders job_name/status verbatim, so the text must NOT
    claim "consecutive" or "cooldown" for a single failure — that would be a
    user-facing lie (the job will just retry on its next scheduled tick).

    `is_auth`: the streak is AUTH pre-check failures, not job failures. The two
    have opposite remediation + retry semantics, so the alert text must NOT be
    shared verbatim — an auth streak is not a code bug and is NOT in 24h cooldown
    (auth-failed jobs retry hourly, not after cooldown).
    """
    last = (last_result.error or last_result.summary or "unknown")[:150]
    if is_auth:
        alert_entry = {
            "job_id": job_id,
            "job_name": f"⚠️ ALERT: {job_id} auth failing {streak}x in a row",
            "run_at": datetime.now(timezone.utc).isoformat(),
            "status": "auth_failed",
            "tokens_used": 0,
            "duration_seconds": 0,
            "summary": (
                f"Job '{job_id}' failed its auth pre-check {streak} consecutive times — "
                f"auth is not self-healing (revoked/expired SSO IdC, wrong region). "
                f"Restore CLI auth (claude auth login / refresh SSO IdC); it retries "
                f"automatically (hourly, no cooldown). Last: {last}."
            ),
        }
    elif single:
        alert_entry = {
            "job_id": job_id,
            "job_name": f"⚠️ ALERT: {job_id} failed",
            "run_at": datetime.now(timezone.utc).isoformat(),
            "status": "failed",
            "tokens_used": 0,
            "duration_seconds": 0,
            "summary": (
                f"Job '{job_id}' failed. Last error: {last}. "
                f"It will retry on its next scheduled run; if it keeps failing "
                f"you'll get an escalated streak alert."
            ),
        }
    else:
        alert_entry = {
            "job_id": job_id,
            "job_name": f"⚠️ ALERT: {job_id} failed {streak}x in a row",
            "run_at": datetime.now(timezone.utc).isoformat(),
            "status": "failed",
            "tokens_used": 0,
            "duration_seconds": 0,
            "summary": (
                f"Job '{job_id}' has failed {streak} consecutive times. "
                f"Last error: {last}. "
                f"It keeps running at its schedule; this alert stays until a run succeeds."
            ),
        }

    try:
        JOB_RESULTS_JSONL.parent.mkdir(parents=True, exist_ok=True)
        with _history_lock(), open(JOB_RESULTS_JSONL, "a", encoding="utf-8") as f:
            f.write(json.dumps(alert_entry, ensure_ascii=False) + "\n")
        logger.warning(
            f"Job '{job_id}' consecutive failure streak: {streak}. "
            f"Alert written to job results."
        )
    except Exception as e:
        logger.error(f"Failed to write failure streak alert: {e}")


def _audit_status(audit: dict) -> str:
    """The job status of a brain mistake audit result: ``auth_failed`` passes through (the
    scheduler retries it on its next tick, and it is not counted in consecutive_failures)."""
    status = audit.get("status")
    return status if status in ("success", "skipped", "auth_failed") else "failed"
