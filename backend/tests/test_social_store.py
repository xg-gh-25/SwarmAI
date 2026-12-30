"""What the Social Bot keeps (bot_plugins/social/store.py; docs/design/2026-12-31-social-bot.md, "What is kept").

What is tested: settings are checked whole, a change keeps what it does not name and refuses a name nobody knows;
the pool's order, its one next topic and its states for each channel; whether a block is the person's own is
decided here, whoever sends it, and a number has to stand in its source; the core's version; questions and answers;
two channels written at once lose nothing of each other in the run; a post keeps what is out, also over a restart;
what a stopped backend left; a file that is no JSON is named and stops nothing else.
Methodology: the real store over a tmp workspace, with made-up handbooks (tests/social_fakes.py).
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

import pytest

from bot_plugins.social import learning, store as store_module
from bot_plugins.social.notes import Invalid, NotFound, Refused
from bot_plugins.social.store import CHANNEL, SHARED, Social
from tests import social_fakes as fakes
from tests.social_fakes import post, ref, topic


@pytest.fixture
def social(tmp_path, monkeypatch) -> Social:
    fakes.install_channels(monkeypatch, tmp_path / "books")
    fakes.fresh_service(monkeypatch)
    return fakes.set_up(tmp_path)


def refused(code: str, fn, *args, **kwargs) -> dict:
    with pytest.raises((Refused, Invalid)) as e:
        fn(*args, **kwargs)
    assert e.value.code == code
    return e.value.params


# ── settings ──

def test_a_change_keeps_what_it_does_not_name(social):
    before = social.settings()
    assert set(before) == set(SHARED)
    social.save_settings({"stance": "No customer is named.", "links": ["https://example.org/me", "https://example.org/me"]}, first=False)
    assert social.settings() == {**before, "stance": "No customer is named.", "links": ["https://example.org/me"]}
    assert social.save_channel("x", {"days": [4, 0, 4]}) == {**CHANNEL, "days": [0, 4]}
    assert social.save_channel("xiaohongshu", {"window": True})["language"] == "zh", "the channel's own, until the person says another"
    merged = social.notes("xiaohongshu").settings()
    assert (merged["language"], merged["own_language"], merged["banned"], merged["window"]) == ("zh", "en", [], True)
    refused("set_up", social.save_settings, {}, first=True)


@pytest.mark.parametrize("change, field", [
    ({"voice": "a channel's"}, "voice"), ({"links": ["http://example.org"]}, "links[0]"), ({"links": "x"}, "links"), ({"stance": 3}, "stance"),
    ({"lines": []}, "lines"), ({"lines": [{"id": "A b", "name": "x"}]}, "lines[0].id"), ({"lines": [{"id": "a", "name": "x"}, {"id": "a", "name": "y"}]}, "lines[1].id"),
    ({"sources": [{"path": "/nowhere/at/all"}]}, "sources[0].path"), ({"sources": [{"path": "/"}]}, "sources[0].path"),
    ({"sources": [{"path": "/tmp", "pattern": "../*"}]}, "sources[0].pattern"), ({"at": "25:00"}, "at"), ({"min_score": 6}, "min_score"),
    ({"min_score": True}, "min_score"), ({"enabled": "yes"}, "enabled"), ({"banned": [1]}, "banned[0]")])
def test_the_shared_settings_are_checked_whole(social, change, field):
    before = social.settings()
    assert refused("invalid", social.save_settings, {"stance": "new", **change}, first=False)["field"] == field
    assert social.settings() == before


def test_a_source_keeps_its_id_only_with_its_folder(social, tmp_path):
    def save(*sources) -> list:
        return social.save_settings({"sources": list(sources)}, first=False)["sources"]
    (source,), other = social.settings()["sources"], tmp_path / "other"
    other.mkdir()
    assert save(source) == [source]
    (kept,) = save({**source, "path": str(other)})
    assert kept["id"] != source["id"]
    # its drive is not connected now: every other setting can still be changed, a new folder has to be there
    other.rmdir()
    assert social.save_settings({"at": "13:00"}, first=False)["sources"] == [kept]
    refused("invalid", save, {"path": str(other)})


@pytest.mark.parametrize("cid, change, field", [
    ("x", {"window": True}, "window"), ("x", {"days": [7]}, "days"), ("x", {"days": [True]}, "days"), ("x", {"on": 1}, "on"),
    ("x", {"language": "English"}, "language"), ("x", {"banned": []}, "banned"), ("x", [], "settings")])
def test_a_channels_settings_are_checked_whole(social, cid, change, field):
    before = social.channel_settings(cid)
    assert refused("invalid", social.save_channel, cid, change)["field"] == field
    assert social.channel_settings(cid) == before


def test_a_channel_needs_the_shared_part_first(social, tmp_path):
    fresh = Social(tmp_path / "other")
    refused("not_set_up", fresh.save_channel, "x", {})
    assert not fresh.root.exists() and fresh.on() == [] and fresh.notes("x").settings() == {}


# ── topics ──

def test_the_pool_keeps_its_order_and_one_next(social):
    a, b, c = (topic(social, n)["id"] for n in "abc")
    social.update_topic(c, next=True)
    assert [t["id"] for t in social.topics()] == [c, a, b]
    social.update_topic(b, next=True)
    assert [(t["id"], t["next"]) for t in social.topics()] == [(b, True), (c, False), (a, False)]
    social.update_topic(a, before=c)
    assert [t["id"] for t in social.topics()] == [b, a, c]
    social.update_topic(a, before=None)
    social.update_topic(b, out=True)
    assert [(t["id"], t["next"], t["out"]) for t in social.topics()] == [(b, False, True), (c, False, False), (a, False, False)]
    assert social.update_topic(b, next=True)["out"] is False, "marked next, it is wanted again"
    assert social.add_topics([{"line": "craft", "title": "again", "claim": "A!", "sources": [], "from": "person"}]) == [], "a claim once"
    for change, field in (({"channels": ["nowhere"]}, "channels"), ({"not_before": "tomorrow"}, "not_before"), ({"next": 1}, "next")):
        assert refused("invalid", social.update_topic, a, **change)["field"] == field
    got = social.update_topic(a, channels=["x", "x"], not_before="2026-05-06")
    assert (got["channels"], got["not_before"]) == (["x"], "2026-05-06")
    assert social.update_topic(a, channels=None, not_before=None)["channels"] is None
    with pytest.raises(NotFound):
        social.update_topic("none", out=True)
    with pytest.raises(ValueError):
        social.update_topic(a, at={})


def test_a_topic_stands_for_each_channel_on_its_own(social):
    a = topic(social)["id"]
    social.update_topic(a, next=True)
    social.stand(a, "x", "writing")
    assert social.topic(a)["next"], "a run that fails gives its place back"
    social.stand(a, "x", "written", note_id="n1")
    social.stand(a, "xiaohongshu", "skipped", why={"code": "left_out", "params": {"why": "no pictures"}})
    got = social.topic(a)
    assert {c: r["state"] for c, r in got["at"].items()} == {"x": "written", "xiaohongshu": "skipped"} and not got["next"]
    # written again and not finished: the post that stood is still its post
    social.stand(a, "x", "writing")
    social.stand(a, "x", "writing")
    assert social.stand(a, "x", None)["at"]["x"] == {"state": "written", "why": None, "note_id": "n1"}
    assert "xiaohongshu" not in social.stand(a, "xiaohongshu", None)["at"]
    with pytest.raises(ValueError):
        social.stand(a, "x", "ready")
    with pytest.raises(KeyError):
        social.stand(a, "nowhere", "written")


# ── the core and the questions ──

def block(kind="number", text="It is 85 times faster.", came="person", **more) -> dict:
    return {"kind": kind, "text": text, "holds_when": "", "from": came, **more}


def test_whether_a_block_is_the_persons_own_is_decided_here(social):
    a = topic(social)["id"]
    social.ask(a, [{"text": "How long?", "why": "No number."}])
    social.answer(a, {"q1": "It took 3 weeks and 40 calls."})
    source = ref(social)
    got = social.set_core(a, [
        block(came=source), block("steps", "First measure.", "answer:q1"), block("story", "It broke.", "person"),
        block("fact", "It is known.", source, own=True), block("number", "9000 stars", "signal:https://example.org/a", own=True)])["core"]
    assert [b["own"] for b in got["blocks"]] == [True, True, True, False, False], "what a sender says of it does not count"
    assert (got["version"], [b["id"] for b in got["blocks"]]) == (1, ["b1", "b2", "b3", "b4", "b5"])


@pytest.mark.parametrize("wrong, code, field", [
    (block(came="s-none:a.md"), "bad_source", "blocks[0].from"), (block(came="answer:q9"), "bad_source", "blocks[0].from"),
    (block(came=None), "bad_source", "blocks[0].from"), (block(came="signal:http://example.org"), "bad_source", "blocks[0].from"),
    (block("claim"), "invalid", "blocks[0].kind"), (block(text=" "), "invalid", "blocks[0].text"), ("text", "invalid", "blocks[0].kind")])
def test_a_block_names_where_it_comes_from(social, wrong, code, field):
    a = topic(social)["id"]
    assert refused(code, social.set_core, a, [wrong])["field"] == field and social.topic(a)["core"] is None


def test_a_number_stands_in_its_source(social):
    a, source = topic(social)["id"], ref(social)
    assert refused("number_unsourced", social.set_core, a, [block(text="It is 86 times faster.", came=source)])["number"] == "86"
    social.ask(a, [{"text": "How long?", "why": ""}])
    social.answer(a, {"q1": "40 calls"})
    refused("number_unsourced", social.set_core, a, [block(text="41 calls", came="answer:q1")])
    assert social.set_core(a, [block(text="85 times, on 2026.12.01", came=source), block(text="40 calls", came="answer:q1")])["core"]["version"] == 1


def test_the_core_has_a_version_and_an_older_look_changes_nothing(social):
    a, source = topic(social)["id"], ref(social)
    first = social.set_core(a, [block(came=source)], version=0)["core"]
    assert social.set_core(a, first["blocks"], version=1)["core"] == first, "nothing changed"
    assert refused("edited", social.set_core, a, [], version=0)["version"] == 1
    # a block that stands there is not asked again: its document may have gone since
    (fakes.Path(social.settings()["sources"][0]["path"]) / "a.md").unlink()
    got = social.set_core(a, [first["blocks"][0], block("limit", "Only in small teams.")], version=1)["core"]
    assert (got["version"], [b["id"] for b in got["blocks"]]) == (2, ["b1", "b2"])
    got = social.set_core(a, [block("limit", "Only once.", id="b1")], version=2)["core"]
    assert got["blocks"][0]["id"] == "b1" and got["version"] == 3


def test_questions_wait_and_answers_are_kept(social):
    a = topic(social)["id"]
    assert not social.topic(a)["waits"]
    assert social.ask(a, [{"text": f"Question {i}?", "why": ""} for i in range(3)])["waits"]
    refused("invalid", social.ask, a, [{"text": "?", "why": ""}] * 4)
    social.answer(a, {"q2": "Two."})
    asked = social.ask(a, [{"text": "Another?", "why": "It says so."}])["questions"]
    assert [(q["id"], q["answer"]) for q in asked] == [("q2", "Two."), ("q4", None)], "an answer stays, its id is given once"
    with pytest.raises(NotFound):
        social.answer(a, {"q1": "gone"})
    assert social.topic(a)["waits"] and not social.answer(a, {"q4": "Four."})["waits"]
    social.set_core(a, [block("fact", "Known.")])
    assert social.answer(a, {"q4": "Five."})["core"]["version"] == 2, "what was written before did not know it"
    social.answer(a, {"q4": ""})
    assert social.topic(a)["waits"]
    social.set_core(a, [block()])
    assert not social.topic(a)["waits"], "it has something only the person has"
    assert "waits" not in (social.dir / "topics.json").read_text()


def test_evidence_from_an_answer_follows_the_answer(social):
    a, came = topic(social)["id"], "answer:q1"
    social.ask(a, [{"text": "How long?", "why": ""}])
    social.answer(a, {"q1": "It took 47 hours, and 3 people."})
    social.set_core(a, [block("fact", "Known."), block("fact", "3 people.", came=came), block("number", "It took 47 hours.", came=came)])

    def said() -> list:
        return [(b["from"], b["text"], b["own"]) for b in social.topic(a)["core"]["blocks"][1:]]
    assert social.answer(a, {"q1": "It took 52 hours."})["core"]["version"] == 2 and said() == [(came, "It took 52 hours.", True)], "the person's own one goes on"
    social.answer(a, {"q1": ""})
    assert said() == [] and social.topic(a)["waits"], "taken back, it is no evidence and the question is open"
    social.answer(a, {"q1": "It took 60 hours."})
    social.set_core(a, [block("number", "It took 60 hours.", came=came)], read={"q1": "It took 60 hours."})
    assert store_module.unread(social.topic(a)) == []
    social.answer(a, {"q1": ""})
    assert store_module.unread(social.answer(a, {"q1": "It took 60 hours."})), "given again in the same words it is read again"
    # changed by the person, it is theirs: the answer does not touch it any more
    social.set_core(a, [block("number", "It took sixty hours.", came="person")])
    social.answer(a, {"q1": "It took 61 hours."})
    assert [b["text"] for b in social.topic(a)["core"]["blocks"]] == ["It took sixty hours."]


# ── the run ──

def test_two_channels_written_at_once_lose_nothing_of_each_other(social):
    run = social.set_run(by="timer", channels={"x": {}, "xiaohongshu": {}})
    assert run["channels"]["x"] == {"step": "writing", "result": None, "reason": None, "note_id": None}
    with ThreadPoolExecutor(8) as pool:
        list(pool.map(lambda i: social.set_run(channels={("x", "xiaohongshu")[i % 2]: {"note_id": f"n{i}"}}), range(20)))
        list(pool.map(lambda c: social.set_run(channels={c: {"step": "done"}}), ("x", "xiaohongshu")))
    rows = social.run()["channels"]
    assert {r["step"] for r in rows.values()} == {"done"} and all(r["note_id"] for r in rows.values())
    social.set_timer_day("2026-05-04")
    ended = social.set_run(result="made", step="done")
    assert ended["ended_at"] and ended["id"] == run["id"] and ended["timer_day"] == "2026-05-04"
    assert social.set_run(reason={"code": "x", "params": {}})["id"] == run["id"], "still about the one that ended"
    begun = social.set_run(by="person")
    assert begun["id"] != run["id"] and begun["channels"] == {} and social.timer_day() == "2026-05-04"


# ── posts ──

def test_a_thread_keeps_what_is_out_over_a_restart(social):
    store, link = social.notes("x"), "https://x.com/somebody/status/1"
    made = post(social, "x")["id"]
    assert refused("invalid", store.sent, made, 1, None)["field"] == "n", "one after another"
    assert refused("invalid", store.sent, made, 0, "https://example.org/1")["field"] == "url"
    store.sent(made, 0, f"{link}?s=20")
    again = Social(social.workspace)
    again.tidy()
    store = again.notes("x")
    got = store.note(made)
    assert got["state"] == "ready" and [(s["n"], s["url"]) for s in got["sent"]] == [(0, link)]
    refused("published", store.update_note, made, state="dropped")
    refused("published", store.update_note, made, posts=["other", "two", "three"])
    assert store.update_note(made, posts=["one", "new two", "three"])["posts"][1] == "new two"
    store.sent(made, 1, None)
    done = store.sent(made, 2, None)
    assert (done["state"], done["published_by"], len(done["sent"])) == ("published", "person", 3)
    assert store.sent(made, 1, link)["sent"][1]["url"] == link, "the link may come later"
    refused("state", store.update_note, made, state="dropped")
    back = store.update_note(made, state="ready")
    assert back["sent"] == [] and back["published_at"] is None, "taken back: nothing of it is out"


def test_a_form_of_one_text_is_out_at_once(social):
    store = social.notes("xiaohongshu")
    made = post(social, "xiaohongshu")["id"]
    assert store.sent(made, 0, "https://www.example.org/p/1")["state"] == "published"
    assert refused("state", store.sent, post(social, "xiaohongshu", "dropped")["id"], 0, None)["state"] == "dropped"


def test_a_file_that_is_no_json_is_named_and_stops_no_other_channel(social):
    a = topic(social)["id"]
    good, bad = post(social, "x")["id"], post(social, "xiaohongshu")["id"]
    red = social.root / "xiaohongshu"
    for name in ("channel.json", "comments.json", f"notes/{bad}/note.json"):
        (red / name).write_text("{")
    assert social.tidy() is None and social.on() == ["x"]
    assert social.notes("xiaohongshu").notes() == [] and [n["id"] for n in social.notes("x").notes()] == [good]
    assert social.notes("xiaohongshu").comments() == [] and social.topic(a)
    named = social.set_aside()
    assert len(named) == 3 and all(n.startswith("xiaohongshu/") and ".corrupt-" in n for n in named)


def test_what_a_stopped_backend_left(social):
    a, b, c = (topic(social, n)["id"] for n in "abc")
    old = post(social, "x", topic_id=b)["id"]
    social.stand(b, "x", "written", note_id=old)
    social.set_run(by="timer", topic_id=a, channels={"x": {}, "xiaohongshu": {"step": "done", "result": "ready"}})
    for t in (a, b, c):
        social.stand(t, "x", "writing")
    new = post(social, "x", "rejected", topic_id=a)["id"]
    post(social, "x", "rejected", topic_id=c)
    (social.work_dir / "r").mkdir(parents=True)
    cut = Social(social.workspace).tidy()
    assert (cut["result"], cut["reason"]["code"], cut["channels"]["x"]["result"], cut["channels"]["xiaohongshu"]["result"]) == (
        "failed", "interrupted", "failed", "ready")
    assert not social.work_dir.exists()
    at = {t["id"]: t["at"].get("x") for t in social.topics()}
    assert (at[a]["state"], at[a]["note_id"]) == ("written", new), "its post stands"
    assert (at[b]["state"], at[b]["note_id"]) == ("written", old), "as before it was written again"
    assert at[c] is None, "one sent back before this run is no post of it"
    assert social.tidy() is None


# ── findings ──

def test_what_the_person_decided_is_not_overwritten_by_a_refresh(social):
    store = social.notes("x")
    out = post(social, "x", "published")["id"]
    store.add_comments(out, [{"text": "why?"}, {"text": "why so?"}])
    store.change("comments", lambda rows: [r.update(kind="question") for r in rows] and rows[1].update(same_as=rows[0]["id"]))
    store.change("findings", lambda f: f.extend([
        {"id": "old", "about": "kind", "code": "better", "state": "applied", "params": {"group": "posts", "metric": "follows"}, "decided_at": None},
        {"id": "yes", "about": "line", "code": "better", "state": "applied", "params": {"group": "craft", "metric": "follows"}, "decided_at": "2026-05-01T08:00:00+08:00"}]))
    learning.refresh(store)
    asked = next(f for f in store.findings() if f["about"] == "asked")
    assert {f["id"] for f in store.findings()} == {asked["id"]}, "groups are not compared any more"
    decided = {"state": "suggested", "decided_at": "2026-05-02T08:00:00+08:00"}
    store.change("findings", lambda f: next(r for r in f if r["id"] == asked["id"]).update(decided))
    store.add_comments(out, [{"text": "and why?"}])
    store.change("comments", lambda rows: rows[2].update(kind="question", same_as=rows[0]["id"]))
    before = store.findings()
    learning.refresh(store)
    assert store.findings() == before
