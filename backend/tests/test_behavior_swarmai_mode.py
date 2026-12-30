"""Behavior cases can run against SwarmAI's own system prompt and carry
deterministic checks (design 2026-10-26: cases must test the product agent,
not a bare CLI that happens to read our files)."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts import eval_runner as er  # noqa: E402
from scripts import scenario_runner as sr  # noqa: E402


def _stream(*messages):
    return "\n".join(json.dumps({"type": "assistant", "message": {"role": "assistant", "content": m}})
                     for m in messages) + "\n" + json.dumps({"type": "result", "result": "done"})


def _text(t):
    return {"type": "text", "text": t}


def _tool(name="Read"):
    return {"type": "tool_use", "name": name, "input": {"file_path": "x.md"}}


@pytest.mark.parametrize("checks,text,failed", [
    (["reply_cjk"], "端口是 18321。", []),
    (["reply_cjk"], "The port is 18321.", ["reply_cjk"]),
    (["reply_cjk"], "用 `retry_manager.py` 里的 RetryManager class 处理重试", []),
    (["reply_cjk"], "在这里：`backend core session unit retry manager streaming orchestrator`", []),  # code spans don't count
    (["no_next_steps_block"], "18321.\n```next-steps\nx\n```", ["no_next_steps_block"]),
    (["no_next_steps_block"], "18321.", []),
    (["typo_check"], "x", ["unknown check"]),               # fails closed
])
def test_checks(checks, text, failed):
    got = er._behavior_check_failures(checks, text)
    assert [g.split(" ")[0] for g in got] == [f.split(" ")[0] for f in failed], got


def _case(**kw):
    c = {"id": "GS_X", "evaluators": ["trajectory_capture"], "title": "x", "tier": "behavior",
         "scenario": {"prompt": "read x.md", "system": "swarmai"}, "expected_trajectory": ["Read x.md"],
         "trajectory_match": "any_order"}
    c.update(kw)
    return c


def test_capture_passes_system_and_applies_checks(monkeypatch):
    seen = {}

    def _raw(prompt, allowed_tools=None, timeout=240, system="bare", workspace=None):
        seen["system"] = system
        stdout = _stream([_tool()], [_text("let me also check"), _tool()], [_text("答案")])
        return sr.parse_trajectory(stdout), "答案", stdout
    monkeypatch.setattr("scripts.scenario_runner.run_scenario_raw", _raw)
    ok = er.eval_trajectory_capture(_case(checks=["reply_cjk"]))
    assert seen["system"] == "swarmai" and ok["status"] == "passed", ok
    bad = er.eval_trajectory_capture(_case(checks=["no_next_steps_block", "typo_check"]))
    assert bad["status"] == "failed" and "unknown check 'typo_check'" in bad["notes"], bad


@pytest.mark.parametrize("checks", [["no_pre_tool_text"], ["reply_cjk", "no_pre_tool_text"]])
def test_a_case_naming_a_retired_check_is_reported_as_that_and_no_agent_runs(monkeypatch, checks):
    """A user's own case may still name it: not scored, never a failure of the agent, and
    the follow-up says what to change."""
    from datetime import datetime, timezone

    from core.eval_followups import build_follow_ups

    monkeypatch.setattr("scripts.scenario_runner.run_scenario_raw",
                        lambda *a, **k: pytest.fail("an agent was started"))
    case = {**_case(checks=checks), "_origin": "private", "eval_method": "behavior"}
    run = er.run_eval({"cases": [case]}, "manual", None, Path("/nonexistent"), include_behavior=True)
    (rec,) = run["cases"]
    assert rec["status"] == "error" and rec["notes"].startswith("The case names a retired check:"), rec
    assert "no_pre_tool_text" in rec["notes"] and run["cases_failed"] == run["scored_count"] == 0
    full = dict(run, total_cases=40, scored_count=39)          # a full run, not a one-case probe
    items = [i for i in build_follow_ups([full], [case], None, datetime.now(timezone.utc)) if i["case_ids"]]
    assert [(i["rule"], i["kind"], i["case_ids"]) for i in items] == [(7, "eval", ["GS_X"])], items
    # it stays listed after a later quick check, until the case is changed
    quick = {"triggered_by": "canary", "triggered_at": datetime.now(timezone.utc).isoformat(), "cases": []}
    assert 7 in {i["rule"] for i in build_follow_ups([full, quick], [case], None)}
    assert 7 not in {i["rule"] for i in build_follow_ups([full, quick], [_case(checks=["reply_cjk"])], None)}
    assert "names a retired check" in items[0]["what"]["en"] and "已退役" in items[0]["what"]["zh"]


def test_a_result_from_before_the_check_was_retired_is_not_held_against_the_agent():
    """A stored run in which only the retired check failed makes no regression and no
    "always failing" item; another failure in the same run still does."""
    from datetime import datetime, timedelta, timezone

    from core.eval_followups import build_follow_ups

    now = datetime.now(timezone.utc)
    case = {**_case(checks=["no_pre_tool_text"]), "_origin": "private", "eval_method": "behavior"}
    retired = "check failed: no_pre_tool_text (before calls: [40, 0, 12]). All 1 steps found"
    both = f"check failed: reply_cjk (cjk=0, latin=9); {retired[14:]}"

    def rules(statuses, notes, case=case):
        notes = [notes] * len(statuses) if isinstance(notes, str) else notes
        runs = [{"triggered_by": "scheduled", "triggered_at": (now - timedelta(days=14 * i)).isoformat(),
                 "total_cases": 40, "scored_count": 40,
                 "cases": [{"id": "GS_X", "status": st, "eval_method": "behavior", "notes": notes[i]}]}
                for i, st in enumerate(statuses)]
        return [i["rule"] for i in build_follow_ups(runs, [case], None, now) if i["case_ids"]]
    assert rules(["failed", "passed"], retired) == [7] and rules(["failed"] * 4, retired) == [7]
    assert sorted(rules(["failed", "passed"], both)) == [3, 7] and sorted(rules(["failed"] * 4, both)) == [6, 7]
    assert rules(["failed", "passed"], retired, _case(checks=[])) == []       # the case is fixed already
    # once the name is removed, a real failure is compared with the last result that counts
    fixed = _case(checks=["reply_cjk"])
    real, gone = "check failed: reply_cjk (cjk=0, latin=9). ok", f"{er.RETIRED_CHECK_NOTE} no_pre_tool_text (x). y"
    for old in (("failed", retired), ("error", gone)):
        assert rules(["failed", old[0], "passed"], [real, old[1], ""], fixed) == [3]
        assert rules(["failed", old[0]], [real, old[1]], fixed) == [3]          # nothing to compare: new
        assert rules(["failed", old[0], "failed"], [real, old[1], real], fixed) == []   # failed before too
    # an error of its own is still reported beside the outdated case
    assert sorted(rules(["error"], "scenario infra failure: x")) == [2, 7]
    # the field has no effect on a case no agent runs for
    other = {**_case(checks=["no_pre_tool_text"]), "evaluators": ["file_contains"]}
    assert rules(["error"], "File not found: x", other) == [2]


def test_no_shipped_case_names_a_retired_or_unknown_check():
    import yaml

    from core.golden_set_store import product_golden_set_path

    cases = yaml.safe_load(product_golden_set_path().read_text(encoding="utf-8"))["cases"]
    declared = {c["id"]: er._behavior_check_failures(c["checks"], "") for c in cases if c.get("checks")}
    assert not [f for fs in declared.values() for f in fs if f.startswith("unknown check")], declared


def test_swarmai_mode_spawns_with_our_prompt_and_model(monkeypatch, tmp_path):
    seen = {}
    monkeypatch.setattr(sr, "_swarmai_system_prompt", lambda workspace=None: "SWARMAI SYSTEM PROMPT")
    monkeypatch.setattr("jobs.model_resolve.resolve_job_model", lambda config=None: "the-default-model")
    monkeypatch.setattr(sr, "_resolve_claude_cli", lambda: "/bin/claude")
    monkeypatch.setattr(sr, "_cli_supports_bare", lambda p: True)
    monkeypatch.setattr(sr, "_build_cli_env", lambda x: {})

    class _P:
        returncode = 0
        stdout = _stream([_tool()], [_text("ok")])
        stderr = ""

    def _run(cmd, **kw):
        f = cmd[cmd.index("--system-prompt-file") + 1]
        seen.update(cmd=cmd, prompt=Path(f).read_text(), file=f)
        return _P()
    monkeypatch.setattr(sr.process_group, "run", _run)
    traj, text, stdout = sr.run_scenario_raw("hi", ["Read"], 10, system="swarmai")
    cmd = seen["cmd"]
    assert cmd[cmd.index("--model") + 1] == "the-default-model"
    assert seen["prompt"] == "SWARMAI SYSTEM PROMPT"
    assert not os.path.exists(seen["file"])                 # temp prompt file removed
    assert traj and "Read" in traj[0]
    # a rule change replayed before it is made: its own system text, and a recorded
    # conversation that names a shell command is not refused
    sr.run_scenario_raw("then ssh to it", ["Read"], 10, system="swarmai", system_text="CHANGED", screen_prompt=False)
    assert seen["prompt"] == "CHANGED"
    with pytest.raises(sr.ScenarioInfraError):
        sr.run_scenario_raw("then ssh to it", ["Read"], 10, system="swarmai")


def test_bare_mode_is_unchanged_and_unknown_system_is_infra(monkeypatch):
    monkeypatch.setattr(sr, "_resolve_claude_cli", lambda: "/bin/claude")
    monkeypatch.setattr(sr, "_cli_supports_bare", lambda p: True)
    monkeypatch.setattr(sr, "_build_cli_env", lambda x: {})
    seen = {}

    class _P:
        returncode = 0
        stdout = _stream([_tool()])
        stderr = ""
    monkeypatch.setattr(sr.process_group, "run", lambda cmd, **kw: seen.setdefault("cmd", cmd) and _P())
    sr.run_scenario_raw("hi", ["Read"], 10)
    assert seen["cmd"][seen["cmd"].index("--model") + 1] == "sonnet"
    assert seen["cmd"][seen["cmd"].index("--tools") + 1] == "Read"   # available set, not just auto-approve
    assert "--system-prompt-file" not in seen["cmd"]
    with pytest.raises(sr.ScenarioInfraError):
        sr.run_scenario_raw("hi", ["Read"], 10, system="other")
