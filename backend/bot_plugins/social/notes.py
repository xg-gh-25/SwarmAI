"""One channel's posts, comments and findings, and the only code that writes them
(docs/design/2026-12-31-social-bot.md, "What is kept"; the rules of a post's files are those of
docs/design/2026-12-29-publishing-bot.md).

``<workspace>/Services/social/<channel>/``: ``comments.json``, ``findings.json``, ``notes/<note id>/`` and
``work/``. Each file is read, changed and replaced whole by a rename under one lock for the process, which
``store`` uses for what the channels share, so two changes at once lose nothing; only the backend that runs the
service writes here, and an agent goes through the routes. Every function blocks: call it on a worker thread.

- A path is made from an id this store issued (``ID``), never from a field of a file: a note's
  id is the name of its folder.
- A file that is no JSON is renamed (``core.data_safety.isolate_store``) and named by
  ``set_aside``; a file that cannot be read at all raises, so nothing is written over it.
- A note's state changes only as ``MOVES`` says, and what is out of a post stays as it went out.
- New pages and the cards they show are taken together: ``swap_pages`` puts the folder and its
  ``swap.json`` in place first, and what a crash leaves is finished by ``tidy``.

Fields beyond the design's shapes, each because a rule needs it: a note's ``put_away_at`` (its
pages go 30 days later), and a comment's ``kind`` null until it was read.

Public: ``ChannelStore``, ``Refs``, ``StoreError``, ``NotFound``, ``Refused``, ``Invalid``,
``now``, ``social_root``.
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

from bot_plugins.social import channels
from bot_plugins.social.platforms import METRICS

logger = logging.getLogger(__name__)

ID = re.compile(r"[a-z0-9-]{4,40}")
KEEP_PUT_AWAY = timedelta(days=30)
MAX_COMMENTS = 500          # of one note
COMMENT_CHARS = 1000
MAX_FILM = 1024 ** 3
MAX_COVER = 20 * 1024 ** 2

HOW = ("page", "screenshot", "person")

#: who may go where is the design's transition table
MOVES = frozenset({
    ("ready", "uploading"), ("uploading", "ready"), ("uploading", "published"), ("ready", "published"),
    ("published", "ready"), ("ready", "dropped"), ("dropped", "ready"), ("rejected", "ready")})

_NOTE: dict[str, Any] = {
    "id": "", "state": "ready", "kind": "pages", "line": "", "topic_id": None, "title": "", "body": "",
    "tags": [], "cards": [], "pages": 0, "film_s": None, "sources": [], "score": None,
    "review": {"changes": [], "reason": ""}, "form": {"cover": None, "title": None}, "problems": [],
    "made_at": None, "published_at": None, "published_by": None, "platform_id": None, "judgment": None,
    "edited_at": None, "put_away_at": None, "reads": [], "posts": [], "core_version": None, "blocks": None,
    "template": None, "angle": "", "remark": None, "alike": None, "sent": []}
_FIXED = frozenset({"id", "made_at", "reads"})      # never by update_note
_TEXT = frozenset({"title", "body", "tags", "cards", "posts"})
_ANSWER = re.compile(r"answer:(q[0-9]{1,4})")
#: a comparison of groups of posts, which nothing makes any more
_COMPARED = ("line", "kind", "cover", "title")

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


def _bad(field: str, why: str) -> Invalid:
    return Invalid("invalid", why, field=field)


def _str(raw: Any, field: str, most: int, least: int = 0) -> str:
    if not isinstance(raw, str) or not least <= len(raw.strip()) <= most:
        raise _bad(field, f"{field} is a text of {least} to {most} characters")
    return raw.strip()


class Refs:
    """The person's folders as the settings name them: which file a source ref is. Mixed into what has
    ``settings()``."""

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


class ChannelStore(Refs):
    """The files of one channel in one workspace (module docstring). ``settings()`` is the shared ones with
    the channel's own over them (``language`` is what is written here, ``own_language`` the person's)."""

    def __init__(self, social: Any, channel: str) -> None:
        self.social, self.channel = social, channels.get(channel)
        self.platform, self.platform_id = self.channel.platform, self.channel.id
        self.root, self.workspace = social.root / self.channel.id, social.workspace

    @property
    def work_dir(self) -> Path:
        return self.root / "work"

    # ── what is shared ──

    def settings(self) -> dict:
        shared = self.social.settings()
        if not shared:
            return {}
        return {**shared, **self.social.channel_settings(self.channel.id, unset=True), "own_language": shared["language"]}

    def is_set_up(self) -> bool:
        return self.social.is_set_up() and self.social.channel_settings(self.channel.id) is not None

    def topics(self) -> list[dict]:
        return self.social.topics()

    def set_run(self, **changes: Any) -> dict:
        return self.social.set_run(**changes)

    def length(self, text: str) -> int:
        """How long *text* is, as the channel counts it."""
        return channels.length(self.channel, text)

    def ref_ok(self, ref: Any) -> bool:
        """Also what the person answered or typed: its words are kept in the post, as a feed's are."""
        return ref == "person" or isinstance(ref, str) and _ANSWER.fullmatch(ref) is not None or super().ref_ok(ref)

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
        not lead to the new state, or when its text is changed while it is uploaded. What is out stays as it
        went out: such a post is not dropped, and none of its texts that are out changes. Taken back, nothing
        of it is out."""
        unknown = set(changes) - (set(_NOTE) - _FIXED)
        if unknown:
            raise ValueError(f"not a note's field to change: {', '.join(sorted(unknown))}")
        with _lock:
            note = self.note(note_id)
            was, to = note["state"], changes.get("state", note["state"])
            out, posts = [s["n"] for s in note["sent"]], changes.get("posts")
            if out and was != "published":
                if to == "dropped":
                    raise Refused("published", "a part of it is out")
                if posts is not None and any(n >= len(posts) or posts[n] != note["posts"][n] for n in out):
                    raise Refused("published", "this text is out", n=out[-1])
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
            note.update(published_at=None, published_by=None, platform_id=None, sent=[])
        if to == "published":
            note.update(published_at=now().isoformat(), published_by="person")
        note["put_away_at"] = now().isoformat() if to == "dropped" else None

    def sent(self, note_id: str, n: int, url: Optional[str]) -> dict:
        """The person says that text *n* is out, at *url* when they give it. They go out in their order;
        after the last one the post is published. Said again, only the link changes."""
        with _lock:
            note = self.note(note_id)
            rows, count = note["sent"], len(note["posts"]) if note["kind"] == "posts" else 1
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
            return self._list("comments")

    def _list(self, name: str) -> list[dict]:
        return _rows(_read(self.root / f"{name}.json", list))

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
                            "state": "open",
                            "how": row["how"] if row.get("how") in HOW else "page"})
            if new:
                _write(self.root / "comments.json", comments + new)
            return len(new)

    def update_comment(self, comment_id: str, **changes: Any) -> dict:
        """The person's change: ``state`` (never ``topic``, which ``take_comments`` makes)."""
        def one(comments: list[dict]) -> dict:
            comment = _find(comments, comment_id, "comment")
            if "state" in changes and "topic" in (comment["state"], changes["state"]):
                raise Refused("state", "it is a topic already" if comment["state"] == "topic" else "not a state to set")
            comment.update(changes)
            return comment
        return self.change("comments", one)

    def take_comments(self, comment_ids: list[str], topic: dict) -> dict:
        """The *topic* made of these comments, which are no longer open then."""
        # the sources of the post they are under, of which an answer is no file
        refs = [r for r in topic["sources"] if self.social.ref_ok(r)]
        new = self.social.new_topic({**topic, "comment_ids": comment_ids, "sources": refs})
        with _lock:
            comments = self.comments()
            taken = [_find(comments, i, "comment") for i in comment_ids]
            if taken[0]["state"] == "topic":
                raise Refused("state", "it is a topic already")
            (added,) = self.social.append_topics([new])
            for comment in taken:
                comment["state"] = "topic"
            _write(self.root / "comments.json", comments)
            return added

    # ── findings, and a change of a whole list ──

    def findings(self) -> list[dict]:
        """Without the comparisons of groups code made before, which mean nothing any more."""
        with _lock:
            return [f for f in self._list("findings") if f.get("about") not in _COMPARED]

    def change(self, name: str, fn: Callable[[list[dict]], Any]) -> Any:
        """Change the list ``comments`` or ``findings`` in place under the lock; what *fn*
        returns. *fn* is short and calls no model."""
        with _lock:
            rows = self._list(name)
            before = copy.deepcopy(rows)
            out = fn(rows)
            if rows != before:
                _write(self.root / f"{name}.json", rows)
            return out

    async def on_payloads(self, payloads: list[dict]) -> dict:
        """What the platform's page loaded in the window (``window``)."""
        from bot_plugins.social import posts
        return await posts.on_payloads(self, payloads)

    # ── order ──

    def set_aside(self) -> list[str]:
        """The files that were no JSON, by where they are now; the page says them."""
        found = [*self.root.glob("*.json.corrupt-*"), *self.root.glob("notes/*/note.json.corrupt-*")]
        return sorted(p.relative_to(self.root).as_posix() for p in found)

    def tidy(self) -> None:
        """What a backend that stopped in the middle left behind: half a copy goes, half a change of pages is
        finished, an upload nobody watches any more is none; and what is old goes (``expire``)."""
        with _lock:
            shutil.rmtree(self.work_dir, ignore_errors=True)
            for cut in self.root.glob("notes/.new-*"):
                shutil.rmtree(cut, ignore_errors=True)
            for note in self.notes():
                self._finish_swap(note["id"])
                if note["state"] == "uploading":
                    self.update_note(note["id"], state="ready")
        self.expire()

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
