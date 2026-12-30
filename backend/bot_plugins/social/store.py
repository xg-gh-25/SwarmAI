"""What the Social Bot keeps, and the only code that writes it (docs/design/2026-12-31-social-bot.md,
"What is kept").

``Social`` is what all channels share, in ``<workspace>/Services/social/shared/``: ``settings.json``,
``topics.json`` and ``run.json``. ``Social.notes(channel)`` is one channel's own: its settings
(``channel.json``) and, by the store of the publishing Bot's engine (``bot_plugins/publishing/store.py``),
its posts, comments and findings. All of it changes under that store's one lock, each file replaced whole,
a file that is no JSON set aside and named (``set_aside``); every function blocks.

- A topic stands once in the pool. How it stands for a channel is ``at[channel]``, absent while it is
  open there. ``waits`` is computed on the way out and never stored.
- A block's ``own`` is always computed here, whoever sends it, and so is a core's ``version``.
- What a channel's folder held from before the move (``settings.json``, ``topics.json``, ``run.json``) is
  neither read for these nor written (``move``).

Fields beyond the design's shapes, each because a rule needs it: in ``at``, a channel being written keeps
what it was (``was``), so a failed rewrite leaves the post that stands; in ``run.json`` ``timer_day``, as
before, ``installing`` (the drawing program is being installed: minutes, once) and ``asked`` (what the
person asked for, to make a run that waits for the model again as it was).

Public: ``Social``, ``ChannelStore``, ``SHARED``, ``CHANNEL``, ``BLOCK_KINDS``, ``OWN_KINDS``.
"""
from __future__ import annotations

import copy
import logging
import re
import shutil
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Callable, Iterable, Optional, Union

from bot_plugins.publishing import checks, sources, store as engine, topics as topic_rules
from bot_plugins.publishing.store import ID, Invalid, NotFound, Refused, Store, _bad, _find, _new_id, _read, _rows, _str, _time, _write, now
from bot_plugins.social import channels, move

logger = logging.getLogger(__name__)

#: the shared settings, and a channel's, with what each is before the person says it. ``days``: 0 is Monday
SHARED: "dict[str, Any]" = {
    "lines": [], "sources": [], "use_signals": True, "banned": [], "stance": "", "links": [], "at": "12:00",
    "enabled": True, "notify": True, "min_score": 8, "language": "en"}
CHANNEL: "dict[str, Any]" = {
    "on": True, "days": list(range(7)), "reader": "", "voice": "", "language": "en", "account": "", "window": False}

BLOCK_KINDS = ("number", "story", "steps", "fact", "quote", "limit")
#: the kinds a block that only this person could have is of
OWN_KINDS = ("number", "story", "steps")
STATES = ("writing", "written", "skipped", "dropped")
MAX_BLOCKS = 40
MAX_QUESTIONS = 3           # asked at once
BLOCK_CHARS = 4000
HOLDS_CHARS = 600
QUESTION_CHARS = 400
ANSWER_CHARS = 4000
MAX_LINKS = 20

_TOPIC: "dict[str, Any]" = {
    "comment_ids": [], "next": False, "out": False, "not_before": None, "channels": None, "core": None,
    "questions": [], "at": {}}
_RUN: "dict[str, Any]" = {
    "id": "", "by": "person", "topic_id": None, "timer_day": None, "step": "material", "channels": {},
    "started_at": None, "ended_at": None, "result": None, "reason": None, "installing": False, "asked": None}
_ANSWER = re.compile(r"answer:(q[0-9]{1,4})")
_BLOCK_ID = re.compile(r"b[0-9]{1,4}")
#: a comparison of groups, which nothing makes any more
_COMPARED = ("line", "kind", "cover", "title")


def _known(raw: Any, fields: "dict[str, Any]") -> "dict[str, Any]":
    """*raw*, a change of settings; ``Invalid`` names a field nobody knows, so that none is dropped quietly."""
    if not isinstance(raw, dict):
        raise _bad("settings", "the settings are an object")
    for key in raw:
        if key not in fields:
            raise _bad(str(key)[:60], "no such setting")
    return raw


def check_shared(raw: dict, old: dict) -> dict:
    """The shared settings, whole; ``Invalid`` names the first field that cannot be."""
    out = {k: v for k, v in engine.check_settings({k: raw[k] for k in raw if k in engine._SETTINGS}, old).items() if k in SHARED}
    out["stance"] = _str(raw["stance"], "stance", 8000)
    if not isinstance(raw["links"], list) or len(raw["links"]) > MAX_LINKS:
        raise _bad("links", f"at most {MAX_LINKS} addresses")
    for i, link in enumerate(raw["links"]):
        try:
            channels.web_address(_str(link, f"links[{i}]", 500, 1), "a link")
        except channels.HandbookError:
            raise _bad(f"links[{i}]", "an address that begins with https://") from None
    out["links"] = list(dict.fromkeys(x.strip() for x in raw["links"]))
    return {k: out[k] for k in SHARED}


def check_channel(channel_id: str, raw: Any, old: Optional[dict]) -> dict:
    """A channel's settings, whole: *raw* over *old*, or over what the channel is without a word."""
    channel = channels.get(channel_id)
    raw = {**CHANNEL, "language": channel.language, **(old or {}), **_known(raw, CHANNEL)}
    out: "dict[str, Any]" = {}
    for key in ("on", "window"):
        if not isinstance(raw[key], bool):
            raise _bad(key, f"{key} is on or off")
        out[key] = raw[key]
    if out["window"] and "window" not in channel.ways:
        raise _bad("window", "there is no window for this channel")
    days = raw["days"]
    if not isinstance(days, list) or not all(type(d) is int and 0 <= d <= 6 for d in days):
        raise _bad("days", "days of the week, 0 (Monday) to 6")
    out["days"] = sorted(set(days))
    out["reader"], out["voice"] = _str(raw["reader"], "reader", 2000), _str(raw["voice"], "voice", 8000)
    if not isinstance(raw["language"], str) or not engine._LANGUAGE.fullmatch(raw["language"]):
        raise _bad("language", "a language code, such as zh or en")
    out["language"], out["account"] = raw["language"], _str(raw["account"], "account", 100)
    return {k: out[k] for k in CHANNEL}


class _Shared(Store):
    """The engine's store over ``shared/``: its settings, the sources in them, the timer's day."""

    def __init__(self, root: Path) -> None:
        self.platform, self.platform_id = SimpleNamespace(id=move.SHARED), move.SHARED
        self.root, self.workspace = root / move.SHARED, root.parents[1]

    def settings(self) -> dict:
        with engine._lock:
            got = _read(self.root / "settings.json", dict)
        return {k: got.get(k, copy.deepcopy(default)) for k, default in SHARED.items()} if got else {}


class Social:
    """What all channels share, in one workspace (module docstring)."""

    def __init__(self, workspace: Optional[Path] = None) -> None:
        self.root = engine.social_root(workspace)
        self.workspace = self.root.parents[1]
        self._shared = _Shared(self.root)
        self.dir = self._shared.root

    @property
    def work_dir(self) -> Path:
        """Where what a run may read is copied, removed when it ends."""
        return self._shared.work_dir

    # ── settings ──

    def is_set_up(self) -> bool:
        return bool(self.settings())

    def moved(self) -> Optional[str]:
        """None, or what became of the move of an older installation: ``moving``, ``failed``."""
        return move.state(self.root)

    def settings(self) -> dict:
        """The shared settings, ``{}`` before the Bot is set up."""
        return self._shared.settings()

    def _there(self, first: bool) -> None:
        if self.moved():
            raise Refused("not_moved", "what the Bot kept before is not moved yet")
        if first is self.is_set_up():
            raise Refused("set_up" if first else "not_set_up", "the Bot is set up already" if first else "the Bot is not set up")

    def save_settings(self, body: Any, *, first: bool) -> dict:
        """Change the shared settings: *body* over what is there, checked whole. *first*: the set-up, made
        once. A time already past when it is set is not made up today."""
        _known(body, SHARED)
        while True:
            self._there(first)
            old = self.settings()
            new = check_shared({**copy.deepcopy(SHARED), **old, **body}, old)     # looks at the person's folders: not under the lock
            with engine._lock:
                if self.settings() != old:
                    continue
                self._there(first)
                at = now()
                if new["enabled"] and (not old.get("enabled") or old["at"] != new["at"]) and new["at"] <= at.strftime("%H:%M"):
                    self.set_timer_day(at.date().isoformat())
                _write(self.dir / "settings.json", new)
                return new

    def channel_settings(self, channel_id: str) -> Optional[dict]:
        """A channel's own settings, None while it is not set up."""
        channel = channels.get(channel_id)
        with engine._lock:
            got = _read(self.root / channel.id / "channel.json", dict)
        if got is None:
            return None
        return {k: got.get(k, copy.deepcopy(default)) for k, default in {**CHANNEL, "language": channel.language}.items()}

    def save_channel(self, channel_id: str, body: Any) -> dict:
        """Change a channel's settings, or set it up: *body* over what is there."""
        channel = channels.get(channel_id)
        with engine._lock:
            self._there(False)
            new = check_channel(channel.id, body, self.channel_settings(channel.id))
            _write(self.root / channel.id / "channel.json", new)
            return new

    def on(self) -> "list[str]":
        """The channels the person turned on."""
        out = []
        for channel in channels.CHANNELS:
            try:
                if (self.channel_settings(channel) or {}).get("on") is True:
                    out.append(channel)
            except OSError:         # not readable now: that stops no other
                logger.warning("social: the settings of %s cannot be read", channel, exc_info=True)
        return out

    # ── topics ──

    def _pool(self) -> "list[dict]":
        with engine._lock:
            return [{**copy.deepcopy(_TOPIC), **t} for t in _rows(_read(self.dir / "topics.json", list))]

    def _change(self, topic_id: Optional[str], fn: "Callable[[list[dict], dict], Any]") -> dict:
        """Change the pool under the lock by *fn* (the pool, the topic); the topic after it."""
        with engine._lock:
            pool = self._pool()
            topic = _find(pool, topic_id, "topic")
            before = copy.deepcopy(pool)
            fn(pool, topic)
            pool.sort(key=lambda t: not t["next"])      # stable: the others keep their order
            if pool != before:
                _write(self.dir / "topics.json", pool)
            return _seen(topic)

    def topics(self) -> "list[dict]":
        return [_seen(t) for t in self._pool()]

    def topic(self, topic_id: str) -> dict:
        return _seen(_find(self._pool(), topic_id, "topic"))

    def _new_topic(self, row: dict) -> dict:
        """*row* as a new topic; ``Invalid`` for a line or a source the settings do not have."""
        got = self._shared._topic(row)
        got.pop("state")
        return {**got, **{k: v for k, v in copy.deepcopy(_TOPIC).items() if k not in got}}

    def add_topics(self, rows: "list[dict]") -> "list[dict]":
        """Add the topics whose claim is new and return them. Of the ones a session proposed
        (``from: sources``) an unusable one is left out; any other is ``Invalid``."""
        new = []
        for row in rows:        # looks at the person's folders: not under the lock
            try:
                new.append(self._new_topic(row))
            except Invalid as exc:
                if (row.get("from") or "sources") != "sources":
                    raise
                logger.info("social: a proposed topic was left out: %s", exc)
        return self._append(new)

    def _append(self, new: "list[dict]") -> "list[dict]":
        with engine._lock:
            pool = self._pool()
            posts = []
            for store in self.every_channel():
                try:
                    posts += store.notes()
                except OSError:     # its claims are not known now; that stops no topic for the others
                    logger.warning("social: the posts of %s cannot be read", store.platform_id, exc_info=True)
            new = topic_rules.fresh(new, topic_rules.used_claims(pool, posts))
            if sum(not t["out"] and not t["at"] for t in pool) + len(new) > topic_rules.MAX_OPEN:
                raise Refused("too_many_topics", "there are too many open topics")
            if new:
                _write(self.dir / "topics.json", pool + new)
            return [_seen(t) for t in new]

    def update_topic(self, topic_id: str, **changes: Any) -> dict:
        """Change ``next`` (one topic is, and it stands first), ``out``, ``not_before`` (a day or None),
        ``channels`` (ids or None), or its place: ``before`` a topic, None for the end."""
        unknown = set(changes) - {"next", "out", "not_before", "channels", "before"}
        if unknown:
            raise ValueError(f"not a topic's field to change: {', '.join(sorted(unknown))}")
        for key in ("next", "out"):
            if key in changes and not isinstance(changes[key], bool):
                raise _bad(key, f"{key} is true or false")
        if changes.get("not_before") is not None:
            try:
                changes["not_before"] = date.fromisoformat(changes["not_before"]).isoformat()
            except (TypeError, ValueError):
                raise _bad("not_before", "a day as YYYY-MM-DD") from None
        picked = changes.get("channels")
        if picked is not None and not (isinstance(picked, list) and all(isinstance(c, str) and c in channels.CHANNELS for c in picked)):
            raise _bad("channels", "ids of channels, or null for every one that is on")
        if picked is not None:
            changes["channels"] = list(dict.fromkeys(picked))

        def one(pool: "list[dict]", topic: dict) -> None:
            if "before" in changes and changes["before"] != topic_id:
                before = changes["before"]
                other = None if before is None else _find(pool, before, "topic")
                pool.remove(topic)
                pool.insert(len(pool) if other is None else pool.index(other), topic)
            topic.update({k: v for k, v in changes.items() if k != "before"})
            if changes.get("next"):
                topic["out"] = False
                for other in pool:
                    other["next"] = other is topic
            elif topic["out"]:
                topic["next"] = False
        return self._change(topic_id, one)

    def stand(self, topic_id: str, channel: str, state: Optional[str], *, why: Optional[dict] = None,
              note_id: Optional[str] = None, unless: "tuple[str, ...]" = ()) -> dict:
        """How the topic stands for *channel*: one of ``STATES``, None for open again. Open again after it
        was being written is what it was before, so a failed rewrite leaves the post that stands. ``Refused``
        when it stands as one of *unless*."""
        channels.get(channel)
        if state is not None and state not in STATES:
            raise ValueError(f"no state of a topic: {state}")

        def one(_pool: "list[dict]", topic: dict) -> None:
            before = topic["at"].pop(channel, None)
            if before and before["state"] in unless:
                raise Refused("state", f"the topic is {before['state']} there", state=before["state"], channel=channel)
            if state is None:
                if before and before["state"] == "writing" and before.get("was"):
                    topic["at"][channel] = before["was"]
                return
            row = {"state": state, "why": why, "note_id": note_id}
            if state == "writing":
                row["was"] = before.get("was") if before and before["state"] == "writing" else before
            elif state in ("written", "skipped"):
                topic["next"] = False           # its turn was taken
            topic["at"][channel] = row
        return self._change(topic_id, one)

    # ── the core and the questions ──

    def _own(self, block: dict) -> bool:
        """Whether only this person could have it: from their documents, their answer or their own words,
        and a number, a story or steps. What a feed said is anybody's."""
        return block["kind"] in OWN_KINDS and not block["from"].startswith(sources.SIGNAL)

    def _block(self, raw: Any, at: str, topic: dict) -> dict:
        """*raw* as a block, checked against where it comes from; reads the person's folders."""
        if not isinstance(raw, dict) or raw.get("kind") not in BLOCK_KINDS:
            raise _bad(f"{at}.kind", f"one of {', '.join(BLOCK_KINDS)}")
        block = {"id": raw.get("id"), "kind": raw["kind"], "text": _str(raw.get("text"), f"{at}.text", BLOCK_CHARS, 1),
                 "holds_when": _str(raw.get("holds_when") or "", f"{at}.holds_when", HOLDS_CHARS), "from": raw.get("from")}
        came = block["from"]
        asked = _ANSWER.fullmatch(came) if isinstance(came, str) else None
        said = asked and next((q["answer"] for q in topic["questions"] if q["id"] == asked[1]), None)
        if not said and (asked or came != "person" and not self._shared.ref_ok(came)):
            raise Invalid("bad_source", "a block names where it comes from", field=f"{at}.from", ref=str(came)[:300])
        if came != "person" and not came.startswith(sources.SIGNAL):     # a feed's text is not kept here to look in
            there = checks._numbers(said or sources.read(self._shared, came) or "")
            known = {form for number in there for form in (number, *checks._date_parts(number))}
            for number in checks._numbers(block["text"]):
                parts = checks._date_parts(number)
                if number not in known and not (parts and known.issuperset(parts)):
                    raise Invalid("number_unsourced", "a number that does not stand in its source", field=f"{at}.text", number=number)
        return {**block, "own": self._own(block)}

    def set_core(self, topic_id: str, blocks: Any, *, version: Optional[int] = None) -> dict:
        """The blocks a topic is written from. Each is checked unless it stands there already: it names its
        source, and its numbers stand in it. The version rises when anything changed. *version*: the one the
        caller saw, 0 for none; ``Refused`` (``edited``) when it is another one now."""
        if not isinstance(blocks, list) or len(blocks) > MAX_BLOCKS:
            raise _bad("blocks", f"at most {MAX_BLOCKS} blocks")
        while True:
            topic = self.topic(topic_id)
            core = topic["core"] or {"version": 0, "blocks": []}
            if version is not None and version != core["version"]:
                raise Refused("edited", "the evidence was changed meanwhile", version=core["version"])
            there = {b["id"]: b for b in core["blocks"]}
            new: "list[dict]" = []
            for i, raw in enumerate(blocks):        # looks at the person's folders: not under the lock
                same = there.get(raw.get("id")) if isinstance(raw, dict) and isinstance(raw.get("id"), str) else None
                keep = same is not None and all(raw.get(k, same[k]) == same[k] for k in ("kind", "text", "holds_when", "from"))
                new.append(dict(same) if keep else self._block(raw, f"blocks[{i}]", topic))
            _name_blocks(new, set(there))
            with engine._lock:
                if self.topic(topic_id)["core"] != topic["core"]:
                    continue
                if topic["core"] is not None and new == core["blocks"]:
                    return topic
                return self._change(topic_id, lambda _pool, t: t.update(core={
                    "version": core["version"] + 1, "made_at": now().isoformat(), "blocks": new}))

    def ask(self, topic_id: str, questions: Any) -> dict:
        """Put at most ``MAX_QUESTIONS`` questions ``{"text", "why"}`` to the person, in place of those not
        answered yet. An answered one stays: a block may name it, and its id is not given again."""
        if not isinstance(questions, list) or not 0 < len(questions) <= MAX_QUESTIONS:
            raise _bad("questions", f"1 to {MAX_QUESTIONS} questions")
        new = [{"text": _str(q.get("text") if isinstance(q, dict) else None, f"questions[{i}].text", QUESTION_CHARS, 1),
                "why": _str(q.get("why") or "", f"questions[{i}].why", QUESTION_CHARS)} for i, q in enumerate(questions)]

        def one(_pool: "list[dict]", topic: dict) -> None:
            last = max((int(q["id"][1:]) for q in topic["questions"]), default=0)
            topic["questions"] = [q for q in topic["questions"] if q["answer"]] + [
                {"id": f"q{last + i}", **q, "answer": None} for i, q in enumerate(new, 1)]
        return self._change(topic_id, one)

    def answer(self, topic_id: str, answers: Any) -> dict:
        """Keep the person's answers, by question; an empty one takes it back. A core that stands is newer
        then: what was written from it did not know the answer."""
        if not isinstance(answers, dict) or not answers:
            raise _bad("answers", "an answer for each question by its id")
        said = {k: _str(v if v is not None else "", f"answers.{str(k)[:20]}", ANSWER_CHARS) or None for k, v in answers.items()}

        def one(_pool: "list[dict]", topic: dict) -> None:
            before = copy.deepcopy(topic["questions"])
            for qid, text in said.items():
                _find(topic["questions"], qid, "question")["answer"] = text
            if topic["core"] and topic["questions"] != before:
                topic["core"]["version"] += 1
        return self._change(topic_id, one)

    # ── the run ──

    def run(self) -> Optional[dict]:
        """The last or the running day's work."""
        with engine._lock:
            got = self._shared._run_file()
        if not (isinstance(got.get("id"), str) and ID.fullmatch(got["id"])):
            return None             # its work folder is made from the id
        return {**copy.deepcopy(_RUN), **{k: v for k, v in got.items() if k in _RUN}}

    def set_run(self, **changes: Any) -> dict:
        """Change the run. One with a ``result`` has ended; after that a change that says who asks (``by``)
        or a step to do begins a new run. ``channels`` is laid over what is there, channel by channel and
        field by field, so two channels that are written at once lose nothing of each other."""
        unknown = set(changes) - set(_RUN)
        if unknown:
            raise ValueError(f"not a run's field: {', '.join(sorted(unknown))}")
        if "id" in changes and not (isinstance(changes["id"], str) and ID.fullmatch(changes["id"])):
            raise ValueError("not an id")
        with engine._lock:
            run = self.run()
            day = changes.pop("timer_day", self.timer_day())
            begins = {"id", "by", "started_at"} & set(changes) or changes.get("step", "done") != "done"
            if run is None or (run["ended_at"] and begins):
                run = {**copy.deepcopy(_RUN), "id": _new_id(), "started_at": now().isoformat()}
            for channel, row in (changes.pop("channels", None) or {}).items():
                run["channels"][channel] = {"step": "writing", "result": None, "reason": None, "note_id": None,
                                            **run["channels"].get(channel, {}), **row}
            run.update(changes, timer_day=day)
            if run["result"] and not run["ended_at"]:
                run["ended_at"] = now().isoformat()
            _write(self.dir / "run.json", run)
            return run

    def timer_day(self) -> Optional[str]:
        """The local day the timer last took its turn."""
        return self._shared.timer_day()

    def set_timer_day(self, day: Optional[str]) -> None:
        self._shared.set_timer_day(day)

    # ── the channels, and order ──

    def notes(self, channel: str) -> "ChannelStore":
        """The store of one channel; KeyError for one there is not."""
        return ChannelStore(self, channel)

    def every_channel(self) -> "list[ChannelStore]":
        """The channels that have a folder, also one that is off now."""
        return [self.notes(c) for c in channels.CHANNELS if (self.root / c).is_dir()]

    def set_aside(self) -> "list[str]":
        """The files that were no JSON, by where they are now; the page says them."""
        return sorted(f"{store.root.name}/{name}" for store in (self._shared, *self.every_channel()) for name in store.set_aside())

    def settle(self, topic_id: str, since: Optional[str] = None) -> None:
        """What is left of a run that ended: where the topic is still being written, it was written when a
        post of it stands (one sent back counts when it was made after *since*), else it is as before."""
        topic, start = self.topic(topic_id), _time(since)
        for channel, row in topic["at"].items():
            if row["state"] != "writing" or channel not in channels.CHANNELS:
                continue
            try:
                post = next((n for n in self.notes(channel).notes() if n["topic_id"] == topic_id and (
                    n["state"] in ("ready", "uploading", "published")
                    or n["state"] == "rejected" and start and (made := _time(n["made_at"])) and made >= start)), None)
            except OSError:
                post = None
            self.stand(topic_id, channel, "written" if post else None, note_id=post and post["id"])

    def tidy(self) -> Optional[dict]:
        """What a backend that stopped in the middle left behind; before anything runs. The run it cut,
        now ended. A channel whose files cannot be read holds up no other."""
        shutil.rmtree(self.work_dir, ignore_errors=True)
        for store in self.every_channel():
            try:
                store.tidy()
            except Exception:  # noqa: BLE001: the others are tidied, and this one is looked at again at the next start
                logger.exception("social: %s could not be tidied", store.platform_id)
        run = self.run()
        for topic in self._pool():
            self.settle(topic["id"], run["started_at"] if run and run["topic_id"] == topic["id"] else None)
        if run is None or run["ended_at"]:
            return None
        return self.end_run(run, {"code": "interrupted", "params": {}})

    def end_run(self, run: dict, reason: dict) -> dict:
        """End *run* as failed, and with it the channels that had no end yet."""
        cut = {c: {"step": "done", "result": "failed", "reason": reason} for c, row in run["channels"].items() if not row.get("result")}
        return self.set_run(result="failed", reason=reason, channels=cut)


def _seen(topic: dict) -> dict:
    """The topic with ``waits``: a question is open, and nothing only this person has is there yet."""
    own = any(b.get("own") for b in (topic["core"] or {}).get("blocks", ()))
    return {**topic, "waits": not own and any(not q.get("answer") for q in topic["questions"])}


def _name_blocks(blocks: "list[dict]", known: "set[str]") -> None:
    """Each block has an id of its own; a new one gets one no block had in this core."""
    used: "set[str]" = set()
    last = max((int(i[1:]) for i in {*known, *(b["id"] for b in blocks if isinstance(b["id"], str))} if _BLOCK_ID.fullmatch(i)), default=0)
    for block in blocks:
        if not (isinstance(block["id"], str) and _BLOCK_ID.fullmatch(block["id"])) or block["id"] in used:
            last += 1
            block["id"] = f"b{last}"
        used.add(block["id"])


class ChannelStore(Store):
    """One channel's posts, comments and findings, by the engine's rules. ``settings()`` is the shared
    ones with the channel's own over them (``language`` is what is written here, ``own_language`` the
    person's); topics, the run and the timer's day are the shared ones."""

    NOTE = {**engine._NOTE, "posts": [], "core_version": None, "blocks": None, "template": None, "angle": "",
            "remark": None, "alike": None, "sent": []}
    TEXT = engine._TEXT | {"posts"}

    def __init__(self, social: Social, channel: str) -> None:
        self.social, self.channel = social, channels.get(channel)
        self.platform, self.platform_id = self.channel.platform, self.channel.id
        self.root, self.workspace = social.root / self.channel.id, social.workspace

    # ── settings, topics and the run: shared ──

    def settings(self) -> dict:
        shared = self.social.settings()
        if not shared:
            return {}
        own = self.social.channel_settings(self.channel.id) or {**CHANNEL, "on": False, "language": self.channel.language}
        return {**shared, **own, "own_language": shared["language"]}

    def is_set_up(self) -> bool:
        return self.social.is_set_up() and self.social.channel_settings(self.channel.id) is not None

    def save_settings(self, raw: Any, *, first: Optional[bool] = None) -> dict:
        raise TypeError("a channel's settings are changed by Social.save_channel, the shared ones by Social.save_settings")

    def topics(self) -> "list[dict]":
        return self.social.topics()

    def topic(self, topic_id: str) -> dict:
        return self.social.topic(topic_id)

    def add_topics(self, rows: "list[dict]") -> "list[dict]":
        return self.social.add_topics(rows)

    def _topic(self, row: dict) -> dict:
        # made of comments: the sources of the post they are under, of which an answer is no file
        refs = [r for r in row.get("sources") or [] if self.social._shared.ref_ok(r)]
        return self.social._new_topic({**row, "sources": refs})

    def _append_topics(self, new: "list[dict]") -> "list[dict]":
        return self.social._append(new)

    def update_topic(self, topic_id: str, *, unless: Optional[str] = None, **changes: Any) -> dict:
        return self.social.update_topic(topic_id, **changes)

    def order_topic(self, *_args: Any, **_kwargs: Any) -> dict:
        raise TypeError("a topic of the shared pool is changed by Social.update_topic and Social.stand")

    def run(self) -> Optional[dict]:
        return self.social.run()

    def set_run(self, **changes: Any) -> dict:
        return self.social.set_run(**changes)

    def timer_day(self) -> Optional[str]:
        return self.social.timer_day()

    def set_timer_day(self, day: Optional[str]) -> None:
        self.social.set_timer_day(day)

    def tidy(self) -> None:
        self.tidy_notes()
        self.expire()

    # ── posts ──

    def length(self, text: str) -> int:
        """How long *text* is, as the channel counts it."""
        return channels.length(self.channel, text)

    def ref_ok(self, ref: Any) -> bool:
        """Also what the person answered or typed: its words are kept in the post, as a feed's are."""
        return ref == "person" or isinstance(ref, str) and _ANSWER.fullmatch(ref) is not None or super().ref_ok(ref)

    def note(self, note_id: str) -> dict:
        # one made before the move has none of the new fields, and is never stale
        return {"core_version": None, **super().note(note_id)}

    def new_note(self, fields: dict, **files: Any) -> dict:
        if "blocks" not in fields:          # added finished: it was not written from any
            fields = {**fields, "blocks": None}
        return super().new_note(fields, **files)

    def update_note(self, note_id: str, *, expect_state: Union[str, Iterable[str], None] = None, **changes: Any) -> dict:
        """As the engine, and what is out stays as it went out: such a post is not dropped, and none of its
        texts that are out changes. Taken back, nothing of it is out."""
        with engine._lock:
            note = self.note(note_id)
            out, posts = [s["n"] for s in note.get("sent") or []], changes.get("posts")
            if out and note["state"] != "published":
                if changes.get("state") == "dropped":
                    raise Refused("published", "a part of it is out")
                if posts is not None and any(n >= len(posts) or posts[n] != note["posts"][n] for n in out):
                    raise Refused("published", "this text is out", n=out[-1])
            if note["state"] == "published" and changes.get("state") == "ready" and "sent" in note:
                changes = {**changes, "sent": []}
            return super().update_note(note_id, expect_state=expect_state, **changes)

    def sent(self, note_id: str, n: int, url: Optional[str]) -> dict:
        """The person says that text *n* is out, at *url* when they give it. They go out in their order;
        after the last one the post is published. Said again, only the link changes."""
        with engine._lock:
            note = self.note(note_id)
            rows, count = note.get("sent") or [], len(note["posts"]) if note["kind"] == "posts" else 1
            before = next((s for s in rows if s["n"] == n), None)
            if note["state"] != "ready" and not (note["state"] == "published" and before):
                raise Refused("uploading" if note["state"] == "uploading" else "state", f"the post is {note['state']}", state=note["state"])
            if type(n) is not int or not 0 <= n < count or n > len(rows):
                raise _bad("n", "the texts of a post go out one after another")
            if url is not None and "intent" in self.channel.ways:
                if (url := channels.status_url(url)) is None:
                    raise _bad("url", "not the link of a post on X")
            elif url is not None:
                try:
                    channels.web_address(url := url.strip()[:2000], "it")
                except channels.HandbookError:
                    raise _bad("url", "an address that begins with https://") from None
            row = {"n": n, "url": url, "at": before["at"] if before else now().isoformat()}
            rows = sorted([*(s for s in rows if s["n"] != n), row], key=lambda s: s["n"])
            if note["state"] == "ready" and len(rows) == count:
                return self.update_note(note_id, expect_state="ready", sent=rows, state="published")
            return self.update_note(note_id, sent=rows)

    # ── comments and findings ──

    def findings(self) -> "list[dict]":
        """Without the comparisons code made before; what the person decided about one stays."""
        return [f for f in super().findings() if f.get("about") not in _COMPARED or f.get("decided_at")]

    async def on_payloads(self, payloads: "list[dict]") -> dict:
        """What the platform's page loaded in the window (``publishing.window``)."""
        from bot_plugins.social import posts
        return await posts.on_payloads(self, payloads)
