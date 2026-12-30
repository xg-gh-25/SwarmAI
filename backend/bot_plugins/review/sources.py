"""The ``code_review`` input: one adapter over every code-review source (``core.bots.inputs`` has the
contract every input fulfils; design docs/design/2026-12-08-bots-review.md §3.1, §8).

A review input's thread is one revision of one change
(``id = "<source>:<change>@<revision>"``, ``ref = {source, change, revision, packages,
url}``, ``facts = {author, status, files, source, created_at}``, ``created_at`` the change's
creation time as an ISO time when the source gives it, and ``title`` the change's title) and its adapter has, besides
``pending``: ``fetch(thread, into)``, ``post_drafts(thread, comments)`` (a list of
``ReviewComment``: unpublished drafts only the person sees), ``publish_drafts(thread,
refs)`` -> ``"published"``, ``"not done: <why>"`` or ``"unknown: <why>"`` (publishes only when
the person's own unpublished comments on that revision are exactly *refs*; called only by
the executor and only when the person chose it, ``bot_plugins.review.review``), ``POLL_EVERY_S`` and
optionally ``comment_details(thread, refs, text=True)`` -> ``{ref: {"fixed": bool | None,
"published": bool | None, "content": str, "location": str | None,
"replies": [{"author", "text"}]}}`` (each of the
Bot's comments the source lists: resolved or not, None when the source keeps no state for
it; published, or a draft still waiting for the person (False), None when not told; its
text; where it sits, ``TOP`` for the change's top, None when not known; the replies
under it, oldest first, each text at most ``REPLY_MAX`` characters; with ``text=False``
only ``fixed`` and ``published`` are needed, and a source may skip the reads the rest takes),
``change_state(thread)`` -> ``{"status": "open" | "merged" | "abandoned" | "unknown",
"approved": bool | None}`` (None: it could not be read this time) and, when the source gives
them, ``title``, ``author``,
``created_at``, ``revision`` (the change's current revision, above the thread's when a
newer one is out), ``approved_by`` (names) and ``changed_at`` (when it was merged or given
up on, ISO) (the change now, for the Bots page's table, ``bot_plugins.review.review_table``; a
status word the source does not know is ``unknown``, never ``open``: ``unknown_status``
logs it once), and besides ``you`` (the person's name there), ``packages``, ``updated_at``
and ``gates`` (``{"met": the approval rules are met, "checks": the required checks that have
not passed, each {"name", "kind", "status"}}``, None or absent when it cannot tell; a source that
can sets ``TELLS_CHECKS``);
``made_at`` (when its current revision was made, when known);
for the same table three optional reads: ``queue(bot_id, days)`` (with ``every=True`` for a source
of which the Bot reviews every change, ``every_since``) -> the changes in the
person's review queue, reviewed or not (``{"change", "revision", "status", "title",
"author", "approved_by", "updated_at", "url", "you"}``, None for what the list does not say),
``approvers_at(thread, revision)`` -> who approved an older revision, and
``own_comments(thread)`` -> the comments in the person's name (``comment_details``' shape with
``ref`` and ``blocking``) on the thread's revision when the source sets
``COMMENTS_BY_REVISION``, else on all of them; ``file_now(thread, file)`` -> the text of ``<package>:<path>`` on the branch
the change goes to, or None when it cannot be told, and ``changes_named(thread, file,
text)`` -> ``[{"change", "url", "at"}]``, the merged changes a reply names (both for
``bot_plugins.review.review_after_merge``) and
``followups(bot_id, follow)`` -> ``(threads, stops)`` (for the changes the Bot follows,
``bot_plugins.review.review.following``: a follow-up thread per change someone replied on, and
``{key: {"why": "merged" | "abandoned" | "approved", "revision": the revision it was seen
at}}`` for the ones no longer to follow). A review source's ``outstanding(bot_id, done, *,
follow, stable_after_s)`` counts the stable revisions newer than *done* and the follow-up
threads of *follow*, and an optional ``next_look(bot_id)`` says in how many seconds the first
revision it left out as too new is stable. ``pending``
and ``outstanding`` may take ``stable_after_s`` (a Bot's review bar: seconds from when a revision
was made until it is pending, whatever touches its change meanwhile), passed only when it is not
the default, and ``every_since``
(an ISO time, ``bot_plugins.review.method.every_change_since``), passed only to a source of which the
person wants every change reviewed: the source then gives its whole queue, whatever the
packages. Whenever it was made, a revision is given that the page may ask the person about: its
change open, in their queue, not their own, not approved by them, moved within
``review_table.DAYS``; of the rest only revisions made after that time. A source reads its queue
through its ``pace`` (``bot_plugins.review.review_sources.pace``): one read a minute for all, none for a
while after a rate limit (``RateLimited``: what waits still waits, and the source is not ill). The runner owns a review input's cursor
(``{"<source>:<change>": last revision handled}``, kept per change in the ledger's
``review`` records and the revisions a wake left on purpose: ``bot_plugins.review.review.handled``)
and never takes the one ``pending`` returns. The ``code_review`` input
is served by one adapter, ``ReviewSources``: each source adapter (the
internal review system's, GitHub's) registers with ``register_review_source(source,
adapter)`` and ``ReviewSources`` fans each call out by ``ref["source"]``.

Public: ``ReviewComment``, ``ReviewSources``, ``REVIEW_SOURCES``, ``CODE_REVIEW``, ``TICKET_PEOPLE``, ``REPLY_MAX``,
``ItemUnreadable``, ``unknown_status``, ``register_review_source``, ``review_sources``.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any, Optional

from core.bots.inputs import (
    BotThread,
    BotView,
    PersonalFact,
    forget_health,
    is_configured,
    is_registered,
    register,
    report_health,
    source_configured,
)
from core.messages.sources.common import SourceUnavailable

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ReviewComment:
    """One comment a review writes on a change: on ``file`` (``<package>:<path>``) from
    ``line`` to ``end_line``, or on the whole change when ``file`` is ``""``."""
    body: str
    file: str = ""
    line: int = 0
    end_line: int = 0
    blocking: bool = False


#: a file a source's ``fetch`` writes beside ``tickets/`` (module docstring): ``{ticket id:
#: {"people": [who the ticket names as assignee, requester or creator], "text": its own text,
#: nothing of a ticket it links to}}``; ``bot_plugins.review.review`` reads and deletes it before a session
TICKET_PEOPLE = "ticket-people.json"
#: the input kind every review source serves
CODE_REVIEW = "code_review"
#: the most characters of one reply a source's ``comment_details`` gives
REPLY_MAX = 600

_REVIEW_SOURCES: dict[str, Any] = {}


class ItemUnreadable(SourceUnavailable):
    """One change cannot be read, and never will be as it is (a page larger than one reply of
    the reading tool): its own fault, not the source's. It is given up at once, no tries are counted."""


def _stop(value: Any) -> dict:
    """A source's stop as ``{"why", "revision"}``: it may say only why (a word) or both."""
    if isinstance(value, dict):
        rev = value.get("revision")
        return {"why": str(value.get("why") or ""),
                "revision": rev if isinstance(rev, int) and not isinstance(rev, bool) and rev > 0 else None}
    return {"why": str(value), "revision": None}


#: the status words already logged as not known (``unknown_status``)
_UNKNOWN_WORDS: set[tuple[str, str]] = set()


def unknown_status(source: str, word: str) -> str:
    """``"unknown"``, for a status *word* the review source *source* does not know: logged
    once per word in this process, so a word the review system added is found."""
    if (source, word) not in _UNKNOWN_WORDS:
        _UNKNOWN_WORDS.add((source, word))
        logger.warning("bots inputs: %s gives a change the status %r, which it does not know; its state "
                       "is shown as not known", source, word[:60])
    return "unknown"


class ReviewSources:
    """The ``code_review`` adapter: every registered review source behind one input
    (module docstring). A call about a thread goes to the source its ``ref["source"]``
    names; a thread of a source that is not registered is refused."""

    #: each source's health is reported here, per source (``connect``, ``outstanding``)
    REPORTS_HEALTH = True

    def health_sources(self) -> list[str]:
        """The review sources set up on this machine."""
        return [src for src, a in sorted(_REVIEW_SOURCES.items()) if source_configured(a)]

    def source_of(self, source: str) -> Any:
        return _REVIEW_SOURCES.get(source)

    @property
    def POLL_EVERY_S(self) -> float:  # noqa: N802 — the adapter attribute the runtime reads
        """The shortest ``POLL_EVERY_S`` of the registered sources (300 without one)."""
        every = [float(getattr(a, "POLL_EVERY_S", 0) or 0) for a in _REVIEW_SOURCES.values()]
        every = [e for e in every if e > 0]
        return min(every) if every else 300.0

    def cursor_of(self, view: BotView) -> dict:
        """A review Bot's cursor, from its ledger (``bot_plugins.review.review``): ``done`` (each
        change's last revision handled, ``review.handled``), ``follow`` (the changes it
        follows whose next follow-up a wake would still take, ``review.handled_follow``)
        its ``stable_after_s`` when not the default and ``every_since`` (the sources of which it
        reviews every change, ``method.every_change_since``)."""
        from bot_plugins.review import method, review
        bar = getattr(view.definition, "review", None)
        stable = getattr(bar, "stable_after_s", review.STABLE_S)
        return {"done": review.handled(view.records, view.since) or {},
                "follow": review.handled_follow(view.records, view.since),
                "stable_after_s": None if stable == review.STABLE_S else stable,
                "every_since": method.every_change_since(view.accepted, getattr(bar, "every_change_from", ()))}

    async def connect(self) -> None:
        """Bring every set-up source online (its own ``connect()``), each reported on its
        own (``report_health``); raises only when none of them could be read. One that limits
        its reads now is neither read nor ill: its last report stands (so in every read here)."""
        from core.messages.sources.base import SourceAuthError
        from core.messages.sources.common import RateLimited
        tried = ok = 0
        for source, adapter in sorted(_REVIEW_SOURCES.items()):
            fn = getattr(adapter, "connect", None)
            if not await is_configured(adapter):
                forget_health(CODE_REVIEW, source)
                continue
            tried += 1
            try:
                if callable(fn):
                    await fn()
            except RateLimited:
                tried -= 1
                continue
            except SourceAuthError as exc:
                if is_registered(CODE_REVIEW, source, adapter):
                    report_health(CODE_REVIEW, source, False, getattr(exc, "fix", "") or "", why=str(exc))
                continue
            except Exception as exc:  # noqa: BLE001 — that source is offline; the others go on
                logger.warning("bots inputs: review source %s did not connect", source, exc_info=True)
                if is_registered(CODE_REVIEW, source, adapter):
                    report_health(CODE_REVIEW, source, False, why=f"it could not be read ({type(exc).__name__})")
                continue
            if is_registered(CODE_REVIEW, source, adapter):
                report_health(CODE_REVIEW, source, True)
            ok += 1
        if tried and not ok:
            raise ConnectionError("no review source could be read")

    async def outstanding(self, bot_id: str, cursor: Any) -> int:
        """The revisions and follow-ups waiting for this Bot on every healthy set-up
        source (each source's ``outstanding``), from *cursor* (``cursor_of``). A source
        that cannot be read is reported unhealthy and counts none; another's count stands."""
        from core.messages.sources.base import SourceAuthError
        from core.messages.sources.common import RateLimited
        cur = cursor if isinstance(cursor, dict) else {}
        done = cur.get("done") if isinstance(cur.get("done"), dict) else {}
        follow = cur.get("follow") if isinstance(cur.get("follow"), dict) else {}
        stable = cur.get("stable_after_s")
        every = cur.get("every_since") or {}
        total = 0
        for source, adapter in sorted(_REVIEW_SOURCES.items()):
            fn = getattr(adapter, "outstanding", None)
            if not callable(fn) or not await is_configured(adapter):
                continue
            mine = {k: v for k, v in follow.items() if isinstance(v, dict) and v.get("source") == source}
            extra = {**({} if stable is None else {"stable_after_s": stable}),
                     **({"every_since": every[source]} if source in every else {})}
            try:
                n = int(await fn(bot_id, done or None, follow=mine, **extra))
            except RateLimited:
                continue
            except SourceAuthError as exc:
                if is_registered(CODE_REVIEW, source, adapter):
                    report_health(CODE_REVIEW, source, False, getattr(exc, "fix", "") or "", why=str(exc))
                continue
            except Exception as exc:  # noqa: BLE001 — that source is offline; the others go on
                logger.warning("bots inputs: review source %s could not say what waits", source, exc_info=True)
                if is_registered(CODE_REVIEW, source, adapter):
                    report_health(CODE_REVIEW, source, False, why=f"it could not be read ({type(exc).__name__})")
                continue
            if is_registered(CODE_REVIEW, source, adapter):
                report_health(CODE_REVIEW, source, True)
            total += max(0, n)
        return total

    def next_look(self, bot_id: str) -> Optional[float]:
        """Seconds from the Bot's last ``outstanding`` until a revision found too new is stable
        (each source's optional ``next_look``): the runtime asks again then."""
        soon = [fn(bot_id) for fn in (getattr(a, "next_look", None) for a in list(_REVIEW_SOURCES.values())) if callable(fn)]
        return min((s for s in soon if s is not None), default=None)

    def _source(self, thread: BotThread) -> Any:
        source = str((thread.ref or {}).get("source") or "")
        adapter = _REVIEW_SOURCES.get(source)
        if adapter is None:
            raise LookupError(f"no review source {source!r} is registered")
        return adapter

    async def pending(self, bot_id: str, cursor: Any, *,
                      stable_after_s: Optional[int] = None,
                      every_since: Optional[dict] = None) -> tuple[list[BotThread], Any]:
        """Every source's stable revisions newer than *cursor* (the runner's per-change
        dict, given to each source whole: its keys carry the source); *stable_after_s*,
        when given, goes to each source, and *every_since* (``{source: ISO time}``) to the
        source it names (module docstring). A source whose login
        expired is reported (``report_health``) and skipped, so the Bot does not fail on
        it; any other error is the input's (the wake records it). A source not set up on
        this machine (``source_configured``) is not asked at all, so one source the person
        never set up neither fails the wake nor hides another's changes."""
        from core.messages.sources.base import SourceAuthError
        from core.messages.sources.common import RateLimited
        threads: list[BotThread] = []
        for source, adapter in sorted(_REVIEW_SOURCES.items()):
            if not await is_configured(adapter):
                forget_health(CODE_REVIEW, source)
                continue
            try:
                extra = {**({} if stable_after_s is None else {"stable_after_s": stable_after_s}),
                         **({"every_since": every_since[source]} if source in (every_since or {}) else {})}
                found, _unchanged = await adapter.pending(bot_id, cursor, **extra)
            except RateLimited:
                continue        # what waits there still waits
            except SourceAuthError as exc:
                report_health(CODE_REVIEW, source, False, getattr(exc, "fix", "") or "",
                              why=str(exc))
                continue
            report_health(CODE_REVIEW, source, True)
            threads.extend(t for t in found if str((t.ref or {}).get("source") or "") == source)
        return threads, cursor

    async def personal_facts(self, thread: BotThread, kinds: tuple[str, ...]) -> list[PersonalFact]:
        return []       # a review never takes the person's own facts (§3.3)

    async def draft_reply(self, thread: BotThread, notes: list) -> str:
        return "not done: a review input has no reply"

    async def close_item(self, thread: BotThread) -> str:
        return "not done: a review input has no item to close"

    async def fetch(self, thread: BotThread, into: Any) -> list[str]:
        return list(await self._source(thread).fetch(thread, into))

    async def post_drafts(self, thread: BotThread, comments: list[ReviewComment]) -> list[str]:
        return [str(r) for r in await self._source(thread).post_drafts(thread, comments)]

    async def publish_drafts(self, thread: BotThread, refs: list[str]) -> str:
        return str(await self._source(thread).publish_drafts(thread, refs))

    async def followups(self, bot_id: str, follow: dict) -> tuple[list[BotThread], dict[str, dict]]:
        """Each source's follow-up threads and stops for the changes in *follow* (keys
        ``<source>:<change>``, ``bot_plugins.review.review.following``) that are its own; a source
        without ``followups`` follows nothing. A source whose login expired is reported and
        skipped, as in ``pending``. Each stop is ``{"why", "revision"}`` (the revision the
        source saw it at, or None)."""
        from core.messages.sources.base import SourceAuthError
        from core.messages.sources.common import RateLimited
        threads: list[BotThread] = []
        stops: dict[str, dict] = {}
        for source, adapter in sorted(_REVIEW_SOURCES.items()):
            mine = {k: v for k, v in (follow or {}).items()
                    if isinstance(v, dict) and v.get("source") == source}
            fn = getattr(adapter, "followups", None)
            if not mine or not callable(fn) or not await is_configured(adapter):
                continue
            try:
                found, stopped = await fn(bot_id, mine)
            except RateLimited:
                continue
            except SourceAuthError as exc:
                report_health(CODE_REVIEW, source, False, getattr(exc, "fix", "") or "", why=str(exc))
                continue
            threads.extend(t for t in found if str((t.ref or {}).get("source") or "") == source)
            for key, why in (stopped or {}).items():
                if key in mine:
                    stops[key] = _stop(why)
        return threads, stops

    async def comment_details(self, thread: BotThread, refs: list[str], *, text: bool = True) -> dict:
        """The thread's source's ``comment_details`` (module docstring) for *refs*; ``{}``
        when the source has none. *text* False: only ``fixed`` and ``published`` are read."""
        fn = getattr(self._source(thread), "comment_details", None)
        if not callable(fn):
            return {}
        return dict(await fn(thread, refs, text=text))

    async def change_state(self, thread: BotThread) -> Optional[dict]:
        """The change's state now from the thread's source (an optional
        ``change_state(thread)``); None when the source cannot say."""
        fn = getattr(self._source(thread), "change_state", None)
        return None if not callable(fn) else dict(await fn(thread))

    async def approvers_at(self, thread: BotThread, revision: int) -> Optional[list[str]]:
        """Who approved the older *revision* of the change (an optional ``approvers_at``);
        None when it could not be read or the source cannot say."""
        fn = getattr(self._source(thread), "approvers_at", None)
        return None if not callable(fn) else await fn(thread, revision)

    async def own_comments(self, thread: BotThread) -> list[dict]:
        """The comments in the person's name on the thread's revision (an optional
        ``own_comments``); none when the source cannot say."""
        fn = getattr(self._source(thread), "own_comments", None)
        return [] if not callable(fn) else list(await fn(thread))

    async def file_now(self, thread: BotThread, file: str) -> Optional[str]:
        """*file*'s text on the branch the change goes to, from the thread's source (an
        optional ``file_now``); None when it, or the source, cannot tell."""
        fn = getattr(self._source(thread), "file_now", None)
        return None if not callable(fn) else await fn(thread, file)

    async def changes_named(self, thread: BotThread, file: str, text: str) -> list[dict]:
        """The merged changes *text* names, from the thread's source (an optional
        ``changes_named``); none when it cannot say."""
        fn = getattr(self._source(thread), "changes_named", None)
        return [] if not callable(fn) else list(await fn(thread, file, text))

    def configured(self) -> bool:
        for source, adapter in list(_REVIEW_SOURCES.items()):     # read in a pool thread
            fn = getattr(adapter, "configured", None)
            try:
                if not callable(fn) or fn():
                    return True
            except Exception:  # noqa: BLE001 — that source reads nothing here
                logger.warning("bots inputs: review source %s cannot say whether it is set up", source)
        return False

    async def measures(self, bot_id: str) -> dict:
        """The review measures (design §3.8, ``bot_plugins.review.review.measures``)."""
        from bot_plugins.review import review
        return await review.input_measures(bot_id)


#: the one ``code_review`` adapter (module docstring)
REVIEW_SOURCES = ReviewSources()


def register_review_source(source: str, adapter: Any) -> None:
    """Register (or with None, remove) the review source *source* (``crux``,
    ``github``, ...): ``code_review`` is served by ``ReviewSources`` while any is."""
    if not isinstance(source, str) or not source or ":" in source or "@" in source:
        raise ValueError(f"not a review source name: {source!r}")
    if adapter is None:
        _REVIEW_SOURCES.pop(source, None)
    else:
        _REVIEW_SOURCES[source] = adapter
    register(CODE_REVIEW, REVIEW_SOURCES if _REVIEW_SOURCES else None)


def review_sources() -> dict[str, Any]:
    return dict(_REVIEW_SOURCES)
