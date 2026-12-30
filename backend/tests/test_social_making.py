"""How a topic becomes a post for each channel (bot_plugins/social: making, evidence, plan, writing, alike).

Method: the real store and channels on a temporary workspace, with made-up handbooks (``tests/social_fakes``).
The sessions are played by ``Sessions``, which keeps what each was given and what its folder held at that moment.
"""
from __future__ import annotations

import asyncio
import json
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from bot_plugins.social import alike, cards, checks, making, notes, service, sources, steps
from core import unattended
from core.bots import model_gate
from core.feature_map import runtime
from tests import social_fakes as fakes
from tests.social_fakes import COVER, PAGE

PICTURES, SHORT = "xiaohongshu", "x"
TEMPLATES = {PICTURES: "# Templates\n\n## what-broke\nOpens with what broke.\n\n## `how-we-do-it` How we do it\nOpens with the result.\n",
             SHORT: "# Templates\n\n## honest-count: A number\nOpens with the count.\n\n## small-story\nOpens in the middle.\n"}

DOC = "# The night it failed\nThe recovery code named the wrong field. It ran for 47 hours before anybody saw it. We review 12 changes a week now."
STORY = {"kind": "story", "whose": "person", "text": "The recovery code named the wrong field and ran for 47 hours.", "holds_when": "", "from": "s1:a.md"}
COUNT = {"kind": "number", "whose": "person", "text": "We review 12 changes a week now.", "holds_when": "", "from": "s1:a.md"}
GENERAL = {**STORY, "kind": "fact", "whose": "others", "text": "The recovery code named the wrong field."}
CORE = {"blocks": [STORY, COUNT], "questions": [{"text": "When did it fail?", "why": "A case is missing."}]}
PLAN = {"channels": {PICTURES: {"write": True, "template": "what-broke", "angle": "Open with the night.", "blocks": ["b1", "b2"]},
                     SHORT: {"write": True, "template": "honest-count", "angle": "Open with the count.", "blocks": ["b2"]}}}
PAGES_POST = {"title": "错了四十多个小时才发现", "title_form": "claim", "body": "恢复代码写错了一个字段，跑了 47 个小时没人发现。" * 6, "tags": ["代码评审"],
              "blocks": ["b1"], "cards": [COVER, {**PAGE, "paras": ["一个字段写错了。"]}]}
SHORT_POST = {"title": "The count", "posts": ["We review 12 changes a week now."], "blocks": ["b2"]}


def block(name: str, value) -> str:
    return f"Done.\n\n```{name}\n{value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)}\n```\n"


def reviewed(note: dict, score: int = 9) -> dict:
    return {"score": score, "reason": "it holds", "changes": [{"what": "cut a line", "why": "anybody could say it"}], "note": note}


class Sessions:
    """What each session hands back, by its block and, for a post, its channel."""

    def __init__(self) -> None:
        self.answers = {"topics-json": [], "core-json": CORE, "plan-json": PLAN,
                        ("post-json", PICTURES): PAGES_POST, ("review-json", PICTURES): reviewed(PAGES_POST),
                        ("post-json", SHORT): SHORT_POST, ("review-json", SHORT): reviewed(SHORT_POST)}
        self.calls: "list[SimpleNamespace]" = []

    async def __call__(self, message, *, preamble, tools, read_scope, sealed, title):
        name = next(n for n in ("review-json", "post-json", "plan-json", "core-json", "topics-json") if f"```{n}" in message)
        root = Path(read_scope.roots[0])
        channel = title.split(":")[0]
        self.calls.append(SimpleNamespace(name=name, channel=channel, message=message, tools=tools, sealed=sealed, root=root, files={
            p.relative_to(root).as_posix(): p.read_text(encoding="utf-8") for p in root.rglob("*") if p.is_file()}))
        await asyncio.sleep(0)
        answer = self.answers.get((name, channel), self.answers.get(name))
        if callable(answer):
            answer = answer()
        if isinstance(answer, Exception):
            raise answer
        return answer if isinstance(answer, unattended.UnattendedRun) else unattended.UnattendedRun(text=block(name, answer))

    def names(self) -> "list[str]":
        return [c.name for c in self.calls]

    def brief(self, name: str, channel: str = "social") -> dict:
        return json.loads(next(c for c in reversed(self.calls) if (c.name, c.channel) == (name, channel)).files["brief.json"])


@pytest.fixture
def sessions(monkeypatch):
    played = Sessions()
    monkeypatch.setattr(unattended, "run_unattended", played)
    monkeypatch.setattr(model_gate, "note", lambda kind: kind)
    monkeypatch.setattr(runtime, "ensure", lambda: None)
    monkeypatch.setattr(runtime, "installed", lambda: True)
    monkeypatch.setattr(alike, "_ask", lambda prompt: {"reasoning": "", "pairs": []})

    def draw(new, out, **_kw):
        out.mkdir()
        for n in range(1, len(new) + 1):
            (out / f"{n:02d}.png").write_bytes(b"new")
    monkeypatch.setattr(cards, "draw", draw)
    return played


def pool(social, n: int) -> None:
    """*n* open topics with ids a test can name."""
    notes._write(social.dir / "topics.json", [])
    for i in range(n):
        fakes.topic(social, f"Claim {i}", title=f"Topic {i}", sources=["s1:a.md"])
    notes._write(social.dir / "topics.json", [{**t, "id": f"topic-{i}"} for i, t in enumerate(social._pool(), 1)])


@pytest.fixture
def social(tmp_path, sessions, monkeypatch):
    fakes.install_channels(monkeypatch, tmp_path / "books", PICTURES, SHORT)
    for channel, text in TEMPLATES.items():
        (tmp_path / "books" / channel / "templates.md").write_text(text)
    made = fakes.set_up(tmp_path, use_signals=False)
    (tmp_path / "material" / "a.md").write_text(DOC)
    settings = made.settings()
    notes._write(made.dir / "settings.json", {**settings, "sources": [{**settings["sources"][0], "id": "s1"}]})
    pool(made, 5)
    return made


def ended(run: dict, result: str, code: str = "", **params) -> None:
    assert (run["result"], run["step"]) == (result, "done") and run["ended_at"]
    assert run["reason"] == ({"code": code, "params": params} if code else None)


def only(social, channel: str) -> dict:
    (note,) = social.notes(channel).notes()
    return note


def at(social, topic_id: str = "topic-1") -> dict:
    return {i: row["state"] for i, row in social.topic(topic_id)["at"].items()}


# ── one topic, two posts ─────────────────────────────────────────────────────

async def test_a_topic_becomes_one_post_a_channel_from_its_own_blocks(social, sessions, monkeypatch):
    done, real = [], social.set_run
    monkeypatch.setattr(social, "set_run", lambda **kw: done.append(kw.get("step")) or real(**kw))
    social.update_topic("topic-3", next=True)
    run = await making.make(social, by="timer")
    ended(run, "made")
    assert run["topic_id"] == "topic-3" and sessions.names()[:2] == ["core-json", "plan-json"]
    pictures, short = only(social, PICTURES), only(social, SHORT)
    assert run["channels"] == {i: {"step": "done", "result": "ready", "reason": None, "note_id": n["id"]}
                               for i, n in ((PICTURES, pictures), (SHORT, short))}
    assert (pictures["state"], pictures["pages"], pictures["cards"][0], pictures["template"]) == ("ready", 2, COVER, "what-broke")
    assert (short["state"], short["kind"], short["posts"], short["angle"]) == ("ready", "posts", SHORT_POST["posts"], "Open with the count.")
    assert [b["id"] for b in pictures["blocks"]] == ["b1"] and short["blocks"][0]["text"] == COUNT["text"] and short["core_version"] == 1
    assert short["sources"] == [{"ref": "s1:a.md", "title": "The night it failed"}]
    topic = social.topic("topic-3")
    assert at(social, "topic-3") == {PICTURES: "written", SHORT: "written"} and topic["next"] is False
    assert [s for s in done if s] == ["material", "core", "plan", "channels", "done"]
    assert list(social.work_dir.iterdir()) == []


async def test_a_writer_sees_its_planned_blocks_and_nothing_else_of_the_topic(social, sessions):
    await making.make(social, by="person")
    folders = {(c.name, c.channel): c for c in sessions.calls}
    for (name, channel), call in folders.items():
        assert call.sealed and call.tools == unattended.READ_TOOLS
        if name in ("post-json", "review-json"):
            assert set(call.files) == {"brief.json", "guide.md", "template.md"} | ({"draft.json"} if name == "review-json" else set())
            assert "nobody saw" not in "".join(call.files.values()) and DOC not in "".join(call.files.values())
    brief = sessions.brief("post-json", SHORT)
    assert [b["id"] for b in brief["blocks"]] == ["b2"] and brief["plan"]["template"] == "honest-count"
    assert "small-story" not in folders["post-json", SHORT].files["template.md"]
    assert PAGES_POST["body"] not in json.dumps(brief, ensure_ascii=False)
    assert "min_score" not in "".join(c.message + "".join(c.files.values()) for c in sessions.calls)
    assert len({c.root for c in sessions.calls if c.name == "post-json"}) == 2


async def test_a_channel_left_out_says_why_and_takes_no_session(social, sessions):
    sessions.answers["plan-json"] = {"channels": {**PLAN["channels"], PICTURES: {"write": False, "why": "There is nothing to show."}}}
    run = await making.make(social, by="timer")
    ended(run, "made")
    why = {"code": "left_out", "params": {"why": "There is nothing to show."}}
    assert run["channels"][PICTURES] == {"step": "done", "result": "skipped", "reason": why, "note_id": None}
    assert social.topic("topic-1")["at"][PICTURES] == {"state": "skipped", "why": why, "note_id": None}
    assert social.notes(PICTURES).notes() == [] and not [c for c in sessions.calls if c.channel == PICTURES]
    await making.make(social, by="person", topic_id="topic-1", channels=[PICTURES])
    (asked,) = sessions.brief("plan-json")["channels"]
    assert asked["asked"] is True, "the person wants it all the same"


async def test_a_plan_that_leads_two_posts_alike_goes_back_once(social, sessions):
    alike_led = {"channels": {**PLAN["channels"], SHORT: {**PLAN["channels"][SHORT], "blocks": ["b1", "b2"]}}}
    plans = [alike_led, PLAN]
    sessions.answers["plan-json"] = lambda: plans.pop(0)
    ended(await making.make(social, by="timer"), "made")
    brief = sessions.brief("plan-json")
    assert brief["problems"] == [f"{SHORT}: leads with b1 as {PICTURES} does, and could lead with b2"] and brief["last_plan"] == alike_led["channels"]
    assert only(social, SHORT)["angle"] == "Open with the count." and sessions.names().count("plan-json") == 2
    again = {"channels": {SHORT: {**PLAN["channels"][SHORT], "blocks": ["b1", "b2"]}}}
    sessions.answers["plan-json"] = again
    sessions.calls.clear()
    ended(await making.make(social, by="person", topic_id="topic-1", channels=[SHORT], remark="again"), "made")
    assert sessions.names().count("plan-json") == 2, "nor as the post that stands elsewhere, and once is enough"
    plans = [alike_led, "{no json"]
    sessions.answers["plan-json"] = lambda: plans.pop(0)
    sessions.answers["review-json", SHORT] = reviewed({**SHORT_POST, "title": "Another count"})
    ended(await making.make(social, by="person", topic_id="topic-2", channels=[SHORT, PICTURES]), "made")


@pytest.mark.parametrize("wrong", [
    None, {"write": True, "template": "no-such", "angle": "x", "blocks": ["b1"]}, {"write": True, "template": "what-broke", "angle": "x", "blocks": ["b9"]},
    {"write": True, "template": "what-broke", "angle": "x", "blocks": []}, {"write": False}])
async def test_a_plan_that_cannot_be_followed_fails_its_channel_only(social, sessions, wrong):
    sessions.answers["plan-json"] = {"channels": {**PLAN["channels"], PICTURES: wrong}}
    run = await making.make(social, by="timer")
    ended(run, "made")
    assert run["channels"][PICTURES]["reason"] == {"code": "bad_answer", "params": {"step": "plan"}}
    assert at(social) == {SHORT: "written"}, "open again for the channel that failed"


@pytest.mark.parametrize("broken, code", [(OSError("disk"), "session_failed"), ("{no json", "bad_answer"),
                                          (unattended.UnattendedRun(stopped="error", code="OTHER", detail="x"), "session_failed")])
async def test_one_channels_trouble_stops_no_other(social, sessions, broken, code):
    sessions.answers["post-json", PICTURES] = broken
    run = await making.make(social, by="timer")
    ended(run, "made")
    assert (run["channels"][PICTURES]["result"], run["channels"][PICTURES]["reason"]["code"]) == ("failed", code)
    assert only(social, SHORT)["state"] == "ready" and at(social) == {SHORT: "written"}
    sessions.answers["post-json", SHORT] = broken
    run = await making.make(social, by="person", topic_id="topic-2", channels=[SHORT])
    assert run["result"] == "failed" and run["reason"]["code"] == code


async def test_a_model_out_of_reach_ends_the_run_waiting_with_everything_as_it_was(social, sessions):
    gone = unattended.UnattendedRun(stopped="error", code="CREDENTIALS_EXPIRED", detail="expired")
    for channel in (PICTURES, SHORT):
        sessions.answers["post-json", channel] = gone
    social.update_topic("topic-1", next=True)
    ended(await making.make(social, by="timer"), "waiting")
    assert at(social) == {} and social.topic("topic-1")["next"] is True
    sessions.answers["plan-json"] = {"channels": {**PLAN["channels"], PICTURES: {"write": False, "why": "No."}}}
    ended(await making.make(social, by="timer"), "waiting")
    assert social.topic("topic-1")["next"] is True, "the same topic is taken when the model is back"
    sessions.answers["plan-json"] = gone
    ended(await making.make(social, by="timer"), "waiting")


async def test_a_cancelled_run_leaves_no_folder_and_no_topic_in_writing(social, sessions, monkeypatch):
    real, started = sessions.__call__, asyncio.Event()

    async def hang(message, **kw):
        if "```post-json" in message:
            started.set()
            await asyncio.sleep(3600)
        return await real(message, **kw)
    monkeypatch.setattr(unattended, "run_unattended", hang)
    task = asyncio.create_task(making.make(social, by="person"))
    await started.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert at(social) == {} and list(social.work_dir.iterdir()) == []


# ── nothing first-hand, no post ──────────────────────────────────────────────

async def test_a_topic_with_nothing_of_the_persons_asks_and_the_next_one_is_taken(social, sessions, monkeypatch):
    real = sessions.__call__

    async def first_has_nothing(message, **kw):
        sessions.answers["core-json"] = {**CORE, "blocks": [GENERAL]} if kw["title"].endswith("Topic 0") else CORE
        return await real(message, **kw)
    monkeypatch.setattr(unattended, "run_unattended", first_has_nothing)
    run = await making.make(social, by="timer")
    ended(run, "made")
    assert run["topic_id"] == "topic-2" and at(social) == {}
    assert social.topic("topic-1")["questions"] == [{"id": "q1", "answer": None, "read": None, "text": "When did it fail?", "why": "A case is missing."}]


async def test_a_run_looks_into_three_topics_and_ends_with_their_questions(social, sessions):
    sessions.answers["core-json"] = {"blocks": [{**STORY, "whose": "others"}], "questions": CORE["questions"] * 5}
    run = await making.make(social, by="timer")
    ended(run, "asked")
    assert sessions.names() == ["core-json"] * 3 and len(social.topic("topic-1")["questions"]) == 3
    assert social.topic("topic-1")["core"]["blocks"][0]["kind"] == "fact", "what is not the person's is not first-hand"
    sessions.answers["core-json"] = CORE
    assert (await making.make(social, by="timer"))["topic_id"] == "topic-4", "a topic that waits is passed by"
    ended(await making.make(social, by="person", topic_id="topic-1", channels=[SHORT]), "asked")


async def test_an_answer_becomes_a_block_and_the_post_is_checked_against_it(social, sessions):
    sessions.answers["core-json"] = {"blocks": [GENERAL], "questions": CORE["questions"] * 2}
    await making.make(social, by="person", topic_id="topic-1")
    social.answer("topic-1", {"q1": "It cost us 33 hours in May.", "q2": "I do not know."})
    told = {"kind": "story", "whose": "person", "text": "It cost 33 hours in May.", "holds_when": "", "from": "answer:q1"}
    sessions.answers["core-json"] = {"blocks": [told], "questions": []}
    sessions.answers["plan-json"] = {"channels": {SHORT: {**PLAN["channels"][SHORT], "blocks": ["b2"]}}}
    post = {**SHORT_POST, "posts": ["One wrong field cost us 33 hours."]}
    sessions.answers["review-json", SHORT] = reviewed(post)
    ended(await making.make(social, by="person", topic_id="topic-1", channels=[SHORT]), "made")
    blocks = social.topic("topic-1")["core"]["blocks"]
    assert [(b["id"], b["from"], b["own"]) for b in blocks] == [("b1", "s1:a.md", False), ("b2", "answer:q1", True), ("b3", "answer:q2", False)]
    assert blocks[2]["text"] == "I do not know.", "no word of the person is lost"
    note = only(social, SHORT)
    assert (note["blocks"][0]["from"], note["sources"], note["problems"]) == (
        "answer:q1", [{"ref": "answer:q1", "title": "When did it fail?", "text": "It cost 33 hours in May."}], [])


async def test_what_does_not_stand_in_its_source_is_no_block(social, sessions):
    sessions.answers["core-json"] = {**CORE, "blocks": [
        {**STORY, "text": "It ran for 48 hours."}, {**STORY, "from": "s1:other.md"}, {**STORY, "kind": "tale"}, {**STORY, "text": 3}, "x",
        {**STORY, "kind": "quote", "text": "It ran for 47 hours, sadly."},
        {**STORY, "kind": "quote", "text": "“It ran for 47 hours before anybody saw it.”"}, COUNT]}
    await making.make(social, by="timer")
    assert [b["kind"] for b in social.topic("topic-1")["core"]["blocks"]] == ["quote", "number"]


async def test_a_claim_the_documents_deny_is_dropped_everywhere(social, sessions):
    sessions.answers["core-json"] = {"none": "They say the opposite."}
    ended(await making.make(social, by="person", topic_id="topic-1"), "nothing", "sources_dont_carry", why="They say the opposite.")
    assert at(social) == {PICTURES: "dropped", SHORT: "dropped"}


async def test_a_core_that_stands_is_not_collected_again(social, sessions):
    sessions.answers["plan-json"] = {"channels": {**PLAN["channels"], PICTURES: None}}
    await making.make(social, by="timer")
    sessions.calls.clear()
    sessions.answers["plan-json"] = PLAN
    run = await making.make(social, by="person", topic_id="topic-1", channels=[PICTURES])
    ended(run, "made")
    assert sessions.names() == ["plan-json", "post-json", "review-json"]
    (elsewhere,) = sessions.brief("plan-json")["channels"][0]["elsewhere"]
    assert elsewhere["channel"] == SHORT and elsewhere["opening"] == SHORT_POST["posts"][0], "the plan keeps away from the post that is there"


# ── the check of a post ──────────────────────────────────────────────────────

async def test_a_post_is_held_to_its_blocks_its_length_and_the_bar(social, sessions):
    sessions.answers["review-json", PICTURES] = reviewed(PAGES_POST, score=6)
    bad = {**SHORT_POST, "posts": ["We review 47 changes. " + "x" * 280, " "], "blocks": ["b2", "b1"]}
    sessions.answers["review-json", SHORT] = reviewed(bad)
    run = await making.make(social, by="timer")
    assert run["result"] == "nothing" and run["reason"]
    assert run["channels"][PICTURES]["reason"] == {"code": "score_low", "params": {"score": 6, "min": 7, "why": "it holds"}}
    problems = [("post_length", {"post": 1, "n": 302, "max": 280}), ("post_length", {"post": 2, "n": 0, "max": 280}),
                ("number_unsourced", {"number": "47"}), ("bad_source", {"ref": "b1"})]
    assert [(p["code"], p["params"]) for p in only(social, SHORT)["problems"]] == problems
    assert only(social, SHORT)["state"] == only(social, PICTURES)["state"] == "rejected"
    assert at(social) == {PICTURES: "written", SHORT: "written"}


async def test_a_good_post_a_program_refuses_is_mended_once(social, sessions):
    long = {**SHORT_POST, "posts": ["We review 12 changes a week now. " + "x" * 280]}
    answers = [reviewed(long), reviewed(SHORT_POST, score=8)]
    sessions.answers["review-json", SHORT] = lambda: answers.pop(0)
    run = await making.make(social, by="timer")
    assert run["channels"][SHORT]["result"] == "ready" and only(social, SHORT)["posts"] == SHORT_POST["posts"]
    assert len(only(social, SHORT)["review"]["changes"]) == 2
    second = [c for c in sessions.calls if (c.name, c.channel) == ("review-json", SHORT)][1]
    assert json.loads(second.files["draft.json"])["posts"] == long["posts"]
    assert json.loads(second.files["brief.json"])["problems"] == [{"code": "post_length", "params": {"post": 1, "n": 313, "max": 280}}]
    answers = [reviewed(long), "{no json"]
    run = await making.make(social, by="person", topic_id="topic-2", channels=[SHORT])
    assert run["channels"][SHORT]["reason"]["code"] == "check_failed" and run["channels"][SHORT]["note_id"], "kept, with why"


def test_the_check_of_posts(social):
    store = social.notes(SHORT)
    own = {"id": "b1", "kind": "number", "text": "12 changes a week, 2026-05-01", "holds_when": "among 30 people", "from": "answer:q1", "own": True}
    note = {"id": None, "kind": "posts", "title": "99 in a list only", "body": "", "tags": [], "cards": [], "posts": ["12 changes, 30 people."],
            "topic_id": None, "sources": [], "core_version": 1, "blocks": [own]}

    def found(**changes):
        return [(p["code"], p["params"]) for p in checks.problems(store, {**note, **changes}, by_person=False)]
    assert found() == []
    assert found(posts=["字" * 141]) == [("post_length", {"post": 1, "n": 282, "max": 280})], "as the channel counts"
    assert found(posts=["x"] * 7) == [("posts_count", {"n": 7, "max": 6})]
    assert found(blocks=[]) == [("no_source", {}), ("number_unsourced", {"number": "12"}), ("number_unsourced", {"number": "30"})]
    assert found(blocks=[{**own, "own": False}]) == [("no_source", {})]
    social.save_settings({"links": ["https://me.example.org/25"], "banned": ["synergy"]}, first=False)
    assert found(posts=["See https://me.example.org/25, it has more."]) == []
    assert found(posts=["详见：https://me.example.org/25。", "(https://me.example.org/25) 有 12，300 没有"])[0] == ("number_unsourced", {"number": "300"})
    for own_link in ("全文 https://me.example.org/25，AI 部分", "（https://me.example.org/25）GitHub", "https://me.example.org/25！AI"):
        assert found(posts=[own_link]) == []
    for other in ("https://me.example.org/25/other", "https://evil.com/https://me.example.org/25", "https://me.example.org.evil.com", "https://x.com"):
        assert ("link", {}) in found(posts=[f"See {other}"])
    assert found(posts=["ok", "Synergy"]) == [("banned", {"word": "synergy", "where": "post", "post": 2})]
    assert checks.problems(store, {**note, "blocks": [], "posts": ["99 things"]}, by_person=True) == [], "the person's own words"
    old = {**note, "kind": "pages", "title": "A title of a note", "body": "b" * 130, "cards": [COVER], "posts": [], "core_version": None, "blocks": []}
    store = social.notes(PICTURES)
    assert [p["code"] for p in checks.problems(store, old, by_person=False)] == ["no_source"]
    assert checks.problems(store, {**old, "sources": [{"ref": "s1:a.md", "title": ""}]}, by_person=False) == [], "a note made before"


# ── write again ──────────────────────────────────────────────────────────────

async def test_written_again_the_new_post_takes_the_place_of_the_ready_one(social, sessions):
    await making.make(social, by="timer")
    first = only(social, SHORT)
    remark = "Start with the failure."
    sessions.answers["review-json", SHORT] = reviewed(SHORT_POST, score=5)
    run = await making.make(social, by="person", topic_id="topic-1", channels=[SHORT], remark=remark)
    assert run["result"] == "nothing" and run["reason"]
    assert social.notes(SHORT).note(first["id"])["state"] == "ready", "a weaker one takes no place"
    assert social.topic("topic-1")["at"][SHORT]["note_id"] == first["id"]
    sessions.answers["review-json", SHORT] = reviewed({**SHORT_POST, "posts": ["12 a week. That is what we review now."]})
    run = await making.make(social, by="person", topic_id="topic-1", channels=[SHORT], remark=remark)
    ended(run, "made")
    new = social.notes(SHORT).note(run["channels"][SHORT]["note_id"])
    assert (new["state"], new["remark"], social.notes(SHORT).note(first["id"])["state"]) == ("ready", remark, "dropped")
    brief = sessions.brief("post-json", SHORT)
    assert (brief["remark"], brief["post_before"], brief["openings"]) == (remark, {"posts": first["posts"]}, [])
    assert only(social, PICTURES)["state"] == "ready"


@pytest.mark.parametrize("out", ["published", "sent", "uploading"])
async def test_a_post_that_is_out_is_never_replaced(social, sessions, out):
    await making.make(social, by="timer")
    note = only(social, SHORT)
    social.notes(SHORT).update_note(note["id"], **({"sent": [{"n": 0, "url": None, "at": "x"}]} if out == "sent" else {"state": out}))
    sessions.calls.clear()
    run = await making.make(social, by="person", topic_id="topic-1", channels=[SHORT], remark="shorter")
    assert run["result"] == "nothing" and run["reason"]
    assert run["channels"][SHORT]["reason"]["code"] == ("uploading" if out == "uploading" else "published")
    assert sessions.calls == [] and only(social, SHORT)["id"] == note["id"]


# ── what the person does while a run works ────────────────────────────────────

def during(sessions, monkeypatch, name: str, act) -> None:
    """*act* once, while the session with the block *name* works."""
    real, done = sessions.__call__, []

    async def acts(message, **kw):
        answer = await real(message, **kw)
        if sessions.calls[-1].name == name and not done:
            done.append(act())
        return answer
    monkeypatch.setattr(unattended, "run_unattended", acts)


@pytest.mark.parametrize("change", ["sent", "edited"])
async def test_a_post_sent_or_edited_while_it_is_written_again_stands(social, sessions, monkeypatch, change):
    await making.make(social, by="timer")
    first, store = only(social, SHORT)["id"], social.notes(SHORT)
    fields = {"sent": [{"n": 0, "url": None, "at": "x"}]} if change == "sent" else {"edited_at": "2026-12-31T10:00:00+00:00"}
    during(sessions, monkeypatch, "post-json", lambda: store.update_note(first, **fields))
    ended(await making.make(social, by="person", topic_id="topic-1", channels=[SHORT], remark="shorter"), "nothing", "yours_stands")
    assert sorted((n["state"], n["id"] == first) for n in store.notes()) == [("dropped", False), ("ready", True)], "one waits, no other hides it"
    assert at(social)[SHORT] == "written"


@pytest.mark.parametrize("correct", [lambda b: [{**b, "text": "It cost us 13 hours."}], lambda b: []])
async def test_evidence_the_person_corrected_or_took_out_does_not_come_back(social, sessions, correct):
    """Their answer was read once; what it said stands nowhere any more."""
    sessions.answers["core-json"] = {"blocks": [GENERAL], "questions": CORE["questions"]}
    await making.make(social, by="person", topic_id="topic-1", channels=[SHORT])
    social.answer("topic-1", {"q1": "It cost us 33 hours."})
    sessions.answers["core-json"] = {"blocks": [{**STORY, "text": "It cost us 33 hours.", "from": "answer:q1"}, STORY], "questions": []}
    await making.make(social, by="person", topic_id="topic-1", channels=[SHORT])
    blocks = social.topic("topic-1")["core"]["blocks"]
    theirs = next(b for b in blocks if b["from"] == "answer:q1")
    service.edit_core(social, "topic-1", social.topic("topic-1")["core"]["version"], [b for b in blocks if b is not theirs] + correct(theirs))
    sessions.calls.clear()
    await making.make(social, by="person", topic_id="topic-1", channels=[SHORT], remark="again")
    assert not [b for b in social.topic("topic-1")["core"]["blocks"] if "33" in b["text"]] and "core-json" not in sessions.names()


async def test_an_answer_changed_while_its_first_evidence_is_taken_is_read_again_in_its_new_words(social, sessions, monkeypatch):
    social.ask("topic-1", CORE["questions"])        # no evidence yet, whose version would tell of the change
    social.answer("topic-1", {"q1": "It cost us 33 hours."})
    sessions.answers["core-json"] = {"blocks": [{**STORY, "text": "It cost us 33 hours.", "from": "answer:q1"}], "questions": []}
    during(sessions, monkeypatch, "core-json", lambda: social.answer("topic-1", {"q1": "It cost us 44 hours."}))
    await making.make(social, by="person", topic_id="topic-1", channels=[SHORT])
    assert social.topic("topic-1")["core"] is None
    sessions.answers["core-json"] = {"blocks": [{**STORY, "text": "It cost us 44 hours.", "from": "answer:q1"}], "questions": []}
    await making.make(social, by="person", topic_id="topic-1", channels=[SHORT])
    assert [b["text"] for b in social.topic("topic-1")["core"]["blocks"] if b["from"] == "answer:q1"] == ["It cost us 44 hours."]


async def test_a_block_typed_while_the_first_core_is_collected_stands(social, sessions, monkeypatch):
    typed = [{"id": "b1", "kind": "story", "text": "Mine.", "holds_when": "", "from": "person"}]
    during(sessions, monkeypatch, "core-json", lambda: social.set_core("topic-1", typed))
    sessions.answers["plan-json"] = {"channels": {i: {**row, "blocks": ["b1"]} for i, row in PLAN["channels"].items()}}
    await making.make(social, by="timer")
    assert [b["text"] for b in social.topic("topic-1")["core"]["blocks"]] == ["Mine."]


async def test_a_topic_put_away_while_a_run_works_is_not_written(social, sessions, monkeypatch):
    during(sessions, monkeypatch, "core-json", lambda: social.update_topic("topic-1", out=True))
    ended(await making.make(social, by="timer"), "nothing", "no_topic")
    assert at(social) == {}
    during(sessions, monkeypatch, "plan-json", lambda: social.stand("topic-2", SHORT, "dropped"))
    run = await making.make(social, by="timer")
    ended(run, "made")
    assert run["channels"][SHORT]["reason"] == {"code": "put_away", "params": {}} and at(social, "topic-2") == {SHORT: "dropped", PICTURES: "written"}
    during(sessions, monkeypatch, "review-json", lambda: social.stand("topic-3", SHORT, "dropped"))
    await making.make(social, by="person", topic_id="topic-3", channels=[SHORT])
    assert at(social, "topic-3") == {SHORT: "dropped"}, "said while it was written, and it holds"


@pytest.mark.parametrize("chosen", [None, [SHORT, PICTURES]])
async def test_a_channel_dropped_while_a_named_topics_evidence_is_collected_stays_dropped(social, sessions, monkeypatch, chosen):
    during(sessions, monkeypatch, "core-json", lambda: social.stand("topic-1", SHORT, "dropped"))
    ended(await making.make(social, by="person", topic_id="topic-1", channels=chosen), "made")
    assert at(social) == {SHORT: "dropped", PICTURES: "written"} and social.notes(SHORT).notes() == []


async def test_an_answer_given_while_the_core_is_collected_is_read_next_time(social, sessions, monkeypatch):
    sessions.answers["core-json"] = {"blocks": [GENERAL], "questions": CORE["questions"] * 2}
    await making.make(social, by="person", topic_id="topic-1", channels=[SHORT])
    social.answer("topic-1", {"q1": "I do not know."})
    during(sessions, monkeypatch, "core-json", lambda: social.answer("topic-1", {"q2": "It cost us 33 hours."}))
    ended(await making.make(social, by="person", topic_id="topic-1", channels=[SHORT]), "asked")
    assert [q["answer"] for q in social.topic("topic-1")["questions"]] == ["I do not know.", "It cost us 33 hours."], "and nothing more is asked"
    await making.make(social, by="person", topic_id="topic-1", channels=[SHORT])
    assert [a["answer"] for a in sessions.brief("core-json")["answers"]] == ["I do not know.", "It cost us 33 hours."]


async def test_a_second_round_of_questions_reads_its_answers(social, sessions):
    sessions.answers["core-json"] = {"blocks": [GENERAL], "questions": CORE["questions"]}
    for said in ("I do not know.", "It cost us 33 hours."):
        await making.make(social, by="person", topic_id="topic-1", channels=[SHORT])
        social.answer("topic-1", {social.topic("topic-1")["questions"][-1]["id"]: said})
    sessions.answers["core-json"] = {"blocks": [{**STORY, "text": "It cost us 33 hours.", "from": "answer:q2"}], "questions": []}
    await making.make(social, by="person", topic_id="topic-1", channels=[SHORT])
    assert [a["answer"] for a in sessions.brief("core-json")["answers"]] == ["It cost us 33 hours."]
    assert [(b["text"], b["from"]) for b in social.topic("topic-1")["core"]["blocks"][-2:]] == [
        ("I do not know.", "answer:q1"), ("It cost us 33 hours.", "answer:q2")]


# ── what is due, and which topic ─────────────────────────────────────────────

async def test_only_channels_that_are_due_get_a_post(social, sessions):
    social.save_channel(PICTURES, {"days": []})
    sessions.answers["plan-json"] = {"channels": {SHORT: PLAN["channels"][SHORT]}}
    await making.make(social, by="timer")
    assert at(social) == {SHORT: "written"} and making.due(social, SHORT) == "has_note_today"
    sessions.calls.clear()
    ended(await making.make(social, by="timer"), "nothing", "none_due")
    assert sessions.calls == []
    social.save_channel(SHORT, {"on": False})
    ended(await making.make(social, by="timer"), "nothing", "not_today")
    social.save_channel(PICTURES, {"on": False})
    ended(await making.make(social, by="timer"), "nothing", "no_channel")
    social.save_channel(PICTURES, {"days": list(range(7)), "on": True})
    sessions.answers["plan-json"] = PLAN
    run = await making.make(social, by="timer")
    assert run["topic_id"] == "topic-1" and at(social) == {SHORT: "written", PICTURES: "written"}, "still open for the other channel"


async def test_topics_out_not_today_or_for_another_channel_are_passed_by(social, sessions):
    social.save_channel(PICTURES, {"on": False})
    sessions.answers["plan-json"] = {"channels": {SHORT: PLAN["channels"][SHORT]}}
    social.update_topic("topic-1", out=True)
    social.update_topic("topic-2", not_before="2999-01-01")
    social.update_topic("topic-3", channels=[PICTURES])
    social.stand("topic-4", SHORT, "dropped")
    assert (await making.make(social, by="timer"))["topic_id"] == "topic-5"


async def test_topics_are_proposed_when_few_are_open(social, sessions):
    pool(social, 0)
    good = {"line": "craft", "title": "New", "claim": "A new claim", "sources": ["s1:a.md", "s1:none.md"]}
    sessions.answers["topics-json"] = [good, {**good, "sources": ["s1:none.md"]}, "x"]
    ended(await making.make(social, by="timer"), "made")
    assert [(t["title"], t["sources"]) for t in social.topics()] == [("New", ["s1:a.md"])]
    pool(social, 0)
    sessions.answers["topics-json"] = OSError("x")
    with pytest.raises(OSError):
        await making.make(social, by="person", channels=[SHORT])


# ── too alike ────────────────────────────────────────────────────────────────

async def test_posts_that_are_alike_say_so_at_the_later_one(social, sessions, monkeypatch):
    seen = []
    monkeypatch.setattr(alike, "_ask", lambda prompt: seen.append(prompt) or {"reasoning": "", "pairs": [
        {"first": SHORT, "second": PICTURES, "how": "opening"}, {"first": "nobody", "second": SHORT, "how": "order"}]})
    await making.make(social, by="timer")
    later = max((only(social, PICTURES), PICTURES), (only(social, SHORT), SHORT), key=lambda p: p[0]["made_at"])[1]
    other = SHORT if later == PICTURES else PICTURES
    assert (only(social, later)["alike"], only(social, other)["alike"]) == (other, None)
    assert SHORT_POST["posts"][0] in seen[0] and PAGES_POST["cards"][1]["title"] in seen[0]
    monkeypatch.setattr(alike, "_ask", lambda prompt: {"reasoning": "", "pairs": []})
    await making.make(social, by="person", topic_id="topic-1", channels=[other], remark="another way")
    assert only(social, later)["alike"] is None, "what it was too close to is gone"


async def test_a_comparison_that_fails_takes_no_post_away(social, sessions, monkeypatch):
    def broken(prompt):
        raise RuntimeError("no model")
    monkeypatch.setattr(alike, "_ask", broken)
    ended(await making.make(social, by="timer"), "made")
    assert only(social, SHORT)["state"] == "ready"


def test_the_rules_hold_the_shared_text_once():
    truth = steps.rules("truth")
    for name in ("writer", "reviewer", "core"):
        text = steps.rules(name)
        assert truth in text and "{{" not in text, name


# ── a session, its answer, and the threads ───────────────────────────────────

async def test_half_a_character_is_dropped_from_a_post(social, sessions):
    half = json.dumps({**SHORT_POST, "posts": [f"{SHORT_POST['posts'][0]}\ud83d"]})
    sessions.answers["post-json", SHORT] = half                 # it goes on to the reviewer as a file
    sessions.answers["review-json", SHORT] = json.dumps(reviewed(json.loads(half)))
    await making.make(social, by="person", topic_id="topic-1", channels=[SHORT])
    assert only(social, SHORT)["posts"] == SHORT_POST["posts"]


async def test_no_drawing_program_fails_only_what_has_pages(social, sessions, monkeypatch):
    def none():
        raise runtime.RuntimeUnavailable("no network")
    seen = []
    monkeypatch.setattr(runtime, "installed", lambda: False)
    monkeypatch.setattr(runtime, "ensure", lambda: seen.append(social.run()["installing"]) or none())
    run = await making.make(social, by="person")
    assert run["result"] == "made" and seen == [True] and run["installing"] is False
    assert run["channels"][PICTURES]["reason"] == {"code": "runtime_missing", "params": {"detail": "no network"}}
    assert ("post-json", PICTURES) not in [(c.name, c.channel) for c in sessions.calls], "no model is asked for it"


async def test_a_session_without_an_end_is_ended(social, sessions, monkeypatch):
    async def hang(*_a, **_kw):
        await asyncio.sleep(3600)
    monkeypatch.setattr(unattended, "run_unattended", hang)
    monkeypatch.setattr(steps, "SESSION_LIMIT_S", 0.05)
    ended(await making.make(social, by="person"), "failed", "session_failed", step="core", detail="no end within 0 minutes")


async def test_folders_that_do_not_answer_end_the_run(social, sessions, monkeypatch):
    monkeypatch.setattr(sources, "documents", lambda *_a, **_kw: time.sleep(1.5))
    monkeypatch.setattr(steps, "FOLDER_LIMIT_S", 0.5)
    ended(await making.make(social, by="person"), "failed", "session_failed", step="material", detail="the listed folders do not answer")
    assert not any(social.work_dir.iterdir())


async def test_a_cancel_waits_for_the_thread_that_writes_before_it_clears(social, sessions, monkeypatch):
    drawing = threading.Event()

    def slow(new, out, **_kw):
        drawing.set()
        time.sleep(0.3)
        out.mkdir(parents=True)
    monkeypatch.setattr(cards, "draw", slow)
    task = asyncio.create_task(making.make(social, by="person", topic_id="topic-1", channels=[PICTURES]))
    while not drawing.is_set():
        await asyncio.sleep(0.01)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    await asyncio.sleep(0.4)
    assert not any(social.work_dir.iterdir())


@pytest.fixture(scope="module")
def installed_browser() -> str:     # module scope: before conftest pins the app data folder
    return fakes.installed_runtime() or pytest.skip("the pinned browser is not installed on this machine")


REAL = {(m, n): getattr(m, n) for m, n in ((runtime, "ensure"), (runtime, "installed"), (cards, "draw"))}


async def test_from_a_topic_to_real_pages_on_disk(installed_browser, social, sessions, monkeypatch):
    from PIL import Image
    for (module, name), real in REAL.items():
        monkeypatch.setattr(module, name, real)
    monkeypatch.setenv("SWARM_FEATURE_MAP_RUNTIME", installed_browser)
    run = await making.make(social, by="person", topic_id="topic-1", channels=[PICTURES])
    made = only(social, PICTURES)
    assert (run["result"], made["state"], made["pages"], made["problems"]) == ("made", "ready", 2, [])
    for n in (1, 2):
        with Image.open(social.notes(PICTURES).page(made["id"], n)) as im:
            assert im.size == (1080, 1440) and len(im.convert("RGB").getcolors(1 << 24)) > 50
