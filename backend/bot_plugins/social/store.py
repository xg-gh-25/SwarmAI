"""What the channels of the Social Bot share, and the only code that writes it (docs/design/2026-12-31-social-bot.md,
"What is kept").

``Social`` is what all channels share, in ``<workspace>/Services/social/shared/``: ``settings.json``,
``topics.json`` and ``run.json``, and a channel's own settings (``<channel>/channel.json``). ``Social.notes(channel)``
is one channel's posts, comments and findings (``notes.ChannelStore``). All of it changes under one lock
(``notes``), each file replaced whole, a file that is no JSON set aside and named (``set_aside``); every function
blocks.

- A topic stands once in the pool. How it stands for a channel is ``at[channel]``, absent while it is
  open there. ``waits`` is computed on the way out and never stored.
- A block's ``own`` is always computed here, whoever sends it, and so is a core's ``version``.
- What a channel's folder held from before the move (``settings.json``, ``topics.json``, ``run.json``) is
  neither read for these nor written (``move``).

Fields beyond the design's shapes, each because a rule needs it: in ``at``, a channel being written keeps
what it was (``was``), so a failed rewrite leaves the post that stands; in ``run.json`` ``timer_day`` (the day the
timer last took its turn), ``installing`` (the drawing program is being installed: minutes, once) and ``asked`` (what
the person asked for, to make a run that waits for the model again as it was).

Public: ``Social``, ``Ahead``, ``check_channel``, ``SHARED``, ``CHANNEL``, ``BLOCK_KINDS``, ``OWN_KINDS``.
"""
from __future__ import annotations

import copy
import logging
import os
import re
import shutil
from datetime import date
from pathlib import Path
from typing import Any, Callable, Dict, Optional, Tuple

from bot_plugins.social import channels, checks, move, notes, sources, topics as topic_rules
from bot_plugins.social.notes import (ID, ChannelStore, Invalid, Refs, Refused, _bad, _find, _lock, _new_id, _read, _rows, _str, _time,
                                      _write, now)

logger = logging.getLogger(__name__)

#: the shared settings, and a channel's, with what each is before the person says it. ``days``: 0 is Monday
SHARED: "dict[str, Any]" = {
    "lines": [], "sources": [], "use_signals": True, "banned": [], "stance": "", "links": [], "at": "12:00",
    "enabled": True, "notify": True, "min_score": 7, "language": "en"}
CHANNEL: "dict[str, Any]" = {
    "on": True, "days": list(range(7)), "reader": "", "voice": "", "language": "en", "account": "", "window": False}

#: settings now and as they would be, by channel; None: what all channels share
Ahead = Dict[Optional[str], Tuple[dict, dict]]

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
_LINE_ID = re.compile(r"[a-z0-9-]{1,40}")
_AT = re.compile(r"([01]\d|2[0-3]):[0-5]\d")
_LANGUAGE = re.compile(r"[a-z]{2}(-[A-Za-z]{2,4})?")


def _known(raw: Any, fields: "dict[str, Any]") -> "dict[str, Any]":
    """*raw*, a change of settings; ``Invalid`` names a field nobody knows, so that none is dropped quietly."""
    if not isinstance(raw, dict):
        raise _bad("settings", "the settings are an object")
    for key in raw:
        if key not in fields:
            raise _bad(str(key)[:60], "no such setting")
    return raw


def _source(raw: Any, field: str, known: dict[str, dict]) -> dict:
    if not isinstance(raw, dict):
        raise _bad(field, "a source is a folder and a pattern")
    pattern = _str(raw.get("pattern", "*.md"), f"{field}.pattern", 100, 1)
    if "/" in pattern or "\\" in pattern:
        raise _bad(f"{field}.pattern", "the pattern is one for file names, such as *.md")
    folder = Path(os.path.expanduser(_str(raw.get("path"), f"{field}.path", 1000, 1)))
    # the id stays only with its folder: a topic's sources name a file inside that one
    sid = raw.get("id")
    same = known.get(sid) if isinstance(sid, str) else None
    if same and same["path"] == str(folder):
        # not looked for again: a drive that is not connected now stops no other change
        return {"id": sid, "path": str(folder), "pattern": pattern}
    try:
        there = folder.is_absolute() and folder.is_dir()
        wide = there and folder.resolve() in (Path(folder.anchor), Path.home().resolve())
    except (OSError, ValueError):
        there = wide = False
    if not there:
        raise _bad(f"{field}.path", "there is no such folder")
    if wide:
        raise _bad(f"{field}.path", "choose the folder that holds the material, not a whole disk or home folder")
    return {"id": _new_id(), "path": str(folder), "pattern": pattern}


def _flags(raw: dict, *keys: str) -> dict:
    for key in keys:
        if not isinstance(raw[key], bool):
            raise _bad(key, f"{key} is on or off")
    return {key: raw[key] for key in keys}


def _language(raw: dict) -> str:
    if not isinstance(raw["language"], str) or not _LANGUAGE.fullmatch(raw["language"]):
        raise _bad("language", "a language code, such as zh or en")
    return raw["language"]


def check_shared(raw: dict, old: dict) -> dict:
    """The shared settings, whole; ``Invalid`` names the first field that cannot be."""
    lines = raw["lines"]
    if not isinstance(lines, list) or not 1 <= len(lines) <= 8:
        raise _bad("lines", "1 to 8 lines to write about")
    out: "dict[str, Any]" = {"lines": []}
    for i, line in enumerate(lines):
        if not isinstance(line, dict):
            raise _bad(f"lines[{i}]", "a line has a name and what it is about")
        lid = line.get("id") or _new_id()
        if not isinstance(lid, str) or not _LINE_ID.fullmatch(lid) or lid in {x["id"] for x in out["lines"]}:
            raise _bad(f"lines[{i}].id", "each line has its own id of a-z, 0-9 and -")
        out["lines"].append({"id": lid, "name": _str(line.get("name"), f"lines[{i}].name", 60, 1),
                             "about": _str(line.get("about", ""), f"lines[{i}].about", 1000)})
    if not isinstance(raw["sources"], list) or len(raw["sources"]) > 20:
        raise _bad("sources", "at most 20 folders")
    known = {s["id"]: s for s in old.get("sources") or []}
    out["sources"] = [_source(s, f"sources[{i}]", known) for i, s in enumerate(raw["sources"])]
    if len({s["id"] for s in out["sources"]}) != len(out["sources"]):
        raise _bad("sources", "each folder once")
    if not isinstance(raw["banned"], list) or len(raw["banned"]) > 300:
        raise _bad("banned", "at most 300 words")
    words = [_str(w, f"banned[{i}]", 60) for i, w in enumerate(raw["banned"])]
    out["banned"] = list({w.casefold(): w for w in words if w}.values())
    if type(raw["min_score"]) is not int or not 7 <= raw["min_score"] <= 10:
        raise _bad("min_score", "a whole number from 7 to 10")
    if not isinstance(raw["at"], str) or not _AT.fullmatch(raw["at"]):
        raise _bad("at", "a time as HH:MM")
    out |= {"min_score": raw["min_score"], "at": raw["at"], **_flags(raw, "use_signals", "enabled", "notify"),
            "language": _language(raw), "stance": _str(raw["stance"], "stance", 8000)}
    if not isinstance(raw["links"], list) or len(raw["links"]) > MAX_LINKS:
        raise _bad("links", f"at most {MAX_LINKS} addresses")
    for i, link in enumerate(raw["links"]):
        try:
            channels.web_address(_str(link, f"links[{i}]", 500, 1), "a link")
        except channels.HandbookError:
            raise _bad(f"links[{i}]", "an address that begins with https://") from None
    out["links"] = list(dict.fromkeys(x.strip() for x in raw["links"]))
    return {k: out[k] for k in SHARED}


def _of_a_chat(raw: Any, old: "list[dict]", field: str, keys: "tuple[str, ...]", same: "Callable[[dict], Any]") -> Any:
    """The rows of a list as a chat gave them, each with the id of the row it is now: by the id it names, else by
    *same* (its name, its folder). Posts and topics hang on that id, and no card shows it."""
    if not isinstance(raw, list):
        return raw
    known = {x["id"]: x for x in old}

    def said(row: dict) -> "tuple[str, ...]":
        """What a card says of the row: all but its id."""
        return tuple(str(row.get(key) or "").strip() for key in keys if key != "id")
    for i, row in enumerate(raw):
        if not isinstance(row, dict):
            raise _bad(f"{field}[{i}]", f"an object with {', '.join(keys)}")
        for key in row:
            if key not in keys:
                raise _bad(f"{field}[{i}].{str(key)[:60]}", "no such setting")
        if (given := row.get("id")) is None:
            continue
        if not isinstance(given, str) or given not in known:
            raise _bad(f"{field}[{i}].id", "no such id: leave it out for a new one")
        if any(what(row) != what(known[given]) and any(what(row) == what(x) for x in old) for what in (same, said)):
            raise _bad(f"{field}[{i}].id", "this id is another one's: the card could not show that")
    taken, out = {row.get("id") for row in raw}, []
    for row in raw:
        if row.get("id") is None:
            was = next((x["id"] for x in old if x["id"] not in taken and same(x) == same(row)), None)
            taken.add(was)
            row = {**{k: v for k, v in row.items() if k != "id"}, **({"id": was} if was else {})}
        out.append(row)
    return out


def _folder(row: dict) -> str:
    return str(Path(os.path.expanduser(str(row.get("path") or "")).strip()))


def check_channel(channel_id: str, raw: Any, old: Optional[dict]) -> dict:
    """A channel's settings, whole: *raw* over *old*, or over what the channel is without a word."""
    channel = channels.get(channel_id)
    raw = {**CHANNEL, "language": channel.language, **(old or {}), **_known(raw, CHANNEL)}
    out: "dict[str, Any]" = _flags(raw, "on", "window")
    if out["window"] and "window" not in channel.ways:
        raise _bad("window", "there is no window for this channel")
    days = raw["days"]
    if not isinstance(days, list) or not all(type(d) is int and 0 <= d <= 6 for d in days):
        raise _bad("days", "days of the week, 0 (Monday) to 6")
    out["days"] = sorted(set(days))
    out["reader"], out["voice"] = _str(raw["reader"], "reader", 2000), _str(raw["voice"], "voice", 8000)
    out["language"], out["account"] = _language(raw), _str(raw["account"], "account", 100)
    return {k: out[k] for k in CHANNEL}


class Social(Refs):
    """What all channels share, in one workspace (module docstring)."""

    def __init__(self, workspace: Optional[Path] = None) -> None:
        self.root = notes.social_root(workspace)
        self.workspace = self.root.parents[1]       # what a session's read scope is bound to
        self.dir = self.root / move.SHARED

    @property
    def work_dir(self) -> Path:
        """Where what a run may read is copied, removed when it ends."""
        return self.dir / "work"

    # ── settings ──

    def is_set_up(self) -> bool:
        return bool(self.settings())

    def moved(self) -> Optional[str]:
        """None, or what became of the move of an older installation: ``moving``, ``failed``."""
        return move.state(self.root)

    def settings(self) -> dict:
        """The shared settings, ``{}`` before the Bot is set up."""
        with _lock:
            got = _read(self.dir / "settings.json", dict)
        return {k: got.get(k, copy.deepcopy(default)) for k, default in SHARED.items()} if got else {}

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
            with _lock:
                if self.settings() != old:
                    continue
                self._there(first)
                self._put_shared(old, new)
                return new

    def _put_shared(self, old: dict, new: dict) -> None:
        at = now()
        if new["enabled"] and (not old.get("enabled") or old["at"] != new["at"]) and new["at"] <= at.strftime("%H:%M"):
            self.set_timer_day(at.date().isoformat())
        _write(self.dir / "settings.json", new)

    def look_ahead(self, shared: "Optional[dict]", own: "dict[str, dict]") -> Ahead:
        """What a chat's change of settings would make of them, checked as a save is, and nothing written: for the
        shared settings (None) and each channel named, what stands there now and what would. A channel that is not
        set up stands as it is without a word: off. ``Invalid`` also for a change that changes nothing."""
        self._there(False)
        out: Ahead = {}
        if shared:
            old, new = self.settings(), dict(_known(shared, SHARED))
            for field, keys, same in (("lines", ("id", "name", "about"), lambda x: str(x.get("name") or "").strip()),
                                      ("sources", ("id", "path", "pattern"), _folder)):
                if field in new:
                    new[field] = _of_a_chat(new[field], old[field], field, keys, same)
            out[None] = (old, check_shared({**copy.deepcopy(old), **new}, old))
        for channel, raw in own.items():
            if channel not in channels.CHANNELS:
                raise _bad(f"channels.{str(channel)[:40]}", "no such platform")
            old = self.channel_settings(channel, unset=True) or {}
            try:
                out[channel] = (old, check_channel(channel, raw, old))
            except Invalid as exc:
                raise _bad(f"channels.{channel}.{exc.params['field']}", str(exc)) from None
        out = {where: both for where, both in out.items() if both[0] != both[1]}
        if not out:
            raise _bad("settings", "nothing of it differs from what stands there now")
        return out

    def save_ahead(self, ahead: Ahead) -> None:
        """Write what ``look_ahead`` answered, all of it or nothing. ``Refused`` (``edited``) when one of the settings
        it changes is another one by now, in any field: they are stored whole."""
        with _lock:
            self._there(False)
            for where, (old, _new) in ahead.items():
                if (self.settings() if where is None else self.channel_settings(where, unset=True)) != old:
                    raise Refused("edited", "the settings were changed meanwhile")
            before: "list[tuple[Path, Any]]" = []
            try:
                for where, (old, new) in ahead.items():
                    path = self.dir / "settings.json" if where is None else self.root / where / "channel.json"
                    before += [(p, _read(p, dict)) for p in ((path, self.dir / "run.json") if where is None else (path,))]
                    if where is None:
                        self._put_shared(old, new)
                    else:
                        _write(path, new)
            except BaseException:
                for path, was in before:
                    try:
                        if was is None:
                            path.unlink(missing_ok=True)
                        else:
                            _write(path, was)
                    except OSError:         # the others are put back all the same
                        logger.exception("social: %s could not be put back", path)
                raise

    def channel_settings(self, channel_id: str, *, unset: bool = False) -> Optional[dict]:
        """A channel's own settings, None while it is not set up; with *unset* what it is then: off."""
        channel = channels.get(channel_id)
        with _lock:
            got = _read(self.root / channel.id / "channel.json", dict)
        if got is None and not unset:
            return None
        return {k: ({"on": False} if got is None else got).get(k, copy.deepcopy(default))
                for k, default in {**CHANNEL, "language": channel.language}.items()}

    def save_channel(self, channel_id: str, body: Any) -> dict:
        """Change a channel's settings, or set it up: *body* over what is there."""
        channel = channels.get(channel_id)
        with _lock:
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
        with _lock:
            return [{**copy.deepcopy(_TOPIC), **t} for t in _rows(_read(self.dir / "topics.json", list))]

    def _change(self, topic_id: Optional[str], fn: "Callable[[list[dict], dict], Any]") -> dict:
        """Change the pool under the lock by *fn* (the pool, the topic); the topic after it."""
        with _lock:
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

    def new_topic(self, row: dict) -> dict:
        """*row* as a new topic; ``Invalid`` for a line or a source the settings do not have."""
        if row.get("line") not in {x["id"] for x in self.settings().get("lines") or []}:
            raise Invalid("invalid", "no such line", field="line")
        refs = list(dict.fromkeys(str(r) for r in row.get("sources") or []))
        if len(refs) > topic_rules.MAX_SOURCES:
            raise Invalid("invalid", "too many sources", field="sources")
        self._check_refs(refs)
        return {**copy.deepcopy(_TOPIC), "id": _new_id(), "line": row["line"],
                "title": _str(row.get("title"), "title", topic_rules.TITLE_CHARS, 1),
                "claim": _str(row.get("claim") or "", "claim", topic_rules.CLAIM_CHARS), "sources": refs,
                "from": row.get("from") or "sources", "comment_ids": list(row.get("comment_ids") or []), "created_at": now().isoformat()}

    def add_topics(self, rows: "list[dict]") -> "list[dict]":
        """Add the topics whose claim is new and return them. Of the ones a session proposed
        (``from: sources``) an unusable one is left out; any other is ``Invalid``."""
        new = []
        for row in rows:        # looks at the person's folders: not under the lock
            try:
                new.append(self.new_topic(row))
            except Invalid as exc:
                if (row.get("from") or "sources") != "sources":
                    raise
                logger.info("social: a proposed topic was left out: %s", exc)
        return self.append_topics(new)

    def append_topics(self, new: "list[dict]") -> "list[dict]":
        """Add those of *new* whose claim nobody made and return them."""
        with _lock:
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
        if not said and (asked or came != "person" and not self.ref_ok(came)):
            raise Invalid("bad_source", "a block names where it comes from", field=f"{at}.from", ref=str(came)[:300])
        if came != "person" and not came.startswith(sources.SIGNAL):     # a feed's text is not kept here to look in
            there = checks._numbers(said or sources.read(self, came) or "")
            known = {form for number in there for form in (number, *checks._date_parts(number))}
            for number in checks._numbers(block["text"]):
                parts = checks._date_parts(number)
                if number not in known and not (parts and known.issuperset(parts)):
                    raise Invalid("number_unsourced", "a number that does not stand in its source", field=f"{at}.text", number=number)
        return {**block, "own": self._own(block)}

    def set_core(self, topic_id: str, blocks: Any, *, version: Optional[int] = None, read: "Optional[dict[str, str]]" = None) -> dict:
        """The blocks a topic is written from. Each is checked unless it stands there already: it names its
        source, and its numbers stand in it. The version rises when anything changed. *version*: the one the
        caller saw, 0 for none; ``Refused`` (``edited``) when it is another one now. *read*: the answers the blocks
        were taken from, by question. Each is marked as read; a block of one that says something else by now is
        left out, and its question stays unread."""
        if not isinstance(blocks, list) or len(blocks) > MAX_BLOCKS:
            raise _bad("blocks", f"at most {MAX_BLOCKS} blocks")
        while True:
            topic = self.topic(topic_id)
            core = topic["core"] or {"version": 0, "blocks": []}
            if version is not None and version != core["version"]:
                raise Refused("edited", "the evidence was changed meanwhile", version=core["version"])
            there = {b["id"]: b for b in core["blocks"]}
            says = {q["id"]: q["answer"] for q in topic["questions"]}
            taken = {qid for qid, text in (read or {}).items() if says.get(qid) == text}
            changed = {f"answer:{qid}" for qid in read or {} if qid not in taken}
            new: "list[dict]" = []
            for i, raw in enumerate(blocks):        # looks at the person's folders: not under the lock
                if isinstance(raw, dict) and raw.get("from") in changed:
                    continue
                same = there.get(raw.get("id")) if isinstance(raw, dict) and isinstance(raw.get("id"), str) else None
                keep = same is not None and all(raw.get(k, same[k]) == same[k] for k in ("kind", "text", "holds_when", "from"))
                new.append(dict(same) if keep else self._block(raw, f"blocks[{i}]", topic))
            _name_blocks(new, set(there))
            with _lock:
                fresh = self.topic(topic_id)
                if fresh["core"] != topic["core"] or read and fresh["questions"] != topic["questions"]:
                    continue

                def one(_pool: "list[dict]", t: dict) -> None:
                    for q in t["questions"]:
                        if q["id"] in taken:
                            q["read"] = q["answer"]
                    if new != core["blocks"] or t["core"] is None and not read:
                        t["core"] = {"version": core["version"] + 1, "made_at": now().isoformat(), "blocks": new}
                return self._change(topic_id, one)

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
                {"id": f"q{last + i}", **q, "answer": None, "read": None} for i, q in enumerate(new, 1)]
        return self._change(topic_id, one)

    def answer(self, topic_id: str, answers: Any) -> dict:
        """Keep the person's answers, by question; an empty one takes it back. A core that stands is newer
        then: what was written from it did not know the answer. What stands in it from an answer says what the
        answer says now, or goes with it; a block the person changed is theirs (``from: person``) and stays."""
        if not isinstance(answers, dict) or not answers:
            raise _bad("answers", "an answer for each question by its id")
        said = {k: _str(v if v is not None else "", f"answers.{str(k)[:20]}", ANSWER_CHARS) or None for k, v in answers.items()}

        def one(_pool: "list[dict]", topic: dict) -> None:
            before = copy.deepcopy(topic["questions"])
            for qid, text in said.items():
                question = _find(topic["questions"], qid, "question")
                if topic["core"] and question["answer"] != text:
                    _follow(topic["core"], f"answer:{qid}", text)
                if question["answer"] != text:      # given again in the same words it is read again too
                    question["read"] = None
                question["answer"] = text
            if topic["core"] and topic["questions"] != before:
                topic["core"]["version"] += 1
        return self._change(topic_id, one)

    # ── the run ──

    def _run_file(self) -> dict:
        return _read(self.dir / "run.json", dict) or {}

    def run(self) -> Optional[dict]:
        """The last or the running day's work."""
        with _lock:
            got = self._run_file()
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
        with _lock:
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
        with _lock:
            return self._run_file().get("timer_day")

    def set_timer_day(self, day: Optional[str]) -> None:
        with _lock:
            _write(self.dir / "run.json", {**self._run_file(), "timer_day": day})

    # ── the channels, and order ──

    def notes(self, channel: str) -> ChannelStore:
        """The store of one channel; KeyError for one there is not."""
        return ChannelStore(self, channel)

    def every_channel(self) -> "list[ChannelStore]":
        """The channels that have a folder, also one that is off now."""
        return [self.notes(c) for c in channels.CHANNELS if (self.root / c).is_dir()]

    def set_aside(self) -> "list[str]":
        """The files that were no JSON, by where they are now; the page says them."""
        shared = [f"{move.SHARED}/{p.name}" for p in self.dir.glob("*.json.corrupt-*")]
        return sorted(shared + [f"{store.root.name}/{name}" for store in self.every_channel() for name in store.set_aside()])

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


def unread(topic: dict) -> "list[dict]":
    """The questions with an answer no session has taken evidence from. It is kept with the question (``read``: the words
    that were read) and not seen from the blocks: one the person corrected or took out must not come back."""
    return [q for q in topic["questions"] if q["answer"] and q.get("read") != q["answer"]]


def _follow(core: dict, ref: str, text: Optional[str]) -> None:
    """The blocks from the answer *ref* were cut from words that are not there any more: until the next session reads
    the new ones, one block says them whole, the person's own before another; without an answer all go."""
    mine = sorted((b for b in core["blocks"] if b["from"] == ref), key=lambda b: not b["own"])
    kept = [{**mine[0], "text": text, "holds_when": ""}] if mine and text else []
    core["blocks"] = [k for b in core["blocks"] for k in ([b] if b["from"] != ref else kept if b is mine[0] else [])]


def _name_blocks(blocks: "list[dict]", known: "set[str]") -> None:
    """Each block has an id of its own; a new one gets one no block had in this core."""
    used: "set[str]" = set()
    last = max((int(i[1:]) for i in {*known, *(b["id"] for b in blocks if isinstance(b["id"], str))} if _BLOCK_ID.fullmatch(i)), default=0)
    for block in blocks:
        if not (isinstance(block["id"], str) and _BLOCK_ID.fullmatch(block["id"])) or block["id"] in used:
            last += 1
            block["id"] = f"b{last}"
        used.add(block["id"])
