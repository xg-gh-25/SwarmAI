"""Who may produce a ``todo`` unit (design docs/design/2026-11-30-cdf-gaps-out-of-ddd.md
§2.2, §2.4, §6): the run's agent in its REFLECT report (``open_work``, at most two) and a
person's answer in a run. No session review produces one, on the host or on a worker
Hive, and a Hive's todo never comes back through ``hive_lessons``. The writer makes no
ToDo from any todo unit (``todo_off``, tests/test_cdf_todo_writer.py): a ToDo is made only
when the person asks for one (the person's rule, 2026-12-24).
"""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from tests.test_cdf_s7_review import _cli_transcript, _conversation, model  # noqa: F401
from tests.test_cdf_todo_contract import todo
from tests.test_cdf_v2_e2e import SESSION, _drain, cdf_env  # noqa: F401 -- the fixture

BACKEND = Path(__file__).resolve().parent.parent


def _event(**over):
    unit = {"kind": "event", "when": "2026-11-30", "scope": "project:P",
            "title": "Gaps left the DDD", "what": "Open work became ToDos.",
            "outcome": "IMPROVEMENT stops growing.", "evidence": ["run_event:e1"]}
    unit.update(over)
    return unit


def test_open_work_keeps_two_todos() -> None:
    from core.run_protocol import reflect
    assert reflect.SECTIONS == ("delivered", "decisions", "corrections", "practices", "open_work")
    report = {"delivered": [_event(closes=["cand-0123456789abcdef"])], "decisions": [],
              "corrections": [], "practices": [],
              "open_work": [todo(title=f"Work {i}") for i in range(3)],
              "gaps": [{"kind": "gap", "gap_kind": "risk", "scope": "project:P", "title": "t",
                        "what": "w", "proposed_next": "n", "evidence": ["run_event:e1"]}]}
    out = reflect.prepare_lenient(report, allowed_anchors={"run_event:e1"})
    assert [u["title"] for u in out["sections"]["open_work"]] == ["Work 0", "Work 1"]
    dropped = {(d["section"], d["index"]): d["reason"] for d in out["dropped"]}
    assert "at most 2" in dropped[("open_work", 2)]
    assert "open_work" in dropped[("gaps", None)] and "pitfall" in dropped[("gaps", None)]
    # the event is kept without closes, which is named
    [event] = out["sections"]["delivered"]
    assert "closes" not in event and "closes" in dropped[("delivered", 0)]
    # a todo is open_work only
    wrong = reflect.prepare_lenient({"practices": [todo()]}, allowed_anchors={"run_event:e1"})
    assert wrong["sections"]["practices"] == []
    # the strict form takes the five sections, open_work among them
    strict = reflect.prepare({k: v for k, v in report.items() if k != "gaps"} | {
        "delivered": [_event()], "open_work": [todo()]}, allowed_anchors={"run_event:e1"})
    assert len(strict["sections"]["open_work"]) == 1
    assert reflect.nothing_kept_warning(
        out, out["dropped"]) is None


def test_the_run_agent_is_told_about_open_work() -> None:
    from core.run_protocol import templates
    deliver = (BACKEND / "skills/s_autonomous-pipeline/stages/deliver.md").read_text(encoding="utf-8")
    next_step = (BACKEND / "core/run_protocol/next_step.py").read_text(encoding="utf-8")
    document = templates.template("reflect")["document"]
    assert "open_work" in document and "gaps" not in document
    assert "open_work" in deliver and "open_work" in next_step
    assert "gap" not in deliver.lower() and "closes" not in deliver
    assert "(Gap)" not in next_step and "gaps (" not in next_step
    for needle in ("push", "deploy", "at most two"):
        assert needle in deliver, needle


def test_s3_enqueues_the_open_work_todos(monkeypatch) -> None:
    from core.ingestion import api_v2
    from core.ingestion.sources import s3_run

    class Engine:
        run_id, project = "run_one", "P"
        contract = {"repo_roots": {}}
        store = SimpleNamespace(read_events=lambda: [])

        def projection(self):
            return {"landing": None}

        def read_reflect_report(self):
            return {"delivered": [], "decisions": [], "corrections": [], "practices": [],
                    "open_work": [todo()]}

    monkeypatch.setattr(s3_run, "_roots", lambda e: (("run_event:e1",), ("root:e1",)))
    calls = []
    monkeypatch.setattr(api_v2, "enqueue_stored", lambda *a, **k: calls.append(a) or "ok")
    monkeypatch.setattr(api_v2, "record_extraction_attempt", lambda *a, **k: None)
    assert s3_run.enqueue_report(Engine()) == ["ok"]
    assert calls[0][2].kind == "todo"
    assert "todo" in s3_run._ALLOWED and "gap" not in s3_run._ALLOWED
    assert not hasattr(s3_run, "_drop_closes_unless_landed")


def _todo_runner(units):
    from core.ingestion.sources import s7_review

    def run(resume, cwd, prompt, schema, *, model):
        if prompt.startswith(s7_review.RELATIONS_OPENING):
            return {"relations": []}, resume
        return {"todo_units": units}, "fork-1"
    return run


def _s7_inbox() -> list[dict]:
    from core.ingestion.store import connect_ro
    conn = connect_ro()
    try:
        return [json.loads(r[0]) for r in conn.execute(
            "SELECT payload FROM ingestion_inbox WHERE source_v2='S7' ORDER BY created_at, id")]
    finally:
        conn.close()


@pytest.mark.parametrize("worker", [False, True])
def test_no_review_records_a_todo(cdf_env, tmp_path, monkeypatch, model, worker) -> None:
    """The host's session review and a worker Hive's alike: no todo kind, no todo_units in
    the schema, and a todo the model gives anyway is invalid and queued nowhere."""
    from core.ingestion.sources import s7_review
    monkeypatch.setattr("core.app_role.is_worker", lambda: worker)
    assert "todo" not in s7_review.allowed_kinds()
    assert "todo_units" not in s7_review.review_schema()["properties"]
    prompt = s7_review.build_prompt(s7_review.allowed_kinds(), {"user_messages": 1}, "", "")
    assert "gap" not in prompt.lower()
    assert "pitfall" in prompt
    sdk = _cli_transcript(tmp_path, monkeypatch)
    _conversation(cdf_env)
    out = s7_review.review_session(SESSION, sdk_session_id=sdk, watermark=None,
                                   runner=_todo_runner([todo(evidence=["r1"])]))
    assert out["units"] == 0 and out["invalid"] == 1 and _s7_inbox() == []


def test_the_hive_gives_no_todo_back(tmp_path, monkeypatch) -> None:
    """Worker side: a todo an older Hive left in its inbox is not collected for the host;
    a cognition unit beside it is."""
    from core import hive_lessons
    from tests.test_hive_lessons import SID, _inbox, _pitfall
    monkeypatch.setenv("SWARM_DATA_DIR", str(tmp_path))
    _inbox([("S7", SID, "main", todo(title="Left for later")),
            ("S7", SID, "main", _pitfall("Kept lesson"))])
    assert [x["unit"]["kind"] for x in hive_lessons.collect(SID)["lessons"]] == ["cognition"]
