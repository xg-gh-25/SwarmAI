"""The table on a review Bot's Work page (core/bots/review_table.py, design
docs/design/2026-12-08-bots-review.md §3.11) and what the review records for it
(core/bots/review.py): the source facts, the three REVIEW fields kept only in the record,
the written comments, the live read with its fallback, the person-only route and the
advice rule, one test per branch. Made-up changes, packages and people only."""
from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

import pytest

from core.bots import executor, inputs, ledger, review, review_live, review_table
from core.bots.inputs import BotThread
from tests.caller_helpers import NOT_PERSON, with_caller
from tests.test_bots_review import (  # noqa: F401 — fixtures used by name
    BOT, FakeReview, _clean, block, change, finding, install, make_workspace,
    ready, recall, reviews, session, wake,
)

CREATED = "2026-12-07T08:30:00+00:00"
#: a made-up token in the shape the credential redactor knows, built so no scanner reads a literal
FAKE_TOKEN = "ghp" + "_" + "abcdefghijklmnopqrstuvwxyz0123456789"
FAKE_KEY = "AKIA" + "IOSFODNN7EXAMPLE"
EXTRA = {"what": "Adds an eviction bound to the cache.",
         "decisions": ["Bound the cache at 1000 entries", "Evict the oldest entry first"],
         "direction": {"fit": "aligned", "why": "Matches the decision to bound every cache."}}


@pytest.fixture(autouse=True)
def _no_rounds(monkeypatch):
    monkeypatch.setattr(review_live, "_rounds", {})
    monkeypatch.setattr(review_live, "_started", {})


def _row(rec: dict, records: list[dict], live, late: str = "") -> dict:
    """One row from a live read *live* (``review_table.read_live``'s shape) stored just
    now, or none (*live* None)."""
    now = datetime.now(timezone.utc)
    entry = None if live is None else {**live, "state_at": now.isoformat()}
    return review_table._row(rec, records, entry, live=True, now=now, stale_s=900.0)


def _refresh() -> dict:
    """One round of the runtime's refresh of the stored live state (core/bots/review_live)."""
    return asyncio.run(review_live.refresh(BOT))


def _read(client, query: str = ""):
    """The runtime's round, then the page's read (which reads no source itself)."""
    _refresh()
    return client.get(f"/api/bots/{BOT}/reviews{query}")


def dated(cid: str = "CR-1", rev: int = 2, **kw) -> BotThread:
    t = change(cid, rev, **kw)
    return BotThread(id=t.id, input=t.input, title=t.title, public=t.public, ref=t.ref,
                     facts={**t.facts, "created_at": CREATED})


# ── the advice rule ──────────────────────────────────────────────────────────

@pytest.mark.parametrize("status,blocking_open,fit,expected", [
    # 1. an open blocking comment on a merged change: before every other rule
    ("merged", 1, None, "fix_after_merge"),
    ("merged", 2, "conflict", "fix_after_merge"),
    # 2. an abandoned change needs nothing, whatever else holds
    ("abandoned", 1, "duplicate", "none"),
    ("abandoned", 0, None, "none"),
    # nor does one whose state is not known: never open, never approvable
    ("unknown", 1, None, "none"),
    ("unknown", 0, "aligned", "none"),
    # 3. an open blocking comment, not merged: before the direction
    ("open", 1, "conflict", "wait"),
    ("open", 1, None, "wait"),
    # 4. conflict or duplicate
    ("open", 0, "conflict", "dont_approve"),
    ("open", 0, "duplicate", "dont_approve"),
    ("merged", 0, "duplicate", "dont_approve"),
    # 5. not merged
    ("open", 0, "concern", "approve"),
    ("open", 0, "aligned", "approve"),
    ("open", 0, None, "approve"),
    # 6. merged, nothing open that blocks
    ("merged", 0, "aligned", "none"),
    ("merged", 0, None, "none"),
])
def test_advice_branches_in_order(status, blocking_open, fit, expected):
    assert review_table.advice(status, blocking_open, fit) == expected


def test_a_blocking_comment_counts_as_open_in_every_state_but_fixed():
    rec = {"kind": "review", "stage": "done", "outcome": "done", "key": "crux:CR-1", "source": "crux",
           "change": "CR-1", "revision": 2, "status": "open", "comments": [
               {"blocking": True, "ref": "r2p2"},
               {"blocking": True, "ref": "r2p3"},
               {"blocking": True, "ref": "r2p4"},
               {"blocking": True, "ref": None},
               {"blocking": False, "ref": "r2p5"}]}
    live = {"state": {"status": "open", "approved": False}, "error": "", "facts": {},
            "details": {r: {"fixed": v, "content": "", "location": None, "replies": []}
                        for r, v in {"r2p2": True, "r2p4": False, "r2p5": False}.items()}}
    row = _row(rec, [rec], live, "")
    # not fixed is open whether or not the record saw it published: the person may publish later
    assert [f["state"] for f in row["findings"]] == ["fixed", "unknown", "open", "open", "kept"]
    assert row["blocking_open"] == 3 and row["advice"] == "wait"


def test_a_blocking_comment_of_an_earlier_revision_still_counts():
    """A later revision's review does not repeat a comment still open: the newest record
    alone would say approve while the earlier blocking comment stands."""
    first = {"kind": "review", "stage": "done", "outcome": "done", "key": "crux:CR-1", "source": "crux",
             "change": "CR-1", "revision": 1, "status": "open", "published": True,
             "thread_ref": {"source": "crux", "change": "CR-1", "revision": 1},
             "comments": [{"blocking": True, "ref": "r1p2", "title": "Old bug"},
                          {"blocking": True, "ref": "r1p3", "title": "Fixed since"}]}
    second = {**first, "revision": 2, "thread_ref": {"source": "crux", "change": "CR-1", "revision": 2},
              "comments": [], "settled": ["r1p3"]}
    row = _row(second, [first, second], None, "late")
    assert [(f["ref"], f["revision"]) for f in row["findings"]] == [("r1p2", 1)]
    assert row["blocking_open"] == 1 and row["advice"] == "wait"
    # each comment is read on the revision it was written on
    assert review_table._groups(review_table._change_comments(second, [first, second])) == \
        [({"source": "crux", "change": "CR-1", "revision": 1}, ["r1p2"])]


# ── what the review records ─────────────────────────────────────────────────

def test_the_new_review_fields_are_checked_and_never_written():
    thread = dated()
    extra = {"what": "Adds [a cache](https://elsewhere.example.com/x) for @someone " + "x" * 400,
             "decisions": [f"decision {i}" for i in range(7)] + [3],
             "direction": {"fit": "duplicate", "why": "Same as CR-7. " + "y" * 600}}
    out = review.parse_review(block(finding(), extra=extra), thread, prefixes=[], bot_name="B")
    assert "elsewhere" not in out.what and "@​someone" in out.what
    assert len(out.what) <= review.WHAT_CHARS
    assert out.decisions == [f"decision {i}" for i in range(5)]
    assert out.dropped["decisions over the limit"] == 2
    assert out.direction["fit"] == "duplicate" and len(out.direction["why"]) <= review.WHY_CHARS
    # kept only in the record: never part of a comment written on the change
    assert len(out.comments) == 1
    for text in ("Adds", "decision 0", "Same as CR-7"):
        assert text not in out.comments[0].body
    assert out.findings == [{"severity": "blocking", "title": "Unbounded cache", "file": "PkgA:src/x.py",
                             "line": 1, "end_line": 1, "body": "The cache never evicts.", "blocking": True}]
    # an unknown fit, a credential and a direction that is not a mapping are left out, counted
    bad = review.parse_review(block(extra={"what": "key " + FAKE_KEY + " here",
                                           "decisions": ["token " + FAKE_TOKEN, "ok"],
                                           "direction": {"fit": "maybe", "why": "?"}}),
                              thread, prefixes=[], bot_name="B")
    assert bad.what == "" and bad.decisions == ["ok"] and bad.direction is None
    assert {"what looked like a credential", "a decision looked like a credential",
            "direction with an unknown fit"} <= set(bad.dropped)
    worse = review.parse_review(block(extra={"direction": "aligned"}), thread, prefixes=[], bot_name="B")
    assert worse.direction is None and worse.dropped["direction with an unknown fit"] == 1
    # a block without them is a review as before
    plain = review.parse_review(block(), thread, prefixes=[], bot_name="B")
    assert (plain.what, plain.decisions, plain.direction) == ("", [], None)


def test_the_preamble_asks_for_the_three_fields():
    for word in ('"what"', '"decisions"', '"direction"', "aligned | concern | conflict | duplicate",
                 "never written on the change"):
        assert word in review.REVIEW_PREAMBLE


def test_a_silent_clean_review_records_what_the_table_needs(tmp_path, monkeypatch, session, recall):
    ws = make_workspace(tmp_path, monkeypatch)
    path = ws / "Bots" / BOT / "bot.yaml"
    path.write_text(path.read_text(encoding="utf-8") + "review:\n  when_clean: silent\n", encoding="utf-8")
    ready(ws)
    src = install(monkeypatch, FakeReview(threads=[dated()]))
    session.answer = block(view="looks-good", summary="Nothing to fix.", extra=EXTRA)
    assert wake(ws) == "done"
    assert src.posted == [], "a silent clean review writes nothing on the change"
    (done,) = reviews()
    assert done["reason"] == review.SILENT_REASON
    assert (done["title"], done["author"], done["created_at"], done["packages"]) == \
        ("Fix the cache", "alice", CREATED, ["PkgA"])
    assert done["what"] == EXTRA["what"] and done["decisions"] == EXTRA["decisions"]
    assert done["direction"] == EXTRA["direction"] and done["summary"] == "Nothing to fix."
    assert done["comments"] == []
    assert done["thread_ref"]["change"] == "CR-1" and done["thread_ref"]["source"] == "crux"


def test_a_failed_review_records_the_source_facts(tmp_path, monkeypatch, session, recall):
    ws = make_workspace(tmp_path, monkeypatch)
    ready(ws)
    install(monkeypatch, FakeReview(threads=[dated()], fail_fetch={"crux:CR-1@2"}))
    wake(ws)
    (failed,) = reviews()
    assert failed["outcome"] == "failed"
    assert (failed["title"], failed["author"], failed["created_at"], failed["packages"]) == \
        ("Fix the cache", "alice", CREATED, ["PkgA"])


def test_written_comments_are_recorded_with_their_refs(tmp_path, monkeypatch, session, recall):
    ws = make_workspace(tmp_path, monkeypatch)
    ready(ws)
    install(monkeypatch, FakeReview(threads=[dated()]))
    session.answer = block(finding(), finding(severity="suggestion", title="Name", line=1,
                                              body="A clearer name."), extra=EXTRA)
    assert wake(ws) == "done"
    (done,) = reviews()
    assert done["published"] is False and done["refs"] == ["r2p1", "r2p2", "r2p3"]
    assert [(c["ref"], c["severity"], c["title"], c["blocking"], c["published"]) for c in done["comments"]] == [
        ("r2p2", "blocking", "Unbounded cache", True, False), ("r2p3", "suggestion", "Name", False, False)]
    assert done["comments"][0]["file"] == "PkgA:src/x.py" and done["comments"][0]["line"] == 1
    assert done["what"] == EXTRA["what"]
    (drafted,) = reviews("drafted")
    assert [c["ref"] for c in drafted["comments"]] == ["r2p2", "r2p3"] and drafted["what"] == EXTRA["what"]


def test_a_run_again_after_drafting_keeps_what_was_recorded(tmp_path, monkeypatch, session, recall):
    ws = make_workspace(tmp_path, monkeypatch)
    ready(ws)
    src = install(monkeypatch, FakeReview(threads=[dated()]))
    comments = [{"severity": "blocking", "title": "T", "file": "PkgA:src/x.py", "line": 1, "end_line": 1,
                 "body": "B", "blocking": True, "ref": "r2p2"}]
    executor.record(BOT, "review", stage="drafted", thread="crux:CR-1@2", key="crux:CR-1", revision=2,
                    refs=["r2p1", "r2p2"], view="has-blocking", findings=1, for_you=[], resolve=[], replies_seen=[], top_ref="r2p1", comments=comments, **EXTRA,
                    summary="Drafted before.")
    assert wake(ws) == "done"
    assert src.posted == [] and session.calls == [], "drafted before: nothing reviewed again"
    done = reviews()[-1]
    assert done["comments"] == [{**comments[0], "published": False}]
    assert done["what"] == EXTRA["what"] and done["direction"] == EXTRA["direction"]
    assert done["summary"] == "Drafted before." and done["title"] == "Fix the cache"


def test_the_prompt_lists_other_changes_of_the_same_packages_only(tmp_path, monkeypatch, session, recall):
    ws = make_workspace(tmp_path, monkeypatch)
    ready(ws)
    executor.record(BOT, "review", stage="done", outcome="done", thread="crux:CR-5@1", key="crux:CR-5",
                    source="crux", change="CR-5", revision=1, title="Cache earlier", what="Bounds a cache.",
                    packages=["PkgA"], status="open")
    install(monkeypatch, FakeReview(threads=[
        dated("CR-1"), dated("CR-2", title="Same package"),
        dated("CR-3", packages=("PkgB",), files=("PkgB:src/y.py",), title="Other package title")]))
    assert wake(ws) == "done"
    first = next(m for m, _k in session.calls if '"change": "CR-1"' in m)
    assert "Cache earlier" in first and "Bounds a cache." in first and "Same package" in first
    assert "Other package title" not in first
    third = next(m for m, _k in session.calls if '"change": "CR-3"' in m)
    assert "Cache earlier" not in third and "No other change in the same packages" in third


def test_other_changes_skip_old_follow_up_and_other_source_records():
    now = datetime(2026, 12, 10, 12, 0, tzinfo=timezone.utc)
    base = {"kind": "review", "stage": "done", "outcome": "done", "source": "crux", "packages": ["PkgA"]}
    records = [
        {**base, "key": "crux:CR-8", "change": "CR-8", "title": "old", "at": (now - timedelta(days=8)).isoformat()},
        {**base, "key": "crux:CR-9", "change": "CR-9", "title": "followup", "follow": 1, "at": now.isoformat()},
        {**base, "key": "github:a/b#1", "change": "a/b#1", "source": "github", "title": "gh", "at": now.isoformat()},
        {**base, "key": "crux:CR-6", "change": "CR-6", "title": "v1", "at": now.isoformat()},
        {**base, "key": "crux:CR-6", "change": "CR-6", "title": "v2", "at": now.isoformat()},
    ]
    got = review.other_changes(dated(), records, [], now=now)
    assert [o["title"] for o in got] == ["v2"]


# ── the table and its live read ──────────────────────────────────────────────

@dataclass
class LiveSource:
    """A review source's two live reads, counted: ``facts`` the change's title, author
    and created_at it gives; ``content`` / ``location`` / ``replies`` per ref."""
    status: str = "open"
    approved: bool = False
    fixed: dict = field(default_factory=dict)
    fail: bool = False
    hang: bool = False
    calls: list = field(default_factory=list)
    facts: dict = field(default_factory=dict)
    content: dict = field(default_factory=dict)
    #: the drafts start with the review-level comment, at the top of the change
    location: dict = field(default_factory=lambda: {"r2p1": "TOP"})
    replies: dict = field(default_factory=dict)

    async def change_state(self, thread):
        self.calls.append(("state", thread.ref.get("change")))
        if self.hang:
            await asyncio.sleep(30)
        if self.fail:
            raise RuntimeError("the review system did not answer")
        return {"status": self.status, "approved": self.approved, **self.facts}

    async def comment_details(self, thread, refs, *, text=True):
        self.calls.append(("comments", thread.ref.get("change"), tuple(refs)))
        if self.fail:
            raise RuntimeError("no comments")
        return {r: {"fixed": self.fixed.get(r, False), "content": self.content.get(r, ""),
                    "location": self.location.get(r), "replies": self.replies.get(r, [])} for r in refs}


def _by_kind(row: dict, kind: str) -> list[dict]:
    return [f for f in row["findings"] if f["kind"] == kind]


def _put(kind: str, at: datetime, **fields) -> None:
    """One ledger line written at *at* (``append_record`` stamps the time now)."""
    path = ledger.ledger_path(BOT)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps({**fields, "v": ledger.VERSION, "at": at.isoformat(), "bot": BOT,
                             "kind": kind}) + "\n")


def _reviewed(cid: str, *, at: datetime, blocking: bool = True, fit: str = "aligned",
              published: bool = True, **kw) -> None:
    _put("review", at, stage="done", outcome="done", thread=f"crux:{cid}@2", key=f"crux:{cid}",
                    source="crux", change=cid, revision=2, url=f"https://reviews.example.com/r/{cid}",
                    status=kw.pop("status", "open"), view="has-blocking" if blocking else "looks-good",
                    refs=["r2p1", "r2p2"] if blocking else [], published=published,
                    title=f"Title of {cid}", author="bob", created_at=CREATED, packages=["PkgA"],
                    thread_ref={"source": "crux", "change": cid, "revision": 2, "packages": ["PkgA"]},
                    what=f"What {cid} does.", decisions=["One decision"],
                    direction={"fit": fit, "why": "Because."}, summary="S",
                    comments=[{"severity": "blocking", "title": "A bug", "file": "PkgA:src/x.py", "line": 3,
                               "end_line": 3, "body": "It breaks.", "blocking": True, "ref": "r2p2",
                               "published": published}] if blocking else [],
                    **kw)


@pytest.fixture
def client(tmp_path, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from routers import bots as bots_router
    make_workspace(tmp_path, monkeypatch)
    app = FastAPI()
    app.include_router(bots_router.router)
    tc = TestClient(app)
    tc.caller = with_caller(app)
    return tc


def _now() -> datetime:
    return datetime.now(timezone.utc)


def test_the_table_rows_live_state_and_counts(client, monkeypatch):
    live = LiveSource(fixed={})
    inputs.register_review_source("crux", live)
    now = _now()
    _reviewed("CR-1", at=now - timedelta(hours=3))                        # open blocking -> wait
    _reviewed("CR-2", at=now - timedelta(hours=2), blocking=False)        # -> approve
    _reviewed("CR-3", at=now - timedelta(hours=1), blocking=False, fit="duplicate")
    _reviewed("CR-9", at=now - timedelta(days=8), blocking=False)         # outside the window
    _put("review", now, stage="done", outcome="done", thread="crux:CR-2@2~1", key="crux:CR-2",
         source="crux", change="CR-2", revision=2, follow=1)
    r = _read(client, "?days=7")
    assert r.status_code == 200
    body = r.json()
    assert [x["change"] for x in body["rows"]] == ["CR-3", "CR-2", "CR-1"], "newest first; follow-up left out"
    first = body["rows"][2]
    assert {"change", "url", "revision", "created_at", "title", "packages", "author", "what", "decisions",
            "direction", "view", "findings", "status", "approved", "advice", "live"} <= set(first)
    assert first["title"] == "Title of CR-1" and first["created_at"] == CREATED and first["author"] == "bob"
    (bug,) = _by_kind(first, "blocking")
    assert bug["state"] == "open" and bug["title"] == "A bug" and bug["replies"] == []
    assert first["live"] is True and first["advice"] == "wait"
    assert [x["advice"] for x in body["rows"]] == ["dont_approve", "approve", "wait"]
    assert body["counts"] == {"reviewed": 3, "need_you": 2, "approve": 1, "done": 0,
                              "reviewing": 2, "cancelled": 0, "unfixed": 0,
                              "blocking": 1, "blocking_open": 1, "for_you": 0, "summaries": 1, "silent": 2,
                              "fixed": 0, "wakes": 0}
    assert [x["can_approve"] for x in body["rows"]] == [False, True, False]
    assert first["stale"] is False and first["live_at"] and body["read_at"] and body["refreshing"] is False
    # the page read again: nothing is read from the source (the store answers)
    n = len(live.calls)
    assert client.get(f"/api/bots/{BOT}/reviews").status_code == 200
    assert len(live.calls) == n
    # the comment fixed and the change merged: done, at the runtime's next round
    live.status, live.fixed = "merged", {"r2p2": True}
    rows = {x["change"]: x for x in _read(client).json()["rows"]}
    assert _by_kind(rows["CR-1"], "blocking")[0]["state"] == "fixed" and rows["CR-1"]["advice"] == "none"
    assert rows["CR-1"]["status"] == "merged"


def test_an_open_blocking_comment_on_a_merged_change_is_fixed_after_merge(client):
    inputs.register_review_source("crux", LiveSource(status="merged"))
    _reviewed("CR-1", at=_now())
    (row,) = _read(client).json()["rows"]
    assert row["advice"] == "fix_after_merge" and row["blocking_open"] == 1


def test_a_live_read_that_fails_shows_the_recorded_status(client):
    live = LiveSource(fail=True)
    inputs.register_review_source("crux", live)
    now = _now()
    _reviewed("CR-1", at=now - timedelta(hours=1), blocking=False)
    _reviewed("CR-2", at=now, blocking=True)
    # the runner saw CR-1 merged after its review: that wins over the review's own status
    executor.record(BOT, "follow", stage="stopped", key="crux:CR-1", revision=2, why="merged")
    _reviewed("CR-3", at=now - timedelta(hours=2), blocking=False)
    rows = {x["change"]: x for x in _read(client).json()["rows"]}
    # merged with no comment of the Bot: final as recorded, never read
    assert rows["CR-1"]["live"] is True and rows["CR-1"]["live_error"] == ""
    assert rows["CR-1"]["status"] == "merged" and rows["CR-1"]["advice"] == "none"
    assert rows["CR-3"]["live"] is False and "could not be read" in rows["CR-3"]["live_error"]
    assert rows["CR-3"]["status"] == "open" and rows["CR-3"]["stale"] is True
    # never read: its advice says approve, yet it is not offered for approval
    assert rows["CR-3"]["advice"] == "approve" and rows["CR-3"]["can_approve"] is False
    # its comment's state is unknown, so it still counts as open
    assert _by_kind(rows["CR-2"], "blocking")[0]["state"] == "unknown" and rows["CR-2"]["advice"] == "wait"
    assert _by_kind(rows["CR-2"], "blocking")[0]["replies"] is None, "not read: null"
    # the page reads nothing; the runtime's next round reads again
    n = len(live.calls)
    client.get(f"/api/bots/{BOT}/reviews")
    assert len(live.calls) == n
    _refresh()
    assert len(live.calls) > n


def test_a_source_that_does_not_answer_in_time_shows_the_recorded_status(client, monkeypatch):
    monkeypatch.setattr(review_live, "READ_TIMEOUT_S", 0.2)
    inputs.register_review_source("crux", LiveSource(hang=True))
    _reviewed("CR-1", at=_now(), blocking=False, status="open")
    (row,) = _read(client).json()["rows"]
    assert row["live"] is False and row["live_error"] == "the review source did not answer in 0.2 s"
    assert row["status"] == "open" and row["advice"] == "approve" and row["can_approve"] is False


def test_rows_over_the_bound_of_a_round_are_read_by_the_next(client, monkeypatch):
    monkeypatch.setattr(review_live, "MAX_PER_ROUND", 1)
    live = LiveSource()
    inputs.register_review_source("crux", live)
    now = _now()
    _reviewed("CR-1", at=now - timedelta(hours=1), blocking=False)
    _reviewed("CR-2", at=now, blocking=False)
    rows = _read(client).json()["rows"]
    assert [x["live"] for x in rows] == [True, False]
    assert {c[1] for c in live.calls} == {"CR-2"}
    assert rows[1]["live_error"] == "the state of this change was not read yet"
    # the next round takes the one never read first
    live.calls.clear()
    rows = _read(client).json()["rows"]
    assert [x["live"] for x in rows] == [True, True] and {c[1] for c in live.calls} == {"CR-1"}


def test_a_source_not_set_up_here_says_so(client):
    _reviewed("CR-1", at=_now(), blocking=False)
    (row,) = _read(client).json()["rows"]
    assert row["live"] is False and row["live_error"] == "the review source is not set up here"


def test_a_record_from_before_the_table_still_has_its_blocking_comments(client):
    inputs.register_review_source("crux", LiveSource())
    executor.record(BOT, "review", stage="done", outcome="done", thread="crux:CR-4@2", key="crux:CR-4",
                    source="crux", change="CR-4", revision=2, status="open", view="has-blocking",
                    refs=["r2p1", "r2p2", "r2p3"], blocking_refs=["r2p3"], top_ref="r2p1", published=True)
    (row,) = _read(client).json()["rows"]
    assert [(f["ref"], f["kind"], f["blocking"], f["state"]) for f in row["findings"]] == \
        [("r2p1", "summary", False, "open"), ("r2p2", "comment", False, "open"),
         ("r2p3", "blocking", True, "open")]
    assert row["advice"] == "wait" and row["title"] == "" and row["what"] == ""


@pytest.mark.parametrize("who", NOT_PERSON)
def test_only_the_person_reads_the_table(client, who):
    live = LiveSource()
    inputs.register_review_source("crux", live)
    _reviewed("CR-1", at=_now())
    client.caller["caller"] = who
    r = client.get(f"/api/bots/{BOT}/reviews")
    assert r.status_code == 403 and live.calls == []
    # nor asks for a refresh, nor records a choice
    assert client.post(f"/api/bots/{BOT}/reviews/refresh").status_code == 403
    assert client.post(f"/api/bots/{BOT}/reviews/choice",
                       json={"item": "crux:CR-1#r2p2", "choice": "no_follow"}).status_code == 403
    assert review_live._rounds == {} and not ledger.read_ledger(BOT, kinds=("review_choice",))


def test_the_window_is_bounded(client):
    inputs.register_review_source("crux", LiveSource())
    _reviewed("CR-1", at=_now() - timedelta(days=20), blocking=False)
    assert client.get(f"/api/bots/{BOT}/reviews?days=7").json()["rows"] == []
    body = client.get(f"/api/bots/{BOT}/reviews?days=400").json()
    assert body["days"] == review_table.MAX_DAYS and len(body["rows"]) == 1


# ── the sources' live reads ──────────────────────────────────────────────────

def test_crux_gives_the_created_time_and_the_change_state(tmp_path):
    from tests.test_bots_review_crux import Clock
    from tests.test_bots_review_crux_follow import FollowServer, make
    server = FollowServer()
    src = make(server, Clock(), tmp_path)
    server.add_change("CR-100000001", 2)
    info = asyncio.run(src._cr_info("CR-100000001"))
    thread = asyncio.run(src._thread(info, 2))
    created = server.changes["CR-100000001"]["createdAt"]
    assert thread.facts["created_at"] == datetime.fromtimestamp(created, tz=timezone.utc).isoformat()
    # the approval rules met with nobody approving is not an approval
    facts = {"title": info.summary, "author": info.author, "created_at": thread.facts["created_at"]}
    assert all(facts.values())
    facts["revision"] = 2
    assert asyncio.run(src.change_state(thread)) == {"status": "open", "approved": False, "approved_by": [], **facts}
    server.approval = {"approved": True, "allApprovals": [{"id": "carol"}]}
    assert asyncio.run(src.change_state(thread)) == {"status": "open", "approved": True, "approved_by": ["carol"],
                                                     **facts}
    server.changes["CR-100000001"]["status"] = "DISCARDED"
    assert asyncio.run(src.change_state(thread))["status"] == "abandoned"
    server.changes["CR-100000001"]["merged"] = True
    assert asyncio.run(src.change_state(thread))["status"] == "merged"
    reads = {(name, args.get("action")) for name, args in server.calls if name == "CodeReviewReadActions"}
    assert reads <= {("CodeReviewReadActions", "get-cr-info"), ("CodeReviewReadActions", "get-approval-status")}
    # an answer without createdAt gives no created time
    del server.changes["CR-100000001"]["createdAt"]
    again = asyncio.run(src._thread(asyncio.run(src._cr_info("CR-100000001")), 2))
    assert "created_at" not in again.facts
    assert "created_at" not in asyncio.run(src.change_state(thread)), "an optional key, given only when known"


def test_github_gives_the_created_time_and_the_change_state(tmp_path):
    from tests.test_bots_review_github import REPO, SHA1, World, _pr, _source
    world = World()
    world.prs[8] = {**_pr(8, SHA1), "created_at": "2026-12-06T07:00:00Z"}
    gh = world.fake()
    src = _source(gh, tmp_path)
    snap = asyncio.run(src._pull(REPO, 8))
    thread = src._thread(f"{REPO}#8", snap, 1, world.files)
    assert thread.facts["created_at"] == "2026-12-06T07:00:00Z"
    state = asyncio.run(src.change_state(thread))
    assert state == {"status": "open", "approved": False, "approved_by": [], "revision": 1, "title": snap["title"], "author": snap["author"],
                     "created_at": "2026-12-06T07:00:00Z"} and snap["title"] and snap["author"]
    world.reviews = [{"id": 1, "state": "APPROVED", "user": {"login": "dana"}},
                     {"id": 2, "state": "COMMENTED", "user": {"login": "dana"}}]
    assert asyncio.run(src.change_state(thread))["approved"] is True, "a later comment keeps the approval"
    world.reviews.append({"id": 3, "state": "DISMISSED", "user": {"login": "dana"}})
    assert asyncio.run(src.change_state(thread))["approved"] is False
    # an older record's ref (no repo, number or sha): the change id is enough
    old = BotThread(id="github:x", input="code_review", ref={"source": "github", "change": f"{REPO}#8"})
    assert asyncio.run(src.change_state(old))["status"] == "open"
    world.prs[8] = {**_pr(8, SHA1), "state": "closed"}
    assert {k: v for k, v in asyncio.run(src.change_state(thread)).items() if k in ("status", "approved")} == \
        {"status": "abandoned", "approved": False}
    world.prs[8] = _pr(8, SHA1, merged=True)
    assert asyncio.run(src.change_state(thread))["status"] == "merged"
    assert {c["path"].split("?")[0] for c in gh.calls} <= {f"repos/{REPO}/pulls/8", f"repos/{REPO}/pulls/8/reviews"}
    with pytest.raises(ValueError):
        asyncio.run(src.change_state(BotThread(id="g", input="code_review",
                                               ref={"source": "github", "change": "not a change"})))


def test_the_measures_read_comment_details_with_the_kept_ref():
    rec = {"source": "github", "change": "a/b#1", "revision": 1, "url": "u",
           "thread_ref": {"source": "github", "change": "a/b#1", "revision": 1, "sha": "f" * 40, "host": ""}}
    assert review.record_ref(rec)["sha"] == "f" * 40
    assert review.record_ref({"source": "crux", "change": "CR-1", "revision": 2, "url": "u"}) == \
        {"source": "crux", "change": "CR-1", "revision": 2, "url": "u"}


def test_comment_details_read_while_the_change_state_fails_are_shown(client):
    class Half(LiveSource):
        async def change_state(self, thread):
            raise RuntimeError("no state")
    live = Half(fixed={"r2p2": True})
    inputs.register_review_source("crux", live)
    _reviewed("CR-1", at=_now(), status="open")
    (row,) = _read(client).json()["rows"]
    assert row["live"] is False and _by_kind(row, "blocking")[0]["state"] == "fixed"
    assert row["status"] == "open" and row["advice"] == "approve" and row["can_approve"] is False


def test_an_earlier_revisions_comment_is_read_on_its_revision(client):
    live = LiveSource()
    inputs.register_review_source("crux", live)
    now = _now()
    _reviewed("CR-1", at=now - timedelta(hours=2))
    _put("review", now, stage="done", outcome="done", thread="crux:CR-1@3", key="crux:CR-1", source="crux",
         change="CR-1", revision=3, status="open", view="looks-good", refs=[], published=False, comments=[],
         thread_ref={"source": "crux", "change": "CR-1", "revision": 3}, title="Title of CR-1")
    (row,) = _read(client).json()["rows"]
    assert row["revision"] == 3 and [(f["ref"], f["kind"]) for f in row["findings"]] == \
        [("r2p1", "summary"), ("r2p2", "blocking")]
    assert row["advice"] == "wait"
    assert ("comments", "CR-1", ("r2p1", "r2p2")) in live.calls


def test_a_cancelled_round_cancels_its_reads_and_writes_nothing(tmp_path, monkeypatch):
    make_workspace(tmp_path, monkeypatch)
    inputs.register_review_source("crux", LiveSource(hang=True))
    _reviewed("CR-1", at=_now(), blocking=False)
    started: list = []

    async def go():
        task = asyncio.ensure_future(review_live.refresh(BOT))
        await asyncio.sleep(0.2)
        started.extend(t for t in asyncio.all_tasks() if t is not task and t is not asyncio.current_task())
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        for _ in range(3):
            await asyncio.sleep(0)
        # checked inside the loop: asyncio.run cancels whatever is left when it ends
        return [t.done() for t in started]
    done = asyncio.run(go())
    assert done and all(done), "a read left running after its round was cancelled"
    assert review_live.load(BOT) == {}


def test_github_refuses_a_change_of_another_host(tmp_path):
    from tests.test_bots_review_github import REPO, World, _source
    world = World()
    gh = world.fake()
    src = _source(gh, tmp_path)
    other = BotThread(id="g", input="code_review",
                      ref={"source": "github", "change": f"{REPO}#8", "repo": REPO, "number": 8, "host": "git.example.com"})
    with pytest.raises(ValueError, match="another GitHub host"):
        asyncio.run(src.change_state(other))
    assert gh.calls == []


def test_a_crux_created_time_no_date_has_gives_none(tmp_path):
    from tests.test_bots_review_crux import Clock
    from tests.test_bots_review_crux_follow import FollowServer, make
    from core.bots.review_sources import crux
    assert crux._iso(1e18) is None
    server = FollowServer()
    src = make(server, Clock(), tmp_path)
    server.add_change("CR-100000001", 2)
    server.changes["CR-100000001"]["createdAt"] = 1e300
    thread = asyncio.run(src._thread(asyncio.run(src._cr_info("CR-100000001")), 2))
    assert "created_at" not in thread.facts


# ── the Work page's contract (kinds, replies, facts, counts, which rows are read) ──

def test_a_merged_row_without_bot_comments_is_final_and_never_read(client):
    live = LiveSource()
    inputs.register_review_source("crux", live)
    now = _now()
    _reviewed("CR-1", at=now - timedelta(hours=3), blocking=False, status="merged")     # final, no refs
    _reviewed("CR-2", at=now - timedelta(hours=2), blocking=False, status="abandoned")  # may be opened again
    _reviewed("CR-3", at=now - timedelta(hours=1), blocking=False)                      # open
    _reviewed("CR-4", at=now, status="merged")                                          # merged, with refs
    rows = {x["change"]: x for x in _read(client).json()["rows"]}
    assert {c[1] for c in live.calls} == {"CR-2", "CR-3", "CR-4"}
    # one given up on and opened again is open now
    for cid, status in (("CR-1", "merged"), ("CR-2", "open")):
        assert rows[cid]["live"] is True and rows[cid]["live_error"] == "" and rows[cid]["status"] == status
        assert rows[cid]["title"] == f"Title of {cid}" and rows[cid]["author"] == "bob"
    # a later follow stop makes an open record final too
    live.calls.clear()
    executor.record(BOT, "follow", stage="stopped", key="crux:CR-3", revision=2, why="merged")
    rows = {x["change"]: x for x in _read(client).json()["rows"]}
    assert {c[1] for c in live.calls} == {"CR-2", "CR-4"} and rows["CR-3"]["status"] == "merged"


def test_only_the_rows_to_read_count_toward_the_live_bound(client, monkeypatch):
    monkeypatch.setattr(review_live, "MAX_PER_ROUND", 1)
    live = LiveSource()
    inputs.register_review_source("crux", live)
    now = _now()
    _reviewed("CR-1", at=now - timedelta(hours=1), blocking=False)
    _reviewed("CR-2", at=now, blocking=False, status="merged")
    rows = {x["change"]: x for x in _read(client).json()["rows"]}
    assert rows["CR-1"]["live"] is True and {c[1] for c in live.calls} == {"CR-1"}
    assert review_live.AT_ONCE == 6


def test_a_legacy_record_gets_its_comments_text_place_and_replies_from_the_source(client):
    """A record from before ``comments`` was kept (only refs / blocking_refs, no top_ref):
    the comment at the top is the summary, the others are filled from the source."""
    live = LiveSource(
        content={"r2p1": "**The Bot's view:** has blocking\n\nOne bug.",
                 "r2p2": "**[blocking] Unbounded cache**\nThe cache never evicts.\n\nBound it.",
                 "r2p3": "Name it clearer"},
        location={"r2p1": "TOP", "r2p2": "v4:PkgA:src/x.py::3::5:", "r2p3": "v4:PkgA:src/y.py::9::9:"},
        replies={"r2p2": [{"author": "carol", "text": "Fixed in rev 3."}]})
    inputs.register_review_source("crux", live)
    executor.record(BOT, "review", stage="done", outcome="done", thread="crux:CR-4@2", key="crux:CR-4",
                    source="crux", change="CR-4", revision=2, status="open", view="has-blocking",
                    refs=["r2p1", "r2p2", "r2p3"], blocking_refs=["r2p2"], published=True)
    (row,) = _read(client).json()["rows"]
    summary, blocking, comment = row["findings"]
    assert (summary["kind"], summary["ref"], summary["blocking"]) == ("summary", "r2p1", False)
    assert summary["title"] == "The Bot's view: has blocking" and summary["body"] == "One bug."
    assert summary["file"] == "" and summary["line"] is None
    assert (blocking["kind"], blocking["title"], blocking["body"]) == \
        ("blocking", "Unbounded cache", "The cache never evicts.\n\nBound it.")
    assert (blocking["file"], blocking["line"], blocking["end_line"]) == ("PkgA:src/x.py", 3, 5)
    assert blocking["replies"] == [{"author": "carol", "text": "Fixed in rev 3."}]
    assert (comment["kind"], comment["title"], comment["body"], comment["line"]) == \
        ("comment", "Name it clearer", "", 9)
    assert summary["replies"] == [] and comment["replies"] == []
    assert row["blocking_open"] == 1 and row["advice"] == "wait"


def test_a_legacy_ref_placed_on_a_line_is_not_the_summary():
    rec = {"kind": "review", "stage": "done", "outcome": "done", "key": "crux:CR-1", "source": "crux",
           "change": "CR-1", "revision": 2, "status": "open", "refs": ["r2p1", "r2p2"], "blocking_refs": []}
    detail = {"fixed": False, "content": "x", "replies": []}
    at_line = {"state": None, "facts": {}, "error": "",
               "details": {"r2p1": {**detail, "location": "PkgA:src/x.py::1::1:"},
                           "r2p2": {**detail, "location": "TOP"}}}
    assert [f["kind"] for f in _row(rec, [rec], at_line, "")["findings"]] == ["comment", "summary"]
    # not read: the drafts start with the review-level comment
    assert [f["kind"] for f in _row(rec, [rec], None, "late")["findings"]] == ["summary", "comment"]
    # read, but the source could not say where the first sits: not known to be the top
    unplaced = {**at_line, "details": {"r2p1": {**detail, "location": None}}}
    assert [f["kind"] for f in _row(rec, [rec], unplaced, "")["findings"]] == ["comment", "comment"]
    # a record that does not say which are blocking: every non-summary ref counts as blocking
    old = {**rec}
    del old["blocking_refs"]
    row = _row(old, [old], None, "late")
    assert [(f["kind"], f["blocking"]) for f in row["findings"]] == [("summary", False), ("blocking", True)]


def test_the_records_own_text_wins_over_the_source():
    rec = {"kind": "review", "stage": "done", "outcome": "done", "key": "crux:CR-1", "source": "crux",
           "change": "CR-1", "revision": 2, "status": "open", "top_ref": "r2p1", "refs": ["r2p1", "r2p2"],
           "comments": [{"severity": "blocking", "title": "Kept title", "body": "Kept body", "file": "PkgA:a.py",
                         "line": 2, "end_line": 2, "blocking": True, "ref": "r2p2"}]}
    live = {"state": None, "facts": {}, "error": "",
            "details": {"r2p2": {"fixed": True, "content": "Other\nText", "location": "PkgA:b.py::9::9:",
                                 "replies": []}}}
    summary, bug = _row(rec, [rec], live, "")["findings"]
    assert summary["kind"] == "summary" and summary["replies"] is None, "the summary was not read"
    assert (bug["title"], bug["body"], bug["file"], bug["line"], bug["state"]) == \
        ("Kept title", "Kept body", "PkgA:a.py", 2, "fixed")


def test_title_author_and_created_at_come_from_the_live_read_when_the_record_lacks_them(client):
    live = LiveSource(facts={"title": "Live title", "author": "dave", "created_at": "2026-12-01T00:00:00+00:00"})
    inputs.register_review_source("crux", live)
    executor.record(BOT, "review", stage="done", outcome="done", thread="crux:CR-4@2", key="crux:CR-4",
                    source="crux", change="CR-4", revision=2, status="open", refs=[])
    _reviewed("CR-5", at=_now() + timedelta(seconds=1), blocking=False)
    rows = {x["change"]: x for x in _read(client).json()["rows"]}
    assert (rows["CR-4"]["title"], rows["CR-4"]["author"], rows["CR-4"]["created_at"]) == \
        ("Live title", "dave", "2026-12-01T00:00:00+00:00")
    # the record's own values win
    assert (rows["CR-5"]["title"], rows["CR-5"]["author"], rows["CR-5"]["created_at"]) == \
        ("Title of CR-5", "bob", CREATED)


def test_the_counts_over_all_rows(monkeypatch):
    now = datetime(2026, 12, 10, 12, 0, tzinfo=timezone.utc)
    base = {"kind": "review", "stage": "done", "outcome": "done", "source": "crux", "revision": 2,
            "status": "merged"}
    records = [
        {**base, "key": "crux:CR-1", "change": "CR-1", "at": now.isoformat(), "top_ref": "r2p1",
         "refs": ["r2p1", "r2p2", "r2p3"],
         "comments": [{"blocking": True, "ref": "r2p2"}, {"blocking": True, "ref": "r2p3"}],
         "for_you": [{"title": "maybe"}, {"title": "also"}]},
        {**base, "key": "crux:CR-2", "change": "CR-2", "at": now.isoformat(), "comments": []},
        {**base, "key": "crux:CR-3", "change": "CR-3", "at": now.isoformat(), "comments": [],
         "for_you": [{"title": "one"}]},
    ]
    states = {"r2p1": False, "r2p2": True, "r2p3": False}
    kept = {"crux:CR-1": {"state": {"status": "merged", "approved": False}, "state_at": now.isoformat(),
                          "details": {r: {"fixed": v, "content": "", "location": None, "replies": []}
                                      for r, v in states.items()}}}
    records.append({"kind": "wake", "at": (now - timedelta(days=1)).isoformat(), "outcome": "done"})
    records.append({"kind": "wake", "at": (now - timedelta(days=9)).isoformat(), "outcome": "done"})
    got = review_table.rows(records, kept, now=now)
    assert got["counts"] == {"reviewed": 3, "need_you": 1, "approve": 0, "done": 2, "blocking": 2,
                             "reviewing": 0, "cancelled": 0, "unfixed": 1,
                             "blocking_open": 1, "for_you": 3, "summaries": 1, "silent": 1,
                             "fixed": 1, "wakes": 1}


def test_fixed_states_keep_only_a_known_state_of_the_refs_asked():
    """The measures and the table read ``fixed`` from comment_details: a comment the source
    keeps no state for (GitHub's review body: None) or a ref not asked is not counted."""
    got = review.fixed_states({"a": {"fixed": True}, "b": {"fixed": None}, "c": {"fixed": False},
                               "d": "not a mapping", "e": {"fixed": True}}, ["a", "b", "c", "d"])
    assert got == {"a": True, "c": False}


def test_the_measures_read_fixed_from_comment_details(client, monkeypatch):
    """``input_measures`` takes each published comment's state from the source's
    comment_details: a state the source does not keep (None) is not counted."""
    asked: list = []

    class Details:
        async def comment_details(self, thread, refs, *, text=True):
            asked.append(text)
            states = {"r2p1": None, "r2p2": True, "r2p3": False}
            return {r: {"fixed": states[r], "content": "", "location": None, "replies": []} for r in refs}
    monkeypatch.setitem(inputs._REVIEW_SOURCES, "crux", Details())
    now = _now()
    _put("review", now - timedelta(hours=1), stage="done", outcome="done", thread="crux:CR-1@2",
         key="crux:CR-1", source="crux", change="CR-1", revision=2, status="open", published=True,
         refs=["r2p1", "r2p2", "r2p3"])
    got = asyncio.run(review.input_measures(BOT, now=now))
    assert got["fixed_share_open"] == 0.5
    assert asked == [False], "the measures ask for the states only"


def test_the_fixed_share_counts_the_comments_the_person_published(client, monkeypatch):
    """A Bot leaves drafts and the person publishes them, so the Bot's record never says
    published: the source does. A draft still waiting for the person is not counted."""
    class Details:
        async def comment_details(self, thread, refs, *, text=True):
            states = {"r2p1": (True, True), "r2p2": (False, True), "r2p3": (False, False)}
            return {r: {"fixed": states[r][0], "published": states[r][1], "content": "",
                        "location": None, "replies": []} for r in refs}
    monkeypatch.setitem(inputs._REVIEW_SOURCES, "crux", Details())
    now = _now()
    _put("review", now - timedelta(hours=1), stage="done", outcome="done", thread="crux:CR-1@2",
         key="crux:CR-1", source="crux", change="CR-1", revision=2, status="open", published=False,
         refs=["r2p1", "r2p2", "r2p3"])
    got = asyncio.run(review.input_measures(BOT, now=now))
    assert got["fixed_share_open"] == 0.5 and got["fixed_share_merged"] is None


@pytest.mark.parametrize("seen_by", ["the ledger", "the stored reads"])
def test_a_change_merged_after_its_review_counts_as_merged(client, monkeypatch, seen_by):
    class Details:
        async def comment_details(self, thread, refs, *, text=True):
            return {r: {"fixed": True, "published": True} for r in refs}
    monkeypatch.setitem(inputs._REVIEW_SOURCES, "crux", Details())
    now = _now()
    _put("review", now - timedelta(hours=2), stage="done", outcome="done", thread="crux:CR-1@2",
         key="crux:CR-1", source="crux", change="CR-1", revision=2, status="open", refs=["r2p1"])
    if seen_by == "the ledger":
        _put("follow", now - timedelta(hours=1), stage="stopped", key="crux:CR-1", revision=2, why="merged")
    else:
        monkeypatch.setattr(review_live, "load", lambda bot: {"crux:CR-1": {"state": {"status": "merged"}}})
    got = asyncio.run(review.input_measures(BOT, now=now))
    assert (got["fixed_share_open"], got["fixed_share_merged"]) == (None, 1.0)


def test_the_measures_ask_a_source_whose_login_expired_once(client, monkeypatch):
    from core.inbox.sources.base import SourceAuthError
    asked = []

    class SignedOut:
        async def comment_details(self, thread, refs, *, text=True):
            asked.append(thread.id)
            raise SourceAuthError("login expired")
    monkeypatch.setitem(inputs._REVIEW_SOURCES, "crux", SignedOut())
    now = _now()
    for n in (1, 2, 3):
        _put("review", now - timedelta(hours=n), stage="done", outcome="done", thread=f"crux:CR-{n}@1",
             key=f"crux:CR-{n}", source="crux", change=f"CR-{n}", revision=1, status="open", refs=[f"r{n}"])
    assert asyncio.run(review.input_measures(BOT, now=now))["fixed_share_open"] is None
    assert asked == ["crux:CR-1@1"]


def test_a_finding_kept_for_the_person_carries_its_confidence():
    """The Work page says why a finding was not written on the change: its confidence."""
    kept = {"severity": "non-blocking", "confidence": 6, "title": "t", "file": "P:a.py", "line": 1,
            "end_line": 2, "body": "b"}
    record = {"kind": "review", "stage": "done", "outcome": "done", "key": "crux:CR-1", "change": "CR-1",
              "source": "crux", "revision": 1, "status": "merged", "at": "2026-12-14T00:00:00+00:00",
              "for_you": [kept]}
    row = _row(record, [record], None, "")
    assert row["for_you"] == [{**kept, "item": "crux:CR-1@1#y0", "choice": None, "group": "for_you"}]


# ── the Work page reads the store, the runtime keeps it fresh (design 2026-12-15) ──

class NoCalls:
    """A review source the page must never call: every call is counted (and raises, so a
    caller that swallows errors still cannot pass for a page that read nothing)."""
    def __init__(self):
        self.calls: list = []

    async def change_state(self, thread):
        self.calls.append(("state", thread.ref.get("change")))
        raise AssertionError("the page read the review source")

    async def comment_details(self, thread, refs, *, text=True):
        self.calls.append(("comments", thread.ref.get("change")))
        raise AssertionError("the page read the review source")


def _store(entries: dict) -> None:
    from core.bots.store import _write_json
    _write_json(review_live._path(BOT), {"v": review_live.VERSION, "changes": entries})


def test_the_page_never_calls_the_source_and_answers_from_the_store(client):
    source = NoCalls()
    inputs.register_review_source("crux", source)
    now = _now()
    _reviewed("CR-1", at=now - timedelta(hours=3), blocking=False)                 # fresh, open
    _reviewed("CR-2", at=now - timedelta(hours=2), blocking=False)                 # read long ago
    _reviewed("CR-3", at=now - timedelta(hours=1), blocking=False)                 # never read
    _reviewed("CR-4", at=now, blocking=False, status="open")                       # read long ago: merged
    old = (now - timedelta(seconds=review_live.stale_after_s() + 60)).isoformat()
    _store({"crux:CR-1": {"state": {"status": "open", "approved": False}, "state_at": now.isoformat(),
                          "facts": {}, "details": {}, "error": ""},
            "crux:CR-2": {"state": {"status": "open", "approved": False}, "state_at": old,
                          "facts": {}, "details": {}, "error": ""},
            "crux:CR-4": {"state": {"status": "merged", "approved": False}, "state_at": old,
                          "facts": {}, "details": {}, "error": ""}})
    r = client.get(f"/api/bots/{BOT}/reviews")
    assert r.status_code == 200 and source.calls == []
    rows = {x["change"]: x for x in r.json()["rows"]}
    assert rows["CR-1"]["stale"] is False and rows["CR-1"]["can_approve"] is True
    for cid in ("CR-2", "CR-3"):
        assert rows[cid]["stale"] is True and rows[cid]["live"] is False
        assert rows[cid]["advice"] == "approve" and rows[cid]["can_approve"] is False, cid
    assert rows["CR-2"]["live_at"] == old and rows["CR-3"]["live_at"] is None
    assert rows["CR-3"]["live_error"] == "the state of this change was not read yet"
    # an old read of a final state still holds: a change does not leave merged, and one
    # with no comment of the Bot open has nothing left to change (never stale)
    assert rows["CR-4"]["status"] == "merged" and rows["CR-4"]["stale"] is False
    assert rows["CR-4"]["advice"] == "none" and rows["CR-4"]["can_approve"] is False


def test_a_failed_round_keeps_the_old_state_with_its_old_time(client):
    live = LiveSource()
    inputs.register_review_source("crux", live)
    _reviewed("CR-1", at=_now())
    _refresh()
    first = review_live.load(BOT)["crux:CR-1"]
    assert first["state"] == {"status": "open", "approved": False} and first["error"] == ""
    assert set(first["details"]) == {"r2p1", "r2p2"} and first["refs"] == ["r2p1", "r2p2"]
    live.fail = True
    _refresh()
    again = review_live.load(BOT)["crux:CR-1"]
    assert again["state"] == first["state"] and again["state_at"] == first["state_at"]
    assert again["details"] == first["details"] and again["details_at"] == first["details_at"]
    assert "could not be read" in again["error"] and again["tried_at"] >= first["tried_at"]
    (row,) = client.get(f"/api/bots/{BOT}/reviews").json()["rows"]
    assert row["live_at"] == first["state_at"] and "could not be read" in row["live_error"]


def test_a_partial_comment_read_keeps_the_comments_it_missed():
    rec = {"key": "crux:CR-1"}
    got = {"crux:CR-1": (["a", "b"], {"state": None, "details": {"a": {"fixed": True}}, "whole": False,
                                      "error": "the comments could not be read (RuntimeError)"})}
    _store({"crux:CR-1": {"details": {"a": {"fixed": False}, "b": {"fixed": False}}, "state_at": "t0",
                          "state": {"status": "open", "approved": False}}})
    review_live._merge(BOT, got, {rec["key"]}, "t1")
    entry = review_live.load(BOT)["crux:CR-1"]
    assert entry["details"]["a"]["fixed"] is True and entry["details"]["b"]["fixed"] is False
    assert entry["state_at"] == "t0", "the change's state was not read: its old time stays"
    # a change no longer in the widest window is dropped
    review_live._merge(BOT, {}, set(), "t2")
    assert review_live.load(BOT) == {}


def test_the_runtime_refreshes_each_review_bot_once_per_interval(client, monkeypatch):
    from core.bots import triggers
    live = LiveSource()
    inputs.register_review_source("crux", live)
    _reviewed("CR-1", at=_now())
    started: list = []
    monkeypatch.setattr(review_live, "start", lambda bot_id: started.append(bot_id))
    every = review_live.interval()
    assert asyncio.run(triggers.refresh_reviews(1000.0)) == [BOT]
    assert asyncio.run(triggers.refresh_reviews(1000.0 + every - 1)) == []
    assert asyncio.run(triggers.refresh_reviews(1000.0 + every)) == [BOT]
    assert started == [BOT, BOT]
    # no review source registered: nothing to read
    inputs.register_review_source("crux", None)
    assert asyncio.run(triggers.refresh_reviews(1000.0 + 3 * every)) == []


def test_the_tick_starts_the_review_refresh(monkeypatch):
    from core.bots import triggers
    seen: list = []

    async def nothing(*a, **k):
        return {}

    async def refresh(now):
        seen.append(now)
        return []
    monkeypatch.setattr(triggers, "_reconnect", nothing)
    monkeypatch.setattr(triggers, "check", nothing)
    monkeypatch.setattr(triggers, "refresh_reviews", refresh)
    asyncio.run(triggers._tick(5.0, datetime.now))
    assert seen == [5.0]


def test_the_refresh_route_returns_at_once_and_the_table_says_it_runs(client, monkeypatch):
    gate: dict = {}

    async def slow(bot_id, *, now=None):
        gate["ran"] = bot_id
        await asyncio.sleep(30)
    monkeypatch.setattr(review_live, "refresh", slow)

    async def go():
        task = review_live.start(BOT)
        assert review_live.start(BOT) is task, "a second ask joins the round running"
        await asyncio.sleep(0)
        assert review_live.refreshing(BOT)
        task.cancel()
        await asyncio.sleep(0)
        assert not review_live.refreshing(BOT)
    asyncio.run(go())
    assert gate["ran"] == BOT
    r = client.post(f"/api/bots/{BOT}/reviews/refresh")
    assert r.status_code == 200 and r.json() == {"refreshing": True}
    assert client.post("/api/bots/no-such-bot/reviews/refresh").status_code == 404


def test_the_persons_choices_are_recorded_and_fit_their_item(client):
    inputs.register_review_source("crux", LiveSource(status="merged"))
    _reviewed("CR-1", at=_now(), for_you=[{"title": "Maybe", "confidence": 6, "file": "PkgA:a.py",
                                                  "line": 1, "end_line": 1, "body": "b"}])
    (row,) = _read(client).json()["rows"]
    (bug,) = _by_kind(row, "blocking")
    assert row["advice"] == "fix_after_merge" and bug["item"] == "crux:CR-1#r2p2" and bug["choice"] is None
    assert row["for_you"][0]["item"] == "crux:CR-1@2#y0" and row["for_you"][0]["choice"] is None
    post = lambda item, choice, **kw: client.post(f"/api/bots/{BOT}/reviews/choice",  # noqa: E731
                                                  json={"item": item, "choice": choice, **kw})
    # a choice that does not fit its item, or an item the table does not show: refused, nothing recorded
    assert post("crux:CR-1#r2p2", "ignore").status_code == 404
    assert post("crux:CR-1@2#y0", "no_follow").status_code == 404
    assert post("crux:CR-9#r2p2", "no_follow").status_code == 404
    assert post("crux:CR-1#r2p1", "no_follow").status_code == 404, "a summary is not followed up"
    assert not ledger.read_ledger(BOT, kinds=("review_choice",))
    assert post("crux:CR-1#r2p2", "no_follow").json() == {"item": "crux:CR-1#r2p2", "choice": "no_follow"}
    assert post("crux:CR-1@2#y0", "ignore").status_code == 200
    (rec_a, rec_b) = ledger.read_ledger(BOT, kinds=("review_choice",))
    assert (rec_a["item"], rec_a["key"], rec_a["choice"], rec_a["by"]) == \
        ("crux:CR-1#r2p2", "crux:CR-1", "no_follow", "person")
    assert rec_b["key"] == "crux:CR-1" and rec_b["choice"] == "ignore"
    (row,) = client.get(f"/api/bots/{BOT}/reviews").json()["rows"]
    assert _by_kind(row, "blocking")[0]["choice"] == "no_follow" and row["for_you"][0]["choice"] == "ignore"
    # a ToDo made to follow it up: its id is kept; the newest choice holds
    assert post("crux:CR-1#r2p2", "todo", todo="todo-123").status_code == 200
    assert ledger.read_ledger(BOT, kinds=("review_choice",))[-1]["todo"] == "todo-123"
    (row,) = client.get(f"/api/bots/{BOT}/reviews").json()["rows"]
    assert _by_kind(row, "blocking")[0]["choice"] == "todo"


def test_a_comment_kept_for_the_person_has_an_item_and_takes_ignore_or_sent(client):
    executor.record(BOT, "review", stage="done", outcome="done", thread="crux:CR-5@3", key="crux:CR-5",
                    source="crux", change="CR-5", revision=3, status="open", refs=[],
                    comments=[{"title": "Kept one", "body": "b", "blocking": True, "ref": None, "file": "PkgA:a.py",
                               "line": 4, "end_line": 4}])
    (row,) = client.get(f"/api/bots/{BOT}/reviews").json()["rows"]
    (kept,) = row["findings"]
    assert kept["state"] == "kept" and kept["item"] == "crux:CR-5@3#c0"
    r = client.post(f"/api/bots/{BOT}/reviews/choice", json={"item": "crux:CR-5@3#c0", "choice": "no_follow"})
    assert r.status_code == 404
    r = client.post(f"/api/bots/{BOT}/reviews/choice", json={"item": "crux:CR-5@3#c0", "choice": "sent"})
    assert r.status_code == 200


# ── review round 1 (correctness): keys, kinds, kept comments, order, stop ──────

def test_a_choice_on_a_github_change_records_its_whole_key(client):
    """A GitHub change key holds '#' (owner/repo#12): the key is the table's, never parsed
    back from the item id."""
    executor.record(BOT, "review", stage="done", outcome="done", thread="github:o/r#12@1", key="github:o/r#12",
                    source="github", change="o/r#12", revision=1, status="merged", refs=["c1", "c2"],
                    top_ref="c1", published=True,
                    comments=[{"blocking": True, "ref": "c2", "title": "Bug", "body": "b"}],
                    for_you=[{"title": "Maybe", "confidence": 5}])
    (row,) = client.get(f"/api/bots/{BOT}/reviews").json()["rows"]
    assert row["key"] == "github:o/r#12"
    assert _by_kind(row, "blocking")[0]["item"] == "github:o/r#12#c2"
    for item, choice in (("github:o/r#12#c2", "no_follow"), ("github:o/r#12@1#y0", "ignore")):
        assert client.post(f"/api/bots/{BOT}/reviews/choice", json={"item": item, "choice": choice}).status_code == 200
    assert [r["key"] for r in ledger.read_ledger(BOT, kinds=("review_choice",))] == ["github:o/r#12"] * 2


def test_the_choice_route_classifies_a_comment_as_the_page_does(client):
    """A record from before top_ref: its first ref is the summary until the source places
    it on a line; the stored state the page uses decides the route's check too."""
    executor.record(BOT, "review", stage="done", outcome="done", thread="crux:CR-4@2", key="crux:CR-4",
                    source="crux", change="CR-4", revision=2, status="open", refs=["r2p1", "r2p2"],
                    published=True)
    post = lambda item: client.post(f"/api/bots/{BOT}/reviews/choice",  # noqa: E731
                                    json={"item": item, "choice": "no_follow"}).status_code
    (row,) = client.get(f"/api/bots/{BOT}/reviews").json()["rows"]
    # not read yet: the drafts start with the review-level comment
    assert [(f["item"], f["kind"]) for f in row["findings"]] == \
        [("crux:CR-4#r2p1", "summary"), ("crux:CR-4#r2p2", "blocking")]
    _store({"crux:CR-4": {"state": {"status": "merged", "approved": False}, "state_at": _now().isoformat(),
                          "details": {"r2p1": {"fixed": False, "content": "x", "location": "PkgA:a.py::1::1:",
                                               "replies": []},
                                      "r2p2": {"fixed": False, "content": "y", "location": "TOP", "replies": []}}}})
    (row,) = client.get(f"/api/bots/{BOT}/reviews").json()["rows"]
    kinds = {f["item"]: f["kind"] for f in row["findings"]}
    assert kinds == {"crux:CR-4#r2p1": "blocking", "crux:CR-4#r2p2": "summary"}
    assert post("crux:CR-4#r2p2") == 404 and post("crux:CR-4#r2p1") == 200


def test_comments_kept_on_an_earlier_revision_stay_on_the_page():
    first = {"kind": "review", "stage": "done", "outcome": "done", "key": "crux:CR-1", "source": "crux",
             "change": "CR-1", "revision": 1, "status": "open", "at": _now().isoformat(),
             "comments": [{"title": "Kept on rev 1", "body": "a", "blocking": False, "ref": None}]}
    second = {**first, "revision": 2, "comments": [{"title": "Kept on rev 2", "body": "b", "blocking": False,
                                                     "ref": None}]}
    row = _row(second, [first, second], None)
    assert [(f["title"], f["item"], f["state"]) for f in row["findings"]] == \
        [("Kept on rev 2", "crux:CR-1@2#c0", "kept"), ("Kept on rev 1", "crux:CR-1@1#c0", "kept")]
    assert set(review_table.items([first, second])) == {"crux:CR-1@2#c0", "crux:CR-1@1#c0"}


def test_a_round_reads_the_weeks_open_changes_first_and_skips_settled_ones(monkeypatch):
    now = _now()
    base = {"kind": "review", "stage": "done", "outcome": "done", "source": "crux", "revision": 2,
            "comments": [{"blocking": True, "ref": "r2p2"}]}
    rec = lambda cid, days, status: {**base, "key": f"crux:{cid}", "change": cid, "status": status,  # noqa: E731
                                     "at": (now - timedelta(days=days)).isoformat()}
    records = [rec("OLD-OPEN", 12, "open"), rec("WEEK-MERGED", 1, "merged"), rec("WEEK-OPEN", 2, "open"),
               rec("WEEK-READ", 3, "open"), rec("DONE", 1, "merged")]
    read_at = (now - timedelta(minutes=5)).isoformat()
    kept = {"crux:WEEK-READ": {"state": {"status": "open", "approved": False}, "state_at": read_at, "details": {}},
            "crux:DONE": {"state": {"status": "merged", "approved": False}, "state_at": read_at,
                          "details": {"r2p2": {"fixed": True}}, "published": {"r2p2": True}}}
    order = [r["change"] for r, _g in review_live._due(records, kept, now)]
    assert order == ["WEEK-OPEN", "WEEK-READ", "WEEK-MERGED", "OLD-OPEN"]
    # nothing of the settled one can change: never read again, never stale
    row = review_table._row(records[-1], records, kept["crux:DONE"], live=True, now=now + timedelta(days=1),
                            stale_s=900.0)
    assert row["stale"] is False and row["status"] == "merged" and row["advice"] == "none"
    monkeypatch.setattr(review_live, "MAX_PER_ROUND", 2)
    assert [r["change"] for r, _g in review_live._due(records, kept, now)] == ["WEEK-OPEN", "WEEK-READ"]


def test_stopping_the_runtime_cancels_the_rounds(monkeypatch):
    from core.bots import triggers

    async def slow(bot_id, *, now=None):
        await asyncio.sleep(30)
    monkeypatch.setattr(review_live, "refresh", slow)

    async def never(*a, **k):
        await asyncio.sleep(30)
    monkeypatch.setattr(triggers, "reconcile_at_start", never)

    async def go():
        task = review_live.start(BOT)
        loop = asyncio.ensure_future(triggers.run_timer_loop())
        await asyncio.sleep(0.05)
        loop.cancel()
        with pytest.raises(asyncio.CancelledError):
            await loop
        await asyncio.sleep(0)
        return task.cancelled()
    assert asyncio.run(go()) is True
    assert not review_live.refreshing(BOT)
