"""One post of one channel: what the page shows of it, the person's and their chat's changes, the ways out,
its numbers and its readers' comments (docs/design/2026-12-31-social-bot.md; what this document does not
change is in 2026-12-29-publishing-bot.md).

Every change of one post goes through its lock (``_post_lock``), so an edit that draws pages, an upload and
a click never cross. The window of a channel is only touched while the person has it turned on
(``window_off`` otherwise, whatever a page shows). Only the person says that a post is out.

Public: ``view``, ``row``, ``versions``, ``media_key``, ``window_on``, ``window_state``, ``let_go``, ``way``, ``learns``,
``totals``, ``comment_view``, ``edit``, ``add_film``, ``set_state``, ``sent``, ``upload``, ``window``, ``reveal``,
``read_pictures``, ``add_numbers``, ``on_payloads``, ``patch_comment``, ``comment_topic``, ``patch_finding``, ``stop``.
"""
from __future__ import annotations

import asyncio
import functools
import hmac
import io
import logging
import os
import secrets
import shutil
import subprocess
import sys
import weakref
from datetime import timedelta
from pathlib import Path
from typing import Any, Awaitable, Callable, Optional

from bot_plugins.publishing import learning, topics as topic_rules
from bot_plugins.publishing.store import COUNTS, MAX_COVER, MAX_FILM, METRICS, Invalid, NotFound, Refused, _time, now, number
from bot_plugins.social import channels, codes, comments as comment_rules
from bot_plugins.social.store import ChannelStore
from core import executors
from core.bots import model_gate

logger = logging.getLogger(__name__)

TOTAL_DAYS = 30

_background: "set[asyncio.Task]" = set()
_locks: "weakref.WeakValueDictionary[str, asyncio.Lock]" = weakref.WeakValueDictionary()
_MEDIA = secrets.token_bytes(32)


async def _io(fn: "Callable[..., Any]", *args: Any) -> Any:
    return await executors.run_in("io", fn, *args)


def _post_lock(store: ChannelStore, note_id: str) -> asyncio.Lock:
    key = f"{store.root}/{note_id}"
    lock = _locks.get(key)
    if lock is None:
        lock = _locks[key] = asyncio.Lock()
    return lock


def learns(store: ChannelStore) -> bool:
    """Whether what just came in is still being read and judged (``_learn``)."""
    lock = _locks.get(f"{store.root}/learning")
    return lock is not None and lock.locked()


def _spawn(work: "Awaitable[None]") -> None:
    task = asyncio.ensure_future(work)
    _background.add(task)
    task.add_done_callback(_background.discard)


async def stop() -> None:
    """End what still reads and judges; the next read does it again."""
    while tasks := list(_background):
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        _background.difference_update(tasks)


# ── what the page shows ──────────────────────────────────────────────────────

def media_key(store: ChannelStore, note_id: str) -> str:
    """Opens the pictures and the film of one post until this backend ends: a browser loads them without a
    caller key, so their address carries this one, given only to who may read the post."""
    return hmac.new(_MEDIA, f"{store.channel.id}/{note_id}".encode(), "sha256").hexdigest()[:32]


def versions(topics: "list[dict]") -> "dict[str, int]":
    """The version of each topic's core now."""
    return {t["id"]: t["core"]["version"] for t in topics if t["core"]}


def _stale(note: dict, now_: "dict[str, int]") -> bool:
    """The evidence changed since it was written; never of a post from before there was a core."""
    return note["core_version"] is not None and now_.get(note["topic_id"], 0) > note["core_version"]


def comment_view(comment: dict) -> dict:
    """A comment with its points. A reply that was drafted before there were any is not shown."""
    return {"points": [], **{k: v for k, v in comment.items() if k != "draft"}}


def row(store: ChannelStore, note: dict, versions_: "dict[str, int]") -> dict:
    """A post in a list: without its long texts and its reads."""
    return {**{k: v for k, v in note.items() if k not in ("body", "cards", "reads", "blocks")},
            "last_read": next(reversed(learning.by_day(note["reads"])), None), "media": media_key(store, note["id"]),
            "stale": _stale(note, versions_), "channel": store.channel.id}


def _addresses(store: ChannelStore, note: dict) -> dict:
    """What the person's browser opens for this post. ``intent``: one address a text of a thread, None for
    one that is out, that a problem stops, or that answers a post whose link nobody pasted."""
    channel = store.channel
    out: "dict[str, Any]" = {what: channels.address(channel, what) for what in ("publish", "home")}
    if "intent" not in channel.ways or note["kind"] != "posts":
        return out
    links = {s["n"]: s["url"] for s in note.get("sent") or []}

    def one(n: int, text: str) -> Optional[str]:
        if n in links or note["problems"] or note["state"] != "ready" or n and not links.get(n - 1):
            return None
        return channels.address(channel, "intent", text=text, reply_to=links[n - 1] if n else None)
    return {**out, "intent": [one(n, text) for n, text in enumerate(note["posts"])]}


def view(store: ChannelStore, note_id: str) -> dict:
    """One post whole; what stops a finished one is asked again, since the settings may have changed. Blocking."""
    note = store.note(note_id)
    if note["state"] == "ready":
        note["problems"] = _problems_now(store, note)
    return {**note, "comments": [comment_view(c) for c in store.comments() if c["note_id"] == note_id],
            "media": media_key(store, note_id), "stale": _stale(note, versions(store.topics())), "channel": store.channel.id,
            "addresses": _addresses(store, note)}


def totals(store: ChannelStore, notes: "list[dict]") -> dict:
    """The newest known numbers of the posts of the last 30 days; a number nobody read is null."""
    since = now() - timedelta(days=TOTAL_DAYS)
    recent = [n for n in notes if n["state"] == "published" and (at := _time(n["published_at"])) and at >= since]
    out: "dict[str, Any]" = {"days": TOTAL_DAYS, "notes": len(recent)}
    for key in (k for k in COUNTS if k in store.channel.numbers):
        known = [v for n in recent
                 if (v := next((r[key] for r in reversed(n["reads"]) if r.get(key) is not None), None)) is not None]
        out[key] = sum(known) if known else None
    return out


# ── the person's and a chat's changes ────────────────────────────────────────

def _still_ready(note: dict) -> None:
    if note["state"] in ("uploading", "published"):
        raise Refused("uploading" if note["state"] == "uploading" else "state", f"the post is {note['state']}", state=note["state"])


async def _redraw(store: ChannelStore, note_id: str, new: "list[dict]") -> None:
    """Draw *new* and take the pages and the cards together. Raises what ``cards`` does: the post then keeps
    its old ones."""
    from bot_plugins.publishing import cards
    settings = await _io(store.settings)
    work = store.work_dir / f"redraw-{secrets.token_hex(8)}"

    def begin() -> "list[dict]":
        clean = [cards.clean(c, n) for n, c in enumerate(new, 1)]
        work.mkdir(parents=True)
        return clean

    def draw(clean: "list[dict]") -> None:
        cards.draw(clean, work / "pages", platform=store.platform, language=settings["language"], name=settings["account"])
        store.swap_pages(note_id, work / "pages", cards=clean)
    try:
        clean = await _io(begin)
        await executors.run_in("first_look", draw, clean)
    finally:
        await _io(functools.partial(shutil.rmtree, work, ignore_errors=True))


#: the fields a form has beside its title and tags; the others are no part of it
_OF_KIND = {"pages": ("body", "cards"), "posts": ("posts",), "film": ("body",)}


async def edit(store: ChannelStore, note_id: str, changes: dict, *, edited_at: Optional[str], by_person: bool) -> dict:
    """Change the words of a post; new ``cards`` are drawn and taken with their pages. What the checks say
    stays in ``problems``: it stops the way out, not the edit."""
    from bot_plugins.publishing import checks
    async with _post_lock(store, note_id):
        note = await _io(store.note, note_id)
        if note["edited_at"] != edited_at:
            raise Refused("edited", "the post was changed meanwhile", edited_at=note["edited_at"])
        _still_ready(note)
        for field in ("body", "cards", "posts"):
            if field in changes and field not in _OF_KIND[note["kind"]]:
                raise Invalid("invalid", f"a post of the form {note['kind']} has no {field}", field=field)
        cards = changes.pop("cards", None)
        if cards is not None and cards != note["cards"]:
            # while they are drawn a stop may leave the old cards or the new ones: what is wrong
            # with either stands until it is known which
            said = await _io(lambda: checks.problems(store, {**note, **changes, "cards": cards}, by_person=by_person))
            both = note["problems"] + [p for p in said if p not in note["problems"]]
            await _io(lambda: store.update_note(note_id, expect_state=note["state"], problems=both))
            try:
                await _redraw(store, note_id, cards)
            except BaseException:
                if (await _io(store.note, note_id))["cards"] == note["cards"]:
                    await _io(lambda: store.update_note(note_id, problems=note["problems"]))
                raise

        out = len(note.get("sent") or [])
        if out and not by_person and len(changes.get("posts", note["posts"])) <= out:
            # it would be published by that, which only the person says
            raise Refused("published", "what is left of it is out", n=out - 1)

        def keep() -> dict:
            problems = checks.problems(store, {**store.note(note_id), **changes}, by_person=by_person)
            made = store.update_note(note_id, expect_state=note["state"], problems=problems, edited_at=now().isoformat(), **changes)
            if made["state"] == "ready" and made.get("sent") and len(made["sent"]) == len(made["posts"]):
                store.update_note(note_id, state="published")       # what was still to come is not any more
            return view(store, note_id)
        return await _io(keep)


def _cover_png(path: Path) -> bytes:
    from PIL import Image
    try:
        if path.stat().st_size > MAX_COVER:
            raise ValueError("too large")
        with Image.open(path, formats=["PNG", "JPEG", "WEBP"]) as im:
            if im.width * im.height > 50_000_000:
                raise ValueError("too large")
            out = io.BytesIO()
            im.convert("RGB").save(out, "PNG")
            return out.getvalue()
    except Exception:  # noqa: BLE001: a decoder raises anything on a broken file
        raise Invalid("invalid", "the cover is no picture that can be used", field="cover") from None


def _plain_file(value: str, field: str) -> Path:
    path = Path(value).expanduser()
    try:
        if path.is_absolute() and path.resolve(strict=True).is_file():
            return path.resolve()
    except (OSError, RuntimeError, ValueError):
        pass
    raise Invalid("invalid", f"{field} is the full path of a file", field=field)


async def add_film(store: ChannelStore, fields: dict, *, file: str, cover: str, by_person: bool) -> dict:
    """A finished film becomes a ``ready`` post; its files are copied."""
    from bot_plugins.publishing import checks

    def add() -> dict:
        if not store.is_set_up():
            raise Refused("not_set_up", "the channel is not set up")
        if "film" not in store.channel.kinds:
            raise Invalid("invalid", "this channel takes no films", field="kind")
        if fields["line"] not in {x["id"] for x in store.settings()["lines"]}:
            raise Invalid("invalid", "no such line", field="line")
        film = _plain_file(file, "file")
        if film.suffix.lower() != ".mp4" or film.stat().st_size > MAX_FILM:
            raise Invalid("invalid", "the film is an mp4 of at most 1 GB", field="file")
        picture = _cover_png(_plain_file(cover, "cover"))
        note = store.new_note({**fields, "kind": "film", "state": "ready", "form": {"cover": "film", "title": None}},
                              film=film, cover=picture)
        try:
            store.update_note(note["id"], problems=checks.problems(store, note, by_person=by_person))
        except Exception:
            shutil.rmtree(store.note_dir(note["id"]), ignore_errors=True)   # never a ready post nobody checked
            raise
        return view(store, note["id"])
    return await executors.run_in("nav_action", add)        # up to 1 GB: never on the pool of short reads


def _problems_now(store: ChannelStore, note: dict) -> "list[dict]":
    """What stops it now: the limits and words as the settings are today, and what the last check of a
    model's text left (``codes.PERSON_PROBLEMS`` are the ones asked again)."""
    from bot_plugins.publishing import checks
    left = [p for p in note["problems"] if p.get("code") not in codes.PERSON_PROBLEMS]
    return checks.problems(store, note, by_person=True) + left


async def set_state(store: ChannelStore, note_id: str, to: str, *, seen: Optional[str] = None) -> dict:
    """The person's click. Taking back a rejected post draws its pages first, and so does a dropped one whose
    pages went. ``published`` is said here only of a post the window was used for; else ``sent`` says it."""
    from bot_plugins.publishing import checks
    async with _post_lock(store, note_id):
        note = await _io(store.note, note_id)
        if note["state"] == to:
            return await _io(view, store, note_id)
        # a window that closed meanwhile made it ready again, which changes nothing of the wish
        if seen and note["state"] != seen and (seen, note["state"]) != ("uploading", "ready"):
            raise Refused("state", f"the post is {note['state']}", state=note["state"])
        uploading = note["state"] == "uploading"
        if to == "published" and not uploading and not await _io(window_on, store):
            raise Refused("window_off", "it goes out by hand: say of each text that it is out")
        changes: "dict[str, Any]" = {}
        if to == "ready" and note["state"] in ("rejected", "dropped"):
            missing = await _io(store.page, note_id, 1) is None
            if note["kind"] == "pages" and (note["state"] == "rejected" or missing):
                if not note["cards"]:
                    raise Refused("no_pages", "it has no pages to draw")
                await _redraw(store, note_id, note["cards"])
            # "publish anyway" is the person's word on a rejected post; one they only took back
            # keeps what its last check said
            changes["problems"] = await _io(lambda: (
                checks.problems(store, store.note(note_id), by_person=True) if note["state"] == "rejected"
                else _problems_now(store, store.note(note_id))))
        # the window may close while the person decides
        expect = ("uploading", "ready") if uploading or to == "published" else note["state"]

        def move() -> dict:
            store.update_note(note_id, expect_state=expect, state=to, **changes)
            return view(store, note_id)
        moved = await _io(move)
        if uploading:       # nothing more is filled into a page that is theirs again
            from bot_plugins.publishing import window as window_part
            await window_part.of(store).leave(note_id)
        return moved


async def sent(store: ChannelStore, note_id: str, n: int, url: Optional[str]) -> dict:
    """The person says that text *n* is out (``ChannelStore.sent``)."""
    def keep() -> dict:
        store.sent(note_id, n, url)
        return view(store, note_id)
    async with _post_lock(store, note_id):
        return await _io(keep)


# ── the window, and the folder ───────────────────────────────────────────────

def window_on(store: ChannelStore) -> bool:
    """Whether the person turned the window on for this channel."""
    return "window" in store.channel.ways and store.settings().get("window") is True


def way(store: ChannelStore) -> str:
    """How a post goes out now."""
    return "window" if window_on(store) else store.channel.way


def window_state(store: ChannelStore) -> Optional[dict]:
    """What the window shows; None for a channel without one, or while it is off."""
    if not window_on(store):
        return None
    from bot_plugins.publishing import window as window_part
    return window_part.of(store).state()


async def window(store: ChannelStore, for_: str, note_id: Optional[str] = None) -> dict:
    """Open the window for the creator page (``home``), the numbers (``read``) or an upload; ``front`` brings
    the open one forward. The window's state."""
    if not await _io(window_on, store):
        raise Refused("window_off", "the window is not turned on for this channel")
    from bot_plugins.publishing import window as window_part
    mine = window_part.of(store)
    if for_ == "front":
        await mine.front()
        return await _io(mine.state)
    return await mine.open(for_, note_id)


async def let_go(store: ChannelStore) -> None:
    """The person turned the window off: nothing more is filled into one that is open, which stays theirs."""
    from bot_plugins.publishing import window as window_part
    mine = window_part.of(store)
    state = await _io(mine.state)
    note_id = state["note_id"] if state["open"] and state["for"] == "upload" else None
    if note_id is None:
        return
    async with _post_lock(store, note_id):
        if (await _io(store.note, note_id))["state"] == "uploading":
            await _io(lambda: store.update_note(note_id, expect_state="uploading", state="ready"))
        await mine.leave(note_id)


async def upload(store: ChannelStore, note_id: str) -> dict:
    if not await _io(window_on, store):        # before anything about the post is said or changed
        raise Refused("window_off", "the window is not turned on for this channel")
    async with _post_lock(store, note_id):
        note = await _io(store.note, note_id)
        if note["state"] != "ready":
            raise Refused("uploading" if note["state"] == "uploading" else "state", f"the post is {note['state']}", state=note["state"])
        problems = await _io(_problems_now, store, note)
        if problems != note["problems"]:
            await _io(lambda: store.update_note(note_id, expect_state="ready", problems=problems))
        if problems:
            raise Refused("problems", "the post cannot be uploaded as it is", problems=problems)
        try:
            return await window(store, "upload", note_id)
        except FileNotFoundError:
            raise Refused("files_gone", "the post's pictures or film are not in its folder") from None


def _open_folder(folder: Path) -> None:
    """Show *folder* in the computer's own file window."""
    if sys.platform == "win32":
        os.startfile(folder)  # type: ignore[attr-defined]
        return
    program = "open" if sys.platform == "darwin" else "xdg-open"
    subprocess.Popen([program, str(folder)], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,  # lifetime: the person's own file window, theirs to close
                     stderr=subprocess.DEVNULL, start_new_session=True)


def reveal(store: ChannelStore, note_id: str) -> dict:
    """Open the folder of a post's pictures or film. Blocking."""
    note, home = store.note(note_id), store.note_dir(note_id)
    folder, there = (home, store.film(note_id)) if note["kind"] == "film" else (home / "pages", store.page(note_id, 1))
    if there is None:
        raise Refused("files_gone", "the post has no pictures or film in its folder")
    try:
        _open_folder(folder)
    except OSError as exc:
        raise Refused("cannot_open", f"this computer opened no folder ({type(exc).__name__})") from None
    return view(store, note_id)


# ── numbers and comments ─────────────────────────────────────────────────────

async def _learn(store: ChannelStore, note_ids: "list[str]") -> None:
    """What needs the model, after the numbers are shown; one at a time, so nothing is asked twice."""
    try:
        async with _post_lock(store, "learning"):
            for note_id in note_ids:
                await comment_rules.read_new(store, note_id)
            await _io(_refresh, store)
            for note_id in note_ids:
                await learning.judge(store, note_id)
    except Exception:  # noqa: BLE001: the next read does it
        logger.exception("social: learning from the numbers failed")


def _refresh(store: ChannelStore) -> None:
    """What readers asked, as it is now. No groups of posts are compared: with the few posts of the first
    months a rule finds differences where there are none."""
    learning.refresh(store, compare=False)


async def read_pictures(store: ChannelStore, note_id: str, pictures: "list[bytes]") -> dict:
    """What the pictures say, for the person to confirm; nothing is stored."""
    from bot_plugins.publishing import screenshot
    note = await _io(store.note, note_id)
    if note["state"] != "published":
        raise Refused("state", "the post is not published", state=note["state"])
    if model_gate.blocked():
        raise Refused("model_unreachable", "the model cannot be reached now")
    try:
        got = await screenshot.from_pictures(store.platform, note, pictures)
    except screenshot.NotAPicture as exc:
        raise Invalid("invalid", str(exc), field="pictures") from None
    except Exception as exc:  # noqa: BLE001: whatever the call failed with, the person can type the numbers
        logger.warning("social: pictures could not be read (%s)", type(exc).__name__)
        raise Refused("model_unreachable" if model_gate.blocked() else "not_read", "the pictures could not be read now") from None
    return {**got, "found": {k: _known(k, (got.get("found") or {}).get(k)) for k in METRICS}}


async def add_numbers(store: ChannelStore, note_id: str, numbers: dict, comments: "list[str]", how: str) -> dict:
    """The numbers the person confirmed, with the comments they saw."""
    def keep() -> dict:
        if comments and all(numbers.get(k) is None for k in METRICS):
            if store.note(note_id)["state"] != "published":
                raise Refused("state", "the post is not published")
        else:
            store.add_read(note_id, {**numbers, "how": how})
        store.add_comments(note_id, [{"text": c, "how": how} for c in comments])
        _refresh(store)
        return view(store, note_id)
    out = await _io(keep)
    _spawn(_learn(store, [note_id]))
    return out


def _known(name: str, value: Any) -> Any:
    """A number of a page nobody promised a shape for; what cannot be one is not known."""
    try:
        return number(name, value)
    except Invalid:
        logger.warning("social: a read gave %s as %.60r, which it cannot be", name, value)
        return None


async def on_payloads(store: ChannelStore, payloads: "list[dict]") -> dict:
    """What the platform's page loaded for itself: the numbers and comments of the posts it names.
    ``{"notes": n}``, or ``{"error": "page_changed"}`` when nothing in it was known."""
    from bot_plugins.publishing import read

    def keep() -> "tuple[int, list[str]]":
        if not window_on(store):        # turned off while it was read
            return 0, []
        published = [n for n in store.notes() if n["state"] == "published"]
        found = read.notes_from_payloads(store.platform, payloads)
        wrote = read.comments_from_payloads(store.platform, payloads)
        if not found and not wrote:
            return (-1 if published and not read.lists_nothing(payloads) else 0), []
        touched: "list[str]" = []
        for note_id, got in read.match(published, found) if found else []:
            numbers = {k: _known(k, got.get(k)) for k in METRICS}
            try:
                if got.get("platform_id"):
                    store.update_note(note_id, expect_state="published", platform_id=str(got["platform_id"])[:100])
                if any(v is not None for v in numbers.values()):
                    store.add_read(note_id, {**numbers, "how": "page"})
                    touched.append(note_id)
            except (NotFound, Refused):     # taken back meanwhile; the others go on
                continue
        count = len(touched)
        for note_id, rows in _by_post(store, wrote).items():
            if store.add_comments(note_id, rows) and note_id not in touched:
                touched.append(note_id)
        _refresh(store)
        return count, touched
    count, touched = await _io(keep)
    if count < 0:
        return {"error": "page_changed"}
    if touched:
        _spawn(_learn(store, touched))
    return {"notes": count}


def _by_post(store: ChannelStore, rows: "list[dict]") -> "dict[str, list[dict]]":
    """The comments by the published post they stand under: its platform id, else its title when only one
    post has it."""
    published = [n for n in store.notes() if n["state"] == "published"]
    out: "dict[str, list[dict]]" = {}
    for got in rows:
        key = "platform_id" if got.get("platform_id") else "title"
        under = [n["id"] for n in published if got.get(key) and n[key] == got[key]]
        if len(under) == 1:
            out.setdefault(under[0], []).append({"text": got.get("text"), "at": got.get("at"), "how": "page"})
    return out


# ── comments and findings: the person's word ─────────────────────────────────

def patch_comment(store: ChannelStore, comment_id: str, state: str) -> dict:
    out = store.update_comment(comment_id, state=state)
    _refresh(store)
    return comment_view(out)


def comment_topic(store: ChannelStore, comment_id: str) -> dict:
    topic = topic_rules.from_comment(store, comment_id)
    _refresh(store)
    return topic


#: what the person may make of a finding; what readers asked is never applied, since applied findings
#: reach the brief
_DECIDED = {("suggested", "applied"), ("suggested", "declined"), ("applied", "withdrawn"), ("withdrawn", "applied"),
            ("declined", "applied")}


def patch_finding(store: ChannelStore, finding_id: str, state: str) -> dict:
    def decide(rows: "list[dict]") -> dict:
        found = next((r for r in rows if r["id"] == finding_id), None)
        if found is None:
            raise NotFound("not_found", "no such finding")
        if found["state"] != state:
            if (found["state"], state) not in _DECIDED or (found["about"] == "asked" and state == "applied"):
                raise Refused("state", f"a finding that is {found['state']} cannot become {state}")
            found.update(state=state, decided_at=now().isoformat())
        return dict(found)
    return store.change("findings", decide)
