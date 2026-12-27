"""A scheduled job's result is extracted as the report of one run, not as an outside document:
its run log and the workings of the job are no references (``s6_external.JOB_RESULT_NOTE``)."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from core.ingestion import api_v2
from core.ingestion.sources import extract_llm, s6_external

DIGEST = ("---\njob_id: scan\njob_name: Scan\nrun_at: 2026-12-20T20:00:00+00:00\n"
          "status: success\ntokens_used: 48213\nduration: 553.0s\n---\n\n## Scan\n\n"
          "Scanned 41 threads, drafted 3 replies; routed 2 to the Inbox.\n")


@pytest.fixture
def prompts(monkeypatch):
    seen: list[str] = []

    class LLM:
        def __init__(self, *a, **k):
            pass

        def extract(self, prompt):
            seen.append(prompt)
            return SimpleNamespace(value=[], raw="{}")

    monkeypatch.setattr(extract_llm, "BedrockExtractor", LLM)
    monkeypatch.setattr(api_v2, "register_root", lambda *a, **k: "root-1")
    monkeypatch.setattr(api_v2, "record_extraction_attempt", lambda *a, **k: "a")
    return seen


def test_a_job_result_goes_with_its_note_and_without_its_run_record(prompts, tmp_path):
    from core import attention_auto as aa
    digest = tmp_path / "Knowledge" / "JobResults" / "2026-12-20-scan.md"
    digest.parent.mkdir(parents=True)
    digest.write_text(DIGEST, encoding="utf-8")
    item = SimpleNamespace(dispatch={"context": {"kind": "job_digest", "path": str(digest)}},
                           brain="SwarmAI")
    assert aa.learn_digest(item)[0] == aa.DONE
    (prompt,) = prompts
    # the note stands with the instructions, before the data
    assert prompt.index(s6_external.JOB_RESULT_NOTE) < prompt.index("<source-data>")
    assert "tokens_used" not in prompt and "run_at" not in prompt
    assert "Scanned 41 threads" in prompt


def test_the_note_keeps_a_lesson_that_stands_in_a_draft():
    """The wording is what was measured: a draft as such is out, a lesson in it is not."""
    note = s6_external.JOB_RESULT_NOTE
    assert "a draft as such" in note and "also when a draft is where it stands" in note
    assert "how the job itself works" in note and "its status, counts and scores" in note


def test_other_external_content_gets_no_note(prompts):
    s6_external.extract_external("doc-1", "an external document", evidence_anchor="doc:1")
    (prompt,) = prompts
    assert s6_external.JOB_RESULT_NOTE not in prompt and "an external document" in prompt


def test_a_retry_that_splits_a_unit_keeps_the_note(monkeypatch):
    seen = []
    monkeypatch.setattr(extract_llm, "build_prompt", lambda *a, note=None, **k: seen.append(note) or "p")
    monkeypatch.setattr(extract_llm, "_validate", lambda raw, kinds: extract_llm.ExtractResult(
        units=[], invalid_units=[{"reason": "too_large_incomplete", "raw": {}}] if len(seen) == 1 else []))
    llm = SimpleNamespace(extract=lambda prompt: SimpleNamespace(value=[], raw="{}"))
    extract_llm.extract_units("S6", "x", ("doc:1",), allowed_kinds=("reference",), llm=llm, note="N")
    assert seen == ["N", "N"]


def test_a_file_without_frontmatter_is_sent_whole():
    assert s6_external.job_result_text("Plain report.\n") == "Plain report.\n"
