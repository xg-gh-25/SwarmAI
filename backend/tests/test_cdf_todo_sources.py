"""Who may produce a ``todo`` unit (design docs/design/2026-11-30-cdf-gaps-out-of-ddd.md
§2.2, §2.4, §6): the run's agent in its REFLECT report (``open_work``, at most two), a
person's answer in a run, and the session review on a worker Hive (at most two per
session, each citing what the agent itself said). The session review on the host
produces none. A Hive's todo comes back through ``hive_lessons`` only from S3 or S7.
"""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from tests.test_cdf_s7_review import _cli_transcript, _conversation, model  # noqa: F401
from tests.test_cdf_todo_contract import todo
from tests.test_cdf_todo_writer import _todos, main_loop  # noqa: F401 -- fixture
from tests.test_cdf_v2_e2e import SESSION, _drain, cdf_env  # noqa: F401 -- the fixture

BACKEND = Path(__file__).resolve().parent.parent
DID = "so_" + "d" * 12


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

    def run(resume, cwd, prompt, schema, *, fork, model):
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


def test_the_host_review_records_no_todo(cdf_env, tmp_path, monkeypatch, model) -> None:
    from core.ingestion.sources import s7_review
    monkeypatch.setattr("core.app_role.is_worker", lambda: False)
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


def test_the_worker_review_records_two_todos_of_its_own_words(cdf_env, tmp_path, monkeypatch, model) -> None:
    from core.ingestion.sources import s7_review
    monkeypatch.setattr("core.app_role.is_worker", lambda: True)
    assert "todo" in s7_review.allowed_kinds()
    assert "todo_units" in s7_review.review_schema()["properties"]
    sdk = _cli_transcript(tmp_path, monkeypatch)
    users = _conversation(cdf_env)
    units = [todo(title="Said by the person only", evidence=[f"event:{users[0]}"]),
             todo(title="First later", evidence=["r1"]),
             todo(title="Second later", evidence=["r1", f"event:{users[2]}"]),
             todo(title="Third later", evidence=["r1"])]
    out = s7_review.review_session(SESSION, sdk_session_id=sdk, watermark=None,
                                   runner=_todo_runner(units))
    assert [p["title"] for p in _s7_inbox()] == ["First later", "Second later"]
    assert out["units"] == 2 and out["invalid"] == 2
    from core.ingestion.store import connect_ro
    conn = connect_ro()
    try:
        reasons = [i["reason"] for r in conn.execute(
            "SELECT invalid_units FROM extraction_attempts WHERE source='S7'")
            for i in json.loads(r[0] or "[]")]
    finally:
        conn.close()
    assert sorted(reasons) == ["todo_cap", "todo_without_own_words"]
    # a later review of the same session counts what the earlier ones recorded
    again = s7_review.review_session(SESSION, sdk_session_id=sdk, watermark=None,
                                     runner=_todo_runner([todo(title="Fourth later", evidence=["r1"])]))
    assert again["units"] == 0 and len(_s7_inbox()) == 2


def test_the_hive_takes_a_todo_from_a_run_or_a_review_only(cdf_env) -> None:
    from core import hive_lessons
    assert hive_lessons.KINDS == ("cognition", "todo")
    lessons = [{"source": "S3", "unit": todo(title="From the run")},
               {"source": "S7", "unit": todo(title="From the review")},
               {"source": "S2", "unit": todo(title="From the session pass")},
               {"unit": todo(title="No source")},
               {"source": "S7", "unit": {"kind": "gap", "gap_kind": "risk", "scope": "project:P",
                                         "title": "An older Hive's gap", "what": "w",
                                         "proposed_next": "n", "evidence": ["event:x"]}}]
    out = hive_lessons.ingest(DID, "P", lessons, set())
    assert len(out["taken"]) == 2 and out["skipped"] == 3


def test_a_hive_todo_becomes_one_todo_however_often_it_is_settled(cdf_env, main_loop) -> None:
    from core import hive_lessons
    # the run's todo and the review's todo of one session say the same: the run's is kept
    lessons = [{"source": "S7", "unit": todo(what="The review's account of it.")},
               {"source": "S3", "unit": todo(what="The run's account of it.")}]
    first = hive_lessons.ingest(DID, "P", lessons, set())
    assert len(first["candidates"]) == 2
    _drain(cdf_env)
    lost = hive_lessons.ingest(DID, "P", lessons, set())       # the record lost its digests
    assert lost["candidates"] == first["candidates"]
    _drain(cdf_env)
    rows = _todos(cdf_env)
    assert len(rows) == 1 and "The run's account of it." in rows[0]["description"]
    assert f"Hive dispatch {DID}" in rows[0]["description"]
    assert json.loads(rows[0]["linked_context"])["dispatch_id"] == DID


def test_the_hive_gives_its_todos_back(tmp_path, monkeypatch) -> None:
    """Worker side: a todo stays in the inbox and is collected for the host."""
    from core import hive_lessons
    from tests.test_hive_lessons import SID, _inbox
    monkeypatch.setenv("SWARM_DATA_DIR", str(tmp_path))
    _inbox([("S7", SID, "main", todo(title="Left for later"))])
    assert [x["unit"]["title"] for x in hive_lessons.collect(SID)["lessons"]] == ["Left for later"]
