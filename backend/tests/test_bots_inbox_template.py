"""The Inbox Bot as a product template (core/bots/templates.py, design 2026-11-27-bots §8, B3).

R4: connecting an Inbox conversation source (and starting with one connected) creates
Bots/inbox from the shipped template with the shipped SOP accepted;
without the person's goal it never wakes; an existing Bot is never touched.
"""
from __future__ import annotations

import asyncio
from datetime import date

from core.bots import ledger, runner, store
from core.bots.definition import load_bot
from bot_plugins.inbox.template import INBOX_BOT, seed_if_connected, seed_inbox_bot
from core.bots.templates import template_dirs
from core.messages import connect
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
        assert (folder / name).read_bytes() == (template_dirs()["inbox"] / name).read_bytes()
    defn = load_bot(ws, INBOX_BOT)
    assert defn.problems == [] and defn.inputs == ["inbox"]
    assert defn.timers == ["08:30"] and defn.wakes_on_input("inbox")
    accepted = store.get_accepted(INBOX_BOT)
    assert accepted["sop"]["text"] == (template_dirs()["inbox"] / "SOP.md").read_text(encoding="utf-8")
    # a person who connected before Bots shipped gets it at the next start
    second = tmp_path / "second"
    second.mkdir()
    monkeypatch.setenv("SWARM_WORKSPACE", str(second))
    monkeypatch.setattr(store, "has_records", lambda bot_id: False)
    await seed_if_connected()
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
    assert not store.has_records(INBOX_BOT) and store.get_accepted(INBOX_BOT) == {}
    # a Bot the person has (its goal is stored) is not brought back after its folder goes
    other = tmp_path / "other"
    other.mkdir()
    store.set_goal(INBOX_BOT, ib.GOAL)
    assert seed_inbox_bot(other) is None
    assert not (other / "Bots").exists()
    assert store.get_goal(INBOX_BOT)["said"] == ib.GOAL
    # a link where the folder would be is never written through
    linked = tmp_path / "linked"
    (linked / "Bots").mkdir(parents=True)
    (linked / "Bots" / INBOX_BOT).symlink_to(tmp_path / "elsewhere")
    monkeypatch.setattr(store, "has_records", lambda bot_id: False)
    assert seed_inbox_bot(linked) is None
    assert not (tmp_path / "elsewhere").exists()


def test_a_seed_that_fails_leaves_nothing_behind(tmp_path, monkeypatch):
    """Review: a seed that fails half-way removes what it made, so the next one works."""
    import pytest
    ws = ib.make_workspace(tmp_path, monkeypatch)
    real = store.accept

    def full_disk(*args, **kwargs):
        raise OSError("no space left")
    monkeypatch.setattr(store, "accept", full_disk)
    with pytest.raises(OSError):
        seed_inbox_bot(ws)
    assert not (ws / "Bots" / INBOX_BOT).exists()
    assert not store.has_records(INBOX_BOT)
    monkeypatch.setattr(store, "accept", real)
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


def test_no_autotodo_bot_is_shipped_or_seeded_at_startup():
    """A Bot never makes or works a ToDo (the person's rule, 2026-12-24): the Inbox Bot is the
    only template, nothing at startup seeds an AutoToDo Bot or installs a ToDo input for
    Bots, and the Inbox Bot's SOP proposes no ToDo action."""
    import importlib.util
    from pathlib import Path
    from core.bots import templates
    backend = Path(__file__).resolve().parents[1]
    assert sorted(p.name for p in (backend / "templates" / "bots").iterdir() if p.is_dir()) == [INBOX_BOT]
    assert not hasattr(templates, "seed_autotodo_bot") and not hasattr(templates, "AUTOTODO_BOT")
    assert importlib.util.find_spec("core.todo_bot_input") is None
    main = (backend / "main.py").read_text(encoding="utf-8").lower()
    assert "autotodo" not in main and "todo_bot_input" not in main
    sop = (template_dirs()["inbox"] / "SOP.md").read_text(encoding="utf-8")
    for action in ("create_todo", "hand_off_todo", "close_todo", "update_todo"):
        assert action not in sop, action
