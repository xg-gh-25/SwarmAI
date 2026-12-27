"""Gaps left the DDD (design docs/design/2026-11-30-cdf-gaps-out-of-ddd.md §2.6, §6).

No source writes a ``gap kind:`` entry, the gap open/close code is gone, and no reader
shows gaps any more: Brain Hub's "what it learned", the Brain check, CDF health. The
texts every reader and extractor reads say the same.
"""
from __future__ import annotations

import importlib.util
import json
import re
from pathlib import Path
from types import SimpleNamespace

import pytest

from tests.test_cdf_todo_contract import todo
from tests.test_cdf_todo_writer import _todos, main_loop  # noqa: F401 -- fixture
from tests.test_cdf_v2_e2e import _drain, cdf_env  # noqa: F401 -- the fixture

BACKEND = Path(__file__).resolve().parent.parent
REPO = BACKEND.parent
DID = "so_" + "e" * 12


def _no_gap_entry(ws: Path) -> None:
    for path in [*ws.glob("Projects/*/2-understanding/*.md"), *ws.glob("Knowledge/Library/*.md")]:
        text = path.read_text(encoding="utf-8")
        assert "gap kind:" not in text and "## Open Gaps" not in text, path


def test_no_source_writes_a_gap_entry(cdf_env, main_loop, monkeypatch) -> None:
    """S3, S7 and S6 end to end: left-over work becomes no ToDo (the run's todo unit ends
    rejected ``todo_off``, a Hive's is not taken: the person's rule, 2026-12-24), a lasting
    weak point a pitfall, and nothing is written as a gap."""
    from core import hive_lessons
    from core.ingestion import api_v2
    from core.ingestion.sources import s3_run

    # S3: a run's report, with a legacy gaps section from before the change
    roots = []

    def register(anchor):
        root = api_v2.register_root("agent_document", f"run_x:{anchor}", anchor, "external")
        roots.append(root)
        return f"doc:{root}"

    evidence = [register("e1")]

    class Engine:
        run_id, project = "run_x", "P"
        contract = {"repo_roots": {}}
        store = SimpleNamespace(read_events=lambda: [])

        def projection(self):
            return {"landing": "landed"}

        def read_reflect_report(self):
            return {"delivered": [], "decisions": [], "practices": [],
                    "corrections": [{"kind": "cognition", "type": "pitfall", "scope": "project:P",
                                     "title": "The platform stops idle sessions",
                                     "what": "A session idle for 15 minutes is stopped by the platform.",
                                     "applicability": "When a session waits on a person.",
                                     "evidence": evidence}],
                    "open_work": [todo(evidence=evidence)],
                    "gaps": [{"kind": "gap", "gap_kind": "risk", "scope": "project:P", "title": "t",
                              "what": "w", "proposed_next": "n", "evidence": evidence}]}

    monkeypatch.setattr(s3_run, "_roots", lambda e: (tuple(evidence), tuple(roots)))
    s3_run.enqueue_report(Engine())
    # S6: a Hive's lessons, one of them a gap of an older Hive
    hive_lessons.ingest(DID, "P", [
        {"source": "S7", "unit": todo(title="Hive work left for later")},
        {"source": "S7", "unit": {"kind": "gap", "gap_kind": "debt", "scope": "project:P",
                                  "title": "Old Hive gap", "what": "w", "proposed_next": "n",
                                  "evidence": ["event:x"]}}], set())
    # a General Brain lesson: its document gets no Open Gaps heading
    from tests.test_hive_lessons import _pitfall
    hive_lessons.ingest(DID, "General", [{"source": "S7", "unit": _pitfall("World lesson", scope="world")}],
                        set())
    rows = _drain(cdf_env, run_lane=True)
    todo_rows = [r for r in rows if json.loads(r["claim_group"]).get("kind") == "todo"]
    assert [(r["state"], r["reason"]) for r in todo_rows] == [("rejected", "todo_off")], rows
    assert {r["state"] for r in rows if r not in todo_rows} == {"written"}, rows
    assert _todos(cdf_env) == []
    assert "The platform stops idle sessions" in (cdf_env["ddd"] / "IMPROVEMENT.md").read_text(encoding="utf-8")
    _no_gap_entry(cdf_env["workspace"])


def test_the_session_review_writes_no_gap(cdf_env, tmp_path, monkeypatch) -> None:
    """S7: the review's schema has no gap list, and a gap list in its answer is never read."""
    from core.ingestion.sources import s7_review
    from tests.test_cdf_s7_review import _cli_transcript, _conversation
    monkeypatch.setattr(s7_review, "session_model", lambda sid, sdk: "m")
    for worker in (False, True):
        monkeypatch.setattr("core.app_role.is_worker", lambda w=worker: w)
        assert "gap_units" not in s7_review.review_schema()["properties"]
    sdk = _cli_transcript(tmp_path, monkeypatch)
    users = _conversation(cdf_env)

    def run(resume, cwd, prompt, schema, **_):
        if prompt.startswith(s7_review.RELATIONS_OPENING):
            return {"relations": []}, resume
        return {"gap_units": [{"gap_kind": "risk", "scope": "project:P", "title": "A gap",
                               "what": "w", "proposed_next": "n", "evidence": [f"event:{users[0]}"]}]}, "f"

    out = s7_review.review_session("cdf-e2e-session", sdk_session_id=sdk, watermark=None, runner=run)
    assert out["units"] == 0
    _drain(cdf_env)
    _no_gap_entry(cdf_env["workspace"])


_REMOVED = ("close_declared", "open_gap_ids", "all_open_gaps", "is_open_gap", "is_closed_gap",
            "_drop_closes_unless_landed", "_close_declared_gaps", "override_closes", "GAPS_SHOWN",
            "GAP_LIST_TOP", "GAP_ID_RE", "GapUnit", "gap_kind", "proposed_next", '"open_gaps"')


def test_the_gap_close_code_is_gone() -> None:
    assert importlib.util.find_spec("core.ingestion.gaps") is None
    hits = []
    for path in [*BACKEND.glob("core/**/*.py"), *BACKEND.glob("routers/**/*.py"),
                 *BACKEND.glob("scripts/*.py")]:
        if path.name == "migrate_gaps_out_of_ddd.py":
            continue            # the migration reads the old shape on purpose
        if "brain_bootstrap" in path.parts:
            continue            # a new Brain's "no evidence yet" entries: no CDF gap (W11)
        text = path.read_text(encoding="utf-8")
        # entry_correction._written_line draws a gap the way the writer once did, to tell whether an
        # entry still in a document was edited since: it reads the old shape on purpose
        old_shape = {"gap_kind", "proposed_next"} if path.name == "entry_correction.py" else set()
        hits += [f"{path.relative_to(BACKEND)}: {name}" for name in _REMOVED if name in text and name not in old_shape]
    assert hits == []
    from core.ingestion import contracts_v2, overrides, worker
    assert "closes" not in contracts_v2.EventUnit.model_fields
    assert not hasattr(overrides.Checked(), "closes")
    assert not hasattr(worker, "_close_declared_gaps")


def test_maintenance_closes_no_gap_and_still_withdraws_ticked(cdf_env, monkeypatch) -> None:
    from core.ingestion import main_files, withdrawn
    from core.ingestion.api import connect_ro
    path = cdf_env["ddd"] / "IMPROVEMENT.md"
    path.write_text(path.read_text(encoding="utf-8").replace(
        "## What to Watch For\n",
        "## What to Watch For\n\n- [x] **Finished thing** It is done now. <!-- cand:cand-0aa.unit -->\n"
        "- [guideline] **Still in force** It holds. <!-- cand:cand-0bb.unit -->\n", 1), encoding="utf-8")
    assert main_files.withdraw_ticked(cdf_env["workspace"]) == 1
    text = path.read_text(encoding="utf-8")
    assert "Finished thing" not in text and "Still in force" in text
    conn = connect_ro()
    try:
        [record] = withdrawn.records(conn)
    finally:
        conn.close()
    assert record.status == "done"


def test_an_event_retires_only_its_own_sessions_events(cdf_env) -> None:
    """A CDF gap entry still in a file is no longer something an event closes."""
    from core.ingestion import overrides, relations_v2
    from core.ingestion.store import connect_rw
    path = cdf_env["ddd"] / "IMPROVEMENT.md"
    path.write_text(path.read_text(encoding="utf-8").replace(
        "## What to Watch For\n",
        "## What to Watch For\n\n- [guideline] **An old open gap** It is still open. "
        "**Applies when:** gap kind: risk <!-- cand:cand-0cc.unit -->\n", 1), encoding="utf-8")
    conn = connect_rw()
    conn.execute(
        "INSERT INTO ingestion_inbox(id,idem_key,source,source_ref,lane,payload,payload_schema,content_hash,"
        "envelope,project_snapshot,created_at,unit_kind,source_v2) VALUES('cand-0cc','k','S7','other','session',"
        "'{}','v2','h','{}','{}','2026-11-01T00:00:00+00:00','gap','S7')")
    conn.commit()
    entry = next(e for e in relations_v2.pool(cdf_env["workspace"], "P") if "An old open gap" in e.text)
    checked = overrides.check_session_own(conn, workspace=cdf_env["workspace"], project="P", source="S7",
                                          declared=[entry.shown()], session_ref="mine",
                                          cited_origin="own")
    conn.close()
    assert checked.targets == [] and checked.refused[0]["reason"] == "other_session"


def test_what_a_brain_learned_lists_no_gaps(tmp_path, monkeypatch) -> None:
    from core.brain_knowledge import knowledge
    ws = tmp_path / "SwarmWS"
    monkeypatch.setenv("SWARM_WORKSPACE", str(ws))
    und = ws / "Projects/P/2-understanding"
    und.mkdir(parents=True)
    (und / "IMPROVEMENT.md").write_text(
        "# IMPROVEMENT\n\n## What Failed\n\n"
        "- [pitfall] **A lasting trap** It goes wrong under load. <!-- cand:cand-1.unit -->\n\n"
        "## What to Watch For\n\n"
        "- [guideline] **A retired gap** Still listed. **How:** fix it **Applies when:** gap kind: risk "
        "<!-- cand:cand-2.unit -->\n"
        "- [guideline] **A watch item** Keep an eye on it. <!-- cand:cand-3.unit -->\n", encoding="utf-8")
    out = knowledge(ws, "P", "all")
    assert "gaps" not in out
    titles = [i["title"] for layer in out["layers"] for i in layer["items"]]
    assert sorted(titles) == ["A lasting trap", "A watch item"]
    assert out["counts"]["all"] == 2


def test_the_brain_check_has_no_open_gaps(tmp_path, monkeypatch) -> None:
    from core import brain_eval
    ws = tmp_path / "SwarmWS"
    monkeypatch.setenv("SWARM_WORKSPACE", str(ws))
    (ws / "Projects/P/2-understanding").mkdir(parents=True)
    (ws / "Projects/P/2-understanding/IMPROVEMENT.md").write_text("# IMPROVEMENT\n", encoding="utf-8")
    health = brain_eval.compute("P", workspace=ws)["health"]
    assert "gaps" not in health


def test_the_health_judge_has_no_gap_destination() -> None:
    from core.ingestion import health
    assert "GAP" not in health.DESTINATIONS and "GAP" not in health.DEST_NAMES
    assert health.PER_BRAIN_DESTS == ("DDD",)
    assert health.destination_of("todo", "TODO") is None
    assert health.destination_of("gap", "Projects/P/2-understanding/IMPROVEMENT.md") is None


# the removed lifecycle in words: a gap that is open, closed or finished, the list of open
# gaps an event or run was shown, the marks the review put on one
_LIFECYCLE = (r"open gaps?\b|\(open gap\)|clos\w* (?:an? |the |its |every )?(?:open )?gaps?\b"
              r"|gaps? (?:it |this run |an event )?clos\w*|finish\w* (?:a |an )?(?:open )?gap\b"
              r"|gap close|gap list")


@pytest.mark.parametrize("rel,banned", [
    ("backend/context/MEMORY.md", r"\bgaps?\b"),
    ("backend/skills/s_radar-todo/SKILL.md", _LIFECYCLE),
    ("backend/skills/s_autonomous-pipeline/stages/deliver.md", r"\bgaps?\b|closes"),
    ("backend/core/ingestion/relations_v2.py", _LIFECYCLE),
    ("backend/core/ingestion/untrusted_fence.py", r"gap bullet"),
    ("backend/core/ingestion/store.py", r"stale gaps"),
    ("backend/core/recall_multi.py", r"\[x\]` done items skipped|done items left out"),
    ("backend/core/ingestion/sources/s7_review.py", _LIFECYCLE + r"|\(gap\)|as gaps"),
    ("backend/core/ingestion/pipeline_v2.py", _LIFECYCLE),
    ("backend/core/ingestion/overrides.py", r"\bgaps?\b"),
    ("backend/core/ingestion/writer.py", _LIFECYCLE + r"|Open Gaps"),
    ("backend/core/ingestion/worker.py", r"\bgaps?\b"),
    ("backend/core/ingestion/health.py", r"\bgaps?\b"),
    ("backend/core/knowledge_standard.py", r"\bgaps?\b"),
    ("backend/core/hive_lessons.py", r"kinds ``cognition`` and ``gap``|cognition and gap units"),
    ("backend/core/run_protocol/reflect.py", _LIFECYCLE),
    ("backend/core/run_protocol/cli_commands.py", _LIFECYCLE),
    ("desktop/src/components/places/brain/betterHow.tsx", r"'Gap'|缺口|lessons and gaps"),
])
def test_no_text_describes_the_gap_lifecycle(rel, banned) -> None:
    text = (REPO / rel).read_text(encoding="utf-8")
    found = re.search(banned, text, re.I)
    assert not found, f"{rel}: {found.group(0) if found else ''}"


def test_the_memory_seed_says_open_work_is_a_todo() -> None:
    text = (BACKEND / "context/MEMORY.md").read_text(encoding="utf-8")
    assert "Open work is a ToDo" in text
