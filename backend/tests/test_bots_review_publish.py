"""A review Bot publishes its comments when its person chose so (bot_plugins/review/review._publish,
core/bots/store.chosen, PUT /api/bots/{id}/publish; design
docs/design/2026-12-08-bots-review.md §3.5).

Held here: the choice is read from the protected store, never from bot.yaml; an older
version's ``act.publish_review: auto`` counts and nothing else of that file does; off, no
publish call reaches the source; on, exactly one; a foreign draft, a pause, a choice taken
back, a record changed outside the page or a backend that does not run the Bots stop it; an
attempt on record is never made again; drafts written before are never published. The
sources' own checks are in test_bots_review_crux.py and test_bots_review_github.py.
"""
from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass, field

import pytest

from bot_plugins.review import review, review_table

from core.bots import ledger, record_hashes, runner, store, triggers
from tests.test_bots_review import (BOT, FakeReview, _clean, change, finding, block, install,  # noqa: F401
                                    last_wake, make_workspace, ready, recall, reviews, session, wake)


@dataclass
class PublishingReview(FakeReview):
    """The source's side of the contract: ``sent`` is what really went out."""
    #: the person's own drafts there that the Bot did not write
    extra: dict = field(default_factory=dict)
    raises: bool = False
    sent: list = field(default_factory=list)

    async def publish_drafts(self, thread, refs):
        self.published.append((thread.id, list(refs)))
        if self.raises:
            raise TimeoutError("no answer")
        if set(refs) != {*self.drafts.get(thread.id, []), *self.extra.get(thread.id, [])}:
            return "not done: your unpublished comments on this revision are not exactly the Bot's"
        self.sent.append((thread.id, list(refs)))
        return "published"


@pytest.fixture(autouse=True)
def _no_rows_of_another_test():
    """The hash rows outlive a test (one database for the session), its files do not: a
    ``publish`` row without its file is a removed choice (record_hashes)."""
    _forget("publish", "policy")
    yield
    _forget("publish", "policy")


@pytest.fixture
def bot(tmp_path, monkeypatch, session, recall):  # noqa: F811
    """An enabled review Bot in the backend that runs the Bots; ``.src`` its source."""
    ws = make_workspace(tmp_path, monkeypatch)
    ready(ws)
    monkeypatch.setitem(triggers._state, "running", True)
    src = install(monkeypatch, PublishingReview(threads=[change()]))
    return type("B", (), {"ws": ws, "src": src})()


def _old_policy(value, *, recorded=True, raw=None):
    """The ``policy.json`` an older version wrote, with the hash row it recorded."""
    path = store.bot_store_dir(BOT) / "policy.json"
    path.write_text(raw if raw is not None else json.dumps(
        {"policy": {"act": {"draft_review": "auto", "publish_review": value}}, "at": "2026-12-09T08:00:00+00:00"}),
        encoding="utf-8")
    if recorded:
        assert record_hashes.note(BOT, "policy")
    return path


def _forget(*kinds):
    conn = record_hashes._connect()
    try:
        with conn:
            conn.executemany("DELETE FROM bot_record_hashes WHERE kind = ?", [(k,) for k in kinds])
    finally:
        conn.close()


def _drop_done(thread_id):
    """The ledger as a crash right before the review's last record leaves it."""
    path = ledger.ledger_path(BOT)
    kept = [r for r in ledger.read_ledger(BOT) if not (r["kind"] == "review" and r.get("stage") == "done"
                                                       and r.get("thread") == thread_id)]
    path.write_text("".join(json.dumps(r) + "\n" for r in kept), encoding="utf-8")


# ── the choice ───────────────────────────────────────────────────────────────

def test_the_choice_is_the_stores_and_never_bot_yamls(bot):
    assert store.chosen(BOT, "publish") is False                    # the product default
    path = bot.ws / "Bots" / BOT / "bot.yaml"
    path.write_text(path.read_text() + "publish: true\npublish_review: auto\n", encoding="utf-8")
    assert store.chosen(BOT, "publish") is False
    store.set_choice(BOT, "publish", True)
    assert store.chosen(BOT, "publish") is True
    assert (store.bot_store_dir(BOT) / "publish.json").exists() and "publish" not in record_hashes.changed(BOT)
    store.set_choice(BOT, "publish", False)
    assert store.chosen(BOT, "publish") is False


def test_an_earlier_auto_is_taken_and_nothing_else_of_that_file(bot):
    path = _old_policy("auto")
    before = path.read_bytes()
    assert store.chosen(BOT, "publish") is True
    assert path.read_bytes() == before and not (store.bot_store_dir(BOT) / "publish.json").exists()
    # the choice made since wins, either way
    store.set_choice(BOT, "publish", False)
    assert store.chosen(BOT, "publish") is False
    (store.bot_store_dir(BOT) / "publish.json").unlink()
    _forget("publish")
    for value in ("person", "AUTO", True, None, ["auto"]):
        _old_policy(value)
        assert store.chosen(BOT, "publish") is False, value
    for raw in ("{torn", "[]", '"auto"', '{"policy": "auto"}', '{"act": {"publish_review": "auto"}}',
                '{"policy": {"act": {"resolve_review": "auto", "send_reply": "auto"}}}'):
        _old_policy(None, raw=raw)
        assert store.chosen(BOT, "publish") is False, raw


def test_a_policy_file_that_version_did_not_write_is_nobodys_choice(bot):
    _old_policy("auto", recorded=False)                     # no row at all
    assert store.chosen(BOT, "publish") is False
    _old_policy("person")
    _old_policy("auto", recorded=False)                     # edited since
    assert store.chosen(BOT, "publish") is False


def test_an_unreadable_or_removed_choice_never_brings_the_old_one_back(bot):
    _old_policy("auto")
    store.set_choice(BOT, "publish", False)
    path = store.bot_store_dir(BOT) / "publish.json"
    for raw in ("{torn", "[]", '{"publish": "yes"}', '{"publish": 1}'):
        path.write_text(raw, encoding="utf-8")
        assert store.chosen(BOT, "publish") is False, raw
        assert "publish" in record_hashes.changed(BOT)
    # removed around the page: the Bot does not wake until the person looks
    path.unlink()
    assert "publish" in record_hashes.changed(BOT)
    assert runner.bot_status(bot.ws, BOT).state == runner.CHANGED
    assert wake(bot.ws) == runner.CHANGED and bot.src.posted == [] and bot.src.published == []
    # the person confirms the records as they are: still no choice to publish
    assert "publish" in record_hashes.confirm(BOT)
    assert record_hashes.changed(BOT) == [] and store.chosen(BOT, "publish") is False


# ── off, and on ──────────────────────────────────────────────────────────────

def test_off_no_publish_call_reaches_the_source(bot):
    assert wake(bot.ws) == "done"
    assert bot.src.posted and bot.src.published == []
    (done,) = reviews()
    assert done["published"] is False and done["reason"] == "drafts only: you publish them"
    assert reviews("publishing") == []


@pytest.mark.parametrize("how", ["switch", "earlier"])
def test_on_the_bots_own_comments_go_out_once(bot, how):
    store.set_choice(BOT, "publish", True) if how == "switch" else _old_policy("auto")
    assert wake(bot.ws) == "done"
    refs = bot.src.drafts["crux:CR-1@2"]
    assert len(refs) == 2 and bot.src.published == bot.src.sent == [("crux:CR-1@2", refs)]
    # the attempt is on record before the review is done, and every record says published
    stages = [r["stage"] for r in ledger.read_ledger(BOT) if r["kind"] == "review"]
    assert stages == ["drafted", "publishing", "done"]
    (done,) = reviews()
    assert done["published"] is True and done["reason"] == "" and done["publish"] == "published"
    assert all(c["published"] for c in done["comments"])
    act = next(a for a in done["actions"] if a["action"] == "publish_review")
    assert act["verdict"] == "allow" and act["result"] == "published"
    (row,) = last_wake()["actions"]
    assert row["published"] is True and row["reason"] == ""
    # the Bot's page says the author can see them
    (on_page,) = review_table.rows(ledger.read_ledger(BOT))["rows"]
    assert on_page["comments"]["drafts"] == 0 and {f["seen"] for f in on_page["findings"]} == {"sent"}
    # nothing left to do: the next wake neither reviews nor publishes it
    wake(bot.ws)
    assert len(bot.src.published) == 1 and len(bot.src.posted) == 1


def test_a_merged_changes_comments_go_out_too(bot):
    store.set_choice(BOT, "publish", True)
    bot.src.threads = [change("CR-2", 1, status="merged")]
    assert wake(bot.ws) == "done"
    assert [t for t, _ in bot.src.sent] == ["crux:CR-2@1"] and reviews()[-1]["status"] == "merged"


def test_a_silent_clean_review_publishes_nothing(bot, session):  # noqa: F811
    path = bot.ws / "Bots" / BOT / "bot.yaml"
    path.write_text(path.read_text() + "review:\n  when_clean: silent\n", encoding="utf-8")
    store.accept(bot.ws, BOT, inputs=["code_review"]) if not record_hashes.changed(BOT) else record_hashes.confirm(BOT)
    store.set_choice(BOT, "publish", True)
    session.answer = block()
    assert wake(bot.ws) == "done"
    assert bot.src.posted == [] and bot.src.published == []


@pytest.mark.parametrize("publish, public, brains", [
    (False, True, {"Alpha", "Beta"}),       # the person reads the drafts first: every Brain
    (True, False, {"Alpha"}),               # goes out unread: only the Brain of its package
    (True, True, set()),                    # and anyone can read the change: none
])
def test_what_goes_out_unread_was_written_from_less(bot, session, recall, publish, public, brains):  # noqa: F811
    """The change's author writes part of what the session reads: what is not there to read
    cannot be talked into a comment."""
    store.set_choice(BOT, "publish", publish)
    bot.src.threads = [change("CR-3", 1, packages=("pkga",), public=public)]
    assert wake(bot.ws) == "done"
    ((message, kw),) = session.calls
    projects = bot.ws / "Projects"
    assert {b for b in ("Alpha", "Beta") if str(projects / b) in kw["read_scope"].roots} == brains
    assert {c[0] for c in recall} == brains
    assert ("ALPHA-UNIT" in message, "BETA-UNIT" in message) == ("Alpha" in brains, "Beta" in brains)
    assert bool(bot.src.sent) is publish


@pytest.mark.parametrize("publish", [False, True])
def test_a_ticket_whose_people_are_not_known_is_read_only_when_the_person_reads_first(bot, monkeypatch, publish):
    """The change's author names the ticket (its title); it may be one only the person can read."""
    from core import unattended
    store.set_choice(BOT, "publish", publish)
    real_fetch, real_run, seen = bot.src.fetch, unattended.run_unattended, []

    async def fetch(thread, into):
        got = await real_fetch(thread, into)
        (into / "tickets").mkdir()
        (into / "tickets" / "ABC-7.md").write_text("only the person can read this", encoding="utf-8")
        return [*got, "tickets/ABC-7.md"]

    async def run(message, **kw):
        folder = bot.ws / "Bots" / BOT / ".review" / "CR-1@2"
        seen.append(((folder / "tickets" / "ABC-7.md").exists(), "ABC-7" in message, (folder / "diff.patch").exists()))
        return await real_run(message, **kw)
    bot.src.fetch = fetch
    monkeypatch.setattr(unattended, "run_unattended", run)
    assert wake(bot.ws) == "done"
    assert seen == [(not publish, not publish, True)] and bool(bot.src.sent) is publish


def test_tickets_that_cannot_be_taken_out_stop_the_review(bot, session, monkeypatch):  # noqa: F811
    store.set_choice(BOT, "publish", True)
    real_fetch = bot.src.fetch

    async def fetch(thread, into):
        got = await real_fetch(thread, into)
        (into / "tickets").mkdir()
        return got

    real_rmtree = review.shutil.rmtree

    def rmtree(path, *a, **k):
        if str(path).endswith("tickets"):
            raise PermissionError(path)
        return real_rmtree(path, *a, **k)
    bot.src.fetch = fetch
    monkeypatch.setattr(review.shutil, "rmtree", rmtree)
    assert wake(bot.ws) == "failed"
    assert session.calls == [] and bot.src.posted == [] and bot.src.published == []


# ── what stops it ────────────────────────────────────────────────────────────

def test_a_draft_of_the_persons_own_there_stops_it(bot):
    store.set_choice(BOT, "publish", True)
    bot.src.extra = {"crux:CR-1@2": ["r2p99"]}
    assert wake(bot.ws) == "done"
    assert bot.src.sent == []
    (done,) = reviews()
    assert done["published"] is False and "not exactly the Bot's" in done["reason"]
    assert not any(c["published"] for c in done["comments"])


def _edit_state():
    (store.bot_store_dir(BOT) / "watch.json").write_text('{"people": ["x"]}', encoding="utf-8")


@pytest.mark.parametrize("during, why", [
    (lambda: store.set_choice(BOT, "publish", False), "turned publishing off"),
    (lambda: store.set_paused(BOT, True), "paused"),
    (_edit_state, "changed outside the Bots page"),
    (lambda: triggers._state.update(running=False), "only where your Bots run"),
], ids=["choice", "pause", "record", "elsewhere"])
def test_what_changed_during_the_review_stops_it(bot, during, why):
    store.set_choice(BOT, "publish", True)
    bot.src.on_post = lambda _t: during()
    assert wake(bot.ws) == "done"
    assert bot.src.posted and bot.src.published == [] and reviews("publishing") == []
    assert reviews()[-1]["published"] is False and why in reviews()[-1]["reason"]


def test_records_that_cannot_be_read_again_stop_it(bot, monkeypatch):
    store.set_choice(BOT, "publish", True)

    def broken(_bot_id):
        raise record_hashes.RecordsUnchecked("no database")
    bot.src.on_post = lambda _t: monkeypatch.setattr(record_hashes, "changed", broken)
    assert wake(bot.ws) == "done"
    assert bot.src.published == [] and "could not be read again" in reviews()[-1]["reason"]


def test_a_choice_made_during_the_review_waits_for_the_next_one(bot):
    bot.src.on_post = lambda _t: store.set_choice(BOT, "publish", True)
    assert wake(bot.ws) == "done"
    assert bot.src.published == [] and reviews()[-1]["published"] is False
    bot.src.on_post, bot.src.threads = None, [change("CR-1", 3)]
    assert wake(bot.ws) == "done"
    assert [t for t, _ in bot.src.sent] == ["crux:CR-1@3"]


# ── once, whatever happens ───────────────────────────────────────────────────

def test_an_attempt_on_record_is_never_made_again(bot):
    store.set_choice(BOT, "publish", True)
    bot.src.raises = True
    assert wake(bot.ws) == "done"
    (done,) = reviews()
    assert done["published"] is False and "not known" in done["reason"] and last_wake()["actions"][0]["unclear"] is True and "TimeoutError" in done["publish"]
    bot.src.raises = False
    # as if the backend had stopped right after the call
    _drop_done("crux:CR-1@2")
    assert wake(bot.ws) == "done"
    assert len(bot.src.published) == 1 and bot.src.sent == [] and len(bot.src.posted) == 1
    (done,) = reviews()
    assert done["published"] is False and "never tried again" in done["reason"]
    # the review's own content is still in its record
    assert done["comments"] and done["findings"] == 1 and done["refs"] == bot.src.drafts["crux:CR-1@2"]


def test_a_stop_during_the_publish_call_leaves_the_attempt(bot):
    store.set_choice(BOT, "publish", True)

    async def stopped(thread, refs):
        bot.src.published.append((thread.id, refs))
        raise asyncio.CancelledError
    real, bot.src.publish_drafts = bot.src.publish_drafts, stopped
    with pytest.raises(asyncio.CancelledError):
        wake(bot.ws)
    assert len(reviews("publishing")) == 1 and reviews() == []
    bot.src.publish_drafts = real
    assert wake(bot.ws) == "done"
    assert len(bot.src.published) == 1 and reviews()[-1]["published"] is False


def test_a_crash_before_the_attempt_publishes_the_same_drafts_once(bot, monkeypatch):
    store.set_choice(BOT, "publish", True)
    real = review._still_publishable

    async def crash(*a, **k):
        raise RuntimeError("stopped here")
    monkeypatch.setattr(review, "_still_publishable", crash)
    assert wake(bot.ws) == "failed"
    assert bot.src.published == []
    monkeypatch.setattr(review, "_still_publishable", real)
    assert wake(bot.ws) == "done"
    assert len(bot.src.posted) == 1 and bot.src.sent == [("crux:CR-1@2", bot.src.drafts["crux:CR-1@2"])]


@pytest.mark.parametrize("wrote", ["an older version", "with the choice off"])
def test_drafts_written_before_are_never_published(bot, wrote):
    if wrote == "with the choice off":
        assert wake(bot.ws) == "done"
        _drop_done("crux:CR-1@2")
    else:           # the record it left has no word on publishing
        bot.src.drafts["crux:CR-1@2"] = ["r2p1", "r2p2"]
        ledger.append_record(BOT, "review", stage="drafted", thread="crux:CR-1@2", key="crux:CR-1", revision=2,
                             refs=["r2p1", "r2p2"], findings=1, view="comments")
    store.set_choice(BOT, "publish", True)
    assert wake(bot.ws) == "done"
    assert bot.src.published == [] and reviews()[-1]["reason"] == "drafts only: you publish them"
    assert reviews()[-1]["refs"] == bot.src.drafts["crux:CR-1@2"]


# ── what the person is told, and the route ───────────────────────────────────

@pytest.mark.parametrize("case, words", [
    ("published", "1 comment(s) published"),
    ("foreign", "drafted for you to publish · → not sent: your unpublished comments on this revision "
                "are not exactly the Bot's"),
    ("paused", "drafted for you to publish · → not sent: the Bot was paused while it reviewed"),
    ("unknown", "published or not is unclear"),
])
def test_the_message_says_what_happened(bot, monkeypatch, case, words):
    """As delivered: each field of the message is cut at ``dm.FIELD_CHARS``."""
    from core.bots import dm
    sent = []

    async def deliver(message):
        sent.append(message.text)
        return "sent"
    monkeypatch.setattr(dm, "_owner_resolver", lambda: "U-me")
    monkeypatch.setattr(dm, "_delivery", deliver)
    store.set_choice(BOT, "publish", True)
    bot.src.extra = {"crux:CR-1@2": ["r2p99"]} if case == "foreign" else {}
    bot.src.raises = case == "unknown"
    if case == "paused":
        bot.src.on_post = lambda _t: store.set_paused(BOT, True)
    assert wake(bot.ws) == "done"
    (text,) = sent
    assert words in text


def test_only_the_person_sets_it_and_only_for_an_enabled_review_bot(bot):
    from tests.caller_helpers import NOT_PERSON, PERSON, with_caller
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from routers import bots as bots_router
    app = FastAPI()
    from core.bots.plugins import include_routes
    include_routes(app)
    app.include_router(bots_router.router)
    c = TestClient(app)
    caller = with_caller(app)
    url = f"/api/bots/{BOT}/publish"
    assert c.get(f"/api/bots/{BOT}").json()["publish"] is False
    for who in NOT_PERSON:
        caller["caller"] = who
        assert c.put(url, json={"publish": True}).status_code == 403, who.kind
    assert store.chosen(BOT, "publish") is False
    caller["caller"] = PERSON
    assert c.put(url, json={"publish": True}).json() == {"publish": True}
    assert store.chosen(BOT, "publish") is True and c.get(f"/api/bots/{BOT}").json()["publish"] is True
    for body in ({"publish": "true"}, {"publish": 1}, {}):
        assert c.put(url, json=body).status_code == 422, body
    # a Bot that reviews nothing, and a draft, have no such choice
    other = bot.ws / "Bots" / "inbox-like"
    other.mkdir()
    (other / "bot.yaml").write_text("name: Other\nkeeps: nothing is missed\ninputs: [inbox]\n"
                                    "triggers:\n  - input: inbox\nreport: none\n", encoding="utf-8")
    draft = bot.ws / "Bots" / "draft-reviewer"
    draft.mkdir()
    (draft / "bot.yaml").write_text((bot.ws / "Bots" / BOT / "bot.yaml").read_text(), encoding="utf-8")
    (draft / "draft.json").write_text(json.dumps({"v": 1, "made_by": "template", "at": "2026-12-08T00:00:00+00:00"}),
                                      encoding="utf-8")
    for bid in ("inbox-like", "draft-reviewer"):
        assert c.put(f"/api/bots/{bid}/publish", json={"publish": True}).status_code == 409, bid
        assert not (store.bot_store_dir(bid) / "publish.json").exists()
        assert "publish" not in c.get(f"/api/bots/{bid}").json()


def test_a_write_that_failed_half_way_records_what_it_left_there(bot):
    """Else the Bot's own drafts read as the person's comments on the Bot's page."""
    from bot_plugins.review.review_sources.crux import DraftsPartlyWritten

    async def half(thread, comments):
        raise DraftsPartlyWritten("no answer", ["r2p1"], unknown=True)
    bot.src.post_drafts = half
    wake(bot.ws)
    (done,) = reviews()
    assert (done["outcome"], done["left_refs"], done.get("refs")) == ("failed", ["r2p1"], None)
