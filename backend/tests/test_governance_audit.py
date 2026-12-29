"""Default-model-changed → prompt-audit hint (docs/design/2026-10-26-evolution-loop-admission.md §3.5)."""

from __future__ import annotations

import asyncio
import json

from core import governance_audit as ga


def test_first_start_writes_baseline_and_no_hint(tmp_path):
    assert ga.audit_hint(tmp_path, "m1") is None             # no state: no hint, and the read writes nothing
    assert not (tmp_path / ".context" / ".governance_audit.json").exists()
    assert ga.record_baseline(tmp_path, "m1") is True
    state = json.loads((tmp_path / ".context" / ".governance_audit.json").read_text())
    assert state == {"baseline_model": "m1", "audited_cli": ga.bundled_cli()}   # no model recorded as audited
    assert ga.audit_hint(tmp_path, "m1") is None
    assert ga.record_baseline(tmp_path, "m2") is False        # baseline is written once


def test_changed_default_model_hints_until_audited(tmp_path):
    ga.record_baseline(tmp_path, "m1")
    hint = ga.audit_hint(tmp_path, "m2")
    assert hint and "s_context-hygiene" in hint
    # only the baseline is known: the hint never claims an audit that did not happen
    assert "No prompt audit of the governance files is recorded" in hint
    assert "was m1 at first start and is now m2" in hint
    assert "last audited" not in hint
    ga.record_audit(tmp_path, "m2")
    assert ga.audit_hint(tmp_path, "m2") is None
    hint = ga.audit_hint(tmp_path, "m3")                      # compares against the audited model now
    assert "Default model changed to m3" in hint and "last audited for m2" in hint
    assert "No prompt audit" not in hint and "m1" not in hint


def test_cli_mark(tmp_path, capsys):
    ga.record_baseline(tmp_path, "m1")
    assert ga._main(["mark", "--model", "m2", "--workspace", str(tmp_path)]) == 0
    assert ga.audit_hint(tmp_path, "m2") is None


def test_briefing_uses_default_model_not_the_tab_override(tmp_path):
    """The hint reaches the session-context block (first query), and a per-tab model
    override does not change the comparison (it uses config.default_model)."""
    from tests.test_prompt_builder_properties import _make_builder

    ga.record_baseline(tmp_path, "older-model")             # builder's default is claude-sonnet-4-6
    for agent_config in ({}, {"model": "older-model"}):
        builder = _make_builder()
        asyncio.run(builder.build_system_prompt(agent_config=agent_config, working_directory=str(tmp_path)))
        full = agent_config.get("_session_context_block", "")
        assert "was older-model at first start and is now claude-sonnet-4-6" in full, agent_config


def test_unreadable_state_is_rewritten_not_silenced(tmp_path):
    p = tmp_path / ".context" / ".governance_audit.json"
    p.parent.mkdir(parents=True)
    p.write_text("{not json")
    assert ga.audit_hint(tmp_path, "m2") is None
    assert ga.record_baseline(tmp_path, "m1") is True
    assert "m2" in ga.audit_hint(tmp_path, "m2")


def test_a_changed_cli_hints_until_audited(tmp_path, monkeypatch):
    monkeypatch.setattr(ga, "bundled_cli", lambda: "2.1.1")
    ga._write(tmp_path, {"baseline_model": "m0", "audited_model": "m1"})     # a state from before the CLI was kept
    assert ga.audit_hint(tmp_path, "m1") is None
    assert ga.record_baseline(tmp_path, "m1") is False                       # startup fills in the CLI, nothing else
    assert ga._read(tmp_path) == {"baseline_model": "m0", "audited_model": "m1", "audited_cli": "2.1.1"}
    monkeypatch.setattr(ga, "bundled_cli", lambda: "2.1.2")
    assert ga.record_baseline(tmp_path, "m1") is False                       # a restart does not hide the change
    hint = ga.audit_hint(tmp_path, "m1")
    assert "2.1.1 to 2.1.2" in hint and "Default model" not in hint
    assert ga.audit_hint(tmp_path, "m2").count("\n- ") == 1                   # both changed: two lines
    ga.record_audit(tmp_path, "m1")
    assert ga.audit_hint(tmp_path, "m1") is None
