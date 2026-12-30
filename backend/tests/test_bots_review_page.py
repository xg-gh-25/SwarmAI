"""What a review Bot's page counts and says (design docs/design/2026-12-30-review-bot-page.md):
the person's review queue beside the Bot's reviews (bot_plugins/review/review_live), and the rules of
one row (bot_plugins/review/review_table).

Each test names the wrong page it stops: a change nobody reviewed missing from the list; one
the person approved, or wrote, still asked for; an approval of an older version taken for the
current one; a state guessed where the site said nothing; a hand-written comment unseen, or
the Bot's counted twice; reads that never end. Methodology: a review source answering from
memory with every read counted, the real ledger, store and routes; the measured shapes of the
review site through the fake server of test_bots_review_crux. Made-up changes and people.
"""
from __future__ import annotations

import asyncio
from datetime import timedelta

import pytest

from bot_plugins.review import sources as review_inputs
from bot_plugins.review import review_live, review_table
from core.bots import executor, store
from bot_plugins.review.review_sources import crux
from tests.bots_fixtures import lists_read_anew  # noqa: F401 — every test here
from tests.test_bots_review import BOT, _clean, install, ready  # noqa: F401 — fixtures used by name
from tests.test_bots_review_crux import ALIAS, HOST, Clock, page
from tests.test_bots_review_crux_follow import FollowServer, comment, make
from tests.test_bots_review_table import (  # noqa: F401
    LiveSource, _no_rounds, _now, _refresh, _reviewed, client,
)

ME = "tester"


class Site(LiveSource):
    """A review site with a queue: ``listed`` its rows, ``states`` what ``change_state`` adds per
    change, ``approvers`` per (change, older revision), ``mine`` the person's own comments per
    (change, revision)."""
    COMMENTS_BY_REVISION = True

    def __init__(self, *listed: dict, **kw):
        super().__init__(**kw)
        self.listed, self.states, self.approvers, self.mine = list(listed), {}, {}, {}

    async def queue(self, bot_id, days):
        self.calls.append(("queue", days))
        if self.fail:
            raise RuntimeError("the queue did not answer")
        return [dict(q) for q in self.listed]

    async def change_state(self, thread):
        cid = thread.ref["change"]
        self.calls.append(("state", cid))
        q = next((q for q in self.listed if q["change"] == cid), {})
        return {"status": q.get("status", self.status), "approved": bool(q.get("approved_by")), "you": ME,
                **{k: q[k] for k in ("approved_by", "revision", "title", "author", "updated_at") if q.get(k)},
                **self.states.get(cid, {})}

    async def approvers_at(self, thread, revision):
        self.calls.append(("approvals", thread.ref["change"], revision))
        return self.approvers.get((thread.ref["change"], revision), [])

    async def own_comments(self, thread):
        key = (thread.ref["change"], thread.ref["revision"])
        self.calls.append(("own", *key))
        return self.mine.get(key, [])


def listed(cid: str, status: str = "open", *, rev: int = 2, by: tuple = (), author: str = "bob", hours: float = 5,
           **kw) -> dict:
    return {"change": cid, "revision": rev, "status": status, "title": f"Queue title of {cid}", "author": author,
            "approved_by": list(by), "updated_at": (_now() - timedelta(hours=hours)).isoformat(),
            "url": f"https://reviews.example.com/r/{cid}", "you": ME, **kw}


def _site(*rows: dict, **kw) -> Site:
    site = Site(*rows, **kw)
    review_inputs.register_review_source("crux", site)
    return site


def _rows(tc) -> dict:
    return {r["change"]: r for r in tc.get(f"/api/bots/{BOT}/reviews").json()["rows"]}


def _waits(rows: dict) -> set:
    return {c for c, r in rows.items() if r["waits"]}


def note(ref: str, **kw) -> dict:
    return {"ref": ref, "fixed": False, "published": True, "content": "Name this.\nIt reads oddly.",
            "location": "PkgA:src/y.py::7::8:", "replies": [], "blocking": False, **kw}


# ── what waits for the person ────────────────────────────────────────────────

def test_the_list_is_what_the_bot_reviewed_and_the_rest_is_told_apart(client):
    _site(listed("CR-1"), listed("CR-2"), listed("CR-3", by=(ME.upper(),)), listed("CR-4", by=("ana",)),
          listed("CR-5", author=ME), listed("CR-6", "merged"), listed("CR-7", "abandoned"), listed("CR-8", "unknown"),
          listed("CR-9", hours=24 * 7 + 2))
    for cid in ("CR-1", "CR-4"):
        _reviewed(cid, at=_now() - timedelta(hours=1), blocking=False)
    _refresh()
    rows = _rows(client)
    # CR-4 is approved by someone else only: still the person's; CR-2 the Bot never reviewed
    assert _waits(rows) == {"CR-1", "CR-4"}
    assert set(review_table.waiting(list(rows.values()))) == {"approve:crux:CR-1", "approve:crux:CR-4"}
    assert {c for c, r in rows.items() if r["held"]} == {"CR-2"}, "of what is the person's to approve, and nothing else"
    assert "CR-9" not in rows, "it did not move in the last 7 days"
    assert (rows["CR-1"]["advice"], rows["CR-2"]["advice"]) == ("approve", None)
    assert rows["CR-2"]["title"] == "Queue title of CR-2" and rows["CR-2"]["reviewed_at"] is None
    assert rows["CR-5"]["own"] is True and rows["CR-4"]["approved_by"] == ["ana"]
    # it is merged, or taken from the person's list, at the next read
    site = _site(listed("CR-1", "merged"), listed("CR-4", by=("ana",)))
    _refresh()
    assert _waits(_rows(client)) == {"CR-4"}
    site.listed = []
    _reviewed("CR-1", at=_now(), blocking=False)
    site.status = "open"
    _refresh()
    assert _waits(_rows(client)) == set(), "a reviewed change no longer in the queue is not the person's to approve"


def test_the_card_counts_the_list_only(client):
    from bot_plugins.review import routes as router
    # CR-3 was never reviewed: in no number
    _site(listed("CR-1"), listed("CR-2", "merged"), listed("CR-3"))
    _reviewed("CR-1", at=_now())
    _reviewed("CR-2", at=_now())       # merged with its problem unfixed
    _refresh()
    assert router._keys(BOT) == {"approve:crux:CR-1"}


def test_opening_the_page_reads_no_review_site(client):
    site = _site(listed("CR-1"))
    _reviewed("CR-1", at=_now(), blocking=False)
    _refresh()
    site.calls.clear()
    assert _waits(_rows(client)) == {"CR-1"} and site.calls == []


def test_a_queue_that_cannot_be_read_keeps_the_list_and_says_how_old_it_is(client, monkeypatch):
    site = _site(listed("CR-1"))
    _reviewed("CR-1", at=_now(), blocking=False)
    _refresh()
    before = review_live.load(BOT)["crux:CR-1"]
    site.fail = True
    site.states["CR-1"] = {"status": "open"}
    monkeypatch.setattr(review_table, "read_live", _nothing)
    _refresh()
    assert review_live.load(BOT)["crux:CR-1"]["state_at"] == before["state_at"]
    monkeypatch.setattr(review_live, "stale_after_s", lambda: -1.0)
    row = _rows(client)["CR-1"]
    assert (row["cr"]["code"], row["waits"], row["advice"]) == ("unread", True, "look")


async def _nothing(record, groups, out):
    out["error"] = "could not be read"


def test_a_queue_that_does_not_tell_the_version_never_makes_an_old_read_fresh(client):
    """GitHub's search: a new head may be out that no read has seen."""
    site = _site(listed("CR-1", rev=None))
    site.states["CR-1"] = {"revision": 2}
    _reviewed("CR-1", at=_now(), blocking=False)
    for _ in range(2):          # its version is told by the first, its comments by the next
        _refresh()
    assert _rows(client)["CR-1"]["advice"] == "approve"
    kept = review_live.load(BOT)
    old = (_now() - timedelta(seconds=review_live.stale_after_s() + 60)).isoformat()
    kept["crux:CR-1"]["state_at"] = old
    (row,) = review_table.rows(_records(), review_live._take_queue(kept, {"crux": site.listed}, read_now()))["rows"]
    assert (row["advice"], row["cr"]["code"], row["waits"]) == ("look", "unread", True)
    # merged is merged, whatever the version
    done = review_live._take_queue(kept, {"crux": [listed("CR-1", "merged", rev=None)]}, read_now())
    assert review_table.rows(_records(), done)["rows"][0]["cr"]["code"] == "merged"


def read_now() -> dict:
    """The queues, read now."""
    return {s: {"read_at": _now().isoformat(), "error": ""} for s in ("crux", "github")}


def _records() -> list:
    from core.bots import ledger
    return ledger.read_ledger(BOT)


def test_a_queue_that_could_not_be_read_is_said_and_a_quiet_week_is_read(client):
    from core.messages.sources.base import SourceAuthError
    get = lambda: client.get(f"/api/bots/{BOT}/reviews").json()  # noqa: E731
    assert (get()["read_at"], get()["unread_queue"]) == (None, None), "never read"
    site = _site()
    _refresh()
    quiet = get()
    assert quiet["rows"] == [] and quiet["read_at"] and quiet["unread_queue"] is None

    async def ended(bot_id, days):
        raise SourceAuthError("signed out", fix="sign in")
    site.queue = ended
    _reviewed("CR-1", at=_now())
    site.calls.clear()
    _refresh()
    said = get()
    assert (said["unread_queue"], said["read_at"]) == ("crux", quiet["read_at"]), "the time of the last good read"
    assert site.calls == [], "a sign-in that ended is not tried once per change"


def test_what_was_never_read_comes_first_and_one_failing_read_holds_no_other_back(client, monkeypatch):
    monkeypatch.setattr(review_live, "MAX_PER_ROUND", 3)
    # three merged with a comment nobody resolves are read every round, for good
    site = _site(*(listed(f"CR-{n}", "merged", rev=1) for n in range(1, 4)))
    for n in range(1, 4):
        _reviewed(f"CR-{n}", at=_now() - timedelta(hours=n))
    _refresh()
    site.listed.append(listed("CR-9", "merged", rev=6))
    site.calls.clear()
    failing = []

    async def broken(thread, revision):
        failing.append(revision)
        return None
    site.approvers_at = broken
    _refresh()
    assert ("own", "CR-9", 6) in site.calls and ("own", "CR-9", 5) in site.calls
    for _ in range(10):
        _refresh()
    assert {c[2] for c in site.calls if c[:2] == ("own", "CR-9")} == {1, 2, 3, 4, 5, 6}
    assert sorted(failing) == [1, 2, 3, 4, 5], "each waits before it is tried again"
    asyncio.run(review_live.refresh(BOT, now=_now() + timedelta(seconds=review_live.RETRY_S + 60)))
    assert len(failing) > 5, "and is tried again then"
    failing.clear()
    for _ in range(2):
        asyncio.run(review_live.refresh(BOT, asked=True))
    assert failing, "the person's refresh tries again"


def test_a_source_no_longer_read_keeps_no_change_for_ever(client):
    _site(listed("CR-1"))
    _refresh()
    review_inputs.register_review_source("crux", LiveSource())
    kept = review_live.load(BOT)
    kept["crux:CR-1"]["state"]["updated_at"] = (_now() - timedelta(days=review_table.MAX_DAYS + 1)).isoformat()
    review_live._save(BOT, kept)
    assert review_live._due([], kept, _now()) == []
    review_live._merge(BOT, {}, set(), _now().isoformat())
    assert review_live.load(BOT) == {}


def test_the_persons_refresh_during_a_round_is_made_after_it(monkeypatch):
    ran = []

    async def slow(bot_id, *, asked=False):
        ran.append(asked)
        await asyncio.sleep(0.01)
    monkeypatch.setattr(review_live, "refresh", slow)
    from bot_plugins.review import review_after_merge
    monkeypatch.setattr(review_after_merge, "start", lambda bot_id: None)

    async def go():
        first = review_live.start(BOT)
        await asyncio.sleep(0)
        assert review_live.start(BOT, asked=True) is first
        await first
        await asyncio.sleep(0.05)
    asyncio.run(go())
    assert ran == [False, True] and not review_live.refreshing(BOT)


# ── who approved, and which version ──────────────────────────────────────────

def test_an_approval_of_an_older_version_is_said_and_asks_again(client):
    site = _site(listed("CR-1", rev=4), listed("CR-2", "merged", rev=3, by=("ana",)), listed("CR-3", by=(ME,)))
    site.approvers = {("CR-1", 2): ["ana", ME], ("CR-2", 1): [ME]}
    executor.record(BOT, "review", stage="done", outcome="done", key="crux:CR-1", source="crux", change="CR-1", revision=4,
                    thread="crux:CR-1@4", refs=[], comments=[], status="open")
    for _ in range(3):
        _refresh()
    rows = _rows(client)
    assert rows["CR-1"]["approved_you"] == {"revision": 2, "older": True} and rows["CR-1"]["waits"] is True
    assert rows["CR-2"]["approved_you"] == {"revision": 1, "older": True}
    assert rows["CR-3"]["approved_you"] == {"revision": 2, "older": False}
    # each version is asked about once, and none once the newest is found
    asked = [c for c in site.calls if c[0] == "approvals"]
    assert len(asked) == len(set(asked)) and not any(c[1] == "CR-3" for c in asked)
    site.calls.clear()
    _refresh()
    assert [c for c in site.calls if c[0] == "approvals"] == []


def test_the_newest_version_the_person_approved_is_named(client):
    """They approved the first, then the second: the third asks for the second again."""
    site = _site(listed("CR-1", rev=2))
    site.approvers = {("CR-1", 1): [ME]}
    _refresh()
    site.approvers[("CR-1", 2)] = [ME]
    site.listed = [listed("CR-1", rev=3)]
    _refresh()
    assert _rows(client)["CR-1"]["approved_you"] == {"revision": 2, "older": True}


def test_a_change_of_many_versions_is_read_a_few_at_a_time(client):
    site = _site(listed("CR-1", "merged", rev=9))
    _refresh()
    once = [c for c in site.calls if c[0] in ("own", "approvals")]
    assert len(once) == review_live.MAX_ONCE
    for _ in range(8):
        _refresh()
    once = [c for c in site.calls if c[0] in ("own", "approvals")]
    assert len(once) == len(set(once)) == 9 + 8, "each version's comments and approvals, once"
    assert not [c for c in site.calls if c[0] == "state"], "merged with nothing open: its state is the queue's"


# ── where the change is ──────────────────────────────────────────────────────

def check(status: str, name: str = "Unit Tests", kind: str = "") -> dict:
    return {"name": name, "kind": kind, "status": status}


@pytest.mark.parametrize("status,stale,gates,code,name", [
    ("merged", True, None, "merged", ""),
    ("abandoned", True, {"met": True, "checks": [check("failed")]}, "cancelled", ""),
    ("open", True, {"met": True, "checks": []}, "unread", ""),
    ("unknown", False, {"met": True, "checks": []}, "unknown", ""),
    ("open", False, None, "unchecked", ""),
    # a failed check before the rules met; one that could not run after one that failed
    ("open", False, {"met": True, "checks": [check("fault", "B"), check("failed", "A")]}, "failed", "A"),
    ("open", False, {"met": True, "checks": [check("fault", "B")]}, "fault", "B"),
    ("open", False, {"met": True, "checks": [check("running")]}, "approved", ""),
    # the one that runs, not the ones that wait for it
    ("open", False, {"met": False, "checks": [check("blocked", "B"), check("running", "A")]}, "running", "A"),
    ("open", False, {"met": False, "checks": [check("blocked", "B")]}, "running", "B"),
    ("open", False, {"met": False, "checks": [check("unknown", "C")]}, "check_unknown", "C"),
    ("open", False, {"met": False, "checks": []}, "waiting", ""),
])
def test_where_the_change_is(status, stale, gates, code, name):
    got = review_table._cr(status, stale, gates)
    assert (got["code"], got["check"]) == (code, name)


def test_checks_of_another_version_say_nothing(client):
    site = _site(listed("CR-1", rev=2))
    site.states["CR-1"] = {"gates": {"met": False, "checks": [check("failed", "Dry Run Build", "build")]}}
    _refresh()
    assert _rows(client)["CR-1"]["cr"] == {"code": "failed", "check": "Dry Run Build", "kind": "build"}
    # a newer version is out and could not be looked at itself
    kept = review_live._take_queue(review_live.load(BOT), {"crux": [listed("CR-1", rev=3)]}, read_now())
    (row,) = review_table.rows([], kept)["rows"]
    assert (row["newest"], row["cr"]["code"]) == (3, "unchecked")


# ── why the Bot did not read it ──────────────────────────────────────────────

def _say(**bot) -> dict:
    """Why each change was not reviewed, by the page's rules with these facts of the Bot."""
    return {r["change"]: (r["held"] or r["unread"] or {}).get("code") for r in review_table.rows(
        _records(), review_live.load(BOT), bot=bot)["rows"]}


def test_why_a_change_was_not_reviewed(client):
    made = lambda hours: (_now() - timedelta(hours=hours)).isoformat()  # noqa: E731
    site = _site(*(listed(f"CR-{n}") for n in range(1, 10)))
    site.states = {f"CR-{n}": {"packages": ["PkgA"], "made_at": made(5)} for n in range(1, 10)}
    site.states["CR-2"]["packages"] = ["Elsewhere"]
    site.states["CR-3"]["made_at"], site.states["CR-4"]["made_at"] = made(0.05), made(0.3)

    def failed(cid: str, wake: str, **kw):
        executor.record(BOT, "review", stage="done", outcome="failed", key=f"crux:{cid}", source="crux", change=cid, revision=2,
                        thread=f"crux:{cid}@2", wake=wake, **{"reason": "the diff could not be fetched", **kw})
    failed("CR-1", "w0")
    for wake in ("w1", "w2", "w3"):         # three tries beside a review that was done: it is not tried again
        failed("CR-5", wake)
        executor.record(BOT, "review", stage="done", outcome="done", key="crux:CR-90", change="CR-90", source="crux",
                        revision=1, thread="crux:CR-90@1", wake=wake)
    failed("CR-6", "w1", reason="review page CR-6: too large to read", unreadable=True)
    executor.record(BOT, "wake", wake="w1", outcome="done", review_left={"crux:CR-7": 2})
    _reviewed("CR-8", at=_now() - timedelta(hours=6), blocking=False)
    site.listed[7]["revision"] = 3          # a newer version is out since
    _refresh()
    bot = {"scope": ["PkgA"], "stable_after_s": 600}
    got = _say(**bot)
    got.pop("CR-90")
    assert got == {"CR-1": "retry", "CR-2": "scope", "CR-3": "new", "CR-4": "next", "CR-5": "failed", "CR-6": "too_large",
                   "CR-7": "scope", "CR-8": "unknown", "CR-9": "unknown"}
    assert _say(**bot, working=True)["CR-9"] == "next", "it reviews the others first"
    # what holds the Bot up is the reason of all it would review, and of none it cannot
    for code in ("paused", "confirm", "not_started", "no_model"):
        got = _say(**bot, stops={"code": code})
        assert {c for c, w in got.items() if w == code} == {"CR-1", "CR-3", "CR-4", "CR-8", "CR-9"}
    assert _say(**bot, stops={"code": "sign_in", "sources": ("github",)})["CR-9"] == "unknown", "another site's sign-in"
    rows = {r["change"]: r for r in review_table.rows(_records(), review_live.load(BOT), bot=bot)["rows"]}
    assert rows["CR-1"]["held"] == {"code": "retry", "why": "the diff could not be fetched", "final": False}
    assert {c for c, r in rows.items() if r["held"] and r["held"]["final"]} == {"CR-2", "CR-5", "CR-6", "CR-7"}
    # resuming or confirming the Bot is trying again: what was before counts no more
    assert _say(**bot, since=(_now() + timedelta(minutes=1)).isoformat())["CR-5"] == "unknown"


@pytest.mark.parametrize("status, stops", [
    (("changed", {}), {"code": "confirm"}), (("paused", {}), {"code": "paused"}), (("no_model", {}), {"code": "no_model"}),
    (("no_method", {}), {"code": "not_started"}), (("definition_problems", {}), {"code": "not_started"}),
    (("offline", {"sources": [{"source": "crux", "fix": "sign in"}]}), {"code": "sign_in", "sources": ("crux",)}),
    (("offline", {"sources": [{"source": "crux", "fix": ""}]}), {"code": "offline", "sources": ("crux",)}),
    (("online", {"failed": 3}), None), (("working", {}), None), (("connecting", {}), None),
])
def test_what_stops_the_bot(status, stops):
    from core.bots.runner import Status
    assert review_table.stops_of(Status("x", "", status[0], status[1])) == stops


def test_the_page_says_that_the_bot_waits_for_a_confirm(client, monkeypatch):
    from core.bots import runner
    _site(listed("CR-1"))
    _refresh()
    monkeypatch.setattr(runner, "bot_status", lambda *a, **k: runner.Status(runner.CHANGED, "", "changed", {"kinds": ["definition"]}))
    assert _rows(client)["CR-1"]["held"] == {"code": "confirm", "why": "", "final": False}


def test_where_every_change_is_reviewed_only_what_is_closed_from_before_is_not(client):
    asked = _now() - timedelta(hours=3)
    made = lambda hours: (_now() - timedelta(hours=hours)).isoformat()  # noqa: E731
    site = _site(listed("CR-1", hours=1), listed("CR-2", hours=1), listed("CR-4", "merged", hours=1, by=(ME,)))
    site.states = {"CR-1": {"packages": ["Elsewhere"], "made_at": made(1)}, "CR-2": {"packages": ["Elsewhere"], "made_at": made(4)},
                   # made before, and touched since (its merge): still not reviewed
                   "CR-4": {"packages": ["Elsewhere"], "made_at": made(4)}}
    for _ in range(2):
        _refresh()
    every = {"every": {"crux": asked.isoformat()}, "scope": ["PkgA"], "working": True}
    assert _say(**every) == {"CR-1": "next", "CR-2": "next", "CR-4": "before"}
    # another source's, or none: the packages decide
    for other in ({"github": asked.isoformat()}, {}):
        assert set(_say(**{**every, "every": other}).values()) == {"scope"}
    # a newer revision than the one whose time is known is judged by its own
    newer = review_live._take_queue(review_live.load(BOT), {"crux": [listed("CR-2", rev=3, hours=0.9)]}, read_now())
    assert "made_at" not in newer["crux:CR-2"]["state"]


def test_one_no_longer_open_is_never_said_to_come_next(client):
    site = _site(listed("CR-1", "abandoned", hours=5), listed("CR-2", "merged", hours=5), listed("CR-3", hours=5))
    site.states = {f"CR-{n}": {"packages": ["PkgA"]} for n in (1, 2, 3)}
    _refresh()
    assert _say(working=True) == {"CR-1": "closed", "CR-2": "unknown", "CR-3": "next"}


def test_the_page_and_the_queue_take_the_sources_the_person_confirmed(client, monkeypatch):
    """The definition names the source and the person confirmed it: asked and shown by it."""
    site = _site(listed("CR-1", hours=5))
    site.states = {"CR-1": {"packages": ["Elsewhere"]}}
    seen, plain = [], site.queue

    async def queue(bot_id, days, **kw):
        seen.append(kw)
        return await plain(bot_id, days)
    site.queue = queue
    _refresh()
    assert review_live.every_since(BOT) == {}
    since = {"crux": _now().isoformat()}
    monkeypatch.setattr(review_live, "every_since", lambda bot_id: since)
    _refresh()
    assert seen == [{}, {"every": True}]
    assert _say(every=since, scope=["PkgA"], working=True)["CR-1"] == "next", "open: reviewed though it was there before"


def test_a_failed_check_is_never_approved_over(client):
    site = _site(listed("CR-1"), listed("CR-2"), listed("CR-3"))
    check = lambda status: {"gates": {"met": False, "checks": [{"name": "Coverage", "kind": "", "status": status}]}}  # noqa: E731
    site.states = {"CR-1": check("failed"), "CR-2": check("fault"), "CR-3": check("running")}
    for n in (1, 2, 3):
        _reviewed(f"CR-{n}", at=_now(), blocking=False)
    _refresh()
    rows = _rows(client)
    assert {c: r["advice"] for c, r in rows.items()} == {"CR-1": "check_failed", "CR-2": "look_fault", "CR-3": "approve"}
    assert rows["CR-1"]["cr"]["check"] == "Coverage"


def test_checks_that_could_not_be_read_do_not_undo_one_that_failed(client, monkeypatch):
    monkeypatch.setattr(Site, "TELLS_CHECKS", True, raising=False)
    site = _site(listed("CR-1"), listed("CR-2"))
    for n in (1, 2):
        _reviewed(f"CR-{n}", at=_now(), blocking=False)
    site.states = {"CR-1": {"gates": {"met": False, "checks": [{"name": "Coverage", "kind": "", "status": "failed"}]}}}
    _refresh()
    advice = lambda: {c: r["advice"] for c, r in _rows(client).items()}  # noqa: E731
    assert advice() == {"CR-1": "check_failed", "CR-2": "look_checks"}
    site.states = {}
    _refresh()
    assert advice()["CR-1"] == "check_failed", "the last answer stands"
    kept = review_live.load(BOT)
    kept["crux:CR-1"]["gates"]["at"] = (_now() - timedelta(seconds=review_live.stale_after_s() + 60)).isoformat()
    assert {r["change"]: r["advice"] for r in review_table.rows(_records(), kept)["rows"]}["CR-1"] == "look_checks", "but not for ever"
    # another version: what was read says nothing of it
    site.listed[0]["revision"] = 3
    _refresh()
    assert review_live.load(BOT)["crux:CR-1"]["gates"]["revision"] == 2 and _rows(client)["CR-1"]["cr"]["code"] == "unchecked"


def test_one_merged_and_approved_that_cannot_be_read_waits_between_tries(client):
    site = _site(listed("CR-1", "merged", by=(ME,)))
    site.states = None      # its own read fails
    for _ in range(3):
        _refresh()
    assert site.calls.count(("state", "CR-1")) == 1
    asyncio.run(review_live.refresh(BOT, now=_now() + timedelta(seconds=review_live.RETRY_S + 60)))
    assert site.calls.count(("state", "CR-1")) == 2


def test_what_a_failed_write_left_there_is_the_bots(client):
    site = _site(listed("CR-1"))
    executor.record(BOT, "review", stage="done", outcome="failed", key="crux:CR-1", source="crux", change="CR-1", revision=2,
                    reason="the drafts could not be written", left_refs=["r2p1", "r2p2"])
    _reviewed("CR-1", at=_now(), blocking=False)
    site.mine[("CR-1", 2)] = [note("r2p1", location="TOP"), note("r2p2", blocking=True), note("r2p3")]
    _refresh()
    row = _rows(client)["CR-1"]
    assert [f["ref"] for f in row["findings"]] == ["r2p3"] and row["comments"]["problems"] == 0


# ── comments in the person's name ────────────────────────────────────────────

def test_a_comment_the_person_wrote_by_hand_counts_once_and_apart_from_the_bots(client):
    site = _site(listed("CR-1", "merged"), listed("CR-2"))
    # the Bot writes in the person's name: its own refs come back too
    site.mine = {("CR-1", 2): [note("r2p2", blocking=True), note("r2p9")],
                 ("CR-2", 2): [note("r2p4", blocking=True, published=False)]}
    _reviewed("CR-1", at=_now())
    _refresh()
    rows = _rows(client)
    assert [(f["by"], f["ref"], f["problem"]) for f in rows["CR-1"]["findings"]] == [("bot", "r2p2", True), ("you", "r2p9", False)]
    mine = rows["CR-1"]["findings"][1]
    assert (mine["title"], mine["file"], mine["line"], mine["item"]) == ("Name this.", "PkgA:src/y.py", 7, None)
    # on a change the Bot never read it is a comment given all the same
    assert rows["CR-2"]["comments"] == {"count": 1, "seen": "draft", "drafts": 1, "problems": 1, "open": 1, "fix": "open",
                                        "unread": False}
    assert rows["CR-2"]["waits"] is False and rows["CR-2"]["held"]["code"]


def test_comments_that_block_nothing_are_fixed_once_the_site_says_so_of_all(client):
    """One written by hand at the top of a merged change: it counts, and it was fixed."""
    site = _site(listed("CR-1", "merged"))
    _reviewed("CR-1", at=_now(), blocking=False)
    site.mine[("CR-1", 2)] = [note("r2p1", location="TOP", fixed=True), note("r2p2", fixed=False)]
    _refresh()
    said = _rows(client)["CR-1"]["comments"]
    assert (said["count"], said["problems"], said["fix"]) == (2, 0, None), "one is not"
    site.mine[("CR-1", 2)][1]["fixed"] = True
    asyncio.run(review_live.refresh(BOT, asked=True))
    site.listed[0]["updated_at"] = _now().isoformat()
    _refresh()
    said = _rows(client)["CR-1"]["comments"]
    assert (said["count"], said["fix"]) == (2, "fixed")
    # with a problem among them, the problem decides
    f = lambda problem, fix, state: {"problem": problem, "fix": fix, "state": state, "seen": "sent"}  # noqa: E731
    assert review_table._summed([f(True, "open", "open"), f(False, None, "fixed")], False)["fix"] == "open"
    assert review_table._summed([], False)["fix"] is None


def test_the_persons_comments_are_read_once_a_version_and_again_only_when_something_moved(client):
    site = _site(listed("CR-1"))
    own = lambda: [c for c in site.calls if c[0] == "own"]  # noqa: E731
    _refresh()
    _refresh()
    assert own() == [("own", "CR-1", 1), ("own", "CR-1", 2)] or own() == [("own", "CR-1", 2), ("own", "CR-1", 1)]
    site.calls.clear()
    site.listed[0]["approved_by"] = ["ana"]
    _refresh()
    assert own() == [("own", "CR-1", 2)], "something moved: the current version's again, never the older"
    site.calls.clear()
    asyncio.run(review_live.refresh(BOT, asked=True))
    assert own() == [("own", "CR-1", 2)], "the person asked"
    # a new version: read, and the one before it a last time
    site.calls.clear()
    site.listed[0] = listed("CR-1", rev=3)
    _refresh()
    assert sorted(own()) == [("own", "CR-1", 2), ("own", "CR-1", 3)]


def test_a_problem_of_the_persons_on_an_older_version_is_looked_at_until_it_is_fixed(client):
    site = _site(listed("CR-1"))
    site.mine = {("CR-1", 1): [note("r1p1", blocking=True)]}
    _reviewed("CR-1", at=_now(), blocking=False)
    _refresh()
    assert _rows(client)["CR-1"]["advice"] == "wait_fix"
    # marked fixed on the site: that moves nothing the site tells
    site.mine[("CR-1", 1)][0]["fixed"] = True
    _refresh()
    assert _rows(client)["CR-1"]["advice"] == "approve"
    site.calls.clear()
    _refresh()
    assert [c for c in site.calls if c[0] == "own"] == [], "nothing stands: not read again"


def test_nobody_is_told_to_approve_over_comments_that_were_not_read(client):
    """Their own blocking comment, while the site does not give their comments."""
    site = _site(listed("CR-1", rev=2))
    _reviewed("CR-1", at=_now(), blocking=False)
    site.mine[("CR-1", 2)] = [note("r2p1", blocking=True)]
    works = site.own_comments

    async def broken(thread):
        raise RuntimeError("down")
    site.own_comments = broken
    for _ in range(5):
        _refresh()
    row = _rows(client)["CR-1"]
    assert (row["advice"], row["comments"]["unread"]) == ("look_comments", True)
    site.own_comments = works
    _refresh()
    row = _rows(client)["CR-1"]
    assert (row["advice"], row["comments"]["problems"]) == ("wait_fix", 1), "however often it failed before"
    # fixed since: however often a read of it failed in between, it is looked at again
    for _ in range(4):
        site.own_comments = broken
        _refresh()
        assert _rows(client)["CR-1"]["advice"] == "wait_fix", "what was read stays"
        site.own_comments = works
        _refresh()
    site.mine[("CR-1", 2)] = [note("r2p1", blocking=True, fixed=True)]
    _refresh()
    assert _rows(client)["CR-1"]["advice"] == "look_comments", "version 1 waits for its next try"
    asyncio.run(review_live.refresh(BOT, now=_now() + timedelta(seconds=review_live.RETRY_S + 60)))
    row = _rows(client)["CR-1"]
    assert (row["advice"], row["comments"]["unread"]) == ("approve", False)
    assert review_live.load(BOT)["crux:CR-1"]["failed"] == {}


def test_a_read_that_never_ends_holds_no_other_back(client, monkeypatch):
    monkeypatch.setattr(review_live, "READ_TIMEOUT_S", 0.1)
    site = _site(listed("CR-1", rev=3))
    _reviewed("CR-1", at=_now(), blocking=False)
    works, hung = site.own_comments, []

    async def hangs(thread):
        if thread.ref["revision"] == 3:
            hung.append(3)
            await asyncio.sleep(9)
        return await works(thread)
    site.own_comments = hangs
    for _ in range(3):
        _refresh()
    assert {c for c in site.calls if c[0] in ("own", "approvals")} == \
        {("own", "CR-1", 2), ("own", "CR-1", 1), ("approvals", "CR-1", 2), ("approvals", "CR-1", 1)}
    assert _rows(client)["CR-1"]["comments"]["unread"] is True and len(hung) == 3


def test_many_problems_that_stand_are_looked_at_in_turn(client):
    site = _site(listed("CR-1", rev=7))
    _reviewed("CR-1", at=_now(), blocking=False)
    for v in range(1, 7):
        site.mine[("CR-1", v)] = [note(f"r{v}p1", blocking=True)]
    site.approvers[("CR-1", 1)] = [ME]
    for _ in range(8):
        _refresh()
    assert _rows(client)["CR-1"]["comments"]["problems"] == 6
    assert _rows(client)["CR-1"]["approved_you"] == {"revision": 1, "older": True}
    site.calls.clear()
    for _ in range(2):
        _refresh()
    assert {c[2] for c in site.calls if c[0] == "own"} == {1, 2, 3, 4, 5, 6}


def test_a_read_that_does_not_tell_the_version_says_so(client):
    """Read before the Bot's review, or one reviewed long ago with no word of its version."""
    site = _site(listed("CR-1", rev=None))
    _refresh()
    _reviewed("CR-1", at=_now(), blocking=False)
    row = _rows(client)["CR-1"]
    assert (row["advice"], row["waits"]) == ("look_version", True)
    site.states["CR-1"] = {"revision": 2}
    for _ in range(2):
        _refresh()
    assert _rows(client)["CR-1"]["advice"] == "approve"


def test_one_reviewed_long_ago_is_asked_for_with_what_its_review_read(client):
    site = _site(listed("CR-1"))
    _reviewed("CR-1", at=_now() - timedelta(days=review_table.MAX_DAYS + 1), blocking=False)
    seen, plain = [], site.change_state

    async def state(thread):
        seen.append(thread.ref.get("revision"))
        return await plain(thread)
    site.change_state = state
    kept = {"crux:CR-1": {"queued": {"title": "t"}, "state": {"status": "open", "revision": 3, "updated_at": _now().isoformat()}}}
    (todo,) = review_live._due(_records(), kept, _now())
    assert todo.record["revision"] == 2 and todo.record.get("outcome") == "done"


@pytest.mark.parametrize("said,recorded,seen", [
    (True, False, "sent"), (False, True, "draft"), (None, True, "sent"), (None, False, "unknown")])
def test_whether_the_author_can_see_it_is_never_guessed(client, said, recorded, seen):
    _reviewed("CR-1", at=_now(), published=recorded)
    from core.bots import ledger
    kept = {"crux:CR-1": {"published": {} if said is None else {"r2p2": said}}}
    (row,) = review_table.rows(ledger.read_ledger(BOT), kept)["rows"]
    assert (row["findings"][0]["seen"], row["comments"]["seen"]) == (seen, seen)


# ── the sources ──────────────────────────────────────────────────────────────

CR = "CR-100000001"


def test_the_queue_page_gives_every_change_of_the_week(tmp_path):
    server = FollowServer()
    src = make(server, Clock(), tmp_path)
    line = lambda cid, rev, title, by, status, when: (  # noqa: E731
        f"|[ana][1]|[{cid}][2]|[{rev}][3]|[{title}][2]|{by}|{status}|about 1 hour ago {when}|")
    server.queue = page([line(CR, 2, r"\[PkgA\] Bound the cache \(T-1\)", "__ bob, carol", "SHIPPED __", "2026-12-08 01:39:01 PST"),
                         line("CR-100000002", 1, "Two", "", "CANCELED", "2026-07-08 01:39:01 PDT"),
                         line("CR-100000003", 4, "Three", "", "OPEN", "a while back")])
    got = {q["change"]: q for q in asyncio.run(src.queue("b", 7))}
    assert got[CR] == {"change": CR, "revision": 2, "status": "merged", "title": "[PkgA] Bound the cache (T-1)",
                       "author": "ana", "approved_by": ["bob", "carol"], "updated_at": "2026-12-08T09:39:01+00:00",
                       "url": crux.review_url(HOST, CR), "you": ALIAS}
    assert (got["CR-100000002"]["status"], got["CR-100000002"]["updated_at"]) == ("abandoned", "2026-07-08T08:39:01+00:00")
    assert (got["CR-100000003"]["status"], got["CR-100000003"]["updated_at"]) == ("open", None)
    (url,) = [a["urls"][0] for n, a in server.calls if n == "ReadInternalWebsites"]
    assert "canceled=true" in url and "/to-user/" in url
    # what decides a review asks as before, and only the reviewer queue may be asked with it
    with pytest.raises(crux.CallRefused):
        src._check("ReadInternalWebsites", {"urls": [crux.queue_url(HOST, ALIAS, "2026-12-01", "2026-12-09",
                                                                    page=crux.FROM_USER, canceled=True)]})
    with pytest.raises(crux.CallRefused):
        src._check("ReadInternalWebsites", {"urls": [url.replace("canceled=true", "canceled=false")]})


def test_the_required_checks_and_approvals_of_the_current_version(tmp_path):
    server = FollowServer()
    src = make(server, Clock(), tmp_path)
    server.add_change(CR, 2)
    thread = asyncio.run(src._thread(asyncio.run(src._cr_info(CR)), 2))
    run = lambda name, status, required=True: {"partner_id": name, "required": required, "status": status}  # noqa: E731
    server.approval = {"approved": False, "allApprovals": [{"id": "bob"}], "analyzers": [
        run("Scan", "PASS"), run("Tests", "SKIPPED"), run("Dry Run Build", "FAULT"), run("Coverage", "BLOCKED"),
        run("Lint", "FAIL", required=False), run("New", "PONDERING")]}
    state = asyncio.run(src.change_state(thread))
    assert state["gates"] == {"met": False, "checks": [
        {"name": "Dry Run Build", "kind": "build", "status": "fault"}, {"name": "Coverage", "kind": "", "status": "blocked"},
        {"name": "New", "kind": "", "status": "unknown"}]}
    # an answer without them says nothing, never "all passed"
    server.approval = {"approved": True, "allApprovals": []}
    assert asyncio.run(src.change_state(thread))["gates"] is None
    assert asyncio.run(src.approvers_at(thread, 1)) == []
    assert ("CodeReviewReadActions", {"action": "get-approval-status", "cr": CR, "revision": 1}) in server.calls


def test_the_persons_own_comments_count_wherever_they_stand_and_no_answer_does(tmp_path):
    server = FollowServer()
    src = make(server, Clock(), tmp_path)
    server.add_change(CR, 2)
    thread = asyncio.run(src._thread(asyncio.run(src._cr_info(CR)), 2))
    at = "PkgA:src/x.py::1::1:"
    server.comments[(CR, 2)] = [
        {**comment("r2p1", author=ALIAS), "location": at, "importance": 0},
        {**comment("r2p2", author=ALIAS), "location": "TOP", "importance": 1},
        {**comment("r2p3", author=ALIAS), "location": "TOP", "importance": 0},
        {**comment("r2p4", author="bob"), "location": at, "importance": 1},
        {**comment("r2p5", author=ALIAS, parent="r2p4"), "location": at},             # an answer
        {**comment("r2p6", author="bob", parent="r2p1"), "location": at}]
    got = {c["ref"]: c for c in asyncio.run(src.own_comments(thread))}
    assert {ref: c["blocking"] for ref, c in got.items()} == {"r2p1": False, "r2p2": True, "r2p3": False}
    assert [r["author"] for r in got["r2p1"]["replies"]] == ["bob"]


def test_github_says_what_its_search_tells_and_nothing_more(tmp_path):
    from core.bots.inputs import BotThread
    from tests.test_bots_review_github import REPO, SHA1, World, _hit, _pr, _source
    world = World()
    world.prs[8] = _pr(8, SHA1)
    world.open_hits = [{**_hit(8), "state": "open", "title": "Fix the build", "user": {"login": "ana"}}]
    world.reviewed_open_hits = world.merged_hits = []
    gh = world.fake()
    src = _source(gh, tmp_path)
    (got,) = asyncio.run(src.queue(BOT, 7))
    assert (got["change"], got["status"], got["you"]) == (f"{REPO}#8", "open", "octo-person")
    assert (got["revision"], got["approved_by"]) == (None, None), "the search tells neither"
    merged = [c["path"] for c in gh.calls if "is:merged" in c["path"]]
    assert merged and all("merged:%3E%3D" in p for p in merged)
    state = asyncio.run(src.change_state(BotThread(id="g", input="code_review", ref={"source": "github", "change": f"{REPO}#8"})))
    assert "gates" not in state
    # so the page says its checks are not known, and an approval is read with the change itself
    kept = review_live._take_queue({}, {"github": [got]}, read_now())
    assert "approved_by" not in kept[f"github:{REPO}#8"]["state"] and "state_at" not in kept[f"github:{REPO}#8"]
    assert review_table._cr("open", False, None)["code"] == "unchecked"


def test_github_gives_what_the_person_wrote_at_the_top_too(tmp_path):
    from core.bots.inputs import BotThread
    from tests.test_bots_review_github import REPO, SHA1, World, _pr, _source
    world = World()
    world.prs[8] = _pr(8, SHA1)
    src, me = _source(world.fake(), tmp_path), {"login": "octo-person"}
    lists = {"pull_comments": [], "reviews": [
        {"id": 5, "user": me, "state": "COMMENTED", "body": "Split this."}, {"id": 6, "user": me, "state": "APPROVED", "body": ""},
        {"id": 7, "user": {"login": "ana"}, "state": "COMMENTED", "body": "No."}, {"id": 9, "user": me, "state": "PENDING", "body": "Not sent."}],
        "conversation": [{"id": 5, "user": me, "body": "Which release?"}, {"id": 6, "user": {"login": "ana"}, "body": "The next."}]}

    async def paged(tool, path, pages=10):
        assert src._gate.check(tool) is None
        return lists[tool]
    src._paged = paged
    got = asyncio.run(src.own_comments(BotThread(id="g", input="code_review", ref={"source": "github", "change": f"{REPO}#8"})))
    assert [(c["ref"], c["content"], c["location"], c["fixed"], c["published"], c["blocking"]) for c in got] == [
        ("review:5", "Split this.", "TOP", None, True, False), ("review:9", "Not sent.", "TOP", None, False, False),
        ("conversation:5", "Which release?", "TOP", None, True, False)]


def test_github_every_change_is_the_whole_queue_and_when_a_head_was_made(tmp_path):
    from tests.test_bots_review_github import SHA1, World, _hit, _source
    world = World()
    world.open_hits = [{**_hit(8), "state": "open", "user": {"login": "ana"}, "repository_url": "https://api.github.com/repos/else/where"},
                       {**_hit(9), "state": "open", "user": {"login": "octo-person"}, "repository_url": "https://api.github.com/repos/else/where"}]
    world.reviewed_open_hits = world.merged_hits = []
    src = _source(world.fake(), tmp_path)
    assert asyncio.run(src.queue(BOT, 7)) == []
    assert [q["change"] for q in asyncio.run(src.queue(BOT, 7, every=True))] == ["else/where#8"], "not the person's own"
    snap = {"sha": SHA1, "created_at": "2026-12-01T00:00:00Z"}
    moved = {"head": SHA1, "moved": True, "since": "2026-12-06T00:00:00Z", "touched": "2026-12-05T00:00:00Z"}
    assert src._made_at(moved, snap) == "2026-12-05T00:00:00+00:00"
    # a push it has yet to see was made after the ones it saw, whatever they were
    snap["updated_at"] = "2026-12-07T00:00:00Z"
    assert src._made_at({**moved, "head": "b" * 40, "moved": False}, snap) == "2026-12-07T00:00:00Z"
    for entry in (None, {**moved, "moved": False}):
        assert src._made_at(entry, snap) == "2026-12-01T00:00:00Z"
