"""A review Bot's bar (bot.yaml ``review``; core/bots/definition.py ``ReviewBar``, enforced in
core/bots/review.py ``parse_review`` and ``_one``; design docs/design/2026-12-08-bots-review.md
§3.10).

What is tested:
- the ``review`` mapping is parsed with the product's defaults, and every wrong value is a
  problem that keeps the Bot from waking;
- a finding under ``min_confidence`` is never a comment (it is the person's at TELL_MIN or
  more), one whose severity is not in ``severities`` is dropped, whatever the model says;
- ``when_clean: silent``: a review where no finding passes writes nothing on the change (no
  post_drafts, no publish) and says why; one finding passing writes the review-level comment
  as before; ``summary`` (the default) still writes it on a clean change;
- the draft view and the Bot page carry the bar, and the enable form lists none of it as
  looser;
- ``stable_after_s`` reaches the input's ``pending`` only when it is not the default, and the
  poll gets the smallest wait of the Bots on that input.
Methodology: the fake review source, session and workspace of tests/test_bots_review.py.
"""
from __future__ import annotations

import asyncio
import json
from pathlib import Path

from core.bots import drafts, inputs, review, runner, triggers
from core.bots.definition import ReviewBar, load_bot
from tests.test_bots_review import (  # noqa: F401 — fixtures used by name
    AUTO, BOT, FakeReview, _clean, block, change, finding, install, make_workspace, ready,
    recall, reviews, session, wake,
)


def _with_review(ws: Path, text: str) -> None:
    path = ws / "Bots" / BOT / "bot.yaml"
    path.write_text(path.read_text(encoding="utf-8") + text, encoding="utf-8")


def test_the_review_mapping_is_checked(tmp_path, monkeypatch, session):
    ws = make_workspace(tmp_path, monkeypatch)
    assert load_bot(ws, BOT).review == ReviewBar()
    assert ReviewBar().to_dict() == {"min_confidence": 7, "severities": list(review.SEVERITIES),
                                     "when_clean": "summary", "stable_after_s": review.STABLE_S}
    base = (ws / "Bots" / BOT / "bot.yaml").read_text(encoding="utf-8")
    path = ws / "Bots" / BOT / "bot.yaml"
    path.write_text(base + "review:\n  min_confidence: 9\n  severities: [nitpick, blocking]\n"
                    "  when_clean: silent\n  stable_after_s: 0\n", encoding="utf-8")
    defn = load_bot(ws, BOT)
    assert defn.problems == []
    # severities kept in the product's order
    assert defn.review == ReviewBar(min_confidence=9, severities=("blocking", "nitpick"),
                                    when_clean="silent", stable_after_s=0)
    bad = {
        "review: [1]\n": "review is a mapping",
        "review:\n  loudness: 3\n": "unknown key review.loudness",
        "review:\n  min_confidence: 6\n": "review.min_confidence",
        "review:\n  min_confidence: 11\n": "review.min_confidence",
        "review:\n  min_confidence: true\n": "review.min_confidence",
        "review:\n  min_confidence: '8'\n": "review.min_confidence",
        "review:\n  severities: []\n": "review.severities",
        "review:\n  severities: [major]\n": "review.severities",
        "review:\n  severities: blocking\n": "review.severities",
        "review:\n  when_clean: loud\n": "review.when_clean",
        "review:\n  stable_after_s: -1\n": "review.stable_after_s",
        "review:\n  stable_after_s: 1801\n": "review.stable_after_s",
        "review:\n  stable_after_s: 1.5\n": "review.stable_after_s",
    }
    for text, word in bad.items():
        path.write_text(base + text, encoding="utf-8")
        defn = load_bot(ws, BOT)
        assert any(word in p for p in defn.problems), (text, defn.problems)
        assert defn.review == ReviewBar(), text       # a wrong value never loosens or tightens
    # a Bot with such a problem is never woken: no review session runs
    path.write_text(base, encoding="utf-8")
    ready(ws)
    install(monkeypatch, FakeReview(threads=[change()]))
    path.write_text(base + "review:\n  min_confidence: 3\n", encoding="utf-8")
    assert wake(ws) != "done"
    assert session.calls == []


def _thread():
    return change()


def test_the_bar_decides_what_is_a_comment():
    """Whatever the model says: a finding under the Bot's min_confidence is never a comment,
    one of a severity outside its severities is dropped."""
    text = block(finding(confidence=9, title="nine"),
                 finding(confidence=8, title="eight"),
                 finding(severity="suggestion", confidence=10, title="a suggestion"),
                 finding(severity="nitpick", confidence=10, title="a nit"))
    bar = ReviewBar(min_confidence=9, severities=("blocking", "suggestion"))
    out = review.parse_review(text, _thread(), prefixes=[], bot_name="B", bar=bar)
    assert [c.body.split("\n")[0] for c in out.comments] == ["**[blocking] nine**", "**[suggestion] a suggestion**"]
    assert [f["title"] for f in out.told] == ["eight"]
    assert out.dropped == {"severity outside the Bot's bar": 1}
    # the product's default bar is today's: 7 and every severity
    out = review.parse_review(text, _thread(), prefixes=[], bot_name="B")
    assert len(out.comments) == 4 and out.told == [] and out.dropped == {}
    low = review.parse_review(block(finding(confidence=7)), _thread(), prefixes=[], bot_name="B",
                              bar=ReviewBar(min_confidence=8))
    assert low.comments == [] and len(low.told) == 1


def test_a_silent_bot_writes_nothing_on_a_clean_change(tmp_path, monkeypatch, session, recall):
    ws = make_workspace(tmp_path, monkeypatch)
    _with_review(ws, "review:\n  when_clean: silent\n  min_confidence: 8\n")
    ready(ws, AUTO)          # it would even publish itself: still nothing goes out
    src = install(monkeypatch, FakeReview(threads=[change()]))
    # one finding below its bar (told to the person only), none passing it
    session.answer = block(finding(confidence=7, title="seven"), view="looks-good", summary="All fine.")
    assert wake(ws) == "done"
    assert src.posted == [] and src.published == []
    (done,) = reviews()
    assert done["reason"] == review.SILENT_REASON == "nothing to say: no finding passed the bar"
    assert done["refs"] == [] and done["published"] is False
    assert [a["action"] for a in done["actions"]] == []
    assert [f["title"] for f in done["for_you"]] == ["seven"]
    # nothing was drafted, so nothing is recorded as drafted or publishing
    assert reviews("drafted") == [] and reviews("publishing") == []


def test_a_silent_bot_still_writes_when_a_finding_passes(tmp_path, monkeypatch, session, recall):
    ws = make_workspace(tmp_path, monkeypatch)
    _with_review(ws, "review:\n  when_clean: silent\n")
    ready(ws)
    src = install(monkeypatch, FakeReview(threads=[change()]))
    session.answer = block(finding(confidence=8))
    assert wake(ws) == "done"
    ((_tid, comments),) = src.posted
    assert comments[0].file == "" and "The Bot's view:" in comments[0].body
    assert len(comments) == 2


def test_the_default_still_writes_a_summary_on_a_clean_change(tmp_path, monkeypatch, session, recall):
    ws = make_workspace(tmp_path, monkeypatch)
    ready(ws)
    src = install(monkeypatch, FakeReview(threads=[change()]))
    session.answer = block(view="looks-good", summary="All fine.")
    assert wake(ws) == "done"
    ((_tid, comments),) = src.posted
    assert len(comments) == 1 and comments[0].file == ""


def test_the_bar_is_shown_and_never_looser(tmp_path, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from routers import bots as bots_router
    ws = make_workspace(tmp_path, monkeypatch)
    _with_review(ws, "review:\n  min_confidence: 9\n  severities: [blocking]\n  when_clean: silent\n"
                     "  stable_after_s: 60\n")
    (ws / "Bots" / BOT / "draft.json").write_text(json.dumps({
        "v": 1, "made_by": "template", "at": "2026-12-08T00:00:00+00:00",
        "proposed_policy": {"read": {"brains": ["Alpha"], "personal": []},
                            "act": {"draft_review": "auto", "publish_review": "person"},
                            "escalate": []}}), encoding="utf-8")
    view = drafts.draft_view(ws, BOT)
    want = {"min_confidence": 9, "severities": ["blocking"], "when_clean": "silent", "stable_after_s": 60}
    assert view["review"] == want
    # the enable form marks none of the bar as looser: what it lists is the policy's alone
    path = ws / "Bots" / BOT / "bot.yaml"
    with_bar = path.read_text(encoding="utf-8")
    path.write_text(with_bar.split("review:\n")[0], encoding="utf-8")
    plain = drafts.draft_view(ws, BOT)
    assert plain["review"] == ReviewBar().to_dict()
    assert view["loosened"] == plain["loosened"]
    assert not any("review." in line or "min_confidence" in line or "when_clean" in line
                   for line in view["loosened"])
    path.write_text(with_bar, encoding="utf-8")
    ready(ws)
    app = FastAPI()
    app.include_router(bots_router.router)
    page = TestClient(app).get(f"/api/bots/{BOT}").json()
    assert page["review"] == want


class _Waits(FakeReview):
    """A review source that records the keywords its pending and poll get."""

    def __init__(self, **kw):
        super().__init__(**kw)
        self.kwargs: list = []
        self.poll_kwargs: list = []

    async def pending(self, bot_id, cursor, **kw):
        self.kwargs.append(kw)
        return await super().pending(bot_id, cursor)

    async def poll(self, **kw):
        self.poll_kwargs.append(kw)
        return False


def test_stable_after_s_reaches_pending_only_when_it_is_not_the_default(tmp_path, monkeypatch, session, recall):
    ws = make_workspace(tmp_path, monkeypatch)
    ready(ws)
    src = install(monkeypatch, _Waits(threads=[]))
    wake(ws)
    assert src.kwargs == [{}]
    _with_review(ws, "review:\n  stable_after_s: 60\n")
    from core.bots import record_hashes
    record_hashes.confirm(BOT)
    wake(ws)
    assert src.kwargs[-1] == {"stable_after_s": 60}


def test_the_poll_waits_as_each_bot_asks(tmp_path, monkeypatch):
    ws = make_workspace(tmp_path, monkeypatch)
    src = install(monkeypatch, _Waits(threads=[]))
    monkeypatch.setattr(triggers, "_workspace", lambda: ws)
    asyncio.run(triggers.poll_inputs(10_000.0))
    assert src.poll_kwargs == [{}]
    other = ws / "Bots" / "quick-bot"
    other.mkdir()
    (other / "bot.yaml").write_text((ws / "Bots" / BOT / "bot.yaml").read_text(encoding="utf-8")
                                    + "review:\n  stable_after_s: 90\n", encoding="utf-8")
    _with_review(ws, "review:\n  stable_after_s: 120\n")
    monkeypatch.setattr(triggers, "_polled", {})
    asyncio.run(triggers.poll_inputs(20_000.0))
    # once per wait the Bots ask for: each is woken at its own
    assert src.poll_kwargs[1:] == [{"stable_after_s": 90}, {"stable_after_s": 120}]
    assert triggers._stable_after() == {"code_review": [90, 120]}
    # a Bot on the default beside a quick one: the default is polled too, without a keyword
    _reset = (ws / "Bots" / BOT / "bot.yaml")
    _reset.write_text(_reset.read_text(encoding="utf-8").split("review:\n")[0], encoding="utf-8")
    monkeypatch.setattr(triggers, "_polled", {})
    asyncio.run(triggers.poll_inputs(30_000.0))
    assert src.poll_kwargs[3:] == [{"stable_after_s": 90}, {}]
    assert inputs.adapter_for("code_review") is inputs.REVIEW_SOURCES
    assert runner is not None


class _HalfBroken(_Waits):
    """The first wait's poll finds something; the second one fails."""

    async def poll(self, **kw):
        self.poll_kwargs.append(kw)
        if kw:
            return True
        raise RuntimeError("the queue page could not be read")


def test_a_failed_poll_of_one_wait_still_wakes_for_what_another_found(tmp_path, monkeypatch):
    ws = make_workspace(tmp_path, monkeypatch)
    src = install(monkeypatch, _HalfBroken(threads=[]))
    monkeypatch.setattr(triggers, "_workspace", lambda: ws)
    other = ws / "Bots" / "quick-bot"
    other.mkdir()
    (other / "bot.yaml").write_text((ws / "Bots" / BOT / "bot.yaml").read_text(encoding="utf-8")
                                    + "review:\n  stable_after_s: 90\n", encoding="utf-8")
    woke: list = []

    async def wake_input(kind):
        woke.append(kind)
    monkeypatch.setattr(triggers, "_wake_input", wake_input)
    assert asyncio.run(triggers.poll_inputs(40_000.0)) == ["code_review"]
    assert src.poll_kwargs == [{"stable_after_s": 90}, {}]
    assert woke == ["code_review"]
    (health,) = inputs.unhealthy()            # the failure is still reported
    assert health["source"] == "crux"
