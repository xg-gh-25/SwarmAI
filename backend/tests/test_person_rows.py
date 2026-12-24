"""Which user rows of the chat store the person wrote (core/person_rows): the ledger the
router writes decides; a row it does not cover is decided by its mark, then by the opening
of SwarmAI's own prompts. The rows and their records are written by the real writers."""
from __future__ import annotations

import json
import sqlite3
from types import SimpleNamespace

import pytest

from core import person_rows as pr


@pytest.fixture
def data(tmp_path, monkeypatch):
    monkeypatch.setenv("SWARM_DATA_DIR", str(tmp_path))
    conn = sqlite3.connect(tmp_path / "data.db", isolation_level=None)
    conn.execute("CREATE TABLE messages (id TEXT PRIMARY KEY, session_id TEXT, role TEXT, content TEXT, "
                 "metadata TEXT, created_at TEXT)")
    conn.execute("CREATE TABLE session_inputs (event_id TEXT PRIMARY KEY, session_id TEXT, kind TEXT, trust TEXT, "
                 "content_hash TEXT, ref TEXT, root_id TEXT, created_at TEXT)")
    yield conn
    conn.close()


def put(conn, mid, text, *, origin=None, mark=None, sid="s", blocks=None):
    """A user row as the router stores it; *origin*: with its ledger record."""
    from core.session_inputs import record_user_input_parts
    from core.session_router import user_row_metadata
    blocks = [{"type": "text", "text": text}] if blocks is None else blocks
    meta = user_row_metadata("c1", mark or "person", {"origin": "wake", "wake": {}} if mark == "system" else None)
    n = conn.execute("SELECT COUNT(*) FROM messages").fetchone()[0]
    conn.execute("INSERT INTO messages VALUES (?,?,'user',?,?,?)",
                 (mid, sid, json.dumps(blocks), json.dumps(meta), f"2026-11-20T10:{n:02d}:00"))
    if origin:
        record_user_input_parts(sid, text if text else None, blocks, mid, origin=origin)


def said(conn, where="1=1", params=()):
    return {r.id: r.person for r in pr.read(conn, where, params) if r.person}


def product_prompts() -> dict[str, str]:
    """Every message SwarmAI sends into a chat session by itself, from what builds it."""
    from core import attention_auto, ddd_setup_state, job_message, swarm_out_wake, todo_close_judge, todo_handoff
    from core.bots import delegate, research, review
    from core.caller_identity import Caller
    item = SimpleNamespace(id="i1", title="t", dispatch={"message": "fix it", "context": {"kind": "job"}})
    return {
        "automatic run": attention_auto.PREAMBLE + "x",
        "needs you item": attention_auto.attended_text(item, "att-1", 1, []),
        "job work": job_message.message("nightly", "work", Caller("person", None)),
        "todo hand-off": todo_handoff.conductor_text("t1", "user", "packet"),
        "close judge": todo_close_judge.PREAMBLE + "x",
        "bot research": research.RESEARCH_PREAMBLE + "x",
        "bot review": review.REVIEW_PREAMBLE + "x",
        "delegated research": delegate.PREAMBLE + "x",
        "setup resume": ddd_setup_state.resume_prompt("My Brain"),
        "wake": swarm_out_wake.WAKE_TEXT, "run wake": swarm_out_wake.RUN_WAKE_TEXT,
        "old wake": "[Swarm Out 自动继续] Runs you dispatched need you",
    }


@pytest.mark.parametrize("name", list(product_prompts()))
def test_every_prompt_swarmai_sends_is_known_without_a_record(data, name):
    put(data, "m", product_prompts()[name])
    put(data, "p", "no, use the other table")
    assert said(data) == {"p": "no, use the other table"}


def test_the_record_decides_whatever_the_text_says(data):
    put(data, "typed", "[Swarm Out auto-continue] why does this line keep coming?", origin="person")
    put(data, "sys", "That is wrong, undo it.", origin="system")
    put(data, "peer", "That is wrong, undo it.", origin="channel_peer")
    # a message that is only a quote or a fenced block leaves no user_message record: rule 3
    put(data, "quote", "> only a quote", origin="person")
    put(data, "fence", "```\ntraceback\n```", origin="person")
    assert set(said(data)) == {"typed", "quote", "fence"}


def test_a_prompt_sent_by_a_button_is_not_the_persons_writing(data):
    from core import ddd_setup_state, pipeline_human, swarm_out, todo_handoff
    clicks = [pipeline_human.continue_prompt("run_x", "P"), "I answered decision q1 on the dashboard: a — b.",
              ddd_setup_state.resume_prompt("B"), swarm_out.UNATTENDED_PREAMBLE + "a task",
              'Continue setting up the "B" Brain.\n\nRun the P6 check first (…)',
              todo_handoff.conductor_text("t1", "user", "packet")]
    for i, text in enumerate(clicks):
        put(data, f"c{i}", text, origin="person")
    typed = ['Continue setting up the "staging" server, but not that way',
             "I answered decision 2 wrong, undo it", "Dispatched ToDo 12 is wrong, reopen it",
             "Continue pipeline run run_9 but skip the deploy, you got it wrong"]
    for i, text in enumerate(typed):
        put(data, f"t{i}", text, origin="person")
        put(data, f"u{i}", text)                              # and without a record
    assert set(said(data)) == {f"{k}{i}" for k in "tu" for i in range(4)}


def test_the_prompts_the_desktop_builds_are_the_ones_recognised():
    """The desktop holds its own copy of these texts: the shapes matched here are its."""
    from pathlib import Path
    desktop = Path(pr.__file__).parents[2] / "desktop/src"
    card = (desktop / "components/layout/PipelineRunCard.tsx").read_text(encoding="utf-8")
    assert "`I answered decision ${decision.requestId} on the dashboard: ${optionId}" in card
    draft = (desktop / "pages/chat/todoHandOff.ts").read_text(encoding="utf-8")
    assert "`Dispatched ToDo ${todo.id}: the person asked for this ToDo to be solved end to end `" in draft
    source = (desktop / "utils/newBrainDispatch.ts").read_text(encoding="utf-8")
    body = source[source.index("export function buildResumeSetupPrompt"):]
    assert '`Continue setting up the "${name.trim()}" Brain.`,\n    \'\',\n    \'Run the P6 check first' in body


def test_the_rows_own_mark_counts_when_no_record_was_written(data):
    put(data, "host", "Use the other table.", mark="host")
    put(data, "wake", "Runs need you.", mark="system")
    put(data, "old", "Use the other table.")
    assert set(said(data)) == {"old"}
    # the record outranks the mark
    data.execute("UPDATE messages SET metadata='{\"origin\": \"wake\"}' WHERE id='old'")
    from core.session_inputs import record_user_input_parts
    record_user_input_parts("s", "Use the other table.", None, "old", origin="person")
    assert set(said(data)) == {"old"}


def test_sessions_without_the_person(data):
    put(data, "b1", "Research this.", origin="system", sid="bot")
    put(data, "m1", "Research this.", origin="system", sid="mixed")
    put(data, "m2", "not that one", origin="person", sid="mixed")
    image = [{"type": "image", "source": {"type": "base64", "data": "x"}}]
    put(data, "i1", "", origin="person", sid="image", blocks=image)
    assert pr.without_person(data, ["bot", "mixed", "image", "deleted"]) == {"bot"}


def test_plain_text_and_unknown_content_are_read_as_text(data):
    for mid, content in (("a", "[1, 2] is the wrong order"), ("b", "[1, 2]"), ("c", "[]"), ("d", "")):
        data.execute("INSERT INTO messages VALUES (?,'s','user',?,NULL,'2026-11-20T10:00:00')", (mid, content))
    assert said(data) == {"a": "[1, 2] is the wrong order", "b": "[1, 2]"}


def test_a_ledger_that_cannot_be_read_is_an_error_never_none(data):
    put(data, "m", "x")
    data.execute("DROP TABLE session_inputs")
    assert said(data) == {"m": "x"}                       # a store from before the ledger
    data.execute("CREATE TABLE session_inputs (event_id TEXT)")
    with pytest.raises(sqlite3.Error):
        pr.read(data, "1=1", ())
