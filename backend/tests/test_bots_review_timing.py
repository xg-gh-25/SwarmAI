"""When a review Bot reviews (design docs/design/2026-12-08-bots-review.md §3.7, and "Timely" in
docs/design/2026-12-30-review-bot-page.md): from the moment a revision is made to the start of
its review, how often the review site is read meanwhile, and how old the page's facts get.

The first test runs made-up hours through the real runtime, source, wake and store on a clock
that jumps (tests/review_day.py); before 2026-12-30 the same hours gave a p90 of 14.9
minutes and 25.6 single reads a minute (2.8 and 24.3 with it). The others hold one rule each, so that taking it away turns one of them red.
"""
from __future__ import annotations

import asyncio
from collections import Counter
from datetime import timedelta

import pytest

from bot_plugins.review import sources as review_inputs, work
from bot_plugins.review import review, review_live
from core.bots import inputs, runner, store, triggers
from bot_plugins.review.review_sources import crux, pace
from bot_plugins.review.review_sources.crux import CruxReviewSource
from core.messages.sources.common import RateLimited
from tests import review_day as rd
from tests.review_day import MIN, Change
from tests.test_bots_review import BOT, _clean, change, make_workspace, ready, recall  # noqa: F401
from tests.test_bots_review_crux import ALIAS, HOST

WAIT = 120


@pytest.fixture
def day(tmp_path, monkeypatch, recall):  # noqa: F811
    """``day(changes, week=...)``: a Bot of the person's, of which every change of the source is
    reviewed two minutes after it was made, on the made-up clock; its review site."""
    def start(changes: list, week=((), {}), every: bool = True) -> rd.Site:
        ws = make_workspace(tmp_path, monkeypatch)
        conf = ws / "Bots" / BOT / "bot.yaml"
        conf.write_text(conf.read_text() + f"review:\n  stable_after_s: {WAIT}\n" + ("  every_change_from: [crux]\n" if every else ""))
        rd.patch(monkeypatch)
        monkeypatch.setattr(store, "_now", lambda: rd._Datetime.now(rd.timezone.utc).isoformat())
        ready(ws)
        site = rd.Site([*changes, *week[0]])
        rd.remember(site, week, BOT)
        review_inputs.register_review_source("crux", CruxReviewSource(
            {"alias": ALIAS, "host": HOST}, client=site, state_dir=tmp_path / "state", clock=rd.now))
        return site
    return start


def _singles(site: rd.Site) -> Counter:
    return Counter(int(at // MIN) for at, kind, *_ in site.log if kind == "single")


# ── the goal ─────────────────────────────────────────────────────────────────

def test_a_new_revisions_review_starts_within_four_minutes(day):
    changes = rd.busy_day(8, hours=4)
    site = day(changes, rd.past_week(60))
    ran = rd.run(site, 4, seed=8)
    made = sum(len(c.made) for c in changes)
    waits = rd.waits_of(changes, ran.started)
    assert len(waits) == made > 15, "every revision is reviewed, once"
    assert rd.share(waits, 0.9) <= 4 * MIN, [round(w / 60, 1) for w in waits]
    assert waits[0] >= WAIT, "none before the wait the person set"
    assert ran.most_at_once == review.AT_ONCE
    # the list about once a minute (once more when a wait ends); a change by itself no more than
    # the rounds of five minutes did: at most 60 changes in them, each two or three reads
    pages = sum(1 for _at, kind, *_ in site.log if kind == "page")
    assert 4 * 60 * 0.9 <= pages <= 4 * 60 * 2
    minutes = _singles(site)
    assert sum(minutes.values()) / (4 * 60) < 25.6, "what the same hours made before"


# ── one rule each ────────────────────────────────────────────────────────────

def _started(site: rd.Site, hours: float = 0.5) -> dict:
    ran = rd.run(site, hours)
    return {k: round(at / 60, 1) for k, at in ran.started.items()}


def test_what_touches_a_change_does_not_make_its_wait_start_over(day):
    # its build, a check and an approval move its last update every minute and a half
    site = day([Change("CR-1", [60.0], [60.0 + 90 * n for n in range(1, 15)])])
    assert 3.0 <= _started(site)[("CR-1", 1)] <= 4.5


def test_the_wait_counts_from_the_making_not_from_when_the_bot_first_saw_it(day):
    # made 100 seconds before the Bot looks for the first time, its build done 10 seconds before
    assert _started(day([Change("CR-1", [-100.0], touched=[-10.0])]))[("CR-1", 1)] < 1.5


def test_one_found_too_early_is_looked_at_when_its_wait_is_over(day, monkeypatch):
    monkeypatch.setattr(CruxReviewSource, "POLL_EVERY_S", 600)
    # made 20 s before the round of minute 10 sees it: ready at 11:40, not at the round of minute 20
    site = day([Change("CR-1", [580.0])])
    assert _started(site)[("CR-1", 1)] <= 12.7


def test_one_that_comes_while_the_bot_reviews_does_not_wait_for_the_others(day, monkeypatch):
    monkeypatch.setattr(rd, "review_time", lambda rnd: 20 * MIN)
    site = day([Change("CR-1", [0.0]), Change("CR-2", [5 * MIN])])
    got = _started(site, 0.4)
    assert got[("CR-2", 1)] - 5 <= 4, "beside the one of twenty minutes"


def test_a_backlog_is_taken_a_few_at_a_time_and_the_newest_first(day, monkeypatch):
    monkeypatch.setattr(rd, "review_time", lambda rnd: 5 * MIN)
    site = day([*(Change(f"CR-{n}", [-86400.0 * n / 4]) for n in range(1, 13)), Change("CR-99", [3 * MIN])])
    ran = rd.run(site, 0.6)
    assert ran.most_at_once == 3
    order = [cid for cid, _rev in ran.started]
    assert order[:3] == ["CR-1", "CR-2", "CR-3"]
    assert ran.started[("CR-99", 1)] <= 10.5 * MIN, "it goes before the nine that still wait"
    assert order.index("CR-99") < order.index("CR-9")


def test_a_second_review_starts_only_where_the_machine_has_room(day, monkeypatch):
    monkeypatch.setattr(review, "_room", lambda starting: False)
    ran = rd.run(day([Change(f"CR-{n}", [0.0]) for n in range(1, 4)]), 0.4)
    assert ran.most_at_once == 1 and len(ran.started) == 3


def test_what_was_open_when_the_person_confirmed_is_reviewed(day):
    # made yesterday, before the Bot was accepted; one merged since then is not
    site = day([Change("CR-1", [-86400.0]), Change("CR-2", [-86400.0], merged=-3600.0),
                Change("CR-3", [-86400.0], approved=[(-7200.0, ALIAS)]), Change("CR-4", [-8 * 86400.0])])
    assert set(_started(site, 0.2)) == {("CR-1", 1)}


def test_the_measures_do_not_hold_the_reviews_back(day):
    site = day([Change("CR-1", [30 * MIN])], rd.past_week(60))
    ran = rd.run(site, 0.8)
    assert ran.started[("CR-1", 1)] <= 33.5 * MIN
    # and what the page's rounds hold is not read again for them
    after = [a for at, kind, a, _c in site.log if kind == "single" and a == "get-cr-comments"
             and ran.ended[("CR-1", 1)] <= at <= ran.ended[("CR-1", 1)] + 20]
    assert len(after) < 10


def test_a_bot_paused_while_it_reviews_starts_nothing_more(day, monkeypatch):
    monkeypatch.setattr(rd, "review_time", lambda rnd: 4 * MIN)
    site = day([Change(f"CR-{n}", [-600.0]) for n in range(1, 10)])
    real = store.is_paused
    monkeypatch.setattr(store, "is_paused", lambda bot: rd.now() - rd.START > 2 * MIN or real(bot))
    assert len(rd.run(site, 0.5).started) == 3, "the three under way; the other six wait"


@pytest.mark.parametrize("how", ["paused", "unreadable"])
def test_a_pause_that_comes_while_the_source_is_read_counts(day, monkeypatch, how):
    monkeypatch.setattr(rd, "review_time", lambda rnd: 10 * MIN)
    site, stopped = day([Change("CR-1", [-600.0]), Change("CR-2", [0.0])]), []
    real, paused = work._to_review, store.is_paused

    async def to_review(*a, **k):
        found = await real(*a, **k)
        stopped.extend(t.id for t in found[0] if "CR-2" in t.id)
        return found

    def is_paused(bot):
        if stopped and how == "unreadable":
            raise OSError("not readable now")
        return bool(stopped) or paused(bot)
    monkeypatch.setattr(work, "_to_review", to_review)
    monkeypatch.setattr(store, "is_paused", is_paused)
    assert set(rd.run(site, 0.15).started) == {("CR-1", 1)} and stopped


def test_what_a_wake_left_counts_from_its_start_not_from_its_end():
    # the person resumed the Bot at 10:10, while the wake of 10:00 still reviewed
    def left(started):
        return [{"kind": "started", "wake": "w1", "at": f"2026-12-30T{started}:00+00:00"},
                {"kind": "wake", "wake": "w1", "at": "2026-12-30T10:30:00+00:00", review.LEFT: {"crux:CR-9": 1}}]
    since = "2026-12-30T10:10:00+00:00"
    assert review.handled(left("10:00"), since) is None
    assert review.handled(left("10:20"), since) == {"crux:CR-9": 1}


def test_what_a_wake_left_on_purpose_is_not_read_again_while_it_reviews(day, monkeypatch):
    monkeypatch.setattr(rd, "review_time", lambda rnd: 15 * MIN)
    site = day([Change("CR-1", [-600.0]), *(Change(f"CR-{n}", [-600.0]) for n in range(2, 7))], every=False)
    build = site._build
    monkeypatch.setattr(site, "_build", lambda c, t: (build(c, t), c.id == "CR-1" or site.add_change(
        c.id, 1, updated=rd.START - 600, packages=("Elsewhere",), files=(("Elsewhere", "a.py", "MODIFIED"),))))
    ran = rd.run(site, 0.3)
    assert set(ran.started) == {("CR-1", 1)}
    pages = Counter(cid for _at, kind, action, cid in site.log if kind == "other" and action == "ReadInternalWebsites" and cid not in ("", "CR-1"))
    assert set(pages.values()) == {1}, pages


# ── one review's end is not another's ────────────────────────────────────────

class _Ctx:
    bot_id = BOT
    workspace = "."

    def __init__(self):
        self.threads, self.facts, self.review_told = {}, {}, []


def _threads(monkeypatch, one, **kw):
    """``review_threads`` over three changes with *one* for a review."""
    from core.bots import research
    monkeypatch.setattr(research, "brain_catalog", lambda ws: {})
    monkeypatch.setattr(review, "_one", lambda ctx, thread, **k: one(thread))
    return review.review_threads(_Ctx(), [change(f"CR-{n}") for n in (1, 2, 3)], adapter=None, accepted={}, goal="",
                                 records=[], **kw)


async def test_a_record_that_cannot_be_written_cuts_no_other_review_off(monkeypatch):
    ended = []

    async def one(thread):
        if thread.ref["change"] == "CR-1":
            raise RuntimeError("no disk")
        await asyncio.sleep(0.02)
        ended.append(thread.ref["change"])
        return {"thread": thread.id, "outcome": "done"}

    async def final(*a, **k):
        raise OSError("no disk")
    monkeypatch.setattr(review, "_final", final)
    monkeypatch.setattr(review, "AT_ONCE", 2)
    with pytest.raises(OSError):
        await _threads(monkeypatch, one)
    assert ended == ["CR-2"], "the one under way ends with its record; the third is not started"


async def test_a_stopped_bot_does_not_go_on_to_a_turns_second_thread(monkeypatch):
    seen, asked = [], asyncio.Event()

    async def one(thread):
        seen.append(thread.id)
        await asyncio.wait_for(asked.wait(), 5)
        await asyncio.sleep(0.01)
        return review._row(thread, outcome="done")

    async def more(*_a):
        asked.set()
    monkeypatch.setattr(review, "MORE_EVERY_S", 0)
    from core.bots import research
    monkeypatch.setattr(research, "brain_catalog", lambda ws: {})
    monkeypatch.setattr(review, "_one", lambda ctx, thread, **k: one(thread))
    await review.review_threads(_Ctx(), [change("CR-1", 1), change("CR-1", 2)], adapter=None, accepted={}, goal="",
                                records=[], more=more)
    assert len(seen) == 1


async def test_a_cancelled_wake_starts_and_writes_nothing_more(monkeypatch):
    began, wrote = [], []

    async def one(thread):
        began.append(thread.ref["change"])
        try:
            await asyncio.sleep(30)
        finally:
            raise RuntimeError("its clean-up failed")

    async def final(ctx, thread, **k):
        wrote.append(thread.id)
    monkeypatch.setattr(review, "_final", final)
    monkeypatch.setattr(review, "AT_ONCE", 2)
    task = asyncio.create_task(_threads(monkeypatch, one))
    await asyncio.sleep(0.02)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    await asyncio.sleep(0)
    assert began == ["CR-1", "CR-2"] and wrote == []


def test_room_counts_the_reviews_whose_sessions_are_not_there_yet(monkeypatch):
    from types import SimpleNamespace

    from core import session_registry
    from core.resource_monitor import SpawnBudget, resource_monitor
    monkeypatch.setattr(session_registry, "session_router", SimpleNamespace(alive_count=0, staged_spawn_count=lambda: 0))
    monkeypatch.setattr(resource_monitor, "spawn_budget", lambda alive_count: SpawnBudget(True, "ok", 2000, 500, 900))
    assert (review._room(0), review._room(1)) == (True, False), "900 MB is one session of 500, not two"


def test_no_two_changes_share_a_review_folder(tmp_path):
    names = {review.review_dir(tmp_path, BOT, change(cid)).name for cid in ("a/b_c#1", "a_b/c#1")}
    assert len(names) == 2 and review.review_dir(tmp_path, BOT, change("CR-1")).name == "CR-1@2"


# ── how often a single change is read, and how old the page gets ─────────────

def test_a_waiting_change_is_a_minute_old_and_read_by_itself_only_when_it_changed(day):
    site = day([Change("CR-1", [0.0], approved=[(20.4 * MIN, "ana")])])
    ages = []
    real = review_live._merge

    def merged(bot_id, *a, **kw):
        real(bot_id, *a, **kw)
        entry = review_live.load(bot_id).get("crux:CR-1") or {}
        if entry.get("state_at"):
            ages.append((rd.now() - rd.START, entry["state"].get("approved_by")))
    review_live._merge, was = merged, review_live._merge
    try:
        rd.run(site, 0.6)
    finally:
        review_live._merge = was
    gaps = [b - a for (a, _x), (b, _y) in zip(ages, ages[1:])]
    assert max(gaps) <= 95, "its state is read about once a minute"
    seen = next(at for at, by in ages if by == ["ana"])
    assert seen - 20.4 * MIN <= 95
    by_itself = [at for at, kind, action, _c in site.log if action == "get-approval-status"]
    apart = [b - a for a, b in zip(by_itself, by_itself[1:])]
    assert sorted(apart)[len(apart) // 2] >= 240, "every five minutes while nothing of it changed"
    assert any(0 <= at - 20.4 * MIN <= 95 for at in by_itself), "and at once when its row did"


def test_a_rate_limit_is_backed_off_from(day):
    site = day([Change("CR-1", [0.0]), Change("CR-2", [14 * MIN])])
    site.limited = [(10 * MIN, 14 * MIN)]
    ran = rd.run(site, 0.6)
    asked = [at for at, kind, *_ in site.log if kind != "other" and 10 * MIN <= at < 14 * MIN]
    assert 1 <= len(asked) <= 6, asked
    assert ("CR-2", 1) in ran.started, "and it goes on afterwards"
    assert runner.failure_params(runner.ledger.summary_for(BOT)) == {}, "no failed wake for it"
    assert all(h["ok"] for h in inputs.health()), "the source is not ill"


def test_quiet_grows_and_ends():
    clock = [1000.0]
    p = pace.Pace("x", lambda: clock[0])
    p.limited(RateLimited("no"))
    p.limited(RateLimited("no"))            # the same moment's other reads
    assert p.quiet_for() == 60
    clock[0] += 61
    p.limited(RateLimited("no"))
    assert p.quiet_for() == 120
    clock[0] += 121
    p.limited(RateLimited("no", 300))
    assert p.quiet_for() == 300, "what the site asked for"
    clock[0] += 3000
    p.limited(RateLimited("no"))
    assert p.quiet_for() == 60, "a day later it is a first time again"


def test_a_missing_file_named_after_a_rate_limit_is_none(tmp_path):
    src = CruxReviewSource({"alias": ALIAS, "host": HOST}, client=object(), state_dir=tmp_path)
    assert src._limited("404 Not Found: https://x/--/src/rate_limit.py") is None and src.pace.quiet_for() == 0
    assert src._limited("status code 429: Too Many Requests") is not None and src.pace.quiet_for() > 50


async def test_one_list_read_serves_a_minutes_askers():
    clock, reads = [1000.0], []
    p = pace.Pace("x", lambda: clock[0])

    async def read():
        reads.append(clock[0])
        return len(reads)
    assert [await p.listed("a", read), await p.listed("a", read)] == [1, 1]
    clock[0] += pace.REUSE_S - 1
    assert await p.listed("a", read) == 1 and p.age == pace.REUSE_S - 1
    clock[0] += 1
    assert await p.listed("a", read) == 2 and p.age == 0
    p.forget()
    assert await p.listed("a", read) == 3, "the person asks for what is there now"
    # a read under way when they ask is not the answer to them

    async def slow():
        await asyncio.sleep(0.01)
        return "old"
    under_way = asyncio.create_task(p.listed("b", slow))
    await asyncio.sleep(0)
    p.forget()
    assert (await under_way, await p.listed("b", read)) == ("old", 4)
    p.limited(RateLimited("no"))
    with pytest.raises(RateLimited):
        await p.listed("a", read)
    assert len(reads) == 4 and pace.REUSE_S < triggers.TIMER_TICK_S


def test_a_failed_wake_is_not_tried_every_minute(day, monkeypatch):
    site = day([Change("CR-1", [0.0])])
    wakes = []

    async def failing(bot_id, trigger, **kw):
        wakes.append(rd.now() - rd.START)
        return "failed"
    monkeypatch.setattr(runner, "wake", failing)
    rd.run(site, 0.5)
    assert len(wakes) >= 3 and min(b - a for a, b in zip(wakes, wakes[1:])) >= 270


def test_the_word_shipped_is_merged_wherever_the_site_says_it():
    info = crux._Change("CR-1", 1, False, 0.0, "", "", "", (), status="SHIPPED")
    assert crux._status(info) == "merged" and crux._word_status("SHIPPED __") == "merged"


# ── the person looks at the page ─────────────────────────────────────────────

@pytest.mark.parametrize("age, starts", [(None, True), (30, False), (61, True)])
def test_opening_the_page_reads_when_the_last_read_is_older_than_a_minute(monkeypatch, age, starts):
    from datetime import datetime, timezone
    at = (datetime.now(timezone.utc) - timedelta(seconds=age)).isoformat() if age is not None else None
    monkeypatch.setattr(review_live, "_rounds", {})
    monkeypatch.setitem(review_inputs._REVIEW_SOURCES, "crux", object())
    # one taken away since is never read again: it starts nothing
    monkeypatch.setattr(review_live, "queues", lambda bot: {"gone": {"read_at": None, "error": ""}, "crux": {"read_at": at, "error": ""}})
    assert review_live.look(BOT) is starts
    # one that runs is the answer
    async def scenario():
        gate = asyncio.Event()
        review_live._rounds[BOT] = asyncio.get_running_loop().create_task(gate.wait())
        assert review_live.look(BOT) is True
        gate.set()
        await review_live._rounds[BOT]
    asyncio.run(scenario())


def test_merged_code_is_looked_at_no_more_often_than_before(day, monkeypatch):
    from bot_plugins.review import review_after_merge
    site, starts = day([Change("CR-1", [0.0])]), []
    monkeypatch.setattr(review_after_merge, "start", lambda bot_id: starts.append(rd.now()))
    rd.run(site, 0.5)
    assert 5 <= len(starts) <= 7, "once in five minutes, though the list is read every minute"
