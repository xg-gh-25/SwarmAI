"""The agent withdraws a written entry on the person's own words of this turn
(``scripts.knowledge_withdraw``, ``core.ingestion.withdraw_on_words``).

What is tested, one question per test:
- do whole sentences of the person's latest desktop message withdraw the entry (named by
  ``path:line`` or by anchor), record it as the person's with ``carried_by: agent`` and
  their words (journal, ``redactions``, the Brain page's withdrawn list, one audit line),
  and keep the original in the vault so the file can be put back as it was?
- are words not in the message, a part of a sentence, too few characters, words of an
  earlier message, a channel turn and no session id refused with exit 2, the file, the
  journal and the audit file unchanged?
- is an entry that does not resolve, a line no entry holds, a file outside the governed
  corpus or a whole-document unit refused, and does ``withdraw`` refuse ``carried_by``
  without the person's words or for any actor but the person?
- does the run owner gate hand this session's id to the command, deny it from a sub-agent
  or when it sets the session variables itself, and leave a read or a test run of it alone?
  (A direct call of the redaction route is the route's to refuse, from the caller
  credential: core.caller_identity.require_person.)
- does the product rule text name the command?
Methodology: a temp workspace and app data dir with a Brain document and the CDF store;
the person's message is the session input the command reads (session_inputs is replaced
by its two lookups); the real command, governed_edit and
run owner gate are driven.
"""
from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

DOC = "Projects/P/2-understanding/TECH.md"
MESSAGE = ("Withdraw the old pitfall about the build cache. It was fixed last week!\n"
           "以后也别再写回来。")
SAID = "Withdraw the old pitfall about the build cache. It was fixed last week"
ANCHOR = f"{DOC}#Runtime Traps#cand:cand-o.unit"


def _entry(kind, title, unit):
    return (f"- [{kind}] **{title}** The body of {title}. <!-- cand:{unit} -->\n"
            "  <!-- ref:0 | last:2026-10-30 | decay:active | source:S7 -->\n")


@pytest.fixture
def ws(tmp_path, monkeypatch):
    ws = tmp_path / "SwarmWS"
    monkeypatch.setenv("SWARM_WORKSPACE", str(ws))
    monkeypatch.setenv("SWARM_DATA_DIR", str(tmp_path / "data"))
    und = ws / "Projects/P/2-understanding"
    und.mkdir(parents=True)
    (ws / "Projects/P/.project.json").write_text('{"name":"P"}', encoding="utf-8")
    (und / "TECH.md").write_text(
        "# TECH\n\n## Architecture\n\n" + _entry("decision", "Keep decision", "cand-k.unit") + "\n"
        + "## Runtime Traps\n\n" + _entry("pitfall", "Build cache pitfall", "cand-o.unit") + "\n"
        + _entry("pitfall", "Other pitfall", "cand-x.unit"), encoding="utf-8")
    from core.ingestion.store import connect_rw
    conn = connect_rw()
    conn.execute("INSERT OR REPLACE INTO ingestion_owner(id,epoch,pid,started_at) VALUES(1,1,1,'t')")
    conn.commit()
    conn.close()
    state = {"event": "input:e2", "text": MESSAGE, "older": {"input:e1": "Withdraw the other pitfall please."}}
    from core import session_inputs
    monkeypatch.setattr(session_inputs, "latest_user_event_id",
                        lambda sid: state["event"] if sid == "sess-1" else None)
    monkeypatch.setattr(session_inputs, "user_authored_text",
                        lambda event: state["text"] if event == state["event"] else state["older"].get(event))
    monkeypatch.setenv("SWARM_APP_SESSION_ID", "sess-1")
    return ws, state


def _line_of(ws: Path, title: str) -> int:
    lines = (ws / DOC).read_text(encoding="utf-8").splitlines()
    return next(i for i, line in enumerate(lines, 1) if title in line)


def _run(capsys, *args) -> tuple[int, dict]:
    from scripts import knowledge_withdraw as cli
    code = cli.main(list(args))
    return code, json.loads(capsys.readouterr().out.strip().splitlines()[-1])


def _journal() -> list[dict]:
    from core.ingestion.store import connect_ro
    conn = connect_ro()
    try:
        rows = conn.execute("SELECT relations, anchors_absent, archive_path FROM ingestion_writes "
                            "WHERE op_kind='user_redact' AND step='done'").fetchall()
    finally:
        conn.close()
    return [{"payload": json.loads(r[0])[0], "original": json.loads(r[1])[0], "vault": r[2]} for r in rows]


def test_the_persons_words_withdraw_the_entry_and_it_can_be_restored(ws, capsys):
    workspace, _state = ws
    before = (workspace / DOC).read_bytes()
    code, out = _run(capsys, "--at", f"{DOC}:{_line_of(workspace, 'Build cache pitfall')}", "--said", SAID)
    assert code == 0 and out["ok"] is True and out["withdrawn"] == ANCHOR and out["audit"] is True
    after = (workspace / DOC).read_bytes()
    assert b"Build cache pitfall" not in after and b"Other pitfall" in after and b"Keep decision" in after

    [rec] = _journal()
    assert rec["payload"]["actor"] == "user" and rec["payload"]["status"] == "withdrawn"
    assert rec["payload"]["carried_by"] == "agent" and rec["payload"]["said"] == SAID
    assert rec["payload"]["reason"] == SAID and rec["payload"]["redact_anchor"] == ANCHOR
    from core.ingestion.store import connect_ro
    conn = connect_ro()
    try:
        [(reason,)] = conn.execute("SELECT reason FROM redactions WHERE anchor=?", (ANCHOR,)).fetchall()
    finally:
        conn.close()
    assert reason == SAID

    # restorable: the vault holds the removed original, a contiguous slice of the file as it
    # was, so putting it back where it was gives the file before the withdrawal
    vault = Path(rec["vault"]).read_bytes()
    assert vault.decode("utf-8") == rec["original"] and b"Build cache pitfall" in vault
    from core.ingestion.governed_edit import _without
    start = before.index(vault)
    assert after == _without(before, start, start + len(vault))

    # the Brain page lists it as the person's withdrawal, carried out by the agent on their words
    from core.brain_knowledge import knowledge
    items = knowledge(workspace, "P", "all")["withdrawn"]["items"]
    assert [(i["title"], i["carried_by"], i["said"]) for i in items] == [("Build cache pitfall", "agent", SAID)]

    from core.ingestion.withdraw_on_words import audit_file
    from core.person_words import quote_key
    [line] = audit_file().read_text(encoding="utf-8").splitlines()
    row = json.loads(line)
    assert (row["key"], row["event"], row["anchor"], row["said"]) == (quote_key(SAID), "input:e2", ANCHOR, SAID)
    assert audit_file().parent == Path(audit_file().parent.parent / "pipeline_agent_audit")

    # the change history says who ran it, with the words
    from core.ingestion.queries import brain_changes
    conn = connect_ro()
    try:
        [change] = [c for c in brain_changes(conn) if c["kind"] == "withdraw"]
    finally:
        conn.close()
    assert (change["source"], change["carried_by"], change["said"]) == ("user", "agent", SAID)

    # by anchor too, on a sentence in another script of the same message
    code, out = _run(capsys, "--anchor", f"{DOC}#Runtime Traps#cand:cand-x.unit", "--said", "以后也别再写回来")
    assert code == 0 and b"Other pitfall" not in (workspace / DOC).read_bytes()


@pytest.mark.parametrize("case", ["not_said", "fragment", "too_short", "earlier_message", "channel",
                                  "no_session", "other_session", "pasted_fence", "pasted_quote",
                                  "pasted_quote_tight"])
def test_refusals_change_nothing(ws, capsys, monkeypatch, case):
    workspace, state = ws
    said = SAID
    if case == "not_said":
        said = "Withdraw every pitfall about the build cache."
    elif case == "fragment":
        said = "the old pitfall about the build cache"
    elif case == "too_short":                           # a bare acknowledgement
        state["text"] = "好的。" + MESSAGE
        said = "好的"
    elif case == "earlier_message":
        said = "Withdraw the other pitfall please."      # whole sentence of the person's EARLIER message
    elif case == "channel":
        state["event"] = None                            # the latest input is a channel message
    elif case == "no_session":
        monkeypatch.delenv("SWARM_APP_SESSION_ID")
    elif case == "other_session":
        monkeypatch.setenv("SWARM_APP_SESSION_ID", "sess-2")
    elif case == "pasted_fence":                         # a sentence of a pasted log, not typed
        state["text"] = "Look at this log:\n```\nWithdraw the build cache pitfall now.\n```\nWhat broke?"
        said = "Withdraw the build cache pitfall now."
    elif case == "pasted_quote":                         # quoted, the marker copied with it
        state["text"] = "The page says:\n> Withdraw the build cache pitfall now.\nIs that right?"
        said = "> Withdraw the build cache pitfall now."
    elif case == "pasted_quote_tight":
        state["text"] = "The page says:\n>Withdraw the build cache pitfall now.\nIs that right?"
        said = ">Withdraw the build cache pitfall now."
    before = (workspace / DOC).read_bytes()
    code, out = _run(capsys, "--at", f"{DOC}:{_line_of(workspace, 'Build cache pitfall')}", "--said", said)
    assert code == 2 and out["ok"] is False and out["detail"]
    assert (workspace / DOC).read_bytes() == before
    assert _journal() == []
    from core.ingestion.withdraw_on_words import audit_file
    assert not audit_file().exists()
    if case == "channel":
        assert "channel" in out["detail"]
    if case in ("not_said", "fragment", "earlier_message", "pasted_fence", "pasted_quote",
                "pasted_quote_tight"):
        assert "whole sentence" in out["detail"]


def test_a_short_whole_chinese_instruction_is_long_enough(ws, capsys):
    """Five Chinese characters are a whole instruction: a wide character counts two
    (person_words.long_enough), so the floor that keeps out "ok" does not refuse them."""
    workspace, state = ws
    state["text"] = "现在就纠正"
    code, out = _run(capsys, "--at", f"{DOC}:{_line_of(workspace, 'Build cache pitfall')}",
                     "--said", "现在就纠正")
    assert code == 0 and out["ok"] is True and out["withdrawn"] == ANCHOR
    assert b"Build cache pitfall" not in (workspace / DOC).read_bytes()


def test_an_unknown_entry_is_refused(ws, capsys, tmp_path):
    workspace, _state = ws
    (workspace / "Projects/P/2-understanding/PRODUCT.md").write_text("# Product\n\nOne paragraph, no entry.\n",
                                                                    encoding="utf-8")
    outside = tmp_path / "elsewhere.md"
    outside.write_text(_entry("pitfall", "Not governed", "cand-z.unit"), encoding="utf-8")
    before = (workspace / DOC).read_bytes()
    for args in (["--anchor", f"{DOC}#Runtime Traps#cand:cand-none.unit"],
                 ["--anchor", "no-hashes-here"],
                 ["--at", f"{DOC}:999"],
                 ["--at", f"{DOC}:x"],
                 ["--at", f"{outside}:1"],
                 ["--at", "../elsewhere.md:1"],
                 ["--at", "Projects/P/2-understanding/PRODUCT.md:3"]):
        code, out = _run(capsys, *args, "--said", SAID)
        assert code == 2 and out["ok"] is False, args
    assert (workspace / DOC).read_bytes() == before and _journal() == []
    from scripts import knowledge_withdraw as cli
    with pytest.raises(SystemExit):           # one of --anchor / --at, exactly
        cli.main(["--anchor", ANCHOR, "--at", f"{DOC}:7", "--said", SAID])
    with pytest.raises(SystemExit):
        cli.main(["--said", SAID])

    from core.ingestion.governed_edit import withdraw
    for kwargs in ({"actor": "user", "status": "withdrawn", "carried_by": "agent", "said": " "},
                   {"actor": "user", "status": "withdrawn", "carried_by": "someone", "said": SAID},
                   {"actor": "cdf:maintenance", "status": "done", "carried_by": "agent", "said": SAID}):
        with pytest.raises(PermissionError):
            withdraw(ANCHOR, "x", **kwargs)
    assert (workspace / DOC).read_bytes() == before and _journal() == []


def test_a_typed_sentence_next_to_a_pasted_block_still_counts(ws, capsys):
    workspace, state = ws
    state["text"] = "```\nsome log\n```\n" + MESSAGE + "\n> a quoted line"
    code, out = _run(capsys, "--anchor", ANCHOR, "--said", SAID)
    assert code == 0 and out["ok"] is True


@pytest.mark.parametrize("error", ["journal", "store"])
def test_a_failed_write_answers_with_json_not_a_traceback(ws, capsys, monkeypatch, error):
    import sqlite3
    from core.ingestion import governed_edit

    def fail(*a, **k):
        raise RuntimeError("redaction did not complete: planned") if error == "journal" \
            else sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(governed_edit, "withdraw", fail)
    code, out = _run(capsys, "--anchor", ANCHOR, "--said", SAID)
    assert code == 2 and out["ok"] is False and "cannot be withdrawn" in out["detail"]
    from core.ingestion.withdraw_on_words import audit_file
    assert not audit_file().exists()


def _gate_decision(command: str, agent_id: str | None = None) -> dict:
    from core import run_owner_gate
    gate = run_owner_gate.create_run_owner_gate({"sdk_session_id": "s-abc123"})
    data = {"tool_name": "Bash", "tool_input": {"command": command}}
    if agent_id:
        data["agent_id"] = agent_id
    return asyncio.run(gate(data, "t1", None)) or {}


def test_the_gate_hands_the_session_and_denies_the_rest():
    base = f'"$SWARM_BACKEND_BIN" py -m scripts.knowledge_withdraw --at {DOC}:7 --said "{SAID}"'
    for cmd in (base, f'cd backend && python scripts/knowledge_withdraw.py --at {DOC}:7 --said "{SAID}"'):
        out = _gate_decision(cmd)["hookSpecificOutput"]
        assert out["permissionDecision"] == "allow"
        new = out["updatedInput"]["command"]
        assert new.startswith("export SWARM_APP_SESSION_ID=s-abc123") and new.endswith(cmd)

    for cmd, agent in ((f"SWARM_APP_SESSION_ID=s-other {base}", None),
                       (f"export SWARM_APP_SESSION_ID=s-other; {base}", None),
                       (f"SWARM_TURN_ID={'t' * 32} {base}", None),
                       ('SWARM_APP_SESSION_ID=s-other "$SWARM_BACKEND_BIN" py -m scripts.knowledge_"withdraw" '
                        f'--at {DOC}:7 --said x', None),
                       (base, "sub-agent-1")):
        out = _gate_decision(cmd, agent)["hookSpecificOutput"]
        assert out["permissionDecision"] == "deny", cmd
        assert "withdrawn on the person's words only by the main agent" in out["permissionDecisionReason"]

    # reading the script or running its tests is no run of it
    for cmd in ("cat backend/scripts/knowledge_withdraw.py",
                "python -m pytest tests/test_knowledge_withdraw.py -q"):
        out = _gate_decision(cmd)
        assert out.get("decision") == "approve" or "updatedInput" not in out.get("hookSpecificOutput", {}), cmd


def test_the_rule_text_names_the_command():
    root = Path(__file__).resolve().parents[1]
    agent = (root / "context" / "AGENT.md").read_text(encoding="utf-8")
    r24 = agent[agent.index("**R24."):agent.index("**R30.")]
    assert "scripts.knowledge_withdraw" in r24 and "--said" in r24 and "never" in r24
    assert (root / "scripts" / "knowledge_withdraw.py").is_file()
