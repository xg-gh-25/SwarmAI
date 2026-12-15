"""A review Bot follows a change it commented on (core/bots/review.py, design
docs/design/2026-12-08-bots-review.md §3.10).

What is tested, each through the real runner, executor checks, actions and ledger:
- a later revision's review gets the Bot's own open comments (matched by ledger ref, never by
  text: another reviewer's comment, the person's own and the review-level summary are not
  shown) with the replies under each; ``resolved`` keeps only those refs, ``resolve_review``
  holds them: nothing is resolved, the comment stays open and the person is told;
- a ref an older record shows a resolve attempt for is never offered again;
- a follow-up thread runs in the same sealed read-only session, adds no finding, writes no
  comment, keeps what it would resolve for the person; it is reviewed once;
- a source's stop (merged / abandoned / approved) is recorded and the change is followed no
  more; a revision after a merge is not reviewed;
- ``following`` / ``reviewable`` / ``open_refs`` from the ledger alone.
Methodology: the fake review source, session and workspace of tests/test_bots_review.py
(a fake source with comments.json and followups added).
"""
from __future__ import annotations

import json
from pathlib import Path

from core.bots import ledger, review
from core.bots.inputs import BotThread
from tests.test_bots_review import (  # noqa: F401 — fixtures used by name
    BOT, FakeReview, _clean, block, change, finding, install, make_workspace, ready,
    recall, reviews, session, wake,
)

#: what a review records for a comment it would resolve
KEPT = "kept for you: resolving is yours: the comments are kept for you"

OWN = {"ref": "r2p2", "revision": 2, "author": "tester", "content": "BOT-COMMENT-TEXT",
       "location": "PkgA:src/x.py::1::1:", "importance": 0, "published": True, "fixed": False}
TOP = {"ref": "r2p1", "revision": 2, "author": "tester", "content": "BOT-SUMMARY-TEXT",
       "location": "TOP", "importance": 0, "published": True, "fixed": False}
REPLY = {"ref": "r2p9", "parentRef": "r2p2", "revision": 2, "author": "alice",
         "content": "AUTHOR-REPLY-TEXT: evicted in rev 3", "location": "PkgA:src/x.py::1::1:",
         "importance": 0, "published": True, "fixed": False}
FOREIGN = {"ref": "r1p5", "revision": 1, "author": "bob", "content": "FOREIGN-COMMENT-TEXT",
           "location": "PkgA:src/x.py::2::2:", "importance": 0, "published": True, "fixed": False}
BY_HAND = {"ref": "r2p7", "revision": 2, "author": "tester", "content": "PERSON-OWN-COMMENT",
           "location": "PkgA:src/x.py::3::3:", "importance": 0, "published": True, "fixed": False}
ALL = [TOP, OWN, REPLY, FOREIGN, BY_HAND]


class Following(FakeReview):
    """The fake source with what following needs: comments.json in fetch and followups."""

    def __init__(self, **kw):
        super().__init__(**kw)
        self.comments: list = []
        self.follow_calls: list = []
        self.follow_threads: list = []
        self.stops: dict = {}
        self.resolve_calls: list = []
        #: the changed file stays the same from revision to revision (else it differs)
        self.same_file = False
        #: or exactly this text
        self.file_text = None

    async def fetch(self, thread, into: Path):
        written = await super().fetch(thread, into)
        if self.file_text is not None or not self.same_file:
            text = self.file_text if self.file_text is not None else \
                f"cache = {{}}  # revision {thread.ref['revision']}\n"
            (into / "files" / "PkgA" / "src" / "x.py").write_text(text, encoding="utf-8")
        (into / "comments.json").write_text(json.dumps(self.comments), encoding="utf-8")
        return [*written, "comments.json"]

    async def followups(self, bot_id, follow):
        self.follow_calls.append(json.loads(json.dumps(follow)))
        return list(self.follow_threads), dict(self.stops)

    async def resolve_comments(self, thread, refs):   # resolving is the person's: nothing may call it
        self.resolve_calls.append((thread.id, list(refs)))
        return {r: "resolved" for r in refs}


def follow_up(n: int = 1, rev: int = 2) -> BotThread:
    base = change(rev=rev)
    return BotThread(id=review.follow_up_id("crux", "CR-1", rev, n), input="code_review",
                     title=base.title, ref={**base.ref, "follow": n}, facts=dict(base.facts))


def answer_by_revision(answers: dict):
    import re

    def pick(message: str) -> str:
        rev = int(re.search(r'"revision": (\d+)', message).group(1))
        return answers[rev]
    return pick


def first_review(ws, monkeypatch, session, src):
    """Revision 2 reviewed: drafts r2p1 (the review-level comment) and r2p2 (a finding)."""
    ready(ws)
    install(monkeypatch, src)
    src.threads = [change(rev=2)]
    session.answer = block(finding(severity="non-blocking"), rev=2)
    assert wake(ws) == "done"
    assert src.drafts["crux:CR-1@2"] == ["r2p1", "r2p2"]
    src.comments = ALL


def records() -> list[dict]:
    return ledger.read_ledger(BOT)


def test_a_later_revision_sees_its_own_open_comments_and_keeps_resolving_for_the_person(
        tmp_path, monkeypatch, session, recall):
    ws = make_workspace(tmp_path, monkeypatch)
    src = Following()
    first_review(ws, monkeypatch, session, src)
    assert review.open_refs(records(), "crux:CR-1") == ["r2p2"]      # the summary is nothing to fix
    src.threads = [change(rev=3)]
    session.answer = block(rev=3, view="looks-good", summary="Fixed.", extra={"resolved": [
        {"ref": "r2p2", "why": "revision 3 evicts the cache"},
        {"ref": "r1p5", "why": "another reviewer's"}, {"ref": "r2p7", "why": "the person's own"},
        {"ref": "r2p1", "why": "the summary"}, "not a resolve"]})
    assert wake(ws) == "done"
    message = session.calls[-1][0]
    assert "BOT-COMMENT-TEXT" in message and "AUTHOR-REPLY-TEXT" in message
    for other in ("FOREIGN-COMMENT-TEXT", "PERSON-OWN-COMMENT", "BOT-SUMMARY-TEXT"):
        assert other not in message
    assert src.resolve_calls == []
    done = reviews()[-1]
    assert done["resolved"] == [{"ref": "r2p2", "why": "revision 3 evicts the cache",
                                 "result": KEPT, "attempted": False}]
    assert done["dropped"]["resolves a comment that is not one of the Bot's open ones"] == 4
    assert done["replies_seen"] == ["r2p9"] and done["own_open"] == 1
    assert {"action": "resolve_review", "verdict": "", "reason": "", "result": "1 kept for you"} in done["actions"]
    # not resolved: still open, still followed, and the person hears of it
    assert review.open_refs(records(), "crux:CR-1") == ["r2p2"]
    assert "crux:CR-1" in review.following(records())
    wakes = [r for r in records() if r["kind"] == "wake"]
    assert "crux:CR-1@3" in wakes[-1]["dm"]["reviews"]


def test_the_executor_takes_only_ledger_refs_whatever_the_parser_kept(tmp_path, monkeypatch, session, recall):
    """The resolve step checks the ledger again: a plan naming a ref the Bot never wrote on
    this change is left out."""
    from core.bots import executor
    ws = make_workspace(tmp_path, monkeypatch)
    src = Following()
    first_review(ws, monkeypatch, session, src)
    from core.bots.definition import load_bot
    thread = change(rev=3)
    ctx = executor.WakeContext(bot_id=BOT, definition=load_bot(ws, BOT),
                               workspace=ws, wake_id="w1", today=None, threads={thread.id: thread})
    ctx.facts[thread.id] = {"work": "review"}
    plan = [{"ref": "r1p5", "why": "x"}, {"ref": "r2p7", "why": "y"}, {"ref": "r2p2", "why": "z"}]
    rows = review._resolve(thread, plan, facts=ctx.decision_facts(), records=records())
    assert rows == [{"ref": "r2p2", "why": "z", "result": KEPT, "attempted": False}]


def test_a_ref_an_older_record_tried_to_resolve_is_never_offered_again():
    drafted = {"kind": "review", "stage": "drafted", "key": "crux:CR-9", "refs": ["r1p1", "r1p2"]}
    # an attempt recorded before the call (a crash after it counts as tried as well)
    crashed = [drafted, {"kind": "review", "stage": "resolving", "key": "crux:CR-9", "resolving": ["r1p2"]}]
    assert review.open_refs(crashed, "crux:CR-9") == []
    # an attempt whose answer was recorded
    answered = [drafted, {"kind": "review", "stage": "done", "key": "crux:CR-9", "thread": "crux:CR-9@2",
                          "resolved": [{"ref": "r1p2", "result": "resolved", "attempted": True}]}]
    assert review.open_refs(answered, "crux:CR-9") == []
    # one kept for the person was never tried: still open
    kept = [drafted, {**answered[1], "resolved": [{"ref": "r1p2", "result": KEPT, "attempted": False}]}]
    assert review.open_refs(kept, "crux:CR-9") == ["r1p2"]


def test_a_follow_up_runs_in_the_same_sealed_session(tmp_path, monkeypatch, session, recall):
    ws = make_workspace(tmp_path, monkeypatch)
    src = Following()
    first_review(ws, monkeypatch, session, src)
    src.threads = []
    src.follow_threads = [follow_up(1)]
    posted_before = len(src.posted)
    session.answer = block(finding(title="a new finding"), rev=2,
                           extra={"resolved": [{"ref": "r2p2", "why": "the reply's reason holds"}]})
    assert wake(ws) == "done"
    (follow,) = src.follow_calls
    assert follow == {"crux:CR-1": {"source": "crux", "change": "CR-1", "revision": 2, "refs": ["r2p2"],
                                    "url": "https://reviews.example.com/r/CR-1", "answered": [], "next": 1}}
    message, kw = session.calls[-1]
    assert kw["tools"] == ("Read", "Grep", "Glob") and kw["sealed"] is True
    assert review.FOLLOW_UP_NOTE in message and "AUTHOR-REPLY-TEXT" in message
    assert len(src.posted) == posted_before and src.published == []
    assert src.resolve_calls == []
    done = reviews()[-1]
    assert done["thread"] == "crux:CR-1@2~1" and done["follow"] == 1
    assert done["dropped"] == {"a follow-up adds no finding": 1}
    assert done["reason"] == "follow-up: 1 comment(s) kept for you to resolve" and done["refs"] == []
    assert done["resolved"] == [{"ref": "r2p2", "why": "the reply's reason holds", "result": KEPT,
                                 "attempted": False}]
    wakes = [r for r in records() if r["kind"] == "wake"]
    assert "crux:CR-1@2~1" in wakes[-1]["dm"]["reviews"], "the person hears of it"


def test_a_follow_up_is_reviewed_once(tmp_path, monkeypatch, session, recall):
    ws = make_workspace(tmp_path, monkeypatch)
    src = Following()
    first_review(ws, monkeypatch, session, src)
    src.threads = []
    src.follow_threads = [follow_up(1)]
    session.answer = block(rev=2)
    assert wake(ws) == "done"
    calls = len(session.calls)
    assert review.following(records())["crux:CR-1"]["next"] == 2
    assert review.following(records())["crux:CR-1"]["answered"] == ["r2p9"]
    wake(ws)                                    # the same follow-up offered again
    assert len(session.calls) == calls


def test_reviewable_admits_a_follow_up_only_for_the_last_reviewed_revision():
    recs = [{"kind": "review", "stage": "done", "outcome": "done", "thread": "crux:CR-1@2",
             "key": "crux:CR-1", "source": "crux", "change": "CR-1", "revision": 2,
             "status": "open", "refs": ["r2p1", "r2p2"]}]
    accepted = {"review_scope": ["PkgA"]}
    assert [t.id for t in review.reviewable([follow_up(1)], accepted, recs)] == ["crux:CR-1@2~1"]
    # done already
    done = [*recs, {**recs[0], "thread": "crux:CR-1@2~1", "follow": 1, "refs": []}]
    assert review.reviewable([follow_up(1)], accepted, done) == []
    # another revision than the last reviewed
    assert review.reviewable([follow_up(1, rev=1)], accepted, recs) == []
    assert review.reviewable([follow_up(1, rev=3)], accepted, recs) == []
    # not followed: nothing of the Bot's is open there
    resolved = [*recs, {**recs[0], "thread": "crux:CR-1@3", "revision": 2,
                        "resolved": [{"ref": "r2p2", "attempted": True}]}]
    assert review.reviewable([follow_up(1)], accepted, resolved) == []
    # a regular review of the same revision is still refused (the cursor)
    assert review.reviewable([change(rev=2)], accepted, recs) == []


def test_a_stopped_change_is_followed_no_more(tmp_path, monkeypatch, session, recall):
    ws = make_workspace(tmp_path, monkeypatch)
    src = Following()
    first_review(ws, monkeypatch, session, src)
    src.threads = []
    src.stops = {"crux:CR-1": "approved", "crux:CR-77": "merged"}     # one not followed: ignored
    src.follow_threads = [follow_up(1)]                                # a stale answer
    calls = len(session.calls)
    wake(ws)
    (stop,) = [r for r in records() if r["kind"] == "follow"]
    assert stop["stage"] == "stopped" and stop["key"] == "crux:CR-1" and stop["why"] == "approved"
    assert stop["revision"] == 2
    assert len(session.calls) == calls                                 # the follow-up was not reviewed
    assert review.following(records()) == {}
    wake(ws)
    assert len(src.follow_calls) == 1                                  # nothing to follow: not asked
    # a revision reviewed after an approval follows again (a new revision can reset it)
    later = [*records(), {"kind": "review", "stage": "done", "outcome": "done", "thread": "crux:CR-1@3",
                          "key": "crux:CR-1", "source": "crux", "change": "CR-1", "revision": 3,
                          "status": "open", "refs": ["r3p1", "r3p2"]}]
    assert review.following(later)["crux:CR-1"]["revision"] == 3


def test_a_revision_after_a_merge_is_not_reviewed():
    accepted = {"review_scope": ["PkgA"]}
    merged = [{"kind": "review", "stage": "done", "outcome": "done", "thread": "crux:CR-1@2",
               "key": "crux:CR-1", "revision": 2, "status": "merged", "refs": ["r2p1", "r2p2"]}]
    assert review.reviewable([change(rev=3)], accepted, merged) == []
    # a stop the source reported says the same
    stop = [{"kind": "review", "stage": "done", "outcome": "done", "thread": "crux:CR-1@2",
             "key": "crux:CR-1", "revision": 2, "status": "open", "refs": ["r2p1"]},
            {"kind": "follow", "stage": "stopped", "key": "crux:CR-1", "revision": 2, "why": "merged"}]
    assert review.reviewable([change(rev=3)], accepted, stop) == []
    # approved or abandoned: a new revision is still reviewed
    approved = [*stop[:1], {**stop[1], "why": "approved"}]
    assert [t.id for t in review.reviewable([change(rev=3)], accepted, approved)] == ["crux:CR-1@3"]
    # the merged revision itself stays reviewable (a first look at a change merged at once)
    assert [t.id for t in review.reviewable([change(rev=2, status="merged")], accepted, [])] == ["crux:CR-1@2"]
    # a change reviewed merged is never followed
    assert review.following(merged) == {}


def test_own_comments_match_by_ref_only(tmp_path):
    folder = tmp_path / "f"
    folder.mkdir()
    rows = [TOP, OWN, REPLY, FOREIGN, BY_HAND,
            {**OWN, "ref": "r2p3", "content": "DRAFT", "published": False},
            {**OWN, "ref": "r2p4", "content": "FIXED", "fixed": True},
            # the same text as the Bot's comment, under another ref: not the Bot's
            {**OWN, "ref": "r2p5", "author": "mallory"}]
    (folder / "comments.json").write_text(json.dumps(rows), encoding="utf-8")
    got = review.own_comments(folder, ["r2p1", "r2p2", "r2p3", "r2p4"])
    assert [c["ref"] for c in got] == ["r2p2"]
    assert got[0]["replies"] == [{"ref": "r2p9", "author": "alice", "text": REPLY["content"]}]
    assert got[0]["blocking"] is False
    (folder / "comments.json").write_text(json.dumps([{**OWN, "importance": 1}]), encoding="utf-8")
    assert review.own_comments(folder, ["r2p2"])[0]["blocking"] is True
    assert review.own_comments(folder, []) == []
    (folder / "comments.json").write_text("not json", encoding="utf-8")
    assert review.own_comments(folder, ["r2p2"]) == []


def test_a_follow_up_or_a_resolve_is_no_revision_in_the_measures():
    from datetime import datetime, timezone
    now = datetime(2026, 12, 9, tzinfo=timezone.utc)
    at = "2026-12-08T10:00:00+00:00"
    recs = [{"kind": "review", "stage": "done", "outcome": "done", "thread": "crux:CR-1@2", "at": at},
            {"kind": "review", "stage": "resolving", "thread": "crux:CR-1@2~1", "at": at},
            {"kind": "review", "stage": "done", "outcome": "failed", "thread": "crux:CR-1@2~1", "follow": 1, "at": at}]
    assert review.measures(recs, {}, now)["reviewed_share"] == 1.0


def test_a_resolve_kept_for_the_person_is_told_even_on_a_silent_clean_review(tmp_path, monkeypatch, session, recall):
    ws = make_workspace(tmp_path, monkeypatch)
    path = ws / "Bots" / BOT / "bot.yaml"
    path.write_text(path.read_text(encoding="utf-8") + "review:\n  when_clean: silent\n", encoding="utf-8")
    src = Following()
    first_review(ws, monkeypatch, session, src)
    src.threads = [change(rev=3)]
    session.answer = block(rev=3, view="looks-good", extra={"resolved": [{"ref": "r2p2", "why": "fixed"}]})
    assert wake(ws) == "done"
    done = reviews()[-1]
    assert done["refs"] == [] and done["for_you"] == [] and done["reason"] == review.SILENT_REASON
    wakes = [r for r in records() if r["kind"] == "wake"]
    assert "crux:CR-1@3" in wakes[-1]["dm"]["reviews"]


def test_a_change_merged_at_a_newer_revision_still_gets_it_reviewed(tmp_path, monkeypatch, session, recall):
    """Following revision 2, the change is merged at revision 3: the stop is recorded at 3,
    and revision 3 (merged, so pending at once) is reviewed in the same wake."""
    ws = make_workspace(tmp_path, monkeypatch)
    src = Following()
    first_review(ws, monkeypatch, session, src)
    src.threads = [change(rev=3, status="merged")]
    src.stops = {"crux:CR-1": {"why": "merged", "revision": 3}}
    session.answer = block(rev=3)
    assert wake(ws) == "done"
    (stop,) = [r for r in records() if r["kind"] == "follow"]
    assert stop["revision"] == 3 and stop["why"] == "merged"
    assert reviews()[-1]["thread"] == "crux:CR-1@3"
    # a later revision after that merge is not
    assert review.reviewable([change(rev=4)], {"review_scope": ["PkgA"]}, records()) == []


def test_a_comment_fixed_or_gone_is_followed_no_more(tmp_path, monkeypatch, session, recall):
    ws = make_workspace(tmp_path, monkeypatch)
    src = Following()
    first_review(ws, monkeypatch, session, src)
    src.comments = [TOP, {**OWN, "fixed": True}, REPLY]          # the person resolved it by hand
    src.threads = [change(rev=3)]
    session.answer = block(rev=3)
    assert wake(ws) == "done"
    assert reviews()[-1]["settled"] == ["r2p2"]
    assert review.open_refs(records(), "crux:CR-1") == []
    assert review.following(records()) == {}
    # gone (deleted) counts the same
    folder = tmp_path / "f"
    folder.mkdir()
    (folder / "comments.json").write_text(json.dumps([TOP]), encoding="utf-8")
    assert review.settled_refs(folder, ["r2p2"]) == ["r2p2"]
    # no readable list: nothing settled
    assert review.settled_refs(tmp_path / "missing", ["r2p2"]) == []
