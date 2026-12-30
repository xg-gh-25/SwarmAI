"""How the changes under review are worked on in a wake (``core.bots.contract.Work``): the seam between the
Bot runtime and ``bot_plugins.review.review``.

An input thread is one revision of one change. ``take_up`` asks the input for the stable revisions past the
Bot's cursor (``review.handled``: per change, from the ledger's ``review`` records) and for the follow-ups of the
changes it follows, writes a ``follow`` record for each it follows no more, and takes what the accepted scope,
a change's merge and its tries leave (``review.reviewable``); what it leaves on purpose goes into the wake's
record (``review.LEFT``, ``review.LEFT_FOLLOW``), so it no longer wakes the Bot. ``do`` reviews them, a few changes
at a time, the newest first, with the ones that came while it reviews (``review.review_threads``): fetched into the Bot's ``.review/`` folder, one sealed read-only session each, the
REVIEW block checked and the review's actions decided (``core.bots.actions``) and taken.

Its records in the Bot's ledger (``manifest.RECORDS``):

- ``review`` — one revision of one change a review Bot took up (bot_plugins/review/review):
  ``{thread, key, revision, stage}`` with ``stage`` ``drafted`` (the refs of the drafts just
  written, before anything else), ``publishing`` (written right before its one publish
  attempt, when the person chose that the Bot publishes) and ``done`` (``outcome`` ``done`` | ``failed``, ``reason``, ``refs``, ``left_refs`` (drafts a failed
  write left on the change), ``view``,
  ``findings``, ``for_you``, ``published``, ``publish``, ``actions``, ``files`` (name and
  sha256 of each file fetched, never its text), ``context``, ``source``, ``change``,
  ``url``, ``status``, ``pending_at``, ``first_seen``, ``drafted_at``, the source's
  ``title``, ``author``, ``created_at``, ``packages`` and ``thread_ref``, and the review's
  ``what``, ``decisions``, ``direction``, ``summary`` and ``comments``, which the Bots
  page's table reads, ``bot_plugins.review.review_table``); the change's cursor
  is the last revision with a ``done`` one (``review.cursor``);
- ``follow`` ``{key, revision, change, source, stage: "stopped", why}`` — a change it follows no more (merged,
  abandoned or approved);
- ``review_choice`` ``{item, key, choice, by}`` — what the person chose on a review
  Bot's page about one problem (``item``, the id the table gives it,
  ``bot_plugins.review.review_table``; ``key`` its change): ``no_follow`` (not followed up), ``handed``
  (a chat was started to follow it up), ``fixed`` or ``not_fixed`` (whether it is fixed since,
  over what the Bot found in the code); ``by`` ``person``. The newest choice of an item is the
  one that holds. An older version's also say ``todo``, ``ignore`` or ``sent``.

Its part of the weekly report is ``reviews`` (design docs/design/2026-12-08-bots-review.md §8: a
wake's ``{"kind": "review", ...}`` rows): ``reviewed`` the revisions of changes reviewed
to the end (``outcome: done``); of the comments the Bot wrote in the window (the refs of its ``review``
records), ``published`` the published ones and ``kept`` the drafts left on the change
for the person to publish. The person may publish them later, so which is which is what the
review system said at the last look, a wake's or the background round's, stored by
``bot_plugins.review.review_live``: opening the report reads no source, and a comment not looked up
yet, or that the source does not tell of, is in neither.

Public: ``WORK``, ``record_choice``.
"""
from __future__ import annotations

import logging
from typing import Any, Mapping, Optional

from core import executors
from bot_plugins.review import method, review, review_live, review_table
from core.bots import ledger
from core.bots.contract import Done, Taken, Wake
from core.bots.inputs import cursor_for

logger = logging.getLogger(__name__)


async def _followups(ctx: Any, adapter: Any, records: list[dict]) -> list:
    """The follow-up threads of the changes the Bot follows (``review.following``,
    the input's ``followups``), and a ``follow`` record (``stage: stopped``) for each change
    the input says is merged, abandoned or approved; that record joins *records*, so this
    wake already follows it no more. Raises as ``pending`` does (the input's error)."""
    follow = review.following(records)
    fn = getattr(adapter, "followups", None)
    if not follow or not callable(fn):
        return []
    threads, stops = await fn(ctx.bot_id, follow)
    for key, stop in sorted((stops or {}).items()):
        if key not in follow:
            continue
        stop = stop if isinstance(stop, dict) else {"why": stop}
        seen_at = stop.get("revision")
        # the revision the source saw it at (a change merged at a newer revision than the one
        # followed still gets that one reviewed), else the one followed
        revision = seen_at if isinstance(seen_at, int) and not isinstance(seen_at, bool) \
            and seen_at >= follow[key]["revision"] else follow[key]["revision"]
        rec = await ctx.arecord("follow", stage="stopped", key=key, revision=revision,
                                change=follow[key].get("change"), source=follow[key].get("source"),
                                why=str(stop.get("why") or "")[:40], wake=ctx.wake_id)
        if isinstance(rec, dict):
            records.append(rec)
    return list(threads)


def _lines(bot_id: str, reviews: list[dict]) -> list:
    """The message's lines for the reviews it tells (``ctx.told_work``): the change, how
    many comments were published or drafted for you to publish, how many findings only you hear about,
    the comments that look fixed for you to resolve, and why; numbers and ids, never a comment's text (the person reads
    those in the review system, and the findings for them on the Bot page)."""
    from core.bots.dm import DMItem, open_link
    from core.bots.executor import _dm_text
    from core.ui_language import text
    items = []
    for r in reviews:
        state = "given_up" if r.get("given_up") else "published" if r.get("published") else \
            "unclear" if r.get("unclear") else "drafted" if r.get("drafted") else "none"
        what = text(_TEXT_EN, _TEXT_ZH, state,
                    change=_dm_text(r.get("change")), rev=r.get("revision"),
                    n=int(r.get("given_up") or r.get("comments") or 0))
        if r.get("for_you"):
            what += text(_TEXT_EN, _TEXT_ZH, "for_you", n=int(r["for_you"]))
        if r.get("resolve_held"):
            what += text(_TEXT_EN, _TEXT_ZH, "resolve_held", n=int(r["resolve_held"]))
        action = text(_TEXT_EN, _TEXT_ZH, "action")
        if r.get("not_sent"):       # a field of its own: the message cuts each one short (core.bots.dm)
            action = text(_TEXT_EN, _TEXT_ZH, "not_sent", why=_dm_text(str(r["not_sent"])[:200]))
        elif r.get("why"):
            what += " · " + _dm_text(str(r["why"])[:200])
        items.append(DMItem(who=_dm_text(r.get("author")) or "", what=what, due="",
                            action=action,
                            link=open_link(bot_id, str(r.get("thread")))))
    return items


_TEXT_EN = {"drafted": "review of {change} rev {rev}: {n} comment(s) drafted for you to publish",
            "published": "review of {change} rev {rev}: {n} comment(s) published",
            "unclear": "review of {change} rev {rev}: {n} comment(s) written, published or not is unclear",
            "none": "review of {change} rev {rev}: no comment written",
            "given_up": "review of {change} rev {rev}: failed {n} times, not tried again "
                          "until you resume the Bot",
            "for_you": "; {n} finding(s) for you only (lower confidence)",
            "resolve_held": "; {n} of its own comment(s) look fixed: resolve them yourself",
            "not_sent": "not sent: {why}",
            "action": "look at it in the review system and on the Bot page"}
_TEXT_ZH = {"drafted": "{change} 第 {rev} 版的评审：写好 {n} 条草稿评论，等你发布",
            "published": "{change} 第 {rev} 版的评审：已发布 {n} 条评论",
            "unclear": "{change} 第 {rev} 版的评审：写好 {n} 条评论，发没发出去不清楚",
            "none": "{change} 第 {rev} 版的评审：没写评论",
            "given_up": "{change} 第 {rev} 版的评审：失败 {n} 次，恢复 Bot 之前不再重试",
            "for_you": "；另有 {n} 条只给你看（置信度较低）",
            "resolve_held": "；它自己的 {n} 条评论看来已解决，请你去标为已解决",
            "not_sent": "没发出去：{why}",
            "action": "在评审系统和 Bot 页上看"}


def _comments(records: list[dict], live: dict[str, dict]) -> dict[str, int]:
    """``{"published", "kept"}`` of the comments *records* wrote, each once, by what the
    stored looks *live* (``review_live.load``) say of them (module docstring)."""
    written = {(str(r.get("key")), str(ref)) for r in records
               if r.get("kind") == "review" and r.get("stage") == "done" for ref in r.get("refs") or []}
    said = [((live.get(key) or {}).get("published") or {}).get(ref) for key, ref in written]
    return {"published": said.count(True), "kept": said.count(False)}


async def _to_review(adapter: Any, view: Any, seen: Optional[Mapping[str, int]] = None) -> tuple[list, dict]:
    """The revisions the input has for the Bot past its cursor, per change (``review.handled``), and past the
    ones *seen* already; and ``{source: since when}`` of those it reviews every change of."""
    at = cursor_for("code_review", adapter, view) or {}
    done = dict(at.get("done") or {})
    for key, revision in (seen or {}).items():
        done[key] = max(revision, done.get(key, 0))
    # the Bot's own wait for a stable revision only when it is not the default
    stable, every = view.definition.review.stable_after_s, at.get("every_since") or {}
    found, _unchanged = await adapter.pending(view.bot_id, done or None, **(
        {} if stable == review.STABLE_S else {"stable_after_s": stable}), **({"every_since": every} if every else {}))
    return list(found), every


class _Reviews:
    async def take_up(self, ctx: Any, adapter: Any, state: Any, view: Any) -> Taken:
        found, every = await _to_review(adapter, view)
        problem = ""
        try:
            found.extend(await _followups(ctx, adapter, state.records))
        except Exception as exc:  # noqa: BLE001 — the reviews it found still go on
            logger.warning("bots: %s could not follow its commented changes", ctx.bot_id, exc_info=True)
            problem = f"following its commented changes: {type(exc).__name__}"
        if not found:
            return Taken(problem=problem)
        scope = await executors.run_in("bots", method.review_scope, ctx.workspace)
        todo = review.reviewable(found, state.accepted, state.records, scope, since=view.since, every=every)
        notes = {review.LEFT: review.left_of(found, todo), review.LEFT_FOLLOW: review.left_follow_ups(found, todo)}
        return Taken(todo, {k: v for k, v in notes.items() if v}, problem)

    async def do(self, ctx: Any, adapter: Any, state: Any, view: Any, taken: Taken, wake: Wake) -> Done:
        since, notes = view.since, taken.notes

        async def more(seen: dict[str, int], under_way: set[str], queued: set[str]) -> Optional[list]:
            # what came while it reviews; None once the Bot may start nothing more
            nonlocal since
            as_is = await wake.now()
            if as_is is None:
                return None
            state_now, view_now = as_is
            if view_now.since != since:
                # the person resumed it meanwhile, which asks for what was left once more
                since = view_now.since
                for left_out in (review.LEFT, review.LEFT_FOLLOW):
                    notes.pop(left_out, None)
            # what this wake left on purpose is in no record yet
            for key, revision in (notes.get(review.LEFT) or {}).items():
                seen[key] = max(revision, seen.get(key, 0))
            found, every = await _to_review(adapter, view_now, seen)
            todo = review.reviewable(found, state_now.accepted, state_now.records, await executors.run_in(
                "bots", method.review_scope, ctx.workspace), since=since, every=every) if found else []
            left = review.left_of(found, todo)
            if left:
                notes[review.LEFT] = {**(notes.get(review.LEFT) or {}), **left}
            # a change whose older revision is reviewed now is asked for again once that is over
            todo = [t for t in todo if review.change_key(t) not in under_way]
            if todo and await wake.now() is None:       # paused while the source was read
                return None
            wake.more(sum(1 for t in todo if review.change_key(t) not in queued))   # else one takes the other's place
            return todo

        rows, failures = await review.review_threads(ctx, taken.todo, adapter=adapter, accepted=state.accepted,
                                                     goal=state.goal, records=state.records, since=view.since, more=more)
        # one change that fails while others are reviewed never fails the wake: it uses up one
        # of its tries, and its own record says why (review.wake_failed)
        broke = review.wake_failed([r for r in rows if not r.get("blocked")])
        done = sum(1 for r in rows if r.get("outcome") != "failed")
        parts = [f"{done} change(s) reviewed"] if done else []
        if failures and not broke:
            parts.append(f"{len(failures)} could not be reviewed: " + "; ".join(failures)[:200])
        stopped = [r["thread"] for r in rows if r.get("given_up")]
        if stopped:
            parts.append("not tried again: " + ", ".join(stopped)[:200])
        return Done(rows, "; ".join(parts), "a review failed: " + "; ".join(failures)[:250] if broke else "",
                    next((r["blocked"] for r in rows if r.get("blocked")), ""))

    def finished(self, records: list[dict], wake: str) -> int:
        return sum(1 for r in records if r.get("kind") == "review" and r.get("wake") == wake and r.get("stage") == "done")

    def lines(self, ctx: Any, told: list[dict]) -> list:
        return _lines(ctx.bot_id, told)

    def report(self, bot_id: str, records: list[dict], since: str) -> Mapping[str, Any]:
        lately = [r for r in records if str(r.get("at") or "") >= since]
        reviewed = sum(a.get("outcome") == "done" for w in lately if w.get("kind") == "wake"
                       for a in w.get("actions") or [] if isinstance(a, dict) and a.get("kind") == "review")
        return {"reviews": {"reviewed": reviewed, **_comments(lately, review_live.load(bot_id))}}

    async def look_after(self, definitions: list, now: float) -> list[str]:
        """The background round of each review Bot due (``review_live``: the state now of the changes its
        page shows, stored, at most once per the interval its source's list is polled at)."""
        due = review_live.due_bots(definitions, now)
        for bot_id in due:
            review_live.start(bot_id)
        return due

    def stop_looking(self) -> None:
        review_live.cancel_all()


WORK = _Reviews()


def record_choice(bot_id: str, item: str, choice: str, *, by: str) -> Optional[dict]:
    """The person's choice (``review_table.CHOICES``) about one problem on a review Bot's
    page: a ``review_choice`` record with the decider *by* (the route's caller label:
    ``person``). None when the table shows no such problem. Blocking."""
    from core.bots.executor import record
    key = review_table.items(ledger.read_ledger(bot_id), review_live.load(bot_id)).get(item)
    if key is None or choice not in review_table.CHOICES:
        return None
    return record(bot_id, "review_choice", item=item, key=key, choice=choice, by=by)
