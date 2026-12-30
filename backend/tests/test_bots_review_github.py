"""The GitHub code-review source (design docs/design/2026-12-08-bots-review.md §3.1, §3.7, §4,
§8) over a faked ``gh``: discovery and stability, the fetch layout, drafts as one pending
review, the pending-review exactness check before publishing, no path to any event but
COMMENT, the public flag."""
from __future__ import annotations

import base64
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from bot_plugins.review import sources as review_inputs
from bot_plugins.review.sources import ReviewComment
from core.bots.inputs import BotThread
from bot_plugins.review.review_sources import github as gh_review
from bot_plugins.review.review_sources.github import GitHubReviewSource, RevisionMoved
from core.messages.sources.base import SendFailed, SourceAuthError
from core.messages.sources.common import RateLimited, ReadToolRefused, SourceUnavailable
from tests.bots_fixtures import lists_read_anew  # noqa: F401 — every test here
from tests.inbox_source_fakes import FakeGh

API = "https://api.github.com"
REPO = "acme/widgets"
SHA1, SHA2, BASE = "a" * 40, "b" * 40, "c" * 40
T0 = datetime(2026, 12, 8, 10, 0, tzinfo=timezone.utc)
ME = {"login": "octo-person", "id": 4242}


def _pr(number, sha, *, merged=False, private=False, updated="2026-12-08T09:50:00Z", merged_at=None,
        title="Fix the build", body="", base_ref="main"):
    base = {"sha": BASE, "ref": base_ref,
            "repo": {"private": private, "default_branch": "main"} if private is not None else {}}
    return {"number": number, "state": "closed" if merged else "open", "merged": merged,
            "merged_at": merged_at or ("2026-12-08T09:55:00Z" if merged else None), "updated_at": updated,
            "title": title, "body": body, "html_url": f"https://github.com/{REPO}/pull/{number}",
            "user": {"login": "ana"}, "head": {"sha": sha}, "base": base}


def _hit(number, repo=REPO):
    return {"number": number, "repository_url": f"{API}/repos/{repo}", "pull_request": {"url": "x"}}


class World:
    """What the faked GitHub holds; routes read it on every call."""

    def __init__(self):
        self.open_hits = [_hit(8), _hit(9, "other/repo")]
        self.reviewed_open_hits = []
        self.merged_hits = [_hit(10)]
        self.reviewed_merged_hits = []
        self.reverse_listing = False
        self.prs = {8: _pr(8, SHA1), 10: _pr(10, SHA1, merged=True), 9: _pr(9, SHA1)}
        self.files = [{"filename": "src/x.py", "status": "modified", "sha": "d" * 40,
                       "patch": "@@ -1,3 +1,4 @@\n a\n+b\n c\n d", "additions": 1, "deletions": 0}]
        self.reviews = []          # what GET .../pulls/8/reviews lists
        self.reviews10 = []        # what GET .../pulls/10/reviews lists
        self.review_comments = {}  # review id -> comments
        self.next_id = 500

    def fake(self, extra=None):
        def pull(n):
            return lambda body: self.prs[n]

        def create_review(body):
            rid = self.next_id
            self.next_id += 1
            comments = [{"id": 900 + i, "path": c["path"], "line": c["line"], "body": c["body"]}
                        for i, c in enumerate(body["comments"])]
            if self.reverse_listing:
                for c, other in zip(comments, reversed([dict(c) for c in comments])):
                    c.update(path=other["path"], line=other["line"], body=other["body"])
            self.review_comments[rid] = comments
            review = {"id": rid, "state": "PENDING", "user": dict(ME), "body": body.get("body", "")}
            self.reviews.append(review)
            return review

        routes = {
            ("GET", "user"): dict(ME),
            ("GET", "search/issues?q=is:pr%20is:open%20review-requested"): lambda body: {"items": self.open_hits},
            ("GET", "search/issues?q=is:pr%20is:open%20reviewed-by"): lambda body: {"items": self.reviewed_open_hits},
            ("GET", "search/issues?q=is:pr%20is:merged%20review-requested"): lambda body: {"items": self.merged_hits},
            ("GET", "search/issues?q=is:pr%20is:merged%20reviewed-by"):
                lambda body: {"items": self.reviewed_merged_hits},
            ("GET", f"repos/{REPO}/pulls/10/reviews"): lambda body: self.reviews10,
            ("GET", f"repos/{REPO}/pulls/8/files"): lambda body: self.files,
            ("GET", f"repos/{REPO}/pulls/10/files"): lambda body: self.files,
            ("GET", f"repos/{REPO}/pulls/8/reviews/"): lambda body: self._comments_of(body),
            ("GET", f"repos/{REPO}/pulls/8/reviews"): lambda body: self.reviews,
            ("POST", f"repos/{REPO}/pulls/8/reviews"): create_review,
            ("GET", f"repos/{REPO}/pulls/8"): pull(8),
            ("GET", f"repos/{REPO}/pulls/10"): pull(10),
            ("GET", "repos/other/repo/pulls/9"): pull(9),
        }
        routes.update(extra or {})
        gh = FakeGh(sorted(((m, p, v) for (m, p), v in routes.items()), key=lambda r: -len(r[1])))
        world = self

        class _Routed(FakeGh):
            async def __call__(self, argv, stdin, timeout):
                world.last_path = argv[argv.index("-H") + 2]
                return await gh(argv, stdin, timeout)

        routed = _Routed([])
        routed.calls = gh.calls
        return routed

    def _comments_of(self, body):
        rid = int(self.last_path.split("/reviews/")[1].split("/")[0])
        return self.review_comments.get(rid, [])


class Clock:
    def __init__(self):
        self.at = T0

    def __call__(self):
        return self.at


def _source(gh, tmp_path, clock=None, hostname="", scope=frozenset({REPO})):
    return GitHubReviewSource({"hostname": hostname} if hostname else {}, runner=gh,
                              scope=lambda bot_id: scope, state_path=tmp_path / "state.json",
                              now=clock or Clock())


def _paths(gh, method="GET"):
    return [c["path"] for c in gh.calls if c["method"] == method]


# -- discovery and stability ---------------------------------------------------------


async def test_discovery_filters_by_accepted_repos_and_reviews_only_stable_heads(tmp_path):
    world = World()
    world.prs[8] = _pr(8, SHA1, updated="2026-12-08T10:00:00Z")
    gh = world.fake()
    clock = Clock()
    src = _source(gh, tmp_path, clock)

    threads, cursor = await src.pending("bot-1", {})
    # the merged one is stable at once; the open one was only just pushed
    assert [t.id for t in threads] == ["github:acme/widgets#10@1"]
    assert cursor == {}
    t = threads[0]
    assert t.input == "code_review" and t.ref["sha"] == SHA1 and t.ref["revision"] == 1
    assert t.ref["source"] == "github" and t.ref["change"] == "acme/widgets#10" and t.ref["packages"] == [REPO]
    assert t.facts == {"author": "ana", "status": "merged", "files": ["acme/widgets:src/x.py"], "source": "github",
                       "made_at": "2026-12-08T09:50:00+00:00"}
    # a repository the person did not accept is never even read
    assert not any(p.startswith("repos/other/repo") for p in _paths(gh))

    clock.at = T0 + timedelta(minutes=11)
    threads, _ = await src.pending("bot-1", {"github:acme/widgets#10": 1})
    assert [t.id for t in threads] == ["github:acme/widgets#8@1"]

    # a new head is a new revision, reviewed only after it held for 10 minutes
    world.prs[8] = _pr(8, SHA2, updated="2026-12-08T10:12:00Z")
    clock.at = T0 + timedelta(minutes=12)
    done = {"github:acme/widgets#10": 1, "github:acme/widgets#8": 1}
    assert (await src.pending("bot-1", done))[0] == []
    clock.at = T0 + timedelta(minutes=23)
    threads, _ = await src.pending("bot-1", done)
    assert [(t.id, t.ref["sha"]) for t in threads] == [("github:acme/widgets#8@2", SHA2)]
    # the same head keeps its number
    threads, _ = await src.pending("bot-1", {"github:acme/widgets#10": 1})
    assert [t.id for t in threads] == ["github:acme/widgets#8@2"]
    assert (await src.pending("bot-1", {**done, "github:acme/widgets#8": 2}))[0] == []


async def test_outstanding_counts_each_stable_head_until_the_cursor_is_past_it(tmp_path):
    world = World()
    world.merged_hits = []
    world.prs[8] = _pr(8, SHA1, updated="2026-12-08T09:55:00Z")
    clock = Clock()
    src = _source(world.fake(), tmp_path, clock)
    assert await src.outstanding("bot-1", {}) == 0           # pushed five minutes ago at the latest
    assert src.next_look("bot-1") == 300
    world.prs[8]["updated_at"] = "2026-12-08T10:04:00Z"      # a comment: no new head
    clock.at = T0 + timedelta(minutes=5)
    assert await src.outstanding("bot-1", {}) == 1
    assert await src.outstanding("bot-1", {}) == 1           # no wake handled it yet: still
    assert await src.outstanding("bot-1", {"github:acme/widgets#8": 1}) == 0
    world.prs[8] = _pr(8, SHA2, updated="2026-12-08T10:05:00Z")
    assert await src.outstanding("bot-1", {"github:acme/widgets#8": 1}) == 0   # new head, not stable
    clock.at = T0 + timedelta(minutes=21)
    assert await src.outstanding("bot-1", {"github:acme/widgets#8": 1}) == 1


async def test_first_run_looks_back_24_hours_only(tmp_path):
    world = World()
    world.open_hits = []
    world.prs[10] = _pr(10, SHA1, merged=True, merged_at="2026-12-06T09:00:00Z")
    assert (await _source(world.fake(), tmp_path / "old").pending("bot-1", None))[0] == []
    world.prs[10] = _pr(10, SHA1, merged=True, merged_at="2026-12-08T09:00:00Z")
    threads, _ = await _source(world.fake(), tmp_path / "recent").pending("bot-1", None)
    assert [t.id for t in threads] == ["github:acme/widgets#10@1"]


async def test_a_lost_read_state_numbers_a_new_head_above_the_cursor(tmp_path):
    world = World()
    world.open_hits = []
    src = _source(world.fake(), tmp_path)
    threads, _ = await src.pending("bot-1", {"github:acme/widgets#10": 5})
    assert [t.id for t in threads] == ["github:acme/widgets#10@6"]


async def test_an_unrecognised_queue_raises_instead_of_reading_as_nothing_new(tmp_path):
    world = World()
    gh = world.fake({("GET", "search/issues?q=is:pr%20is:open%20review-requested"): {"message": "something else"}})
    with pytest.raises(SourceUnavailable):
        await _source(gh, tmp_path).outstanding("bot-1", {})


@pytest.mark.parametrize("hostname,fix", [("", "gh auth login"),
                                          ("ghe.example.com", "gh auth login --hostname ghe.example.com")])
async def test_expired_login_raises_source_auth_error_with_the_fix(tmp_path, hostname, fix):
    gh = FakeGh([("GET", "search/issues", (1, "gh: Bad credentials (HTTP 401)"))])
    with pytest.raises(SourceAuthError) as err:
        await _source(gh, tmp_path, hostname=hostname).outstanding("bot-1", {})
    assert err.value.fix == fix
    assert all(("--hostname" in c["argv"]) == bool(hostname) for c in gh.calls)


# -- fetch -----------------------------------------------------------------------------


def _b64(text):
    return {"encoding": "base64", "content": base64.b64encode(text.encode()).decode(), "size": len(text)}


def _fetch_world():
    world = World()
    world.prs[8] = _pr(8, SHA1, title="Fix #12 for ABC-34",
                       body="see https://evil.example/x and #99, also other/repo#3")
    world.files = [
        {"filename": "src/x.py", "status": "modified", "sha": "1" * 40, "patch": "@@ -1 +1 @@\n-a\n+b"},
        {"filename": "docs/new.md", "status": "added", "sha": "2" * 40, "patch": "@@ -0,0 +1 @@\n+hi"},
        {"filename": "old.txt", "status": "removed", "sha": "3" * 40, "patch": "@@ -1 +0,0 @@\n-x"},
        {"filename": "../evil", "status": "added", "sha": "4" * 40, "patch": "@@ -0,0 +1 @@\n+e"},
        {"filename": "img.png", "status": "added", "sha": "5" * 40},
    ]
    extra = {
        ("GET", f"repos/{REPO}/git/blobs/{'1' * 40}"): _b64("b\n"),
        ("GET", f"repos/{REPO}/git/blobs/{'2' * 40}"): _b64("hi\n"),
        ("GET", f"repos/{REPO}/git/blobs/{'4' * 40}"): _b64("e\n"),
        ("GET", f"repos/{REPO}/git/blobs/{'5' * 40}"): _b64("PNG"),
        ("GET", f"repos/{REPO}/contents/AGENTS.md?ref={BASE}"): {"type": "file", "sha": "6" * 40},
        ("GET", f"repos/{REPO}/git/blobs/{'6' * 40}"): _b64("# Rules\n"),
        ("GET", f"repos/{REPO}/contents/.kiro?ref={BASE}"): [{"name": "steering", "type": "dir", "sha": "7" * 40}],
        ("GET", f"repos/{REPO}/git/trees/{'7' * 40}"): {"tree": [
            {"path": "a.md", "type": "blob", "sha": "8" * 40, "size": 3},
            {"path": "sub", "type": "tree", "sha": "9" * 40},
            {"path": "sub/b.md", "type": "blob", "sha": "e" * 40, "size": 3}]},
        ("GET", f"repos/{REPO}/git/blobs/{'8' * 40}"): _b64("A\n"),
        ("GET", f"repos/{REPO}/git/blobs/{'e' * 40}"): _b64("B\n"),
        ("GET", f"repos/{REPO}/issues/12"): {"title": "Build fails", "state": "open", "body": "It fails.",
                                             "html_url": "https://github.com/acme/widgets/issues/12"},
    }
    return world, extra


def _thread(number=8, sha=SHA1, revision=1, host=""):
    return BotThread(id=f"github:{REPO}#{number}@{revision}", input="code_review", title="t",
                     ref={"source": "github", "change": f"{REPO}#{number}", "revision": revision, "packages": [REPO],
                          "url": "u", "repo": REPO, "number": number, "sha": sha, "host": host})


async def test_fetch_writes_the_section_8_layout_and_follows_no_other_link(tmp_path):
    world, extra = _fetch_world()
    gh = world.fake(extra)
    into = tmp_path / "review"
    written = await _source(gh, tmp_path).fetch(_thread(), into)
    assert written == [
        "diff.patch",
        "files/acme/widgets/src/x.py",
        "files/acme/widgets/docs/new.md",
        "files/acme/widgets/img.png",
        "standards/acme/widgets/AGENTS.md",
        "standards/acme/widgets/.kiro/steering/a.md",
        "standards/acme/widgets/.kiro/steering/sub/b.md",
        "tickets/issue-12.md",
        "change.json",
    ]
    assert (into / "files/acme/widgets/src/x.py").read_text() == "b\n"
    assert (into / "standards/acme/widgets/AGENTS.md").read_text() == "# Rules\n"
    diff = (into / "diff.patch").read_text()
    assert "diff --git a/src/x.py b/src/x.py\n--- a/src/x.py\n+++ b/src/x.py\n@@ -1 +1 @@\n-a\n+b\n" in diff
    assert "--- a/old.txt\n+++ /dev/null" in diff
    assert "Build fails" in (into / "tickets/issue-12.md").read_text()
    meta = json.loads((into / "change.json").read_text())
    assert meta["change"] == "acme/widgets#8" and meta["sha"] == SHA1 and meta["status"] == "open"
    assert meta["tickets_not_read"] == ["ABC-34"]
    assert {"path": "../evil", "why": "a path that cannot be written safely"} in meta["skipped"]
    # nothing escaped the folder, and only these endpoint families were read
    assert not (tmp_path / "evil").exists() and not list(into.rglob("evil"))
    paths = _paths(gh)
    assert not any("issues/99" in p or "other/repo" in p or "evil.example" in p for p in paths)
    assert all(p.startswith((f"repos/{REPO}/pulls/8", f"repos/{REPO}/git/blobs/", f"repos/{REPO}/git/trees/",
                             f"repos/{REPO}/contents/", f"repos/{REPO}/issues/12")) for p in paths)
    assert _paths(gh, "POST") == []


async def test_fetch_refuses_a_pull_request_that_moved_on_while_listing_files(tmp_path):
    world, extra = _fetch_world()
    reads = []

    def pull(body):
        reads.append(1)
        return world.prs[8] if len(reads) == 1 else _pr(8, SHA2)

    gh = world.fake({**extra, ("GET", f"repos/{REPO}/pulls/8"): pull})
    with pytest.raises(RevisionMoved):
        await _source(gh, tmp_path).fetch(_thread(), tmp_path / "review")


# -- drafts ------------------------------------------------------------------------------


COMMENTS = [
    ReviewComment(body="Summary: two findings."),
    ReviewComment(body="Off by one.", file="acme/widgets:src/x.py", line=2, blocking=True),
    ReviewComment(body="Not in the diff.", file="acme/widgets:src/x.py", line=40),
    ReviewComment(body="These lines.", file="acme/widgets:src/x.py", line=1, end_line=3),
]


async def test_post_drafts_writes_one_pending_review_holding_every_comment(tmp_path):
    world = World()
    gh = world.fake()
    refs = await _source(gh, tmp_path).post_drafts(_thread(), COMMENTS)
    posts = [c for c in gh.calls if c["method"] == "POST"]
    assert len(posts) == 1 and posts[0]["path"] == f"repos/{REPO}/pulls/8/reviews"
    body = posts[0]["body"]
    assert "event" not in body and body["commit_id"] == SHA1
    assert body["body"] == "Summary: two findings.\n\n`src/x.py:40`: Not in the diff."
    assert body["comments"] == [
        {"path": "src/x.py", "body": "**Blocking:** Off by one.", "line": 2, "side": "RIGHT"},
        {"path": "src/x.py", "body": "These lines.", "line": 3, "side": "RIGHT", "start_line": 1, "start_side": "RIGHT"},
    ]
    assert refs == ["review:500", "review:500/comment:900", "review:500", "review:500/comment:901"]
    assert "--input" in posts[0]["argv"]


async def test_post_drafts_writes_nothing_when_the_person_has_a_pending_review(tmp_path):
    world = World()
    world.reviews = [{"id": 77, "state": "PENDING", "user": dict(ME), "body": "mine"}]
    gh = world.fake()
    with pytest.raises(SendFailed):
        await _source(gh, tmp_path).post_drafts(_thread(), COMMENTS)
    assert _paths(gh, "POST") == []


async def test_post_drafts_refuses_a_file_the_pull_request_does_not_change(tmp_path):
    world = World()
    gh = world.fake()
    with pytest.raises(SendFailed):
        await _source(gh, tmp_path).post_drafts(_thread(), [ReviewComment(body="x", file="acme/widgets:etc/passwd", line=1)])
    assert _paths(gh, "POST") == []


# -- no APPROVE path ---------------------------------------------------------------------


def _submit_route(world, seen):
    def submit(body):
        seen.append(body)
        return {"id": 500, "state": "COMMENTED"}
    return {("POST", f"repos/{REPO}/pulls/8/reviews/500/events"): submit}


async def test_publish_submits_with_comment_only_when_the_pending_review_is_exactly_the_refs(tmp_path):
    world = World()
    seen = []
    gh = world.fake(_submit_route(world, seen))
    src = _source(gh, tmp_path)
    refs = await src.post_drafts(_thread(), COMMENTS)
    assert await src.publish_drafts(_thread(), refs) == "published"
    assert seen == [{"event": "COMMENT", "body": "Summary: two findings.\n\n`src/x.py:40`: Not in the diff."}]


async def test_publish_does_nothing_when_the_pending_review_holds_a_comment_the_bot_did_not_write(tmp_path):
    world = World()
    seen = []
    src = _source(world.fake(_submit_route(world, seen)), tmp_path)
    refs = await src.post_drafts(_thread(), COMMENTS)
    world.review_comments[500].append({"id": 950, "path": "src/x.py", "line": 1})   # the person's own draft
    result = await src.publish_drafts(_thread(), refs)
    assert result.startswith("not done:") and seen == []
    # one ref missing from what the Bot recorded: not done either
    world.review_comments[500].pop()
    result = await src.publish_drafts(_thread(), refs[:2])
    assert result.startswith("not done:") and seen == []


async def test_publish_reports_a_comment_added_after_the_check_and_an_unreadable_recheck(tmp_path):
    world = World()
    path = ("POST", f"repos/{REPO}/pulls/8/reviews/500/events")

    def submit(_body):
        world.review_comments[500].append({"id": 951, "path": "src/x.py", "line": 1})
        return {"id": 500, "state": "COMMENTED"}
    src = _source(world.fake({path: submit}), tmp_path)
    refs = await src.post_drafts(_thread(), COMMENTS)
    out = await src.publish_drafts(_thread(), refs)
    assert out.startswith("unknown:") and "1 comment(s) the Bot did not write" in out

    world.review_comments[500].pop()
    real, reads = src._review_comments, []

    async def second_read_fails(*a):
        reads.append(a)
        if len(reads) > 1:
            raise SourceUnavailable("no answer")
        return await real(*a)
    src._review_comments = second_read_fails
    world.reviews[0]["state"] = "PENDING"
    out = await src.publish_drafts(_thread(), refs)
    assert out.startswith("unknown:") and "could not be read again" in out


async def test_publish_does_nothing_when_the_persons_pending_review_is_another_one(tmp_path):
    world = World()
    seen = []
    src = _source(world.fake(_submit_route(world, seen)), tmp_path)
    world.reviews = [{"id": 501, "state": "PENDING", "user": dict(ME), "body": ""},
                     {"id": 500, "state": "PENDING", "user": {"login": "someone", "id": 7}, "body": ""}]
    world.review_comments[500] = [{"id": 900}]
    result = await src.publish_drafts(_thread(), ["review:500/comment:900"])
    assert result == "not done: your pending review on this pull request is not the one the Bot wrote"
    assert seen == []


# -- no APPROVE path ---------------------------------------------------------------------


async def test_no_code_path_sends_an_event_other_than_comment(tmp_path):
    gh = FakeGh([("POST", "repos/", {"id": 1, "state": "APPROVED"})])
    src = _source(gh, tmp_path)
    # a review is created without any event, so it stays pending
    for event in ("APPROVE", "REQUEST_CHANGES", "approve", "COMMENT"):
        with src._gate.allow_writes("review_create"), pytest.raises(ValueError):
            await src._api("review_create", f"repos/{REPO}/pulls/8/reviews", method="POST",
                           body={"commit_id": SHA1, "event": event}, write=True)
    # a pending review is submitted only inside publish_drafts, as COMMENT, and only that one
    path = f"repos/{REPO}/pulls/8/reviews/500/events"
    with pytest.raises(ReadToolRefused):
        await src._api("review_submit", path, method="POST", body={"event": "COMMENT"}, write=True)
    with src._gate.allow_writes("review_submit"):
        with pytest.raises(ValueError):
            await src._api("review_submit", path, method="POST", body={"event": "COMMENT"}, write=True)
        token = gh_review._SUBMIT_SCOPE.set(path)
        try:
            for where, event in ((path, "APPROVE"), (path, "REQUEST_CHANGES"), (path, None),
                                 (path.replace("500", "501"), "COMMENT"), (path.replace("/8/", "/9/"), "COMMENT")):
                with pytest.raises(ValueError):
                    await src._api("review_submit", where, method="POST", body={"event": event}, write=True)
        finally:
            gh_review._SUBMIT_SCOPE.reset(token)
    assert gh.calls == []
    # GraphQL is never a write (addPullRequestReview / submitPullRequestReview could approve)
    with pytest.raises(ValueError):
        await src._api("review_threads", "graphql", method="POST",
                       body={"query": "mutation{submitPullRequestReview(input:{event:APPROVE}){clientMutationId}}"})
    assert gh.calls == []
    source = Path(gh_review.__file__).read_text()
    assert "APPROVE" not in source and "REQUEST_CHANGES" not in source


# -- the public flag ------------------------------------------------------------------------


@pytest.mark.parametrize("private,repo_answer,public", [
    (False, None, True),
    (True, None, False),
    (None, {"private": True}, False),      # the pull request did not say: the repository is read
    (None, {"private": False}, True),
    (None, {}, True),                       # nobody says: treated as public
])
async def test_public_is_whether_the_repository_is_public(tmp_path, private, repo_answer, public):
    world = World()
    world.open_hits = []
    world.prs[10] = _pr(10, SHA1, merged=True, private=private)
    extra = {("GET", f"repos/{REPO}"): repo_answer} if repo_answer is not None else {}
    gh = world.fake(extra)
    threads, _ = await _source(gh, tmp_path).pending("bot-1", {})
    assert [t.public for t in threads] == [public]
    assert threads[0].external is public


# -- registration ------------------------------------------------------------------------------


def test_install_registers_the_github_review_source(monkeypatch):
    seen = {}
    monkeypatch.setattr(gh_review, "register_review_source", lambda source, adapter: seen.update({source: adapter}))
    adapter = gh_review.install({"hostname": "ghe.example.com"})
    assert seen == {"github": adapter} and adapter.WORK == "review" and adapter.POLL_EVERY_S == 60
    assert adapter.hostname == "ghe.example.com"
    assert review_inputs.ReviewComment(body="x").file == ""


# -- review round fixes: discovery after a review, the first-run baseline, a lost state -----


async def test_a_pull_request_the_person_reviewed_is_found_again_by_reviewed_by(tmp_path):
    world = World()
    world.open_hits, world.merged_hits = [], []        # no longer review-requested: reviewed
    world.reviewed_open_hits = [_hit(8)]
    world.prs[8] = _pr(8, SHA2, updated="2026-12-08T10:00:00Z")      # pushed after revision 1 was reviewed
    clock = Clock()
    src = _source(world.fake(), tmp_path, clock)
    assert (await src.pending("bot-1", {"github:acme/widgets#8": 1}))[0] == []
    clock.at = T0 + timedelta(minutes=10)
    threads, _ = await src.pending("bot-1", {"github:acme/widgets#8": 1})
    assert [(t.id, t.ref["sha"]) for t in threads] == [("github:acme/widgets#8@2", SHA2)]


async def test_the_first_run_cap_holds_on_later_wakes_until_the_head_changes(tmp_path):
    world = World()
    world.merged_hits = []
    world.prs[8] = _pr(8, SHA1, updated="2026-11-30T09:00:00Z")      # out of the page's window too
    clock = Clock()
    src = _source(world.fake(), tmp_path, clock)
    await src.pending("bot-1", None)                     # first sight: not stable yet
    clock.at = T0 + timedelta(minutes=10)
    assert (await src.pending("bot-1", None))[0] == []   # stable, but older than 24 hours
    clock.at = T0 + timedelta(minutes=11)
    assert (await src.pending("bot-1", {}))[0] == []     # the cursor is a dict now: still skipped
    # another Bot that is past its first run is not held by this Bot's baseline
    assert [t.id for t in (await src.pending("bot-2", {}))[0]] == ["github:acme/widgets#8@1"]
    world.prs[8] = _pr(8, SHA2, updated="2026-12-08T10:22:00Z")
    clock.at = T0 + timedelta(minutes=22)
    assert (await src.pending("bot-1", {}))[0] == []     # the new head is not stable yet
    clock.at = T0 + timedelta(minutes=33)
    assert [t.id for t in (await src.pending("bot-1", {}))[0]] == ["github:acme/widgets#8@2"]


async def test_a_lost_state_does_not_review_a_head_the_person_already_reviewed_again(tmp_path):
    world = World()
    world.open_hits = []
    world.reviews10 = [{"id": 1, "state": "COMMENTED", "commit_id": SHA1, "user": dict(ME)}]
    src = _source(world.fake(), tmp_path)
    assert (await src.pending("bot-1", {"github:acme/widgets#10": 5}))[0] == []
    assert (await src.pending("bot-1", {"github:acme/widgets#10": 5}))[0] == []


# -- review round fixes: drafts -------------------------------------------------------------


async def test_post_drafts_refuses_an_empty_comment(tmp_path):
    world = World()
    gh = world.fake()
    with pytest.raises(SendFailed):
        await _source(gh, tmp_path).post_drafts(_thread(), [ReviewComment(body="ok"), ReviewComment(body="  ")])
    assert _paths(gh, "POST") == []


async def test_post_drafts_removes_its_review_when_github_lists_other_comments(tmp_path):
    world = World()
    world.reverse_listing = True
    deleted = []
    gh = world.fake({("DELETE", f"repos/{REPO}/pulls/8/reviews/"): lambda body: deleted.append(1) or {}})
    with pytest.raises(SendFailed):
        await _source(gh, tmp_path).post_drafts(_thread(), COMMENTS)
    assert _paths(gh, "DELETE") == [f"repos/{REPO}/pulls/8/reviews/500"] and deleted == [1]


async def test_post_drafts_removes_its_review_when_the_comments_cannot_be_read_back(tmp_path):
    world = World()
    gh = world.fake({("GET", f"repos/{REPO}/pulls/8/reviews/"): (1, "gh: Server Error (HTTP 502)"),
                     ("DELETE", f"repos/{REPO}/pulls/8/reviews/"): {}})
    with pytest.raises(SendFailed):
        await _source(gh, tmp_path).post_drafts(_thread(), COMMENTS)
    assert _paths(gh, "DELETE") == [f"repos/{REPO}/pulls/8/reviews/500"]
    # when even the removal fails, the outcome is unknown (not "nothing was posted")
    world2 = World()
    gh2 = world2.fake({("GET", f"repos/{REPO}/pulls/8/reviews/"): (1, "gh: Server Error (HTTP 502)"),
                       ("DELETE", f"repos/{REPO}/pulls/8/reviews/"): (1, "gh: Server Error (HTTP 502)")})
    with pytest.raises(RuntimeError) as err:
        await _source(gh2, tmp_path / "2").post_drafts(_thread(), COMMENTS)
    assert not isinstance(err.value, SendFailed) and "delete it on GitHub" in str(err.value)


async def test_post_drafts_writes_nothing_when_the_head_moved_while_listing_files(tmp_path):
    world = World()
    reads = []

    def pull(body):
        reads.append(1)
        return world.prs[8] if len(reads) == 1 else _pr(8, SHA2)

    gh = world.fake({("GET", f"repos/{REPO}/pulls/8"): pull})
    with pytest.raises(SendFailed):
        await _source(gh, tmp_path).post_drafts(_thread(), COMMENTS)
    assert _paths(gh, "POST") == []


async def test_a_line_after_the_last_hunk_line_is_not_taken_as_in_the_diff(tmp_path):
    world = World()
    world.files = [{"filename": "src/x.py", "status": "modified", "sha": "d" * 40, "patch": "@@ -1 +1 @@\n-a\n+b\n"}]
    gh = world.fake()
    refs = await _source(gh, tmp_path).post_drafts(_thread(), [ReviewComment(body="x", file="src/x.py", line=2)])
    body = [c for c in gh.calls if c["method"] == "POST"][0]["body"]
    assert body["comments"] == [] and body["body"] == "`src/x.py:2`: x" and refs == ["review:500"]


async def test_a_thread_from_another_host_is_refused(tmp_path):
    world = World()
    gh = world.fake()
    src = _source(gh, tmp_path)
    other = _thread(host="ghe.example.com")
    with pytest.raises(SendFailed):
        await src.post_drafts(other, COMMENTS)
    with pytest.raises(ValueError):
        await src.fetch(other, tmp_path / "review")
    assert gh.calls == []
    with pytest.raises(ValueError):
        GitHubReviewSource({"hostname": "--foo"}, runner=gh)


# -- review round fixes: what fetch trusts --------------------------------------------------------


async def test_standards_come_from_the_default_branch_when_the_pull_request_targets_another(tmp_path):
    world, extra = _fetch_world()
    world.prs[8] = _pr(8, SHA1, base_ref="author-branch")
    extra[("GET", f"repos/{REPO}/contents/AGENTS.md?ref=main")] = {"type": "file", "sha": "f" * 40}
    extra[("GET", f"repos/{REPO}/git/blobs/{'f' * 40}")] = _b64("# Main rules\n")
    gh = world.fake(extra)
    into = tmp_path / "review"
    await _source(gh, tmp_path).fetch(_thread(), into)
    assert (into / "standards/acme/widgets/AGENTS.md").read_text() == "# Main rules\n"
    assert not any(f"ref={BASE}" in p for p in _paths(gh))
    assert json.loads((into / "change.json").read_text())["standards_ref"] == "main"


async def test_a_file_name_with_control_characters_stays_out_of_the_diff_and_the_facts(tmp_path):
    world, extra = _fetch_world()
    forged = "a\n+++ b/README.md\n@@ -1 +1 @@"
    world.files.append({"filename": forged, "status": "added", "sha": "4" * 40, "patch": "@@ -0,0 +1 @@\n+e"})
    world.open_hits = []
    gh = world.fake(extra)
    into = tmp_path / "review"
    await _source(gh, tmp_path).fetch(_thread(), into)
    assert "+++ b/README.md" not in (into / "diff.patch").read_text()
    assert {"path": forged, "why": "a path that cannot be written safely"} in \
        json.loads((into / "change.json").read_text())["skipped"]
    threads, _ = await _source(gh, tmp_path / "s").pending("bot-1", {})
    assert all("README" not in f for t in threads for f in t.facts["files"])
    assert threads and "acme/widgets:src/x.py" in threads[0].facts["files"]


async def test_an_unsafe_steering_path_is_skipped_and_put_never_writes_outside(tmp_path):
    world, extra = _fetch_world()
    extra[("GET", f"repos/{REPO}/git/trees/{'7' * 40}")] = {"tree": [
        {"path": "../../../x.md", "type": "blob", "sha": "8" * 40, "size": 3}]}
    into = tmp_path / "review"
    await _source(world.fake(extra), tmp_path).fetch(_thread(), into)
    assert not (tmp_path / "x.md").exists() and not list(tmp_path.rglob("x.md"))
    with pytest.raises(ValueError):
        GitHubReviewSource._put(into, "../x", b"x", [])
    assert not (tmp_path / "x").exists()


# -- review round fixes: GraphQL ----------------------------------------------------------------


async def test_graphql_is_only_the_constant_threads_read_and_it_pages(tmp_path):
    pages = [
        {"data": {"repository": {"pullRequest": {"reviewThreads": {
            "pageInfo": {"hasNextPage": True, "endCursor": "c1"},
            "nodes": [{"isResolved": True, "comments": {"nodes": [{"databaseId": 900}]}}]}}}}},
        {"data": {"repository": {"pullRequest": {"reviewThreads": {
            "pageInfo": {"hasNextPage": False, "endCursor": None},
            "nodes": [{"isResolved": False, "comments": {"nodes": [{"databaseId": 901}]}}]}}}}},
    ]
    gh = FakeGh([("POST", "graphql", lambda body: pages.pop(0)),
                 ("GET", f"repos/{REPO}/pulls/8/comments", []),
                 ("GET", f"repos/{REPO}/pulls/8/reviews", [{"id": 500, "state": "COMMENTED", "body": "Summary"}])])
    src = _source(gh, tmp_path)
    got = await src.comment_details(_thread(), ["review:500", "review:500/comment:900", "review:500/comment:901"])
    assert {r: d["fixed"] for r, d in got.items()} == \
        {"review:500": None, "review:500/comment:900": True, "review:500/comment:901": False}
    assert got["review:500"] == {"fixed": None, "published": None, "content": "Summary", "location": "TOP", "replies": []}
    graphql = [c for c in gh.calls if c["path"] == "graphql"]
    assert [c["body"]["variables"]["after"] for c in graphql] == [None, "c1"]
    gh.calls[:] = graphql
    # a document that starts as a query but holds a mutation is refused before gh runs
    sneaky = "query A{viewer{login}} mutation M{addPullRequestReview(input:{}){clientMutationId}}"
    with pytest.raises(ValueError):
        await src._api("review_threads", "graphql", method="POST", body={"query": sneaky, "variables": {}})
    assert len(gh.calls) == 2


async def test_the_first_run_cap_also_holds_for_an_open_head_not_yet_stable_on_that_wake(tmp_path):
    world = World()
    world.prs[8] = _pr(8, SHA1, updated="2026-12-01T09:00:00Z")       # untouched for a week
    world.prs[10] = _pr(10, SHA1, merged=True, merged_at="2026-12-08T09:00:00Z")
    clock = Clock()
    src = _source(world.fake(), tmp_path, clock)
    threads, _ = await src.pending("bot-1", None)        # the merged one is chosen, the cursor moves on
    assert [t.id for t in threads] == ["github:acme/widgets#10@1"]
    clock.at = T0 + timedelta(minutes=11)
    assert (await src.pending("bot-1", {"github:acme/widgets#10": 1}))[0] == []


async def test_a_renamed_file_whose_old_name_has_control_characters_stays_out_of_the_diff(tmp_path):
    world, extra = _fetch_world()
    forged = "a\n+++ b/README.md\n@@ -1 +1 @@"
    world.files.append({"filename": "src/y.py", "previous_filename": forged, "status": "renamed",
                        "sha": "4" * 40, "patch": "@@ -1 +1 @@\n-e\n+f"})
    into = tmp_path / "review"
    await _source(world.fake(extra), tmp_path).fetch(_thread(), into)
    diff = (into / "diff.patch").read_text()
    assert "+++ b/README.md" not in diff and "b/src/y.py" not in diff
    assert {"path": "src/y.py", "why": "a path that cannot be written safely"} in \
        json.loads((into / "change.json").read_text())["skipped"]
    world.open_hits = []
    threads, _ = await _source(world.fake(extra), tmp_path / "s").pending("bot-1", {})
    assert threads and all("y.py" not in f for t in threads for f in t.facts["files"])


async def test_a_head_pushed_back_is_new_work_and_the_page_numbers_it_alike(tmp_path):
    world = World()
    world.merged_hits = []
    clock = Clock()
    src = _source(world.fake(), tmp_path, clock)
    key, done, last = "github:acme/widgets#8", {}, None
    for n, sha in enumerate((SHA1, SHA2, SHA1), start=1):        # the third is the first again
        clock.at += timedelta(hours=1)
        world.prs[8] = _pr(8, sha, updated=clock.at.isoformat())
        assert await src.outstanding("bot-1", done) == 0
        clock.at += timedelta(minutes=10)
        (thread,), _ = await src.pending("bot-1", done)
        assert (thread.ref["revision"], thread.ref["sha"]) == (n, sha)
        assert (await src.change_state(BotThread(id="g", input="code_review", ref={**thread.ref, "revision": n})))["revision"] == n
        if done:        # as the page asks: by the review before
            assert (await src.change_state(BotThread(id="g", input="code_review", ref=last)))["revision"] == n
        last, done = thread.ref, {key: n}
    assert await src.outstanding("bot-1", done) == 0


@pytest.mark.parametrize("ref, revs, seen, head, number", [
    ({"revision": 1}, {SHA1: 1}, SHA1, SHA2, 2),                  # never reviewed: a new head is the next one
    ({"revision": 1}, {SHA1: 1, SHA2: 2}, SHA2, SHA2, 2),
    ({"revision": 1}, {SHA1: 1, SHA2: 2, "3" * 40: 3}, "3" * 40, SHA2, 4),      # pushed back, not looked at yet
    ({"revision": 1, "sha": SHA1}, {SHA1: 1, SHA2: 2, "3" * 40: 3}, "3" * 40, SHA2, 4),
    ({"revision": 5, "sha": SHA1}, {SHA2: 5}, SHA2, SHA2, 6),     # a lost read state: never the reviewed one's number
    ({}, None, "", SHA2, 0),
])
def test_the_page_numbers_a_head_as_the_next_wake_will(ref, revs, seen, head, number):
    assert GitHubReviewSource._revision_now(revs and {"revs": revs, "head": seen}, head, ref) == number


async def test_an_open_one_the_person_approved_before_the_first_run_stays_unreviewed(tmp_path):
    world = World()
    world.merged_hits = []
    world.prs[8] = _pr(8, SHA1, updated="2026-12-05T09:00:00Z")
    world.reviews = [{"id": 1, "state": "APPROVED", "user": dict(ME)}]
    clock = Clock()
    src = _source(world.fake(), tmp_path, clock)
    assert (await src.pending("bot-1", None))[0] == []
    clock.at = T0 + timedelta(hours=1)
    assert (await src.pending("bot-1", {}))[0] == []
    world.prs[8] = _pr(8, SHA1, merged=True, updated="2026-12-08T11:00:00Z", merged_at="2026-12-08T11:00:00Z")
    assert (await src.pending("bot-1", {}))[0] == [], "nor once it is merged"


async def test_a_closed_one_the_search_still_lists_wakes_nobody(tmp_path):
    world = World()
    world.open_hits, world.merged_hits = [{**_hit(8), "updated_at": "2026-12-08T09:50:00Z"}], []
    src = _source(world.fake(), tmp_path)
    assert await src.outstanding("bot-1", {}) == 1
    world.prs[8] = {**_pr(8, SHA1), "state": "closed"}
    assert (await src.pending("bot-1", {}))[0] == []
    assert await src.outstanding("bot-1", {}) == 0


async def test_a_scan_cut_short_keeps_what_it_learned(tmp_path):
    world = World()
    world.open_hits, world.merged_hits = [_hit(8), _hit(9)], []
    src = _source(world.fake({("GET", f"repos/{REPO}/pulls/9"): (1, "gh: too many requests (HTTP 429)")}), tmp_path)
    with pytest.raises(RateLimited):
        await src.outstanding("bot-1", {})
    assert json.loads((tmp_path / "state.json").read_text())["prs"]["acme/widgets#8"]["head"] == SHA1


async def test_the_first_run_window_is_measured_from_the_bots_first_wake(tmp_path):
    world = World()
    world.open_hits, world.merged_hits = [], []
    world.prs[10] = _pr(10, SHA1, merged=True, merged_at="2026-12-08T08:00:00Z")     # 2 hours before the first wake
    clock = Clock()
    src = _source(world.fake(), tmp_path, clock)
    assert (await src.pending("bot-1", None))[0] == []
    world.merged_hits = [_hit(10)]
    clock.at = T0 + timedelta(hours=23)                               # the next wake, cursor still None
    assert [t.id for t in (await src.pending("bot-1", None))[0]] == ["github:acme/widgets#10@1"]


async def test_a_cursor_back_at_none_starts_a_new_first_run_window(tmp_path):
    world = World()
    world.open_hits, world.merged_hits = [], []
    world.prs[10] = _pr(10, SHA1, merged=True, merged_at="2026-12-09T10:00:00Z")     # a day after the first wake
    clock = Clock()
    src = _source(world.fake(), tmp_path, clock)
    await src.pending("bot-1", None)
    clock.at = T0 + timedelta(hours=1)
    await src.pending("bot-1", {})                                    # the first run is over
    clock.at = T0 + timedelta(days=7)                                 # the cursor is reset
    world.merged_hits = [_hit(10)]
    assert (await src.pending("bot-1", None))[0] == []                # six days old: not reviewed


async def test_a_malformed_first_run_record_does_not_stop_every_wake(tmp_path):
    (tmp_path / "state.json").write_text(json.dumps({"prs": {}, "first_run": []}))
    world = World()
    world.open_hits = []
    threads, _ = await _source(world.fake(), tmp_path).pending("bot-1", None)
    assert [t.id for t in threads] == ["github:acme/widgets#10@1"]
    assert isinstance(json.loads((tmp_path / "state.json").read_text())["first_run"], dict)


async def test_comment_details_gives_each_inline_comment_its_body_place_and_replies(tmp_path):
    """An inline comment: its thread's resolved flag, its body, its place and the replies
    under it (``in_reply_to_id``), oldest first, each text capped; the review's body has no
    thread; a ref the pull request does not list gets no entry."""
    from bot_plugins.review.sources import REPLY_MAX
    threads = {"data": {"repository": {"pullRequest": {"reviewThreads": {
        "pageInfo": {"hasNextPage": False, "endCursor": None},
        "nodes": [{"isResolved": False, "comments": {"nodes": [{"databaseId": 900}, {"databaseId": 902}]}}]}}}}}
    listed = [
        {"id": 900, "pull_request_review_id": 500, "path": "src/x.py", "line": 7, "start_line": 5,
         "body": "**Blocking:** Unbounded cache\nIt never evicts.", "user": {"login": "octo-person"},
         "created_at": "2026-12-08T09:00:00Z"},
        {"id": 902, "pull_request_review_id": 501, "in_reply_to_id": 900, "body": "Done now.",
         "user": {"login": "dana"}, "created_at": "2026-12-08T11:00:00Z"},
        {"id": 903, "pull_request_review_id": 501, "in_reply_to_id": 900, "body": "y" * 700,
         "user": {"login": "erin"}, "created_at": "2026-12-08T10:00:00Z"},
        {"id": 901, "pull_request_review_id": 500, "path": "src/y.py", "line": 2, "body": "Rename it.",
         "user": {"login": "octo-person"}, "created_at": "2026-12-08T09:00:00Z"},
        {"id": 904, "pull_request_review_id": 501, "in_reply_to_id": 901, "body": "Renamed.",
         "user": {"login": "dana"}, "created_at": "2026-12-08T12:00:00Z"},
    ]
    gh = FakeGh([("POST", "graphql", threads), ("GET", f"repos/{REPO}/pulls/8/comments", listed)])
    src = _source(gh, tmp_path)
    got = await src.comment_details(_thread(), ["review:500/comment:900", "review:500/comment:999",
                                                "review:500/comment:901"])
    assert list(got) == ["review:500/comment:900", "review:500/comment:901"]
    assert got["review:500/comment:901"]["replies"] == [{"author": "dana", "text": "Renamed."}]
    assert got["review:500/comment:901"]["fixed"] is None, "no thread lists it: no state"
    assert got["review:500/comment:901"]["location"] == f"{REPO}:src/y.py::2::2:"
    assert got["review:500/comment:900"] == {
        "fixed": False, "published": True, "content": "**Blocking:** Unbounded cache\nIt never evicts.",
        "location": f"{REPO}:src/x.py::5::7:",
        "replies": [{"author": "erin", "text": "y" * REPLY_MAX}, {"author": "dana", "text": "Done now."}]}
    # no body ref asked: the reviews are not read
    assert {c["path"].split("?")[0] for c in gh.calls} == {"graphql", f"repos/{REPO}/pulls/8/comments"}


async def test_comment_details_for_the_states_only_makes_the_threads_read_and_reuses_the_lists(tmp_path):
    """The measures ask with ``text=False``: only the review-threads read, a body ref gets
    no state. A pull request asked again within ``LISTS_REUSE_S`` (the table asks once per
    revision the Bot reviewed) reads its lists once."""
    threads = {"data": {"repository": {"pullRequest": {"reviewThreads": {
        "pageInfo": {"hasNextPage": False, "endCursor": None},
        "nodes": [{"isResolved": True, "comments": {"nodes": [{"databaseId": 900}]}}]}}}}}
    gh = FakeGh([("POST", "graphql", threads),
                 ("GET", f"repos/{REPO}/pulls/8/comments", [{"id": 900, "body": "x", "path": "a.py", "line": 1}]),
                 ("GET", f"repos/{REPO}/pulls/8/reviews", [{"id": 500, "body": "Summary"}])])
    src = _source(gh, tmp_path)
    refs = ["review:500", "review:500/comment:900"]
    got = await src.comment_details(_thread(), refs, text=False)
    assert got == {"review:500/comment:900": {"fixed": True, "published": True, "content": "",
                                                "location": None, "replies": []}}
    assert [c["path"] for c in gh.calls] == ["graphql"]
    await src.comment_details(_thread(), refs)
    await src.comment_details(_thread(revision=2), refs)
    assert sorted(c["path"].split("?")[0] for c in gh.calls) == \
        sorted(["graphql", f"repos/{REPO}/pulls/8/comments", f"repos/{REPO}/pulls/8/reviews"])
    # a comment the kept lists do not hold (written since): read again at once
    n = len(gh.calls)
    await src.comment_details(_thread(), ["review:500/comment:901"])
    assert {c["path"].split("?")[0] for c in gh.calls[n:]} == {"graphql", f"repos/{REPO}/pulls/8/comments"}
    # past the reuse window: read again
    src._lists = {k: (t - gh_review.LISTS_REUSE_S - 1, v) for k, (t, v) in src._lists.items()}
    n = len(gh.calls)
    await src.comment_details(_thread(), refs, text=False)
    assert [c["path"] for c in gh.calls[n:]] == ["graphql"]


async def test_comment_details_says_which_comments_are_still_drafts(tmp_path):
    """A comment of the person's pending review is a draft: the one threads read says so."""
    threads = {"data": {"repository": {"pullRequest": {"reviewThreads": {
        "pageInfo": {"hasNextPage": False, "endCursor": None},
        "nodes": [{"isResolved": True, "comments": {"nodes": [{"databaseId": 900, "state": "SUBMITTED"}]}},
                  {"isResolved": False, "comments": {"nodes": [{"databaseId": 901, "state": "PENDING"}]}}]}}}}}
    gh = FakeGh([("POST", "graphql", threads)])
    got = await _source(gh, tmp_path).comment_details(
        _thread(), ["review:500/comment:900", "review:500/comment:901"], text=False)
    assert {r: (d["fixed"], d["published"]) for r, d in got.items()} == \
        {"review:500/comment:900": (True, True), "review:500/comment:901": (False, False)}
    assert "nodes{databaseId state}" in gh.calls[0]["body"]["query"] and len(gh.calls) == 1


# -- time: every gh call waits up to the hang guard, never a tighter cap ---------------
# (latency simulated; 45 s is past the 30 s cap these calls once had)


def _slow(gh, latency=45):
    from tests.inbox_source_fakes import answers_within

    async def runner(argv, stdin, timeout):
        if not answers_within(latency, timeout):
            raise TimeoutError
        return await gh(argv, stdin, timeout)

    runner.calls = gh.calls
    return runner


async def test_slow_gh_reads_are_answers(tmp_path):
    world = World()
    world.open_hits = []
    threads, _ = await _source(_slow(world.fake()), tmp_path, Clock()).pending("bot-1", {})
    assert [t.id for t in threads] == ["github:acme/widgets#10@1"]


async def test_a_slow_gh_draft_write_is_written(tmp_path):
    world = World()
    refs = await _source(_slow(world.fake()), tmp_path).post_drafts(_thread(), COMMENTS)
    assert refs == ["review:500", "review:500/comment:900", "review:500", "review:500/comment:901"]
