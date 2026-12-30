"""How a note is made (bot_plugins/publishing/making).

Method: the real store on a temporary workspace. The sessions are played by ``Sessions``, which keeps what
each was given and what its folder held at that moment. The pages are faked but in the test that
goes from the service to a note on disk (skipped where the pinned browser is not installed).
"""
from __future__ import annotations

import asyncio
import json
import os
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image

from core import unattended
from core.bots import model_gate
from core.feature_map import runtime
from bot_plugins.publishing import cards, checks, making, service, sources, steps
from bot_plugins.publishing.store import Refused
from tests.social_fakes import COVER, PAGE, PLATFORM, change, flow_store, installed_runtime, topic, write

NOTE = {"title": "瓶颈只是搬了家", "title_form": "contrast", "body": "写代码快了 85 倍，等的时间更长。" * 7, "tags": ["#研发 效能"],
        "sources": ["A"], "cards": [COVER, PAGE]}
GOOD = {"score": 9, "reason": "站得住", "changes": [{"what": "删了一句", "why": "来源没有说"}], "note": NOTE}
#: what ``sessions`` replaces, for the one test that draws
REAL = {(m, n): getattr(m, n) for m, n in ((runtime, "ensure"), (runtime, "installed"), (cards, "draw"))}


def saved(note: dict, **fields) -> dict:
    """*note* as the store takes one."""
    return {"line": "flow", "title": note["title"], "body": note["body"], "state": "ready", **fields}


def block(name: str, value) -> str:
    return f"想好了。\n\n```{name}\n{value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)}\n```\n"


class Sessions:
    """What each session hands back, by the block it is asked for, and what it was given."""

    def __init__(self):
        self.ref = {}           # what a test calls "A" or "B" -> the source's ref
        self.answers = {"note-json": block("note-json", NOTE), "review-json": block("review-json", GOOD), "topics-json": block("topics-json", [])}
        self.calls: "list[SimpleNamespace]" = []

    async def __call__(self, message, *, preamble, tools, read_scope, sealed, title):
        name = next(n for n in self.answers if f"```{n}" in message)
        root = Path(read_scope.roots[0])
        self.calls.append(SimpleNamespace(name=name, message=message, tools=tools, scope=read_scope, sealed=sealed, root=root, files={
            p.relative_to(root).as_posix(): p.read_text(encoding="utf-8") for p in root.rglob("*") if p.is_file()}))
        answer = self.answers[name]
        if isinstance(answer, Exception):
            raise answer
        if isinstance(answer, unattended.UnattendedRun):
            return answer
        for short, ref in self.ref.items():
            answer = answer.replace(f'"{short}"', f'"{ref}"')
        return unattended.UnattendedRun(text=answer)

    def of(self, name: str) -> SimpleNamespace:
        return next(c for c in self.calls if c.name == name)


@pytest.fixture
def sessions(monkeypatch):
    played = Sessions()
    monkeypatch.setattr(unattended, "run_unattended", played)
    monkeypatch.setattr(model_gate, "note", lambda kind: kind)
    monkeypatch.setattr(runtime, "installed", lambda: True)
    monkeypatch.setattr(runtime, "ensure", lambda: None)

    def fake_draw(new, out, **_kw):
        out.mkdir()
        for n in range(1, len(new) + 1):
            (out / f"{n:02d}.png").write_bytes(b"new")
    monkeypatch.setattr(cards, "draw", fake_draw)
    return played


@pytest.fixture
def store(tmp_path, sessions, monkeypatch):
    made = flow_store(tmp_path)
    sessions.ref["A"] = write(made, "a.md", "# 评审的瓶颈\n写得快了 85 倍。")
    for n in range(5):
        topic(made, sources=[sessions.ref["A"]], claim=f"瓶颈在评审，说法 {n}")
    made.steps, real = [], made.set_run

    def set_run(**changes):
        made.steps.append(real(**changes)["step"])
        return made.run()
    monkeypatch.setattr(made, "set_run", set_run)
    return made


def ids(store, *state):
    return [t["id"] for t in store.topics() if not state or t["state"] in state]


def no_topics(store):
    (store.root / "topics.json").unlink()


def ended(run: dict, result: str, code: str = "", **params):
    assert (run["result"], run["step"]) == (result, "done") and run["ended_at"]
    assert run["reason"] == ({"code": code, "params": params} if code else None)


def nothing_left(store):
    assert list(store.work_dir.iterdir()) == []


# ── a note ───────────────────────────────────────────────────────────────────

async def test_a_topic_becomes_a_ready_note_with_its_pages(store, sessions):
    sessions.answers["review-json"] = block("review-json", {**GOOD, "note": {**NOTE, "cards": [{**COVER, "html": "<b>"}, PAGE]}})
    second = ids(store)[1]
    run = await making.make(store, by="person", topic_id=second)
    ended(run, "ready")
    note = store.note(run["note_ids"][0])
    assert (note["state"], note["score"], note["pages"], note["topic_id"], note["line"]) == ("ready", 9, 2, second, "flow")
    assert note["cards"] == [COVER, PAGE]
    assert (note["tags"], note["problems"], note["form"]) == (["研发效能"], [], {"cover": "big", "title": "contrast"})
    assert note["sources"] == [{"ref": sessions.ref["A"], "title": "评审的瓶颈"}]
    assert note["review"] == {"changes": GOOD["changes"], "reason": "站得住"}
    assert sorted(p.name for p in (store.note_dir(note["id"]) / "pages").iterdir()) == ["01.png", "02.png"]
    assert run["topic_id"] == second and (store.topic(second)["state"], store.topic(second)["was"]) == ("writing", "open")
    assert list(dict.fromkeys(store.steps)) == ["material", "writing", "review", "pages", "done"]
    nothing_left(store)


async def test_a_session_reads_the_runs_folder_and_nothing_else(store, sessions, tmp_path):
    outside = tmp_path / "secret.md"
    outside.write_text("# 评审 瓶颈 secret")
    os.symlink(outside, tmp_path / "material" / "link.md")
    first, *_, last = ids(store)
    folder = sessions.ref["A"].removesuffix("a.md")
    store.update_topic(first, sources=[sessions.ref["A"], f"{folder}../secret.md", f"{folder}link.md", f"{folder}{outside}"])
    store.update_topic(last, state="dropped")     # four are open: a session proposes first
    run = await making.make(store, by="person")
    assert [c.name for c in sessions.calls] == ["topics-json", "note-json", "review-json"]
    for call in sessions.calls:
        assert call.scope == unattended.ReadScope(roots=(str(store.work_dir / run["id"]),), workspace=str(tmp_path / "ws"))
        assert call.sealed is True and call.tools == unattended.READ_TOOLS
        assert set(call.files) == {"brief.json", "sources/01.md"} | ({"draft.json"} if call.name == "review-json" else set())
        assert not any("secret" in text for text in call.files.values())
    nothing_left(store)


async def test_the_next_topic_goes_before_the_first_open_and_a_used_claim_is_passed_over(store, sessions):
    first, second, _, fourth, _ = ids(store)
    store.update_topic(fourth, state="next")
    assert (await making.make(store, by="person"))["topic_id"] == fourth
    store.update_topic(fourth, state="written")
    store.new_note(saved(NOTE, title="另外一个标题", topic_id=first))
    assert (await making.make(store, by="person"))["topic_id"] == second


# ── no note, and why ─────────────────────────────────────────────────────────

async def test_a_review_below_the_bar_rejects_with_its_reason(store, sessions):
    sessions.answers["review-json"] = block("review-json", {**GOOD, "score": 7, "reason": "人人都这么说"})
    run = await making.make(store, by="timer")
    ended(run, "rejected", "score_low", score=7, min=8, why="人人都这么说")
    note = store.note(run["note_ids"][0])
    assert (note["state"], note["pages"], note["review"]["reason"]) == ("rejected", 0, "人人都这么说")
    assert not (store.note_dir(note["id"]) / "pages").exists()
    assert all("min_score" not in text for c in sessions.calls for text in (c.message, *c.files.values()))


async def test_a_problem_a_check_finds_rejects(store, sessions):
    sessions.answers["review-json"] = block("review-json", {**GOOD, "note": {**NOTE, "body": NOTE["body"] + "一共 77 个。", "sources": ["A", "B"]}})
    sessions.ref["B"] = sessions.ref["A"].replace("a.md", "gone.md")
    run = await making.make(store, by="person")
    found = [{"code": "bad_source", "params": {"ref": sessions.ref["B"]}}, {"code": "number_unsourced", "params": {"number": "77"}}]
    ended(run, "rejected", "check_failed", problems=found)
    note = store.note(run["note_ids"][0])
    assert note["problems"] == found and [s["ref"] for s in note["sources"]] == [sessions.ref["A"]], "kept, without what is no source"


async def test_a_source_the_session_was_not_given_does_not_count(store, sessions):
    sessions.ref["B"] = write(store, "other.md", "# 天气\n77")
    sessions.answers["review-json"] = block("review-json", {**GOOD, "note": {**NOTE, "body": NOTE["body"] + "一共 77 个。", "sources": ["A", "B"]}})
    ended(await making.make(store, by="person"), "rejected", "check_failed", problems=[{"code": "bad_source", "params": {"ref": sessions.ref["B"]}}])


async def test_a_card_is_checked_as_it_will_be_read(store, sessions):
    change(store, banned=["Acme"])
    sessions.answers["review-json"] = block("review-json", {**GOOD, "note": {**NOTE, "cards": [{**COVER, "tag": "A\u0001cme"}, PAGE]}})
    run = await making.make(store, by="person")
    ended(run, "rejected", "check_failed", problems=[{"code": "banned", "params": {"word": "Acme", "where": "card", "card": 1}}])


async def test_pages_that_cannot_be_stored_leave_the_note_with_why(store, sessions, monkeypatch):
    def full(*_a, **_kw):
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(store, "swap_pages", full)
    run = await making.make(store, by="person")
    ended(run, "rejected", "check_failed", problems=[{"code": "no_pages", "params": {}}])
    note = store.note(run["note_ids"][0])
    assert (note["state"], note["problems"]) == ("rejected", [{"code": "no_pages", "params": {}}])


async def test_a_topic_asked_for_that_has_its_note_costs_no_session(store, sessions):
    second = ids(store)[1]
    store.new_note(saved(NOTE, topic_id=second))
    run = await making.make(store, by="person", topic_id=second)
    ended(run, "nothing", "check_failed", problems=[{"code": "claim_used", "params": {"title": NOTE["title"]}}])
    assert sessions.calls == []


async def test_a_page_that_cannot_be_drawn_rejects_and_a_machine_that_cannot_draw_fails(store, sessions, monkeypatch):
    def broken(*_a, **_kw):
        raise cards.DrawFailed("draw_failed", "no memory")
    monkeypatch.setattr(cards, "draw", broken)
    run = await making.make(store, by="person")
    ended(run, "failed", "draw_failed", detail="no memory")
    assert run["note_ids"] == store.notes() == []

    def problem(*_a, **_kw):
        raise cards.CardProblem("glyph_missing", {"card": 2})
    monkeypatch.setattr(cards, "draw", problem)
    run = await making.make(store, by="person")
    ended(run, "rejected", "check_failed", problems=[{"code": "glyph_missing", "params": {"card": 2}}])
    assert store.note(run["note_ids"][0])["state"] == "rejected"
    nothing_left(store)


async def test_sources_that_do_not_carry_the_claim_end_the_run(store, sessions):
    sessions.answers["note-json"] = block("note-json", {"none": "没有例子"})
    ended(await making.make(store, by="person"), "nothing", "sources_dont_carry", why="没有例子")
    assert store.notes() == [] and [c.name for c in sessions.calls] == ["note-json"]


@pytest.mark.parametrize("name, step", [("note-json", "writing"), ("review-json", "review")])
@pytest.mark.parametrize("bad", ["没有块", "two", "{broken", '{"title": 3}', "[" * 100_000, "[]"])
async def test_an_answer_that_is_not_one_good_block_is_a_failure(store, sessions, name, step, bad):
    good = sessions.answers[name]
    sessions.answers[name] = good + good if bad == "two" else bad if bad == "没有块" else block(name, bad)
    ended(await making.make(store, by="person"), "failed", "bad_answer", step=step)
    assert store.notes() == []
    nothing_left(store)


@pytest.mark.parametrize("score", [0, 11, 8.5, True, "9", None])
async def test_a_score_that_is_none_is_a_bad_answer(store, sessions, score):
    sessions.answers["review-json"] = block("review-json", {**GOOD, "score": score})
    ended(await making.make(store, by="person"), "failed", "bad_answer", step="review")


async def test_half_a_character_is_dropped_from_a_note(store, sessions):
    half = {**NOTE, "body": NOTE["body"] + "\ud83d"}
    sessions.answers["note-json"] = block("note-json", json.dumps(half))       # it goes on to the reviewer as a file
    sessions.answers["review-json"] = block("review-json", json.dumps({**GOOD, "note": half}))
    run = await making.make(store, by="person")
    assert store.note(run["note_ids"][0])["body"] == NOTE["body"]


# ── the model, and what breaks ───────────────────────────────────────────────

async def test_a_model_out_of_reach_is_told_apart_from_a_failure(store, sessions, monkeypatch):
    noted = []
    monkeypatch.setattr(model_gate, "note", lambda kind: noted.append(kind) or kind)
    sessions.answers["review-json"] = unattended.UnattendedRun(stopped="error", code="CREDENTIALS_EXPIRED", detail="expired")
    ended(await making.make(store, by="timer"), "waiting")
    assert noted == ["credentials"]
    sessions.answers["review-json"] = unattended.UnattendedRun(stopped="error", code="OTHER", detail="it broke")
    ended(await making.make(store, by="timer"), "failed", "session_failed", step="review", detail="it broke")
    nothing_left(store)


@pytest.mark.parametrize("error, detail", [
    (asyncio.TimeoutError(), "TimeoutError"), (unattended.UnattendedRefused("no router"), "no router")])
async def test_whatever_breaks_ends_the_run_and_clears_its_folder(store, sessions, error, detail):
    sessions.answers["note-json"] = error
    ended(await making.make(store, by="person"), "failed", "session_failed", step="writing", detail=detail)
    nothing_left(store)


async def test_what_nobody_foresaw_is_raised_and_leaves_no_folder(store, sessions):
    sessions.answers["note-json"] = OSError("x")
    with pytest.raises(OSError):
        await making.make(store, by="person")
    nothing_left(store)


async def test_a_cancelled_run_clears_its_folder(store, sessions, monkeypatch):
    started = asyncio.Event()

    async def hang(*_a, **_kw):
        started.set()
        await asyncio.sleep(3600)
    monkeypatch.setattr(unattended, "run_unattended", hang)
    task = asyncio.create_task(making.make(store, by="person"))
    await started.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    nothing_left(store)


async def test_no_drawing_program_ends_the_run_before_a_model_is_asked(store, sessions, monkeypatch):
    def none():
        raise runtime.RuntimeUnavailable("no network")
    seen = []
    monkeypatch.setattr(runtime, "installed", lambda: False)
    monkeypatch.setattr(runtime, "ensure", lambda: seen.append(store.run()["installing"]) or none())
    run = await making.make(store, by="person")
    ended(run, "failed", "runtime_missing", detail="no network")
    assert seen == [True] and run["installing"] is False and sessions.calls == []


async def test_a_failed_run_says_why_in_the_log(store, sessions, caplog):
    sessions.answers["note-json"] = LookupError("no agent")
    await making.make(store, by="person")
    assert "no agent" in caplog.text


async def test_a_session_without_an_end_is_ended(store, sessions, monkeypatch):
    async def hang(*_a, **_kw):
        await asyncio.sleep(3600)
    monkeypatch.setattr(unattended, "run_unattended", hang)
    monkeypatch.setattr(steps, "SESSION_LIMIT_S", 0.05)
    ended(await making.make(store, by="person"), "failed", "session_failed", step="writing", detail="no end within 0 minutes")


@pytest.mark.parametrize("module, name, step", [(sources, "documents", "material"), (sources, "copy", "material"), (checks, "problems", "review")])
async def test_folders_that_do_not_answer_end_the_run(store, sessions, monkeypatch, module, name, step):
    monkeypatch.setattr(module, name, lambda *_a, **_kw: time.sleep(1.5))
    monkeypatch.setattr(steps, "FOLDER_LIMIT_S", 0.5)
    ended(await making.make(store, by="person"), "failed", "session_failed", step=step, detail="the listed folders do not answer")
    nothing_left(store)


async def test_a_cancel_waits_for_the_thread_that_writes_before_it_clears(store, sessions, monkeypatch):
    drawing = threading.Event()

    def slow(new, out, **_kw):
        drawing.set()
        time.sleep(0.3)
        out.mkdir(parents=True)
    monkeypatch.setattr(cards, "draw", slow)
    task = asyncio.create_task(making.make(store, by="person"))
    while not drawing.is_set():
        await asyncio.sleep(0.01)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    await asyncio.sleep(0.4)
    nothing_left(store)


# ── topics and material ───────────────────────────────────────────

async def test_topics_are_proposed_when_fewer_than_five_are_open(store, sessions):
    no_topics(store)
    topic(store, state="dropped", claim="已经 说过。")
    good = {"line": "flow", "title": "先改评审", "claim": "先改评审，再加工具", "sources": ["A", "s1:invented.md"]}
    sessions.answers["topics-json"] = block("topics-json", [
        {**good, "line": ["flow"]}, {**good, "sources": ["s1:invented.md"]}, {**good, "claim": 3}, {**good, "sources": "A"}, "x",
        {**good, "line": "nobody"}, {**good, "claim": "已经说过"}, {**good, "title": 7}, good, good,
        *({**good, "title": f"题 {n}", "claim": f"主张 {n}"} for n in range(9))])
    run = await making.make(store, by="timer")
    ended(run, "ready")
    added = [t for t in store.topics() if t["state"] != "dropped"]
    assert [t["claim"] for t in added] == [good["claim"], "主张 0", "主张 1", "主张 2"], "of the first eight that name a source"
    assert added[0]["sources"] == [sessions.ref["A"]] and added[0]["id"] == run["topic_id"] and {t["from"] for t in added} == {"sources"}


async def test_proposals_without_room_beside_the_open_topics_end_the_run_without_one(store, sessions, monkeypatch):
    from bot_plugins.publishing import topics as topic_rules
    monkeypatch.setattr(topic_rules, "MAX_OPEN", 5)
    for i in ids(store):
        store.update_topic(i, line="removed")
    sessions.answers["topics-json"] = block("topics-json", [{"line": "flow", "title": "先改评审", "claim": "先改评审", "sources": ["A"]}])
    ended(await making.make(store, by="person"), "nothing", "no_topic")


async def test_a_failed_proposal_stops_only_a_run_without_a_topic(store, sessions):
    sessions.answers["topics-json"] = "nothing"
    for i in ids(store)[1:]:
        store.update_topic(i, state="dropped")
    ended(await making.make(store, by="person"), "ready")
    no_topics(store)
    ended(await making.make(store, by="person"), "failed", "bad_answer", step="material")
    sessions.answers["topics-json"] = block("topics-json", [])
    ended(await making.make(store, by="person"), "nothing", "no_topic")


async def test_open_topics_no_note_can_be_made_of_do_not_count(store, sessions):
    for i in ids(store):
        store.update_topic(i, line="removed")
    sessions.answers["topics-json"] = block("topics-json", [{"line": "flow", "title": "先改评审", "claim": "先改评审", "sources": ["A"]}])
    ended(await making.make(store, by="timer"), "ready")


async def test_whatever_breaks_a_proposal_a_topic_goes_on_but_not_without_a_model(store, sessions):
    store.update_topic(ids(store)[-1], state="dropped")
    sessions.answers["topics-json"] = OSError("x")
    ended(await making.make(store, by="person"), "ready")
    sessions.answers["topics-json"] = unattended.UnattendedRun(stopped="error", code="CREDENTIALS_EXPIRED")
    ended(await making.make(store, by="person"), "waiting")


async def test_a_topic_put_away_while_others_are_looked_for_is_not_written(store, sessions, monkeypatch):
    first, second, *_ = ids(store)
    store.update_topic(second, state="dropped")        # four are open: a session proposes first
    real = making._propose

    async def put_away_meanwhile(*args):
        await real(*args)
        store.update_topic(first, state="dropped")
    monkeypatch.setattr(making, "_propose", put_away_meanwhile)
    run = await making.make(store, by="person", topic_id=first)
    ended(run, "nothing", "no_topic")
    assert store.topic(first)["state"] == "dropped" and store.notes() == []


async def test_a_topic_nobody_knows_and_folders_without_a_text(store, sessions):
    ended(await making.make(store, by="person", topic_id="../../x"), "nothing", "no_topic")
    write(store, "a.md", "")
    ended(await making.make(store, by="person"), "nothing", "no_material")
    assert sessions.calls == []


# ── drawing again ────────────────────────────────────────────────────────────

@pytest.fixture
async def made(store, sessions):
    run = await making.make(store, by="person")
    note = store.note(run["note_ids"][0])
    for page in (store.note_dir(note["id"]) / "pages").iterdir():
        page.write_bytes(b"old")
    return note


def pages_of(store, note):
    return [p.read_bytes() for p in sorted((store.note_dir(note["id"]) / "pages").iterdir())]


async def test_a_redraw_replaces_pages_and_cards_together(store, made):
    note = await making.redraw(store, made["id"], [COVER, {**PAGE, "x": 1}, PAGE])
    assert note["cards"] == [COVER, PAGE, PAGE] and pages_of(store, made) == [b"new"] * 3
    nothing_left(store)


async def test_a_redraw_that_fails_leaves_the_old_pages_and_cards(store, made, monkeypatch):
    with pytest.raises(cards.CardProblem):
        await making.redraw(store, made["id"], [COVER, {**PAGE, "title": "长" * 40}])

    def broken(new, out, **_kw):
        out.mkdir()
        (out / "01.png").write_bytes(b"half")
        raise cards.DrawFailed("draw_failed", "no memory")
    monkeypatch.setattr(cards, "draw", broken)
    with pytest.raises(cards.DrawFailed):
        await making.redraw(store, made["id"], [COVER])
    assert store.note(made["id"])["cards"] == [COVER, PAGE] and pages_of(store, made) == [b"old"] * 2
    nothing_left(store)


# ── with real pages ──────────────────────────────────────────────────────────

@pytest.fixture(scope="module")
def installed_browser() -> str:     # module scope: before conftest pins the app data folder
    return installed_runtime() or pytest.skip("the pinned browser is not installed on this machine")


async def test_from_write_now_to_a_ready_note_on_disk(installed_browser, store, sessions, monkeypatch):
    """The service, the store, the checks and the browser are the real ones; only the sessions are played."""
    for (module, name), real in REAL.items():
        monkeypatch.setattr(module, name, real)
    monkeypatch.setenv("SWARM_FEATURE_MAP_RUNTIME", installed_browser)
    monkeypatch.setattr(model_gate, "blocked", lambda: "")
    monkeypatch.setattr(service, "_here", {PLATFORM})
    monkeypatch.setattr(service, "_making", {})
    told = []

    async def tell(_store, run):
        told.append(run["result"])
    monkeypatch.setattr(service, "_tell", tell)
    second = ids(store)[1]
    await service.make_now(store, by="person", topic_id=second)
    with pytest.raises(Refused, match="being written"):
        await service.make_now(store, by="person")
    await service._making[PLATFORM]["task"]
    await asyncio.gather(*service._background)
    run = store.run()
    ended(run, "ready")
    assert told == ["ready"] and store.topic(second)["state"] == "written" and service._making == {}
    nothing_left(store)
    note = json.loads((store.root / "notes" / run["note_ids"][0] / "note.json").read_text(encoding="utf-8"))
    assert (note["state"], note["pages"], note["cards"], note["problems"], note["put_away_at"]) == ("ready", 2, [COVER, PAGE], [], None)
    assert note["sources"] == [{"ref": sessions.ref["A"], "title": "评审的瓶颈"}]
    for n in (1, 2):
        with Image.open(store.note_dir(run["note_ids"][0]) / "pages" / f"{n:02d}.png") as im:
            assert im.size == (1080, 1440) and len(im.convert("RGB").getcolors(1 << 24)) > 50


async def test_the_service_ends_a_run_that_broke_and_gives_the_topic_back(store, sessions, monkeypatch):
    monkeypatch.setattr(model_gate, "blocked", lambda: "")
    monkeypatch.setattr(service, "_here", {PLATFORM})
    monkeypatch.setattr(service, "_making", {})

    async def tell(_store, _run):
        pass
    monkeypatch.setattr(service, "_tell", tell)
    first = ids(store)[0]
    store.update_topic(first, state="next")
    sessions.answers["review-json"] = OSError("x")
    await service.make_now(store, by="person")
    await service._making[PLATFORM]["task"]
    run = store.run()
    assert (run["result"], run["reason"], run["topic_id"]) == ("failed", {"code": "session_failed", "params": {"step": "review", "detail": "OSError"}}, first)
    assert store.topic(first)["state"] == "next" and store.notes() == []
