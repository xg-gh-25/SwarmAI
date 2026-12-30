"""GitHub as a code-review source of the ``code_review`` Bot input (``source="github"``).

Design: ``docs/design/2026-12-08-bots-review.md`` §3.1, §3.7, §4 and the §8 contract.
Everything goes through the person's own ``gh`` login, run the way the Inbox GitHub source
runs it (``core.messages.gh``): ``gh api`` without a shell, GitHub Enterprise
Server with ``options["hostname"]`` passed as ``--hostname``, request bodies on stdin
(``--input -``), API paths built only from validated parts (``owner/repo``, numbers, hex
shas, constant names). ``READ_TOOLS`` / ``WRITE_TOOLS`` name each endpoint family a call
may use; anything else is refused by the adapter itself.

**Discovery** (``outstanding`` and ``pending``): open and recently merged pull requests (the last
``merged_lookback_hours``, default 72) that are ``review-requested:@me`` or
``reviewed-by:@me`` (GitHub drops a reviewer from the first once they review, and a later
push still needs its review), kept only for the repositories the person
accepted for review (the acceptance's ``review_scope``, ``core.bots.store.get_accepted``;
names that are not ``owner/repo`` belong to other sources). A Bot whose person wants every
change reviewed (``every_since``, the moment they confirmed it) gets the pull requests of every
repository but, outside the accepted ones, the person's own. **Whatever is open and waits for the
person** is reviewed whenever its head was made: not their own, moved within ``OPEN_DAYS``, not
approved by them (their latest deciding review, read once per update of one from before). Of the
rest, for such a Bot, only heads that were not
there at that moment: of a pull request opened after it, or one this adapter saw move to a
new head after it (GitHub does not say when a head was pushed, so the first head this adapter
sees of an older pull request counts as there already). The four searches are one read shared by
everybody who asks in the same minute (``pace``); a hit is read by itself
(``pulls/<n>``, for its head sha) only when it says that it changed, and once more by the wake that
takes it. A search answer that is not a list of pull requests
raises: it never reads as "nothing new".

**One thread per (pull request, head sha).** The change id is ``<owner>/<repo>#<n>``; the
thread id ``github:<change>@<revision>``. The **revision** is an integer this adapter
assigns, in its own read state (app data, ``state/bots_review/github-<host>.json``), the
first time ``pending`` hands out a head sha of that pull request: one more than the
highest revision it gave that pull request before, and one more than the caller's cursor
for it if that is higher (so a lost state file never numbers a new head at or below a
revision already reviewed; when the state holds no number for the pull request at all, a
head the person already has a review on keeps the cursor's number: a head the person
reviewed, by hand or through the Bot, needs no second review under their name, and the
two cannot be told apart from GitHub's record). A force-push or a new
commit is a new head, hence the next number, also one back to an older sha: what is there now is
reviewed. GitHub has no revision number of its own: the
commit count repeats across a force-push, which would hide the new head. The head sha
travels in ``ref["sha"]`` and every later call works on exactly that sha.

**Stable** (§3.7): a pull request is merged, or its head was made ``STABLE_AFTER_S`` (10 minutes)
ago: no later than when this adapter first saw it as the head, nor than the pull request's last
update then; a comment or a check after that does not make the wait start over. One too new is told to the
runtime with the seconds left (``next_look``). ``pending``
returns the stable heads whose revision is newer than the cursor's, and ``outstanding``
counts them (the same choice, without the file lists: design
2026-12-14-bots-restart-reconcile R1; nothing here records what a Bot was woken for);
``connect`` reads who ``gh`` is signed in as, and on a first run
(cursor None) only pull requests merged or updated in the 24 hours before the Bot's
first wake (its time is kept in the read state, so a later wake with the cursor still
None measures from it too), and what is open and waits for the person: another older head
is recorded as that Bot's baseline, so a later wake skips it too until it changes.

**fetch**: ``change.json`` (the pull request's metadata, its description as the author
wrote it, the changed files, what was skipped and why), ``diff.patch`` (assembled from
``pulls/<n>/files``), each changed file's full content at the head sha
(``files/<owner>/<repo>/<path>``, read by the blob sha the file listing gives, so a path
never enters a URL), the repository's ``AGENTS.md`` and ``.kiro/steering/**`` from its
**default branch** (the base commit when the pull request targets it) under
``standards/<owner>/<repo>/``: the standards the repository holds, never a branch the
author chose to target, and never the head the author wrote. A file whose name carries
a control character is left out of the diff and the facts (it could forge diff
headers). The same
repository's issues named ``#<n>`` in the title under ``tickets/issue-<n>.md``, and beside them,
not among the paths returned, ``ticket-people.json`` (``bot_plugins.review.sources.TICKET_PEOPLE``): the
logins of each issue's author and assignees. No other
link is followed. Ids like ``ABC-12`` name no GitHub record: they are listed in
``change.json`` as ``tickets_not_read``. The head is read before and after the file list:
a pull request that moved on raises ``RevisionMoved``. ``comments.json``: the pull
request's review comments (``pulls/<n>/comments``), each with the ref ``post_drafts`` gives
an inline comment (``review:<review id>/comment:<id>``), its ``parentRef`` (the comment it
replies to), author, text, place (``<owner>/<repo>:<path>::<line>::<line>:``) and
``published`` (false for one of a pending review); when they cannot be read the review goes
on without it and ``change.json`` says so in ``skipped`` (the Bot then sees no comment of
its own there).

**Following** (design §3.10): a later revision's review sees the Bot's own open comments
from ``comments.json``. This source has no ``resolve_comments`` (resolving a review thread
takes a GraphQL mutation, and GraphQL here is the one constant read) and no ``followups``:
a follow-up could resolve nothing here.

**The Bots page's table** (``bot_plugins.review.review_table``) asks ``change_state(thread)``
(``pulls/<n>``: merged, closed without merging as abandoned, open, or ``unknown`` for a
state word it does not know; its ``reviews``: approved when someone's latest deciding
review approved it, ``approved_by`` their logins; its ``revision``: the thread's while its
head sha is the head, else a higher one, the number this source gave or would give that
head; its ``title``, ``author`` (the user's login), ``created_at`` and, merged or closed,
``changed_at``) and ``comment_details``: an inline comment's thread
resolved or not (the review-threads read), its body, place and the replies under it (the
pull request's review comments whose ``in_reply_to_id`` is it, oldest first); a ref of the
review's body gets that body, location ``TOP`` and no state (``fixed`` None: it has no
thread); the measures ask for the states only (the review-threads read alone). A
thread's facts carry the pull request's ``created_at``.

It also asks ``queue`` (what is waiting for the person's review: title, author and state from
the search alone) and ``own_comments`` (what the person wrote there by hand). Whether a pull
request's checks pass, and who approved an older head, it does not tell.

**After the merge** (``bot_plugins.review.review_after_merge``): ``file_now(thread, file)`` is the
file on the pull request's base branch (``contents``, then its ``blob``), ``changes_named``
the merged pull requests of the same repository a reply names (at most ``MAX_NAMED``).

**post_drafts**: one review created without an ``event``, which GitHub keeps PENDING
(visible only to the person), holding every comment. A comment whose lines are not in the
diff (GitHub refuses those) is moved into the review's body, prefixed with its place.
Refs: ``review:<review id>`` for a comment in the body, ``review:<review id>/comment:<id>``
for an inline one, in the order given. GitHub allows one pending review per person and
pull request: if the person already has one, nothing is written (``SendFailed``). The
comments GitHub lists back must be exactly those sent, in order; if they are not, or
cannot be read, the pending review just created is deleted (``SendFailed``) so a retry
is not refused, or, when even that fails, the outcome is unknown.

**publish_drafts** (called by the executor only for a Bot whose comments the person chose to
have published, ``bot_plugins.review.review``; otherwise the pending review is theirs to submit): the
person's pending review on the pull request must be exactly the one the refs name, holding
exactly the refs' comments (its body counts as ``review:<id>``); then it is submitted with
``event=COMMENT``, and its comments are read again: one the person added between the check and
the submit went out too, which cannot be prevented here and is reported (``unknown``). No code path can send another event: ``_api`` takes an ``event`` only on
that one submit, only ``COMMENT``, and only for the review ``publish_drafts`` just checked;
GraphQL is sent only as the one constant review-threads read (``comment_details``).

``public`` is True unless the repository is known to be private. An expired or missing
login raises ``SourceAuthError(fix="gh auth login")`` (with ``--hostname`` on GHES).

Each ``gh`` call waits up to ``GH_HANG_S``, a hang guard and never a speed limit: a slow
``gh`` (a large file list, a slow network) is an answer, and a write cut short would
leave its outcome unknown. The product has no general subprocess hang guard, so it is the
MCP one (``mcp_stdio_client.MCP_HANG_S``), for the same reason.

Key public symbols: ``GitHubReviewSource``, ``RevisionMoved``, ``install``.
"""
from __future__ import annotations

import asyncio
import base64
import contextvars
import json
import logging
import os
import re
import shutil
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, ClassVar, Optional
from urllib.parse import quote, urlparse

from bot_plugins.review.sources import REPLY_MAX, TICKET_PEOPLE, ReviewComment, register_review_source, unknown_status
from core.bots.inputs import BotThread
from bot_plugins.review.review_sources.pace import Pace, soonest
from core.messages.sources.base import SendFailed, SourceAuthError
from core.messages.sources.common import RateLimited, SourceUnavailable, ToolGate, parse_time, rate_limit_from_text
from core.messages.gh import Runner, run_gh
from core.mcp_stdio_client import MCP_HANG_S

logger = logging.getLogger(__name__)

SOURCE = "github"
#: the only review event this module ever sends
_EVENT = "COMMENT"
#: the one submit path ``publish_drafts`` may post to, while it does (``_api``)
_SUBMIT_SCOPE: contextvars.ContextVar[Optional[str]] = contextvars.ContextVar("github_submit", default=None)
#: a ``gh`` call with no answer in this long is hung (module docstring)
GH_HANG_S = MCP_HANG_S
STABLE_AFTER_S = 600
FIRST_RUN_S = 24 * 3600
#: how lately an open pull request must have moved to be reviewed whenever its head was made
#: (the page's own window, ``review_table.DAYS``)
OPEN_DAYS = 7
MAX_PAGES = 10
#: seconds one pull request's comment lists are reused by ``comment_details`` (a change
#: reviewed at several revisions is asked once per revision, and its lists are per PR)
LISTS_REUSE_S = 15.0
LISTS_MAX = 64
MAX_FILE_PAGES = 30          # GitHub lists at most 3000 files of a pull request
MAX_FILES = 300
MAX_FILE_BYTES = 1_000_000
MAX_STANDARDS = 50
MAX_STANDARD_BYTES = 256_000
MAX_TICKETS = 5
#: pull requests one reply may name (``changes_named``)
MAX_NAMED = 3
_FORGET_AFTER = timedelta(days=30)

_REPO = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
_SHA = re.compile(r"^[0-9a-f]{40}(?:[0-9a-f]{24})?$")
_SAFE_API = re.compile(r"^[A-Za-z0-9_./%-]+(\?[A-Za-z0-9_.=&:%+-]*)?$")
_HOST = re.compile(r"^[A-Za-z0-9][A-Za-z0-9.-]*(:\d+)?$")
_BAD_SEGMENT = re.compile(r"[\x00-\x1f\x7f\\:]")
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")
#: the only GraphQL document this module sends (a read; ``_api`` refuses any other)
_THREADS_QUERY = (
    "query($owner:String!,$name:String!,$number:Int!,$after:String){repository(owner:$owner,name:$name){"
    "pullRequest(number:$number){reviewThreads(first:100,after:$after){pageInfo{hasNextPage endCursor} "
    "nodes{isResolved comments(first:100){nodes{databaseId state}}}}}}}"
)
_HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@")
_ISSUE_REF = re.compile(r"(?<![\w/#])#(\d{1,9})\b")
_TICKET_ID = re.compile(r"\b[A-Z]+-\d+\b")
_REF = re.compile(r"^review:(\d+)(?:/comment:(\d+))?$")


class RevisionMoved(SourceUnavailable):
    """The pull request's head is no longer the thread's sha: this revision is superseded
    (the next ``pending`` gives the new head its own revision)."""


class _ApiError(RuntimeError):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status


class _RateLimitedApi(_ApiError, RateLimited):
    def __init__(self, status: int, message: str, retry_after: Optional[float] = None) -> None:
        _ApiError.__init__(self, status, message)
        self.retry_after = retry_after


def _valid_repo(repo: str) -> bool:
    return bool(_REPO.match(repo)) and not any(p in (".", "..") for p in repo.split("/"))


def _safe_rel(path: Any) -> Optional[str]:
    """*path* when it is a relative path that stays inside the folder it is written under
    on every platform (no empty, ``.`` or ``..`` segment, no control character, backslash
    or colon), else None."""
    if not isinstance(path, str) or not path or len(path) > 1000 or path.startswith("/"):
        return None
    if any(seg in ("", ".", "..") or _BAD_SEGMENT.search(seg) for seg in path.split("/")):
        return None
    return path


def _repo_of(url: Any) -> Optional[str]:
    """``owner/repo`` from a search hit's ``repository_url`` (github.com or GHES ``/api/v3``)."""
    if not isinstance(url, str):
        return None
    path = urlparse(url).path.strip("/")
    if path.startswith("api/v3/"):
        path = path[len("api/v3/"):]
    parts = path.split("/")
    if len(parts) != 3 or parts[0] != "repos":
        return None
    repo = f"{parts[1]}/{parts[2]}"
    return repo if _valid_repo(repo) else None


def _right_hunks(patch: Any) -> list[set[int]]:
    """The new-side line numbers of each hunk of a unified *patch* (context and added
    lines: where GitHub takes a RIGHT-side review comment)."""
    hunks: list[set[int]] = []
    if not isinstance(patch, str):
        return hunks
    current: Optional[set[int]] = None
    line = 0
    texts = patch.split("\n")
    if texts and texts[-1] == "":
        texts.pop()       # the newline ending the last line, not an empty context line
    for text in texts:
        match = _HUNK.match(text)
        if match:
            line = int(match.group(1))
            current = set()
            hunks.append(current)
            continue
        if current is None or text.startswith("\\") or text.startswith("-"):
            continue
        current.add(line)
        line += 1
    return hunks


def _clean_name(f: dict) -> Optional[str]:
    """A changed file's name when it and its old name carry no control character (a
    newline in a name would forge diff headers in ``diff.patch``), else None."""
    name = f.get("filename")
    old = f.get("previous_filename")
    if not isinstance(name, str) or not name or _CONTROL.search(name):
        return None
    if old is not None and (not isinstance(old, str) or _CONTROL.search(old)):
        return None
    return name


def _diff_text(files: list[dict]) -> str:
    parts = []
    for f in files:
        name = _clean_name(f)
        if name is None:
            parts.append("(a file whose name has control characters is left out: see change.json)\n")
            continue
        old = str(f.get("previous_filename") or name)
        status = f.get("status")
        a = "/dev/null" if status == "added" else f"a/{old}"
        b = "/dev/null" if status == "removed" else f"b/{name}"
        parts.append(f"diff --git a/{old} b/{name}\n--- {a}\n+++ {b}\n")
        patch = f.get("patch")
        if isinstance(patch, str) and patch:
            parts.append(patch if patch.endswith("\n") else patch + "\n")
        else:
            parts.append("(no text diff: a binary file, or too large for GitHub to show)\n")
    return "".join(parts)


def _int(value: Any) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else 0


def _comment_key(c: dict) -> tuple:
    """What identifies an inline comment in a review GitHub lists back: its place and text."""
    return (c.get("path"), c.get("line") or c.get("original_line"),
            str(c.get("body") or "").replace("\r\n", "\n").strip())


@dataclass
class _Plan:
    body: str
    inline: list[dict]
    slots: list[Optional[int]]     # per given comment: its index in ``inline``, None = the body


def _accepted_scope(bot_id: Optional[str]) -> frozenset[str]:
    """The repositories accepted for review (lower-cased ``owner/repo``): one Bot's, or with
    None every Bot's."""
    from core.bots import store
    if bot_id is not None:
        ids = [bot_id]
    else:
        root = store.bots_root()
        ids = sorted(p.name for p in root.iterdir() if p.is_dir()) if root.is_dir() else []
    out: set[str] = set()
    for bid in ids:
        try:
            names = store.get_accepted(bid).get("review_scope") or []
        except ValueError:
            continue
        for name in names if isinstance(names, list) else []:
            if isinstance(name, str) and _valid_repo(name):
                out.add(name.lower())
    return frozenset(out)


class GitHubReviewSource:
    SOURCE: ClassVar[str] = SOURCE
    WORK: ClassVar[str] = "review"
    #: the search a check, shared with the page's round (``pace``)
    POLL_EVERY_S: ClassVar[int] = 60
    READ_TOOLS: ClassVar[frozenset[str]] = frozenset({
        "user",              # GET user
        "search_prs",        # GET search/issues?q=is:pr ... review-requested:@me
        "pull",              # GET repos/<r>/pulls/<n>
        "pull_files",        # GET repos/<r>/pulls/<n>/files
        "blob",              # GET repos/<r>/git/blobs/<sha>
        "contents",          # GET repos/<r>/contents/AGENTS.md | .kiro ?ref=<sha>, and the one
                             # file file_now reads ?ref=<base branch>
        "tree",              # GET repos/<r>/git/trees/<sha>?recursive=1
        "repo",              # GET repos/<r>
        "issue",             # GET repos/<r>/issues/<n>
        "reviews",           # GET repos/<r>/pulls/<n>/reviews
        "review_comments",   # GET repos/<r>/pulls/<n>/reviews/<id>/comments
        "review_threads",    # GraphQL query: a pull request's review threads (resolved or not)
        "conversation",      # GET repos/<r>/issues/<n>/comments (own_comments)
        "pull_comments",     # GET repos/<r>/pulls/<n>/comments (fetch's comments.json)
    })
    WRITE_TOOLS: ClassVar[frozenset[str]] = frozenset({
        "review_create",     # POST repos/<r>/pulls/<n>/reviews (no event: PENDING)
        "review_submit",     # POST repos/<r>/pulls/<n>/reviews/<id>/events (event=COMMENT)
        "review_discard",    # DELETE repos/<r>/pulls/<n>/reviews/<id>: only the pending review
                             # post_drafts itself just created, when it cannot return its refs
    })

    def __init__(self, options: Optional[dict] = None, *, runner: Optional[Runner] = None,
                 scope: Optional[Callable[[Optional[str]], frozenset[str]]] = None,
                 state_path: Optional[Path] = None, now: Optional[Callable[[], datetime]] = None) -> None:
        opts = options or {}
        host = str(opts.get("hostname") or "").strip()
        if host and not _HOST.match(host):
            raise ValueError(f"invalid GitHub hostname {host!r}")
        self.hostname = host
        self._runner = runner or run_gh
        self._scope = scope or _accepted_scope
        self._merged_lookback = timedelta(hours=float(opts.get("merged_lookback_hours", 72)))
        self._now = now or (lambda: datetime.now(timezone.utc))
        self._state_path = state_path
        self._gate = ToolGate(f"review:{SOURCE}:{host or 'github.com'}", self.READ_TOOLS, self.WRITE_TOOLS)
        self._lock = asyncio.Lock()
        self.pace = Pace(SOURCE, lambda: self._now().timestamp())
        self.queue_age = 0.0        # of the list ``queue`` gave last, in seconds
        #: Bot -> seconds from its last check until a head's wait is over (``next_look``)
        self._soon: dict[str, Optional[float]] = {}
        self._me: Optional[tuple[str, Optional[int]]] = None
        #: ``{(kind, repo, number): (monotonic time read, list)}`` (``_reused``)
        self._lists: dict[tuple, tuple[float, Any]] = {}

    def configured(self) -> bool:
        return shutil.which("gh") is not None

    # -- gh -------------------------------------------------------------------------

    @property
    def _login_fix(self) -> str:
        return f"gh auth login --hostname {self.hostname}" if self.hostname else "gh auth login"

    def _argv(self, path: str, method: str, has_body: bool) -> list[str]:
        argv = ["gh", "api"]
        if self.hostname:
            argv += ["--hostname", self.hostname]
        argv += ["-X", method, "-H", "Accept: application/vnd.github+json", path]
        if has_body:
            argv += ["--input", "-"]
        return argv

    async def _api(self, tool: str, path: str, *, method: str = "GET", body: Optional[dict] = None,
                   write: bool = False) -> Any:
        self._gate.check(tool, write=write)
        if path == "graphql":
            # only the one constant read: a document is never checked by its first word
            # (a second operation in it could be a mutation)
            if write or method != "POST" or not isinstance(body, dict) or set(body) != {"query", "variables"} \
                    or body["query"] != _THREADS_QUERY:
                raise ValueError("GraphQL is used only for the review-threads read")
        else:
            route = path.split("?", 1)[0]
            if path.startswith("-") or not _SAFE_API.match(path) or any(s in ("", ".", "..") for s in route.split("/")):
                raise ValueError(f"refusing an unsafe API path {path!r}")
            if not write and method != "GET":
                raise ValueError("a read must be a GET")
        if tool == "review_submit":
            if (body or {}).get("event") != _EVENT or path != _SUBMIT_SCOPE.get():
                raise ValueError(f"a review is submitted only by publish_drafts, with {_EVENT}")
        elif write and "event" in (body or {}):
            # a review is created without an event, so it stays pending
            raise ValueError("refusing to send a review event outside publish_drafts")
        stdin = json.dumps(body).encode("utf-8") if body is not None else None
        rc, out, err = await self._runner(self._argv(path, method, stdin is not None), stdin, GH_HANG_S)
        if rc != 0:
            self._raise_for(rc, err.decode("utf-8", "replace"), out)
        if not out.strip():
            return None
        try:
            data = json.loads(out)
        except ValueError as exc:
            raise SourceUnavailable(f"gh api {tool}: the answer is not JSON") from exc
        if path == "graphql" and isinstance(data, dict) and data.get("errors"):
            raise _ApiError(422, "; ".join(str(e.get("message", e)) for e in data["errors"] if isinstance(e, dict))[:300])
        return data

    def _raise_for(self, rc: int, err: str, out: bytes) -> None:
        low = err.lower()
        match = re.search(r"\(HTTP (\d{3})\)|HTTP (\d{3})", err)
        status = int(match.group(1) or match.group(2)) if match else 0
        if status == 401 or "bad credentials" in low or "gh auth login" in low or "not logged in" in low \
                or "authentication required" in low:
            raise SourceAuthError("the gh login has expired or is missing", fix=self._login_fix)
        limited = rate_limit_from_text(err) if status in (403, 429) else None
        if limited is not None or status == 429:
            told = _RateLimitedApi(status, err.strip()[:300] or "rate limited",
                                   limited.retry_after if limited is not None else None)
            self.pace.limited(told)
            raise told
        raise _ApiError(status, (err.strip() or out.decode("utf-8", "replace").strip())[:300] or f"gh exited {rc}")

    async def _get_or_none(self, tool: str, path: str) -> Any:
        try:
            return await self._api(tool, path)
        except _ApiError as exc:
            if exc.status == 404:
                return None
            raise

    async def _paged(self, tool: str, path: str, pages: int = MAX_PAGES) -> list[dict]:
        out: list[dict] = []
        for page in range(1, pages + 1):
            batch = await self._api(tool, f"{path}?per_page=100&page={page}")
            if not isinstance(batch, list):
                raise SourceUnavailable(f"gh api {tool}: the answer is not a list")
            out.extend(b for b in batch if isinstance(b, dict))
            if len(batch) < 100:
                break
        return out

    async def _whoami(self) -> tuple[str, Optional[int]]:
        if self._me is None:
            user = await self._api("user", "user")
            if not isinstance(user, dict) or not user.get("login"):
                raise SourceUnavailable("gh api user did not return a login")
            uid = user.get("id")
            self._me = (str(user["login"]), uid if isinstance(uid, int) else None)
        return self._me

    def _is_me(self, user: Any) -> bool:
        if self._me is None or not isinstance(user, dict):
            return False
        login, uid = self._me
        if uid is not None and isinstance(user.get("id"), int):
            return user["id"] == uid
        return str(user.get("login") or "").lower() == login.lower()

    # -- reads ----------------------------------------------------------------------

    async def _pull(self, repo: str, number: int) -> dict:
        pr = await self._api("pull", f"repos/{repo}/pulls/{number}")
        head = (pr.get("head") or {}) if isinstance(pr, dict) else {}
        base = (pr.get("base") or {}) if isinstance(pr, dict) else {}
        sha = str(head.get("sha") or "")
        if not _SHA.match(sha):
            raise SourceUnavailable(f"{repo}#{number}: the pull request has no head sha GitHub's shape would give")
        base_repo = base.get("repo") or {}
        private = base_repo.get("private")
        default = base_repo.get("default_branch")
        if not isinstance(private, bool) or not isinstance(default, str):
            info = await self._get_or_none("repo", f"repos/{repo}")
            info = info if isinstance(info, dict) else {}
            private = private if isinstance(private, bool) else info.get("private")
            default = default if isinstance(default, str) else info.get("default_branch")
        base_sha = str(base.get("sha") or "")
        base_sha = base_sha if _SHA.match(base_sha) else ""
        # the standards a review applies are the repository's: its default branch. The
        # base branch is the author's choice (a branch they pushed a rewritten AGENTS.md to)
        if base_sha and isinstance(default, str) and default and base.get("ref") == default:
            standards_ref = base_sha
        elif isinstance(default, str) and default:
            standards_ref = quote(default, safe="")
        else:
            standards_ref = ""
        return {
            "repo": repo, "number": number, "sha": sha, "base_sha": base_sha, "standards_ref": standards_ref,
            "merged": pr.get("merged") is True or bool(pr.get("merged_at")),
            "state": str(pr.get("state") or "").lower(), "base_ref": str(base.get("ref") or ""),
            "title": str(pr.get("title") or ""), "body": str(pr.get("body") or ""),
            "author": str((pr.get("user") or {}).get("login") or ""),
            "url": str(pr.get("html_url") or ""),
            "updated_at": pr.get("updated_at"), "merged_at": pr.get("merged_at"), "closed_at": pr.get("closed_at"),
            "created_at": pr.get("created_at") if isinstance(pr.get("created_at"), str) else None,
            # unknown counts as public: research then treats the reader as external
            "public": private is not True,
        }

    async def _files(self, repo: str, number: int) -> list[dict]:
        return await self._paged("pull_files", f"repos/{repo}/pulls/{number}/files", MAX_FILE_PAGES)

    async def _blob(self, repo: str, sha: str, cap: int) -> Optional[bytes]:
        data = await self._get_or_none("blob", f"repos/{repo}/git/blobs/{sha}")
        if not isinstance(data, dict) or data.get("encoding") != "base64":
            return None
        size = data.get("size")
        if isinstance(size, int) and size > cap:
            return None
        try:
            raw = base64.b64decode(str(data.get("content") or ""))
        except ValueError:
            return None
        return raw if len(raw) <= cap else None

    async def _search(self, scope: frozenset[str], every: bool = False,
                      back: Optional[timedelta] = None) -> dict[tuple[str, int], dict]:
        """The hits in *scope*, or with *every* of every repository but the person's own;
        merged ones of the look-back, or of *back* when given. One search serves every asker of
        the same minute (``pace``): it goes back as far as the longer of the two."""
        mine = max(self._merged_lookback, timedelta(days=OPEN_DAYS), back or timedelta())
        since = self._now() - (back or self._merged_lookback)
        found = await self.pace.listed(mine, lambda: self._searched(mine))
        return {(repo, n): hit for (repo, n), hit in found.items()
                if (repo.lower() in scope or (every and not self._is_me(hit.get("user"))))
                and ((merged := parse_time((hit.get("pull_request") or {}).get("merged_at"))) is None
                     or merged.date() >= since.date())}

    async def _searched(self, back: timedelta) -> dict[tuple[str, int], dict]:
        since = (self._now() - back).strftime("%Y-%m-%d")
        hits: dict[tuple[str, int], dict] = {}
        # GitHub drops a reviewer from review-requested once they submit a review, so a
        # pull request the person (or the Bot) reviewed is found again by reviewed-by:
        # that is how a later push gets its own review
        queries = ("is:pr is:open review-requested:@me", "is:pr is:open reviewed-by:@me",
                   f"is:pr is:merged review-requested:@me merged:>={since}",
                   f"is:pr is:merged reviewed-by:@me merged:>={since}")
        for query in queries:
            q = quote(query, safe=":")
            for page in range(1, MAX_PAGES + 1):
                data = await self._api("search_prs", f"search/issues?q={q}&per_page=100&page={page}")
                items = data.get("items") if isinstance(data, dict) else None
                if not isinstance(items, list):
                    raise SourceUnavailable("the GitHub search answer is not a list of pull requests")
                for item in items:
                    repo = _repo_of(item.get("repository_url")) if isinstance(item, dict) else None
                    number = item.get("number") if isinstance(item, dict) else None
                    if repo is None or not _int(number) or not isinstance(item.get("pull_request"), dict):
                        raise SourceUnavailable("a GitHub search hit is not a pull request this adapter can read")
                    hits[(repo, number)] = item
                if len(items) < 100:
                    break
        return hits

    # -- read state -----------------------------------------------------------------

    def _state_file(self) -> Path:
        if self._state_path is None:
            from config import get_app_data_dir
            name = re.sub(r"[^A-Za-z0-9.-]", "_", self.hostname or "github.com")
            self._state_path = Path(get_app_data_dir()) / "state" / "bots_review" / f"github-{name}.json"
        return self._state_path

    def _load_state(self) -> dict:
        path = self._state_file()
        try:
            data = json.loads(path.read_text("utf-8"))
        except FileNotFoundError:
            return {"prs": {}}
        except (OSError, ValueError) as exc:
            # keep the unreadable file for a look, start a fresh state (revisions resume
            # above each Bot's cursor: module docstring)
            stamp = self._now().strftime("%Y%m%dT%H%M%SZ")
            try:
                path.rename(path.with_name(f"{path.name}.corrupt-{stamp}"))
            except OSError:
                pass
            logger.warning("github review source: read state unreadable (%s); starting a fresh one", type(exc).__name__)
            return {"prs": {}}
        if not isinstance(data, dict) or not isinstance(data.get("prs"), dict):
            return {"prs": {}}
        return data

    def _peek_prs(self) -> dict:
        """The pull requests of the read state, only to look: the file is replaced whole, so
        this waits for no queue read under way, and an unreadable one is left to
        ``_load_state``."""
        try:
            prs = json.loads(self._state_file().read_text("utf-8"))["prs"]
        except (OSError, ValueError, KeyError, TypeError):
            return {}
        return prs if isinstance(prs, dict) else {}

    def _save_state(self, state: dict) -> None:
        now = self._now()
        prs = state["prs"]
        for key in [k for k, e in prs.items()
                    if (parse_time(e.get("seen")) or now) < now - _FORGET_AFTER]:
            del prs[key]
        path = self._state_file()
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(json.dumps(state, sort_keys=True), "utf-8")
        os.replace(tmp, path)

    async def _look(self, change: str, repo: str, number: int, hit: dict, entry: dict) -> Optional[dict]:
        """Read the pull request and put its head into *entry* (its entry of the read state);
        None for one closed without merging since the search."""
        snap = await self._pull(repo, number)
        if snap["state"] != "open" and not snap["merged"]:
            entry["closed"] = hit.get("updated_at")     # the search lists it a while still
            return None
        now = self._now()
        entry.update(opened=snap["created_at"], touched=snap["updated_at"], hit=hit.get("updated_at"),
                     merged=snap["merged"], merged_at=snap["merged_at"])
        if entry.get("head") != snap["sha"]:
            # pushed back to an older head: new work, by the next number
            (entry.get("revs") or {}).pop(snap["sha"], None)
            entry["moved"] = bool(entry.get("head"))      # an earlier head was seen: this one is a push
            entry["head"] = snap["sha"]
            entry["since"] = now.isoformat()
            # GitHub does not say when a head was pushed: no later than now, nor than the pull
            # request's last update. Kept from here on, whatever touches it later
            moved = parse_time(snap["updated_at"])
            entry["made"] = min(now, moved).isoformat() if moved else now.isoformat()
        return snap

    def _stable(self, entry: dict, now: datetime, wait: float) -> float:
        """Seconds until *entry*'s head is stable (module docstring); 0 or less once it is."""
        made = parse_time(entry.get("made")) or parse_time(entry.get("since"))
        return 0.0 if entry.get("merged") else wait - (now - made).total_seconds() if made else wait

    async def _approved_by_me(self, repo: str, number: int, entry: dict) -> bool:
        """Whether the person's latest deciding review approves the pull request; read once per
        update of it (an approval is one)."""
        kept = entry.get("mine")
        if not isinstance(kept, dict) or kept.get("touched") != entry.get("touched"):
            said = await self._deciding(repo, number)
            kept = entry["mine"] = {"touched": entry.get("touched"),
                                    "approved": any(state == "approved" and self._is_me({"login": who}) for who, state in said)}
        return kept["approved"] is True

    async def _deciding(self, repo: str, number: int) -> list[tuple[str, str]]:
        """``(login, state)`` of everybody's latest deciding review: approved, changes_requested
        or dismissed. A comment leaves someone's decision as it was; a dismissal takes it back."""
        latest: dict[str, tuple[str, str]] = {}
        for r in await self._paged("reviews", f"repos/{repo}/pulls/{number}/reviews"):
            who = str((r.get("user") or {}).get("login") or "") if isinstance(r, dict) else ""
            state = str(r.get("state") or "").lower() if isinstance(r, dict) else ""
            if who and state in ("approved", "changes_requested", "dismissed"):
                latest[who.lower()] = (who, state)
        return list(latest.values())

    @staticmethod
    def _made_after(entry: dict, at: datetime) -> bool:
        """Whether the entry's head was not there yet at *at* (module docstring, Discovery)."""
        opened, seen, touched = (parse_time(entry.get(k)) for k in ("opened", "since", "touched"))
        if opened is not None and opened >= at:
            return True
        return bool(entry.get("moved")) and seen is not None and seen >= at \
            and touched is not None and touched >= at

    @staticmethod
    def _revision(entry: dict, sha: str, reviewed: int) -> int:
        revs = entry.setdefault("revs", {})
        if sha not in revs:
            revs[sha] = max(max((_int(v) for v in revs.values()), default=0), reviewed) + 1
        return _int(revs[sha])

    # -- the §8 contract ----------------------------------------------------------------

    async def connect(self) -> None:
        """Read who ``gh`` is signed in as (module docstring): raises ``SourceAuthError``
        with ``gh auth login`` as the fix when it is not."""
        await self._whoami()

    async def _reviewed_by_me(self, repo: str, number: int, sha: str) -> bool:
        """Whether the person has a review (pending or submitted) on commit *sha*."""
        await self._whoami()
        reviews = await self._paged("reviews", f"repos/{repo}/pulls/{number}/reviews")
        return any(r.get("commit_id") == sha and self._is_me(r.get("user")) for r in reviews)

    async def _chosen(self, bot_id: str, cursor: Any, wait: float, every_since: Optional[str] = None,
                      *, count_only: bool = False) -> list[tuple[str, Optional[dict], int]]:
        """``(change, snapshot, revision)`` of each stable head newer than *cursor*'s, for
        this Bot (``pending``, ``outstanding``; *count_only*: no snapshot of one already known).
        A pull request is read when its search hit says it changed, and once more when a wake
        takes it. Updates and saves the read state."""
        scope = self._scope(bot_id)
        asked = None if every_since is None else datetime.fromisoformat(every_since)
        self._soon.pop(bot_id, None)
        if not scope and asked is None:
            return []
        if asked is not None:
            await self._whoami()        # whose own pull requests a search hit may be
        first = cursor is None
        marks = cursor if isinstance(cursor, dict) else {}
        chosen: list[tuple[str, Optional[dict], int]] = []
        waits: list[float] = []
        async with self._lock:
            state = await asyncio.to_thread(self._load_state)
            now = self._now()
            # the first run's window is measured from this Bot's first read, not from each
            # read while its cursor is still None (a wake can come a day later); a read with
            # a cursor ends the first run, so a cursor back at None starts a new window
            first_runs = state.get("first_run")
            if not isinstance(first_runs, dict):
                first_runs = state["first_run"] = {}
            if first:
                started = parse_time(first_runs.setdefault(bot_id, now.isoformat())) or now
            else:
                first_runs.pop(bot_id, None)
                started = now
            hits = await self._search(scope, asked is not None)
            if hits:
                await self._whoami()
            try:
                for (repo, number), hit in sorted(hits.items(), key=lambda kv: kv[0]):
                    change = f"{repo}#{number}"
                    entry = state["prs"].setdefault(change, {})
                    entry["seen"] = now.isoformat()
                    if entry.get("closed") and entry["closed"] == hit.get("updated_at"):
                        continue
                    snap = None
                    if not entry.get("head") or "merged" not in entry or not hit.get("updated_at") \
                            or hit["updated_at"] not in (entry.get("touched"), entry.get("hit")):
                        snap = await self._look(change, repo, number, hit, entry)
                        if snap is None:
                            continue
                    # what an earlier build kept of what it woke the Bots for: no longer read
                    for mark in [k for k in entry if k == "reported" or k.startswith("reported_")]:
                        entry.pop(mark, None)
                    baseline = entry.setdefault("baseline", {})
                    done = _int(marks.get(f"{SOURCE}:{change}"))
                    reviewed = max(done, _int(baseline.get(bot_id)))
                    # one the page may ask the person about is reviewed whenever its head was made
                    moved = parse_time(entry.get("touched"))
                    waiting = not entry["merged"] and not self._is_me(hit.get("user")) \
                        and moved is not None and now - moved <= timedelta(days=OPEN_DAYS)
                    old = False
                    if first:
                        at = parse_time(entry.get("merged_at") if entry["merged"] else entry.get("touched"))
                        old = at is None or (started - at).total_seconds() > FIRST_RUN_S
                        if old:
                            # older than the first run looks: this head counts as seen by this Bot,
                            # so a later read (the cursor no longer None) skips it too, unless it is
                            # open and waits for the person
                            reviewed = baseline[bot_id] = max(_int(baseline.get(bot_id)),
                                                              self._revision(entry, entry["head"], reviewed))
                    known = _int((entry.get("revs") or {}).get(entry["head"]))
                    if known and known <= done:
                        continue
                    old = old or 0 < known <= reviewed or asked is not None and not self._made_after(entry, asked)
                    if old and not waiting:
                        # there already: left out of this read only (the person may take the key back)
                        self._revision(entry, entry["head"], reviewed)
                        continue
                    left = self._stable(entry, now, wait)
                    if left > 0:
                        waits.append(left)
                        continue
                    if old and await self._approved_by_me(repo, number, entry):
                        continue
                    if snap is None and not count_only:
                        head = entry["head"]
                        snap = await self._look(change, repo, number, hit, entry)
                        if snap is None or entry["head"] != head and (left := self._stable(entry, now, wait)) > 0:
                            waits += [left] if snap else []
                            continue        # closed, or a newer head came since the search
                    if reviewed and not entry.get("revs") and \
                            await self._reviewed_by_me(repo, number, entry["head"]):
                        # the read state was lost or forgotten, and this head already has the
                        # person's review: it is the revision the cursor names, not a new one
                        entry["revs"] = {entry["head"]: reviewed}
                    revision = self._revision(entry, entry["head"], reviewed)
                    if revision <= done:
                        continue
                    chosen.append((change, snap, revision))
            finally:
                # also of a scan cut short: what it learned is not asked for again
                await asyncio.to_thread(self._save_state, state)
        self._soon[bot_id] = soonest(waits)
        return chosen

    async def outstanding(self, bot_id: str, cursor: Any, *, follow: Optional[dict] = None,
                          stable_after_s: Optional[float] = None, every_since: Optional[str] = None) -> int:
        """How many stable heads newer than *cursor*'s wait for this Bot (``_chosen``); this
        source follows no comments, so *follow* adds none."""
        wait = STABLE_AFTER_S if stable_after_s is None else float(stable_after_s)
        return len(await self._chosen(bot_id, cursor, wait, every_since, count_only=True))

    def next_look(self, bot_id: str) -> Optional[float]:
        """Seconds from the Bot's last ``outstanding`` or ``pending`` until the wait of a head it found too new
        is over; None when there is none."""
        return self._soon.get(bot_id)

    async def pending(self, bot_id: str, cursor: Any, *, stable_after_s: Optional[float] = None,
                      every_since: Optional[str] = None) -> tuple[list[BotThread], Any]:
        wait = STABLE_AFTER_S if stable_after_s is None else float(stable_after_s)
        threads = []
        made = {}
        for change, snap, revision in await self._chosen(bot_id, cursor, wait, every_since):
            made = made or (await asyncio.to_thread(self._peek_prs))
            try:
                files = await self._files(snap["repo"], snap["number"])
            except RateLimited:
                if threads:
                    break       # what was read is reviewed; the rest still waits
                raise
            thread = self._thread(change, snap, revision, files)
            thread.facts["made_at"] = (made.get(change) or {}).get("made")
            threads.append(thread)
        return threads, cursor

    def _thread(self, change: str, snap: dict, revision: int, files: list[dict]) -> BotThread:
        repo = snap["repo"]
        return BotThread(
            id=f"{SOURCE}:{change}@{revision}",
            input="code_review",
            title=snap["title"],
            public=snap["public"],
            ref={"source": SOURCE, "change": change, "revision": revision, "packages": [repo], "url": snap["url"],
                 "repo": repo, "number": snap["number"], "sha": snap["sha"], "host": self.hostname},
            facts={"author": snap["author"], "status": "merged" if snap["merged"] else "open",
                   "files": [f"{repo}:{name}" for name in (_clean_name(f) for f in files) if name],
                   "source": SOURCE,
                   **({"created_at": snap["created_at"]} if snap.get("created_at") else {})},
        )

    async def queue(self, bot_id: str, days: int, *, every: bool = False) -> list[dict]:
        """The person's review requests in the Bot's accepted repositories, or with *every* (a
        Bot that reviews every change) in all of them (``_search``), for the Bots page's table: per pull request ``{"change", "revision", "status", "title",
        "author", "approved_by", "updated_at", "url", "you"}``. The search tells no revision
        and no approver (None), and lists closed ones not at all; it reads no pull request and records nothing."""
        scope = self._scope(bot_id)
        if not scope and not every:
            return []
        you = (await self._whoami())[0]
        out = []
        found = await self._search(scope, every, timedelta(days=days))
        self.queue_age = self.pace.age
        for (repo, number), hit in found.items():
            state = str(hit.get("state") or "").lower()
            merged = bool((hit.get("pull_request") or {}).get("merged_at"))
            out.append({"change": f"{repo}#{number}", "revision": None,
                        "status": "merged" if merged else {"open": "open", "closed": "abandoned"}.get(state, "unknown"),
                        "title": str(hit.get("title") or ""), "author": str((hit.get("user") or {}).get("login") or ""),
                        "approved_by": None, "updated_at": hit.get("updated_at"), "url": str(hit.get("html_url") or ""),
                        "you": you})
        return out

    async def own_comments(self, thread: BotThread) -> list[dict]:
        """What the person wrote on the pull request, on every head (GitHub lists them
        together), as ``comment_details`` gives it, each with its ``ref`` and ``blocking`` False
        (GitHub has no such mark): on a line, as a review's own text and in the conversation (at
        the ``TOP``, and never resolved: ``fixed`` None). An answer to a line comment is none."""
        repo, number = self._pull_of(thread)
        await self._whoami()
        listed = await self._paged("pull_comments", f"repos/{repo}/pulls/{number}/comments")
        mine = [c for c in listed if _int(c.get("id")) and self._is_me(c.get("user")) and not c.get("in_reply_to_id")]
        states = await self._thread_states(repo, number) if mine else {}
        out = [{**self._detail(repo, c, listed, states), "blocking": False,
                "ref": f"review:{_int(c.get('pull_request_review_id'))}/comment:{c['id']}"} for c in mine]
        for kind, rows in (("review", await self._paged("reviews", f"repos/{repo}/pulls/{number}/reviews")),
                           ("conversation", await self._paged("conversation", f"repos/{repo}/issues/{number}/comments"))):
            out += [{"ref": f"{kind}:{c['id']}", "blocking": False, "fixed": None, "location": "TOP", "replies": [],
                     "published": str(c.get("state") or "").upper() != "PENDING", "content": str(c["body"])}
                    for c in rows if _int(c.get("id")) and self._is_me(c.get("user")) and str(c.get("body") or "").strip()]
        return out

    def _pull_of(self, thread: BotThread) -> tuple[str, int]:
        """The repository and number *thread* names, by its ``ref`` or its change id alone."""
        ref = thread.ref or {}
        repo, number = str(ref.get("repo") or ""), ref.get("number")
        if not _valid_repo(repo) or not _int(number):
            match = re.fullmatch(r"([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)#(\d{1,9})", str(ref.get("change") or ""))
            if ref.get("source") != SOURCE or match is None or not _valid_repo(match.group(1)):
                raise ValueError("the thread does not name a GitHub pull request")
            repo, number = match.group(1), int(match.group(2))
        if ref.get("host") is not None and str(ref.get("host") or "") != self.hostname:
            raise ValueError("the thread is from another GitHub host")
        return repo, number

    async def change_state(self, thread: BotThread) -> dict:
        """The pull request's state now, for the Bots page's table (module docstring):
        ``{"status", "approved", "approved_by", "revision", "packages", "you"}`` and the pull
        request's ``title``, ``author``, ``created_at``, ``updated_at`` and ``changed_at`` when it has them,
        ``made_at`` when its head was made, as near as is known (``_made_at``), from ``pulls/<n>`` (closed without merging is abandoned) and its reviews (someone's
        latest deciding review approved it; states compared lower-cased, so this module names
        no review event it could send). ``revision`` is left out for a thread without a head
        sha (an older record's)."""
        ref = thread.ref or {}
        repo, number = self._pull_of(thread)
        snap = await self._pull(repo, number)
        if snap["merged"]:
            status = "merged"
        elif snap["state"] == "closed":
            status = "abandoned"
        else:
            status = "open" if snap["state"] == "open" else unknown_status(SOURCE, snap["state"])
        by: list[str] = []
        if status != "unknown":
            by = [who for who, state in await self._deciding(repo, number) if state == "approved"]
        facts = {k: snap[k] for k in ("title", "author", "created_at", "updated_at") if snap.get(k)}
        changed = snap["merged_at"] if status == "merged" else snap["closed_at"] if status == "abandoned" else None
        if isinstance(changed, str) and changed:
            facts["changed_at"] = changed
        prs = await asyncio.to_thread(self._peek_prs)
        revision = self._revision_now(prs.get(f"{repo}#{number}"), snap["sha"], ref)
        if revision:
            facts["revision"] = revision
        made = self._made_at(prs.get(f"{repo}#{number}"), snap)
        if made:
            facts["made_at"] = made
        # no ``gates``: whether its checks pass and its rules are met is not read here
        return {"status": status, "approved": bool(by), "approved_by": by, "packages": [repo],
                "you": (await self._whoami())[0], **facts}

    @staticmethod
    def _made_at(entry: Any, snap: dict) -> Optional[str]:
        """When *snap*'s head was made, by the rule of ``_made_after``: once this adapter saw the
        head move, when it saw this one or the pull request's last update, the earlier (a head it
        has yet to see: the last update); else when it was opened (GitHub does not say when a
        head was pushed)."""
        head = entry.get("head") if isinstance(entry, dict) else None
        if head and head != snap["sha"]:
            return snap.get("updated_at") or snap.get("created_at")
        if not head or not entry.get("moved"):
            return snap.get("created_at")
        seen = [t for t in (parse_time(entry.get("since")), parse_time(entry.get("touched"))) if t is not None]
        return min(seen).isoformat() if len(seen) == 2 else snap.get("created_at")

    @staticmethod
    def _revision_now(entry: Any, head: str, ref: dict) -> int:
        """The revision of the change's *head*, as the thread's *ref* numbers them (module
        docstring), *entry* its entry in the read state; 0 when neither names a head. Nothing is recorded: ``pending`` numbers it."""
        reviewed, sha = _int(ref.get("revision")), str(ref.get("sha") or "")
        if reviewed and head == sha:
            return reviewed
        entry = entry if isinstance(entry, dict) else {}
        revs = entry.get("revs") if isinstance(entry.get("revs"), dict) else {}
        # as the last look at it numbered it; one it has not seen, also one pushed back to an
        # older commit, gets the next number
        known = _int(revs.get(head)) if entry.get("head") in (None, head) else 0
        number = known or max((_int(v) for v in revs.values()), default=0) + 1
        if reviewed and _SHA.match(sha):
            return max(number, reviewed + 1)        # another head than the reviewed one is newer
        return number if entry.get("head") else 0

    async def file_now(self, thread: BotThread, file: str) -> Optional[str]:
        """The text of *file* (``<owner>/<repo>:<path>``) on the pull request's base branch
        (module docstring, After the merge); None when it is not there, is not text, or is
        larger than ``MAX_FILE_BYTES``. Raises what the reads raise."""
        repo, number, _sha = self._target(thread)
        name, _, path = file.partition(":")
        rel = _safe_rel(path)
        branch = (await self._pull(repo, number))["base_ref"]
        if name.lower() != repo.lower() or rel is None or not branch:
            return None
        # quote leaves "~" as it is, which no API path here may hold
        where = quote(rel, safe="/").replace("~", "%7E")
        got = await self._get_or_none("contents", f"repos/{repo}/contents/{where}?ref={quote(branch, safe='').replace('~', '%7E')}")
        sha = str(got.get("sha") or "") if isinstance(got, dict) and got.get("type") == "file" else ""
        data = await self._blob(repo, sha, MAX_FILE_BYTES) if _SHA.match(sha) else None
        try:
            return None if data is None else data.decode("utf-8")
        except UnicodeDecodeError:
            return None

    async def changes_named(self, thread: BotThread, file: str, text: str) -> list[dict]:
        """The merged pull requests of the same repository *text* names (``#<n>``,
        ``<owner>/<repo>#<n>`` or its address), each ``{"change", "url", "at"}``."""
        repo, number, _sha = self._target(thread)
        own = re.escape(repo)
        found = re.findall(rf"(?:(?<![\w/#])|(?<![\w/.-]){own})#(\d{{1,9}})\b|/{own}/pull/(\d{{1,9}})\b", text, re.I)
        out = []
        for n in [n for n in dict.fromkeys(int(a or b) for a, b in found) if n and n != number][:MAX_NAMED]:
            try:
                snap = await self._pull(repo, n)
            except _ApiError as exc:
                if exc.status != 404:
                    raise
                continue      # an issue, or no such number
            if snap["merged"]:
                out.append({"change": f"{repo}#{n}", "url": snap["url"], "at": snap["merged_at"]})
        return out

    def _target(self, thread: BotThread) -> tuple[str, int, str]:
        ref = thread.ref or {}
        repo, number, sha = str(ref.get("repo") or ""), ref.get("number"), str(ref.get("sha") or "")
        if ref.get("source") != SOURCE or not _valid_repo(repo) or not _int(number) or not _SHA.match(sha) \
                or ref.get("change") != f"{repo}#{number}":
            raise ValueError("the thread does not name a GitHub pull request revision")
        if str(ref.get("host") or "") != self.hostname:
            raise ValueError("the thread is from another GitHub host")
        return repo, number, sha

    # -- fetch ------------------------------------------------------------------------

    @staticmethod
    def _put(into: Path, rel: str, data: bytes, written: list[str]) -> None:
        root = into.resolve()
        target = (root / rel).resolve()
        if not target.is_relative_to(root) or target == root:
            raise ValueError(f"refusing to write outside the review folder: {rel!r}")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        written.append(rel)

    async def _save(self, into: Path, rel: str, data: bytes, written: list[str]) -> None:
        """``_put`` on the 'bots' pool, as a wake's other file work."""
        from core import executors
        await executors.run_in("bots", self._put, into, rel, data, written)

    @staticmethod
    def _same_head(snap: dict, sha: str) -> None:
        if snap["sha"] != sha:
            raise RevisionMoved(f"{snap['repo']}#{snap['number']} moved on from {sha[:12]} to {snap['sha'][:12]}")

    async def fetch(self, thread: BotThread, into: Path) -> list[str]:
        repo, number, sha = self._target(thread)
        into = Path(into)
        snap = await self._pull(repo, number)
        self._same_head(snap, sha)
        files = await self._files(repo, number)
        self._same_head(await self._pull(repo, number), sha)
        written: list[str] = []
        skipped: list[dict] = []
        await self._save(into, "diff.patch", _diff_text(files).encode("utf-8"), written)
        for index, f in enumerate(files):
            name = f.get("filename")
            rel = _safe_rel(name) if _clean_name(f) else None
            if f.get("status") == "removed":
                continue
            if rel is None:
                skipped.append({"path": str(name)[:300], "why": "a path that cannot be written safely"})
                continue
            if index >= MAX_FILES:
                skipped.append({"path": rel, "why": f"more than {MAX_FILES} changed files"})
                continue
            blob = str(f.get("sha") or "")
            data = await self._blob(repo, blob, MAX_FILE_BYTES) if _SHA.match(blob) else None
            if data is None:
                skipped.append({"path": rel, "why": f"not readable, or larger than {MAX_FILE_BYTES} bytes"})
                continue
            await self._save(into, f"files/{repo}/{rel}", data, written)
        if snap["standards_ref"]:
            await self._standards(repo, snap["standards_ref"], into, written, skipped)
        tickets = []
        people: dict[str, dict] = {}
        for match in _ISSUE_REF.finditer(snap["title"]):
            n = int(match.group(1))
            if n != number and n not in tickets:
                tickets.append(n)
        for n in tickets[:MAX_TICKETS]:
            issue = await self._get_or_none("issue", f"repos/{repo}/issues/{n}")
            if isinstance(issue, dict):
                text = (f"# {issue.get('title') or ''}\n\n{issue.get('html_url') or ''} · {issue.get('state') or ''}\n\n"
                        f"{issue.get('body') or ''}\n")
                await self._save(into, f"tickets/issue-{n}.md", text.encode("utf-8"), written)
                logins = [(u or {}).get("login") for u in (issue.get("user"), *(issue.get("assignees") or []))]
                people[f"issue-{n}"] = {"people": sorted({x for x in logins if isinstance(x, str) and x}), "text": text}
        await self._save(into, TICKET_PEOPLE, json.dumps(people, ensure_ascii=False).encode("utf-8"), [])
        comments = await self._comments_file(repo, number, skipped)
        if comments is not None:
            await self._save(into, "comments.json",
                             json.dumps(comments, indent=2, ensure_ascii=False).encode("utf-8"), written)
        meta = {
            "source": SOURCE, "change": f"{repo}#{number}", "revision": thread.ref.get("revision"),
            "repo": repo, "number": number, "sha": sha, "base_sha": snap["base_sha"],
            "standards_ref": snap["standards_ref"], "url": snap["url"],
            "title": snap["title"], "description": snap["body"], "author": snap["author"],
            "status": "merged" if snap["merged"] else "open", "public": snap["public"],
            "files": [{"path": str(f.get("filename") or ""), "status": f.get("status"),
                       "previous_path": f.get("previous_filename"), "additions": f.get("additions"),
                       "deletions": f.get("deletions")} for f in files],
            "skipped": skipped,
            "tickets_not_read": sorted(set(_TICKET_ID.findall(snap["title"]))),
        }
        await self._save(into, "change.json", json.dumps(meta, indent=2, ensure_ascii=False).encode("utf-8"), written)
        return written

    async def _comments_file(self, repo: str, number: int, skipped: list[dict]) -> Optional[list[dict]]:
        """``comments.json`` (module docstring, fetch), or None when the comments cannot be
        read (said in *skipped*)."""
        try:
            listed = await self._paged("pull_comments", f"repos/{repo}/pulls/{number}/comments")
            pending = {r.get("id") for r in await self._paged("reviews", f"repos/{repo}/pulls/{number}/reviews")
                       if r.get("state") == "PENDING"}
        except (_ApiError, SourceUnavailable) as exc:
            logger.warning("github review source: the comments of %s#%s were not read (%s)", repo, number,
                           type(exc).__name__)
            skipped.append({"path": "comments.json", "why": "the pull request's review comments could not be read"})
            return None
        rows = [c for c in listed if _int(c.get("id")) and _int(c.get("pull_request_review_id"))]
        ref_of = {c["id"]: f"review:{c['pull_request_review_id']}/comment:{c['id']}" for c in rows}
        out = []
        for c in rows:
            path = c.get("path") if isinstance(c.get("path"), str) and not _CONTROL.search(c["path"]) else ""
            line = _int(c.get("line")) or _int(c.get("original_line"))
            start = _int(c.get("start_line")) or line
            out.append({"ref": ref_of[c["id"]], "parentRef": ref_of.get(c.get("in_reply_to_id")),
                        "revision": None, "author": str((c.get("user") or {}).get("login") or ""),
                        "content": str(c.get("body") or ""),
                        "location": f"{repo}:{path}::{start}::{line}:" if path else "",
                        "importance": 0, "published": c["pull_request_review_id"] not in pending,
                        "fixed": None})
        return out

    async def _standards(self, repo: str, ref: str, into: Path, written: list[str], skipped: list[dict]) -> None:
        """AGENTS.md and .kiro/steering/** at *ref* (a commit sha, or the default branch's
        name, already URL-quoted)."""
        agents = await self._get_or_none("contents", f"repos/{repo}/contents/AGENTS.md?ref={ref}")
        if isinstance(agents, dict) and agents.get("type") == "file" and _SHA.match(str(agents.get("sha") or "")):
            data = await self._blob(repo, str(agents["sha"]), MAX_STANDARD_BYTES)
            if data is not None:
                await self._save(into, f"standards/{repo}/AGENTS.md", data, written)
        kiro = await self._get_or_none("contents", f"repos/{repo}/contents/.kiro?ref={ref}")
        steering = next((e for e in kiro if isinstance(e, dict) and e.get("name") == "steering"
                         and e.get("type") == "dir"), None) if isinstance(kiro, list) else None
        tree_sha = str((steering or {}).get("sha") or "")
        if not _SHA.match(tree_sha):
            return
        tree = await self._get_or_none("tree", f"repos/{repo}/git/trees/{tree_sha}?recursive=1")
        entries = [e for e in (tree or {}).get("tree") or [] if isinstance(e, dict) and e.get("type") == "blob"] \
            if isinstance(tree, dict) else []
        for count, e in enumerate(entries):
            rel = _safe_rel(e.get("path"))
            where = f".kiro/steering/{rel or e.get('path')}"
            if rel is None or count >= MAX_STANDARDS or not _SHA.match(str(e.get("sha") or "")):
                skipped.append({"path": where[:300], "why": "an unsafe path, or too many steering files"})
                continue
            size = e.get("size")
            data = None if isinstance(size, int) and size > MAX_STANDARD_BYTES else \
                await self._blob(repo, str(e["sha"]), MAX_STANDARD_BYTES)
            if data is None:
                skipped.append({"path": where, "why": f"not readable, or larger than {MAX_STANDARD_BYTES} bytes"})
                continue
            await self._save(into, f"standards/{repo}/{where}", data, written)

    # -- drafts -----------------------------------------------------------------------

    async def _my_pending(self, repo: str, number: int) -> list[dict]:
        await self._whoami()
        reviews = await self._paged("reviews", f"repos/{repo}/pulls/{number}/reviews")
        return [r for r in reviews if r.get("state") == "PENDING" and self._is_me(r.get("user"))]

    async def _review_comments(self, repo: str, number: int, review_id: int) -> list[dict]:
        listed = await self._paged("review_comments", f"repos/{repo}/pulls/{number}/reviews/{review_id}/comments")
        return sorted((c for c in listed if isinstance(c.get("id"), int)), key=lambda c: c["id"])

    @staticmethod
    def _plan(repo: str, files: list[dict], comments: list[ReviewComment]) -> _Plan:
        hunks = {name: _right_hunks(f.get("patch")) for name, f in ((_clean_name(f), f) for f in files) if name}
        top: list[str] = []
        inline: list[dict] = []
        slots: list[Optional[int]] = []
        prefix = f"{repo.lower()}:"
        for c in comments:
            text = str(c.body or "").strip()
            if not text:
                # its ref would name nothing GitHub holds, so publishing would always refuse
                raise SendFailed("a comment has no text")
            if c.blocking:
                text = f"**Blocking:** {text}"
            if not c.file:
                top.append(text)
                slots.append(None)
                continue
            path = c.file[len(prefix):] if c.file.lower().startswith(prefix) else c.file
            if path not in hunks:
                raise SendFailed(f"{c.file!r} is not a file this pull request changes")
            start, end = _int(c.line), _int(c.end_line) or _int(c.line)
            if start and end >= start and any(all(n in h for n in range(start, end + 1)) for h in hunks[path]):
                item = {"path": path, "body": text, "line": end, "side": "RIGHT"}
                if end > start:
                    item.update(start_line=start, start_side="RIGHT")
                slots.append(len(inline))
                inline.append(item)
            else:
                # GitHub takes an inline comment only on lines of the diff: say where instead
                where = f"{path}:{start}" + (f"-{end}" if end > start else "") if start else path
                top.append(f"`{where}`: {text}")
                slots.append(None)
        return _Plan(body="\n\n".join(t for t in top if t), inline=inline, slots=slots)

    async def post_drafts(self, thread: BotThread, comments: list[ReviewComment]) -> list[str]:
        try:
            repo, number, sha = self._target(thread)
        except ValueError as exc:
            raise SendFailed(str(exc)) from exc
        if not comments:
            return []
        try:
            snap = await self._pull(repo, number)
            if snap["sha"] != sha:
                raise SendFailed("the pull request moved on to a newer head: this revision is superseded")
            if await self._my_pending(repo, number):
                raise SendFailed("you already have a pending review on this pull request, and GitHub allows one: "
                                 "submit or delete it on GitHub first")
            files = await self._files(repo, number)
            # the lines are placed on this file list: it must be the revision's
            if (await self._pull(repo, number))["sha"] != sha:
                raise SendFailed("the pull request moved on to a newer head: this revision is superseded")
        except SourceAuthError as exc:
            raise SendFailed(str(exc), fix=exc.fix) from exc
        except (_ApiError, SourceUnavailable) as exc:
            raise SendFailed(f"could not read the pull request: {exc}") from exc
        plan = self._plan(repo, files, comments)
        body: dict = {"commit_id": sha, "comments": plan.inline}
        if plan.body:
            body["body"] = plan.body
        try:
            with self._gate.allow_writes("review_create"):
                review = await self._api("review_create", f"repos/{repo}/pulls/{number}/reviews",
                                         method="POST", body=body, write=True)
        except SourceAuthError as exc:
            raise SendFailed(str(exc), fix=exc.fix) from exc
        except _ApiError as exc:
            if 400 <= exc.status < 500:
                raise SendFailed(f"GitHub refused the review (HTTP {exc.status}): {exc}") from exc
            raise     # a server error: whether the review exists is unknown
        review_id = review.get("id") if isinstance(review, dict) else None
        if not _int(review_id) or review.get("state") != "PENDING":
            raise RuntimeError("GitHub's answer is not a pending review: the outcome is unknown")
        try:
            listed = await self._review_comments(repo, number, review_id)
        except Exception as exc:  # noqa: BLE001 - without the list there are no refs
            await self._discard(repo, number, review_id, f"its comments could not be read back ({type(exc).__name__})")
        # GitHub gives no id per comment sent: the list (in id order, which is creation
        # order) must hold exactly what was sent, in the order sent, or no ref is trusted
        if [_comment_key(c) for c in listed] != [_comment_key(i) for i in plan.inline]:
            await self._discard(repo, number, review_id,
                                "GitHub holds other comments than were sent, or in another order")
        refs = []
        for slot in plan.slots:
            refs.append(f"review:{review_id}" if slot is None else f"review:{review_id}/comment:{listed[slot]['id']}")
        return refs

    async def _discard(self, repo: str, number: int, review_id: int, why: str) -> None:
        """Remove the pending review post_drafts just created and could not return refs
        for (so the next try is not refused by GitHub's one-pending-review rule), then
        raise: SendFailed when it is gone, RuntimeError (outcome unknown) when not."""
        try:
            with self._gate.allow_writes("review_discard"):
                await self._api("review_discard", f"repos/{repo}/pulls/{number}/reviews/{review_id}",
                                method="DELETE", write=True)
        except Exception as exc:  # noqa: BLE001 - whatever stopped it, the draft is still there
            left = RuntimeError(f"{why}; the pending review {review_id} could not be removed "
                                f"({type(exc).__name__}): delete it on GitHub")
            left.refs = [f"review:{review_id}"]       # as DraftsPartlyWritten: what is there and the Bot's
            raise left from exc
        raise SendFailed(f"{why}; the pending review was removed, nothing was posted")

    async def publish_drafts(self, thread: BotThread, refs: list[str]) -> str:
        try:
            repo, number, _sha = self._target(thread)
        except ValueError as exc:
            return f"not done: {exc}"
        wanted = set(refs or ())
        if not wanted:
            return "not done: there are no drafts to publish"
        named = {m.group(1) if m else None for m in (_REF.match(str(r)) for r in wanted)}
        if None in named or len(named) != 1:
            return "not done: the refs do not name one review"
        review_id = int(named.pop())
        try:
            mine = await self._my_pending(repo, number)
            if not mine:
                return "not done: you have no pending review on this pull request"
            if len(mine) != 1 or mine[0].get("id") != review_id:
                return "not done: your pending review on this pull request is not the one the Bot wrote"
            listed = await self._review_comments(repo, number, review_id)
        except SourceAuthError as exc:
            return f"not done: {exc} ({exc.fix})"
        except (_ApiError, SourceUnavailable) as exc:
            return f"not done: could not read your pending review ({exc})"
        review_body = str(mine[0].get("body") or "")
        held = {f"review:{review_id}/comment:{c['id']}" for c in listed}
        if review_body.strip():
            held.add(f"review:{review_id}")
        if held != wanted:
            return (f"not done: your pending review holds {len(held - wanted)} comment(s) the Bot did not write "
                    f"and lacks {len(wanted - held)} it did")
        submit: dict = {"event": _EVENT}
        if review_body.strip():
            submit["body"] = review_body
        path = f"repos/{repo}/pulls/{number}/reviews/{review_id}/events"
        scope = _SUBMIT_SCOPE.set(path)
        try:
            with self._gate.allow_writes("review_submit"):
                out = await self._api("review_submit", path, method="POST", body=submit, write=True)
        except SourceAuthError as exc:
            return f"not done: {exc} ({exc.fix})"
        except _ApiError as exc:
            if 400 <= exc.status < 500:
                return f"not done: GitHub refused the submit (HTTP {exc.status}): {exc}"
            return f"unknown: {exc}"
        except Exception as exc:  # noqa: BLE001 - a timeout or a dead gh: it may have gone out
            return f"unknown: {type(exc).__name__}: {exc}"
        finally:
            _SUBMIT_SCOPE.reset(scope)
        state = out.get("state") if isinstance(out, dict) else None
        if state != "COMMENTED":
            return f"unknown: GitHub answered the submit with state {state!r}"
        try:
            after = {f"review:{review_id}/comment:{c['id']}" for c in await self._review_comments(repo, number, review_id)}
        except Exception as exc:  # noqa: BLE001 - it went out; whether alone is not known
            return ("unknown: the review was submitted, but its comments could not be read again to check that only "
                    f"the Bot's went out ({type(exc).__name__})")
        extra = after - wanted
        return "published" if not extra else \
            f"unknown: the review was submitted with {len(extra)} comment(s) the Bot did not write"

    async def comment_details(self, thread: BotThread, refs: list[str], *, text: bool = True) -> dict[str, dict]:
        """``{ref: {"fixed", "published", "content", "location", "replies"}}`` (module
        docstring, the Bots
        page's table) for *refs*: an inline comment's ``fixed`` is whether its thread is
        resolved (``fixed_share``, design §3.8; None when no thread lists it), ``published``
        False while it is part of a pending review (None likewise), its body,
        its place (``<repo>:<path>::<start>::<line>:``, None when not known) and the replies
        under it, oldest first, at most ``REPLY_MAX`` characters each; a ref of the review's
        body has no thread (``fixed`` and ``published`` None, no replies), its content is the review's body and
        its location ``TOP``. A ref the pull request does not list gets no entry. With
        *text* False only the review-threads read is made: the inline refs it lists get
        their ``fixed`` and ``published`` (no text, place or replies), a body ref none. The pull request's
        lists are reused for ``LISTS_REUSE_S`` while they hold every id asked (``_reused``)."""
        repo, number, _sha = self._target(thread)
        inline: dict[str, int] = {}
        bodies: dict[str, int] = {}
        for ref in dict.fromkeys(str(r) for r in refs):
            match = _REF.match(ref)
            if match and match.group(2):
                inline[ref] = int(match.group(2))
            elif match:
                bodies[ref] = int(match.group(1))
        out: dict[str, dict] = {}
        if inline:
            ids = set(inline.values())
            states = await self._reused("threads", repo, number, lambda: self._thread_states(repo, number),
                                        lambda got: ids <= set(got))
            if not text:
                return {ref: {**states[cid], "content": "", "location": None, "replies": []}
                        for ref, cid in inline.items() if cid in states}
            listed = await self._reused("comments", repo, number, lambda: self._paged(
                "pull_comments", f"repos/{repo}/pulls/{number}/comments"),
                lambda got: ids <= {c.get("id") for c in got})
            listed = [c for c in listed if _int(c.get("id"))]
            by_id = {c["id"]: c for c in listed}
            for ref, cid in inline.items():
                c = by_id.get(cid)
                if c is None and cid not in states:
                    continue
                out[ref] = self._detail(repo, {**(c or {}), "id": cid}, listed, states)
        if bodies and text:
            listed = await self._reused("reviews", repo, number, lambda: self._paged(
                "reviews", f"repos/{repo}/pulls/{number}/reviews"),
                lambda got: set(bodies.values()) <= {r.get("id") for r in got})
            reviews = {r.get("id"): r for r in listed}
            for ref, rid in bodies.items():
                if rid in reviews:
                    out[ref] = {"fixed": None, "published": None, "content": str(reviews[rid].get("body") or ""),
                                "location": "TOP", "replies": []}
        return out

    @staticmethod
    def _detail(repo: str, c: dict, listed: list[dict], states: dict[int, dict[str, bool]]) -> dict:
        """An inline comment as ``comment_details`` gives it; *listed*: every one of the pull
        request, its answers among them."""
        path = c.get("path") if isinstance(c.get("path"), str) and not _CONTROL.search(c["path"]) else ""
        line = _int(c.get("line")) or _int(c.get("original_line"))
        start = _int(c.get("start_line")) or line
        replies = sorted((r for r in listed if r.get("in_reply_to_id") == c["id"]),
                         key=lambda r: (str(r.get("created_at") or ""), r["id"]))
        return {**states.get(c["id"], {"fixed": None, "published": None}),
                "content": str(c.get("body") or ""),
                "location": f"{repo}:{path}::{start}::{line}:" if path and line else None,
                "replies": [{"author": str((r.get("user") or {}).get("login") or ""),
                             "text": str(r.get("body") or "")[:REPLY_MAX]} for r in replies]}

    async def _reused(self, kind: str, repo: str, number: int, read: Callable[[], Any],
                      holds: Callable[[Any], bool]) -> Any:
        """*read()*'s answer, reused for ``LISTS_REUSE_S`` per (kind, pull request) while it
        *holds* every id asked (a comment written since, here or on another machine, makes
        it read again); a read that raises is not kept."""
        key = (kind, repo, number)
        hit = self._lists.get(key)
        if hit is not None and time.monotonic() - hit[0] < LISTS_REUSE_S and holds(hit[1]):
            return hit[1]
        got = await read()
        self._lists[key] = (time.monotonic(), got)
        while len(self._lists) > LISTS_MAX:
            self._lists.pop(next(iter(self._lists)))
        return got

    async def _thread_states(self, repo: str, number: int) -> dict[int, dict[str, bool]]:
        """``{comment id: {"fixed": its review thread resolved, "published": not part of a
        pending review}}`` from the review-threads read."""
        owner, name = repo.split("/", 1)
        states: dict[int, dict[str, bool]] = {}
        after = None
        for _page in range(MAX_PAGES):
            data = await self._api("review_threads", "graphql", method="POST", body={
                "query": _THREADS_QUERY,
                "variables": {"owner": owner, "name": name, "number": number, "after": after}})
            threads = ((((data or {}).get("data") or {}).get("repository") or {}).get("pullRequest") or {}) \
                .get("reviewThreads") or {}
            for node in threads.get("nodes") or []:
                for c in ((node or {}).get("comments") or {}).get("nodes") or []:
                    if isinstance((c or {}).get("databaseId"), int):
                        states[c["databaseId"]] = {"fixed": node.get("isResolved") is True,
                                                   "published": c.get("state") != "PENDING"}
            info = threads.get("pageInfo") or {}
            if not info.get("hasNextPage") or not isinstance(info.get("endCursor"), str):
                break
            after = info["endCursor"]
        return states


def install(options: Optional[dict] = None) -> GitHubReviewSource:
    """Register the GitHub review source (``options``: ``hostname`` for GHES,
    ``merged_lookback_hours``) with the ``code_review`` input."""
    adapter = GitHubReviewSource(options)
    register_review_source(SOURCE, adapter)
    return adapter
