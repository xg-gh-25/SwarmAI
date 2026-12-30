"""Which changes a review Bot reviews, and what a rename keeps (bot_plugins/review/method.in_scope,
every_change_since; core/bots/store ``every_change``; bot_plugins/review/review.reviewable, _tickets_for;
the two sources' ``every_since``; design docs/design/2026-12-08-bots-review.md §3.6).

Held here: one bound package is enough; ``review.every_change_from`` takes a source's whole
queue, only once the person confirmed it and only for revisions made after that moment, which a
rename, a resume or a new SOP does not move; a review that goes out unread gets the own text of
the tickets the change's author is on and no other; a renamed Bot keeps its id and records and
signs with its new name.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

import pytest

from bot_plugins.review import sources as review_inputs
from bot_plugins.review import method, review
from core.bots import inputs, ledger, record_hashes, runner, store, triggers
from core.bots.definition import load_bot
from tests.bots_fixtures import lists_read_anew  # noqa: F401 — every test here
from tests.test_bots_review import (BOT, FakeReview, _clean, change, install, make_workspace,  # noqa: F401
                                    ready, recall, reviews, session, wake)
from tests.test_bots_review_crux import (ALIAS, HOST, NOW, FakeServer, Clock, own_page, own_row, page, row,  # noqa: F401
                                         thread_for)
from tests import test_bots_review_github as gh

KEY = "review:\n  every_change_from: [crux]\n"
OLD, NEW = "2020-01-01T00:00:00+00:00", "2999-01-01T00:00:00+00:00"


@dataclass
class DatedReview(FakeReview):
    """A source that says when each revision was made (thread id -> ISO; default: new)."""
    made: dict = field(default_factory=dict)
    asked: list = field(default_factory=list)

    def _all(self, every_since):
        self.asked.append(every_since)
        return [t for t in self.threads if every_since is None or self.made.get(t.id, NEW) >= every_since]

    async def pending(self, bot_id, cursor, *, every_since=None, stable_after_s=None):
        done = cursor or {}
        return [t for t in self._all(every_since) if done.get(review.change_key(t), 0) < t.ref["revision"]], cursor

    async def outstanding(self, bot_id, cursor, *, follow=None, stable_after_s=None, every_since=None):
        return len((await self.pending(bot_id, cursor, every_since=every_since))[0])


@pytest.fixture
def bot(tmp_path, monkeypatch, session, recall):  # noqa: F811
    ws = make_workspace(tmp_path, monkeypatch)
    ready(ws)
    monkeypatch.setitem(triggers._state, "running", True)
    src = install(monkeypatch, DatedReview())
    yield type("B", (), {"ws": ws, "src": src, "yaml": ws / "Bots" / BOT / "bot.yaml"})()
    conn = record_hashes._connect()
    with conn:
        conn.execute("DELETE FROM bot_record_hashes WHERE bot_id = ?", (BOT,))
    conn.close()


def edit(bot, text: str) -> list[str]:
    """A session writes bot.yaml; the Bot stops until the person confirms it."""
    bot.yaml.write_text(text, encoding="utf-8")
    assert runner.bot_status(bot.ws, BOT).state == runner.CHANGED
    assert wake(bot.ws) == runner.CHANGED
    return record_hashes.confirm(BOT)


def since() -> dict:
    return store.get_accepted(BOT).get("every_change") or {}


def reviewed() -> list[str]:
    return [r["change"] for r in reviews()]


# ── the packages ─────────────────────────────────────────────────────────────

def test_one_bound_package_is_enough_and_the_change_is_reviewed_whole(bot, session):  # noqa: F811
    bot.src.threads = [change("CR-1", 1, packages=("PkgA", "PkgUnbound")),
                       change("CR-2", 1, packages=("PkgUnbound",)), change("CR-3", 1, packages=())]
    assert wake(bot.ws) == "done"
    assert reviewed() == ["CR-1"] and bot.src.asked == [None]
    assert "PkgUnbound" in session.calls[0][0]


def test_every_change_of_the_source_only_when_the_key_names_it(bot):
    threads = [change("CR-1", 1, packages=("PkgA", "PkgUnbound")), change("CR-2", 1, packages=("PkgUnbound",)),
               change("CR-3", 1, packages=())]
    accepted = store.get_accepted(BOT)

    def taken(every):
        return [t.ref["change"] for t in review.reviewable(threads, accepted, [], ["PkgA", "PkgB"], every=every)]
    assert taken(()) == taken({"github": NEW}) == ["CR-1"]
    assert taken({"crux": NEW}) == ["CR-1", "CR-2", "CR-3"]


# ── the key, and the moment it counts from ───────────────────────────────────

def test_the_key_counts_once_confirmed_and_brings_nothing_that_was_there(bot):
    bot.src.threads = [change("CR-1", 1, packages=("PkgUnbound",)), change("CR-2", 1)]
    bot.src.made = {"crux:CR-1@1": OLD, "crux:CR-2@1": OLD}
    before = datetime.now(timezone.utc).isoformat()
    assert edit(bot, bot.yaml.read_text() + KEY) == ["definition"]
    assert before <= since()["crux"] <= datetime.now(timezone.utc).isoformat()
    assert record_hashes.changed(BOT) == []
    assert wake(bot.ws) != "failed" and reviews() == []
    # nor after a resume, which forgets what the Bot left on purpose
    store.set_paused(BOT, True)
    store.set_paused(BOT, False)
    assert wake(bot.ws) != "failed" and reviews() == []
    bot.src.threads.append(change("CR-3", 1, packages=("PkgUnbound",)))
    assert wake(bot.ws) == "done" and reviewed() == ["CR-3"]


def test_a_change_left_out_for_its_packages_is_reviewed_once_every_change_is(bot):
    """A wake left it on purpose; the person's confirm alone (no new SOP accepted) brings it back."""
    bot.src.threads = [change("CR-9", 1, packages=("PkgUnbound",))]
    wake(bot.ws)
    assert reviewed() == []
    left = [r[review.LEFT] for r in ledger.read_ledger(BOT) if r["kind"] == "wake" and r.get(review.LEFT)]
    assert left == [{"crux:CR-9": 1}]
    edit(bot, bot.yaml.read_text(encoding="utf-8") + KEY)
    wake(bot.ws)
    assert reviewed() == ["CR-9"]


async def test_what_wakes_the_bot_is_asked_with_the_same_moment(bot):
    edit_ = bot.yaml.read_text() + KEY
    bot.yaml.write_text(edit_, encoding="utf-8")
    record_hashes.confirm(BOT)
    _state, view = triggers._view(BOT)
    cursor = inputs.cursor_for("code_review", review_inputs.REVIEW_SOURCES, view)
    assert cursor["every_since"] == since()
    bot.src.threads = [change("CR-1", 1, packages=("PkgUnbound",))]
    bot.src.made = {"crux:CR-1@1": OLD}
    assert await review_inputs.REVIEW_SOURCES.outstanding(BOT, cursor) == 0
    assert bot.src.asked == [since()["crux"]]


def test_the_moment_stays_until_the_source_is_taken_out(bot):
    plain = bot.yaml.read_text()
    edit(bot, plain + KEY)
    first = since()
    edit(bot, plain.replace("Review Bot", "Careful Reader") + KEY)
    store.set_paused(BOT, True)
    store.set_paused(BOT, False)
    sha = method.read_method(load_bot(bot.ws, BOT).method)["sha"]
    store.accept(bot.ws, BOT, method_sha=sha)
    assert since() == first
    edit(bot, plain)
    assert since() == {}
    edit(bot, plain + KEY)
    assert since()["crux"] > first["crux"]
    # the review input taken away and added again: what came in between stays unreviewed
    second = since()
    bot.yaml.write_text(bot.yaml.read_text().replace("inputs: [code_review]", "inputs: [code_review, calendar]")
                        .replace("triggers:\n", "triggers:\n  - timer: '08:00'\n"), encoding="utf-8")
    record_hashes.confirm(BOT)
    store.add_input(bot.ws, BOT, "calendar")
    store.remove_input(bot.ws, BOT, "code_review")
    store.add_input(bot.ws, BOT, "code_review")
    assert since()["crux"] > second["crux"]


def test_a_moment_nobody_confirmed_never_counts(bot):
    # an older version confirmed the definition: no time, so not every change yet
    bot.yaml.write_text(bot.yaml.read_text() + KEY, encoding="utf-8")
    record_hashes.note(BOT, "definition")
    bot.src.threads = [change("CR-1", 1, packages=("PkgUnbound",))]
    assert wake(bot.ws) != "failed" and reviews() == [] and bot.src.asked == [None]
    # a time written around the page is confirmed as now, never as what it says
    path = store.bot_store_dir(BOT) / "accepted.json"
    path.write_text(json.dumps({**store.get_accepted(BOT), "every_change": {"crux": OLD}}), encoding="utf-8")
    assert record_hashes.confirm(BOT) == ["accepted"]
    assert since()["crux"] > "2026" and record_hashes.changed(BOT) == []
    for bad in ("yesterday", "2026-01-01T00:00:00", 5, None):
        assert method.every_change_since({"every_change": {"crux": bad}}, ("crux",)) == {}
    assert method.every_change_since({"every_change": {"crux": OLD}}, ()) == {}


@pytest.mark.parametrize("value, ok", [("[crux]", True), ("[github, crux]", True), ("[]", True), ("crux", False),
                                       ("[gitlab]", False), ("[[crux]]", False), ("true", False)])
def test_the_key_is_checked(bot, value, ok):
    bot.yaml.write_text(bot.yaml.read_text() + f"review:\n  every_change_from: {value}\n", encoding="utf-8")
    defn = load_bot(bot.ws, BOT)
    assert (not defn.problems) is ok
    if not ok:
        assert defn.review.every_change_from == () and "every_change_from" in defn.problems[0]


# ── the sources ──────────────────────────────────────────────────────────────

def _iso(epoch: float) -> str:
    return datetime.fromtimestamp(epoch, tz=timezone.utc).isoformat()


async def test_crux_gives_the_whole_queue_and_only_revisions_made_since(tmp_path):
    from bot_plugins.review.review_sources.crux import CruxReviewSource
    server, clock = FakeServer(), Clock()
    src = CruxReviewSource({"alias": ALIAS, "host": HOST, "packages": ["PkgA"]}, client=server,
                           state_dir=tmp_path, clock=clock)
    asked = NOW - 3000
    # merged, or commented on, after the person asked: made before it (createdAt)
    server.add_change("CR-1", 1, merged=True, packages=("PkgB",), files=(("PkgB", "a.py", "MODIFIED"),))
    server.changes["CR-1"]["createdAt"] = asked - 1
    server.add_change("CR-2", 1, merged=True, updated=asked - 50)
    server.add_change("CR-3", 2, merged=True, packages=("PkgB",), files=(("PkgB", "a.py", "MODIFIED"),))
    server.queue = page([row("CR-1", 1), row("CR-2", 1), row("CR-3", 2)])
    for _ in range(2):      # and again from what the first read kept
        threads, _c = await src.pending("b", {}, every_since=_iso(asked))
        assert [t.id for t in threads] == ["crux:CR-3@2"]
    assert await src.outstanding("b", {"crux:CR-3": 2}, every_since=_iso(asked)) == 0
    assert await src.outstanding("b", {}, every_since=_iso(asked)) == 1
    # its next revision is new work
    server.add_change("CR-1", 2, merged=True, packages=("PkgB",), files=(("PkgB", "a.py", "MODIFIED"),))
    server.queue = page([row("CR-1", 2)])
    threads, _c = await src.pending("b", {}, every_since=_iso(asked))
    assert [t.id for t in threads] == ["crux:CR-1@2"]
    # without the key, as before: the source's own packages, by last touched
    server.queue = page([row("CR-1", 2), row("CR-2", 1)])
    assert [t.id for t in (await src.pending("b", {}))[0]] == ["crux:CR-2@1"]
    assert not any("from-user" in str(args) for _n, args in server.calls)       # own_changes is its own option


def _pr(number, sha, created, repo="other/repo", login="ana", **kw):
    pr = {**gh._pr(number, sha, **kw), "created_at": created, "user": {"login": login}}
    return pr


async def test_crux_reviews_what_is_open_and_waits_for_the_person_whenever_it_was_made(tmp_path):
    from bot_plugins.review.review_sources.crux import CruxReviewSource
    server, clock = FakeServer(), Clock()
    src = CruxReviewSource({"alias": ALIAS, "host": HOST}, client=server, state_dir=tmp_path, clock=clock)
    asked, day = NOW - 600, 86400
    queue = []
    for cid, days, by, author, status in (
            ("CR-1", 1, "", "ana", "OPEN"), ("CR-2", 6.5, "__ bob", "ana", "PENDING"),      # these two wait for them
            ("CR-3", 1, f"__ bob, {ALIAS.upper()}", "ana", "OPEN"), ("CR-4", 1, "", ALIAS, "OPEN"),    # approved; their own
            ("CR-5", 7.5, "", "ana", "OPEN"), ("CR-6", 1, "", "ana", "SHIPPED"), ("CR-7", 1, "", "ana", "CANCELED")):
        server.add_change(cid, 2, updated=NOW - days * day, merged=status == "SHIPPED")
        queue.append(row(cid, 2, status).replace("[someone][1]", f"[{author}][1]").replace("||" + status, f"|{by}|{status}"))
    server.queue = page(queue)
    for cursor in (None, {"crux:CR-9": 1}):
        found, _c = await src.pending("b", cursor, every_since=_iso(asked))
        assert [t.id for t in found] == ["crux:CR-1@2", "crux:CR-2@2"]
    # a Bot of some packages, enabled now: the same two, and what moved in the day before
    server.changes["CR-3"]["lastUpdatedAt"] = server.changes["CR-4"]["lastUpdatedAt"] = server.changes["CR-6"]["lastUpdatedAt"] = NOW - 2 * day
    fresh = CruxReviewSource({"alias": ALIAS, "host": HOST}, client=server, state_dir=tmp_path / "2", clock=clock)
    assert [t.id for t in (await fresh.pending("new", None))[0]] == ["crux:CR-1@2", "crux:CR-2@2"]


async def test_github_reviews_what_is_open_and_waits_and_else_only_heads_made_since(tmp_path):
    world = gh.World()
    before, after = "2026-12-08T08:00:00Z", "2026-12-08T09:30:00Z"
    asked = "2026-12-08T09:00:00+00:00"
    mine = {**gh._hit(11, "other/repo"), "user": dict(gh.ME)}
    world.open_hits, world.merged_hits = [gh._hit(8), gh._hit(9, "other/repo"), mine], [gh._hit(10)]
    world.prs[8] = _pr(8, gh.SHA1, before, updated=before)          # open from before
    world.prs[9] = _pr(9, gh.SHA1, after, updated="2026-12-08T10:00:00Z")
    world.prs[10] = _pr(10, gh.SHA1, before, merged=True, merged_at=after, updated=after)      # made before, merged since
    clock = gh.Clock()
    fake = world.fake({("GET", "repos/other/repo/pulls/9/files"): lambda body: world.files})
    src = gh._source(fake, tmp_path, clock)

    async def ids(cursor=None, **kw):
        return [t.id for t in (await src.pending("b", cursor or {}, **kw))[0]]
    assert await ids(every_since=asked) == ["github:acme/widgets#8@1"]      # 9 was pushed just now
    clock.at = gh.T0 + timedelta(minutes=11)
    assert await ids(every_since=asked) == ["github:acme/widgets#8@1", "github:other/repo#9@1"]
    assert not any("pulls/11" in p for p in gh._paths(fake))         # the person's own, outside the scope
    # approved by them, 8 waits for nobody; a comment of theirs approves nothing
    world.reviews = [{"id": 1, "state": "APPROVED", "user": dict(gh.ME)}, {"id": 2, "state": "COMMENTED", "user": dict(gh.ME)}]
    assert await ids({"github:other/repo#9": 1}, every_since=asked) == ["github:acme/widgets#8@1"], "read once per update"
    world.prs[8]["updated_at"] = "2026-12-08T10:11:00Z"
    world.open_hits[0]["updated_at"] = "2026-12-08T10:11:00Z"
    assert await ids({"github:other/repo#9": 1}, every_since=asked) == []
    # its next push is new work, though they approved the head before
    world.prs[8] = _pr(8, gh.SHA2, before, updated="2026-12-08T10:12:00Z")
    world.open_hits[0]["updated_at"] = "2026-12-08T10:12:00Z"
    clock.at = gh.T0 + timedelta(minutes=12)
    assert await ids({"github:other/repo#9": 1}, every_since=asked) == []
    clock.at = gh.T0 + timedelta(minutes=23)
    assert await ids({"github:other/repo#9": 1}, every_since=asked) == ["github:acme/widgets#8@2"]
    assert await src.outstanding("b", {"github:other/repo#9": 1}, every_since=asked) == 1
    # without the key only the accepted repositories
    assert "github:other/repo#9@1" not in await ids()


async def test_github_keeps_no_mark_of_the_key_and_reads_no_pull_request_twice(tmp_path):
    world, asked = gh.World(), "2026-12-08T09:00:00+00:00"
    touched = {8: "2026-12-08T08:30:00Z", 9: "2026-12-08T10:00:00Z"}
    world.open_hits = [{**gh._hit(9, "other/repo"), "updated_at": touched[9]}]
    world.merged_hits = [{**gh._hit(8), "updated_at": touched[8]}]
    world.prs[8] = _pr(8, gh.SHA1, "2026-12-08T08:00:00Z", merged=True, merged_at=touched[8], updated=touched[8])
    world.prs[9] = _pr(9, gh.SHA1, "2026-12-08T09:30:00Z", updated=touched[9])
    clock = gh.Clock()
    fake = world.fake({("GET", "repos/other/repo/pulls/9/files"): lambda body: world.files})
    src = gh._source(fake, tmp_path, clock)

    def pulls():
        return [p.rsplit("/", 1)[1] for p in gh._paths(fake) if p.endswith(("pulls/8", "pulls/9"))]
    assert await src.outstanding("b", {}, every_since=asked) == 0
    clock.at = gh.T0 + timedelta(minutes=11)
    assert await src.outstanding("b", {}, every_since=asked) == 1
    assert pulls() == ["8", "9"]                    # each once: its hit says that nothing changed
    assert [t.id for t in (await src.pending("b", {}, every_since=asked))[0]] == ["github:other/repo#9@1"]
    assert pulls() == ["8", "9", "9"]               # and by the wake that takes it
    assert await src.outstanding("b", {"github:other/repo#9": 1}, every_since=asked) == 0
    # touched again: read again
    world.open_hits[0]["updated_at"] = "2026-12-08T10:20:00Z"
    assert await src.outstanding("b", {"github:other/repo#9": 1}, every_since=asked) == 0
    assert pulls() == ["8", "9", "9", "9"]
    # the key taken out: #8, in an accepted repository, is reviewed as without it
    assert [t.id for t in (await src.pending("b", {}))[0]] == ["github:acme/widgets#8@1"]


@pytest.mark.parametrize("read_before", [False, True])      # by another Bot: its entry is known
async def test_a_first_run_with_the_key_still_marks_what_is_too_old_for_a_first_run(tmp_path, read_before):
    world, asked = gh.World(), "2026-12-08T09:00:00+00:00"
    old = "2026-11-08T08:00:00Z"
    world.open_hits, world.merged_hits = [{**gh._hit(8), "updated_at": old}], []
    world.prs[8] = _pr(8, gh.SHA1, old, updated=old)
    clock = gh.Clock()
    src = gh._source(world.fake(), tmp_path, clock)
    if read_before:
        assert (await src.pending("another", {}, every_since=asked))[0] == []
    assert (await src.pending("b", None, every_since=asked))[0] == []
    clock.at = gh.T0 + timedelta(minutes=20)
    assert (await src.pending("b", {}, every_since=asked))[0] == []
    # the key taken out: a month-old change is still not new work
    assert (await src.pending("b", {}))[0] == []


# ── the tickets of a review that goes out unread ─────────────────────────────

def ticket(assignee="x1", requester="x2", creator="x3", **more) -> dict:
    def who(alias):
        return alias if isinstance(alias, dict) else {"name": "Someone", "username": alias}
    return {"task": {"shortId": "AB-1", "name": "Bound the cache", "description": "At most 100 entries.",
                     "assignee": who(assignee), "onBehalfOf": who(requester), "creator": who(creator),
                     "parentTasks": [{"name": "LINKED-SECRET"}], "relationships": ["LINKED-SECRET"], **more}}


async def _folder(tmp_path, tickets: dict, title="Bound it AB-1"):
    from bot_plugins.review.review_sources.crux import CruxReviewSource
    from tests.test_bots_review_crux import SHA_A, blob_url
    server = FakeServer()
    server.add_change("CR-1", 1)
    server.blobs[blob_url("PkgA", SHA_A, "src/x.py")] = "x\n"
    server.tickets = tickets
    into = tmp_path / "review"
    src = CruxReviewSource({"alias": ALIAS, "host": HOST}, client=server, state_dir=tmp_path / "s", clock=Clock())
    written = await src.fetch(thread_for("CR-1", 1, title=title), into)
    assert review_inputs.TICKET_PEOPLE not in written
    return into


def _left(folder) -> set[str]:
    assert not (folder / review_inputs.TICKET_PEOPLE).exists()
    root = folder / "tickets"
    return {p.name for p in root.iterdir()} if root.is_dir() else set()


@pytest.mark.parametrize("given, kept", [
    (ticket(assignee="alice"), True), (ticket(requester="alice"), True), (ticket(creator="alice"), True),
    (ticket(), False), (ticket(assignee="Alice", requester="alice2", creator="malice"), False),
    (ticket(assignee={"name": "alice"}, requester={}, creator=["alice"]), False),      # a display name is nobody
    (ticket(comments=[{"author": {"username": "alice"}}]), False),
    ({"name": "no people", "assignee": {"username": "alice"}}, False),                 # another shape: not read
    ("assignee: alice", False),
])
async def test_only_the_authors_own_tickets_go_into_a_review_nobody_reads_first(tmp_path, given, kept):
    folder = await _folder(tmp_path, {"AB-1": given})
    review._tickets_for(folder, "alice", True)
    assert _left(folder) == ({"AB-1.md"} if kept else set())
    if kept:
        text = (folder / "tickets" / "AB-1.md").read_text()
        assert "At most 100 entries." in text and "LINKED-SECRET" not in text


async def test_a_review_the_person_reads_first_keeps_every_ticket_whole(tmp_path):
    folder = await _folder(tmp_path, {"AB-1": ticket(), "AB-2": ticket(assignee="alice")}, "AB-1 and AB-2")
    review._tickets_for(folder, "alice", False)
    assert _left(folder) == {"AB-1.md", "AB-2.md"}
    assert "LINKED-SECRET" in (folder / "tickets" / "AB-1.md").read_text()


@pytest.mark.parametrize("author, people", [("", [""]), (None, [None]), ("alice", "alice"), ("alice", None)])
def test_people_that_cannot_be_read_keep_the_ticket_out(tmp_path, author, people):
    def lay(raw):
        (tmp_path / "tickets").mkdir(exist_ok=True)
        (tmp_path / "tickets" / "AB-1.md").write_text("secret")
        (tmp_path / review_inputs.TICKET_PEOPLE).write_text(raw)
    lay(json.dumps({"AB-1": {"people": people, "text": "secret"}, "../x": {"people": ["alice"], "text": "t"}}))
    review._tickets_for(tmp_path, author, True)
    assert _left(tmp_path) == set() and not (tmp_path.parent / "x.md").exists()
    for raw in ("{torn", "[]", '{"AB-1": 1}'):
        lay(raw)
        review._tickets_for(tmp_path, "alice", True)
        assert _left(tmp_path) == set()


@pytest.mark.parametrize("publish", [True, False])
async def test_a_quote_across_a_tickets_lines_is_seen(tmp_path, publish):
    lines = ["The outage began at noon", "after the key leaked from", "a build log that anyone", "could read for a week"]
    folder = await _folder(tmp_path, {"AB-1": ticket(assignee="alice", description="\n".join(lines),
                                                     comments=[{"message": {"content": "Tell nobody\nbefore Monday, not\neven the owning team"}}])})
    review._tickets_for(folder, "alice", publish)
    quotes = review.TicketQuotes(review._tickets(folder))
    assert quotes.quoted("As the ticket says: " + " ".join(lines[1:3])) == "AB-1"
    assert quotes.quoted("Tell nobody before Monday, not even the owning team.") == "AB-1"
    assert quotes.quoted("The cache never evicts, so it grows with every request it serves.") is None


def test_a_publishing_review_reads_the_authors_ticket_and_still_cannot_quote_it(bot, session, monkeypatch):  # noqa: F811
    from core import unattended
    from tests.test_bots_review import block, finding
    store.set_choice(BOT, "publish", True)
    bot.src.threads = [change("CR-1", 2, title="AB-1 AB-2")]
    words = "one two three four five six seven eight nine"
    real_fetch, real_run, seen = bot.src.fetch, unattended.run_unattended, []

    async def fetch(thread, into):
        got = await real_fetch(thread, into)
        (into / "tickets").mkdir()
        for key in ("AB-1", "AB-2"):
            (into / "tickets" / f"{key}.md").write_text(words)
        (into / review_inputs.TICKET_PEOPLE).write_text(json.dumps(
            {"AB-1": {"people": ["alice"], "text": words}, "AB-2": {"people": ["bob"], "text": words}}))
        return got

    async def run(message, **kw):
        folder = bot.ws / "Bots" / BOT / ".review" / "CR-1@2"
        seen.append(({p.name for p in (folder / "tickets").iterdir()}, review_inputs.TICKET_PEOPLE in message))
        return await real_run(message, **kw)
    bot.src.fetch = fetch
    monkeypatch.setattr(unattended, "run_unattended", run)
    session.answer = block(finding(), finding(body=f"The ticket says {words}."))
    assert wake(bot.ws) == "done"
    assert seen == [({"AB-1.md"}, False)]
    (done,) = reviews()
    assert done["findings"] == 1 and done["dropped"] == {"quotes ticket AB-1": 1}


async def test_github_names_an_issues_author_and_assignees(tmp_path):
    world, extra = gh._fetch_world()
    issue = extra[("GET", f"repos/{gh.REPO}/issues/12")]
    issue.update(user={"login": "ana"}, assignees=[{"login": "bo"}, None])
    into = tmp_path / "review"
    await gh._source(world.fake(extra), tmp_path).fetch(gh._thread(), into)
    assert json.loads((into / review_inputs.TICKET_PEOPLE).read_text())["issue-12"]["people"] == ["ana", "bo"]
    review._tickets_for(into, "bo", True)
    assert _left(into) == {"issue-12.md"}


# ── a rename ─────────────────────────────────────────────────────────────────

def test_a_renamed_bot_keeps_its_id_and_records_and_signs_with_its_new_name(bot):
    from core import human_settings
    from routers.bots import _card, _definitions
    bot.src.threads = [change("CR-1", 1)]
    assert wake(bot.ws) == "done"
    goal, records = store.get_goal(BOT), ledger.read_ledger(BOT)
    assert "Drafted by Review Bot," in bot.src.posted[0][1][0].body
    edit(bot, bot.yaml.read_text().replace("name: Review Bot", "name: Careful Reader"))
    bot.src.threads = [change("CR-1", 1), change("CR-2", 1)]
    assert wake(bot.ws) == "done"
    assert reviewed() == ["CR-1", "CR-2"]                   # what it reviewed is not reviewed again
    assert all("Drafted by Careful Reader," in c.body and "Review Bot" not in c.body for c in bot.src.posted[1][1])
    assert store.get_goal(BOT) == goal and ledger.read_ledger(BOT)[:len(records)] == records
    assert (_card(_definitions(BOT)[0], {})["id"], _card(_definitions(BOT)[0], {})["name"]) == (BOT, "Careful Reader")
    (setting,) = human_settings._bots()
    assert setting["scope"] == {"kind": "bot", "id": BOT, "name": "Careful Reader"}
