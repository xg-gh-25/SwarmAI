"""The Inbox Bot as a product template (core/bots/templates.py, design 2026-11-27-bots §8, B3).

R4: connecting an Inbox conversation source (and starting with one connected) creates
Bots/inbox from the shipped template with the §6.1 policy and the shipped SOP accepted;
without the person's goal it never wakes; an existing Bot is never touched.
"""
from __future__ import annotations

import asyncio
from datetime import date

from core.bots import ledger, runner, store
from core.bots.definition import load_bot
from core.bots.policy import parse_policy
from core.bots.templates import DEFAULT_POLICY, INBOX_BOT, seed_inbox_bot, template_dir
from core.inbox import connect
from tests import inbox_bot_fixtures as ib
from tests import inbox_fakes as fx


async def test_connecting_conversation_source_seeds_inbox_bot(tmp_path, monkeypatch):
    await fx.clear()
    ws = ib.make_workspace(tmp_path, monkeypatch)
    fx.install(fx.FakeSource())
    row = await connect.add("fake", "test", {}, {})
    assert row["category"] == "conversation"
    folder = ws / "Bots" / INBOX_BOT
    for name in ("bot.yaml", "SOP.md"):
        assert (folder / name).read_bytes() == (template_dir() / name).read_bytes()
    defn = load_bot(ws, INBOX_BOT)
    assert defn.problems == [] and defn.inputs == ["inbox"] and defn.runtime_home == "local"
    assert defn.timers == ["08:30"] and defn.wakes_on_input("inbox")
    assert store.get_policy(INBOX_BOT) == parse_policy(DEFAULT_POLICY)
    assert store.get_policy(INBOX_BOT).act["send_reply"] == "person"
    accepted = store.get_accepted(INBOX_BOT)
    assert accepted["sop"]["text"] == (template_dir() / "SOP.md").read_text(encoding="utf-8")
    # a person who connected before Bots shipped gets it at the next start
    second = tmp_path / "second"
    second.mkdir()
    monkeypatch.setenv("SWARM_WORKSPACE", str(second))
    monkeypatch.setattr(store, "get_policy", lambda bot_id: None)
    await connect.seed_if_connected()
    assert (second / "Bots" / INBOX_BOT / "bot.yaml").is_file()


def test_a_seeded_bot_without_the_persons_goal_runs_to_its_default_goal(tmp_path, monkeypatch):
    """Design 2026-12-14-bots-restart-reconcile D1: a Bot has a goal from the moment it is
    made, its definition's keeps line, read when needed and never written."""
    from core.bots.definition import load_bot
    ws = ib.make_workspace(tmp_path, monkeypatch)
    assert seed_inbox_bot(ws) == "created"
    status = runner.bot_status(ws, INBOX_BOT)
    assert status.state == runner.ONLINE and status.code == "online"
    assert store.get_goal(INBOX_BOT) is None, "nothing is copied or backfilled"
    from core.bots import research
    assert load_bot(ws, INBOX_BOT).keeps and runner._load(ws, INBOX_BOT).goal == ""
    assert research.goal_line("") == research.DEFAULT_GOAL_LINE, "it works to its keeps line"
    store.set_goal(INBOX_BOT, ib.GOAL)
    assert runner._load(ws, INBOX_BOT).goal == ib.GOAL, "the person's goal replaces the default"
    assert research.goal_line(ib.GOAL) == f"Its goal, in the person's words: {ib.GOAL}"
    assert ledger.read_ledger(INBOX_BOT) == [] and date is not None and asyncio is not None


def test_seeding_changes_nothing_when_bot_exists(tmp_path, monkeypatch):
    ws = ib.make_workspace(tmp_path, monkeypatch)
    folder = ws / "Bots" / INBOX_BOT
    folder.mkdir(parents=True)
    (folder / "bot.yaml").write_text("name: Mine\n", encoding="utf-8")
    assert seed_inbox_bot(ws) is None
    assert (folder / "bot.yaml").read_text(encoding="utf-8") == "name: Mine\n"
    assert not (folder / "SOP.md").exists()
    assert store.get_policy(INBOX_BOT) is None and store.get_accepted(INBOX_BOT) == {}
    # a Bot the person has (its policy is stored) is not brought back after its folder goes
    other = tmp_path / "other"
    other.mkdir()
    store.set_policy(INBOX_BOT, {"read": {"brains": ["Alpha"]}, "act": {"draft_reply": "person"}})
    assert seed_inbox_bot(other) is None
    assert not (other / "Bots").exists()
    assert store.get_policy(INBOX_BOT).act == {"draft_reply": "person"}
    # a link where the folder would be is never written through
    linked = tmp_path / "linked"
    (linked / "Bots").mkdir(parents=True)
    (linked / "Bots" / INBOX_BOT).symlink_to(tmp_path / "elsewhere")
    monkeypatch.setattr(store, "get_policy", lambda bot_id: None)
    assert seed_inbox_bot(linked) is None
    assert not (tmp_path / "elsewhere").exists()


def test_a_seed_that_fails_leaves_nothing_behind(tmp_path, monkeypatch):
    """Review: a seed that fails half-way removes what it made, so the next one works."""
    import pytest
    ws = ib.make_workspace(tmp_path, monkeypatch)
    real = store.set_policy

    def full_disk(bot_id, raw):
        raise OSError("no space left")
    monkeypatch.setattr(store, "set_policy", full_disk)
    with pytest.raises(OSError):
        seed_inbox_bot(ws)
    assert not (ws / "Bots" / INBOX_BOT).exists()
    assert store.get_policy(INBOX_BOT) is None
    monkeypatch.setattr(store, "set_policy", real)
    # the disk fills while a file is written: the file that was cut short goes too
    from core.bots import templates
    write = templates._write_new

    def cut_short(path, data):
        write(path, data[:10])
        if path.name == "SOP.md":
            raise OSError("no space left on device")
    monkeypatch.setattr(templates, "_write_new", cut_short)
    with pytest.raises(OSError):
        seed_inbox_bot(ws)
    assert not (ws / "Bots" / INBOX_BOT).exists()
    monkeypatch.setattr(templates, "_write_new", write)
    assert seed_inbox_bot(ws) == "created"
    assert load_bot(ws, INBOX_BOT).problems == []
