"""What the publishing Bot keeps, and the only code that writes it
(docs/design/2026-12-29-publishing-bot.md, "What is kept, and where" and "Shapes").

``<workspace>/Services/social/<platform>/``: ``settings.json``, ``topics.json``,
``comments.json``, ``findings.json``, ``run.json``, ``notes/<note id>/`` and ``work/``. Each
file is read, changed and replaced whole by a rename under one lock for the process, so two
changes at once lose nothing; only the backend that runs the service writes here, and an agent
goes through the routes. Every function blocks: call it on a worker thread.

- A path is made from an id this store issued (``ID``), never from a field of a file: a note's
  id is the name of its folder.
- A file that is no JSON is renamed (``core.data_safety.isolate_store``) and named by
  ``set_aside``; a file that cannot be read at all raises, so nothing is written over it.
- A note's state changes only as ``MOVES`` says.
- New pages and the cards they show are taken together: ``swap_pages`` puts the folder and its
  ``swap.json`` in place first, and what a crash leaves is finished by ``tidy``.

Fields beyond the design's shapes, each because a rule needs it: a note's ``put_away_at`` (its
pages go 30 days later), a topic's ``was`` (its state before it was written) and ``reason``
(why it was dropped), ``timer_day`` in ``run.json`` (the day the timer last took its turn), and
a comment's ``kind`` null until it was read.

Public: ``Store``, ``StoreError``, ``NotFound``, ``Refused``, ``Invalid``, ``METRICS``,
``now``, ``social_root``, ``holds_social``.
"""
from __future__ import annotations

import copy
import fnmatch
import json
import logging
import os
import re
import secrets
import shutil
import stat
import threading
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path, PurePosixPath
from typing import Any, Callable, Iterable, Optional, Union
from urllib.parse import urlsplit

from core.social import platforms, topics as topic_rules

logger = logging.getLogger(__name__)

ID = re.compile(r"[a-z0-9-]{4,40}")
_LINE_ID = re.compile(r"[a-z0-9-]{1,40}")
_AT = re.compile(r"([01]\d|2[0-3]):[0-5]\d")
_LANGUAGE = re.compile(r"[a-z]{2}(-[A-Za-z]{2,4})?")
KEEP_PUT_AWAY = timedelta(days=30)
MAX_COMMENTS = 500          # of one note
COMMENT_CHARS = 1000
DRAFT_CHARS = 120
MAX_FILM = 1024 ** 3
MAX_COVER = 20 * 1024 ** 2

COUNTS = ("shown", "views", "likes", "collects", "comments", "shares", "follows")
#: the numbers of one read; ``cover_rate`` is a fraction, the others are counts
METRICS = ("cover_rate", *COUNTS)
HOW = ("page", "screenshot", "person")
COMMENT_STATES = ("open", "answered", "ignored", "topic")

#: who may go where is the design's transition table
MOVES = frozenset({
    ("ready", "uploading"), ("uploading", "ready"), ("uploading", "published"), ("ready", "published"),
    ("published", "ready"), ("ready", "dropped"), ("dropped", "ready"), ("rejected", "ready")})

_SETTINGS: dict[str, Any] = {
    "lines": [], "voice": "", "reader": "", "sources": [], "use_signals": True, "banned": [],
    "min_score": 8, "at": "12:00", "enabled": True, "notify": True, "language": "en", "account": ""}
_NOTE: dict[str, Any] = {
    "id": "", "state": "ready", "kind": "pages", "line": "", "topic_id": None, "title": "", "body": "",
    "tags": [], "cards": [], "pages": 0, "film_s": None, "sources": [], "score": None,
    "review": {"changes": [], "reason": ""}, "form": {"cover": None, "title": None}, "problems": [],
    "made_at": None, "published_at": None, "published_by": None, "platform_id": None, "judgment": None,
    "edited_at": None, "put_away_at": None, "reads": []}
_FIXED = frozenset({"id", "made_at", "reads"})      # never by update_note
_TEXT = frozenset({"title", "body", "tags", "cards"})
_RUN: dict[str, Any] = {
    "id": "", "by": "person", "topic_id": None, "step": "material", "started_at": None, "ended_at": None,
    "result": None, "reason": None, "note_ids": [], "installing": False}

_lock = threading.RLock()


class StoreError(Exception):
    """What the store does not do: ``code`` and ``params`` say why."""

    def __init__(self, code: str, message: str = "", **params: Any) -> None:
        super().__init__(message or code)
        self.code, self.params = code, params


class NotFound(StoreError):
    """No such note, topic, comment or finding."""


class Refused(StoreError):
    """Not in the state it is in now."""


class Invalid(StoreError):
    """A value that cannot be taken; ``params["field"]`` names it."""


def now() -> datetime:
    return datetime.now().astimezone()


def social_root(workspace: Optional[Path] = None) -> Path:
    from config import get_swarmws
    return Path(workspace or get_swarmws()) / "Services" / "social"


def holds_social(path: Path) -> bool:
    """*path* is in the publishing Bots' folder, or is a folder that holds it: what a route for
    any file of the workspace asks before it changes one, since the settings are read as the
    person's words. Blocking."""
    from utils.disk_spelling import fold
    root, target = (Path(fold(str(p.resolve()))) for p in (social_root(), Path(path)))
    return target == root or root in target.parents or target in root.parents


def _new_id() -> str:
    return secrets.token_hex(6)


def _time(value: Any) -> Optional[datetime]:
    try:
        at = datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return None
    return at if at.tzinfo else at.astimezone()


def _write(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{secrets.token_hex(4)}.tmp")
    try:
        with tmp.open("w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=1)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def _read(path: Path, kind: type) -> Any:
    """The JSON of *path*, None when there is none; what is no JSON of this *kind* is set aside."""
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(value, kind):
            return value
    except FileNotFoundError:
        return None
    except ValueError:          # also text that is no UTF-8
        pass
    from core.data_safety import isolate_store
    logger.warning("social: %s is no JSON and was set aside as %s", path, isolate_store(path).name)
    return None


def _rows(value: Any) -> list[dict]:
    return [r for r in value or [] if isinstance(r, dict) and r.get("id")]


def _find(rows: list[dict], row_id: Any, what: str) -> dict:
    row = next((r for r in rows if r["id"] == row_id), None)
    if row is None:
        raise NotFound("not_found", f"no such {what}")
    return row


def number(name: str, value: Any) -> Union[int, float, None]:
    """One number of a read; None stays None: not known is never 0."""
    if value is None:
        return None
    whole = isinstance(value, int) and not isinstance(value, bool)
    if name == "cover_rate":
        if (whole or isinstance(value, float)) and 0 <= value <= 1:
            return float(value)
    elif whole and 0 <= value < 10 ** 12:
        return value
    raise Invalid("invalid", f"{name} is not a number this can be", field=name)


# ── settings ─────────────────────────────────────────────────────────────────

def _bad(field: str, why: str) -> Invalid:
    return Invalid("invalid", why, field=field)


def _str(raw: Any, field: str, most: int, least: int = 0) -> str:
    if not isinstance(raw, str) or not least <= len(raw.strip()) <= most:
        raise _bad(field, f"{field} is a text of {least} to {most} characters")
    return raw.strip()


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


def check_settings(raw: Any, old: dict) -> dict:
    """*raw* as settings, whole; ``Invalid`` names the first field that cannot be."""
    if not isinstance(raw, dict):
        raise _bad("settings", "the settings are an object")
    raw = {**_SETTINGS, **raw}
    lines = raw["lines"]
    if not isinstance(lines, list) or not 1 <= len(lines) <= 8:
        raise _bad("lines", "1 to 8 lines to write about")
    out: dict[str, Any] = {"lines": []}
    for i, line in enumerate(lines):
        if not isinstance(line, dict):
            raise _bad(f"lines[{i}]", "a line has a name and what it is about")
        lid = line.get("id") or _new_id()
        if not isinstance(lid, str) or not _LINE_ID.fullmatch(lid) or lid in {x["id"] for x in out["lines"]}:
            raise _bad(f"lines[{i}].id", "each line has its own id of a-z, 0-9 and -")
        out["lines"].append({"id": lid, "name": _str(line.get("name"), f"lines[{i}].name", 60, 1),
                             "about": _str(line.get("about", ""), f"lines[{i}].about", 1000)})
    out["voice"] = _str(raw["voice"], "voice", 8000)
    out["reader"] = _str(raw["reader"], "reader", 2000)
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
    score = raw["min_score"]
    if not isinstance(score, int) or isinstance(score, bool) or not 7 <= score <= 10:
        raise _bad("min_score", "a whole number from 7 to 10")
    out["min_score"] = score
    if not isinstance(raw["at"], str) or not _AT.fullmatch(raw["at"]):
        raise _bad("at", "a time as HH:MM")
    out["at"] = raw["at"]
    for key in ("use_signals", "enabled", "notify"):
        if not isinstance(raw[key], bool):
            raise _bad(key, f"{key} is on or off")
        out[key] = raw[key]
    if not isinstance(raw["language"], str) or not _LANGUAGE.fullmatch(raw["language"]):
        raise _bad("language", "a language code, such as zh or en")
    out["language"] = raw["language"]
    out["account"] = _str(raw["account"], "account", 100)
    return out


class Store:
    """The files of one platform in one workspace (module docstring)."""

    def __init__(self, platform_id: str, workspace: Optional[Path] = None) -> None:
        self.platform = platforms.get(platform_id)
        self.platform_id = platform_id
        self.root = social_root(workspace) / platform_id
        self.workspace = self.root.parents[2]       # what a session's read scope is bound to

    @property
    def work_dir(self) -> Path:
        return self.root / "work"

    # ── settings ──

    def is_set_up(self) -> bool:
        return bool(self.settings())

    def settings(self) -> dict:
        """The settings, ``{}`` before the Bot is set up."""
        with _lock:
            got = _read(self.root / "settings.json", dict)
        return {**copy.deepcopy(_SETTINGS), **got} if got else {}

    def save_settings(self, raw: Any, *, first: Optional[bool] = None) -> dict:
        """The settings, checked whole. *first*: True for the setup, made once; False for a
        change of what is set up. A time already past when it is set is not made up today."""
        while True:
            old = self.settings()
            if first is not None and first is bool(old):
                raise Refused("set_up" if old else "not_set_up", "the Bot is set up already" if old
                              else "the Bot is not set up")
            new = check_settings(raw, old)      # looks at the person's folders: not under the lock
            with _lock:
                if self.settings() != old:
                    continue
                at = now()
                if new["enabled"] and (not old.get("enabled") or old["at"] != new["at"]) \
                        and new["at"] <= at.strftime("%H:%M"):
                    self.set_timer_day(at.date().isoformat())
                _write(self.root / "settings.json", new)
                return new

    def resolve(self, ref: Any) -> Optional[Path]:
        """The file of a source ref, or None: inside its source's folder, of its pattern, a
        plain file, and reached through no link."""
        if not isinstance(ref, str) or ":" not in ref or "\\" in ref or "\0" in ref:
            return None
        sid, rel = ref.split(":", 1)
        source = next((s for s in self.settings().get("sources") or [] if s["id"] == sid), None)
        inside = PurePosixPath(rel)
        if source is None or not inside.parts or inside.is_absolute() \
                or not fnmatch.fnmatch(inside.name, source["pattern"]):
            return None
        try:
            folder = Path(source["path"]).resolve(strict=True)
            here = folder.joinpath(*inside.parts)
            # a link or a .. anywhere on the way makes the real path another one
            if here.resolve(strict=True) != here or not stat.S_ISREG(here.stat().st_mode):
                return None
        except (OSError, RuntimeError, ValueError):
            return None
        return here

    def ref_ok(self, ref: Any) -> bool:
        """A source ref that may be stored: a file (``resolve``), or a feed's https address."""
        if isinstance(ref, str) and ref.startswith("signal:"):
            # printable and without a space: an address goes into the brief, no other text does
            if len(ref) > 2000 or not re.fullmatch(r"signal:https://[!-~]+", ref):
                return False
            try:
                return bool(urlsplit(ref[len("signal:"):]).hostname)
            except ValueError:
                return False
        return self.resolve(ref) is not None

    def _check_refs(self, refs: Iterable[Any]) -> None:
        for ref in refs:
            if not self.ref_ok(ref):
                raise Invalid("bad_source", "a source that is not in the chosen folders", field="sources",
                              ref=str(ref)[:300])

    # ── topics ──

    def topics(self) -> list[dict]:
        with _lock:
            return _rows(_read(self.root / "topics.json", list))

    def topic(self, topic_id: str) -> dict:
        return _find(self.topics(), topic_id, "topic")

    def _topic(self, row: dict) -> dict:
        """*row* as a new topic; ``Invalid`` for a line or a source the settings do not have."""
        if row.get("line") not in {x["id"] for x in self.settings().get("lines") or []}:
            raise Invalid("invalid", "no such line", field="line")
        refs = list(dict.fromkeys(str(r) for r in row.get("sources") or []))
        if len(refs) > topic_rules.MAX_SOURCES:
            raise Invalid("invalid", "too many sources", field="sources")
        self._check_refs(refs)
        return {"id": _new_id(), "line": row["line"],
                "title": _str(row.get("title"), "title", topic_rules.TITLE_CHARS, 1),
                "claim": _str(row.get("claim") or "", "claim", topic_rules.CLAIM_CHARS),
                "sources": refs, "from": row.get("from") or "sources",
                "comment_ids": list(row.get("comment_ids") or []), "state": topic_rules.OPEN,
                "created_at": now().isoformat()}

    def add_topics(self, rows: list[dict]) -> list[dict]:
        """Add the topics whose claim is new and return them. Of the ones a session proposed
        (``from: sources``) an unusable one is left out; any other is ``Invalid``."""
        new = []
        for row in rows:        # looks at the person's folders: not under the lock
            try:
                new.append(self._topic(row))
            except Invalid as exc:
                if (row.get("from") or "sources") != "sources":
                    raise
                logger.info("social: a proposed topic was left out: %s", exc)
        return self._append_topics(new)

    def _append_topics(self, new: list[dict]) -> list[dict]:
        with _lock:
            topics = self.topics()
            new = topic_rules.fresh(new, topic_rules.used_claims(topics, self.notes()))
            if sum(t["state"] == topic_rules.OPEN for t in topics) + len(new) > topic_rules.MAX_OPEN:
                raise Refused("too_many_topics", "there are too many open topics")
            if new:
                _write(self.root / "topics.json", topics + new)
            return new

    def update_topic(self, topic_id: str, *, unless: Optional[str] = None, **changes: Any) -> dict:
        """Change a topic; its ``state`` as ``topics.put`` does. ``Refused`` when it is *unless*."""
        with _lock:
            topics = self.topics()
            topic = _find(topics, topic_id, "topic")
            if topic["state"] == unless:
                raise Refused("state", f"the topic is {unless}")
            state = changes.pop("state", None)
            topic.update({k: v for k, v in changes.items() if k != "id"})
            if state is not None:
                topic_rules.put(topics, topic_id, state)
            _write(self.root / "topics.json", topics)
            return topic

    def order_topic(self, topic_id: str, *, state: Optional[str] = None, move: bool = False,
                    before: Optional[str] = None) -> dict:
        """The person's change of a topic: its state, and its place (``topics.change``)."""
        with _lock:
            topics = self.topics()
            topic = _find(topics, topic_id, "topic")
            if move and before is not None:
                _find(topics, before, "topic")
            if state is not None and state != topic["state"]:
                if topic["state"] not in topic_rules.PERSON_STATES or state not in topic_rules.PERSON_STATES:
                    raise Refused("state", f"a topic that is {topic['state']} cannot become {state}")
                topic.pop("reason", None)
            topic_rules.change(topics, topic_id, state, move, before)
            _write(self.root / "topics.json", topics)
            return topic

    # ── notes ──

    def note_dir(self, note_id: str) -> Path:
        """The folder of a note; ``NotFound`` for what is no id this store issues."""
        if not isinstance(note_id, str) or not ID.fullmatch(note_id):
            raise NotFound("not_found", "no such note")
        return self.root / "notes" / note_id

    def _put_note(self, note: dict) -> dict:
        _write(self.note_dir(note["id"]) / "note.json", note)
        return note

    def note(self, note_id: str) -> dict:
        with _lock:
            got = _read(self.note_dir(note_id) / "note.json", dict)
        if got is None:
            raise NotFound("not_found", "no such note")
        return {**copy.deepcopy(_NOTE), **got, "id": note_id}

    def notes(self) -> list[dict]:
        """Every note, the newest first."""
        with _lock:
            try:
                names = [e.name for e in os.scandir(self.root / "notes") if e.is_dir(follow_symlinks=False)]
            except FileNotFoundError:
                return []
            out = []
            for name in filter(ID.fullmatch, names):
                try:
                    out.append(self.note(name))
                except NotFound:        # set aside, or not finished
                    continue
        return sorted(out, key=lambda n: str(n["made_at"]), reverse=True)

    def new_note(self, fields: dict, *, film: Optional[Path] = None, cover: Optional[bytes] = None) -> dict:
        """A new note, ``ready`` or ``rejected``, with an id of its own. *film* and *cover* are
        copied first: the note is there only once it is whole."""
        note = {**copy.deepcopy(_NOTE), **{k: v for k, v in fields.items() if k in _NOTE and k not in _FIXED}}
        if note["state"] not in ("ready", "rejected"):
            raise Refused("state", f"a new note cannot be {note['state']}")
        note["id"], note["made_at"] = _new_id(), now().isoformat()
        note["put_away_at"] = note["made_at"] if note["state"] == "rejected" else None
        if note["state"] == "rejected":     # its problems name what was no source
            note["sources"] = [s for s in note["sources"] if self.ref_ok(s.get("ref"))]
        self._check_refs(s.get("ref") for s in note["sources"])
        # a name no id can have: not listed, and cleared at the next start when a copy was cut
        fresh = self.root / "notes" / f".new-{note['id']}"
        fresh.mkdir(parents=True)
        try:
            if film is not None:
                _copy_film(film, fresh / "film.mp4")
            if cover is not None:
                (fresh / "cover.png").write_bytes(cover)
            _write(fresh / "note.json", note)
            os.rename(fresh, self.note_dir(note["id"]))
        except BaseException:
            shutil.rmtree(fresh, ignore_errors=True)
            raise
        return note

    def update_note(self, note_id: str, *, expect_state: Union[str, Iterable[str], None] = None,
                    **changes: Any) -> dict:
        """Change a note. ``Refused`` when it is in none of *expect_state*, when ``MOVES`` does
        not lead to the new state, or when its text is changed while it is uploaded."""
        unknown = set(changes) - (set(_NOTE) - _FIXED)
        if unknown:
            raise ValueError(f"not a note's field to change: {', '.join(sorted(unknown))}")
        with _lock:
            note = self.note(note_id)
            was, to = note["state"], changes.get("state", note["state"])
            expected = {expect_state} if isinstance(expect_state, str) else set(expect_state or {was})
            if was not in expected:
                raise Refused("uploading" if was == "uploading" else "state", f"the note is {was}", state=was)
            if was == "uploading" and _TEXT & set(changes):
                raise Refused("uploading", "the note is being uploaded", state=was)
            if to != was:
                self._move(note, to)
            note.update(changes)
            return self._put_note(note)

    @staticmethod
    def _move(note: dict, to: str) -> None:
        was = note["state"]
        if (was, to) not in MOVES:
            raise Refused("state", f"a note that is {was} cannot become {to}", state=was)
        if was == "published":
            if note["reads"]:
                raise Refused("has_reads", "its numbers were read already", state=was)
            note.update(published_at=None, published_by=None, platform_id=None)
        if to == "published":
            note.update(published_at=now().isoformat(), published_by="person")
        note["put_away_at"] = now().isoformat() if to == "dropped" else None

    def swap_pages(self, note_id: str, new_dir: Path, *, cards: list[dict]) -> dict:
        """Take the pages drawn in *new_dir* (``01.png`` …) and the *cards* they show."""
        with _lock:
            note, home = self.note(note_id), self.note_dir(note_id)
            if note["state"] in ("uploading", "published"):
                raise Refused("uploading" if note["state"] == "uploading" else "state",
                              f"the note is {note['state']}", state=note["state"])
            names = sorted(p.name for p in Path(new_dir).glob("*.png"))
            if not names or names != [f"{i:02d}.png" for i in range(1, len(names) + 1)]:
                raise ValueError(f"not the pages of a note: {names}")
            self._finish_swap(note_id)      # one that failed half way, before its folder is used again
            staged = home / "pages.next"
            shutil.move(str(new_dir), str(staged))
            _write(staged / "swap.json", {"cards": cards, "pages": len(names)})     # from here it is finished
            self._finish_swap(note_id)
            return self.note(note_id)

    def _finish_swap(self, note_id: str) -> None:
        """The steps after ``swap.json`` stands; each may have been the last one before a crash."""
        home = self.note_dir(note_id)
        pages, staged, old = home / "pages", home / "pages.next", home / "pages.old"
        if (staged / "swap.json").is_file():
            if pages.exists():
                shutil.rmtree(old, ignore_errors=True)
                os.rename(pages, old)
            os.rename(staged, pages)
        elif not pages.exists() and old.exists():
            os.rename(old, pages)
        swap = _read(pages / "swap.json", dict)
        if swap is not None:
            note = self.note(note_id)
            if note["put_away_at"]:         # drawn again on the way back: its days begin anew
                note["put_away_at"] = now().isoformat()
            self._put_note({**note, "cards": swap["cards"], "pages": swap["pages"]})
            (pages / "swap.json").unlink()
        shutil.rmtree(staged, ignore_errors=True)
        shutil.rmtree(old, ignore_errors=True)

    def page(self, note_id: str, n: int) -> Optional[Path]:
        """The picture *n* of a note, from 1; a film's only one is its cover."""
        note = self.note(note_id)
        home = self.note_dir(note_id)
        file = home / "cover.png" if note["kind"] == "film" and n == 1 else home / "pages" / f"{int(n):02d}.png"
        return file if 1 <= n <= self.platform.page_max and file.is_file() else None

    def picture(self, note_id: str, n: int) -> Optional[tuple[bytes, str]]:
        """The bytes of ``page`` and their ETag, never from the middle of a swap."""
        with _lock:
            file = self.page(note_id, n)
            if file is None:
                return None
            st = file.stat()
            return file.read_bytes(), f'"{st.st_mtime_ns:x}-{st.st_size:x}"'

    def film(self, note_id: str) -> Optional[Path]:
        self.note(note_id)
        file = self.note_dir(note_id) / "film.mp4"
        return file if file.is_file() else None

    def add_read(self, note_id: str, read: dict) -> None:
        """One look at a published note's numbers. ``day`` is counted here."""
        values = {k: number(k, read.get(k)) for k in METRICS}
        if read.get("how") not in HOW:
            raise _bad("how", "how it was read")
        if all(v is None for v in values.values()):
            raise _bad("numbers", "no number was given")
        with _lock:
            note = self.note(note_id)
            since = _time(note["published_at"])
            if note["state"] != "published" or since is None:
                raise Refused("state", "the note is not published", state=note["state"])
            at = _time(read.get("at")) or now()
            day = max(1, (at - since).days)
            self._put_note({**note, "reads": [
                *note["reads"], {"at": at.isoformat(), "day": day, "how": read["how"], **values}]})

    # ── comments ──

    def comments(self) -> list[dict]:
        with _lock:
            return _rows(_read(self.root / "comments.json", list))

    def comment(self, comment_id: str) -> dict:
        return _find(self.comments(), comment_id, "comment")

    def add_comments(self, note_id: str, rows: list[dict]) -> int:
        """Keep the comments not known yet; how many were new. A read gives every comment
        again and names none, so the same words count as known as often as they are there."""
        with _lock:
            self.note(note_id)
            comments = self.comments()
            mine = Counter(_words(c["text"]) for c in comments if c["note_id"] == note_id)
            room, seen, new = MAX_COMMENTS - mine.total(), Counter(), []
            for row in rows:
                text = str(row.get("text") or "").strip()[:COMMENT_CHARS]
                key = _words(text)
                seen[key] += 1
                if not key or seen[key] <= mine[key] or len(new) >= room:
                    continue
                at = _time(row.get("at"))
                new.append({"id": _new_id(), "note_id": note_id, "text": text,
                            "at": at.isoformat() if at else None, "kind": None, "same_as": None,
                            "state": "open", "draft": "",
                            "how": row["how"] if row.get("how") in HOW else "page"})
            if new:
                _write(self.root / "comments.json", comments + new)
            return len(new)

    def update_comment(self, comment_id: str, **changes: Any) -> dict:
        """The person's change: ``state`` (never ``topic``, which ``take_comments`` makes) and
        ``draft``."""
        def one(comments: list[dict]) -> dict:
            comment = _find(comments, comment_id, "comment")
            if "state" in changes and "topic" in (comment["state"], changes["state"]):
                raise Refused("state", "it is a topic already" if comment["state"] == "topic" else "not a state to set")
            comment.update(changes)
            return comment
        return self.change("comments", one)

    def take_comments(self, comment_ids: list[str], topic: dict) -> dict:
        """The *topic* made of these comments, which are no longer open then."""
        new = self._topic({**topic, "comment_ids": comment_ids})
        with _lock:
            comments = self.comments()
            taken = [_find(comments, i, "comment") for i in comment_ids]
            if taken[0]["state"] == "topic":
                raise Refused("state", "it is a topic already")
            (added,) = self._append_topics([new])
            for comment in taken:
                comment["state"] = "topic"
            _write(self.root / "comments.json", comments)
            return added

    # ── findings, and a change of a whole list ──

    def findings(self) -> list[dict]:
        with _lock:
            return _rows(_read(self.root / "findings.json", list))

    def change(self, name: str, fn: Callable[[list[dict]], Any]) -> Any:
        """Change the list ``comments`` or ``findings`` in place under the lock; what *fn*
        returns. *fn* is short and calls no model."""
        with _lock:
            rows = {"comments": self.comments, "findings": self.findings}[name]()
            before = copy.deepcopy(rows)
            out = fn(rows)
            if rows != before:
                _write(self.root / f"{name}.json", rows)
            return out

    # ── the run ──

    def _run_file(self) -> dict:
        return _read(self.root / "run.json", dict) or {}

    def run(self) -> Optional[dict]:
        """The last or the running making of a note."""
        with _lock:
            got = self._run_file()
        if not (isinstance(got.get("id"), str) and ID.fullmatch(got["id"])):
            return None             # its work folder is made from the id
        return {**copy.deepcopy(_RUN), **{k: v for k, v in got.items() if k in _RUN}}

    def set_run(self, **changes: Any) -> dict:
        """Change the run. One with a ``result`` has ended. After that a change that says who
        asks (``by``) or a step to do begins a new run, with an id and a start of its own unless
        they are given; any other is about the one that ended."""
        unknown = set(changes) - set(_RUN)
        if unknown:
            raise ValueError(f"not a run's field: {', '.join(sorted(unknown))}")
        if "id" in changes and not (isinstance(changes["id"], str) and ID.fullmatch(changes["id"])):
            raise ValueError("not an id")
        with _lock:
            run = self.run()
            begins = {"id", "by", "started_at"} & set(changes) or changes.get("step", "done") != "done"
            if run is None or (run["ended_at"] and begins):
                run = {**copy.deepcopy(_RUN), "id": _new_id(), "started_at": now().isoformat()}
            run.update(changes)
            if run["result"] and not run["ended_at"]:
                run["ended_at"] = now().isoformat()
            _write(self.root / "run.json", {**run, "timer_day": self._run_file().get("timer_day")})
            return run

    def timer_day(self) -> Optional[str]:
        """The local day the timer last took its turn."""
        with _lock:
            return self._run_file().get("timer_day")

    def set_timer_day(self, day: Optional[str]) -> None:
        with _lock:
            _write(self.root / "run.json", {**self._run_file(), "timer_day": day})

    # ── order ──

    def set_aside(self) -> list[str]:
        """The files that were no JSON, by where they are now; the page says them."""
        found = [*self.root.glob("*.json.corrupt-*"), *self.root.glob("notes/*/note.json.corrupt-*")]
        return sorted(p.relative_to(self.root).as_posix() for p in found)

    def tidy(self) -> Optional[dict]:
        """What a backend that stopped in the middle left behind; before anything runs. The run
        it cut, now ended."""
        cut_run = None
        with _lock:
            run = self.run()
            shutil.rmtree(self.work_dir, ignore_errors=True)
            for cut in self.root.glob("notes/.new-*"):
                shutil.rmtree(cut, ignore_errors=True)
            for note in self.notes():
                self._finish_swap(note["id"])
                if note["state"] == "uploading":
                    self.update_note(note["id"], state="ready")
            since = _time(run["started_at"]) if run else None
            written = {n["topic_id"] for n in self.notes()
                       if since and (made := _time(n["made_at"])) and made >= since}
            for topic in self.topics():
                if topic["state"] == topic_rules.WRITING:       # its note may stand already
                    self.update_topic(topic["id"], state=topic_rules.WRITTEN if topic["id"] in written
                                      else topic_rules.NEXT)
            if run and not run["ended_at"]:
                cut_run = self.set_run(result="failed", reason={"code": "interrupted", "params": {}})
        self.expire()
        return cut_run

    def expire(self) -> None:
        """The pages of a note put away 30 days ago go; its words and cards stay."""
        with _lock:
            for note in self.notes():
                since = _time(note["put_away_at"])
                if note["state"] in ("rejected", "dropped") and since and now() - since > KEEP_PUT_AWAY:
                    shutil.rmtree(self.note_dir(note["id"]) / "pages", ignore_errors=True)


def _words(text: Any) -> str:
    return " ".join(str(text or "").split())


def _copy_film(source: Path, target: Path) -> None:
    """Copy a finished film, at most ``MAX_FILM`` bytes also when it still grows."""
    with source.open("rb") as src, target.open("xb") as out:
        head = src.read(12)
        if head[4:8] != b"ftyp":
            raise Invalid("invalid", "the film is no mp4", field="file")
        size = out.write(head)
        while chunk := src.read(1024 ** 2):
            size += out.write(chunk)
            if size > MAX_FILM:
                raise Invalid("invalid", "the film is larger than 1 GB", field="file")
