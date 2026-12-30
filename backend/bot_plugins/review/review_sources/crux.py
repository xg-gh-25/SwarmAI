"""The ``crux`` review source: changes waiting for the person's review in the internal
code-review system, read and commented on through an MCP server (``builder-mcp`` by
default, ``options["server_id"]``). Design: ``docs/design/2026-12-08-bots-review.md``
§3.1, §3.7, §4, the §8 contract and the §9 / §9.1 tool shapes.

**Calls.** Every MCP call goes through ``_invoke``, which checks it against a fixed list
before it starts a server or sends anything (``CallRefused``):

- ``CodeReviewReadActions`` with ``action`` ``get-cr-info``, ``get-cr-comments`` or
  ``get-approval-status`` (arguments ``action``, ``cr``, ``revision`` only). ``get-revisions-by-review`` is not
  called: it carries no diff, files or tip commit (§9.1), and ``get-cr-info`` already gives
  the latest revision, its state and its last update;
- ``ReadInternalWebsites`` with one URL on the review host (``options["host"]``): the
  person's reviewer queue page (``/reviews/to-user/<alias>``), their own queue page
  (``/reviews/from-user/<alias>``, only while ``options["own_changes"]`` is on), both
  with the alias and host of the options (or of the one read ``set_alias`` makes) and
  exactly the queue's query parameters, a change's review page
  (``/reviews/CR-<n>?include-all-comments=true&diffConfig=all``), or a blob of one of the
  change's own packages: at the reviewed revision's tip commit, only while that change
  is being fetched (``fetch``), or on the branch the change goes to, only while
  ``file_now`` reads that one file;
- ``TaskeiGetTask`` with one argument whose value is a ticket id;
- ``CRAddComment`` with ``publish: false`` (its place a ``location``), and
  ``CodeReviewWriteActions create-comment`` with ``importance: 1`` (a blocking draft: it is
  written unpublished; a file-level one names its place with ``packageName``, ``file``,
  ``line`` and ``endLine``, all four or none, as that tool takes no ``location``), only
  inside ``post_drafts`` and only on the thread's own change and revision;
- ``CodeReviewWriteActions publish-comments`` only inside ``publish_drafts``, after its
  exact-refs check, on the thread's own change and revision. The executor calls it only for
  a Bot whose comments the person chose to have published (``bot_plugins.review.review``). Nothing is
  resolved: that stays the person's, and every other ``CodeReviewWriteActions`` action is
  refused.

**Following** (design §3.10). ``followups(bot_id, follow)`` looks at each change the Bot
follows (``bot_plugins.review.review.following``): ``get-cr-info`` (merged, or abandoned: ``_status``) and ``get-approval-status`` (approved: its
``allApprovals`` names someone; its ``approved`` only says the approval rules are met, true
with nobody approving where no reviewer is required, so it is not read; measured 2026-12-09;
an answer in another shape keeps the change followed) make a stop, carrying the revision it was seen at; one change that cannot be read is left for
the next wake and the others go on, and so is one whose status word is not known; a change that has moved to a newer revision is left to that
revision's review; otherwise a reply under one of the Bot's open refs (``parentRef``, read
with ``get-cr-comments`` for each revision those refs name and the latest) by someone other
than the person, that no finished review saw, makes one follow-up thread
(``<source>:<change>@<revision>~<n>``); a comment already fixed has no replies to follow.
``outstanding`` counts those follow-up threads with the Bot's stable revisions, so a
reply alone wakes the Bot, and it keeps waking it until a finished review saw the reply
(``answered`` in the Bot's own ledger): this source keeps no record of what it woke a Bot
for.
**A change's status** (``_status``) is ``get-cr-info``'s ``merged`` flag, else its status
word, compared upper-cased: ``MERGED_STATUSES`` (the site says ``SHIPPED``, also before the
flag is set) is merged, ``ABANDONED_STATUSES`` (``CANCELED``) is abandoned, ``OPEN_STATUSES`` open, and any other word ``unknown``, never open
(``bot_plugins.review.sources.unknown_status`` logs it once). An abandoned change is not pending either.
**The Bots page's table** (``bot_plugins.review.review_table``) asks ``change_state(thread)``: the
change's status, its current ``revision``, who approved it (``approved_by``,
``get-approval-status``, as Following reads it), with its ``title``
(``summary``), ``author`` (its id) and ``created_at`` when ``get-cr-info`` gives them, for
a merged or abandoned one ``changed_at`` (``lastUpdatedAt``), and
``comment_details`` (each of the Bot's comments: fixed or not, its ``content`` and
``location``, and the replies under it, the rows whose ``parentRef`` is its ref, from
``get-cr-comments``). A thread's facts carry the change's
``created_at`` (``get-cr-info``'s ``createdAt``, epoch seconds, as an ISO UTC time) when
the answer has it.
It also asks ``queue`` (the reviewer queue page with ``canceled=true``, one read a round:
the status, title, author and approvers of every change of the week, also of those no Bot
reviewed; the same read the checks make), ``change_state``'s ``gates`` (the approval rules and the required checks that
have not passed), ``approvers_at`` (who approved an older revision) and ``own_comments``
(what the person wrote by hand).
**After the merge** (``bot_plugins.review.review_after_merge``): ``file_now(thread, file)`` is the
file on the package's ``destinationBranch`` (``get-cr-info``), a blob read as any other
(the address of a blob on a branch is assumed, not measured: a read that fails is "cannot
tell"); ``changes_named`` the merged changes among the ``CR-`` ids a reply names (at most
``MAX_NAMED``) that touch the file's package.
**Queue.** The queue is the person's reviewer queue page (``to-user``) and, when
``options["own_changes"]`` is on (off by default), also their own queue page
(``from-user``: the changes they authored, which never appear in the reviewer queue). Both
are read for the same days and their rows are merged by change id (a change in both, the
person being its author and a watcher, is one change, never reviewed twice); every rule
below (stability, ``options.packages``, the cursor, the per-change state) applies to the
merged rows alike, so turning the option on brings the person's own changes that are
already stable and inside a Bot's floor (and the queue's look-back) at its next wake. ``parse_queue`` reads either page's markdown table by column name
(``ID``, ``Revision``, ``Status``; every other column is ignored, so the own page's table,
which has no ``Author`` column, reads the same; a ``|`` inside a link's text, as a title's
unescaped one, is not a cell border: ``_cells``), checks that every row has the header's
cell count and that the row count equals the page's ``cr_count``. A page it does not
recognise raises ``QueueFormatError`` and never reads as "nothing new", whichever of the
two it is; a page with no table is an empty queue only when its ``cr_count`` says 0.

**Identity and host.** The person's alias names the queue page and tells their own drafts
apart; the review host is where every page is read. None of the calls above says who the
caller is or where the review system lives, so the person enters both once in the source
options (``set_alias``, validated by one read of the queue, both pages when
``own_changes`` is on) and they are read only from there
(``options["alias"]``, ``options["host"]``), never from an environment variable or the OS
user. The repository names no review host.

**When a revision is pending** (§3.7): its change is merged, or it was made at least
``STABLE_S`` ago. When it was made is ``get-cr-info``'s ``createdAt``, its latest revision's own
(measured 2026-12-30 on a change of four revisions); without it, no later than it was first seen
here. What touches the change after that (a check, an approval, a comment moves
``lastUpdatedAt``) does not make the wait start over. One found too new is told to the runtime
with the seconds left (``next_look``).
**Which ones** (``_scan``): every open change the page may ask the person about
(``_waits_for_person``), whenever its revision was made. Of the rest (merged, the person's own,
approved by them already) only what is new: last updated after the Bot's floor, which is per Bot
(``FIRST_RUN_S``, 24 hours, before its first read, and never more than 24 hours back while its
cursor is None), and for a Bot whose person wants every change of this queue reviewed
(``every_since``, the moment they confirmed it) a revision made at or after that moment, so that
the merge of one that was there already does not make it new. Such a Bot gets the whole queue,
whatever the packages; else ``options["packages"]``, when given, keeps only changes touching one of them.
**How often** (``pace``): the list is one read, shared by the check, the wake and the page's
round; ``get-cr-info`` is asked once per revision, and once more by the wake that takes it. A
followed change's replies move nothing the list shows, so they are read once per
``FOLLOW_EVERY_S``. A rate limit makes all of it quiet for a while.
The small read state (what was learned of each queued change's revision, each Bot's floor) is
kept in the app data dir (``state_dir``), never in
the workspace. It holds nothing about what a Bot was woken for or reviewed: that is the
Bot's cursor, in its ledger (``bot_plugins.review.review.handled``).

**Online and outstanding** (design 2026-12-14-bots-restart-reconcile R1): ``connect``
starts the server and reads the queue once, the same rows ``outstanding``
reads (``LOOKBACK_DAYS``), so a connect that succeeds never reports a queue healthy that a
check cannot read (a sign-in that expired raises
``SourceAuthError``); ``outstanding(bot_id, done, follow=..., stable_after_s=...)`` says
whether anything waits (it stops at the first stable revision newer than *done*, else
counts the follow-up threads of *follow*; a scan cut short keeps its progress), from the
queue, ``get-cr-info`` and the followed changes' comments only (no review page, no blob).

**The review page** (§9.1) is the one read that carries the diff, the tip commits and the
comments. It is not pinned to a revision (no query is known to pin it), so its
``revision`` must equal the revision being reviewed: otherwise ``RevisionMoved`` (a
``SourceUnavailable``) is raised and nothing is written; ``pending`` skips such a change
until the next read. Per package: changed files are ``packageDiffs[pkg][].filePath``
(taken as the reviewed revision against the change's base), its diff text the entry's
``diff``, its tip commit ``branches[0].branch.tip_commit`` of the snapshot entry whose
``package_name`` is the package, its base commit that entry's ``base_commit``. A package
with diffs and no tip commit raises (files are never read from a branch name). A file
whose diff has a ``+++ /dev/null`` line before its first hunk is deleted and is not read;
a changed file the tip commit does not have is not written either. The page's ``friendly_*`` HTML fields and its
``approval_map`` are never read.

**Blobs** are read as raw text, never parsed: a read starts with ``File: <url>``,
``Lines: <n>``, ``Chars: <n>`` and a blank line, and exactly that header is stripped
(``strip_blob_header``); a read without it, or whose content is not ``Chars`` long or
does not have ``Lines`` lines (either way of counting the last one), raises (a truncated
file is never reviewed as whole). ``Chars`` counts UTF-16 code units (measured
2026-12-08 on files with characters outside the Basic Multilingual Plane). A file too
large for one read comes back as an outline (``Mode: syntax``, no content) or as a
preview of its first lines (``Content too large for full display``); it is then read in pages of ``LINES_PAGE`` lines (``#L<a>-L<b>``, ``Mode: lines``, numbered
``<n>:<line>``, ``read_by_lines``): each page must start where asked, hold exactly its
lines numbered in order and be ``snippet`` units long, every page must give the same
total, and the lines joined with newlines must be ``Chars`` units long. A blob is recognised only by its header at the very start of
the reply as sent (or of the server's ``{"content": {"status", "content"}}`` string); a
blob read inside an ``<untrusted_content>`` wrapper is refused, as the shared unwrapping
strips the file's whitespace (§9.1 measured blob reads without a wrapper). Every reply,
of every call, is read as sent and unwrapped only when the wrapper opens it (its tag
before the first character of data), so a wrapper tag inside data is inert. On a blob
URL the reading tool's own hint before the header of a too-large read ("To read specific
sections, append a line range to the URL:" and its indented links, ``_READ_HINT``) is
dropped first, and only when the header follows it at once.

**Fetch** writes exactly §8's layout under *into*: ``change.json``, ``diff.patch`` (the
packages' diffs joined in page order), ``files/<package>/<path>`` (every changed file but
a deleted one or a binary one, at the tip commit; a binary file, whose diff the page
cannot show, is named in ``change.json``'s ``binary_files`` and never read), ``standards/<package>/AGENTS.md`` and
``standards/<package>/.kiro/steering/**`` read at the package's base commit, never at the
tip, so nothing the author wrote in any revision is a standard (both optional: absent is
skipped, and a package without a base commit gets none; the author's edit of one is under
``files/``),
``tickets/<id>.md`` for ids matching ``[A-Z]+-\\d+`` in the title other than ``CR-``
change ids (at most ``MAX_TICKETS`` read; one that cannot be read is skipped), and
``comments.json`` (the page's ``allComments`` of the reviewed revision and earlier, with
``ref``, ``revision``, ``author``, ``content``, ``location``, ``importance``,
``published``, ``fixed`` only, and ``parentRef`` on a reply). Beside them, not among the paths
returned, ``ticket-people.json`` (``bot_plugins.review.sources.TICKET_PEOPLE``): each ticket's people, the
``username`` of its ``assignee``, ``onBehalfOf`` (the requester) and ``creator`` (a display
``name`` names nobody), and its own fields only (``_TICKET_OWN``: nothing of a linked ticket);
the core deletes it before the review session starts. A comment repeating a run of
a ticket's text is not this module's to stop: the core executor's ticket-quote check drops
it before drafting (design §3.3). The steering folder is read through its blob page, whose links inside the
folder (absolute, host-relative or relative) name its entries; that page shape is
assumed, and a page naming no entry is logged. No link in the description, the comments
or anywhere else is followed.

**Failures.** An expired login raises ``SourceAuthError(fix=AUTH_FIX)``. A draft write
that fails after a draft was written, or gets no clear answer, raises
``DraftsPartlyWritten`` carrying the refs written so far and whether a draft without a
ref may exist (``unknown``). ``publish_drafts`` never raises for an outcome:
``"published"``, ``"not done: <why>"`` or ``"unknown: <why>"`` (never retried here). As
``publish-comments`` takes no refs, a draft the person writes between the check and the
publish goes out too; ``publish_drafts`` reads the comments again afterwards and returns
``unknown`` naming it. Every MCP call waits up to the product hang guard
(``mcp_stdio_client.MCP_HANG_S``), never a tighter cap: a slow read is an answer, and a
draft write cut by a cap would leave its outcome unknown. The Bot runtime's own bounds
(a poll, a connect, a live read) are shorter: when one ends a call, the client stops the
server (a cancelled request), so a hung server is never reused by the next call.

Key public symbols: ``CruxReviewSource``, ``parse_queue``, ``QueueRow``,
``QueueFormatError``, ``RevisionMoved``, ``CallRefused``, ``DraftsPartlyWritten``,
``strip_blob_header``, ``install``, ``set_alias``, ``load_options``.
"""
from __future__ import annotations

import asyncio
import contextvars
import dataclasses
import json
import logging
import os
import re
import socket
import tempfile
import time
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path, PurePosixPath
from typing import Any, Callable, Iterator, Optional
from urllib.parse import parse_qsl, quote, unquote, urljoin, urlsplit

from bot_plugins.review.sources import (
    REPLY_MAX, TICKET_PEOPLE, ItemUnreadable, ReviewComment, register_review_source, review_sources, unknown_status,
)
from core import executors
from core.bots.inputs import BotThread
from core.messages.sources.base import SourceAuthError
from bot_plugins.review.review_sources.pace import Pace, soonest
from core.messages.sources.common import (
    RateLimited, SourceUnavailable, looks_like_auth_failure, rate_limit_from_text,
)
from core.mcp_stdio_client import MCP_HANG_S

logger = logging.getLogger(__name__)

SOURCE = "crux"
DEFAULT_SERVER = "builder-mcp"
# The review system's own sign-in command; the server signs in with it (design §9).
AUTH_FIX = "run mwinit -f"
#: a revision made this long ago is stable
STABLE_S = 600
#: how often the changes the Bot follows are read for replies: nothing the queue shows moves
#: when somebody replies, so each costs its own reads
FOLLOW_EVERY_S = 300
#: how long a change that is cancelled, though its row in the queue does not say so yet, is not
#: asked about again
GONE_FOR_S = 300
#: how many changes one ``pending`` gives, the last moved first: each costs reads of its own, and a
#: read the site refuses gives none, so a long backlog read at once would never be reviewed. The
#: wake asks again while it reviews
TAKES = 12
#: how far back the first queue read looks
FIRST_RUN_S = 24 * 3600
#: how far back a queue read looks, and how lately an open change must have moved to be
#: reviewed whenever it was made (the page's own window, ``review_table.DAYS``)
LOOKBACK_DAYS = 7
MAX_TICKETS = 5
MAX_TICKET_TRIES = 10
STEERING = ".kiro/steering"
STEERING_DEPTH = 3
MAX_STEERING_FILES = 50
MAX_STEERING_READS = 80

READ_ACTIONS = frozenset({"get-cr-info", "get-cr-comments", "get-approval-status"})
#: get-cr-info statuses of a change given up on (CANCELED is measured, the others not)
ABANDONED_STATUSES = frozenset({"CANCELED", "CANCELLED", "DISCARDED", "ABANDONED", "CLOSED", "WITHDRAWN"})
#: of one merged (measured: the queue page's word, and ``get-cr-info``'s, also before its
#: ``merged`` flag is set)
MERGED_STATUSES = frozenset({"SHIPPED", "MERGED"})
#: and of one still in review (OPEN is measured; the queue page lists open and pending ones)
OPEN_STATUSES = frozenset({"OPEN", "PENDING"})
#: changes one reply may name (``changes_named``)
MAX_NAMED = 3
_COMMENT_REF = re.compile(r"r([1-9]\d{0,6})p[1-9]\d{0,9}", re.ASCII)
#: every MCP tool this source may name; anything else is refused before any I/O
ALLOWED_TOOLS = frozenset({
    "CodeReviewReadActions", "ReadInternalWebsites", "TaskeiGetTask",
    "CRAddComment", "CodeReviewWriteActions",
})
_QUEUE_PARAMS = frozenset({"open", "pending", "shipped", "start_time", "end_time"})
#: what the page's table asks of the reviewer queue besides: the cancelled ones (``queue``)
_WITH_CANCELED = "canceled"
_PAGE_QUERY = (("include-all-comments", "true"), ("diffConfig", "all"))
#: who a ticket says may know it, and the fields that are its own (measured 2026-12-30:
#: ``TaskeiGetTask`` answers ``{"task": {...}}``; related, parent and sub tasks are others')
_TICKET_PEOPLE = ("assignee", "onBehalfOf", "creator")
_TICKET_OWN = ("shortId", "name", "description", "status", "type", "priority", "comments")
_COMMENT_KEYS = ("ref", "revision", "author", "content", "location", "importance", "published", "fixed")
#: how ``CodeReviewWriteActions create-comment`` names a file-level comment's place (it
#: takes no ``location``; measured 2026-12-09)
_BLOCKING_TARGET = ("packageName", "file", "line", "endLine")
# the ids, dates and ranges the call check admits are ASCII only (``\d`` alone also
# matches other scripts' digits)
_CHANGE = re.compile(r"CR-\d+", re.ASCII)
_NAMED = re.compile(r"(?<![A-Za-z0-9-])CR-\d+(?![\w-])", re.ASCII)
_BRANCH = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}")
_TICKET = re.compile(r"[A-Z]+-\d+", re.ASCII)
_ALIAS = re.compile(r"[a-z0-9][a-z0-9_-]{0,63}")
_HOSTNAME = re.compile(r"(?=.{1,253}\Z)[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+")
_PACKAGE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}")
_SHA = re.compile(r"[0-9a-f]{40}(?:[0-9a-f]{24})?")
_DATE = re.compile(r"\d{4}-\d{2}-\d{2}", re.ASCII)
_NOT_FOUND = re.compile(r"\b404\b|not found|does not exist|no such", re.I)
_BLOB_HEAD = re.compile(r"File: [^\n]*\nLines: (\d+)\nChars: (\d+)\n\n")
#: a read too large for one answer, read by lines instead: an outline (no content) or a
#: preview of its first lines (both measured 2026-12-08)
_OUTLINE_HEAD = re.compile(r"File: [^\n]*\n(?:Mode: syntax\b|Content too large\b)")
#: one page of a read by lines (``#L<a>-L<b>``)
_LINES_HEAD = re.compile(r"File: [^\n]*\nMode: lines \((\d+)-(\d+)\)\nTotal lines: (\d+)\n"
                         r"Chars: (\d+) \(snippet: (\d+) chars\)\nContentByLineNumber:\n")
#: any blob read, recognised at the very start of the reply as sent
_ANY_BLOB = re.compile(r"File: [^\n]*\n(?:Lines: \d+\nChars: \d+\n\n|Mode: |Content too large\b)")
#: the reading tool's hint printed before the header of a read too large for one answer
#: (measured 2026-12-17: an outline of a 1,023-line file came back as this hint, two
#: indented line-range links, then ``File: ...``); it is dropped on a blob URL only, and
#: only when the header follows it at once, so what is left is still read from its start
_READ_HINT = re.compile(r"To read specific sections, append a line range to the URL:\n"
                        r"(?:  [^\n]*\n){1,4}(?=File: )")
_LINE_RANGE = re.compile(r"L([1-9]\d{0,6})-L([1-9]\d{0,6})", re.ASCII)
_BLOB_PATH = re.compile(r"/packages/[^/]+/blobs/[^/]+/--/.+")
#: lines asked for in one page of a read by lines
LINES_PAGE = 1000
_WRAP_TAG = re.compile(r"<untrusted_content(?:_[A-Za-z0-9]+)?(?=[\s>/])", re.I)
_DATA_START = re.compile(r"[{\[|]")
_DELETED = re.compile(r"(?m)^\+\+\+ /dev/null(?:[\t ].*)?\r?$")
#: a file diff the review page cannot show as text (measured 2026-12-14: a changed PNG's
#: ``diff`` is exactly ``Cannot show diff: BINARY``), or git's own binary forms
_BINARY = re.compile(r"(?m)\ACannot show diff: BINARY\s*\Z|^(?:Binary files .* differ|GIT binary patch)\r?$")


class CallRefused(PermissionError):
    """A call outside this source's fixed list; raised before any I/O."""


class QueueFormatError(SourceUnavailable):
    """The queue page is not in a shape this source reads (never "nothing new")."""


class RevisionMoved(SourceUnavailable):
    """The review page shows another revision than the one being reviewed."""


class ServerError(SourceUnavailable):
    """The server answered a call with an error that is not an expired login."""


class DraftsPartlyWritten(RuntimeError):
    """A draft write failed after ``refs`` were written (possibly none). ``unknown``: the
    failing write got no clear answer, so a draft without a ref may exist on the revision
    (``publish_drafts`` then refuses until the person removes or publishes it); never
    write the same comments again blindly."""

    def __init__(self, message: str, refs: list[str], *, unknown: bool) -> None:
        super().__init__(message)
        self.refs = list(refs)
        self.unknown = unknown


@dataclass(frozen=True)
class QueueRow:
    change: str
    revision: int
    status: str
    title: str = ""
    author: str = ""
    approved_by: tuple[str, ...] = ()       # of this revision
    updated_at: Optional[str] = None        # ISO; None when the page's time is not one read here
    asked: bool = True      # from the reviewer queue; False: only from the person's own page


@dataclass(frozen=True)
class _Change:
    change: str
    revision: int           # latestRevision
    merged: bool
    updated_at: float
    summary: str
    description: str
    author: str
    packages: tuple[str, ...]
    status: str = ""        # get-cr-info's status, upper-cased (OPEN, SHIPPED, ...)
    created_at: Optional[float] = None    # get-cr-info's createdAt: the latest revision's, when given
    branches: tuple[tuple[str, str], ...] = ()     # (package, the branch it goes to)


@dataclass(frozen=True)
class _PackageRevision:
    name: str
    commit: str                            # the tip commit of the reviewed revision
    files: tuple[tuple[str, str], ...]     # (path, its diff)
    base: str = ""                         # the commit the change is based on ("" when not given)


@dataclass(frozen=True)
class _Page:
    revision: int
    packages: tuple[_PackageRevision, ...]
    comments: tuple[dict, ...]             # allComments, as the page gives them


# what the current task may read or write (``_check``); contextvars, so concurrent wakes
# of different Bots never share a scope
_FETCH_SCOPE: contextvars.ContextVar[Optional[dict[str, frozenset[str]]]] = contextvars.ContextVar("crux_fetch", default=None)
_FILE_SCOPE: contextvars.ContextVar[Optional[tuple[str, str, str]]] = contextvars.ContextVar("crux_file", default=None)
_WRITE_SCOPE: contextvars.ContextVar[Optional[tuple[str, int, str]]] = contextvars.ContextVar("crux_write", default=None)
_IDENTITY_TRIAL: contextvars.ContextVar[Optional[tuple[str, str]]] = contextvars.ContextVar("crux_identity", default=None)


# ---------------------------------------------------------------------------
# The queue page
# ---------------------------------------------------------------------------

def _cells(line: str) -> list[str]:
    """The cells of a table row. A ``|`` separates cells only outside a link's text: the
    queue page puts a change's title in a link and leaves a ``|`` in it unescaped
    (measured 2026-12-23: a title "rows are A | B | C | D" made a 10-cell row under a
    7-cell header), while it escapes the brackets a title holds (``\\[``), so an unescaped
    ``[`` ... ``]`` is link syntax. An escaped character (``\\|``) never separates; an
    unclosed ``[`` keeps the rest of the row in one cell, so the row's count is wrong and
    the page is refused, never read short."""
    body = line.strip()
    if body.startswith("|"):
        body = body[1:]
    if body.endswith("|") and not body.endswith("\\|"):
        body = body[:-1]
    cells: list[str] = []
    cur: list[str] = []
    depth = 0
    i = 0
    while i < len(body):
        ch = body[i]
        if ch == "\\" and i + 1 < len(body):
            cur.append(body[i:i + 2])
            i += 2
            continue
        if ch == "[":
            depth += 1
        elif ch == "]" and depth:
            depth -= 1
        elif ch == "|" and not depth:
            cells.append("".join(cur).strip())
            cur = []
            i += 1
            continue
        cur.append(ch)
        i += 1
    cells.append("".join(cur).strip())
    return cells


#: a page's time, after its words for how long ago: ``2026-12-08 01:39:01 PST``
_TOUCHED = re.compile(r"(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}) (PST|PDT|UTC)", re.ASCII)
_ZONES = {"PST": "-0800", "PDT": "-0700", "UTC": "+0000"}


def _cell_text(cell: str) -> str:
    """A cell's text: a link's words without the link (a cell is one link or none), no escapes."""
    link = re.fullmatch(r"\[(.*)\]\[\d+\]", cell)
    text = link.group(1) if link else cell
    return re.sub(r"\\(.)", r"\1", text).strip()


def _touched(cell: str) -> Optional[str]:
    m = _TOUCHED.search(cell)
    try:
        return datetime.strptime(f"{m.group(1)} {_ZONES[m.group(2)]}", "%Y-%m-%d %H:%M:%S %z") \
            .astimezone(timezone.utc).isoformat() if m else None
    except ValueError:
        return None


def _cr_count(markdown: str) -> int:
    m = re.search(r"\*\*Metadata:\*\*\s*(\{.*\})", markdown)
    if not m:
        raise QueueFormatError("queue page: no Metadata line with cr_count")
    try:
        meta = json.loads(m.group(1))
        count = re.search(r"\d+", str(meta["cr_count"]))
    except (ValueError, KeyError, TypeError) as exc:
        raise QueueFormatError("queue page: unreadable cr_count") from exc
    if not count:
        raise QueueFormatError("queue page: unreadable cr_count")
    return int(count.group(0))


def parse_queue(markdown: str) -> list[QueueRow]:
    """The rows of a queue page, the reviewer queue's or the person's own (module
    docstring). Raises ``QueueFormatError`` on anything it does not recognise."""
    text = markdown or ""
    count = _cr_count(text)
    lines = text.splitlines()
    header_at = None
    for i, line in enumerate(lines):
        if line.strip().startswith("|"):
            cells = _cells(line)
            if {"ID", "Revision", "Status"} <= set(cells):
                header_at = i
                break
    if header_at is None:
        if count == 0 and not any(line.strip().startswith("|") for line in lines):
            return []
        raise QueueFormatError("queue page: no table with ID, Revision and Status columns")
    header = _cells(lines[header_at])
    if header_at + 1 >= len(lines) or not all(
            re.fullmatch(r":?-{3,}:?", c) for c in _cells(lines[header_at + 1])):
        raise QueueFormatError("queue page: the table has no separator line")
    col = {name: header.index(name) for name in ("ID", "Revision", "Status")}
    rows: list[QueueRow] = []
    for line in lines[header_at + 2:]:
        if not line.strip().startswith("|"):
            break
        cells = _cells(line)
        if len(cells) != len(header):
            raise QueueFormatError(f"queue page: a row has {len(cells)} cells, the header {len(header)}")
        change = _CHANGE.search(cells[col["ID"]])
        revision = re.match(r"\[?\s*(\d+)\s*\]?", cells[col["Revision"]])
        status = cells[col["Status"]].split()
        if not change or not revision or not status or not re.fullmatch(r"[A-Z_]+", status[0]):
            raise QueueFormatError("queue page: a row's ID, Revision or Status is unreadable")
        # what only the page's table shows: a column that is not there is empty, never an error
        more = {name: cells[header.index(name)] if name in header else ""
                for name in ("Summary", "Author", "Approved by", "Last touched")}
        # the names come after the page's own mark (``__ alice, bob``)
        names = re.sub(r"^_+\s+", "", more["Approved by"]).split(",")
        rows.append(QueueRow(change.group(0), int(revision.group(1)), status[0], _cell_text(more["Summary"]),
                             _cell_text(more["Author"]), tuple(n for n in map(_cell_text, names) if n),
                             _touched(more["Last touched"])))
    if len(rows) != count:
        raise QueueFormatError(f"queue page lists {len(rows)} rows but cr_count says {count}")
    return rows


def _newest(rows: list[QueueRow]) -> list[QueueRow]:
    """One row per change, its newest revision's (one page may list a change twice, for the
    person as reviewer and as watcher)."""
    latest: dict[str, QueueRow] = {}
    for row in rows:
        if row.change not in latest or row.revision >= latest[row.change].revision:
            latest[row.change] = row
    return list(latest.values())


def _queue_days(now: float, back: timedelta) -> tuple[str, str]:
    """The queue's ``start_time`` and ``end_time`` for a read looking *back* from *now*:
    a day of margin on each side."""
    today = datetime.fromtimestamp(now, tz=timezone.utc)
    return ((today - back - timedelta(days=1)).strftime("%Y-%m-%d"),
            (today + timedelta(days=1)).strftime("%Y-%m-%d"))


#: the reviewer queue page and the person's own queue page (module docstring, Queue)
TO_USER = "to-user"
FROM_USER = "from-user"


def queue_url(host: str, alias: str, start: str, end: str, *, page: str = TO_USER, canceled: bool = False) -> str:
    """The queue page *page* (``TO_USER`` or ``FROM_USER``) of *alias* on *host*; *canceled*:
    with the cancelled changes too."""
    if page not in (TO_USER, FROM_USER):
        raise ValueError(f"crux: no queue page {page!r}")
    return (f"https://{host}/reviews/{page}/{alias}?open=true&pending=true&shipped=true"
            f"{'&canceled=true' if canceled else ''}&start_time={start}&end_time={end}")


def review_url(host: str, change: str) -> str:
    """The change's page for a person (also the thread's ``url``)."""
    return f"https://{host}/reviews/{change}"


def page_url(host: str, change: str) -> str:
    """The change's review page with every comment and the whole diff (§9.1)."""
    return f"{review_url(host, change)}?" + "&".join(f"{k}={v}" for k, v in _PAGE_QUERY)


def blob_url(host: str, package: str, commit: str, path: str) -> str:
    return f"https://{host}/packages/{package}/blobs/{commit}/--/{quote(path, safe='/')}"


def _units(text: str) -> int:
    """*text*'s length in UTF-16 code units, the unit the server's ``Chars`` counts."""
    return len(text.encode("utf-16-le", "surrogatepass")) // 2


def _holds(body: str, chars: int) -> bool:
    """*body* is *chars* UTF-16 code units long."""
    return _units(body) == chars


def strip_blob_header(text: str) -> str:
    """A blob read's content without its ``File`` / ``Lines`` / ``Chars`` header (module
    docstring). Raises ``SourceUnavailable`` when the header is missing or the content is
    not the size it says: exactly ``Chars`` UTF-16 code units long and ``Lines`` lines
    (newlines, as ``wc -l`` counts, or one more, a split on newlines), so a read cut
    anywhere, even inside its last line, is refused."""
    m = _BLOB_HEAD.match(text or "")
    if not m:
        raise SourceUnavailable("crux: a blob read did not start with its File/Lines/Chars header")
    body = text[m.end():]
    if not _holds(body, int(m.group(2))):
        raise SourceUnavailable(f"crux: a blob read says {m.group(2)} chars but holds {len(body)}")
    newlines = body.count("\n")
    if int(m.group(1)) not in (newlines, newlines + 1):
        raise SourceUnavailable(f"crux: a blob read says {m.group(1)} lines but holds {newlines} newlines")
    return body


def lines_page(text: str, first: int, last: int) -> tuple[list[str], int, int]:
    """The lines of one page of a read by lines (``#L<first>-L<last>``) with the file's
    total line count and ``Chars``. Raises ``SourceUnavailable`` unless the page says it
    is that range, is ``snippet`` UTF-16 units long and holds exactly the lines from
    *first* to the end of the range (or of the file), numbered in order."""
    m = _LINES_HEAD.match(text or "")
    if not m:
        raise SourceUnavailable("crux: a read by lines did not start with its header")
    start, end, total, chars, snippet = (int(g) for g in m.groups())
    if (start, end) != (first, last):
        raise SourceUnavailable(f"crux: asked for lines {first}-{last}, the page says {start}-{end}")
    body = text[m.end():]
    if _units(body) != snippet:
        raise SourceUnavailable(f"crux: a page says {snippet} chars but holds {_units(body)}")
    rows = body.split("\n")
    if rows and rows[-1] == "":
        rows.pop()
    want = max(0, min(last, total) - first + 1)
    if len(rows) != want:
        raise SourceUnavailable(f"crux: lines {first}-{last} of {total}: the page holds {len(rows)} lines")
    out = []
    for n, row in enumerate(rows, start=first):
        prefix = f"{n}:"
        if not row.startswith(prefix):
            raise SourceUnavailable(f"crux: line {n} of a read by lines is not numbered {n}")
        out.append(row[len(prefix):])
    return out, total, chars


def server_named(name: str, workspace: Optional[Path] = None) -> str:
    """The id of the one configured MCP server whose *name* is *name*, or "" (none, or
    more than one). A server a person added is configured under an id of its own (often
    ``user-<name>``) while its name is what they see, so the default ``builder-mcp`` is
    looked up both ways; ``resolve_server`` still decides whether that entry is usable."""
    from core import mcp_config_loader as loader
    if workspace is None:
        from config import get_swarmws
        workspace = get_swarmws()
    catalog_path, dev_path = loader.get_mcp_file_paths(Path(workspace))
    entries = loader.merge_layers(loader.read_layer(catalog_path, default_enabled=False),
                                  loader.read_layer(dev_path, default_enabled=True))
    entries = [e for e in entries if isinstance(e, dict)]
    if any(e.get("id") == name for e in entries):
        return ""        # a server has that id: resolve_server's answer about it stands
    ids = [str(e["id"]) for e in entries if e.get("name") == name and e.get("id")]
    return ids[0] if len(ids) == 1 else ""


def _safe_parts(path: str) -> Optional[tuple[str, ...]]:
    """*path*'s segments when it is a plain relative path (no ``..``, ``.``, empty
    segment, backslash or NUL), else None."""
    if not path or path.startswith("/") or "\\" in path or "\x00" in path:
        return None
    parts = tuple(path.split("/"))
    if any(p in ("", ".", "..") for p in parts):
        return None
    return parts


def _normal_alias(alias: Any) -> str:
    text = str(alias or "").strip().lower()
    return text if _ALIAS.fullmatch(text) else ""


def _normal_host(host: Any) -> str:
    """*host* lowercased when it is a host name; "" otherwise (an IP address too: the review
    system is named, and an address could point the person's sign-in at any machine)."""
    text = str(host or "").strip().lower()
    if not _HOSTNAME.fullmatch(text) or text.rsplit(".", 1)[-1].isdigit() or _is_address(text):
        return ""
    return text


def _is_address(text: str) -> bool:
    """*text* is an IPv4 address in a form a resolver reads (``0x7f.0x1`` is 127.0.0.1)."""
    try:
        socket.inet_aton(text)
    except OSError:
        return False
    return True


def _without_read_hint(text: Any, on_blob: bool) -> Any:
    """*text* without the reading tool's leading line-range hint (``_READ_HINT``), on a
    blob URL only; any other text, or a hint not followed at once by a header, is kept."""
    if on_blob and isinstance(text, str):
        m = _READ_HINT.match(text)
        if m:
            return text[m.end():]
    return text


def _sent_text(result: Any) -> str:
    """A ``tools/call`` result's text items, joined, exactly as sent."""
    items = result.get("content") if isinstance(result, dict) else None
    return "\n".join(i["text"] for i in items or ()
                     if isinstance(i, dict) and i.get("type") == "text" and isinstance(i.get("text"), str))


def _reply_text(result: Any) -> str:
    """The reply's text as sent, unwrapped by the shared client (``result_text``) only when
    the untrusted-content wrapper opens it: its tag comes before the first character of
    data (``{``, ``[`` or a table's ``|``), after any notice. A wrapper tag inside data (a
    summary, a description, a comment, a file) is inert, never where unwrapping starts."""
    from core.mcp_stdio_client import result_text

    sent = _sent_text(result)
    tag, data = _WRAP_TAG.search(sent), _DATA_START.search(sent)
    if tag and (data is None or tag.start() < data.start()):
        return result_text(result)
    return sent.strip()


def _parse_page(obj: Any, change: str, revision: int) -> _Page:
    """The parts of a review page this source reads (module docstring)."""
    content = obj
    if isinstance(obj, dict) and "crId" not in obj:
        content = obj.get("content")
    parts = content.get("totalChunks") if isinstance(content, dict) else None
    if isinstance(parts, int) and not isinstance(parts, bool) and parts > 1 and "crId" not in content:
        # builder-mcp cuts a reply over 1,000,000 characters to its first part and offers
        # no way to read the others (measured 2026-12-14: a change of built bundles)
        raise ItemUnreadable(f"review page {change}: too large to read (the reading tool returns "
                             f"1 of its {parts} parts)")
    if not isinstance(content, dict) or content.get("crId") != change:
        raise SourceUnavailable(f"review page {change}: not a review page of this change")
    shown = content.get("revision")
    if not isinstance(shown, int) or isinstance(shown, bool):
        raise SourceUnavailable(f"review page {change}: no revision number")
    if shown != revision:
        raise RevisionMoved(f"review page {change} shows revision {shown}, not {revision}")
    try:
        tips: dict[str, str] = {}
        bases: dict[str, str] = {}
        for entry in content["snapshotDetails"]["snapshot"]["content"]:
            item = entry["content"]
            branch = item["branches"][0]["branch"]
            name, tip = item["package_name"], branch["tip_commit"]
            base = branch.get("base_commit")
            base = base if isinstance(base, str) and _SHA.fullmatch(base) else ""
            if not isinstance(name, str) or not isinstance(tip, str) or not _SHA.fullmatch(tip) \
                    or tips.get(name, tip) != tip or bases.get(name, base) != base:
                raise ValueError(name)
            tips[name], bases[name] = tip, base
        diffs = content["packageDiffs"]
        if not isinstance(diffs, dict):
            raise TypeError
        packages = []
        for name, entries in diffs.items():
            if not _PACKAGE.fullmatch(str(name)) or name not in tips or not isinstance(entries, list):
                raise ValueError(name)
            files = []
            for e in entries:
                path, diff = e["filePath"], e["diff"]
                if not isinstance(path, str) or not isinstance(diff, str):
                    raise TypeError
                files.append((path, diff))
            packages.append(_PackageRevision(name, tips[name], tuple(files), bases[name]))
        comments = content["allComments"]
        if not isinstance(comments, list):
            raise TypeError
    except (KeyError, IndexError, TypeError, ValueError) as exc:
        raise SourceUnavailable(
            f"review page {change}: its diffs, tip commits or comments are not in the shape this source reads") from exc
    return _Page(shown, tuple(packages), tuple(c for c in comments if isinstance(c, dict)))


# ---------------------------------------------------------------------------
# Options and read state, in the app data dir
# ---------------------------------------------------------------------------

def _default_state_dir() -> Path:
    from config import get_app_data_dir
    return get_app_data_dir() / "bots" / "review_sources"


def _write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2, sort_keys=True)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def _read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except ValueError:
        logger.warning("crux: %s is not JSON; starting from an empty state", path.name)
        return None


def load_options(state_dir: Optional[Path] = None) -> dict:
    data = _read_json((state_dir or _default_state_dir()) / "crux-options.json")
    return data if isinstance(data, dict) else {}


# ---------------------------------------------------------------------------
# The adapter
# ---------------------------------------------------------------------------

class CruxReviewSource:
    WORK = "review"
    #: one page read a check, shared with the page's round (``pace``)
    POLL_EVERY_S = 60

    def __init__(self, options: Optional[dict] = None, *, client: Any = None,
                 state_dir: Optional[Path] = None, clock: Callable[[], float] = time.time) -> None:
        opts = dict(options or {})
        self.server_id = str(opts.get("server_id") or DEFAULT_SERVER)
        self.alias = _normal_alias(opts.get("alias"))
        self.host = _normal_host(opts.get("host"))
        self.packages = frozenset(str(p) for p in opts.get("packages") or ())
        #: also read the person's own queue page (module docstring, Queue); only a true
        #: value turns it on, so an option file with anything else reads the reviewer queue only
        self.own_changes = opts.get("own_changes") is True
        self._client = client
        self._own_client = client is None       # only a client this source started is closed by it
        self._client_lock = asyncio.Lock()
        self._state_dir = state_dir
        self._clock = clock
        self._lock = asyncio.Lock()
        self.pace = Pace(SOURCE, clock)
        self.queue_age = 0.0        # of the list ``queue`` gave last, in seconds
        #: Bot -> seconds from its last check until a revision's wait is over (``next_look``)
        self._soon: dict[str, Optional[float]] = {}
        #: Bot -> (the changes it follows, when their replies were read, how many wait)
        self._followed: dict[str, tuple[Any, float, int]] = {}
        self._schemas: Optional[dict[str, dict]] = None
        self._replaced = False      # install replaced it: a server it starts now is stopped

    # -- the call list ----------------------------------------------------

    def _check(self, tool: str, args: dict) -> None:
        """Refuse any call outside the module's list. Pure: no I/O."""
        if tool not in ALLOWED_TOOLS or not isinstance(args, dict):
            raise CallRefused(f"crux: {tool!r} is not an allowed call")
        keys = set(args)
        write = _WRITE_SCOPE.get()
        if tool == "CodeReviewReadActions":
            if not keys <= {"action", "cr", "revision"} or args.get("action") not in READ_ACTIONS \
                    or not _CHANGE.fullmatch(str(args.get("cr", ""))):
                raise CallRefused(f"crux: CodeReviewReadActions {args.get('action')!r} refused")
            return
        if tool == "ReadInternalWebsites":
            urls = args.get("urls")
            if keys != {"urls"} or not isinstance(urls, list) or len(urls) != 1 \
                    or not isinstance(urls[0], str) or not self._url_allowed(urls[0]):
                raise CallRefused("crux: ReadInternalWebsites refused for that URL")
            return
        if tool == "TaskeiGetTask":
            if len(args) != 1 or not _TICKET.fullmatch(str(next(iter(args.values())))):
                raise CallRefused("crux: TaskeiGetTask takes one ticket id")
            return
        if tool == "CRAddComment":
            if write is None or write[2] != "draft" or not keys <= {"crId", "revision", "content", "location", "publish"} \
                    or args.get("publish") is not False or (args.get("crId"), args.get("revision")) != write[:2]:
                raise CallRefused("crux: CRAddComment refused (drafts only, on the thread's own revision)")
            return
        # CodeReviewWriteActions
        action = args.get("action")
        if action == "create-comment":
            target = keys & set(_BLOCKING_TARGET)
            line, end = args.get("line"), args.get("endLine")
            whole_target = not target or (
                target == set(_BLOCKING_TARGET) and isinstance(args.get("packageName"), str)
                and isinstance(args.get("file"), str) and args["packageName"] and args["file"]
                and isinstance(line, int) and isinstance(end, int) and 1 <= line <= end)
            if write is None or write[2] != "draft" or args.get("importance") != 1 or args.get("publish", False) is not False \
                    or not keys <= {"action", "cr", "revision", "content", "importance", "publish", *_BLOCKING_TARGET} \
                    or not whole_target or (args.get("cr"), args.get("revision")) != write[:2]:
                raise CallRefused("crux: create-comment refused (blocking drafts only, on the thread's own revision)")
            return
        if action == "publish-comments":
            if write is None or write[2] != "publish" or keys != {"action", "cr", "revision"} \
                    or (args.get("cr"), args.get("revision")) != write[:2]:
                raise CallRefused("crux: publish-comments refused outside publish_drafts")
            return
        raise CallRefused(f"crux: CodeReviewWriteActions {action!r} refused")

    def _url_allowed(self, url: str) -> bool:
        try:
            parts = urlsplit(url)
        except ValueError:
            return False
        # netloc must equal the configured host below, so a port or user info never passes
        if parts.scheme != "https":
            return False
        # a fragment only as a line range, and only on a blob (a read by lines)
        if parts.fragment and not (_LINE_RANGE.fullmatch(parts.fragment) and _BLOB_PATH.fullmatch(parts.path)):
            return False
        host, path = parts.netloc, parts.path
        m = re.fullmatch(r"/reviews/(to-user|from-user)/([^/]+)", path)
        if m:
            if m.group(1) == FROM_USER and not self.own_changes:
                return False
            pairs = {p for p in ((self.alias, self.host), _IDENTITY_TRIAL.get()) if p and all(p)}
            query = parse_qsl(parts.query, keep_blank_values=True)
            names = [k for k, _ in query]
            wanted = _QUEUE_PARAMS | ({_WITH_CANCELED} if _WITH_CANCELED in names and m.group(1) == TO_USER else set())
            if (m.group(2), host) not in pairs or len(names) != len(set(names)) or set(names) != wanted:
                return False
            values = dict(query)
            return all(values[k] == "true" for k in wanted - {"start_time", "end_time"}) \
                and all(_DATE.fullmatch(values[k]) for k in ("start_time", "end_time"))
        if not self.host or host != self.host:
            return False
        if re.fullmatch(r"/reviews/CR-\d+", path, re.ASCII):
            query = parse_qsl(parts.query, keep_blank_values=True)
            return len(query) == len(_PAGE_QUERY) and set(query) == set(_PAGE_QUERY)
        m = re.fullmatch(r"/packages/([^/]+)/blobs/([^/]+)/--/(.+)", path)
        scope = _FETCH_SCOPE.get()
        if m and not parts.query:
            package, commit, rest = m.group(1), m.group(2), unquote(m.group(3))
            if (package, commit, rest) == _FILE_SCOPE.get():
                return True
            return scope is not None and commit in scope.get(package, frozenset()) and _safe_parts(rest) is not None
        return False

    @contextmanager
    def _scope(self, var: contextvars.ContextVar, value: Any) -> Iterator[None]:
        token = var.set(value)
        try:
            yield
        finally:
            var.reset(token)

    # -- MCP --------------------------------------------------------------

    async def _get_client(self) -> Any:
        if self._client is None:
            async with self._client_lock:     # two first calls at once start one server
                if self._client is None:
                    from core.mcp_stdio_client import McpStdioClient, McpUnavailable

                    try:
                        self._client = await asyncio.to_thread(McpStdioClient.from_server_id, self.server_id)
                    except McpUnavailable as exc:
                        named = await asyncio.to_thread(server_named, self.server_id)
                        if not named:
                            raise SourceUnavailable(str(exc)) from exc
                        try:
                            self._client = await asyncio.to_thread(McpStdioClient.from_server_id, named)
                        except McpUnavailable as again:
                            raise SourceUnavailable(str(again)) from again
                    if self._replaced:
                        # replaced while its server started (_close_later found no client
                        # to close): stop it here, or nobody ever does
                        await self.close()
                        raise SourceUnavailable("crux: this source was replaced by new options")
        return self._client

    async def close(self) -> None:
        """Stop the MCP server this source started (a client it was given is the giver's)."""
        client, self._client = self._client, None
        if client is not None and self._own_client:
            await client.close()

    def _auth_error(self, text: str) -> Optional[SourceAuthError]:
        if looks_like_auth_failure(text):
            return SourceAuthError(f"MCP server {self.server_id}: login expired", fix=AUTH_FIX)
        return None

    def _limited(self, text: str) -> Optional[RateLimited]:
        """The site limits our reads (*text* says so): quiet from now on (``pace``). A file that
        is not there may be called ``rate_limit.py``: that is no limit."""
        limit = None if _NOT_FOUND.search(text) else rate_limit_from_text(text)
        if limit is not None:
            self.pace.limited(limit)
        return limit

    async def _invoke(self, tool: str, args: dict) -> dict:
        """The checked call's ``tools/call`` result; a server error is raised."""
        from core.mcp_stdio_client import McpError, McpToolError

        self._check(tool, args)
        client = await self._get_client()
        try:
            return await client.call_tool(tool, args, timeout=MCP_HANG_S)
        except McpToolError as exc:
            raise self._auth_error(str(exc)) or self._limited(str(exc)) or ServerError(f"{tool}: {exc}") from exc
        except McpError as exc:
            detail = f"{exc}\n{getattr(client, 'stderr_tail', '')}"
            raise self._auth_error(detail) or self._limited(str(exc)) or SourceUnavailable(f"{tool}: {exc}") from exc

    def _status_error(self, tool: str, payload: Any) -> SourceUnavailable:
        text = json.dumps(payload, ensure_ascii=False)[:2000]
        return self._auth_error(text) or self._limited(text) or ServerError(f"{tool}: {text}")

    async def _call(self, tool: str, args: dict) -> Any:
        """The checked call's answer parsed as data: ``structuredContent`` when given, else
        the reply's text (``_reply_text``) as JSON (a plain-text notice before it allowed),
        else that text."""
        from core.mcp_stdio_client import _NOT_FOUND as NO_JSON, _trailing_json

        result = await self._invoke(tool, args)
        data = result.get("structuredContent") if isinstance(result, dict) else None
        if data is None:
            text = _reply_text(result)
            try:
                data = json.loads(text) if text else None
            except ValueError:
                trailing = _trailing_json(text)
                data = text if trailing is NO_JSON else trailing
        inner = data.get("content") if isinstance(data, dict) else None
        if isinstance(inner, dict) and "status" in inner:
            if inner.get("status") != "success":
                raise self._status_error(tool, inner)
            return inner
        if isinstance(data, dict) and (data.get("isError") or data.get("error")):
            raise self._status_error(tool, data)
        return data

    async def _read_site(self, url: str) -> Any:
        """What a ``ReadInternalWebsites`` read of *url* returns: a blob read's text exactly
        as sent (never parsed, whitespace kept; a blob of a JSON file stays text), the text
        inside the server's ``{"content": {"status", "content"}}`` wrapper, a JSON page as
        data (a plain-text notice before it allowed), or else the text.

        The reply is read through ``_reply_text``, so a wrapper tag inside data is inert. A
        blob read inside the untrusted-content wrapper is refused: the shared
        unwrapping strips the file's whitespace, which no size check can tell apart in
        every case, and §9.1 measured blob reads without it."""
        from core.mcp_stdio_client import _trailing_json

        result = await self._invoke("ReadInternalWebsites", {"urls": [url]})
        # an outline, a preview or a page of lines is a blob read only on a blob URL
        blob_head = _ANY_BLOB if _BLOB_PATH.fullmatch(urlsplit(url).path) else _BLOB_HEAD
        on_blob = blob_head is _ANY_BLOB
        sent = _without_read_hint(_sent_text(result), on_blob)
        if blob_head.match(sent):
            return sent           # result_text would strip the file's trailing whitespace
        text = _without_read_hint(_reply_text(result), on_blob)
        if blob_head.match(text):
            raise SourceUnavailable("ReadInternalWebsites: a blob read inside an untrusted-content wrapper "
                                    "cannot keep its whitespace, so it is not read")
        try:
            data = json.loads(text)
        except ValueError:
            data = _trailing_json(text)           # a notice before the JSON
            if not (isinstance(data, dict) and isinstance(data.get("content"), dict)):
                return text                       # markdown (a queue page ends in JSON)
        inner = data.get("content") if isinstance(data, dict) else None
        if isinstance(inner, dict) and "status" in inner and "crId" not in inner:
            if inner.get("status") != "success":
                raise self._status_error("ReadInternalWebsites", inner)
            body = inner.get("content")
            if not isinstance(body, str):
                raise SourceUnavailable("ReadInternalWebsites: the answer has no text content")
            return _without_read_hint(body, on_blob)
        if isinstance(data, dict) and (data.get("isError") or data.get("error")):
            raise self._status_error("ReadInternalWebsites", data)
        return data

    async def _schema(self, tool: str) -> dict:
        """The ``inputSchema`` of *tool* from the server's ``tools/list`` ({} when absent)."""
        if self._schemas is None:
            client = await self._get_client()
            listed = await client.list_tools()
            self._schemas = {t.get("name"): (t.get("inputSchema") or {}) for t in listed if isinstance(t, dict)}
        return self._schemas.get(tool) or {}

    # -- reads ------------------------------------------------------------

    async def _read_queue(self, alias: str, host: str, start: str, end: str) -> list[QueueRow]:
        """The rows of the queue (module docstring, Queue): the reviewer queue page's, then
        the person's own queue page's when ``own_changes`` is on. A change may be listed
        more than once; the caller merges by change id. Either page failing raises."""
        pages = (TO_USER, FROM_USER) if self.own_changes else (TO_USER,)
        rows: list[QueueRow] = []
        for which in pages:
            rows.extend(await self._read_queue_page(queue_url(host, alias, start, end, page=which)))
        return rows

    async def _listed(self, days: int = LOOKBACK_DAYS) -> list[QueueRow]:
        """The reviewer queue's rows of the last *days* days, the cancelled ones too, one per
        change: its newest revision's. One read serves every asker of the same minute (``pace``)."""
        alias, host = self._need_identity()
        start, end = _queue_days(self._clock(), timedelta(days=days))
        url = queue_url(host, alias, start, end, canceled=True)
        return _newest(await self.pace.listed(url, lambda: self._read_queue_page(url)))

    async def _to_look_at(self) -> list[QueueRow]:
        """The rows a check or a wake looks at: the reviewer queue's, then the person's own
        page's that are not among them (``own_changes``)."""
        rows = await self._listed()
        if not self.own_changes:
            return rows
        alias, host = self._need_identity()
        url = queue_url(host, alias, *_queue_days(self._clock(), timedelta(days=LOOKBACK_DAYS)), page=FROM_USER)
        own = _newest(await self.pace.listed(url, lambda: self._read_queue_page(url)))
        known = {r.change for r in rows}
        return [*rows, *(dataclasses.replace(r, asked=False) for r in own if r.change not in known)]

    async def _read_queue_page(self, url: str) -> list[QueueRow]:
        text = await self._read_site(url)
        if not isinstance(text, str):
            raise QueueFormatError("queue page: the answer has no markdown content")
        try:
            return parse_queue(text)
        except QueueFormatError:
            if looks_like_auth_failure(text[:4000]):
                raise SourceAuthError(f"MCP server {self.server_id}: login expired", fix=AUTH_FIX) from None
            raise

    async def _cr_info(self, change: str) -> _Change:
        inner = await self._call("CodeReviewReadActions", {"action": "get-cr-info", "cr": change})
        data = inner.get("data") if isinstance(inner, dict) else None
        try:
            rev = data["latestRevision"]
            updated = data["lastUpdatedAt"]
            merged = data["merged"]
            if not isinstance(rev, int) or rev < 1 or not isinstance(updated, (int, float)) or not isinstance(merged, bool):
                raise TypeError
            packages = tuple(str(p["name"]) for p in data.get("packages") or ())
            branches = tuple((str(p["name"]), str(p.get("destinationBranch") or "")) for p in data.get("packages") or ())
            author = data.get("author") or {}
            created = data.get("createdAt")
            return _Change(change, rev, merged, float(updated), str(data.get("summary") or ""),
                           str(data.get("description") or ""),
                           str(author.get("id") or "") if isinstance(author, dict) else "", packages,
                           str(data.get("status") or "").strip().upper(),
                           float(created) if isinstance(created, (int, float)) and not isinstance(created, bool)
                           and created > 0 else None, branches)
        except (KeyError, TypeError) as exc:
            raise SourceUnavailable(f"get-cr-info {change}: the answer is not in the shape this source reads") from exc

    async def _review_page(self, change: str, revision: int) -> _Page:
        """The change's review page, checked to show *revision* (module docstring)."""
        _, host = self._need_identity()
        obj = await self._read_site(page_url(host, change))
        if isinstance(obj, str):
            try:
                obj = json.loads(obj)
            except ValueError as exc:
                if looks_like_auth_failure(obj[:4000]):
                    raise SourceAuthError(f"MCP server {self.server_id}: login expired", fix=AUTH_FIX) from None
                raise SourceUnavailable(f"review page {change}: the answer is not JSON") from exc
        return _parse_page(obj, change, revision)

    async def _comments(self, change: str, revision: int) -> list[dict]:
        inner = await self._call("CodeReviewReadActions", {"action": "get-cr-comments", "cr": change, "revision": revision})
        data = inner.get("data") if isinstance(inner, dict) else None
        if not isinstance(data, list):
            raise SourceUnavailable(f"get-cr-comments {change}: the answer has no comment list")
        return [c for c in data if isinstance(c, dict)]

    async def _raw_blob(self, package: str, commit: str, path: str, *, optional: bool = False) -> Optional[str]:
        """A blob read's text, header included; None for an absent *optional* one."""
        try:
            text = await self._read_site(blob_url(self.host, package, commit, path))
        except ServerError as exc:
            if optional and _NOT_FOUND.search(str(exc)):
                return None
            raise
        if not isinstance(text, str):
            raise SourceUnavailable(f"{package}:{path}: a blob read did not start with its File/Lines/Chars header")
        if optional and not _ANY_BLOB.match(text) and _NOT_FOUND.search(text[:400]):
            return None
        return text

    async def _blob(self, package: str, commit: str, path: str, *, optional: bool = False) -> Optional[str]:
        """A file's content at *commit* (its header stripped); None for an absent
        *optional* one."""
        text = await self._raw_blob(package, commit, path, optional=optional)
        if text is None:
            return None
        try:
            if _OUTLINE_HEAD.match(text):
                return await self.read_by_lines(package, commit, path)
            return strip_blob_header(text)
        except SourceUnavailable as exc:
            raise SourceUnavailable(f"{package}:{path}: {exc}") from None

    async def read_by_lines(self, package: str, commit: str, path: str) -> str:
        """A file too large for one read, read in pages of ``LINES_PAGE`` lines (module
        docstring): every page checked (``lines_page``), every page giving the same total
        and ``Chars``, and the lines joined with newlines exactly ``Chars`` units long."""
        url = blob_url(self.host, package, commit, path)
        lines: list[str] = []
        first, total, chars = 1, None, None
        while total is None or first <= total:
            last = first + LINES_PAGE - 1
            text = await self._read_site(f"{url}#L{first}-L{last}")
            if not isinstance(text, str):
                raise SourceUnavailable("a read by lines did not start with its header")
            rows, page_total, page_chars = lines_page(text, first, last)
            if total is not None and (page_total, page_chars) != (total, chars):
                raise SourceUnavailable("the file changed size between two pages of a read by lines")
            total, chars = page_total, page_chars
            lines.extend(rows)
            if total == 0:
                break
            first = last + 1
        content = "\n".join(lines)
        if _units(content) != chars:
            raise SourceUnavailable(f"a read by lines says {chars} chars but the lines hold {_units(content)}")
        return content

    # -- state ------------------------------------------------------------

    def _state_path(self) -> Path:
        return (self._state_dir or _default_state_dir()) / f"crux-state-{self.alias}.json"

    def _load_state(self) -> dict:
        data = _read_json(self._state_path())
        state = data if isinstance(data, dict) else {}
        state.setdefault("known", {})
        state.setdefault("bots", {})
        # what an earlier build kept of what it woke the Bots for: no longer read (the
        # Bot's own cursor is the record) and which revision a read before saw, dropped at the
        # next save
        for old in ("reported", "reported_by_wait", "replied", "since", "seen"):
            state.pop(old, None)
        return state

    def _save_state(self, state: dict) -> None:
        """Write the read state, unless it is what the file holds (most checks learn nothing)."""
        if state != _read_json(self._state_path()):
            _write_json(self._state_path(), state)

    def _need_identity(self) -> tuple[str, str]:
        if not self.alias or not self.host:
            raise SourceUnavailable("crux: no alias or review host set; enter them once in the source options")
        return self.alias, self.host

    def _waits_for_person(self, row: QueueRow, facts: dict) -> bool:
        """The change is one the page may ask the person about (``review_table``): open, in their
        reviewer queue, not their own, its current revision not approved by them, moved within the
        page's window. It is reviewed whenever its revision was made."""
        moved = max(_epoch(row.updated_at) or 0.0, _seconds(float(facts.get("updated_at") or 0)))
        return row.asked and _word_status(row.status) == "open" and row.author.lower() != self.alias \
            and self.alias not in {a.lower() for a in row.approved_by} and moved >= self._clock() - LOOKBACK_DAYS * 86400

    async def _scan(self, state: dict, floor: float, skip: Callable[[str, int], bool],
                    stable_s: float = STABLE_S, *, first_only: bool = False,
                    every_since: Optional[float] = None) -> tuple[list[Any], Optional[float]]:
        """``(the changes whose current revision is pending, seconds until the next one's wait
        is over)`` (module docstring, When a revision is pending), of those whose change and
        revision *skip* does not rule out; updates *state* (the caller saves it, also when the
        scan fails or is cancelled). *first_only*: stop at the first one found (``outstanding``
        only asks whether any waits; it may be None there). *every_since*: every change of the queue, whatever its packages.

        ``state["known"]`` keeps what ``get-cr-info`` said of each queued change's revision (when
        it was made, its packages): a revision is asked about once, however often its row is
        touched after that, and once more by the wake that takes it. A scan cut short keeps what
        it learned."""
        now, known, out, waits = self._clock(), state["known"], [], []
        packages = frozenset() if every_since is not None else self.packages
        since = floor if every_since is None else max(floor, every_since)
        rows = await self._to_look_at()

        async def learn(row: QueueRow) -> tuple[_Change, dict]:
            info = await self._cr_info(row.change)
            old = known.get(row.change)
            seen = old.get("seen_at") if isinstance(old, dict) and old.get("revision") == info.revision else None
            known[row.change] = {"revision": info.revision, "updated_at": info.updated_at,
                                 "created_at": _seconds(info.created_at) if info.created_at else None,
                                 "packages": list(info.packages), "seen_at": seen or now, "status": _status(info)}
            return info, known[row.change]
        for row in sorted(rows, key=lambda r: (-(_epoch(r.updated_at) or 0.0), r.change)):
            if len(out) >= TAKES:
                break
            status = _word_status(row.status)
            if status == "abandoned" or skip(row.change, row.revision):
                continue
            facts, info = known.get(row.change), None
            if not isinstance(facts, dict) or not facts.get("revision") or facts["revision"] < row.revision:
                if status == "merged" and row.updated_at and _epoch(row.updated_at) < since:
                    continue        # merged before: nothing of it was made since
                info, facts = await learn(row)
                if skip(row.change, facts["revision"]):
                    continue
            if facts.get("status") == "merged":
                status = "merged"       # the page may lag behind; a change does not leave merged
            if facts.get("status") == "abandoned":
                if now - float(facts.get("gone_at") or 0) < GONE_FOR_S:
                    continue
                if info is None:
                    info, facts = await learn(row)      # it may have been opened again
                if facts["status"] == "abandoned":
                    facts["gone_at"] = now              # its row says so later
                    continue
            # when it was made; without the site's word, no later than it was first seen here
            made = facts.get("created_at") or min(_seconds(float(facts["updated_at"])), facts.get("seen_at") or now)
            if (status == "merged" or not self._waits_for_person(row, facts)) and (
                    _seconds(float(facts["updated_at"])) < floor or every_since is not None and made < every_since):
                continue
            if packages and not packages & set(facts.get("packages") or ()):
                continue
            if status != "merged" and now - made < stable_s:
                waits.append(made + stable_s - now)
                continue
            if first_only:
                return [info], None
            if info is None:
                info, facts = await learn(row)
                made = facts.get("created_at") or made
                if facts["status"] not in ("merged", "abandoned") and now - made < stable_s:
                    waits.append(made + stable_s - now)      # a newer one came since the page was read
                    continue
            if facts["status"] != "abandoned":
                out.append(info)
        state["known"] = {c: f for c, f in known.items() if c in {r.change for r in rows}}
        return out, soonest(waits)

    # -- the §8 contract --------------------------------------------------

    def configured(self) -> bool:
        return bool(self.alias and self.host)

    async def connect(self) -> None:
        """Start the server and read the queue once (module docstring, Online), the rows
        ``outstanding`` reads: a connect that succeeds is the health report
        that clears an earlier failure, so it must read every row a check reads (a
        narrower read once called a queue healthy for days while every check failed on
        an older row). Raises ``SourceAuthError`` for a sign-in that expired,
        ``SourceUnavailable`` when the alias or host is not set or the queue cannot be read."""
        await self._to_look_at()

    def _floor(self, state: dict, bot_id: str, cursor: Any) -> float:
        """The Bot's floor (module docstring, Which ones); kept in *state*."""
        now = self._clock()
        bots: dict = state["bots"]
        if not isinstance(bots.get(bot_id), (int, float)):
            bots[bot_id] = now - FIRST_RUN_S
        floor = float(bots[bot_id])
        if cursor is None:
            floor = max(floor, now - FIRST_RUN_S)
        return floor

    @staticmethod
    def _done_at(cursor: Any) -> Callable[[str], int]:
        done = cursor if isinstance(cursor, dict) else {}

        def last(change: str) -> int:
            try:
                return int(done.get(f"{SOURCE}:{change}", 0))
            except (TypeError, ValueError):
                return 0
        return last

    async def outstanding(self, bot_id: str, cursor: Any, *, follow: Optional[dict] = None,
                          stable_after_s: Optional[float] = None, every_since: Optional[str] = None) -> int:
        """Whether anything waits for this Bot (module docstring, Online): 1 when a stable
        revision newer than *cursor*'s does (the scan stops at the first, so a backlog of
        hundreds of changes costs one check a few calls, never one call per change), else
        the follow-up threads of *follow*, read once per ``FOLLOW_EVERY_S``; what ``pending`` and ``followups`` would give,
        read without a review page. The runtime wakes a Bot on any count above 0."""
        last = self._done_at(cursor)
        self._soon.pop(bot_id, None)        # a scan that fails leaves none that is over
        async with self._lock:
            state = self._load_state()
            floor = self._floor(state, bot_id, cursor)
            try:
                found, self._soon[bot_id] = await self._scan(
                    state, floor, lambda c, r: last(c) >= r,
                    STABLE_S if stable_after_s is None else float(stable_after_s),
                    first_only=True, every_since=_epoch(every_since))
            finally:
                self._save_state(state)
        if found or not follow:
            return len(found)
        of, at, count = self._followed.get(bot_id, (None, 0.0, 0))
        if of != follow or self._clock() - at >= FOLLOW_EVERY_S:
            count = len((await self.followups(bot_id, follow))[0])
            self._followed[bot_id] = (follow, self._clock(), count)
        return count

    def next_look(self, bot_id: str) -> Optional[float]:
        """Seconds from the Bot's last ``outstanding`` or ``pending`` until the wait of a revision it found too
        new is over; None when there is none."""
        return self._soon.get(bot_id)

    async def _replies(self, change: str, refs: list[str], revision: int) -> list[str]:
        """The refs of the replies under *refs* (``parentRef``) by someone other than the
        person, read with ``get-cr-comments`` on each revision the refs name and on
        *revision*; a ref already fixed there has none."""
        wanted = {r for r in refs if _COMMENT_REF.fullmatch(r)}
        revisions = {int(_COMMENT_REF.fullmatch(r).group(1)) for r in wanted}
        if revision > 0:
            revisions.add(revision)
        rows: list[dict] = []
        for rev in sorted(revisions):
            rows.extend(await self._comments(change, rev))
        # a comment already fixed (by the person, the author or the Bot) is followed no more
        wanted -= {str(c.get("ref")) for c in rows if c.get("fixed") is True}
        out: set[str] = set()
        for c in rows:
            parent = c.get("parentRef") or c.get("parent_ref")
            ref = c.get("ref")
            if parent in wanted and isinstance(ref, str) and ref \
                    and str(c.get("author") or "").lower() != self.alias:
                out.add(ref)
        return sorted(out)

    async def _approval(self, change: str, revision: Optional[int] = None) -> Optional[dict]:
        """``get-approval-status`` of *revision* (the current one without it), None when it
        could not be read: ``by``, who approved that revision (its ``allApprovals``, none
        in an answer of another shape), and ``gates``: ``met``, whether the approval rules are met
        (``approved``: true before anyone approves where no reviewer is required, measured
        2026-12-09, so it never says who did), and ``checks``, the required ones that have
        not passed (``_checks``); None without them."""
        args = {"action": "get-approval-status", "cr": change, **({"revision": revision} if revision else {})}
        try:
            inner = await self._call("CodeReviewReadActions", args)
        except (SourceAuthError, RateLimited):
            raise
        except SourceUnavailable as exc:
            # a server without the read: following goes on
            logger.info("crux: get-approval-status %s not read (%s)", change, exc)
            return None
        data = inner.get("data") if isinstance(inner, dict) else None
        if not isinstance(data, dict):
            logger.info("crux: get-approval-status %s answered in a shape not known", change)
            return None
        approvals = data.get("allApprovals")
        checks = _checks(data.get("analyzers"))
        return {"by": [str(a["id"]) for a in approvals if isinstance(a, dict) and a.get("id")]
                if isinstance(approvals, list) else [],
                "gates": {"met": data["approved"], "checks": checks}
                if isinstance(data.get("approved"), bool) and checks is not None else None}

    async def _approved(self, change: str) -> Optional[list[str]]:
        """Who approved the change (module docstring, Following), none when nobody did, None
        when it could not be read (``_approval``)."""
        got = await self._approval(change)
        return None if got is None else got["by"]

    async def approvers_at(self, thread: BotThread, revision: int) -> Optional[list[str]]:
        """Who approved *revision* of the change (an approval belongs to one revision, and an
        older one still names its own); None when it could not be read."""
        got = await self._approval(self._target(thread)[0], revision)
        return None if got is None else got["by"]

    async def queue(self, bot_id: str, days: int, *, every: bool = False) -> list[dict]:
        """The person's reviewer queue of the last *days* days, for the Bots page's table: per
        change ``{"change", "revision", "status", "title", "author", "approved_by",
        "updated_at", "url", "you"}``, cancelled ones too; whatever its packages, so *every* changes
        nothing. One page read, shared with the checks (``pace``); it changes nothing ``pending``
        keeps, so it never moves what is reviewed."""
        alias, host = self._need_identity()
        rows = await self._listed(days)
        self.queue_age = self.pace.age
        return [{"change": r.change, "revision": r.revision, "status": _word_status(r.status),
                 "title": r.title, "author": r.author, "approved_by": list(r.approved_by),
                 "updated_at": r.updated_at, "url": review_url(host, r.change), "you": alias}
                for r in rows]

    async def followups(self, bot_id: str, follow: dict) -> tuple[list[BotThread], dict[str, dict]]:
        """The follow-up threads and the stops of the changes in *follow* (module
        docstring, Following)."""
        from bot_plugins.review.review import follow_up_id
        threads: list[BotThread] = []
        stops: dict[str, dict] = {}
        for key in sorted(follow or {}):
            info = follow[key]
            change = str(info.get("change") or "") if isinstance(info, dict) else ""
            revision = info.get("revision") if isinstance(info, dict) else None
            n = info.get("next") if isinstance(info, dict) else None
            if key != f"{SOURCE}:{change}" or not _CHANGE.fullmatch(change) \
                    or not isinstance(revision, int) or revision < 1 or not isinstance(n, int) or n < 1:
                continue
            try:
                now = await self._cr_info(change)
                status = _status(now)
                # a stop carries the revision it was seen at: a change merged at a newer
                # revision than the one followed still gets that revision reviewed
                if status == "merged":
                    stops[key] = {"why": "merged", "revision": now.revision}
                    continue
                if status == "abandoned":
                    stops[key] = {"why": "abandoned", "revision": now.revision}
                    continue
                if status == "unknown":
                    continue      # not known to be in review: looked at again at the next wake
                if await self._approved(change):
                    stops[key] = {"why": "approved", "revision": now.revision}
                    continue
                if now.revision != revision:
                    continue      # a newer revision: its own review judges the replies
                answered = {str(r) for r in info.get("answered") or ()}
                replies = [r for r in await self._replies(change, list(info.get("refs") or ()), revision)
                           if r not in answered]
                if not replies:
                    continue
                base = await self._thread(now, revision)
            except (SourceAuthError, RateLimited):
                raise
            except SourceUnavailable as exc:
                # this change waits for the next wake; the others go on
                logger.info("crux: %s not followed this time (%s)", change, exc)
                continue
            threads.append(dataclasses.replace(
                base, id=follow_up_id(SOURCE, change, revision, n),
                ref={**base.ref, "follow": n}, facts={**base.facts, "replies": replies}))
        return threads, stops

    async def pending(self, bot_id: str, cursor: Any, *, stable_after_s: Optional[float] = None,
                      every_since: Optional[str] = None) -> tuple[list[BotThread], Any]:
        """The stable revisions newer than *cursor*'s (§8). The floor is per Bot: on its
        first run (cursor None) 24 hours back from now, kept in the read state so its later
        wakes, whose cursor is a dict, do not reach further back. A change whose review
        page already shows a newer revision is left for a later read. At most ``TAKES`` of them."""
        last = self._done_at(cursor)
        self._soon.pop(bot_id, None)        # a scan that fails leaves none that is over
        async with self._lock:
            state = self._load_state()
            floor = self._floor(state, bot_id, cursor)
            try:
                found, self._soon[bot_id] = await self._scan(state, floor, lambda c, r: last(c) >= r,
                                                             STABLE_S if stable_after_s is None else float(stable_after_s),
                                                             every_since=_epoch(every_since))
            finally:
                self._save_state(state)
        threads = []
        for info in found:
            rev = info.revision
            try:
                threads.append(await self._thread(info, rev))
            except RevisionMoved as exc:
                logger.info("crux: %s left for a later read (%s)", info.change, exc)
            except RateLimited:
                if threads:
                    break       # what was read is reviewed; the rest still waits
                raise
            except SourceUnavailable as exc:
                # one change's page is that change's problem: the others go on, and its
                # review fails with the reason (a review counts its tries, and gives up)
                logger.warning("crux: %s listed without its page (%s)", info.change, exc)
                threads.append(self._thread_of(info, rev, None))
        return threads, cursor

    async def _thread(self, info: _Change, revision: int) -> BotThread:
        return self._thread_of(info, revision, await self._review_page(info.change, revision))

    def _thread_of(self, info: _Change, revision: int, page: Optional[_Page]) -> BotThread:
        """The change's thread; without its *page*, no files and the change's own packages."""
        files = [f"{p.name}:{path}" for p in page.packages for path, _ in p.files] if page else []
        names = [p.name for p in page.packages] if page else []
        names = names or list(info.packages)
        created = _iso(info.created_at) if info.created_at else None
        return BotThread(
            id=f"{SOURCE}:{info.change}@{revision}", input="code_review", title=info.summary,
            ref={"source": SOURCE, "change": info.change, "revision": revision, "packages": names,
                 "url": review_url(self.host, info.change)},
            facts={"author": info.author, "status": _status(info),
                   "files": files, "source": SOURCE,
                   **({"created_at": created} if created else {})},
        )

    async def change_state(self, thread: BotThread) -> dict:
        """The change's state now, for the Bots page's table (``bot_plugins.review.review_table``):
        ``{"status", "approved", "approved_by", "revision"}`` from ``get-cr-info`` (``_status``)
        and ``get-approval-status`` (``_approved``), the two reads that
        following already makes, and when ``get-cr-info`` gives them ``title`` (its
        ``summary``), ``author`` (its author id), ``created_at`` (``createdAt`` as an ISO
        UTC time), ``updated_at`` (``lastUpdatedAt``: a new revision or status moves it, a
        comment does not, measured 2026-12-30), ``made_at`` (the same as ``created_at``, which is its
        latest revision's) and, once merged or abandoned, ``changed_at``
        (the same time); with ``gates`` (``_approval``), ``packages`` and ``you`` (the
        person's alias). Raises what those reads raise."""
        change, _revision = self._target(thread)
        info = await self._cr_info(change)
        status = _status(info)
        created = _iso(info.created_at) if info.created_at else None
        updated = _iso(info.updated_at)
        changed = updated if status in ("merged", "abandoned") else None
        facts = {k: v for k, v in (("title", info.summary), ("author", info.author), ("created_at", created), ("made_at", created),
                                   ("changed_at", changed), ("updated_at", updated)) if v}
        got = {"by": [], "gates": None} if status == "unknown" else await self._approval(change)
        by = None if got is None else got["by"]
        return {"status": status, "approved": None if by is None else bool(by), "approved_by": by or [],
                "revision": info.revision, "gates": got and got["gates"], "packages": list(info.packages),
                "you": self.alias, **facts}

    async def file_now(self, thread: BotThread, file: str) -> Optional[str]:
        """The text of *file* (``<package>:<path>``) on the branch the change goes to
        (module docstring, After the merge); None when the package is not the change's, its
        branch or the path cannot be named, or the file is not there. Raises what the reads
        raise."""
        change, _revision = self._target(thread)
        self._need_identity()
        package, _, path = file.partition(":")
        branch = dict((await self._cr_info(change)).branches).get(package, "")
        if not _BRANCH.fullmatch(branch) or _safe_parts(path) is None:
            return None
        with self._scope(_FILE_SCOPE, (package, branch, path)):
            return await self._blob(package, branch, path, optional=True)

    async def changes_named(self, thread: BotThread, file: str, text: str) -> list[dict]:
        """The merged changes *text* names that touch *file*'s package (module docstring,
        After the merge), each ``{"change", "url", "at"}``."""
        change, _revision = self._target(thread)
        package = file.partition(":")[0]
        out = []
        for other in [c for c in dict.fromkeys(_NAMED.findall(text)) if c != change][:MAX_NAMED]:
            try:
                info = await self._cr_info(other)
            except (SourceAuthError, RateLimited):
                raise
            except SourceUnavailable as exc:
                logger.info("crux: %s, named in a reply, not read (%s)", other, exc)
                continue
            if _status(info) == "merged" and package in info.packages:
                out.append({"change": other, "url": review_url(self.host, other), "at": _iso(info.updated_at)})
        return out

    @staticmethod
    def _target(thread: BotThread) -> tuple[str, int]:
        ref = thread.ref or {}
        change, revision = ref.get("change"), ref.get("revision")
        if ref.get("source") != SOURCE or not _CHANGE.fullmatch(str(change or "")) \
                or not isinstance(revision, int) or revision < 1:
            raise ValueError("crux: not a crux review thread")
        return str(change), revision

    async def fetch(self, thread: BotThread, into: Path) -> list[str]:
        change, revision = self._target(thread)
        info = await self._cr_info(change)
        page = await self._review_page(change, revision)
        base = Path(into).resolve()
        written: list[str] = []

        def write(rel: tuple[str, ...], text: str) -> None:
            target = base.joinpath(*rel)
            if not target.resolve().is_relative_to(base):
                raise SourceUnavailable(f"crux: refused to write outside the review directory: {'/'.join(rel)}")
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text, encoding="utf-8")
            written.append(PurePosixPath(*rel).as_posix())

        async def put(rel: tuple[str, ...], text: str) -> None:
            await executors.run_in("bots", write, rel, text)

        files = [f"{p.name}:{path}" for p in page.packages for path, _ in p.files]
        binary = [f"{p.name}:{path}" for p in page.packages for path, d in p.files if _is_binary(d)]
        await put(("change.json",), json.dumps({
            "change": change, "revision": revision, "summary": info.summary,
            "description": info.description, "author": info.author,
            "status": _status(info),
            "packages": [p.name for p in page.packages], "files": files,
            **({"binary_files": binary} if binary else {}),
            "url": review_url(self.host, change),
        }, indent=2, ensure_ascii=False))
        await put(("diff.patch",), "".join(d if d.endswith("\n") or not d else d + "\n"
                                     for p in page.packages for _, d in p.files))
        scope = {p.name: frozenset(c for c in (p.commit, p.base) if c) for p in page.packages}
        with self._scope(_FETCH_SCOPE, scope):
            for pkg in page.packages:
                for path, diff in pkg.files:
                    if _is_deleted(diff) or _is_binary(diff):
                        continue
                    parts = _safe_parts(path)
                    if parts is None:
                        raise SourceUnavailable(f"crux: unsafe file path in {pkg.name}: {path!r}")
                    text = await self._blob(pkg.name, pkg.commit, path, optional=True)
                    if text is None:      # not at the tip commit: deleted in a shape not recognised
                        logger.info("crux: %s:%s is not at the tip commit; not written", pkg.name, path)
                        continue
                    await put(("files", pkg.name, *parts), text)
                # standards are the package's own rules, read where the change is based:
                # nothing the change's author wrote (in any revision) is a standard
                if not pkg.base:
                    logger.warning("crux: %s has no base commit on the review page; no standards read", pkg.name)
                    continue
                agents = await self._blob(pkg.name, pkg.base, "AGENTS.md", optional=True)
                if agents is not None:
                    await put(("standards", pkg.name, "AGENTS.md"), agents)
                for rel, text in await self._steering(pkg.name, pkg.base):
                    await put(("standards", pkg.name, *STEERING.split("/"), *rel.split("/")), text)
        read = 0
        people: dict[str, dict] = {}
        candidates = [t for t in dict.fromkeys(_TICKET.findall(thread.title or "")) if not t.startswith("CR-")]
        for ticket in candidates[:MAX_TICKET_TRIES]:
            if read >= MAX_TICKETS:
                break
            data = await self._ticket(ticket)
            if data is not None:
                await put(("tickets", f"{ticket}.md"), _ticket_text(ticket, data))
                people[ticket] = _ticket_known_to(ticket, data)
                read += 1
        await asyncio.to_thread((base / TICKET_PEOPLE).write_text, json.dumps(people, ensure_ascii=False),
                                encoding="utf-8")
        # a reply carries the comment it answers (``parentRef``); a top-level comment has none
        comments = [{**{k: c.get(k) for k in _COMMENT_KEYS},
                     **({"parentRef": parent} if isinstance(parent := c.get("parentRef") or c.get("parent_ref"), str)
                        and parent else {})}
                    for c in page.comments if isinstance(c.get("revision"), int) and c["revision"] <= revision]
        await put(("comments.json",), json.dumps(comments, indent=2, ensure_ascii=False))
        return written

    async def _steering(self, package: str, commit: str) -> list[tuple[str, str]]:
        """``(path under .kiro/steering, text)`` of every file in *package*'s steering
        folder at *commit*, subfolders included down to ``STEERING_DEPTH`` levels, at
        most ``MAX_STEERING_FILES`` files and ``MAX_STEERING_READS`` reads. A folder is read
        through its page, whose links inside it name its entries (``_listed``); an entry
        whose page links inside itself is a subfolder, any other entry a file, which must
        carry a blob header (an entry with neither is skipped)."""
        root = await self._raw_blob(package, commit, STEERING, optional=True)
        if root is None:
            return []
        out: list[tuple[str, str]] = []
        todo: list[tuple[str, str]] = [("", _without_header(root))]
        reads = 1
        while todo:
            folder, page = todo.pop(0)
            here = f"{STEERING}/{folder}" if folder else STEERING
            entries = _listed(page, self.host, package, commit, here)
            if not entries:
                logger.warning("crux: %s/%s: the folder page names no entry this source recognises",
                               package, here)
                continue
            for name in entries:
                if len(out) >= MAX_STEERING_FILES or reads >= MAX_STEERING_READS:
                    return out
                rel = f"{folder}/{name}" if folder else name
                raw = await self._raw_blob(package, commit, f"{STEERING}/{rel}", optional=True)
                reads += 1
                if raw is None:
                    continue
                body = _without_header(raw)
                if rel.count("/") + 1 < STEERING_DEPTH and _listed(body, self.host, package, commit,
                                                                  f"{STEERING}/{rel}"):
                    todo.append((rel, body))
                elif _BLOB_HEAD.match(raw):
                    out.append((rel, strip_blob_header(raw)))
                elif _OUTLINE_HEAD.match(raw):        # too large for one read
                    out.append((rel, await self.read_by_lines(package, commit, f"{STEERING}/{rel}")))
                else:
                    logger.warning("crux: %s/%s/%s is neither a file read nor a folder page; skipped",
                                   package, STEERING, rel)
        return out

    async def _ticket(self, ticket: str) -> Any:
        """The ticket as the server gives it, or None when it cannot be read (an expired login raises)."""
        schema = await self._schema("TaskeiGetTask")
        props = list((schema.get("properties") or {}).keys())
        required = list(schema.get("required") or ())
        name = required[0] if len(required) == 1 else (props[0] if len(props) == 1 else "")
        if not name:
            logger.warning("crux: TaskeiGetTask takes no single argument; tickets are not read")
            return None
        try:
            return await self._call("TaskeiGetTask", {name: ticket})
        except SourceAuthError:
            raise
        except SourceUnavailable as exc:
            logger.info("crux: ticket %s not read (%s)", ticket, type(exc).__name__)
            return None

    async def post_drafts(self, thread: BotThread, comments: list[ReviewComment]) -> list[str]:
        change, revision = self._target(thread)
        changed = set((thread.facts or {}).get("files") or ())
        # (body, CRAddComment location, blocking, create-comment file target or None)
        plan: list[tuple[str, str, bool, Optional[dict]]] = []
        for c in comments:
            body = (c.body or "").strip()
            if not body:
                raise ValueError("crux: an empty comment")
            if not c.file:
                location, target = "TOP", None
            else:
                package, _, path = c.file.partition(":")
                end = c.end_line or c.line
                if c.file not in changed or not path or c.line < 1 or end < c.line:
                    raise ValueError(f"crux: {c.file}:{c.line} is not a changed file line of this revision")
                location = f"{package}:{path}::{c.line}::{end}:"
                target = {"packageName": package, "file": path, "line": c.line, "endLine": end}
            plan.append((body, location, bool(c.blocking), target))
        blocking_props: set[str] = set()
        if any(b for _, _, b, _ in plan):
            props = set((await self._schema("CodeReviewWriteActions")).get("properties") or {})
            need = {"action", "cr", "revision", "content", "importance"}
            if any(b and t for _, _, b, t in plan):
                need |= set(_BLOCKING_TARGET)
            if not need <= props:
                raise SourceUnavailable(
                    f"crux: the server's CodeReviewWriteActions does not take {sorted(need - props)}; "
                    "blocking comments cannot be written")
            blocking_props = props
        await self._get_client()    # a server that cannot start fails here: nothing was sent
        refs: list[str] = []
        with self._scope(_WRITE_SCOPE, (change, revision, "draft")):
            for body, location, blocking, target in plan:
                try:
                    if blocking:
                        # create-comment writes a draft (measured 2026-12-09: published false
                        # until publish-comments); its file target is its own four arguments
                        args = {"action": "create-comment", "cr": change, "revision": revision,
                                "content": body, **(target or {}), "importance": 1}
                        if "publish" in blocking_props:
                            args["publish"] = False
                        result = await self._call("CodeReviewWriteActions", args)
                    else:
                        result = await self._call("CRAddComment", {"crId": change, "revision": revision,
                                                                   "content": body, "location": location,
                                                                   "publish": False})
                except CallRefused:
                    raise
                except (SourceAuthError, ServerError, RateLimited) as exc:   # the server refused: not written
                    if not refs:
                        raise
                    raise DraftsPartlyWritten(f"crux: a draft on {change} failed: {exc}", refs,
                                              unknown=False) from exc
                except Exception as exc:  # noqa: BLE001 — no clear answer: the draft may exist
                    raise DraftsPartlyWritten(f"crux: a draft on {change} had no clear answer: {exc}", refs,
                                              unknown=True) from exc
                ref = _ref_of(result)
                if not ref:
                    raise DraftsPartlyWritten(f"crux: a draft on {change} returned no ref", refs, unknown=True)
                refs.append(ref)
        return refs

    async def publish_drafts(self, thread: BotThread, refs: list[str]) -> str:
        change, revision = self._target(thread)
        want = {str(r) for r in refs}
        if not want:
            return "not done: no drafts to publish"
        if not self.alias:
            return "not done: no alias set, so the person's own drafts cannot be told apart"
        try:
            comments = await self._comments(change, revision)
        except SourceAuthError as exc:
            return f"not done: login expired ({exc.fix})"
        except SourceUnavailable as exc:
            return f"not done: the revision's comments could not be read ({exc})"
        if any(str(c.get("author") or "").lower() == self.alias and c.get("revision", revision) == revision
               and not isinstance(c.get("published"), bool) for c in comments):
            return "not done: a comment of yours on this revision does not say whether it is published"
        own: set[str] = set()
        before_published = {str(c.get("ref")) for c in comments
                            if str(c.get("author") or "").lower() == self.alias and c.get("published") is True}
        for c in comments:
            if str(c.get("author") or "").lower() != self.alias or c.get("revision", revision) != revision:
                continue
            if c.get("published") is False:
                own.add(str(c.get("ref")))
        if own != want:
            extra, missing = sorted(own - want), sorted(want - own)
            why = "; ".join(x for x in (f"drafts the Bot did not write: {', '.join(extra)}" if extra else "",
                                        f"drafts no longer unpublished: {', '.join(missing)}" if missing else "") if x)
            return f"not done: your unpublished comments on this revision are not exactly the Bot's ({why})"
        with self._scope(_WRITE_SCOPE, (change, revision, "publish")):
            try:
                await self._call("CodeReviewWriteActions", {"action": "publish-comments", "cr": change, "revision": revision})
            except SourceAuthError as exc:
                return f"not done: login expired ({exc.fix})"
            except CallRefused:
                raise
            except Exception as exc:  # noqa: BLE001 — the server may or may not have published
                return f"unknown: publish-comments on {change} revision {revision}: {type(exc).__name__}: {exc}"
        # publish-comments takes no refs: a draft the person wrote between the check and
        # the publish went out too. That gap cannot be closed here; it is reported.
        try:
            after = await self._comments(change, revision)
        except (SourceAuthError, SourceUnavailable) as exc:
            return (f"unknown: publish-comments on {change} revision {revision} ran, but its comments could not "
                    f"be read again to check that only the Bot's drafts went out ({type(exc).__name__})")
        mine = {str(c.get("ref")): c for c in after if str(c.get("author") or "").lower() == self.alias
                and c.get("revision", revision) == revision}
        extra = sorted(r for r, c in mine.items()
                       if r not in want and r not in before_published and c.get("published") is True)
        still = sorted(r for r in want if mine.get(r, {}).get("published") is not True)
        if extra or still:
            why = "; ".join(x for x in (f"also published drafts the Bot did not write: {', '.join(extra)}" if extra else "",
                                        f"still unpublished: {', '.join(still)}" if still else "") if x)
            return f"unknown: publish-comments on {change} revision {revision} ran, but {why}"
        return "published"

    async def comment_details(self, thread: BotThread, refs: list[str], *, text: bool = True) -> dict[str, dict]:
        """``{ref: {"fixed", "published", "content", "location", "replies"}}`` for each of *refs* the
        thread's revision's ``get-cr-comments`` lists (one read, whatever *text* says: it
        carries the text too): ``fixed`` its flag, ``published`` False for a draft,
        ``content`` its text, ``location`` as the source gives it (``TOP`` for the change's
        top, None when it has none), ``replies`` the rows whose ``parentRef`` is the ref,
        oldest first (by ``createdAt`` when every one has it, else as listed), each
        ``{"author", "text"}`` with at most ``REPLY_MAX`` characters of text."""
        change, revision = self._target(thread)
        return _details_of(await self._comments(change, revision), {str(r) for r in refs})

    #: ``change_state`` gives ``gates``: without them they were not read
    TELLS_CHECKS = True
    #: a revision's comments are read on it alone (``own_comments``)
    COMMENTS_BY_REVISION = True

    async def own_comments(self, thread: BotThread) -> list[dict]:
        """The comments in the person's name on the thread's revision, wherever they stand (an
        answer under another comment is none), as ``comment_details`` gives them, each with its ``ref``
        and ``blocking``. The Bot writes in the person's name too: the caller knows its refs."""
        change, revision = self._target(thread)
        rows = await self._comments(change, revision)
        mine = {str(c["ref"]): c.get("importance") == 1 for c in rows
                if c.get("ref") and str(c.get("author") or "").lower() == self.alias
                and not (c.get("parentRef") or c.get("parent_ref"))}
        return [{**d, "ref": ref, "blocking": mine[ref]} for ref, d in _details_of(rows, set(mine)).items()]

    async def validate_identity(self, alias: str, host: str) -> tuple[str, str]:
        """*alias* and *host* normalised, when one read of the queue with them succeeds
        (both pages when ``own_changes`` is on); raises otherwise."""
        name, where = _normal_alias(alias), _normal_host(host)
        if not name:
            raise ValueError("crux: an alias is lowercase letters, digits, '-' or '_'")
        if not where:
            raise ValueError("crux: the review host is a host name such as review.example.com")
        day = datetime.fromtimestamp(self._clock(), tz=timezone.utc)
        with self._scope(_IDENTITY_TRIAL, (name, where)):
            await self._read_queue(name, where, (day - timedelta(days=1)).strftime("%Y-%m-%d"),
                                   (day + timedelta(days=1)).strftime("%Y-%m-%d"))
        return name, where


def _details_of(rows: list[dict], wanted: set[str]) -> dict[str, dict]:
    """``comment_details``'s answer for the refs *wanted* among *rows*, one revision's comments."""
    under: dict[str, list[dict]] = {}
    for c in rows:
        parent = c.get("parentRef") or c.get("parent_ref")
        if isinstance(parent, str) and parent:
            under.setdefault(parent, []).append(c)
    out: dict[str, dict] = {}
    for c in rows:
        ref = str(c.get("ref"))
        if ref not in wanted or ref in out:
            continue
        replies = under.get(ref, [])
        if replies and all(_number(r.get("createdAt")) for r in replies):
            replies = sorted(replies, key=lambda r: float(r["createdAt"]))
        location = c.get("location")
        out[ref] = {"fixed": bool(c.get("fixed")), "published": c.get("published") is not False,
                    "content": str(c.get("content") or ""),
                    "location": location if isinstance(location, str) and location else None,
                    "replies": [{"author": str(r.get("author") or ""),
                                 "text": str(r.get("content") or "")[:REPLY_MAX]} for r in replies]}
    return out


#: an analyzer's ``status`` (measured 2026-12-30): passed, else what the table says of it
_PASSED = frozenset({"PASS", "SKIPPED"})
_CHECK_STATUS = {"FAIL": "failed", "FAULT": "fault", "WORKING": "running", "BLOCKED": "blocked"}
#: the analyzer that builds the change, which the page calls the build
_BUILD = "Dry Run Build"


def _checks(analyzers: Any) -> Optional[list[dict]]:
    """The required checks that have not passed, ``[{"name", "kind", "status"}]``: ``status``
    ``failed``, ``fault`` (it could not run), ``running``, ``blocked`` (it waits for another
    one) or ``unknown`` (a word not known here), ``kind`` ``build`` for the build. None when
    the answer has no list of them."""
    if not isinstance(analyzers, list):
        return None
    out = []
    for a in analyzers:
        word = str(a.get("status") or "").upper() if isinstance(a, dict) and a.get("required") is True else "PASS"
        if word not in _PASSED:
            name = str(a.get("partner_id") or "")
            out.append({"name": name, "kind": "build" if name == _BUILD else "",
                        "status": _CHECK_STATUS.get(word, "unknown")})
    return out


def _status(info: _Change) -> str:
    """The change's status (module docstring, A change's status)."""
    return "merged" if info.merged else _word_status(info.status)


def _word_status(status: str) -> str:
    """What a status word says, of the queue page's row or of ``get-cr-info``."""
    word = (status.split() or [""])[0].upper()
    if word in MERGED_STATUSES:
        return "merged"
    if word in ABANDONED_STATUSES:
        return "abandoned"
    return "open" if word in OPEN_STATUSES else unknown_status(SOURCE, word)


def _number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _ticket_text(ticket: str, data: Any) -> str:
    return f"# {ticket}\n\n{_plain(data)}\n"


def _plain(value: Any, pad: str = "") -> str:
    """*value* as text, every string in it as it is, its line breaks too: the check that no
    comment repeats a ticket compares words, and JSON's ``\\n`` would join the two around it."""
    if isinstance(value, dict):
        pairs = [(f"{k}:", v) for k, v in value.items()]
    elif isinstance(value, list):
        pairs = [("-", v) for v in value]
    else:
        return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    return "\n".join(f"{pad}{k}\n{_plain(v, pad + '  ')}" if isinstance(v, (dict, list)) and v
                     else f"{pad}{k} {_plain(v)}" for k, v in pairs)


def _ticket_known_to(ticket: str, data: Any) -> dict:
    """The ticket's entry of ``TICKET_PEOPLE`` (module docstring, Fetch); no people when the
    answer is not in the shape measured."""
    task = data.get("task") if isinstance(data, dict) else None
    task = task if isinstance(task, dict) else {}
    people = [who.get("username") for who in (task.get(k) for k in _TICKET_PEOPLE) if isinstance(who, dict)]
    return {"people": sorted({p for p in people if isinstance(p, str) and p}),
            "text": _ticket_text(ticket, {k: task[k] for k in _TICKET_OWN if k in task})}


def _epoch(at: Optional[str]) -> Optional[float]:
    return None if at is None else datetime.fromisoformat(at).timestamp()


def _seconds(epoch: float) -> float:
    return epoch / 1000 if epoch > 1e11 else epoch


def _iso(epoch: float) -> Optional[str]:
    """*epoch* (get-cr-info's seconds; a value in milliseconds is read as such) as an ISO
    UTC time; None for a value no date has (a malformed answer never fails a read)."""
    try:
        return datetime.fromtimestamp(_seconds(epoch), tz=timezone.utc).isoformat()
    except (ValueError, OverflowError, OSError):
        return None


def _ref_of(result: Any) -> str:
    if isinstance(result, dict):
        for holder in (result, result.get("data")):
            if isinstance(holder, dict) and isinstance(holder.get("ref"), str) and holder["ref"]:
                return holder["ref"]
    return ""


def _is_deleted(diff: str) -> bool:
    """The file diff deletes its file: a ``+++ /dev/null`` line (a timestamp may follow)
    before the first hunk."""
    head = re.split(r"(?m)^@@", diff, maxsplit=1)[0]
    return bool(_DELETED.search(head))


def _is_binary(diff: str) -> bool:
    """The file is binary (``_BINARY``): a blob read gives no text to review, and read as
    text its length never matches its header, so it is listed and not read."""
    return bool(_BINARY.search(diff or ""))


def _without_header(text: str) -> str:
    """*text* without a leading blob header, when it has one (a folder page)."""
    m = _BLOB_HEAD.match(text or "")
    return text[m.end():] if m else text


def _listed(page: str, host: str, package: str, commit: str, folder: str) -> list[str]:
    """The entry names a folder's page links to directly inside *folder* of *package* at
    *commit*. Links may be absolute, host-relative or relative to the folder; only those
    resolving inside that folder count, never anything else."""
    page_link = blob_url(host, package, commit, folder) + "/"
    prefix = urlsplit(page_link).path
    out: list[str] = []
    for target in re.findall(r"\]\(([^)\s]+)\)|\]:\s*(\S+)", page):
        link = next((t for t in target if t), "")
        try:
            full = urlsplit(urljoin(page_link, link))
        except ValueError:
            continue
        if full.scheme != "https" or full.netloc != host or not full.path.startswith(prefix):
            continue
        rel = unquote(full.path[len(prefix):]).rstrip("/")
        if "/" in rel or _safe_parts(rel) is None or rel in out:
            continue
        out.append(rel)
    return out


async def set_alias(alias: str, *, host: Optional[str] = None, own_changes: Optional[bool] = None,
                    state_dir: Optional[Path] = None, client: Any = None) -> dict:
    """Validate *alias* and the review *host* (the saved one when none is given) by one
    read of the queue, save them in the source options and return them. *own_changes*,
    when given, sets whether the person's own queue page is read too (the saved choice
    is kept when None); when on, the validating read reads that page as well."""
    options = await executors.run_in("bots", load_options, state_dir)
    if own_changes is not None:
        options["own_changes"] = bool(own_changes)
    probe = CruxReviewSource(options, client=client, state_dir=state_dir)
    try:
        options["alias"], options["host"] = await probe.validate_identity(alias, host or options.get("host") or "")
    finally:
        await probe.close()
    await executors.run_in("bots", _write_json, (state_dir or _default_state_dir()) / "crux-options.json", options)
    if isinstance(review_sources().get(SOURCE), CruxReviewSource):
        _take(CruxReviewSource(options, state_dir=state_dir))      # the live source takes them at once
    return options


def install(options: Optional[dict] = None, **kwargs: Any) -> CruxReviewSource:
    """Register the crux review source (its saved options when none are given)."""
    return _take(CruxReviewSource(options if options is not None else load_options(kwargs.get("state_dir")), **kwargs))


def _take(adapter: CruxReviewSource) -> CruxReviewSource:
    """*adapter* reads the source from now on, in place of the one before."""
    old = review_sources().get(SOURCE)
    register_review_source(SOURCE, adapter)
    if isinstance(old, CruxReviewSource) and old is not adapter:
        _close_later(old)
    return adapter


_CLOSING: set = set()


def _close_later(old: CruxReviewSource) -> None:
    """Close a replaced adapter's server. A client only runs inside an event loop, so
    one that is running has a loop to close it on. One whose server is still starting is
    marked, and stops that server itself once it is up (``_get_client``)."""
    old._replaced = True
    if old._client is None:
        return
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        logger.warning("crux: a replaced adapter's MCP client could not be closed (no running loop)")
        return
    task = loop.create_task(old.close())
    _CLOSING.add(task)
    task.add_done_callback(_CLOSING.discard)
