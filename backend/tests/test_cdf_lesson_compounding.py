"""A lesson compounds only when its next occurrence can find it (2026-10-31 review).

Questions:
- is a General Brain document CDF writes into part of the pool a unit is declared against
  (same / adds / repeats), and a Library document CDF never wrote into not?
- are the corrections the General Brain keeps among the corrections a new correction is
  shown (``relations_v2.corrections``)?
- does a correction about the agent that repeats a correction another conversation
  recorded stay out of EVOLUTION without the person's words (design
  2026-12-02-correction-loop-gaps §3.2: the repeat door never fired and was removed), its
  repeat still recorded for the class view?
"""
from __future__ import annotations

from pathlib import Path

import pytest

from tests.test_cdf_refactor import _cog, _row, _ws, user_check_agrees  # noqa: F401

GENERAL = "Knowledge/Internal/agent-self-knowledge.md"
EARLIER = ("- [correction] **Called a constant dead after grepping only production code** "
           "a test imported it. <!-- cand:cand-111111111111111111111111.unit -->")


def _general(ws: Path) -> None:
    """The earlier correction where production files it: route_general's section."""
    from core.ingestion import contracts_v2
    first = contracts_v2.SOURCE_UNIT.validate_python(_cog(scope="agent", type="correction",
                                                          user_quote=None))
    home = contracts_v2.route_general(first, "Agent self-knowledge")
    assert home.relative_path == GENERAL
    lib = ws / "Knowledge" / "Library"
    lib.mkdir(parents=True, exist_ok=True)
    from core.ingestion.writer import _multi_unit_frontmatter
    (ws / GENERAL).parent.mkdir(parents=True, exist_ok=True)
    (ws / GENERAL).write_text(
        _multi_unit_frontmatter("Agent Self Knowledge", "the writer's own header")
        + f"# Agent Self Knowledge\n\n## {home.section}\n\n" + EARLIER + "\n", encoding="utf-8")
    (lib / "org-chart.md").write_text("# Org chart\n\n## People\n\n- [model] **Bo** manager\n",
                                      encoding="utf-8")
    (lib / "style-guide-cand-222222222222222222222222-unit.md").write_text(
        "---\ntitle: Style\nreference_kind: spec\nsource: S1\n"
        "ingestion_candidate: cand-222222222222222222222222.unit\n---\n\n# Style\n\n- [guideline] **Plain words** "
        "always. <!-- cand:cand-222222222222222222222222.unit -->\n", encoding="utf-8")


def _earlier(ws: Path):
    from core.ingestion import relations_v2
    return next(e for e in relations_v2.pool(ws, None) if "grepping only production" in e.text)


def test_the_general_brain_cdf_writes_into_is_in_the_pool(tmp_path):
    from core.ingestion import relations_v2
    ws = _ws(tmp_path)
    _general(ws)
    paths = {e.path for e in relations_v2.pool(ws, "Widget")}
    assert GENERAL in paths
    assert "Knowledge/Library/org-chart.md" not in paths
    assert not any("style-guide" in p for p in paths)          # a reference, not the Brain
    assert _earlier(ws) in relations_v2.corrections(relations_v2.pool(ws, None))


def _repeat(ws, **over):
    from core.ingestion.pipeline_v2 import run_unit_v2
    unit = _cog(scope="agent", type="correction", user_quote=None,
                title="Grepped only production code before removing a constant",
                what="A test still imported it.", **over)
    return run_unit_v2(_row(unit), ws)


@pytest.fixture
def inbox(tmp_path, monkeypatch):
    """The CDF store's inbox, holding the earlier correction's candidate from another
    session (the test sets source_ref): the record the removed repeat door read to call
    the mistake a second occurrence."""
    from core.ingestion.store import connect_rw
    conn = connect_rw()            # the test's own store (SWARM_DATA_DIR is isolated)
    try:
        conn.execute("INSERT INTO ingestion_inbox(id,idem_key,source,source_ref,lane,payload,payload_schema,"
                     "content_hash,envelope,project_snapshot,created_at) VALUES "
                     "('cand-111111111111111111111111','k','S7','other','session','{}','v','h','{}','{}',"
                     "'2026-10-31T00:00:00')")
        conn.commit()
    finally:
        conn.close()

    def set_ref(ref):
        conn = connect_rw()
        try:
            conn.execute("UPDATE ingestion_inbox SET source_ref=? WHERE id='cand-111111111111111111111111'",
                         (ref,))
            conn.commit()
        finally:
            conn.close()
    return set_ref


def test_repeat_no_longer_opens_evolution(tmp_path, inbox):
    """A repeat of a correction another conversation recorded, without the person's words,
    stays in the General Brain like any agent correction; the repeat is still recorded."""
    ws = _ws(tmp_path)
    _general(ws)
    earlier = _earlier(ws)
    got = _repeat(ws, repeats=earlier.shown())
    assert got.decision == "write", got
    assert got.destination.store != "EVOLUTION" and got.destination.relative_path == GENERAL
    assert "admitted_by" not in got.version_vector
    assert got.version_vector["repeats"] == earlier.anchor         # the class view counts it


def test_the_review_is_told_what_is_no_lesson_and_no_reference():
    from core.ingestion.sources import s7_review
    prompt = " ".join(s7_review.build_prompt(("cognition", "event", "reference"), {}, "", "r").split())
    for rule in ("A bug found and fixed within this record is not a pitfall",
                 "a state of the moment is written nowhere",
                 "never a copy or summary of one of its versions",
                 "still holds with every project, document and person name taken out",
                 "also when the general knowledge already holds a subject of that name",
                 "Commit hashes, run ids, version numbers of a document and approval dates"):
        assert rule in prompt, rule
    assert "is a reference" not in prompt


def test_the_general_brain_is_a_main_cognition_file(tmp_path, monkeypatch):
    """An automated withdrawal (cleanup, an override, a ticked item) reaches the General
    Brain documents CDF writes into, and still no other Library document."""
    from core.ingestion import governed_edit
    from core.ingestion.main_files import main_cognition_files
    ws = _ws(tmp_path)
    _general(ws)
    files = {p.relative_to(ws).as_posix() for p in main_cognition_files(ws)}
    assert GENERAL in files
    assert "Knowledge/Library/org-chart.md" not in files
    assert not any("style-guide" in f for f in files)
    monkeypatch.setattr(governed_edit, "get_swarmws", lambda: ws)
    monkeypatch.setattr(governed_edit, "is_governed", lambda path: True)
    try:
        governed_edit.withdraw(_earlier(ws).anchor, "test", actor="cdf:test", status="overridden")
    except PermissionError as exc:
        raise AssertionError(f"reach refused a General Brain entry: {exc}")
    except Exception:
        pass                     # past the reach check (no store in this fixture)
