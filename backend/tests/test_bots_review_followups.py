"""Two follow-ups to the Bots review work (design docs/design/2026-12-08-bots-review.md):

1. the weekly report (core/bots/report.py) files no review row under an action: a wake's
   ``{"kind": "review", ...}`` rows (§8) are counted on their own (``reviews``: changes
   reviewed) and no ``None`` bucket appears; the comments published and the drafts kept are
   counted by what the review system last said of each (core/bots/review_live), never by
   the Bot's record and never by a read when the report is opened;
2. the ticket quote check (§3.3, core/bots/review.py): a finding that repeats 8 or more
   consecutive words of a fetched ticket is dropped, 7 is kept, a summary sentence that
   quotes one is taken out, and each drop's reason is in the review record.
Methodology: the review tests reuse tests/test_bots_review.py's fake source and session
(the real runner, executor checks and ledger).
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from core.bots import inputs, ledger, report, review, review_live
from core.bots.store import _write_json
from tests.test_bots_review import (_clean, block, change, finding, install,  # noqa: F401
                                    make_workspace, ready, recall, reviews, session, wake,
                                    FakeReview)

NOW = datetime(2026, 12, 8, 12, 0, tzinfo=timezone.utc)

# ── 1. the weekly report ─────────────────────────────────────────────────────


def _review_row(**kw) -> dict:
    row = {"kind": "review", "action": "review", "thread": "crux:CR-1@2", "change": "CR-1",
           "url": "https://reviews.example.com/r/CR-1", "revision": 2, "view": "comments",
           "findings": 2, "published": False, "reason": "", "outcome": "done", "refs": 3}
    return row | kw


def test_the_weekly_report_counts_reviews_on_their_own():
    at = (NOW - timedelta(days=1)).isoformat()
    wakes = [
        {"kind": "wake", "at": at, "outcome": "done", "actions": [
            _review_row(refs=3), _review_row(thread="crux:CR-2@1", refs=2),
            {"action": "draft_reply", "verdict": "allow", "result": "draft prepared"}]},
        {"kind": "wake", "at": at, "outcome": "failed", "actions": [
            _review_row(thread="crux:CR-3@1", outcome="failed", refs=None,
                        reason="the change could not be fetched")]},
        {"kind": "wake", "at": at, "outcome": "done", "actions": [
            # drafting kept for the person: reviewed, nothing written on the change
            _review_row(thread="crux:CR-4@1", refs=0, reason="nothing written: you draft")]},
    ]
    got = report.weekly_report("r", records=wakes, now=NOW)
    assert "None" not in got["actions"] and "review" not in got["actions"]
    assert got["actions"] == {"draft_reply": {"allow": 1, "hold": 0, "refuse": 0}}
    assert got["reviews"] == {"reviewed": 3, "published": 0, "kept": 0}, "no comment was looked up"
    assert got["drafts"] == 1
    # a Bot with no review: zeros, never absent
    assert report.weekly_report("r", records=[], now=NOW)["reviews"] == \
        {"reviewed": 0, "published": 0, "kept": 0}


def _wrote(cid: str, refs: list[str], days: float = 1, **kw) -> dict:
    return {"kind": "review", "stage": "done", "outcome": "done", "at": (NOW - timedelta(days=days)).isoformat(),
            "thread": f"crux:{cid}@2", "key": f"crux:{cid}", "source": "crux", "change": cid, "revision": 2,
            "status": "open", "published": False, "refs": refs} | kw


def _counts(records: list[dict]) -> tuple[int, int]:
    got = report.weekly_report("review-bot", records=records, now=NOW)["reviews"]
    return got["published"], got["kept"]


class Said:
    """A review source that says of each comment whether it is published: ``said`` {ref:
    published}, a ref not in it is not listed; every read of it is counted."""

    def __init__(self, said: dict, status: str = "open", fixed: bool = False) -> None:
        self.said, self.status, self.fixed, self.reads, self.fail = said, status, fixed, 0, False

    async def change_state(self, thread):
        return {"status": self.status, "approved": False}

    async def comment_details(self, thread, refs, *, text=True):
        self.reads += 1
        if self.fail:
            raise RuntimeError("the review system did not answer")
        return {r: {"fixed": self.fixed, "published": self.said[r], "content": "", "location": None, "replies": []}
                for r in refs if r in self.said}


def _look(monkeypatch, records: list[dict], by: str) -> None:
    """One look at the review system: a wake's (``input_measures``) or the background round's."""
    monkeypatch.setattr(ledger, "read_ledger", lambda bot, **kw: list(records))
    if by == "a wake":
        asyncio.run(review.input_measures("review-bot", now=NOW))
    else:
        asyncio.run(review_live.refresh("review-bot", now=NOW))


@pytest.mark.parametrize("by", ["a wake", "the background round"])
def test_the_weekly_report_counts_what_the_review_system_says_is_published(monkeypatch, by):
    """The Bot leaves drafts and the person publishes them: the report follows what the last
    look saw, and opening it reads no source."""
    source = Said({"p1": False, "p2": False, "p3": None})
    monkeypatch.setitem(inputs._REVIEW_SOURCES, "crux", source)
    records = [_wrote("CR-1", ["p1", "p2", "p3", "p4"])]
    assert _counts(records) == (0, 0), "nothing looked up yet: on neither side"
    _look(monkeypatch, records, by)
    assert _counts(records) == (0, 2), "p3 is not told, p4 not listed: on neither side"
    source.said["p1"] = True                                    # the person publishes one
    _look(monkeypatch, records, by)
    reads = source.reads
    assert _counts(records) == (1, 1)
    assert source.reads == reads, "opening the report reads no source"
    del source.said["p2"]                                       # and deletes the other draft
    _look(monkeypatch, records, by)
    assert _counts(records) == (1, 0)
    source.fail = True
    _look(monkeypatch, records, by)
    assert _counts(records) == (1, 0), "a failed look changes nothing"


def test_the_weekly_report_keeps_a_published_comment_a_later_review_saw_fixed(monkeypatch):
    """The round no longer asks about a comment a later review saw fixed (``settled``): what
    was said of it before stays."""
    source = Said({"p1": True, "q1": False})
    monkeypatch.setitem(inputs._REVIEW_SOURCES, "crux", source)
    first = _wrote("CR-1", ["p1"], days=2)
    _look(monkeypatch, [first], "the background round")
    records = [first, _wrote("CR-1", ["q1"], thread="crux:CR-1@3", revision=3, settled=["p1"])]
    _look(monkeypatch, records, "the background round")
    assert _counts(records) == (1, 1)


def test_a_settled_change_stored_before_published_was_kept_is_read_once_more(monkeypatch):
    source = Said({"p1": True}, status="merged", fixed=True)
    monkeypatch.setitem(inputs._REVIEW_SOURCES, "crux", source)
    records = [_wrote("CR-1", ["p1"], status="merged")]
    _write_json(review_live._path("review-bot"), {"v": review_live.VERSION, "changes": {"crux:CR-1": {
        "state": {"status": "merged", "approved": False}, "state_at": NOW.isoformat(),
        "details": {"p1": {"fixed": True, "content": "", "location": None, "replies": []}}}}})
    _look(monkeypatch, records, "the background round")
    assert _counts(records) == (1, 0) and source.reads == 1
    _look(monkeypatch, records, "the background round")
    assert source.reads == 1, "nothing of it can change any more"


def test_a_wakes_older_read_stored_late_does_not_make_a_published_comment_a_draft():
    records = [_wrote("CR-1", ["p1"])]
    review_live.put_published("review-bot", {"crux:CR-1": {"p1": True}})      # a round, meanwhile
    review_live.put_published("review-bot", {"crux:CR-1": {"p1": False}})     # the wake read before it
    assert _counts(records) == (1, 0)


def test_the_weekly_report_counts_each_comment_of_the_week_once(monkeypatch):
    monkeypatch.setitem(inputs._REVIEW_SOURCES, "crux", Said({"p1": True, "p2": False, "old": True}))
    records = [_wrote("CR-9", ["old"], days=8), _wrote("CR-1", ["p1", "p2"]), _wrote("CR-1", ["p1", "p2"])]
    _look(monkeypatch, records, "the background round")
    assert _counts(records) == (1, 1)


def test_a_wake_keeps_its_measures_when_what_it_looked_up_cannot_be_stored(monkeypatch):
    monkeypatch.setitem(inputs._REVIEW_SOURCES, "crux", Said({"p1": True}))
    monkeypatch.setattr(ledger, "read_ledger", lambda bot, **kw: [_wrote("CR-1", ["p1"])])

    def broken(*a):
        raise OSError("disk full")
    monkeypatch.setattr(review_live, "put_published", broken)
    assert asyncio.run(review.input_measures("review-bot", now=NOW))["fixed_share_open"] == 0.0


# ── 2. the ticket quote check ────────────────────────────────────────────────

TICKET = ("Customer Northwind reported that the export job drops every second row when the "
          "batch size is above five hundred.\n\nInternal note: the root cause is in the shard map.")
EIGHT = "the export job drops every second row when"         # 8 consecutive words
SEVEN = "the export job drops every second row"              # 7


def _parse(text: str, tickets=None):
    t = change()
    return review.parse_review(text, t, prefixes=[t.ref["url"]], bot_name="Review Bot",
                               tickets={"ABC-12": TICKET} if tickets is None else tickets)


def test_a_finding_quoting_eight_words_of_a_ticket_is_dropped_and_seven_is_kept():
    out = _parse(block(finding(title="eight", body=f"As the ticket says, {EIGHT} it is large."),
                       finding(title="seven", body=f"As the ticket says, {SEVEN} sometimes.")))
    assert [c.body.split("\n")[0] for c in out.comments] == ["**[blocking] seven**"]
    assert out.dropped == {"quotes ticket ABC-12": 1}
    # case, line breaks, Markdown and punctuation do not hide a quote
    hidden = _parse(block(finding(body="**THE Export** job,\n drops _every_ second `row` WHEN.")))
    assert hidden.comments == [] and hidden.dropped == {"quotes ticket ABC-12": 1}
    # in the title or the source too; and a finding only the person hears of (5-6)
    for f in (finding(title=EIGHT, body="x"), finding(source=EIGHT), finding(confidence=6, body=EIGHT)):
        out = _parse(block(f))
        assert out.comments == [] and out.told == [] and out.dropped == {"quotes ticket ABC-12": 1}
    # no ticket fetched: nothing is dropped for quoting
    assert len(_parse(block(finding(body=EIGHT)), tickets={}).comments) == 1


def test_a_summary_sentence_quoting_a_ticket_is_taken_out():
    out = _parse(block(finding(), summary=(
        f"The cache is unbounded. Per the ticket, {EIGHT} large. Otherwise fine.")))
    assert out.summary == "The cache is unbounded. Otherwise fine."
    assert out.dropped == {"summary sentence quotes ticket ABC-12": 1}
    # a run split over two sentences takes both
    split = _parse(block(finding(), summary="Start here. The export job drops every. Second row "
                                            "when the batch grows. End."))
    assert split.summary == "Start here. End."
    assert split.dropped == {"summary sentence quotes ticket ABC-12": 2}
    # seven words: the summary is as it was
    kept = _parse(block(finding(), summary=f"Per the ticket, {SEVEN}."))
    assert kept.summary == f"Per the ticket, {SEVEN}." and kept.dropped == {}


def test_a_ticket_name_that_is_not_a_ticket_id_is_not_recorded():
    out = _parse(block(finding(body=EIGHT)), tickets={"../../etc/x": TICKET})
    assert out.dropped == {"quotes ticket a ticket": 1}
    # the GitHub source's names are ticket names too
    assert _parse(block(finding(body=EIGHT)), tickets={"issue-12": TICKET}).dropped == \
        {"quotes ticket issue-12": 1}


def test_what_a_reader_does_not_see_does_not_hide_a_quote():
    """Review: invisible characters, fullwidth letters, entities and link targets are left
    out on both sides; a dotted word is one word in a summary too."""
    for body in ("the ex\u00adport job drops every\u034f second row when",       # soft hyphen, CGJ
                 "ｔｈｅ ｅｘｐｏｒｔ job drops every second row when",               # fullwidth
                 "the export&nbsp;job drops every second row when",
                 "the export job [drops](https://reviews.example.com/r/CR-1) every second row when"):
        assert _parse(block(finding(body=body))).dropped == {"quotes ticket ABC-12": 1}, body
    linked = {"X-1": "Users report that [the login page](https://intra.example/x) hangs forever "
                     "after a password reset today."}
    assert _parse(block(finding(body="Users report that the login page hangs forever after a "
                                     "password reset")), tickets=linked).comments == []
    # what only looks like a link target or a tag is shown as text: still a quote
    for f in (finding(source="<x the export job drops every second row when the batch grows>"),
              finding(body="](the export job drops every second row when the batch grows)")):
        assert _parse(block(f)).dropped == {"quotes ticket ABC-12": 1}, f
    assert _parse(block(finding(), summary="Fine. <x the export job drops every second row when "
                                           "the batch grows> Done.")).summary == "Fine."
    dotted = {"CR-1": "The crash happens in config.py when the token is empty at startup."}
    out = _parse(block(finding(), summary="Note this. The crash happens in config.py when the "
                                          "token is empty. Fix it."), tickets=dotted)
    assert out.summary == "Note this. Fix it."


def test_a_run_of_dots_in_a_summary_is_split_at_once():
    """Review: the sentence pattern once backtracked exponentially on a dot run (24 dots took
    seconds, on the event loop)."""
    import time
    started = time.monotonic()
    # nothing after the dots ends a sentence: the case that backtracked
    out = _parse(block(finding(), summary=f"Per the ticket, {EIGHT}. See" + "." * 1900 + "x"))
    assert time.monotonic() - started < 2
    assert "export" not in out.summary


def test_a_summary_is_checked_again_after_a_sentence_goes():
    """Review: A ends with a run's first words, B quotes another run, C has the rest; taking
    B out joins A and C into a quote, which goes too."""
    out = _parse(block(finding(), summary=(
        "Look at the export job drops. Internal note: the root cause is in the shard map. "
        "Every second row when the batch is big.")))
    assert "export" not in out.summary and "shard" not in out.summary
    assert out.dropped == {"summary sentence quotes ticket ABC-12": 3}


class TicketReview(FakeReview):
    async def fetch(self, thread, into: Path):
        written = await super().fetch(thread, into)
        (into / "tickets").mkdir()
        (into / "tickets" / "ABC-12.md").write_text(TICKET, encoding="utf-8")
        return [*written, "tickets/ABC-12.md"]


def test_through_a_wake_the_quote_is_never_posted_and_the_record_says_why(
        tmp_path, monkeypatch, session, recall):
    ws = make_workspace(tmp_path, monkeypatch)
    ready(ws)
    src = install(monkeypatch, TicketReview(threads=[change()]))
    session.answer = block(finding(title="quoted", body=f"{EIGHT}."), finding(title="own words"),
                           summary=f"One problem. The ticket says {EIGHT}.")
    assert wake(ws) == "done"
    ((_tid, comments),) = src.posted
    posted = "\n".join(c.body for c in comments).casefold()
    assert "drops every second row" not in posted
    assert [c.body.split("\n")[0] for c in comments[1:]] == ["**[blocking] own words**"]
    assert "One problem." in comments[0].body
    (done,) = reviews()
    assert done["dropped"] == {"quotes ticket ABC-12": 1, "summary sentence quotes ticket ABC-12": 1}
    assert not (ws / "Bots" / "review-bot" / ".review" / "CR-1@2").exists()


def test_a_ticket_that_cannot_be_read_fails_the_review(tmp_path, monkeypatch, session, recall):
    ws = make_workspace(tmp_path, monkeypatch)
    ready(ws)
    src = install(monkeypatch, TicketReview(threads=[change()]))
    real = Path.read_bytes

    def broken(self):
        if self.name == "ABC-12.md":
            raise PermissionError("no")
        return real(self)
    monkeypatch.setattr(review, "_inventory", lambda folder: [])
    monkeypatch.setattr(Path, "read_bytes", broken)
    assert wake(ws) == "failed"
    assert src.posted == [] and "ticket could not be read" in reviews()[-1]["reason"]
