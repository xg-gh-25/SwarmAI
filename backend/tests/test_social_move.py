"""The one move of a real person's settings, topics and posts into what all channels share
(bot_plugins/social/move.py; docs/design/2026-12-31-social-bot.md, "The move").

What is tested, on made-up installations of the publishing Bot: every field comes along, compared one by one
with what was there, and the old files stay byte for byte; a stop at each step, or a backup that is not good,
leaves the old files in force and hides nothing (a set-up is refused); the next try finishes it; done once, it
is not done again; a file that was no JSON is named, never lost; a day that had its post gets no second one.
Methodology: the real store and the real backup in a tmp folder.
"""
from __future__ import annotations

import asyncio
import json
import os
import shutil

import pytest

from bot_plugins.social import move, notes as notes_module, service, store as store_module
from bot_plugins.social.store import Social
from core import store_backup
from core.bots import dm, model_gate
from tests import social_fakes as fakes
from tests.social_fakes import LINES, OLD, OLD_SETTINGS, files, material, old_topics

SHARED_KEPT = ("lines", "use_signals", "banned", "at", "enabled", "notify", "min_score", "language")
OWN_KEPT = ("reader", "voice", "language", "account")


@pytest.fixture(autouse=True)
def world(tmp_path, monkeypatch):
    monkeypatch.setenv("SWARM_WORKSPACE", str(tmp_path / "ws"))
    monkeypatch.setattr(model_gate, "blocked", lambda: "")
    monkeypatch.setattr(dm, "_owner_resolver", None)
    fakes.install_channels(monkeypatch, tmp_path / "books", "x", OLD)
    fakes.fresh_service(monkeypatch, here=False)


@pytest.fixture
def old(tmp_path) -> Social:
    return fakes.old_installation(tmp_path)


def not_work(kept: dict) -> dict:
    return {k: v for k, v in kept.items() if not k.startswith("work/")}


def old_files(social: Social) -> dict:
    """What was there before, without what only the move adds."""
    return {k: v for k, v in files(social.root / OLD).items() if k != "channel.json"}


def nothing_moved(social: Social, before: dict) -> None:
    assert social.moved() in ("moving", "failed") and not social.dir.exists()
    assert old_files(social) == before and not social.is_set_up() and social.topics() == []
    with pytest.raises(store_module.Refused) as e:
        social.save_settings({"lines": LINES}, first=True)
    assert e.value.code == "not_moved"
    with pytest.raises(store_module.Refused) as e:
        social.save_channel("x", {})
    assert e.value.code == "not_moved"


def everything_moved(social: Social, before: dict) -> None:
    assert social.moved() is None and social.is_set_up()
    assert old_files(social) == before, "the old files stay as they are"
    assert sorted(p.name for p in social.root.iterdir()) == ["shared", OLD]
    shared, own = social.settings(), social.channel_settings(OLD)
    assert {k: shared[k] for k in SHARED_KEPT} == {k: OLD_SETTINGS[k] for k in SHARED_KEPT}
    assert (shared["stance"], shared["links"]) == ("", []) and [s["id"] for s in shared["sources"]] == ["s-abcd"]
    assert own == {**{k: OLD_SETTINGS[k] for k in OWN_KEPT}, "on": True, "days": [0, 1, 2, 3, 4, 5, 6], "window": False}
    assert social.on() == [OLD] and social.timer_day() == "2026-05-04" and social.run() is None

    was, now = old_topics(), social.topics()
    assert [t["id"] for t in now] == [t["id"] for t in was], "in the order they are written in"
    for a, b in zip(was, now):
        same = {k: v for k, v in a.items() if k not in ("state", "was", "reason")}
        assert {k: b[k] for k in same} == same
        assert (b["not_before"], b["channels"], b["core"], b["questions"], b["waits"]) == (None, None, None, [], False)
    by = {t["id"]: t for t in now}
    assert [t["id"] for t in now if t["next"]] == ["topic-7"]
    assert [t["id"] for t in now if t["out"]] == ["topic-6"], "put away by the person: for no channel"
    at = {i: t["at"].get(OLD) for i, t in by.items() if t["at"]}
    assert {i: (row["state"], row["why"] and row["why"]["code"]) for i, row in at.items()} == {
        "topic-1": ("written", None), "topic-9": ("written", None), "topic-5": ("writing", None),
        "topic-3": ("dropped", "sources_dont_carry")}
    notes = {n["topic_id"]: n["id"] for n in social.notes(OLD).notes()}
    assert at["topic-1"]["note_id"] == notes["topic-1"] and at["topic-9"]["note_id"] == notes["topic-9"]


def test_everything_moves_and_nothing_is_lost(old):
    before = old_files(old)
    notes = {json.loads(v)["id"]: json.loads(v) for k, v in before.items() if k.endswith("note.json")}
    assert old.moved() == "moving" and move.move(old.root) is None
    everything_moved(old, before)
    store = old.notes(OLD)
    assert {n["id"]: {k: n[k] for k in notes[n["id"]]} for n in store.notes()} == notes, "each post, field by field"
    for note in store.notes():      # from before: readable, without the new fields, and never stale
        assert (note["core_version"], note["blocks"], note["sent"]) == (None, None, [])
    assert [c["text"] for c in store.comments()] == ["why?"]
    assert [f["id"] for f in store.findings()] == ["f3"], "what the person decided about a post stays, what code compared goes"
    snapshot = store_backup.list_snapshots(store_backup.stores_root())[-1]
    assert snapshot.complete and files(store_backup.data_dir(snapshot) / "Services/social" / OLD) == not_work(before)


def test_what_is_done_is_not_done_again(old, monkeypatch):
    move.move(old.root)
    old.save_settings({"banned": ["cure"]}, first=False)
    old.update_topic("topic-2", next=True)
    after = files(old.dir)
    monkeypatch.setattr(store_backup, "take", lambda *_a, **_k: pytest.fail("nothing is there to move"))
    assert move.move(old.root) is None and files(old.dir) == after
    assert Social(old.workspace).settings()["banned"] == ["cure"]


STEPS = ["backup", "channel.json", "settings.json", "topics.json", "run.json", "rename"]


@pytest.mark.parametrize("stop", STEPS)
def test_a_stop_at_any_step_leaves_the_old_files_in_force(old, monkeypatch, stop):
    before = old_files(old)
    write = notes_module._write

    def cut(path, data):
        if path.name == stop:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text('{"lines": [')      # half a file, as a power cut leaves it
            raise KeyboardInterrupt
        write(path, data)

    def no_rename(source, target, rename=os.rename):
        if target == old.dir:
            raise KeyboardInterrupt
        rename(source, target)
    with monkeypatch.context() as m, pytest.raises(KeyboardInterrupt):
        m.setattr(shutil, "rmtree", lambda *_a, **_k: None)        # the process is gone: nobody tidies
        m.setattr(notes_module, "_write", cut)
        if stop == "backup":
            m.setattr(store_backup, "take", lambda *_a, **_k: (_ for _ in ()).throw(KeyboardInterrupt))
        if stop == "rename":
            m.setattr(move.os, "rename", no_rename)
        move.move(old.root)
    nothing_moved(old, before)
    fakes.forget_backups()                  # of this very second; the next start is later
    assert move.move(old.root) is None      # what it does
    everything_moved(old, before)


def not_taken(_real):
    def take(*_a, **_k):
        raise store_backup.NotTaken("low disk")
    return take


def lacks(name, change=None):
    def bad(real):
        def take(*a, **k):
            taken = real(*a, **k)
            file = next((store_backup.stores_root() / taken.snapshot).rglob(name))
            data = file.read_bytes()
            file.unlink()               # a hard link: never written through
            if change:
                file.write_bytes(change(data))
            return taken
        return take
    return bad


@pytest.mark.parametrize("bad", [
    not_taken, lacks("note.json"), lacks("01.png"), lacks("topics.json", lambda d: d.replace(b"Claim 1", b"Claim 9"))],
    ids=["not_taken", "lacks_a_post", "lacks_a_picture", "holds_other_bytes"])
async def test_without_a_good_backup_nothing_moves_until_it_is_tried_again(old, monkeypatch, bad):
    before = old_files(old)
    with monkeypatch.context() as m:
        m.setattr(store_backup, "take", bad(store_backup.take))
        assert move.move(old.root) == "failed"
    nothing_moved(old, before)
    fakes.forget_backups()
    service._state.here = True
    assert (await service.move_again(old))["moved"] == "moving"
    await service._state.moving
    assert old.moved() is None and old.topic("topic-5")["at"] == {}, "no post of it stands: open again"
    assert old_files(old) == {k: v for k, v in before.items() if not k.startswith("work/")}


def test_what_was_changed_while_it_was_backed_up_is_not_overlooked(old, monkeypatch):
    real = store_backup.take

    def take(*a, **k):
        taken = real(*a, **k)
        notes_module._write(old.root / OLD / "settings.json", {**OLD_SETTINGS, "at": "09:00", "sources": []})
        return taken
    monkeypatch.setattr(store_backup, "take", take)
    assert move.move(old.root) == "failed" and not old.dir.exists()
    monkeypatch.setattr(store_backup, "take", real)
    fakes.forget_backups()
    assert move.move(old.root) is None and old.settings()["at"] == "09:00"


@pytest.mark.parametrize("name", ["settings.json", "topics.json"])
def test_an_old_file_that_is_no_json_is_named_and_the_rest_moves(old, name):
    (old.root / OLD / name).write_text('{"lines": [')
    assert move.move(old.root) is None and old.moved() is None
    assert (old.root / OLD / name).read_text() == '{"lines": ['
    (aside,) = old.set_aside()
    assert aside.startswith(f"shared/{name}.corrupt-") and (old.root / aside).read_text() == '{"lines": ['
    if name == "topics.json":
        assert old.settings()["at"] == "07:30" and old.topics() == []
    else:       # to be set up again, and the topics are there
        assert not old.is_set_up() and len(old.topics()) == 9
        old.save_settings({"lines": OLD_SETTINGS["lines"]}, first=True)
        assert old.is_set_up() and len(old.topics()) == 9


def test_a_first_installation_has_nothing_to_move(tmp_path, monkeypatch):
    monkeypatch.setattr(store_backup, "take", lambda *_a, **_k: pytest.fail("nothing is there to move"))
    social = Social(tmp_path / "ws")
    assert social.moved() is None and move.move(social.root) is None and not social.root.exists()
    material(tmp_path)
    social.save_settings({"lines": LINES}, first=True)
    assert social.moved() is None


async def test_the_start_moves_first_and_a_day_with_its_post_gets_no_second_one(old, monkeypatch):
    clock, making = fakes.Clock(monkeypatch), fakes.install_making(monkeypatch)
    clock.set(15)           # the timer took its turn at 07:30, then SwarmAI was updated
    seen, tidy = [], Social.tidy
    monkeypatch.setattr(Social, "tidy", lambda self: (seen.append(self.moved()), tidy(self))[1])
    service.start(old)
    assert service.standing(old)["params"] == {"moved": "moving"}, "in the roster also while it moves"
    try:
        for _ in range(500):
            if service.here():
                break
            await asyncio.sleep(0.02)
        assert seen == [None] and making.asked == []
        await service.tick(old)
        assert making.asked == [], "no second post that day"
        clock.set(7, 30, day=5)
        await service.tick(old)
        await service._state.making["task"]
        assert [a["by"] for a in making.asked] == ["timer"]
    finally:
        await service.stop()


async def test_a_failed_move_leaves_the_bot_in_the_roster_making_nothing(old, monkeypatch):
    clock, making = fakes.Clock(monkeypatch), fakes.install_making(monkeypatch)
    clock.set(15, day=6)
    monkeypatch.setattr(store_backup, "take", not_taken(None))
    move.move(old.root)
    service._state.here = True
    await service.tick(old)
    with pytest.raises(store_module.Refused) as e:
        await service.make_now(old, by="person")
    assert e.value.code == "not_moved" and making.asked == []
    from bot_plugins.social.plugin import _rows
    (row,) = _rows()        # not "paused": the page would say that the person paused it
    assert (row.id, row.status, dict(row.params), row.waiting) == ("social", "online", {"moved": "failed"}, 1)
    page = service.overview(old)
    assert (page["moved"], page["set_up"], page["settings"], page["topics"]) == ("failed", False, None, [])


def test_put_away_by_the_person_stays_away_from_every_channel(old):
    move.move(old.root)
    old.save_channel("x", {})
    by = {t["id"]: t for t in old.topics()}
    assert by["topic-6"]["out"] and by["topic-6"]["at"] == {}, "the person's: nowhere, also in a channel that comes later"
    assert not by["topic-3"]["out"] and "x" not in by["topic-3"]["at"], "a run's: only there, so the other channel may take it"
