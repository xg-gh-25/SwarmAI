"""Three follow-ups to the Bots review work (design docs/design/2026-12-08-bots-review.md):

1. the weekly report (core/bots/report.py) files no review row under an action: a wake's
   ``{"kind": "review", ...}`` rows (§8) are counted on their own (``reviews``: changes
   reviewed, comments published, drafts kept) and no ``None`` bucket appears;
2. the ticket quote check (§3.3, core/bots/review.py): a finding that repeats 8 or more
   consecutive words of a fetched ticket is dropped, 7 is kept, a summary sentence that
   quotes one is taken out, and each drop's reason is in the review record;
3. Brain visibility on the enable form (core/bots/drafts.py, routers/bots.py): the draft
   view carries every Brain's mark; enable sets the ticked Brains ``internal-ok`` only for
   Brains the policy reads, only for the person, and a refused or failed enable changes
   no mark.
Methodology: the review tests reuse tests/test_bots_review.py's fake source and session
(the real runner, executor checks and ledger); the enable tests reuse
tests/test_bots_drafts.py's template workspace and the real router, store and record hashes.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from core.bots import drafts, record_hashes, report, review, store
from tests.caller_helpers import AGENT, PERSON, with_caller
from tests.test_bots_drafts import BOT as DRAFT_BOT
from tests.test_bots_drafts import _app, _body, _client
from tests.test_bots_drafts import ws as drafts_ws  # noqa: F401 — a fixture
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
            _review_row(published=True, refs=3),                     # 3 published
            _review_row(thread="crux:CR-2@1", refs=2),               # 2 drafts kept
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
    assert got["reviews"] == {"reviewed": 3, "published": 3, "kept": 2}
    assert got["drafts"] == 1
    # a Bot with no review: zeros, never absent
    assert report.weekly_report("r", records=[], now=NOW)["reviews"] == \
        {"reviewed": 0, "published": 0, "kept": 0}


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


# ── 3. Brain visibility on the enable form ───────────────────────────────────

READS_ALPHA = {"read": {"brains": ["Alpha"], "personal": []},
               "act": {"create_todo": "auto", "send_reply": "person"},
               "escalate": ["only-person-can-decide", "policy-change-request"]}


@pytest.fixture
def marks(drafts_ws):  # noqa: F811
    for b in ("Alpha", "Beta"):
        store.set_brain_visibility(drafts_ws, b, "owner-only")
    drafts.add_from_template(drafts_ws, DRAFT_BOT)
    yield drafts_ws
    for b in ("Alpha", "Beta"):
        store.set_brain_visibility(drafts_ws, b, "owner-only")


async def test_the_draft_view_carries_every_brains_mark(marks):
    store.set_brain_visibility(marks, "Beta", "internal-ok")
    async with _client(_app()) as c:
        view = (await c.get(f"/api/bots/{DRAFT_BOT}/draft")).json()
    assert view["brain_visibility"] == {"Alpha": "owner-only", "Beta": "internal-ok"}


async def test_enable_without_the_field_changes_no_mark(marks):
    app = _app()
    with_caller(app, PERSON)
    async with _client(app) as c:
        view = (await c.get(f"/api/bots/{DRAFT_BOT}/draft")).json()
        r = await c.post(f"/api/bots/{DRAFT_BOT}/enable", json=_body(view, policy=READS_ALPHA))
    assert r.status_code == 200
    assert store.brain_visibility("Alpha") == store.brain_visibility("Beta") == "owner-only"


async def test_enable_sets_the_ticked_brains_the_policy_reads(marks):
    app = _app()
    with_caller(app, PERSON)
    async with _client(app) as c:
        view = (await c.get(f"/api/bots/{DRAFT_BOT}/draft")).json()
        r = await c.post(f"/api/bots/{DRAFT_BOT}/enable", json=_body(
            view, policy=READS_ALPHA, brain_visibility={"Alpha": "internal-ok"}))
    assert r.status_code == 200 and r.json() == {"enabled": DRAFT_BOT}
    assert store.brain_visibility("Alpha") == "internal-ok"
    assert store.brain_visibility("Beta") == "owner-only"
    assert record_hashes.changed(DRAFT_BOT) == [], "the marks are written with their hashes"


async def test_enable_refuses_a_brain_outside_the_policy_and_changes_nothing(marks):
    app = _app()
    with_caller(app, PERSON)
    url = f"/api/bots/{DRAFT_BOT}/enable"
    async with _client(app) as c:
        view = (await c.get(f"/api/bots/{DRAFT_BOT}/draft")).json()
        for wanted, words in (({"Alpha": "internal-ok", "Beta": "internal-ok"}, "does not read Brain Beta"),
                              ({"Gamma": "internal-ok"}, "no Brain Gamma")):
            r = await c.post(url, json=_body(view, policy=READS_ALPHA, brain_visibility=wanted))
            assert r.status_code == 422 and words in r.json()["detail"]["message"]
        # only internal-ok may be asked for
        r = await c.post(url, json=_body(view, policy=READS_ALPHA, brain_visibility={"Alpha": "owner-only"}))
        assert r.status_code == 422
    assert drafts.is_draft(marks, DRAFT_BOT) and store.get_policy(DRAFT_BOT) is None
    assert store.brain_visibility("Alpha") == store.brain_visibility("Beta") == "owner-only"
    # a policy reading every Brain: any of them may be ticked
    view = drafts.draft_view(marks, DRAFT_BOT)
    every = {**READS_ALPHA, "read": {"brains": "all", "personal": []}}
    drafts.enable(marks, DRAFT_BOT, every, "I walk into every meeting knowing what it is for and what I owe.",
                  view["sop"]["sha"], {s["measure"]: s["sha"] for s in view["scripts"]},
                  definition_sha=view["definition_sha"], brain_visibility={"Beta": "internal-ok"})
    assert store.brain_visibility("Beta") == "internal-ok"


async def test_enable_by_anyone_but_the_person_is_refused_and_sets_no_mark(marks):
    app = _app()
    with_caller(app, AGENT)
    async with _client(app) as c:
        view = (await c.get(f"/api/bots/{DRAFT_BOT}/draft")).json()
        r = await c.post(f"/api/bots/{DRAFT_BOT}/enable", json=_body(
            view, policy=READS_ALPHA, brain_visibility={"Alpha": "internal-ok"}))
    assert r.status_code == 403
    assert store.brain_visibility("Alpha") == "owner-only" and drafts.is_draft(marks, DRAFT_BOT)


async def test_a_mark_that_cannot_be_put_back_is_said(marks, monkeypatch):
    real = store.set_brain_visibility
    calls = []
    failing = {"on": True}

    def once(ws, brain, value):
        calls.append(value)
        if failing["on"] and value == "owner-only" and len(calls) > 1:
            raise OSError("disk full")
        return real(ws, brain, value)

    def broken(*a, **k):
        raise store.AcceptError("disk full")
    monkeypatch.setattr(store, "accept", broken)
    monkeypatch.setattr(store, "set_brain_visibility", once)
    view = drafts.draft_view(marks, DRAFT_BOT)
    with pytest.raises(drafts.DraftError, match="Alpha could not be set back"):
        drafts.enable(marks, DRAFT_BOT, READS_ALPHA, "I walk into every meeting knowing what it is for.",
                      view["sop"]["sha"], {s["measure"]: s["sha"] for s in view["scripts"]},
                      definition_sha=view["definition_sha"], brain_visibility={"Alpha": "internal-ok"})
    failing["on"] = False       # the fixture's own reset goes through
    assert drafts.is_draft(marks, DRAFT_BOT) and store.brain_visibility("Alpha") == "internal-ok"


async def test_an_enable_failing_after_the_marks_puts_them_back(marks, monkeypatch):
    def broken(*a, **k):
        raise store.AcceptError("disk full")
    monkeypatch.setattr(store, "accept", broken)
    app = _app()
    with_caller(app, PERSON)
    async with _client(app) as c:
        view = (await c.get(f"/api/bots/{DRAFT_BOT}/draft")).json()
        r = await c.post(f"/api/bots/{DRAFT_BOT}/enable", json=_body(
            view, policy=READS_ALPHA, brain_visibility={"Alpha": "internal-ok"}))
    assert r.status_code == 422 and drafts.is_draft(marks, DRAFT_BOT)
    assert store.brain_visibility("Alpha") == "owner-only"
    assert json.loads((store.bots_root() / store.VISIBILITY_FILE).read_text())["Alpha"] == "owner-only"
