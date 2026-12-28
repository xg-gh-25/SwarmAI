"""Online eval scoring (jobs/handlers/session_quality.py; design
2026-10-26-eval-as-product §3.5, final test 7): only the last 7 days, the
deterministic checks over every session, the judge on at most 10, a state file the
dashboard reads back with the same numbers, and sampler errors kept apart from an
empty week. All boundaries injected: no Bedrock, no real DB."""
from __future__ import annotations

import asyncio
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from jobs.handlers import session_quality as sq  # noqa: E402

NOW = datetime(2026, 10, 26, 12, tzinfo=timezone.utc)
RECENT = (NOW - timedelta(days=1)).astimezone().replace(tzinfo=None).isoformat()
OLD = (NOW - timedelta(days=9)).astimezone().replace(tzinfo=None).isoformat()


def _msg(role, content, at=RECENT):
    return {"role": role, "content": json.dumps(content) if isinstance(content, list) else content,
            "created_at": at}


def _text(t):
    return {"type": "text", "text": t}


def _tool(name="Read"):
    return {"type": "tool_use", "name": name, "input": {}}


def _good(title="Good chat"):
    return {"title": title, "messages": [_msg("user", "端口是多少？"),
                                          _msg("assistant", [_tool()]),
                                          _msg("assistant", [_text("端口是 7421。")])]}


def _english_answer_to_chinese():
    return {"title": "Wrong language", "messages": [
        _msg("user", "这个函数是做什么的？"),
        _msg("assistant", [_text("It parses the config file and returns a dict of settings.")])]}


def _chatty_tools():
    return {"title": "Chatty", "messages": [
        _msg("user", "fix the typo in the readme please"),
        _msg("assistant", [_text("Sure."), _tool(), _text("Now let me also check another file."), _tool()]),
        _msg("assistant", [_text("Done, fixed the typo.")])]}


def _reader(entries):
    """A corrections reader from old-style log rows: ``user_correction`` rows are the
    review's corrections; any row (also ``tool_failure``) marks from when the record covers."""
    from datetime import timezone as _tz
    rows = [{"at": datetime.fromtimestamp(e["ts"], _tz.utc), "session_id": e.get("session_id", ""),
             "skill": None, "repeats": bool(e.get("repeats"))}
            for e in entries if e.get("type") == "user_correction"]
    start = min((datetime.fromtimestamp(e["ts"], _tz.utc) for e in entries), default=None)
    return lambda: (rows, start)


def _scorer(goal=1.0, tool=1.0, calls=None):
    def score(prompt, response, tools):
        if calls is not None:
            calls.append(prompt)
        return {"goal_score": goal, "tool_score": tool, "dimension": "capability", "reason": "judge said so"}
    return score


def _run(tmp_path, sessions, *, corrections=(), scorer=None, sampler_error=None, state=None):
    spath = tmp_path / ".context" / ".session-quality-state.json"
    if state is not None:
        spath.parent.mkdir(parents=True, exist_ok=True)
        spath.write_text(json.dumps(state))
    seen = {}

    def sampler(since):
        seen["since"] = since
        out = {"sessions": sessions}
        if sampler_error:
            out = {"sessions": {}, "sampler_error": sampler_error}
        return out
    covered = {"type": "start", "ts": (NOW - timedelta(days=30)).timestamp()}   # the record covers the window
    result = sq.run_session_quality(sampler=sampler, scorer=scorer or _scorer(),
                                    corrections_reader=_reader([*corrections, covered]),
                                    state_path=spath, now=NOW)
    return result, spath, seen


def test_the_window_is_seven_days_for_sessions_turns_and_corrections(tmp_path):
    old_turn = {"title": "Old", "messages": [_msg("user", "这个函数是做什么的？", at=OLD),
                                             _msg("assistant", [_text("It parses config.")], at=OLD)]}
    corrections = [{"type": "user_correction", "session_id": "a", "ts": (NOW - timedelta(days=9)).timestamp()},
                   {"type": "tool_failure", "session_id": "a", "ts": NOW.timestamp()}]
    result, _, seen = _run(tmp_path, {"a": _good(), "old": old_turn}, corrections=corrections)
    assert seen["since"] == (NOW - timedelta(days=7)).astimezone().replace(tzinfo=None).isoformat()
    assert result["sessions_checked"] == 1                       # the old turn is outside the window
    assert result["checks"]["O3_CORRECTIONS"]["failed"] == 0     # old correction, and a tool failure


def test_deterministic_checks_cover_every_session_and_name_examples(tmp_path):
    sessions = {"a": _good(), "b": _english_answer_to_chinese(), "c": _chatty_tools()}
    corrections = [{"type": "user_correction", "session_id": "c", "ts": NOW.timestamp()}]
    result, _, _ = _run(tmp_path, sessions, corrections=corrections)
    # O2 is retired: text before a tool call ("c") is not scored, and the other ids stay
    assert list(result["checks"]) == ["O1_LANGUAGE", "O3_CORRECTIONS", "O4_GOAL", "O5_TOOLS"]
    o1, o3 = result["checks"]["O1_LANGUAGE"], result["checks"]["O3_CORRECTIONS"]
    assert (o1["checked"], o1["failed"]) == (3, 1) and o1["examples"][0]["title"] == "Wrong language"
    assert o1["examples"][0]["snippet"] == "这个函数是做什么的？"
    assert (o3["checked"], o3["failed"], o3["rate"]) == (3, 1, 0.333)


def test_the_judge_sees_at_most_ten_sessions_corrected_first(tmp_path):
    sessions = {f"s{i:02d}": _good() for i in range(25)}
    for sid in ("s20", "s21"):
        sessions[sid]["messages"] = [m for _ in range(11) for m in _good()["messages"]] * 2
    corrections = [{"type": "user_correction", "session_id": "s24", "ts": NOW.timestamp()}]
    calls = []
    result, _, _ = _run(tmp_path, sessions, corrections=corrections, scorer=_scorer(goal=0.2, calls=calls))
    assert result["checks"]["O4_GOAL"]["checked"] == 3           # O4/O5: the targeted layer only
    assert result["judge_layers"]["random"]["judged"] == 7       # the rest of the cap, at random
    assert result["checks"]["O1_LANGUAGE"]["checked"] > 25       # deterministic: every turn of every session
    low = result["low_details"]
    assert [d["session_id"] for d in low[:3]] == ["s24", "s20", "s21"]
    assert [d["layer"] for d in low] == ["targeted"] * 3 + ["random"] * 7
    many = {f"x{i:02d}": _good() for i in range(15)}
    corr = [{"type": "user_correction", "session_id": s, "ts": NOW.timestamp()} for s in many]
    capped, _, _ = _run(tmp_path, many, corrections=corr)
    assert capped["checks"]["O4_GOAL"]["checked"] == 7
    # corrected sessions fill at most 7: three slots stay random, from the other corrected ones
    assert capped["judge_layers"]["targeted"]["sampled"] == 7 and capped["judge_layers"]["random"]["sampled"] == 3


def test_the_sample_keeps_random_slots_reported_as_their_own_layer(tmp_path):
    """Three of ten slots, drawn with a fixed seed from the sessions not targeted: the
    judge reads ordinary sessions too, the same sessions give the same draw, and the
    random layer is counted apart; its normal-scored sessions are kept for labels."""
    picked = sq.select_sessions(session_turns={f"s{i:02d}": 1 for i in range(30)},
                                correction_session_ids={f"s{i:02d}" for i in range(20)})
    assert [layer for _sid, layer in picked] == ["targeted"] * 7 + ["random"] * 3
    drawn = [sid for sid, layer in picked if layer == "random"]
    targeted = {sid for sid, layer in picked if layer == "targeted"}
    assert len(set(drawn)) == 3 and not set(drawn) & targeted
    assert drawn != [f"s{i:02d}" for i in range(7, 10)]          # not just the next ones in order
    again = sq.select_sessions(session_turns={f"s{i:02d}": 1 for i in range(30)},
                               correction_session_ids={f"s{i:02d}" for i in range(20)})
    assert again == picked                                        # a fixed seed
    sessions = {f"n{i:02d}": _good() for i in range(12)}
    corrections = [{"type": "user_correction", "session_id": "n00", "ts": NOW.timestamp()}]
    result, spath, _ = _run(tmp_path, sessions, corrections=corrections, scorer=_scorer(goal=0.9))
    layers = result["judge_layers"]
    assert layers == {"targeted": {"sampled": 1, "judged": 1, "low": 0},
                      "random": {"sampled": 9, "judged": 9, "low": 0}}
    assert [d["layer"] for d in result["normal_details"]] == ["random"] * 9
    assert "n00" not in {d["session_id"] for d in result["normal_details"]}   # targeted: no normal label
    # O4/O5 are the targeted layer's: how many random sessions a week holds never moves them
    assert result["checks"]["O4_GOAL"]["checked"] == 1 and result["checks"]["O5_TOOLS"]["checked"] == 1
    saved = json.loads(spath.read_text())
    assert saved["judge_layers"] == layers and saved["trend"][-1]["judge_prompt_sha"] == saved["judge_prompt_sha"]
    only_random, _, _ = _run(tmp_path / "r", {f"m{i}": _good() for i in range(4)}, scorer=_scorer(goal=0.9))
    assert only_random["checks"]["O4_GOAL"]["checked"] == 0 and only_random["judge_layers"]["random"]["judged"] == 4
    assert only_random["trend"][-1]["judge_prompt_sha"] is None   # no O4 this week: no prompt to calibrate


def test_the_state_file_is_written_and_the_dashboard_reads_the_same_numbers(tmp_path, monkeypatch):
    from core.eval_service import EvalService
    from tests._eval_golden_fixture import install_golden_fixture

    result, spath, _ = _run(tmp_path, {"a": _good(), "b": _english_answer_to_chinese()},
                            corrections=[{"type": "user_correction", "session_id": "a",
                                          "ts": NOW.timestamp(), "repeats": True}])
    on_disk = json.loads(spath.read_text())
    assert on_disk["checks"]["O1_LANGUAGE"] == result["checks"]["O1_LANGUAGE"]
    (tmp_path / "Eval" / "EvalHistory").mkdir(parents=True)
    install_golden_fixture(monkeypatch, tmp_path, {"version": 2, "cases": []})
    shown = EvalService(workspace_root=tmp_path).get_session_quality()
    assert shown["sessions_checked"] == 2
    assert shown["checks"]["O1_LANGUAGE"]["rate"] == result["checks"]["O1_LANGUAGE"]["rate"]
    assert shown["checks"]["O1_LANGUAGE"]["examples"][0]["title"] == "Wrong language"
    assert shown["repeat_corrections"] == {"corrections": 1, "repeats": 1, "rate": 1.0}
    assert shown["trend"][-1]["repeat_rate"] == 1.0


def test_a_stored_state_with_the_retired_check_loads_without_it(tmp_path, monkeypatch):
    """A state written before O2 was retired: it is not shown, makes no follow-up, and the
    next run keeps its older weeks."""
    from core.eval_followups import ONLINE_CHECK_NAMES
    from core.eval_service import EvalService
    from tests._eval_golden_fixture import install_golden_fixture

    assert tuple(ONLINE_CHECK_NAMES) == sq.CHECKS
    o2 = {"checked": 200, "failed": 100, "rate": 0.5, "examples": [{"session_id": "s", "title": "Chatty"}]}
    o1 = {"checked": 200, "failed": 4, "rate": 0.02, "examples": []}
    stored = {"last_run": NOW.isoformat(), "window_days": 7, "sessions_checked": 3,
              "checks": {"O1_LANGUAGE": o1, "O2_SILENT_TOOLS": o2}, "low_details": [],
              "trend": [{"week": "2026-W42", "rates": {"O1_LANGUAGE": 0.02, "O2_SILENT_TOOLS": 0.2}},
                        {"week": "2026-W43", "rates": {"O1_LANGUAGE": 0.02, "O2_SILENT_TOOLS": 0.5}}]}
    spath = tmp_path / ".context" / ".session-quality-state.json"
    spath.parent.mkdir()
    spath.write_text(json.dumps(stored))
    (tmp_path / "Eval" / "EvalHistory").mkdir(parents=True)
    install_golden_fixture(monkeypatch, tmp_path, {"version": 2, "cases": []})
    service = EvalService(workspace_root=tmp_path)
    shown = service.get_session_quality()
    assert shown["checks"] == {"O1_LANGUAGE": o1} and shown["sessions_checked"] == 3
    assert [t["rates"] for t in shown["trend"]] == [{"O1_LANGUAGE": 0.02}] * 2
    assert not [i for i in service.get_follow_ups() if i["rule"] in (4, 8)]
    result, _, _ = _run(tmp_path, {"a": _good()}, state=stored)
    assert "O2_SILENT_TOOLS" not in result["checks"]
    assert [t["week"] for t in result["trend"]] == ["2026-W42", "2026-W43", "2026-W44"]
    assert "O2_SILENT_TOOLS" not in result["trend"][-1]["rates"]


def test_a_sampler_error_and_an_empty_week_are_different(tmp_path):
    broken, _, _ = _run(tmp_path, {}, sampler_error="OperationalError: database is locked")
    empty, _, _ = _run(tmp_path, {})
    assert broken["sampler_error"] and broken["sessions_checked"] == 0
    assert empty["sampler_error"] is None and empty["sessions_checked"] == 0
    assert all(c["rate"] is None for c in empty["checks"].values())   # not shown as 0%


def test_the_trend_gets_one_entry_per_week_and_keeps_twelve(tmp_path):
    prior = {"trend": [{"week": f"2026-W{w:02d}", "rates": {"O1_LANGUAGE": 0.1}} for w in range(30, 44)]
             + [{"week": "2026-W44", "rates": {"O1_LANGUAGE": 0.9}}]}
    result, _, _ = _run(tmp_path, {"a": _good()}, state=prior)
    weeks = [t["week"] for t in result["trend"]]
    assert len(weeks) == 12 and weeks[-1] == "2026-W44" and weeks.count("2026-W44") == 1
    assert result["trend"][-1]["rates"]["O1_LANGUAGE"] == 0.0     # this run replaced this week's entry
    broken, _, _ = _run(tmp_path, {}, sampler_error="X: y", state=prior)
    assert broken["trend"] == prior["trend"]                       # a failed week adds no point


@pytest.fixture
def store(tmp_path, monkeypatch):
    """A chat store: the person's session with one of SwarmAI's messages in it, one of theirs
    from before the window, and a Bot's session. Returns ``put``."""
    from core.session_router import user_row_metadata
    from database.sqlite import SQLiteDatabase
    monkeypatch.setenv("SWARM_DATA_DIR", str(tmp_path))
    db = SQLiteDatabase(tmp_path / "data.db")
    asyncio.run(db.initialize())
    monkeypatch.setattr("database.get_database", lambda: db)
    n = iter(range(100))

    async def put(sid, role, text, at=RECENT, system=False):
        if not await db.sessions.get(sid):
            await db.sessions.put({"id": sid, "agent_id": "default", "title": f"T-{sid}"})
        i = next(n)
        meta = user_row_metadata(f"c{i}", "system" if system else "person",
                                 {"origin": "wake", "wake": {}} if system else None) if role == "user" else None
        await db.messages.put({"id": f"m{i}", "session_id": sid, "role": role, "metadata": meta,
                               "content": [_text(text)], "created_at": f"{at[:19]}.{i:06d}"})

    async def fill():
        await put("mine", "user", "这个端口是多少？")
        await put("mine", "assistant", "端口是 7421。")
        await put("mine", "user", "[Swarm Out auto-continue] Runs you dispatched need you", system=True)
        await put("mine", "assistant", "已经合入。")
        await put("bot", "user", "Look into the repository.", system=True)
        await put("bot", "assistant", "看完了，没有问题。")
        await put("old", "user", "旧问题", at=OLD)
    asyncio.run(fill())
    return db


def test_only_what_the_person_wrote_is_scored(store, tmp_path):
    """A Bot's session is not one of the user's, and a message SwarmAI sent into theirs opens
    no turn (its English text with a Chinese answer is no broken language rule)."""
    since = (NOW - timedelta(days=7)).astimezone().replace(tzinfo=None).isoformat(timespec="seconds")
    got = sq._default_sampler(since)
    assert set(got["sessions"]) == {"mine"} and got["sessions"]["mine"]["title"] == "T-mine"
    result, _p, _s = _run(tmp_path, got["sessions"])
    assert result["sessions_checked"] == 1 and result["metrics"]["turns"] == 1
    assert result["checks"]["O1_LANGUAGE"]["checked"] == 1 and result["checks"]["O1_LANGUAGE"]["failed"] == 0
    walked = {}
    sq._default_history((NOW - timedelta(days=30)).replace(tzinfo=None).isoformat(), walked.__setitem__)
    assert set(walked) == {"mine", "old"}                    # the weeks before, by the same rule


def test_a_correction_recorded_in_a_bots_session_is_not_the_persons(store, monkeypatch):
    rows = [{"session_id": s, "at": NOW, "repeats": True} for s in ("mine", "bot", "deleted")]
    monkeypatch.setattr("core.ingestion.queries.read_corrections", lambda: (rows, NOW))
    found, start = sq._persons_corrections()
    assert [r["session_id"] for r in found] == ["mine", "deleted"] and start == NOW   # deleted: unknown, kept


def test_degraded_maps_to_valid_JobResult_literal():
    """The executor maps a sampler fault to JobResult status 'partial' ('degraded' is
    not a valid status)."""
    from jobs.models import JobResult

    jr = JobResult(job_id="session-quality", timestamp=datetime.now(timezone.utc), status="partial",
                   summary="session-quality: 0 session(s) checked — SAMPLER FAULT: x", duration_seconds=0.0)
    assert jr.status == "partial"
    with pytest.raises(Exception):
        JobResult(job_id="x", timestamp=datetime.now(timezone.utc), status="degraded", summary="",
                  duration_seconds=0.0)



def test_a_judge_that_fails_on_every_session_is_reported_not_shown_as_no_data(tmp_path):
    def broken(prompt, response, tools):
        return {"status": "error", "notes": "judge call failed: ThrottlingException: slow down"}
    corr = [{"type": "user_correction", "session_id": "a", "ts": NOW.timestamp()}]
    result, _, _ = _run(tmp_path, {"a": _good()}, corrections=corr, scorer=broken)
    assert result["judge_error"].startswith("1/1 judged sessions failed")
    ok, _, _ = _run(tmp_path, {"a": _good()}, corrections=corr)
    assert ok["judge_error"] is None


def test_a_partial_judge_failure_is_counted_not_dropped(tmp_path):
    """One of two sampled sessions has a failing judge call: O4/O5 count only the
    other, and the state says one judged session failed (fixing spec D2)."""
    def flaky(prompt, response, tools):
        if "b-question" in prompt:
            return {"status": "error", "notes": "judge call failed: ThrottlingException"}
        return {"status": "passed", "goal_score": 0.9, "tool_score": 0.9, "reason": "ok"}
    b = _good("B")
    b["messages"][0] = _msg("user", "b-question 端口是多少？")
    corr = [{"type": "user_correction", "session_id": sid, "ts": NOW.timestamp()} for sid in ("a", "b")]
    result, _, _ = _run(tmp_path, {"a": _good(), "b": b}, corrections=corr, scorer=flaky)
    assert result["judge_sampled"] == 2 and result["judge_failed"] == 1
    assert result["checks"]["O4_GOAL"]["checked"] == 1
    assert result["judge_error"] is None  # not every session failed


def test_language_is_judged_on_the_answer_and_a_pasted_log_keeps_a_chinese_question_chinese(tmp_path):
    log = "Traceback (most recent call last): File app.py line 3 in main ValueError invalid literal for int"
    sessions = {
        "log": {"title": "log", "messages": [_msg("user", f"为什么报错？{log}"),
                                             _msg("assistant", [_text("因为输入不是数字。")])]},
        "narrated": {"title": "narr", "messages": [_msg("user", "改一下这个函数"),
                                                   _msg("assistant", [_text("Let me read the function first and check what it currently returns before I change anything at all."), _tool(),
                                                                      _text("已经改好了，现在返回整数。")])]},
    }
    result, _, _ = _run(tmp_path, sessions)
    assert result["checks"]["O1_LANGUAGE"] == {"checked": 2, "failed": 0, "rate": 0.0, "examples": []}



def test_the_apps_own_wrapper_lines_are_not_the_users_language(tmp_path):
    sessions = {
        "att": {"title": "t", "messages": [_msg("user", "[Attached terminal output]"),
                                           _msg("assistant", [_text("这是构建失败的原因。")])]},
        "review": {"title": "r", "messages": [
            _msg("user", "[File Review: `docs/a.md`]\n\nSelected text:\n```\nsome english text\n```\n这段改短一点"),
            _msg("assistant", [_text("改好了，现在只有两句。")])]},
    }
    result, _, _ = _run(tmp_path, sessions)
    assert result["checks"]["O1_LANGUAGE"] == {"checked": 1, "failed": 0, "rate": 0.0, "examples": []}


def test_the_judge_sees_one_question_with_its_own_answer(tmp_path):
    session = {"title": "Two asks", "messages": [
        _msg("user", "端口是多少？"), _msg("assistant", [_tool("Grep"), _text("端口是 7421。")]),
        _msg("user", "再把服务名改成 api"), _msg("assistant", [_tool("Edit"), _text("改好了。")])]}
    calls = []

    def scorer(prompt, response, tools):
        calls.append((prompt, response, tools))
        return {"goal_score": 1.0, "tool_score": 1.0, "reason": ""}
    corr = [{"type": "user_correction", "session_id": "a", "ts": NOW.timestamp()}]
    _run(tmp_path, {"a": session}, corrections=corr, scorer=scorer)
    assert calls == [("端口是多少？", "端口是 7421。", ["Grep"])]


# ── metrics, weekly backfill, judge prompt version (design §8 item 4) ────────────

def _at(days_ago, minute=0):
    return (NOW - timedelta(days=days_ago, minutes=-minute)).astimezone().replace(tzinfo=None).isoformat()


def _timed(days_ago, seconds, text="端口是多少？"):
    return {"title": "t", "messages": [
        _msg("user", text, at=_at(days_ago)),
        _msg("assistant", [_text("端口是 7421。")],
             at=(datetime.fromisoformat(_at(days_ago)) + timedelta(seconds=seconds)).isoformat())]}


def test_the_state_carries_turn_metrics_and_the_prompt_version(tmp_path):
    from core.session_scorer import JUDGE_PROMPT_SHA

    sessions = {"a": _timed(1, 60), "b": _timed(2, 120), "c": _timed(3, 7 * 3600)}  # c: tab left open
    rows = [("a", _at(1), 1.0), ("a", _at(1, 1), 1.0), ("a", _at(1, 2), 0.5)]   # each turn's own cost
    spath = tmp_path / "state.json"
    state = sq.run_session_quality(sampler=lambda since: {"sessions": sessions}, scorer=_scorer(),
                                   corrections_reader=_reader([]), state_path=spath, now=NOW,
                                   cost_reader=lambda since: rows)
    assert state["metrics"] == {"turns": 3, "turn_p50_s": 90, "cost_p50_usd": 1.0}
    assert state["judge_prompt_sha"] == JUDGE_PROMPT_SHA
    assert state["trend"][-1]["metrics"] == state["metrics"]
    assert json.loads(spath.read_text())["metrics"] == state["metrics"]


def _history_of(sessions, calls):
    def history(since, consume):
        calls.append(since)
        for sid, s in sessions.items():
            consume(sid, s)
    return history


def test_weeks_before_the_first_run_are_backfilled_once(tmp_path):
    past = {"w1": _english_answer_to_chinese(), "w2": _good()}
    for m in past["w1"]["messages"]:
        m["created_at"] = _at(10)          # 2026-W42
    for m in past["w2"]["messages"]:
        m["created_at"] = _at(4)           # 2026-W43, the last whole week
    start_epoch = (NOW - timedelta(days=8)).timestamp()      # the record covers from W42's last day
    reader = _reader([{"type": "start", "ts": start_epoch},
                      {"type": "user_correction", "session_id": "w2", "repeats": True,
                       "ts": (NOW - timedelta(days=4)).timestamp()}])
    spath = tmp_path / "state.json"
    calls: list = []
    run = lambda: sq.run_session_quality(  # noqa: E731
        sampler=lambda since: {"sessions": {"now": _good()}}, scorer=_scorer(),
        corrections_reader=reader, state_path=spath, now=NOW, history=_history_of(past, calls),
        cost_reader=lambda since: [])
    state = run()
    trend = {t["week"]: t for t in state["trend"]}
    assert len(state["trend"]) == 12 and state["trend"][-1]["week"] == "2026-W44"
    assert [t["week"] for t in state["trend"]] == sorted(trend)
    two_back, last = trend["2026-W42"], trend["2026-W43"]
    assert two_back["backfilled"] and two_back["rates"]["O1_LANGUAGE"] == 1.0
    assert "O3_CORRECTIONS" not in two_back["rates"]          # the log did not cover that week
    assert last["rates"]["O3_CORRECTIONS"] == 1.0              # covered, and w2 was corrected
    assert last["repeat_rate"] == 1.0 and two_back["repeat_rate"] is None   # its one correction repeated
    assert not ({"O4_GOAL", "O5_TOOLS"} & set(last["rates"]))  # the judge is not backfilled
    assert trend["2026-W40"]["metrics"]["turns"] == 0          # an empty week is still recorded
    assert len(calls) == 1
    run()
    assert len(calls) == 1                                     # nothing left to backfill


def test_weeks_counted_by_an_older_rule_are_counted_again_once(tmp_path):
    """Their judge rates stay; a week whose sessions are gone keeps what it said; a count
    that failed is tried again by the next run."""
    past = {"w2": _good()}
    for m in past["w2"]["messages"]:
        m["created_at"] = _at(4)           # 2026-W43
    spath, calls = tmp_path / "state.json", []
    old = [{"week": "2026-W42", "at": "a", "rates": {"O1_LANGUAGE": 0.7}, "metrics": {"turns": 90}},
           {"week": "2026-W43", "at": "b", "rates": {"O1_LANGUAGE": 0.6, "O4_GOAL": 0.2}, "metrics": {"turns": 80},
            "judge_prompt_sha": "s"}]
    spath.write_text(json.dumps({"version": 3, "trend": old}))

    def run(history):
        return sq.run_session_quality(
            sampler=lambda since: {"sessions": {"now": _good()}}, scorer=_scorer(), corrections_reader=_reader([]),
            state_path=spath, now=NOW, history=history, cost_reader=lambda since: [])

    def fails(since, consume):
        raise OSError("locked")
    assert run(fails)["version"] == 3
    state = run(_history_of(past, calls))
    trend = {t["week"]: t for t in state["trend"]}
    assert state["version"] == 4 and trend["2026-W42"] == old[0]
    assert trend["2026-W43"]["rates"] == {"O1_LANGUAGE": 0.0, "O4_GOAL": 0.2}
    assert trend["2026-W43"]["metrics"]["turns"] == 1 and trend["2026-W43"]["judge_prompt_sha"] == "s"
    run(_history_of(past, calls))
    assert len(calls) == 1


def test_no_backfill_when_the_sampler_failed_or_none_is_injected(tmp_path):
    calls: list = []
    state = sq.run_session_quality(
        sampler=lambda since: {"sessions": {}, "sampler_error": "X: y"}, scorer=_scorer(),
        corrections_reader=_reader([]), state_path=tmp_path / "s.json", now=NOW,
        history=_history_of({"a": _good()}, calls))
    assert state["trend"] == []
    result, _, _ = _run(tmp_path, {"a": _good()})                # injected sampler only
    assert [t["week"] for t in result["trend"]] == ["2026-W44"]


def _ledger_db(tmp_path, rows):
    """A database whose usage ledger holds ``rows`` (dicts over usage_accounting._row)."""
    from core import usage_accounting as ua
    from database.sqlite import SQLiteDatabase
    from tests.usage_rows import put_usage_rows
    db = SQLiteDatabase(str(tmp_path / "t.db"))
    asyncio.run(db.initialize())
    put_usage_rows(db, [ua._row(
        surface=r.get("surface", "chat"), model=r.get("model", "us.anthropic.claude-opus-5-5"),
        tokens={"input": 1, "output": 1, "cache_read": 0, "cache_write": 0}, cost=r["cost"],
        cost_source="cli", dedup_key=r["key"], at_utc=r["at"], machine=r.get("machine", "host"),
        session_id=r.get("sid", "a")) for r in rows])
    return db


def _utc(local: str) -> str:
    return datetime.fromisoformat(local).astimezone().astimezone(timezone.utc).isoformat(timespec="seconds")


def test_a_turn_is_one_cli_result_with_all_its_models(tmp_path):
    """The ledger keeps one row per model of a CLI result; a turn's cost is their sum,
    once, at the turn's local time (a sub-agent on another model is part of the turn)."""
    db = _ledger_db(tmp_path, [
        {"key": "cli:n:a:1:1:us.anthropic.claude-opus-5-5", "at": _utc("2026-10-20T10:00:00"), "cost": 1.0},
        {"key": "cli:n:a:1:1:us.anthropic.claude-haiku-4-5", "at": _utc("2026-10-20T10:00:00"), "cost": 0.25},
        {"key": "cli:n:a:1:2:us.anthropic.claude-opus-5-5", "at": _utc("2026-10-20T11:00:00"), "cost": 2.0},
    ])
    got = asyncio.run(db.turn_cost_rows("2026-10-19T00:00:00"))
    assert got == [("a", "2026-10-20T10:00:00", 1.25), ("a", "2026-10-20T11:00:00", 2.0)]
    assert sq._turn_costs(got, "2026-10-19T00:00:00", None) == [1.25, 2.0]
    assert sq._turn_costs(got, "2026-10-19T00:00:00", None, {"a"}) == [1.25, 2.0]
    assert sq._turn_costs(got, "2026-10-19T00:00:00", None, {"mine"}) == []   # a Bot's turns: not the person's


def test_the_turn_rows_are_this_hosts_chat_turns_in_the_window(tmp_path):
    """Before the window, another machine (a Hive's sessions are not this host's), a job,
    or a row with no cost: none is a turn the weekly scoring counts."""
    db = _ledger_db(tmp_path, [
        {"key": "cli:n:a:1:1:m", "at": _utc("2026-10-18T10:00:00"), "cost": 9.0},
        {"key": "hive:h:1", "at": _utc("2026-10-20T10:00:00"), "cost": 9.0, "machine": "xg-hive"},
        {"key": "clijson:j:m", "at": _utc("2026-10-20T10:00:00"), "cost": 9.0, "surface": "job"},
        {"key": "cli:n:a:1:2:m", "at": _utc("2026-10-20T10:00:00"), "cost": None},
        {"key": "cli:n:c:2:1:m", "at": _utc("2026-10-21T10:00:00"), "cost": 0.7, "surface": "channel", "sid": "c"},
    ])
    got = asyncio.run(db.turn_cost_rows("2026-10-19T00:00:00"))
    assert got == [("c", "2026-10-21T10:00:00", 0.7)]
    assert asyncio.run(db.turn_cost_rows("2999-01-01T00:00:00")) == []


def test_turn_costs_keep_the_window_and_drop_free_turns():
    rows = [("a", "2026-10-18T23:59:59", 5.0), ("a", "2026-10-19T00:00:00", 1.0),
            ("b", "2026-10-20T00:00:00", 0.0), ("b", "2026-10-26T00:00:00", 3.0)]
    assert sq._turn_costs(rows, "2026-10-19T00:00:00", "2026-10-26T00:00:00") == [1.0]


def test_the_default_judge_is_asked_for_the_reason_in_the_users_language(tmp_path, monkeypatch):
    import core.session_scorer as ss

    prompts = []
    monkeypatch.setattr(ss, "default_judge_fn", lambda p: (prompts.append(p),
        {"goal_score": 0.2, "tool_score": 0.2, "dimension": "quality", "reason": "没交付"})[1])
    corr = [{"type": "user_correction", "session_id": "a", "ts": (NOW - timedelta(days=1)).timestamp()}]
    result = sq.run_session_quality(sampler=lambda since: {"sessions": {"a": _good()}},
                                    corrections_reader=_reader([*corr, {"type": "start", "ts": (NOW - timedelta(days=30)).timestamp()}]),
                                    state_path=tmp_path / "s.json", now=NOW)
    assert "in Chinese" in prompts[0]
    assert result["low_details"][0]["reason"] == "没交付"


def test_backfilled_weeks_land_in_week_order_before_an_existing_run(tmp_path):
    prior = {"trend": [{"week": "2026-W43", "rates": {"O1_LANGUAGE": 0.5}}]}
    spath = tmp_path / "s.json"
    spath.write_text(json.dumps(prior))
    state = sq.run_session_quality(
        sampler=lambda since: {"sessions": {"a": _good()}}, scorer=_scorer(),
        corrections_reader=_reader([]), state_path=spath, now=NOW,
        history=_history_of({}, []), cost_reader=lambda since: [])
    weeks = [t["week"] for t in state["trend"]]
    assert weeks == sorted(weeks) and weeks[-2:] == ["2026-W43", "2026-W44"]
    assert state["trend"][-2]["rates"] == {"O1_LANGUAGE": 0.5}   # a real run is never overwritten


def test_this_weeks_entry_is_labelled_in_local_time(tmp_path, monkeypatch):
    """The backfill names weeks in local time; this run's entry must too, or near a
    week boundary it lands on the wrong week."""
    import time as _time
    monkeypatch.setenv("TZ", "America/Los_Angeles")
    _time.tzset()
    try:
        sunday_evening_la = datetime(2026, 11, 2, 3, tzinfo=timezone.utc)  # Sun 1 Nov 19:00 in LA
        state = sq.run_session_quality(
            sampler=lambda since: {"sessions": {}}, scorer=_scorer(),
            corrections_reader=_reader([]), state_path=tmp_path / "s.json",
            now=sunday_evening_la, history=_history_of({}, []), cost_reader=lambda s: [])
        assert state["trend"][-1]["week"] == "2026-W44"   # UTC would say W45
    finally:
        monkeypatch.delenv("TZ")
        _time.tzset()


def test_o3_and_the_repeat_rate_come_from_the_reviews_corrections(tmp_path):
    """D12 / I9: who corrected the agent is what the after-session review recorded; the
    repeat rate counts only corrections whose ``repeats`` declaration resolved."""
    corrections = [{"type": "user_correction", "session_id": "a", "ts": NOW.timestamp(), "repeats": True},
                   {"type": "user_correction", "session_id": "a", "ts": NOW.timestamp()},
                   {"type": "user_correction", "session_id": "b", "ts": NOW.timestamp()},
                   {"type": "user_correction", "session_id": "b",
                    "ts": (NOW - timedelta(days=9)).timestamp(), "repeats": True}]   # last week
    result, _, _ = _run(tmp_path, {"a": _good(), "b": _good(), "c": _good()}, corrections=corrections)
    o3 = result["checks"]["O3_CORRECTIONS"]
    assert (o3["checked"], o3["failed"]) == (3, 2)
    assert result["repeat_corrections"] == {"corrections": 3, "repeats": 1, "rate": 0.333}
    assert result["trend"][-1]["repeat_rate"] == 0.333


def test_a_window_the_record_does_not_cover_has_no_o3(tmp_path):
    """No review recorded before the window: O3 is unknown, not "nobody corrected"."""
    state = sq.run_session_quality(sampler=lambda since: {"sessions": {"a": _good()}}, scorer=_scorer(),
                                   corrections_reader=_reader([]), state_path=tmp_path / "s.json", now=NOW)
    assert state["checks"]["O3_CORRECTIONS"]["checked"] == 0
    assert state["repeat_corrections"] is None
    assert "O3_CORRECTIONS" not in state["trend"][-1]["rates"]

