"""One case per Needs You collector branch, with the real collector and faked inputs, for
tests/test_attention_language.py (which builds each case in English and in Chinese).

Each case is ``fn(monkeypatch, tmp_path) -> list[AttentionItem]``; the inputs carry no
language of their own (names, ids, counts and error text stay what they are in both).
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

from core import attention_authority as aa

NOW = datetime.now(timezone.utc)
RECENT = (NOW - timedelta(hours=1)).isoformat()


# ── escalation / governance / runs / jobs ────────────────────────────────────

def _escalations(monkeypatch, level_name):
    import core.escalation as esc_mod
    import routers.ddd_brain as db
    monkeypatch.setattr(db, "_list_project_dirs", lambda: [Path("/x/Alpha")])
    esc = SimpleNamespace(id="esc_1", level=int(getattr(esc_mod.Level, level_name)),
                          title="Which DB to use?", situation="Two stores disagree.",
                          recommendation="Keep SQLite", created_at=None,
                          options=[SimpleNamespace(label="SQLite", is_recommendation=True)])
    monkeypatch.setattr(esc_mod, "get_open_escalations", lambda ws, p: [esc])
    return aa._collect_escalations(Path("/ws"))


def escalation_block(mp, tmp):
    return _escalations(mp, "BLOCK")


def escalation_consult(mp, tmp):
    return _escalations(mp, "CONSULT")


def _governance(monkeypatch, proposals):
    import core.eval_service as es
    monkeypatch.setattr(es, "governance_deferred", lambda: {})
    monkeypatch.setattr(es, "get_eval_service", lambda: SimpleNamespace(
        get_pending_governance=lambda: {"proposals": proposals}))
    return aa._collect_governance()


def governance_counted(mp, tmp):
    return _governance(mp, [{"id": "GC7", "proposed_rule": "Always X", "checked": "AGENT R2",
                             "occurrence_count": 4, "evidence": ["e1"]}])


def governance_untitled(mp, tmp):
    return _governance(mp, [{"id": "GC8", "occurrence_count": "many"}])


def _run(monkeypatch, pause_kind, reason=None):
    import routers.pipelines as rp
    from core import pipeline_human, pipeline_metrics
    monkeypatch.setattr(rp, "_to_response", lambda raw: SimpleNamespace(
        id=raw["id"], status=SimpleNamespace(value="paused"), pause_kind=pause_kind,
        requirement=raw["requirement"]))
    monkeypatch.setattr(pipeline_metrics, "needs_you", lambda *a, **k: True)
    monkeypatch.setattr(pipeline_human, "continue_prompt", lambda r, p: "go on")
    monkeypatch.setattr(aa, "_run_decision", lambda r: {})
    raw = {"id": "run_1", "_project": "Alpha", "session_id": "sess1", "requirement": "Add a flag"}
    if reason:
        raw["reason"] = reason
    return aa._collect_paused_runs([raw])


def run_decision(mp, tmp):
    return _run(mp, "decision")


def run_stopped(mp, tmp):
    return _run(mp, "stopped", "budget")


def run_user_stopped(mp, tmp):
    return _run(mp, "stopped", "user_stop")


def run_worktree(mp, tmp):
    return _run(mp, "worktree", "git said no")


def run_idle(mp, tmp):
    return _run(mp, "idle")


def run_abandoned(mp, tmp):
    return _run(mp, "abandoned")


def _jobs(monkeypatch, fails, auth):
    import jobs.scheduler as sch
    js = SimpleNamespace(consecutive_failures=fails, consecutive_auth_failures=auth,
                         last_error="boom", last_run=None)
    monkeypatch.setattr(sch, "load_state", lambda: SimpleNamespace(jobs={"j1": js}))
    monkeypatch.setattr(sch, "load_jobs", lambda: [SimpleNamespace(id="j1", name="Nightly scan")])
    return aa._collect_jobs()


def job_failing(mp, tmp):
    return _jobs(mp, 5, 0)


def job_auth(mp, tmp):
    return _jobs(mp, 0, 4)


# ── data recovery ────────────────────────────────────────────────────────────

def _db_recovery(monkeypatch, tmp_path, name, content, reason):
    from core import data_safety
    path = tmp_path / name
    path.write_text(content, encoding="utf-8")
    entry = {"isolated_path": str(path)}
    if reason:
        entry["reason"] = reason
    monkeypatch.setattr(aa, "get_app_data_dir", lambda: tmp_path)
    monkeypatch.setattr(data_safety, "read_recovery_marker", lambda d: {"pending": [entry]})
    monkeypatch.setattr(data_safety, "isolated_store_kind", lambda p: "db")
    monkeypatch.setattr(data_safety, "recovery_choice",
                        lambda d, p: {"decision": None, "recover_error": None})
    items = aa._collect_db_recovery()
    for it in items:   # the file's own time and size differ per run
        it.dispatch["context"].pop("modified_at", None)
    return items


def db_in_place(mp, tmp):
    return _db_recovery(mp, tmp, "config.json", "{broken", "config.json did not parse")


def db_settings_file(mp, tmp):
    return _db_recovery(mp, tmp, "secrets.json.corrupt-1", "{", "")


def db_database(mp, tmp):
    return _db_recovery(mp, tmp, "data.db.corrupt-1", "x", "")


# ── job digests / repositories / context files / skills / staging ────────────

def job_digest(mp, tmp):
    from core import ddd_job_registry
    jr = tmp / "Knowledge" / "JobResults"
    jr.mkdir(parents=True)
    (jr / "r.md").write_text(f"---\njob_id: j9\njob_name: Trend scan\nstatus: success\n"
                             f"run_at: {RECENT}\n---\nbody\n", encoding="utf-8")
    mp.setattr(ddd_job_registry, "read_manifest", lambda ws: [{"job_id": "j9", "owner_ddd": "Alpha"}])
    items = aa._collect_job_digests(tmp)
    for it in items:
        it.since = None
    return items


def _roots(n):
    at = NOW - timedelta(minutes=5)
    return [(at - timedelta(minutes=i), f"/src/repo{i}", "agent") for i in range(n)]


def local_root_one(mp, tmp):
    return [aa._local_roots_item("Alpha", _roots(1))]


def local_root_many(mp, tmp):
    return [aa._local_roots_item("Alpha", _roots(3))]


def local_root_more(mp, tmp):
    mp.setattr(aa, "_LOCAL_ROOTS_NAMED", 2)
    return [aa._local_roots_item("Alpha", _roots(3))]


def template_drift(mp, tmp):
    from core import context_template_drift as ctd
    mp.setattr(ctd, "pending_drifts", lambda d: [
        {"file": "SELF.md", "kind": k, "template_sha256": f"{k}0123456789abcdef"}
        for k in ("untouched", "edited", "unrecorded")])
    mp.setattr(ctd, "template_change_diff", lambda d, n: "-a\n+b\n")
    return aa._collect_template_drift(Path("/ws"))


def brain_skill(mp, tmp):
    from core import ddd_native_skills as dns
    mp.setattr(dns, "pending", lambda: [
        {"brain": "Alpha", "skill": "s_ddd-x", "differing": ["a.md"], "path": "/p1"},
        {"brain": "Beta", "skill": "s_ddd-y", "differing": ["a.md", "b.md"], "path": "/p2"}])
    return aa._collect_brain_skill_copies()


def context_staging(mp, tmp):
    from core import context_staging as cs
    mp.setattr(cs, "pending", lambda: [
        {"id": "st1", "file": "TOOLS.md"}, {"id": "st2", "file": "USER.md"},
        {"id": "st3", "file": "USER.md"}])
    mp.setattr(cs, "place", lambda rec: rec["file"])
    return aa._collect_context_staging(Path("/ws"))


# ── Swarm Out ────────────────────────────────────────────────────────────────

def _swarm_out(monkeypatch, snap, *, alive=True, esc=None, cannot=None, exhausted=()):
    from core import (approval_class, swarm_out, swarm_out_silence, swarm_out_wait_card,
                      swarm_out_wake, swarm_run)
    monkeypatch.setattr(swarm_out, "snapshot", lambda: snap)
    monkeypatch.setattr(swarm_run, "owner_of", lambda r: (r or {}).get("owner"))
    monkeypatch.setattr(aa, "session_confirmed", lambda s: alive)
    monkeypatch.setattr(aa, "_session_title", lambda s: (True, "Planning chat"))
    monkeypatch.setattr(swarm_out_wait_card, "escalation", lambda d, r: esc)
    monkeypatch.setattr(swarm_out_wait_card, "host_answerable", lambda a: cannot)
    monkeypatch.setattr(approval_class, "HOST_CLASSES", frozenset({"question"}))
    monkeypatch.setattr(swarm_out_wake, "exhausted", lambda s: list(exhausted))
    monkeypatch.setattr(swarm_out_silence, "is_silent", lambda r: r.get("silent", False))
    monkeypatch.setattr(swarm_out_silence, "minutes", lambda r: 12)
    monkeypatch.setattr(swarm_out_silence, "is_quiet", lambda r: r.get("quiet", False))
    monkeypatch.setattr(swarm_out_silence, "quiet_minutes", lambda r: 30)
    return aa._collect_swarm_out()


def _owned_run(**kw):
    row = {"dispatch_id": "d1", "session_id": "hs1", "owner": "owner-session-1",
           "title": "Fix the parser", "stage": "running"}
    row.update(kw)
    return row


def _ask(cls="question", kind="question"):
    return {"session_id": "hs1", "request_id": "q1", "kind": kind, "approval_class": cls,
            "asked_at": RECENT}


def swarm_out_wait_escalated(mp, tmp):
    return _swarm_out(mp, {"runs": [_owned_run()], "asks": [_ask()]}, esc={"why": "Needs a human"})


def swarm_out_wait_class(mp, tmp):
    return _swarm_out(mp, {"runs": [_owned_run()], "asks": [_ask("push", "approval")]})


def swarm_out_wait_unknown_class(mp, tmp):
    return _swarm_out(mp, {"runs": [_owned_run()], "asks": [_ask("unknown")]})


def swarm_out_wait_cannot(mp, tmp):
    return _swarm_out(mp, {"runs": [_owned_run()], "asks": [_ask()]}, cannot="it names a local file")


def swarm_out_wait_gone(mp, tmp):
    return _swarm_out(mp, {"runs": [_owned_run()], "asks": [_ask()]}, alive=False)


def swarm_out_summaries(mp, tmp):
    runs = [{"dispatch_id": f"d{i}", "session_id": f"s{i}", "stage": stage,
             "state_reason": reason, "cleanup_soon": soon, "sent_at": RECENT, "title": "t"}
            for i, (stage, reason, soon) in enumerate([
                ("needs_answer", "answer_refused", False), ("awaiting", "", True),
                ("stopped", "", False)])]
    asks = [{"session_id": "x1", "request_id": "r1", "asked_at": RECENT}]
    return _swarm_out(mp, {"runs": runs, "asks": asks}, alive=False)


def swarm_out_summaries_plural(mp, tmp):
    runs = [{"dispatch_id": f"d{i}", "session_id": f"s{i}", "stage": "awaiting",
             "cleanup_soon": True, "sent_at": RECENT, "title": "t"} for i in range(2)]
    runs += [{"dispatch_id": f"r{i}", "session_id": f"rs{i}", "stage": "needs_answer",
              "state_reason": "answer_refused"} for i in range(2)]
    asks = [{"session_id": f"x{i}", "request_id": f"r{i}"} for i in range(2)]
    return _swarm_out(mp, {"runs": runs, "asks": asks}, alive=False)


def swarm_out_stuck(mp, tmp):
    rows = [_owned_run(dispatch_id=f"d{i}", stage="running", **extra)
            for i, extra in enumerate([{}, {"silent": True}, {"quiet": True}])]
    return _swarm_out(mp, {"runs": [], "asks": []},
                      exhausted=[(r, {"since": 1_700_000_000.0}) for r in rows])


def swarm_out_ask(mp, tmp):
    run = _owned_run(funnel={"ask": {"state": "open", "decide": "Keep the parser change?",
                                     "landed": {"commits": ["abcdef1234567890"], "files": ["a.py"]},
                                     "judgment": "Looks right", "why": "Touches the API",
                                     "at": RECENT}})
    run2 = _owned_run(dispatch_id="d2", session_id="hs2",
                      funnel={"ask": {"state": "open"}})
    return _swarm_out(mp, {"runs": [run, run2], "asks": []})


# ── SHIP ─────────────────────────────────────────────────────────────────────

def _ship(monkeypatch, rows):
    from core import swarm_out_wake
    monkeypatch.setattr(swarm_out_wake, "ship_needs_you", lambda: rows)
    return aa._collect_ship()


_RED = {"key": "k1", "repo": "/src/app", "sha": "0123456789abcdef", "branch": "main",
        "owners": [{"session": "o1"}], "logs": ["/logs/ci.txt"]}


def ship_red_nobody(mp, tmp):
    return _ship(mp, [({**_RED, "state": "red"}, "nobody", {"since": 1_700_000_000.0})])


def ship_red_woken(mp, tmp):
    return _ship(mp, [({**_RED, "state": "infra", "repo": ""}, "woken", {})])


def ship_diverged(mp, tmp):
    return _ship(mp, [({**_RED, "kind": "diverged"}, "nobody", {}),
                      ({**_RED, "kind": "diverged", "sha": "", "repo": ""}, "woken", {})])


def ship_scans(mp, tmp):
    from core import swarm_out_wake
    outputs = {"nr-saved": ("not_run", ["/logs/s.txt"], ""), "nr-none": ("not_run", [], ""),
               "found": ("found", ["/logs/f.txt"], " Also: x.")}
    mp.setattr(swarm_out_wake, "scan_outputs", lambda red: outputs[red["case"]])
    base = {**_RED, "kind": "scan", "landing": "L7"}
    return _ship(mp, [({**base, "unknown": ["{secret}"], "case": "found"}, "nobody", {}),
                      ({**base, "missing": ["gitleaks"], "case": "found"}, "woken", {}),
                      ({**base, "case": "nr-saved"}, "nobody", {}),
                      ({**base, "case": "nr-none"}, "nobody", {}),
                      ({**base, "case": "found"}, "nobody", {})])


def _ship_repos(monkeypatch, tmp_path, ledger):
    from core import ship_ledger
    repo = tmp_path / "app"
    monkeypatch.setattr(ship_ledger, "bound_repos", lambda: [(repo, "main")])
    monkeypatch.setattr(ship_ledger, "load", lambda r: ledger)
    monkeypatch.setattr(ship_ledger, "on_branch", lambda r, b, rows: rows)
    return repo


def ship_hold(mp, tmp):
    _ship_repos(mp, tmp, {"landings": [{"id": "L1", "branch": "main", "state": "held",
                                        "new": "abcdef123456789", "hold": {"why": "Is this safe?"},
                                        "owner": {"session": "o1"}}]})
    items = aa._collect_ship_holds()
    for it in items:
        it.dispatch["message"] = it.dispatch["message"].replace(str(tmp), "<tmp>")
        it.dispatch["context"]["repo"] = "<tmp>/app"
    return items


def ship_delivery(mp, tmp):
    from core import ship_policy
    _ship_repos(mp, tmp, {"key": "k1", "pending_delivery": {"main": {
        "step": "deliver", "why": "exit 1", "tip": "abcdef1234567", "fingerprint": "fp",
        "landings": [{"id": "L1", "owner": {"session": "o1"}}]}}})
    mp.setattr(ship_policy, "ship_grant", lambda r: "auto")
    mp.setattr(ship_policy, "delivery", lambda r: {"method": "command"})
    items = aa._collect_ship_deliveries()
    for it in items:
        it.dispatch["message"] = it.dispatch["message"].replace(str(tmp), "<tmp>")
        it.dispatch["context"]["repo"] = "<tmp>/app"
    return items


def toolkit_profiles(mp, tmp):
    from core import code_host_profiles as chp
    mp.setattr(chp, "internal_profiles_dir", lambda: tmp)

    def broken():
        raise chp.ProfileError("profile x.yaml: bad key")
    mp.setattr(chp, "load_profiles", broken)
    return aa._collect_toolkit_profiles()


def build_workspace(mp, tmp):
    from core import build_workspace as bw
    mp.setattr(bw, "remove_failures", lambda: [{"owner": "run_1", "provider": "brazil",
                                                "output": "refused", "at": RECENT}])
    return aa._collect_build_workspaces()


# ── ToDo / account / SSH / Inbox / Bots ──────────────────────────────────────

def _todos(monkeypatch, tmp_path, pending, overdue):
    from schemas.todo import TODO_LIFECYCLE
    conn = sqlite3.connect(tmp_path / "data.db")
    conn.execute("CREATE TABLE todos (id TEXT, title TEXT, status TEXT, review_state TEXT, "
                 "created_at TEXT, updated_at TEXT)")
    for status, n, days in (("pending", pending, TODO_LIFECYCLE["stale_pending_days"]),
                            ("overdue", overdue, TODO_LIFECYCLE["stale_overdue_days"])):
        old = (NOW - timedelta(days=days + 1)).strftime("%Y-%m-%dT%H:%M:%S")
        for i in range(n):
            conn.execute("INSERT INTO todos VALUES (?,?,?,NULL,?,?)",
                         (f"{status}{i}", f"Do {status} {i}", status, old, old))
    conn.commit()
    conn.close()
    monkeypatch.setattr(aa, "get_app_data_dir", lambda: tmp_path)
    return aa._collect_stale_todos()


def todos_one(mp, tmp):
    return _todos(mp, tmp, 1, 1)


def todos_many(mp, tmp):
    return _todos(mp, tmp, 3, 2)


def _aws(monkeypatch, state, fleet_status):
    from core import aws_account
    from hive import fleet
    monkeypatch.setattr(aws_account, "is_hive_mode", lambda: False)
    monkeypatch.setattr(aws_account, "get_record", lambda: (
        {"state": state, "account_id": "123456789012"} if state else None))
    monkeypatch.setattr(aws_account, "view", lambda: {"remediation": {"fix_text": "Run aws sso login."}})
    monkeypatch.setattr(fleet, "last_status", lambda: fleet_status)
    return aa._collect_aws_account()


def aws_needs_login(mp, tmp):
    from core import aws_account
    return _aws(mp, aws_account.NEEDS_LOGIN, {"state": "short", "short": 1})


def aws_mismatch(mp, tmp):
    from core import aws_account
    return _aws(mp, aws_account.MISMATCH, {"state": "short", "short": 2})


def aws_cannot_build(mp, tmp):
    return _aws(mp, None, {"state": "cannot_build", "capability": {"detail": "No quota."}})


def _ssh(monkeypatch, reasons, *, waiting=0, cert_soon=False, hint="", login_hint="",
         note="", host_cert_ended=False):
    import time
    from core import aws_account, hive_ssh_mode, swarm_out
    from core.carriers import ssh, ssh_tunnel
    from hive import ssh_provisioner as sp
    rows = [{"id": f"m{i}", "name": f"box{i}",
             "config": {"cert_renew_hint": hint, "login_renew_hint": login_hint}}
            for i in range(len(reasons))]
    monkeypatch.setattr(aws_account, "is_hive_mode", lambda: False)
    monkeypatch.setattr(aa, "_ssh_machine_rows", lambda: rows)
    monkeypatch.setattr(swarm_out, "open_runs_by_hive", lambda: {r["name"]: waiting for r in rows})
    monkeypatch.setattr(swarm_out, "in_flight_at", lambda i, n: 0)
    by_id = {r["id"]: reason for r, reason in zip(rows, reasons)}
    monkeypatch.setattr(ssh, "blocked_for", lambda i, now: (
        (by_id[i], ssh.BLOCKED_AFTER_S + 60) if by_id[i] else None))
    monkeypatch.setattr(ssh, "no_answer", lambda i: ssh.HIVE_SILENT if note else ssh.TUNNEL_DOWN)
    monkeypatch.setattr(ssh_tunnel, "last_error", lambda i: "Permission denied (publickey)")
    monkeypatch.setattr(hive_ssh_mode, "cert_valid_until", lambda: (
        time.time() - 10 if host_cert_ended else time.time() + 86400))
    monkeypatch.setattr(sp, "last_restart", lambda i: (0.0, note))
    monkeypatch.setattr(ssh, "health_reason", lambda i: by_id.get(i))
    monkeypatch.setattr(ssh, "_HEALTH", {r["id"]: (0.0, {"usage": {"used_gb": 50, "hive_gb": 20,
                                                                   "build_cache_gb": 10, "other_gb": 20},
                                                         "deaths": 4})
                                         for r in rows})
    monkeypatch.setattr(sp, "low_disk", lambda h: 3)
    monkeypatch.setattr(ssh, "last_admission", lambda i: (
        (None, {"cert_valid_until": time.time() + 600}) if cert_soon else None))
    items = aa._collect_ssh_machines()
    for it in items:
        it.since = None
    return items


def ssh_blocked(mp, tmp):
    from core.carriers import ssh
    return _ssh(mp, [ssh.UNREACHABLE, ssh.DISK_FULL, ssh.CRASH_LOOP, ssh.CERT_EXPIRED,
                     ssh.CERT_UNREADABLE, ssh.OUT_OF_DATE, "weird"], waiting=1)


def ssh_blocked_hint(mp, tmp):
    from core.carriers import ssh
    return _ssh(mp, [ssh.CERT_EXPIRED, ssh.CERT_UNREADABLE], hint="mwinit -o")


def ssh_host_cert(mp, tmp):
    from core.carriers import ssh
    return _ssh(mp, [ssh.UNREACHABLE], host_cert_ended=True, login_hint="mwinit -s")


def ssh_host_cert_no_hint(mp, tmp):
    from core.carriers import ssh
    return _ssh(mp, [ssh.UNREACHABLE], host_cert_ended=True)


def ssh_hive_silent(mp, tmp):
    from core.carriers import ssh
    from hive import ssh_provisioner as sp
    out = []
    for note in (sp.LIMIT, sp.STOPPED_BY_PERSON, sp.LOW_DISK, sp.MISSING, sp.LEAVE,
                 sp.RUNNING, sp.RESTARTED, sp.FAILED, "other"):
        out += _ssh(mp, [ssh.UNREACHABLE], note=note)
    return out


def ssh_cert_soon(mp, tmp):
    return (_ssh(mp, [None], waiting=1, cert_soon=True)
            + _ssh(mp, [None], waiting=2, cert_soon=True, hint="mwinit -o"))


def _inbox_row(**kw):
    row = {"id": "slack-1", "kind": "slack", "health": "auth_failed", "fix": "",
           "last_error": "401", "interval_s": 900, "failing_s": 99999,
           "last_pull_at": "2026-01-02T03:04:05+00:00", "created_at": "2026-01-01T00:00:00+00:00",
           "enabled": 1}
    row.update(kw)
    return row


def inbox(mp, tmp):
    from core.inbox import health
    # a naive time keeps its wall clock through astimezone(): the same text in any time zone
    mp.setattr(health, "stalled_since", lambda row: datetime(2026, 1, 2, 3, 4))
    mp.setattr(health, "plain_problem", lambda row: "timeout")
    items = aa._inbox_source_items([
        _inbox_row(), _inbox_row(id="gh-1", kind="github", fix="gh auth login"),
        _inbox_row(id="slack-2", health="error"), _inbox_row(id="slack-3", health="error", fix="mwinit")])
    return items


def _bots(monkeypatch, tmp_path, *, esc=0, changed=(), streak=0, unhealthy=()):
    from core.bots import definition, inputs, ledger, record_hashes
    monkeypatch.setattr(definition, "list_bots", lambda ws: ["b1"])
    monkeypatch.setattr(definition, "load_bot", lambda ws, b: SimpleNamespace(
        name="Digest Bot", inputs=["slack"]))
    monkeypatch.setattr(ledger, "summary_for", lambda b: {
        "open_escalations": [{"summary": "Approve the SOP?", "at": RECENT}] * esc,
        "failure_streak": streak, "last_wakes": [{"reason": "model refused", "at": RECENT}]})
    monkeypatch.setattr(record_hashes, "changed", lambda b: list(changed))
    monkeypatch.setattr(inputs, "unhealthy", lambda: list(unhealthy))
    return aa._collect_bots(tmp_path)


def bots(mp, tmp):
    from core.bots import ledger
    return _bots(mp, tmp, esc=1, changed=["policy", "goal"], streak=ledger.FAILURE_STREAK,
                 unhealthy=[{"kind": "slack", "source": "workspace-a", "fix": "sign in again",
                             "why": "token expired", "at": RECENT},
                            {"kind": "slack", "source": "", "fix": "", "why": "", "at": None}])


def bots_more(mp, tmp):
    return _bots(mp, tmp, esc=3, changed=["accepted", "state", "watch", "definition", "visibility"])


# ── CDF ──────────────────────────────────────────────────────────────────────

def _ingestion(monkeypatch, events, *, stalled=(), account="", others=(), via="aws"):
    from core import aws_account
    from core.ingestion import api, status

    def connect():
        conn = sqlite3.connect(":memory:")
        conn.execute("CREATE TABLE ingestion_events (id INTEGER, at TEXT, kind TEXT, detail TEXT, resolved INT)")
        for i, (kind, detail) in enumerate(events):
            conn.execute("INSERT INTO ingestion_events VALUES (?,?,?,?,0)",
                         (i + 1, RECENT, kind, json.dumps(detail)))
        return conn
    monkeypatch.setattr(api, "connect_ro", connect)
    monkeypatch.setattr(status, "stalls", lambda conn: list(stalled))
    monkeypatch.setattr(aa, "_needs_account", lambda conn: account)
    monkeypatch.setattr(aa, "_background_failures", lambda: list(others))
    monkeypatch.setattr(aws_account, "get_chat_via", lambda: via)
    items = aa._collect_ingestion()
    for it in items:
        it.since = None
    return items


def ingestion_events(mp, tmp):
    return _ingestion(mp, [(k, {"summary": f"about {k}", "reason": "r", "prompt": "Add it."})
                           for k in ("id_collision", "writer_unknown", "user_race", "poison",
                                     "restored_orphan", "missing_section")],
                      stalled=["S2 queue has not moved for 3h"])


def ingestion_credentials_aws(mp, tmp):
    return _ingestion(mp, [], account="NoCredentialsError: no AWS credentials",
                      others=[{"source": "summarize.session", "reason": "x"},
                              {"source": "job.custom"}, {"source": "user_check"}])


def ingestion_credentials_key(mp, tmp):
    return _ingestion(mp, [], others=[{"source": "eval.judge", "reason": "key expired"},
                                      {"source": "cdf.s2"}], via="bedrock_key")


def repeat_class(mp, tmp):
    from core.ingestion import health, repeat_classes
    mp.setattr(health, "_ro", lambda p: SimpleNamespace(close=lambda: None))
    mp.setattr(health, "health_db_path", lambda: tmp / "h.db")
    mp.setattr(repeat_classes, "open_items", lambda conn: [
        {"class_id": "C12", "detail": {"title": "Skips the review", "conversations": 3,
                                       "since": "2026-12-01T00:00:00", "changed": False,
                                       "entry": "the entry", "corrections": []},
         "opened_at": None}])
    mp.setattr(repeat_classes, "render_corrections", lambda c: "listed")
    return aa._collect_repeat_classes()


CASES = {name: fn for name, fn in dict(globals()).items()
         if callable(fn) and not name.startswith("_") and getattr(fn, "__module__", "") == __name__
         and name not in ("Path", "SimpleNamespace")}
