"""S7 leaves a pipeline run's work to the run's own REFLECT report (S3).

core/ingestion/sources/run_coverage.py, used by s7_review.review_session. A session that
created a pipeline run is reviewed after it (S7) and the run reports its lessons when it
lands (S3, s3_run.enqueue_report); both used to extract the run's work, so the same lesson
was written twice. What is tested, on real contracts and checksummed event logs in the
protected audit area and transcript rows with naive local times (a non-UTC zone):

- a run the session created whose REFLECT took its report: the review record holds none
  of the agent's rows of the turns the run logged events in, its closing reply included,
  and holds the turns before the run, a turn during it in which the run logged nothing,
  the person's messages and the later turns; the prompt names the run. A watermark inside
  the run's last turn still leaves that turn's closing reply out.
- a run still open holds the review before its first turn, and so does the next review;
  one with no event for longer than the hold limit is set aside and reviewed.
- a run that ended without its report (abandoned, REFLECT exhausted), another session's
  run, a log that does not verify, a symlinked run or contract, an oversized contract and
  a log last written before the turns read cover nothing: their rows are reviewed.
- rows all covered by a reflected run make no model call and move the watermark.
"""
from __future__ import annotations

import json
import os
import time
from datetime import datetime, timedelta, timezone

import pytest

from tests.test_cdf_v2_e2e import SESSION, cdf_env  # noqa: F401  (cdf_env is a fixture)
from tests import test_run_protocol_lifecycle as lifecycle_tests
from core.ingestion.sources import run_coverage, s2_session, s7_review

RUN = "run_cov1"
BASE = datetime.now()


@pytest.fixture(autouse=True)
def zone(monkeypatch):
    """A zone off UTC: a comparison of naive local row times with the run's UTC times
    as if both were UTC is eight hours off. *BASE* (two hours ago, local and naive, as the
    messages table writes it) is taken in that zone, so the times keep their age on a
    machine in any zone."""
    global BASE
    monkeypatch.setenv("TZ", "Asia/Shanghai")
    time.tzset()
    BASE = datetime.now().replace(microsecond=0) - timedelta(hours=2)
    yield
    monkeypatch.undo()
    time.tzset()


@pytest.fixture
def model(monkeypatch):
    monkeypatch.setattr(s7_review, "session_model", lambda sid, sdk: "session-model")


def _local(minutes: float) -> str:
    return (BASE + timedelta(minutes=minutes)).isoformat()


def _utc(minutes: float) -> str:
    return (BASE + timedelta(minutes=minutes)).astimezone(timezone.utc).isoformat()


def _user(name, minutes, text):
    return {"id": name, "session_id": SESSION, "role": "user", "content": text,
            "created_at": _local(minutes)}


def _said(name, minutes, text):
    return {"id": name, "session_id": SESSION, "role": "assistant", "created_at": _local(minutes),
            "content": [{"type": "text", "text": text}]}


def _run(env, *, start, end=None, ending="reflect_complete", session=SESSION, run_id=RUN,
         ended_at=None, between=()):
    """A real event log: created at *start*; *between*: (minute, kind, payload) logged
    after it; with *end*, a research run taken to REFLECT and ended there by *ending*
    (reflect_complete / reflect_exhausted, logged at *ended_at*, default *end*), or
    abandoned."""
    saved = lifecycle_tests.AT
    try:
        lifecycle_tests.AT = _utc(start)
        stream = lifecycle_tests.Stream("research", run_id=run_id)
        for minute, kind, payload in between:
            lifecycle_tests.AT = _utc(minute)
            stream.add(kind, payload)
        if end is not None:
            lifecycle_tests.AT = _utc(end)
            if ending == "abandon":
                stream.add("abandon", {"reason": "stop"})
            else:
                stream.to_stage("deliver")
                stream.complete_stage()
                lifecycle_tests.AT = _utc(end if ended_at is None else ended_at)
                stream.add(ending, {} if ending == "reflect_complete" else {"reason": "enqueue failed"})
    finally:
        lifecycle_tests.AT = saved
    folder = env["data"] / "state" / "pipeline_agent_audit" / "runs" / run_id
    folder.mkdir(parents=True)
    (folder / "events.jsonl").write_text(
        "".join(json.dumps(row, sort_keys=True) + "\n" for row in stream.rows), encoding="utf-8")
    (folder / "contract.json").write_text(json.dumps({
        "run_id": run_id, "protocol_version": 1, "session_id": session,
        "created_at": _utc(start)}), encoding="utf-8")
    return folder


class Runner:
    def __init__(self):
        self.prompts: list[str] = []

    def __call__(self, resume, cwd, prompt, schema, *, fork, model):
        self.prompts.append(prompt)
        return {"cognition_units": []}, None


def _session(monkeypatch, rows):
    monkeypatch.setattr(s2_session, "_transcript_sync", lambda sid: [dict(r) for r in rows])


def _review(watermark=None):
    run = Runner()
    out = s7_review.review_session(SESSION, sdk_session_id=None, watermark=watermark, runner=run)
    return out, run.prompts


# the run is created at minute 1 (in the turn of u1) and logs its REFLECT at minute 5
# (in the turn of u2); the turn of u_side logs nothing
SPEC = [
    (_user, "u0", 0, "A quick question first"),
    (_said, "a1", 0.5, "BEFORE-RUN: the export writer drops the BOM"),
    (_user, "u1", 0.8, "Please fix the export bug in a pipeline run"),
    (_said, "a2", 2, "RUN-WORK: a run worktree refuses per-part commits"),
    (_user, "u_side", 2.5, "unrelated: what does BOM stand for?"),
    (_said, "a_side", 2.7, "SIDE-WORK: byte order mark"),
    (_user, "u2", 3, "不对，以后都要先写测试"),
    (_said, "a3", 4, "RUN-WORK-2: the test is written first now"),
    (_said, "a4", 6, "RUN-SUMMARY: landed, what changed and why"),
    (_user, "u3", 7, "thanks, now rename the file"),
    (_said, "a5", 8, "AFTER-RUN: renamed the file"),
]


class _Rows:
    """SPEC's rows, built when read: their times follow BASE, taken in the test's zone."""

    def __getitem__(self, index):
        return self.all()[index]

    def all(self):
        return [make(name, minutes, text) for make, name, minutes, text in SPEC]


ROWS = _Rows()
KEPT = ("A quick question first", "BEFORE-RUN", "Please fix the export bug",
        "unrelated: what does BOM", "SIDE-WORK", "不对，以后都要先写测试",
        "thanks, now rename the file", "AFTER-RUN")


def test_a_run_the_session_created_is_left_to_its_report(cdf_env, monkeypatch, model) -> None:
    _run(cdf_env, start=1, end=5)
    _session(monkeypatch, ROWS.all())
    out, (prompt,) = _review()
    assert out["status"] == "reviewed" and out["left_out"] == [RUN]
    assert out["reviewed_to"] == s7_review._key(ROWS[-1])
    for kept in KEPT:
        assert kept in prompt, kept
    for gone in ("RUN-WORK", "RUN-SUMMARY"):
        assert gone not in prompt, gone
    assert f"pipeline run {RUN} is left out" in prompt


def test_a_watermark_inside_the_runs_last_turn_still_leaves_its_reply_out(
        cdf_env, monkeypatch, model) -> None:
    _run(cdf_env, start=1, end=5)
    from core import session_inputs
    # the person's message the turn began with, registered as a real one is
    session_inputs.record_user_input_parts(SESSION, "不对，以后都要先写测试", None, ref="u2",
                                           origin="person")
    _session(monkeypatch, ROWS.all())
    out, (prompt,) = _review(watermark=s7_review._key(ROWS[7]))   # after a3, before a4
    assert out["left_out"] == [RUN] and out["reviewed_to"] == s7_review._key(ROWS[-1])
    # nor does the context shown before the record quote the agent's earlier rows of it
    assert "RUN-SUMMARY" not in prompt and "RUN-WORK" not in prompt
    assert "不对，以后都要先写测试" in prompt          # the person's words before it stay
    assert "thanks, now rename the file" in prompt and "AFTER-RUN" in prompt


def test_an_open_run_holds_the_review_before_it(cdf_env, monkeypatch, model) -> None:
    _run(cdf_env, start=1)                    # created, still active
    _session(monkeypatch, ROWS.all())
    out, (prompt,) = _review()
    assert out["status"] == "reviewed" and out["held_by"] == RUN
    assert out["reviewed_to"] == s7_review._key(ROWS[1])
    assert "A quick question first" in prompt and "BEFORE-RUN" in prompt
    for waits in ("Please fix the export bug", "RUN-WORK", "不对", "AFTER-RUN"):
        assert waits not in prompt, waits
    # the next review, from that watermark, still waits for the run
    again, prompts = _review(watermark=out["reviewed_to"])
    assert again["status"] == "nothing_new" and again["reviewed_to"] == s7_review._key(ROWS[1])
    assert again["held_by"] == RUN and prompts == []


def test_an_open_run_with_no_event_for_a_day_no_longer_holds(cdf_env, monkeypatch, model) -> None:
    _run(cdf_env, start=1)                    # its only event is about two hours old
    monkeypatch.setattr(run_coverage, "HOLD_LIMIT_S", 3600.0)
    _session(monkeypatch, ROWS.all())
    out, (prompt,) = _review()
    assert "held_by" not in out and "left_out" not in out
    assert out["reviewed_to"] == s7_review._key(ROWS[-1])
    assert "RUN-WORK" in prompt and "AFTER-RUN" in prompt


def _damage(folder):
    path = folder / "events.jsonl"
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    rows[-1]["payload"] = {"tampered": True}
    path.write_text("".join(json.dumps(r, sort_keys=True) + "\n" for r in rows), encoding="utf-8")


def _elsewhere(folder, name):
    """Move *name* of the run out of the audit area and leave a symlink to it."""
    target = folder.parent.parent / f"elsewhere-{name}"
    os.rename(folder / name if name != "." else folder, target)
    os.symlink(target, folder / name if name != "." else folder)


def _old_log(folder):
    old = run_coverage.epoch(_local(-30))             # before every turn of ROWS
    os.utime(folder / "events.jsonl", (old, old))


@pytest.mark.parametrize("case", ["abandoned", "reflect_exhausted", "another_session",
                                  "damaged_log", "symlinked_run", "symlinked_contract",
                                  "oversized_contract", "log_older_than_the_turns"])
def test_a_run_without_its_report_is_reviewed(cdf_env, monkeypatch, model, case) -> None:
    if case == "abandoned":
        _run(cdf_env, start=1, end=5, ending="abandon")
    elif case == "reflect_exhausted":
        _run(cdf_env, start=1, end=5, ending="reflect_exhausted")
    elif case == "another_session":
        _run(cdf_env, start=1, end=5, session="some-other-session")
    else:
        folder = _run(cdf_env, start=1, end=5)
        if case == "damaged_log":
            _damage(folder)
        elif case == "symlinked_run":
            _elsewhere(folder, ".")
        elif case == "symlinked_contract":
            _elsewhere(folder, "contract.json")
        elif case == "oversized_contract":
            contract = json.loads((folder / "contract.json").read_text(encoding="utf-8"))
            contract["padding"] = "x" * (run_coverage.MAX_CONTRACT_BYTES + 1)
            (folder / "contract.json").write_text(json.dumps(contract), encoding="utf-8")
        else:
            _old_log(folder)
    _session(monkeypatch, ROWS.all())
    out, (prompt,) = _review(watermark=s7_review._key(ROWS[1]) if case == "log_older_than_the_turns"
                             else None)
    assert out["status"] == "reviewed" and "left_out" not in out and "held_by" not in out
    assert out["reviewed_to"] == s7_review._key(ROWS[-1])
    assert "RUN-WORK" in prompt and "RUN-SUMMARY" in prompt and "is left out" not in prompt


def test_rows_all_covered_make_no_model_call(cdf_env, monkeypatch, model) -> None:
    _run(cdf_env, start=1, end=5)
    rows = [ROWS[2], ROWS[3], _said("a2b", 2.2, "RUN-WORK-3: more of the run")]
    _session(monkeypatch, rows)
    out, prompts = _review(watermark=s7_review._key(rows[0]))
    assert prompts == []
    assert out["status"] == "reviewed" and out["units"] == 0 and out["left_out"] == [RUN]
    assert out["reviewed_to"] == s7_review._key(rows[-1])


def test_an_event_the_agent_did_not_log_marks_no_turn(cdf_env, monkeypatch, model) -> None:
    # the agent's commands run in the turn of u1; the REFLECT is logged by the run's hook
    # during the unrelated turn of u_side (a backend restart finishing a reflecting run)
    _run(cdf_env, start=1, end=2, ended_at=2.6)
    _session(monkeypatch, ROWS.all())
    out, (prompt,) = _review()
    assert out["left_out"] == [RUN]
    assert "RUN-WORK: a run worktree" not in prompt
    assert "unrelated: what does BOM" in prompt and "SIDE-WORK" in prompt


def test_a_dashboard_stop_and_resume_mark_no_turn(cdf_env, monkeypatch, model) -> None:
    # the person stops and resumes the run from the dashboard during the unrelated turn of
    # u_side: the backend logs both (producer cli), the agent ran no command there
    _run(cdf_env, start=1, end=5, between=[(2.6, "user_stop", {"reason": "stop"}),
                                            (2.65, "resume", {"worktree_ready": True})])
    _session(monkeypatch, ROWS.all())
    out, (prompt,) = _review()
    assert out["left_out"] == [RUN]
    assert "unrelated: what does BOM" in prompt and "SIDE-WORK" in prompt
    assert "RUN-WORK" not in prompt and "RUN-SUMMARY" not in prompt


@pytest.mark.parametrize("kind", ["land_request", "landed_as", "auth", "auth_consumed", "resume",
                                  "user_stop", "transition", "metric", "reflect_complete",
                                  "human_answer", "host_answer", "a_kind_added_later"])
def test_only_the_agents_own_commands_mark_a_turn(kind) -> None:
    """A person's confirm-landed from the dashboard writes land_request, auth,
    auth_consumed and landed_as with the CLI's writer: none of them, nor any kind not
    listed, makes a turn the run's; the agent's landing kinds do."""
    at = "2026-11-30T10:00:00+00:00"
    assert run_coverage.command_times([{"kind": kind, "at": at}]) == ()
    assert run_coverage.command_times([{"kind": k, "at": at} for k in
                                       ("land_intent", "check", "land")]) == (
        run_coverage.epoch(at),) * 3
