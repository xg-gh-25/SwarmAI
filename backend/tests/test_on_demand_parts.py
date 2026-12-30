"""What every session carries and what waits (one standard: AGENT.md, part governance-intake).

A part between on-demand markers leaves the prompt, is named there with the command that
reads it, and that command gives it whole; a slip in a marker takes nothing out; the
product's own files stay within what they carry now.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from core import cognition, context_staging
from core.context_directory_loader import CONTEXT_FILES, ContextDirectoryLoader, on_demand
from core.security_hooks import _growth_note

CTX = Path(__file__).resolve().parents[1] / "context"
PRODUCT = ("SWARMAI.md", "IDENTITY.md", "SOUL.md", "SELF.md", "AGENT.md")

# What every session carries of each product file, in characters, with room for about a
# paragraph: a reworded sentence passes, a feature's own paragraph does not. A smoke alarm,
# not a wall (SOUL P6): these files grew by half in three months, one feature paragraph at a
# time. Red means: ask the standard's one question of what you added. It waits for its work →
# an on-demand part; it is said elsewhere → edit that. It is needed in every session → raise
# the number in the same commit and say in its message what it replaces, or why it is worth it.
CARRIED_MAX = {"SWARMAI.md": 11_500, "IDENTITY.md": 1_900, "SOUL.md": 15_000,
               "SELF.md": 6_800, "AGENT.md": 34_700}

TEXT = ("# T\n\n## One\nalways here\n\n<!-- on-demand deep-work: When the work is deep -->\n"
        "## Two\nfirst paragraph\n\nsecond paragraph\n<!-- /on-demand -->\n\n## Three\nalso here\n")


def _spec(name: str):
    return next(s for s in CONTEXT_FILES if s.filename == name)


@pytest.mark.parametrize("name", ["AGENT.md", "STEERING.md", "TOOLS.md"])
def test_a_part_leaves_the_prompt_and_is_read_back_whole(tmp_path, monkeypatch, name):
    (tmp_path / name).write_text(TEXT, encoding="utf-8")
    facts: dict = {}
    shown = ContextDirectoryLoader(context_dir=tmp_path).render_section(_spec(name), facts=facts)
    assert "always here" in shown and "also here" in shown and "first paragraph" not in shown
    assert "`deep-work`: When the work is deep" in shown and f"cognition get {name}#<key>" in shown
    assert facts["load"] == "part" and facts["file_tokens"] > 0
    monkeypatch.setattr(cognition, "context_dir", lambda: tmp_path)
    got = cognition.locate(f"{name}#deep-work")
    assert [u.text for u in got.units] == ["## Two\nfirst paragraph\n\nsecond paragraph"]
    assert not cognition.locate(f"{name}#no-such-part").units


def test_a_worker_hive_reads_the_products_parts_but_not_the_persons(tmp_path, monkeypatch):
    for name in ("AGENT.md", "STEERING.md"):
        (tmp_path / name).write_text(TEXT, encoding="utf-8")
    monkeypatch.setattr(cognition, "context_dir", lambda: tmp_path)
    monkeypatch.setattr(cognition, "worker_refusal", lambda store: "not here")
    assert cognition.locate("AGENT.md#deep-work").units
    refused = cognition.locate("STEERING.md#deep-work")
    assert refused.refused == "not here" and not refused.units


def test_a_shared_channel_keeps_the_text_it_could_not_read_by_command(tmp_path):
    (tmp_path / "AGENT.md").write_text(TEXT, encoding="utf-8")
    shown = ContextDirectoryLoader(context_dir=tmp_path).render_section(
        _spec("AGENT.md"), exclude_filenames={"MEMORY.md"})
    assert "first paragraph" in shown and "cognition get" not in shown


def test_an_example_is_no_marker_and_the_appendix_has_no_parts(tmp_path, monkeypatch):
    example = "a\n```\n<!-- on-demand k: t -->\nb\n<!-- /on-demand -->\n```\nc\n"
    assert on_demand(example) == (example, [], None)
    (tmp_path / "TOOLS.md").write_text(
        TEXT + "\n## System appendix (auto-extracted)\n- see `<!-- on-demand x: y -->`\n",
        encoding="utf-8")
    monkeypatch.setattr(cognition, "context_dir", lambda: tmp_path)
    assert cognition.locate("TOOLS.md#deep-work").units


def test_the_card_says_what_leaves_every_session():
    def card(old: str, new: str) -> str:
        return context_staging.card_question({
            "id": "a" * 16, "name": "STEERING.md", "kind": "edit", "tool": "Edit",
            "location": "workspace", "path": "/x/.context/STEERING.md", "adoptable": True,
            "payload": {"edits": [{"old_string": old, "new_string": new}]}})
    part = "<!-- on-demand k: Pushing to the shop -->\nNEVER push\n<!-- /on-demand -->"
    assert "not in every session: it is read only for: Pushing to the shop." in card("NEVER push", part)
    assert "not in every session" not in card("NEVER push", "NEVER ever push")


@pytest.mark.parametrize("raw,problem", [
    ("a\n<!-- on-demand k: t -->\nb\n", "unclosed"),
    ("a\n<!-- /on-demand -->\nb\n", "stray_close"),
    ("<!-- on-demand k: t -->\n<!-- on-demand j: t -->\nb\n<!-- /on-demand -->\n", "nested"),
    ("<!-- on-demand k: t -->a<!-- /on-demand --><!-- on-demand k: t -->b<!-- /on-demand -->",
     "duplicate_key"),
])
def test_a_slip_in_a_marker_takes_nothing_out(raw, problem):
    assert on_demand(raw) == (raw, [], problem)


def test_a_staged_change_says_what_it_adds_to_every_session(tmp_path):
    path = tmp_path / "TOOLS.md"
    path.write_text(TEXT, encoding="utf-8")

    def record(new: str) -> dict:
        return {"path": str(path), "kind": "edit",
                "payload": {"edits": [{"old_string": "also here", "new_string": new,
                                       "replace_all": False}]}}
    assert context_staging.every_session_growth(record("also here, and more")) == 10
    assert "adds 10 characters" in _growth_note("TOOLS.md", record("also here, and more"))
    assert _growth_note("MEMORY.md", record("also here, and more")) == ""
    waits = "also here\n<!-- on-demand k: When k -->\n" + "long " * 90 + "\n<!-- /on-demand -->"
    assert _growth_note("TOOLS.md", record(waits)) == ""


@pytest.mark.parametrize("name", PRODUCT)
def test_the_products_files_carry_no_more_than_now(name):
    carried, _parts, problem = on_demand((CTX / name).read_text(encoding="utf-8"))
    assert problem is None
    assert len(carried) <= CARRIED_MAX[name], (
        f"{name} now carries {len(carried)} characters into every session (was at most "
        f"{CARRIED_MAX[name]}): see the comment on CARRIED_MAX")
