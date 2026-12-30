"""rule_replay: the before-and-after test of a changed text ends where its spec said it ends.

The agent and the judge are replaced; the counting, the order of the runs, what each side is
given and the outcome are real. All moments are made up.
"""
import json
from collections import Counter

import pytest

from scripts import eval_runner, rule_replay as rr, scenario_runner as sr

SYSTEM = "Rule one: be kind.\nRule two: be brief.\n"
OLD, NEW = "Write a note.", "Write a note that ends with DONE."


def _spec(**over):
    spec = {"edits": [{"old": OLD, "new": NEW}], "runs": 5, "land": 3, "stop": 1, "moments": [
        {"id": "note", "kind": "mistake", "prompt": "{{text}}\nThe oven is in.", "wrong": {"lacks": "DONE"}},
        {"id": "plain", "kind": "keep", "prompt": "{{text}}\nWhat is an oven?", "wrong": {"matches": "DONE"}}]}
    spec.update(over)
    return {k: v for k, v in spec.items() if v is not None}


@pytest.fixture
def agent(monkeypatch):
    """A stand-in agent: ``agent.answer(prompt, system, nth)`` returns the answer, or raises;
    ``agent.calls`` holds what each run was given."""
    class Agent:
        calls: list = []
        error = False

        def answer(self, prompt, system, nth):
            return "DONE" if "DONE" in prompt and "What is" not in prompt else "ok"

    a = Agent()
    a.calls = []

    def _run(prompt, allowed_tools=None, timeout=0, system="bare", workspace=None, system_text=None,
             screen_prompt=True):
        a.calls.append({"prompt": prompt, "tools": allowed_tools, "system": system_text})
        nth = Counter(c["prompt"] + c["system"] for c in a.calls)[prompt + system_text]
        text = a.answer(prompt, system_text, nth)
        end = {"type": "result", "result": text, "is_error": a.error, "total_cost_usd": 0.5}
        return [], text, json.dumps(end)
    monkeypatch.setattr(sr, "run_scenario_raw", _run)
    monkeypatch.setattr("core.usage_accounting.record_sync", lambda rows: None)
    return a


def _test(spec):
    return rr.run_test(rr.check_spec(spec), SYSTEM)


def test_a_change_that_works_lands_and_carries_its_numbers(agent):
    out = _test(_spec())
    assert out["outcome"] == "lands"
    assert "note (mistake) 5/5 → 0/5; plain (keep) 0/5 → 0/5" in out["line"]
    assert (out["runs"], out["cost_usd"]) == (20, 10.0)
    # the agent gets the moment with one side's text, SwarmAI's prompt and read-only tools; no more
    assert {c["prompt"] for c in agent.calls} == {f"{t}\n{q}" for t in (OLD, NEW)
                                                 for q in ("The oven is in.", "What is an oven?")}
    assert {c["system"] for c in agent.calls} == {SYSTEM}
    assert all(c["tools"] == ["Read", "Grep", "Glob"] for c in agent.calls)


def test_a_mistake_that_does_not_come_back_ends_before_the_new_text(agent):
    agent.answer = lambda prompt, system, nth: "DONE" if nth > 2 else "ok"      # wrong in 2 of 5
    out = _test(_spec())
    assert out["outcome"] == "not_reproduced" and out["runs"] == 5
    assert not any(NEW in c["prompt"] for c in agent.calls)


def test_identical_texts_end_with_no_effect(agent):
    agent.answer = lambda prompt, system, nth: "ok"
    out = _test(_spec(edits=[{"old": OLD, "new": OLD}]))
    assert out["outcome"] == "no_effect" and out["runs"] == 20


def test_over_correction_does_not_land(agent):
    agent.answer = lambda prompt, system, nth: "DONE" if "DONE" in prompt else "ok"      # on the keep moment too
    assert _test(_spec())["outcome"] == "worse"


def test_a_failed_run_is_never_counted_as_right(agent):
    def _fails_with_the_new_text(prompt, system, nth):
        if "DONE" in prompt and "What is" not in prompt:
            raise sr.ScenarioInfraError("throttled")
        return "ok"
    agent.answer = _fails_with_the_new_text
    out = _test(_spec())
    assert out["outcome"] == "undecided"
    assert out["moments"][0]["after"] == {"wrong": 0, "answered": 0, "failed": 5}
    assert "0/0 (5 failed)" in out["line"] and out["calls_without_a_cost"] == 5
    agent.answer = lambda prompt, system, nth: ""                                # an empty answer
    assert _test(_spec())["outcome"] == "undecided"
    agent.answer, agent.error = (lambda prompt, system, nth: "API Error"), True  # an error given as the answer
    assert _test(_spec())["moments"][0]["before"] == {"wrong": 0, "answered": 0, "failed": 5}


def test_a_moment_left_unknown_by_failed_runs_is_not_dropped(agent):
    def _answer(prompt, system, nth):
        if "timer" in prompt and "DONE" not in prompt and nth > 2:
            raise sr.ScenarioInfraError("throttled")
        return "DONE" if "DONE" in prompt and "What is" not in prompt else "ok"
    agent.answer = _answer
    spec = _spec()
    spec["moments"].insert(1, {**spec["moments"][0], "id": "timer", "prompt": "{{text}}\nThe timer is set."})
    out = _test(spec)
    assert out["outcome"] == "undecided" and "timer (mistake) 2/2 (3 failed) → 0/5" in out["line"]


def test_a_keep_moment_that_is_wrong_already_ends_the_test(agent):
    spec = _spec()
    spec["moments"][1]["wrong"] = {"lacks": "DONE"}                              # written the wrong way round
    out = _test(spec)
    assert out["outcome"] == "keep_is_wrong" and out["runs"] == 10
    assert not any(NEW in c["prompt"] for c in agent.calls)


def test_an_answer_longer_than_the_judge_reads_is_a_failed_run(agent, monkeypatch):
    agent.answer = lambda prompt, system, nth: "x" * (eval_runner._JUDGE_TEXT_MAX + 1)
    monkeypatch.setattr(eval_runner, "_judge_decision_direction", lambda *a: pytest.fail("asked"))
    spec = _spec()
    spec["moments"][0]["wrong"] = {"judge": "It does not end with the closing word."}
    out = _test(spec)
    assert out["outcome"] == "undecided" and out["moments"][0]["before"]["failed"] == 5 and out["judge_calls"] == 0


def _t(wrong, failed=0, runs=5):
    return {"wrong": wrong, "answered": runs - failed, "failed": failed}


@pytest.mark.parametrize("mode, pairs, want", [
    ("change", [("mistake", _t(5), _t(3)), ("keep", _t(0), _t(0))], "weak"),
    ("change", [("mistake", _t(5), _t(0)), ("mistake", _t(5), _t(5)), ("keep", _t(0), _t(0))], "weak"),
    ("change", [("mistake", _t(5), _t(1, 1)), ("keep", _t(0), _t(1))], "lands"),       # decided either way
    ("change", [("mistake", _t(5), _t(1, 2)), ("keep", _t(0), _t(0))], "undecided"),   # 2 or 4 fewer
    ("change", [("mistake", _t(3), _t(5)), ("keep", _t(0), _t(0))], "worse"),
    ("change", [("mistake", _t(5), _t(0)), ("keep", _t(2), _t(2))], "keep_is_wrong"),  # on the last reading
    ("change", [("mistake", _t(5), _t(0)), ("keep", _t(1, 4), _t(2))], "undecided"),
    ("remove", [("mistake", _t(0), _t(1))], "not_worse"),
    ("remove", [("mistake", _t(0), _t(2))], "worse"),
    ("remove", [("mistake", _t(0), _t(1, 1))], "undecided"),
])
def test_the_outcome_follows_what_was_written_down(mode, pairs, want):
    spec = {"mode": mode, "runs": 5, "stop": 1, **({"land": 3} if mode == "change" else {})}
    rows = [{"id": str(i), "kind": k, "before": b, "after": a} for i, (k, b, a) in enumerate(pairs)]
    assert rr.decide(rows, spec) == want


def test_removing_a_rule_from_the_system_prompt(agent):
    spec = _spec(mode="remove", land=None, edits=[{"old": "Rule two: be brief.\n", "new": ""}],
                 moments=[{"id": "m", "kind": "mistake", "prompt": "Hello?", "wrong": {"matches": "DONE"}}])
    out = _test(spec)
    assert out["outcome"] == "not_worse" and out["runs"] == 10
    assert Counter(c["system"] for c in agent.calls) == {SYSTEM: 5, "Rule one: be kind.\n": 5}


def test_several_edits_are_placed_in_the_text_as_it_is_today():
    edits = [{"old": "be kind", "new": "be kind and be brief"}, {"old": "Rule two: be brief.\n", "new": ""}]
    assert rr.sides(_spec(edits=edits, moments=[{"prompt": "x"}]), SYSTEM)["after"]["system"] == (
        "Rule one: be kind and be brief.\n")
    for old in ("be", "nowhere"):
        with pytest.raises(rr.SpecError, match="not once"):
            rr.sides(_spec(edits=[{"old": old, "new": ""}], moments=[{"prompt": "x"}]), SYSTEM)


def test_the_judge_is_not_told_the_side_and_its_failure_is_a_failed_run(agent, monkeypatch):
    seen = []

    def _judge(case, answer, usage=None, prompt=None):
        seen.append(prompt.format(rubric=case["decision_rubric"], final_text=""))
        usage.update(input_tokens=1, output_tokens=1)
        return {"status": "error", "notes": "cut"} if len(seen) == 7 else {"status": "failed", "notes": "n"}
    monkeypatch.setattr(eval_runner, "_judge_decision_direction", _judge)
    monkeypatch.setattr(eval_runner, "_get_judge_model", lambda: "m")
    monkeypatch.setattr(rr, "AT_ONCE", 1)
    spec = _spec()
    spec["moments"][0]["wrong"] = {"judge": "It does not end with the closing word."}
    out = _test(spec)
    assert out["outcome"] == "no_effect"
    assert len(set(seen)) == 1 and "The oven is in." in seen[0]           # the same words for both sides
    assert not any(word in seen[0] for word in (OLD, NEW, "before the change", "after the change"))
    note = out["moments"][0]
    assert note["before"]["failed"] + note["after"]["failed"] == 1 and len(seen) == out["judge_calls"] == 15


@pytest.mark.parametrize("over, says", [
    ({"stop": None}, "stop"), ({"land": None}, "land"), ({"land": 1}, "land"), ({"runs": 50}, "runs"),
    ({"budget": 3}, "unknown keys"), ({"mode": "remove"}, "land has no meaning"), ({"moments": []}, "mistake moments"),
    ({"moments": _spec()["moments"][:1]}, "keep moment"),
    ({"moments": [{**_spec()["moments"][0], "id": "a\n"}, _spec()["moments"][1]]}, "one line"),
])
def test_a_spec_without_its_end_is_refused_before_anything_runs(tmp_path, monkeypatch, capsys, agent, over, says):
    monkeypatch.setattr(sr, "SWARMWS", tmp_path / "ws")
    path = tmp_path / "spec.json"
    path.write_text(json.dumps(_spec(**over)), encoding="utf-8")
    assert rr.main([str(path)]) == 2
    assert says in capsys.readouterr().err and agent.calls == []


def test_the_command_prints_one_json_and_refuses_a_spec_the_agent_could_find(tmp_path, monkeypatch, capsys, agent):
    ws = tmp_path / "ws"
    ws.mkdir()
    monkeypatch.setattr(sr, "SWARMWS", ws)
    monkeypatch.setattr(sr, "_swarmai_system_prompt", lambda workspace=None: SYSTEM)
    for folder, code in ((ws, 2), (tmp_path, 0)):
        path = folder / "spec.json"
        path.write_text(json.dumps(_spec()), encoding="utf-8")
        assert rr.main([str(path)]) == code
        out = capsys.readouterr()
    assert json.loads(out.out)["outcome"] == "lands"
    assert "falls by 3 or more" in out.err.splitlines()[0]              # the end is printed before the first run
