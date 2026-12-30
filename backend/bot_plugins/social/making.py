"""How a topic becomes posts (docs/design/2026-12-31-social-bot.md, "The day").

``make`` is one run: the channels that are due, the topic, its core, the plan, then each channel's
post by itself, two at once, and a look at whether two of them are alike. It ends as

- ``made``: at least one post is ready;
- ``asked``: no topic had anything of the person's own, and the questions stand with the topics;
- ``nothing``: no post, for a reason that is no fault;
- ``waiting``: the model cannot be reached: the same run is made later;
- ``failed``: something broke (what is not foreseen here is raised, but for one channel's part).

What one channel does, and what became of it, stands in the run's ``channels``. Each session reads a
folder of its own under ``shared/work/<run>/``, which goes when the run ends. A channel's stand at the
topic is written here: ``writing`` while it is made, then ``written``, ``skipped`` with why, or open
again, which the store makes what it was before. Every reason is one of ``codes.RUN_REASONS``.

``bot_plugins.social.service`` starts a run, one at a time, ends one that raised and tells the person.

Public: ``make``, ``due``.
"""
from __future__ import annotations

import asyncio
import functools
import logging
import shutil
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

from bot_plugins.publishing import checks, steps
from bot_plugins.publishing.steps import End
from bot_plugins.publishing.store import now
from bot_plugins.social import alike, channels as handbooks, evidence, plan, writing
from bot_plugins.social.plan import Turn

logger = logging.getLogger(__name__)

KEEP_OPEN = 5           # fewer open topics than this: a session proposes more
TRIED = 3               # topics a run looks into before it ends with questions
AT_ONCE = 2             # channels
WAITING_POSTS = 3       # so many ready ones: the channel gets no more

_io = steps.io


# ── the channels ─────────────────────────────────────────────────────────────

def _day(at: Optional[str]) -> str:
    try:
        return datetime.fromisoformat(at).astimezone().date().isoformat()
    except (TypeError, ValueError):
        return ""


def _kind(channel: Any) -> Optional[str]:
    """What a run makes for a channel; a film is only added by the person."""
    return next((k for k in channel.kinds if k in ("pages", "posts")), None)


def due(social: Any, channel_id: str) -> str:
    """Why *channel_id*, which is on, gets no post today; "" when it is due."""
    if _kind(handbooks.get(channel_id)) is None:
        return "none_due"
    today = now()
    if today.weekday() not in social.channel_settings(channel_id)["days"]:
        return "not_today"
    day, notes = today.date().isoformat(), social.notes(channel_id).notes()
    if any(n["state"] != "rejected" and day in (_day(n["made_at"]), _day(n["published_at"])) for n in notes):
        return "has_note_today"
    return "three_waiting" if sum(n["state"] == "ready" for n in notes) >= WAITING_POSTS else ""


def _turn(social: Any, channel_id: str) -> Turn:
    store, channel = social.notes(channel_id), handbooks.get(channel_id)
    return Turn(id=channel_id, channel=channel, store=store, settings=store.settings(), kind=_kind(channel), notes=store.notes(),
                handbook=handbooks.handbook(channel_id))


def _turns(social: Any, chosen: "Optional[list[str]]") -> "list[Turn]":
    """The channels of this run. The person's own choice holds whatever the day is."""
    ids = social.on() if chosen is None else list(dict.fromkeys(chosen))
    if not ids:
        raise End("nothing", "no_channel")
    turns, why = [], set()
    for i in ids:
        try:
            code = due(social, i) if chosen is None or _kind(handbooks.get(i)) is None else ""
            if code:
                why.add(code)
            else:
                turns.append(_turn(social, i))
        except OSError:         # its files cannot be read now: that stops no other
            logger.warning("social: %s cannot be read", i, exc_info=True)
            why.add("none_due")
    if not turns:               # one reason for all is said, else that none is due
        raise End("nothing", why.pop() if len(why) == 1 else "none_due")
    return turns


# ── the topic ────────────────────────────────────────────────────────────────

def _stands_in_the_way(topic: dict, turn: Turn, topics: "list[dict]") -> Optional[dict]:
    """The reason of a channel that cannot tell *topic*: its post is out, or it made the claim before."""
    mine = turn.replaces and turn.replaces["id"]
    other = checks.taken_by({"id": mine, "topic_id": topic["id"], "title": topic["title"]}, turn.notes, topics)
    if other is None:
        return None
    if other["topic_id"] == topic["id"]:
        return {"code": "uploading" if other["state"] == "uploading" else "published", "params": {}}
    return {"code": "check_failed", "params": {"problems": [{"code": "claim_used", "params": {"title": other["title"]}}]}}


def _open_for(topic: dict, turns: "list[Turn]", topics: "list[dict]") -> "list[Turn]":
    """The channels *topic* is still to be told on."""
    return [t for t in turns if (topic["channels"] is None or t.id in topic["channels"]) and t.id not in topic["at"]
            and _stands_in_the_way(topic, t, topics) is None]


def _pool(social: Any, turns: "list[Turn]") -> "list[dict]":
    """The topics this run may take, the next one first."""
    topics, today = social.topics(), now().date().isoformat()
    lines = {x["id"] for x in social.settings()["lines"]}
    free = [t for t in topics if not t["out"] and t["line"] in lines and not t["waits"]
            and (t["not_before"] or "") <= today and _open_for(t, turns, topics)]
    return sorted(free, key=lambda t: not t["next"])


def _asked_for(social: Any, topic_id: str, turns: "list[Turn]", chosen: "Optional[list[str]]", remark: Optional[str]) -> "tuple[dict, dict]":
    """The topic the person named, and the reasons of the channels that cannot tell it. A post that
    is ready gives way to the new one."""
    topics, lines = social.topics(), {x["id"] for x in social.settings()["lines"]}
    topic = next((t for t in topics if t["id"] == topic_id and t["line"] in lines and not t["out"]), None)
    if topic is None:
        raise End("nothing", "no_topic")
    if chosen is None:
        turns[:] = _open_for(topic, turns, topics)
        return topic, {}
    out = {}
    for turn in turns:
        turn.stood = topic["at"].get(turn.id)
        turn.asked = bool(remark) or (turn.stood or {}).get("state") == "skipped"
        turn.replaces = next((n for n in turn.notes if n["topic_id"] == topic_id and n["state"] == "ready" and not n.get("sent")), None)
        if why := _stands_in_the_way(topic, turn, topics):
            out[turn.id] = why
    return topic, out


# ── one run ──────────────────────────────────────────────────────────────────

async def make(social: Any, *, by: str, topic_id: Optional[str] = None, channels: "Optional[list[str]]" = None,
               remark: Optional[str] = None) -> dict:
    """Make the posts of one topic; the ended run. *topic_id* and *channels*: the person's choice, else
    what is due. *remark*: what they want changed in the one post that is ready."""
    run = await _io(social.set_run, by=by, topic_id=topic_id, step="material")
    work = social.work_dir / run["id"]
    try:
        try:
            turns = await _io(_turns, social, channels)
            await _io(work.mkdir, parents=True)
            result, reason = await _run(social, work, turns, topic_id=topic_id, chosen=channels, remark=remark)
        except End as end:
            result, reason = end.result, end.reason
            if result == "failed":
                logger.warning("social: run %s failed: %s", run["id"], reason, exc_info=end.__cause__)
        return await _io(social.set_run, step="done", result=result, reason=reason)
    finally:
        await _io(shutil.rmtree, work, ignore_errors=True)


async def _row(social: Any, channel_id: str, **changes: Any) -> dict:
    """What the run says of one channel; the row as it is now."""
    return (await _io(social.set_run, channels={channel_id: changes}))["channels"][channel_id]


async def _run(social: Any, work: Path, turns: "list[Turn]", *, topic_id: Optional[str], chosen: "Optional[list[str]]",
               remark: Optional[str]) -> "tuple[str, Optional[dict]]":
    stopped: "dict[str, dict]" = {}
    evidences = _Evidence(social, work, turns[0].store, await _io(social.settings),
                          [c.platform_id for c in await _io(social.every_channel)])
    if topic_id is not None:
        topic, stopped = await _io(_asked_for, social, topic_id, turns, chosen, remark)
        for i, why in stopped.items():
            await _row(social, i, step="done", result="skipped", reason=why)
        turns = [t for t in turns if t.id not in stopped]
        if not turns:
            return "nothing", next(iter(stopped.values()), {"code": "no_topic", "params": {}})
        topic = await evidences.first_told([topic])
    else:
        topic = await evidences.first_told(await _io(_pool, social, turns), turns)
    if chosen is None or topic_id is None:
        turns = await _io(_open_for, topic, turns, await _io(social.topics))
    if topic["out"] or not turns:           # put away while its evidence was collected
        raise End("nothing", "no_topic")
    comments = await evidences.comments(topic)

    await _io(social.set_run, topic_id=topic["id"], step="plan")
    others = await _io(_elsewhere, social, topic["id"], evidences.channel_ids)
    planned = await plan.plan(work / "plan", topic, turns, others, language=evidences.settings["language"],
                              workspace=turns[0].store.workspace, comments=comments, remark=remark)
    await _io(social.set_run, step="channels")
    two = asyncio.Semaphore(AT_ONCE)

    async def one(turn: Turn) -> str:
        async with two:
            return await _channel(social, turn, topic, planned[turn.id], functools.partial(
                writing.write, work / f"for-{turn.id}", turn, topic, planned[turn.id], language=evidences.settings["language"],
                comments=comments, remark=remark))
    results = dict(zip([t.id for t in turns], await _all([one(t) for t in turns])))
    if "ready" in results.values():
        await _say_alike(social, topic["id"], evidences.channel_ids, [i for i, r in results.items() if r == "ready"])
        return "made", None
    if "waiting" in results.values():
        if topic["next"]:       # a channel that was left out took its turn, and the topic is still the next one
            await _io(_next_again, social, topic["id"])
        return "waiting", None
    # nothing is ready: the first channel's reason is said, and the run's ``channels`` say each
    said = next((i for i, r in results.items() if r == "rejected"), turns[0].id)
    reason = (await _io(social.run))["channels"][said]["reason"]
    return ("failed" if set(results.values()) == {"failed"} else "nothing"), reason


def _next_again(social: Any, topic_id: str) -> None:
    if not any(t["next"] for t in social.topics()):
        social.update_topic(topic_id, next=True)


async def _all(jobs: "list[Any]") -> "list[Any]":
    """What *jobs* give, once each came to its end. A cancel is told to each of them once, and waits: a second
    one would cut what the first makes them tidy up."""
    tasks = [asyncio.ensure_future(j) for j in jobs]
    try:
        await asyncio.wait(tasks)
    except asyncio.CancelledError:
        for task in tasks:
            task.cancel()
        await asyncio.wait(tasks)
        raise
    return [task.result() for task in tasks]


class _Evidence:
    """The core of the topic a run takes. The person's folders and the feeds are read once, and only when
    a session needs them."""

    def __init__(self, social: Any, work: Path, store: Any, settings: dict, channel_ids: "list[str]"):
        self.social, self.work, self.store, self.settings, self.channel_ids = social, work, store, settings, channel_ids
        self.read: "Optional[evidence.Material]" = None

    async def material(self) -> "evidence.Material":
        if self.read is None:
            self.read = await evidence.Material.read(self.store, self.settings)
        return self.read

    async def comments(self, topic: dict) -> "list[dict]":
        return await _io(evidence.comments_of, self.social, topic, self.channel_ids)

    async def first_told(self, topics: "list[dict]", turns: "Optional[list[Turn]]" = None) -> dict:
        """The first of *topics* that has something of the person's own, with its core. With *turns* the
        topics are the pool, which is filled up when it is low."""
        if turns is not None and len(topics) < KEEP_OPEN:
            topics = await self._more(topics, turns)
        if not topics:
            raise End("nothing", "no_topic")
        asked, against = False, None
        for topic in topics[:TRIED]:
            await _io(self.social.set_run, topic_id=topic["id"], step="core")
            try:
                topic = await self._core(topic)
            except End as end:
                if end.reason is None or end.reason["code"] != "sources_dont_carry":
                    raise
                against = end
                for i in topic["channels"] or self.channel_ids:
                    if i not in topic["at"]:
                        await _io(self.social.stand, topic["id"], i, "dropped", why=end.reason)
                continue
            if evidence.has_own(topic):
                return await _io(self.social.topic, topic["id"])        # as it is now, after minutes
            asked = True
        raise End("asked") if asked else against

    async def _core(self, topic: dict) -> dict:
        if not evidence.unread(topic) and (evidence.has_own(topic) or topic["waits"]):
            return topic
        return await evidence.make_core(self.social, self.work / "core", topic, await self.material(), await self.comments(topic))

    async def _more(self, topics: "list[dict]", turns: "list[Turn]") -> "list[dict]":
        try:
            material = await self.material()
            if not material.docs:
                raise End("nothing", "no_material")
            notes = [n for i in self.channel_ids for n in await _io(self.social.notes(i).notes)]
            await evidence.propose(self.social, self.work / "topics", material, notes)
        except Exception as exc:  # noqa: BLE001: raised again unless there is a topic to go on with
            # a pool that stays small stops nobody who has a topic; a model out of reach does
            if not topics or (isinstance(exc, End) and exc.result == "waiting"):
                raise
            logger.warning("social: no new topics were proposed", exc_info=True)
        return await _io(_pool, self.social, turns)


# ── one channel's part ───────────────────────────────────────────────────────

async def _channel(social: Any, turn: Turn, topic: dict, planned: "Optional[plan.Planned]", write: Any) -> str:
    """What became of *turn*: its row of the run, and its stand at the topic. Never raises for what goes
    wrong in it: the other channels go on."""
    result, reason, note_id, at = "failed", None, None, functools.partial(_row, social, turn.id)
    await at(step="writing")
    is_now = await _io(social.topic, topic["id"])
    if is_now["out"] or is_now["at"].get(turn.id) != turn.stood:        # the person's word, said since the run began
        await at(step="done", result="skipped", reason={"code": "put_away", "params": {}})
        return "skipped"
    try:
        await _io(social.stand, topic["id"], turn.id, "writing")
        if planned is None:
            raise End("failed", "bad_answer", step="plan")
        if planned.why:
            raise End("skipped", "left_out", why=planned.why)
        result, reason, note_id = await write(at=lambda step: at(step=step))
    except End as end:
        result, reason = end.result, end.reason
        if result == "waiting":
            reason = {"code": "model_unreachable", "params": {}}
        elif result == "failed":
            logger.warning("social: %s got no post: %s", turn.id, reason, exc_info=end.__cause__)
    except Exception as exc:  # noqa: BLE001
        logger.exception("social: %s got no post", turn.id)
        reason = {"code": "session_failed", "params": {"step": (await at())["step"], "detail": type(exc).__name__}}
    finally:        # a cancel too
        await _io(_settle, social, turn, topic["id"], result, reason, note_id)
    await at(step="done", result=None if result == "waiting" else result, reason=reason, note_id=note_id)
    return result


def _settle(social: Any, turn: Turn, topic_id: str, result: str, reason: Optional[dict], note_id: Optional[str]) -> None:
    """How the topic stands for *turn* after it. Where the post there was is still there, or nothing came of
    it, it is as before; what the person decided meanwhile stays."""
    if (social.topic(topic_id)["at"].get(turn.id) or {}).get("state") != "writing":
        return
    if result == "ready" or (result == "rejected" and not turn.replaces):
        social.stand(topic_id, turn.id, "written", note_id=note_id)
    elif result == "skipped" and not turn.replaces:
        social.stand(topic_id, turn.id, "skipped", why=reason)
    else:
        social.stand(topic_id, turn.id, None)


def _elsewhere(social: Any, topic_id: str, channel_ids: "list[str]") -> "list[tuple[str, dict]]":
    """The topic's posts that stand, as ``(channel, note)`` in the order they were made."""
    found = [(i, n) for i in channel_ids for n in social.notes(i).notes()
             if n["topic_id"] == topic_id and n["state"] in ("ready", "uploading", "published")]
    return sorted(found, key=lambda pair: str(pair[1]["made_at"]))


async def _say_alike(social: Any, topic_id: str, channel_ids: "list[str]", made: "list[str]") -> None:
    """Note which of the topic's posts is too close to one before it. What was said of a post that is
    replaced now goes."""
    try:
        posts = [(i, n) for i, n in await _io(_elsewhere, social, topic_id, channel_ids) if n["kind"] in ("pages", "posts")]
        close = await alike.find(posts) if posts else {}
        for i, note in posts:
            if note.get("alike") != close.get(i) and (i in made or note.get("alike") in made or close.get(i) in made):
                await _io(social.notes(i).update_note, note["id"], alike=close.get(i))
    except Exception:  # noqa: BLE001: the posts stand
        logger.exception("social: the posts of topic %s could not be compared", topic_id)
