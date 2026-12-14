"""The review sources follow a change the Bot commented on (core/bots/review_sources/crux.py
and github.py; design docs/design/2026-12-08-bots-review.md §3.10, the builder-mcp shapes
measured 2026-12-09).

What is tested:
- crux's call check admits ``resolve-comment`` only inside ``resolve_comments``, only for a
  ref of its scope, only with ``fixed: true`` and only on the thread's change; anything else
  raises ``CallRefused`` before any I/O; ``get-approval-status`` is an allowed read;
- ``resolve_comments`` sends ``resolve-comment`` with ``ref`` and ``fixed: true`` (and ``cr``
  when the schema lists it), answers per ref, never sends a ref of a later revision, and
  tells a refused call from an unknown one;
- ``followups`` makes one follow-up thread when someone other than the person replied under
  an open ref, none for the person's own reply or one already answered, none when the
  change moved to a newer revision, and a stop for merged, abandoned and approved;
- ``outstanding`` counts a reply under a followed comment until a finished review saw it
  (the Bot's ``answered``), and each Bot's revisions by its own wait: the source keeps no
  record of what it reported;
- a smaller ``stable_after_s`` makes a revision pending sooner; merged stays pending at once;
- GitHub: ``fetch`` writes ``comments.json`` with the refs ``post_drafts`` gives (replies
  linked by ``parentRef``, a pending review's comments unpublished), it has no
  ``resolve_comments``, so ``ReviewSources`` says "not supported", and its pending takes
  ``stable_after_s``.
Methodology: the fake builder-mcp server of tests/test_bots_review_crux.py and the fake gh
of tests/test_bots_review_github.py, made-up ids, no network.
"""
from __future__ import annotations

import json
from datetime import timedelta

import pytest

from core.bots import inputs
from core.bots.review_sources import crux
from core.bots.review_sources.crux import CallRefused, CruxReviewSource
from core.mcp_stdio_client import McpError, McpToolError
from tests.test_bots_review_crux import (
    ALIAS, NOW, OPTIONS, Clock, FakeServer, page, row, thread_for, wrap,
)

CR = "CR-100000001"


class FollowServer(FakeServer):
    """The fake server with get-approval-status and resolve-comment (measured shapes)."""

    def __init__(self):
        super().__init__()
        # measured 2026-12-09: ``approved`` is "the approval rules are met", true on a package
        # that requires no reviewer even with nobody approving; ``allApprovals`` lists who did
        self.approval: dict = {"approved": True, "allApprovals": [], "reviewerApprovals": []}
        self.resolved: list = []
        self.resolve_error: Exception | None = None
        self.broken: set = set()            # changes whose get-cr-info the server refuses
        self.approval_error: Exception | None = None
        self.tools[0]["inputSchema"]["properties"].update({"ref": {}, "fixed": {}})

    async def call_tool(self, name, args, *, timeout=None):
        if name == "CodeReviewReadActions" and args.get("action") == "get-approval-status":
            self.calls.append((name, dict(args)))
            if self.approval_error is not None:
                raise self.approval_error
            return wrap({"content": {"status": "success", "data": self.approval}})
        if name == "CodeReviewReadActions" and args.get("cr") in self.broken:
            self.calls.append((name, dict(args)))
            raise McpToolError("internal error reading the change")
        if name == "CodeReviewWriteActions" and args.get("action") == "resolve-comment":
            self.calls.append((name, dict(args)))
            if self.resolve_error is not None:
                raise self.resolve_error
            self.resolved.append(args["ref"])
            return wrap({"content": {"status": "success", "data": {"ref": args["ref"], "fixed": True}}})
        return await super().call_tool(name, args, timeout=timeout)


@pytest.fixture
def server():
    return FollowServer()


@pytest.fixture
def clock():
    return Clock()


def make(server, clock, tmp_path):
    return CruxReviewSource(OPTIONS, client=server, state_dir=tmp_path / "appdata", clock=clock)


def comment(ref, *, author=ALIAS, parent=None, rev=2):
    out = {"ref": ref, "revision": rev, "post": int(ref.split("p")[1]), "author": author,
           "content": f"text of {ref}", "location": "PkgA:src/x.py::1::1:", "importance": 0,
           "published": True, "fixed": False, "createdAt": NOW}
    if parent:
        out["parentRef"] = parent
    return out


# -- the call check -------------------------------------------------------------

def test_resolve_is_admitted_only_inside_its_scope(server, clock, tmp_path):
    src = make(server, clock, tmp_path)
    good = {"action": "resolve-comment", "cr": CR, "ref": "r2p6", "fixed": True}
    with pytest.raises(CallRefused):            # outside resolve_comments
        src._check("CodeReviewWriteActions", good)
    token = crux._RESOLVE_SCOPE.set((CR, frozenset({"r2p6"})))
    try:
        src._check("CodeReviewWriteActions", good)
        for bad in ({**good, "ref": "r2p7"},             # not a ref of the scope
                    {**good, "fixed": False},            # never marks a comment open again
                    {"action": "resolve-comment", "cr": CR, "ref": "r2p6"},     # fixed must be said
                    {**good, "fixed": "true"},
                    {**good, "cr": "CR-100000002"},      # another change
                    {"action": "resolve-comment", "ref": "r2p6", "fixed": True},   # no change named
                    {**good, "content": "x"},            # nothing else rides along
                    {**good, "ref": ["r2p6"]}):
            with pytest.raises(CallRefused):
                src._check("CodeReviewWriteActions", bad)
        # the scope admits resolving only: no other write
        with pytest.raises(CallRefused):
            src._check("CodeReviewWriteActions", {"action": "publish-comments", "cr": CR, "revision": 2})
    finally:
        crux._RESOLVE_SCOPE.reset(token)
    assert server.calls == []                    # refused before any I/O


def test_the_approval_status_is_an_allowed_read(server, clock, tmp_path):
    src = make(server, clock, tmp_path)
    src._check("CodeReviewReadActions", {"action": "get-approval-status", "cr": CR})
    with pytest.raises(CallRefused):
        src._check("CodeReviewReadActions", {"action": "get-approval-status", "cr": "not-a-cr"})
    with pytest.raises(CallRefused):
        src._check("CodeReviewReadActions", {"action": "approve", "cr": CR})


# -- resolve_comments -------------------------------------------------------------

async def test_resolve_comments_sends_fixed_true_per_ref(server, clock, tmp_path):
    src = make(server, clock, tmp_path)
    got = await src.resolve_comments(thread_for(CR, 3), ["r2p6", "r3p2", "r4p1", "bogus"])
    assert got["r2p6"] == "resolved" and got["r3p2"] == "resolved"
    assert got["r4p1"].startswith("not done") and got["bogus"].startswith("not done")
    writes = [a for n, a in server.calls if n == "CodeReviewWriteActions"]
    assert writes == [{"action": "resolve-comment", "cr": CR, "ref": "r2p6", "fixed": True},
                      {"action": "resolve-comment", "cr": CR, "ref": "r3p2", "fixed": True}]
    # a server whose schema takes no cr: nothing ties a ref to this change, so nothing is sent
    server.tools[0]["inputSchema"]["properties"].pop("cr")
    src = make(server, clock, tmp_path)
    before = len(server.calls)
    assert (await src.resolve_comments(thread_for(CR, 3), ["r2p6"]))["r2p6"].startswith("not done")
    assert len(server.calls) == before


async def test_resolve_comments_tells_a_refusal_from_an_unknown_outcome(server, clock, tmp_path):
    src = make(server, clock, tmp_path)
    server.resolve_error = McpToolError("not allowed to resolve")
    assert (await src.resolve_comments(thread_for(CR, 2), ["r2p6"]))["r2p6"].startswith("not done")
    server.resolve_error = McpError("the server went away")
    # a transport failure: the server may have resolved it or not
    assert (await src.resolve_comments(thread_for(CR, 2), ["r2p6"]))["r2p6"].startswith("unknown")
    server.resolve_error = TimeoutError("no answer")
    assert (await src.resolve_comments(thread_for(CR, 2), ["r2p6"]))["r2p6"].startswith("unknown")
    # a server whose schema takes no ref: nothing is sent
    server.tools[0]["inputSchema"]["properties"].pop("ref")
    src = make(server, clock, tmp_path)
    before = len(server.calls)
    assert (await src.resolve_comments(thread_for(CR, 2), ["r2p6"]))["r2p6"].startswith("not done")
    assert len(server.calls) == before


# -- followups and outstanding -----------------------------------------------------------

def _follow(refs=("r2p11",), answered=(), rev=2, n=1):
    return {f"crux:{CR}": {"source": "crux", "change": CR, "revision": rev, "refs": list(refs),
                           "answered": list(answered), "next": n, "url": ""}}


async def test_followups_make_a_thread_for_someone_elses_reply(server, clock, tmp_path):
    server.add_change(CR, 2)
    server.comments[(CR, 2)] = [comment("r2p11"), comment("r2p12", author="someone", parent="r2p11"),
                                comment("r2p13", author=ALIAS, parent="r2p11"),
                                comment("r2p14", author="someone", parent="r2p99")]
    src = make(server, clock, tmp_path)
    threads, stops = await src.followups("bot1", _follow())
    assert stops == {}
    (t,) = threads
    assert t.id == f"crux:{CR}@2~1" and t.ref["follow"] == 1 and t.ref["revision"] == 2
    assert t.facts["replies"] == ["r2p12"] and t.facts["files"] == ["PkgA:src/x.py"]
    # the person's own reply alone, or a reply a review already saw, makes none
    server.comments[(CR, 2)] = [comment("r2p11"), comment("r2p13", author=ALIAS, parent="r2p11")]
    assert (await src.followups("bot1", _follow()))[0] == []
    server.comments[(CR, 2)] = [comment("r2p11"), comment("r2p12", author="someone", parent="r2p11")]
    assert (await src.followups("bot1", _follow(answered=["r2p12"])))[0] == []
    # the change moved on to a newer revision: that revision's review judges the replies
    server.add_change(CR, 3)
    before = len(server.calls)
    assert await src.followups("bot1", _follow()) == ([], {})
    # and it reads no reply or page of the old revision to find that out
    assert [a.get("action") for _n, a in server.calls[before:]] == ["get-cr-info", "get-approval-status"]


@pytest.mark.parametrize("how,why", [("merged", "merged"), ("discarded", "abandoned"), ("approved", "approved")])
async def test_followups_stop_on_merged_abandoned_approved(server, clock, tmp_path, how, why):
    server.add_change(CR, 2, merged=how == "merged")
    if how == "discarded":
        server.changes[CR]["status"] = "DISCARDED"
    if how == "approved":
        server.approval = {"approved": True, "allApprovals": [{"id": "bob", "type": "USER"}]}
    server.comments[(CR, 2)] = [comment("r2p11"), comment("r2p12", author="someone", parent="r2p11")]
    threads, stops = await make(server, clock, tmp_path).followups("bot1", _follow())
    assert threads == [] and stops == {f"crux:{CR}": {"why": why, "revision": 2}}


async def test_rules_met_with_nobody_approving_is_not_an_approval(server, clock, tmp_path):
    # a package with no required reviewer answers approved: true before anyone approves;
    # following stops only once someone has approved
    server.add_change(CR, 2)
    server.approval = {"approved": True, "allApprovals": [], "reviewerApprovals": []}
    server.comments[(CR, 2)] = [comment("r2p11"), comment("r2p12", author="someone", parent="r2p11")]
    threads, stops = await make(server, clock, tmp_path).followups("bot1", _follow())
    assert [t.id for t in threads] == [f"crux:{CR}@2~1"] and stops == {}


async def test_a_stop_carries_the_revision_it_was_seen_at(server, clock, tmp_path):
    server.add_change(CR, 3, merged=True)             # the Bot follows revision 2
    _threads, stops = await make(server, clock, tmp_path).followups("bot1", _follow(rev=2))
    assert stops == {f"crux:{CR}": {"why": "merged", "revision": 3}}


async def test_one_change_that_cannot_be_read_leaves_the_others_followed(server, clock, tmp_path):
    other = "CR-100000002"
    server.add_change(CR, 2)
    server.add_change(other, 2)
    server.broken = {other}
    server.comments[(CR, 2)] = [comment("r2p11"), comment("r2p12", author="someone", parent="r2p11")]
    follow = {**_follow(), f"crux:{other}": {**_follow()[f"crux:{CR}"], "change": other}}
    threads, stops = await make(server, clock, tmp_path).followups("bot1", follow)
    assert [t.id for t in threads] == [f"crux:{CR}@2~1"] and stops == {}
    # a server without the approval read: not approved, followed as before
    server.broken = set()
    server.approval_error = McpToolError("unknown action get-approval-status")
    threads, stops = await make(server, clock, tmp_path).followups("bot1", _follow())
    assert [t.id for t in threads] == [f"crux:{CR}@2~1"] and stops == {}


async def test_a_fixed_comment_has_no_replies_to_follow(server, clock, tmp_path):
    server.add_change(CR, 2)
    server.comments[(CR, 2)] = [{**comment("r2p11"), "fixed": True},
                                comment("r2p12", author="someone", parent="r2p11")]
    assert (await make(server, clock, tmp_path).followups("bot1", _follow()))[0] == []


async def test_an_approval_answer_of_another_shape_keeps_following(server, clock, tmp_path):
    server.add_change(CR, 2)
    server.approval = ["not", "a", "mapping"]
    server.comments[(CR, 2)] = [comment("r2p11"), comment("r2p12", author="someone", parent="r2p11")]
    threads, stops = await make(server, clock, tmp_path).followups("bot1", _follow())
    assert stops == {} and [t.id for t in threads] == [f"crux:{CR}@2~1"]


async def test_outstanding_counts_a_reply_until_a_review_saw_it(server, clock, tmp_path):
    server.add_change(CR, 2, updated=NOW - 5)
    server.queue = page([])
    src = make(server, clock, tmp_path)
    server.comments[(CR, 2)] = [comment("r2p11")]
    assert await src.outstanding("bot1", {}, follow=_follow()) == 0
    server.comments[(CR, 2)].append(comment("r2p12", author="someone", parent="r2p11"))
    assert await src.outstanding("bot1", {}, follow=_follow()) == 1
    assert await src.outstanding("bot1", {}, follow=_follow()) == 1       # no review saw it yet
    seen = _follow(answered=["r2p12"])                                    # a finished review saw it
    assert await src.outstanding("bot1", {}, follow=seen) == 0
    server.comments[(CR, 2)].append(comment("r2p15", author=ALIAS, parent="r2p11"))
    assert await src.outstanding("bot1", {}, follow=seen) == 0            # the person's own reply


async def test_each_bot_counts_by_its_own_wait(server, clock, tmp_path):
    """A Bot that waits longer is still woken when its own wait has passed."""
    server.add_change(CR, 2, updated=NOW - 120)
    server.queue = page([row(CR, 2)])
    src = make(server, clock, tmp_path)
    assert await src.outstanding("bot-default", {}) == 0                  # first sight
    assert await src.outstanding("bot-quick", {}, stable_after_s=90) == 1   # the quick Bot's wait
    assert await src.outstanding("bot-default", {}) == 0                  # not yet the default's
    clock.t += 600
    assert await src.outstanding("bot-default", {}) == 1                  # now the default's
    assert await src.outstanding("bot-quick", {}, stable_after_s=90) == 1   # until its cursor moves
    assert await src.outstanding("bot-quick", {f"crux:{CR}": 2}, stable_after_s=90) == 0


async def test_a_smaller_stable_after_s_reviews_sooner(server, clock, tmp_path):
    server.add_change(CR, 2, updated=NOW - 120)
    server.queue = page([row(CR, 2)])
    src = make(server, clock, tmp_path)
    assert await src.outstanding("bot-default", {}) == 0     # first sight
    assert await src.outstanding("bot-default", {}) == 0     # 2 minutes old: not stable by the default
    assert await src.outstanding("bot-quick", {}, stable_after_s=60) == 1
    # pending of a Bot that waits 60 s gets it; one on the default does not
    assert (await src.pending("bot-default", {}))[0] == []
    threads, _ = await src.pending("bot-quick", {}, stable_after_s=60)
    assert [t.id for t in threads] == [f"crux:{CR}@2"]


# -- GitHub ---------------------------------------------------------------------

async def test_github_writes_comments_json_and_cannot_resolve(tmp_path, monkeypatch):
    from tests.test_bots_review_github import REPO, World, _fetch_world, _source, _thread
    world, extra = _fetch_world()
    world.reviews = [{"id": 7, "state": "COMMENTED", "user": {"login": "me", "id": 1}},
                     {"id": 8, "state": "PENDING", "user": {"login": "me", "id": 1}}]
    listed = [{"id": 101, "pull_request_review_id": 7, "path": "src/x.py", "line": 3,
               "body": "the Bot's comment", "user": {"login": "me"}},
              {"id": 102, "pull_request_review_id": 9, "in_reply_to_id": 101, "path": "src/x.py",
               "line": 3, "body": "the author's reply", "user": {"login": "ana"}},
              {"id": 103, "pull_request_review_id": 8, "path": "src/x.py", "line": 4,
               "body": "a pending draft", "user": {"login": "me"}}]
    gh = world.fake({**extra, ("GET", f"repos/{REPO}/pulls/8/comments"): lambda body: listed})
    into = tmp_path / "review"
    written = await _source(gh, tmp_path).fetch(_thread(), into)
    assert "comments.json" in written
    rows = json.loads((into / "comments.json").read_text())
    assert [(r["ref"], r["parentRef"], r["published"]) for r in rows] == [
        ("review:7/comment:101", None, True), ("review:9/comment:102", "review:7/comment:101", True),
        ("review:8/comment:103", None, False)]
    assert rows[0]["location"] == f"{REPO}:src/x.py::3::3:"
    from core.bots import review
    assert [c["ref"] for c in review.own_comments(into, ["review:7/comment:101", "review:8/comment:103"])] \
        == ["review:7/comment:101"]
    src = _source(gh, tmp_path)
    assert not hasattr(src, "resolve_comments") and not hasattr(src, "followups")
    monkeypatch.setattr(inputs, "_REVIEW_SOURCES", {"github": src})
    thread = _thread()
    assert inputs.REVIEW_SOURCES.can_resolve(thread) is False
    got = await inputs.REVIEW_SOURCES.resolve_comments(thread, ["review:7/comment:101"])
    assert got["review:7/comment:101"].startswith("not supported")
    assert World is not None


async def test_github_comments_that_cannot_be_read_leave_the_review_going(tmp_path):
    from tests.test_bots_review_github import _fetch_world, _source, _thread
    world, extra = _fetch_world()
    into = tmp_path / "review"
    written = await _source(world.fake(extra), tmp_path).fetch(_thread(), into)
    assert "comments.json" not in written
    meta = json.loads((into / "change.json").read_text())
    assert {"path": "comments.json", "why": "the pull request's review comments could not be read"} in meta["skipped"]


async def test_github_pending_takes_stable_after_s(tmp_path):
    from tests.test_bots_review_github import T0, Clock as GhClock, World, _source
    world = World()
    world.merged_hits, world.reviewed_merged_hits = [], []
    clock = GhClock()
    src = _source(world.fake(), tmp_path, clock)
    assert (await src.pending("bot-1", {}))[0] == []          # first sight of the head
    clock.at = T0 + timedelta(minutes=2)
    assert (await src.pending("bot-1", {}))[0] == []          # not stable by the default
    threads, _ = await src.pending("bot-1", {}, stable_after_s=60)
    assert [t.id for t in threads] == ["github:acme/widgets#8@1"]


async def test_github_outstanding_counts_by_each_bots_wait(tmp_path):
    from tests.test_bots_review_github import T0, Clock as GhClock, World, _source
    world = World()
    world.merged_hits, world.reviewed_merged_hits = [], []
    clock = GhClock()
    src = _source(world.fake(), tmp_path, clock)
    assert await src.outstanding("bot-1", {}) == 0                        # first sight
    clock.at = T0 + timedelta(minutes=2)
    assert await src.outstanding("bot-1", {}, stable_after_s=60) == 1    # the quick Bot's wait
    assert await src.outstanding("bot-1", {}) == 0                        # not yet the default's
    clock.at = T0 + timedelta(minutes=11)
    assert await src.outstanding("bot-1", {}) == 1                        # the default's own wait passed
    assert await src.outstanding("bot-1", {}, stable_after_s=60) == 1    # until the cursor moves
    assert await src.outstanding("bot-1", {"github:acme/widgets#8": 1}) == 0
