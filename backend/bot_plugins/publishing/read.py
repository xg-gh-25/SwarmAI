"""Numbers and comments out of what a platform's data page loaded.

The page's answers have no published shape, so none is relied on: a note is any object in a
list that has a title and at least two known count fields, at whatever depth, and the counts may
lie in an object inside it. ``_FIELDS`` is the one table of names; case and underscores do not
matter (``coverClickRate`` is ``cover_click_rate``). A number that is not there is None, never 0.
Nothing found means the page is not known (``page_changed`` for the caller).

Everything here was written by strangers or by the platform: it is compared, counted and stored
as text, never followed.

Public: ``NUMBERS``, ``notes_from_payloads``, ``comments_from_payloads``,
``only_known``, ``lists_nothing``, ``match``, ``number``, ``rate``, ``day_of``.
"""
from __future__ import annotations

import math
import re
import unicodedata
from collections import Counter
from datetime import datetime, timedelta, timezone
from typing import Any, Iterator, Optional

COUNTS = ("shown", "views", "likes", "collects", "comments", "shares", "follows")
#: what a read holds: the counts, and the cover's click rate as a share of 1 (0.11 is 11%)
NUMBERS = ("shown", "cover_rate", *COUNTS[1:])

_FIELDS: dict[str, tuple[str, ...]] = {
    "title": ("title", "display_title", "note_title"),
    "platform_id": ("note_id",),
    "bare_id": ("id",),                     # whose it is depends on where it stands: _id_of
    "published_at": ("post_time", "publish_time", "published_at", "create_time", "time"),
    "shown": ("imp_count", "impression_count", "exposure_count", "show_count"),
    "cover_rate": ("cover_click_rate", "click_rate", "ctr"),
    "views": ("read_count", "view_count", "views", "read_num", "view_num"),
    "likes": ("like_count", "liked_count", "likes", "like_num"),
    "collects": ("fav_count", "collect_count", "collected_count", "favorite_count", "collects", "fav_num"),
    "comments": ("comment_count", "comments_count", "comments", "comment_num"),
    "shares": ("share_count", "shared_count", "shares", "share_num"),
    "follows": ("increase_fans_count", "new_fans_count", "rise_fans_count", "follow_count"),
    "comment_text": ("content", "comment_content", "text"),
    "comment_note": ("note_id",),
    "comment_note_title": ("note_title",),
}
_NONE_YET = {"note_infos": []}
_NOTE_OF_COMMENT = ("note", "note_info", "target_note")     # an object that names the note itself
_ZONE = timezone(timedelta(hours=8))    # a time without an offset is the platform's own

#: a key that is a name, not a value used as one (an id, a number, an address)
_FIELD_NAME = re.compile(r"[A-Za-z_]{1,40}")

MAX_DEPTH = 12
MAX_COMMENTS = 500
MAX_TEXT = 2000

_UNITS = {"": 1, "k": 1e3, "千": 1e3, "w": 1e4, "万": 1e4, "萬": 1e4, "m": 1e6, "亿": 1e8, "億": 1e8}
_NUMBER = re.compile(r"(\d{1,3}(?:[, ]\d{3})+|\d+)(\.\d+)?\s*([kw千万萬m亿億]?)\s*\+?")
_DATE = re.compile(r"(\d{4})[-/.年](\d{1,2})[-/.月](\d{1,2})日?(?:[ T]+(\d{1,2}):(\d{2})(?::(\d{2}))?)?")


# ── values ─────────────────────────────────────────────────────────────────

def _plain(text: str) -> str:
    return unicodedata.normalize("NFKC", text).strip()


def _value(raw: Any) -> Optional[float]:
    """A number as the platform writes one: ``12``, ``"1,234"``, ``"1.2万"``, ``"999+"``."""
    if isinstance(raw, str):
        hit = _NUMBER.fullmatch(_plain(raw).lower())
        if hit is None:
            return None
        whole, part, unit = hit.groups()
        raw = float(re.sub(r"[, ]", "", whole) + (part or "")) * _UNITS[unit]
    if isinstance(raw, bool) or not isinstance(raw, (int, float)):
        return None
    return float(raw) if 0 <= raw < 1e13 else None      # NaN and infinity fail both


def number(raw: Any) -> Optional[int]:
    value = _value(raw)
    return None if value is None else round(value)


def rate(raw: Any, percent: bool = True) -> Optional[float]:
    """A share of 1 from ``"12.3%"``, or from a bare number, which is percent when *percent*."""
    marked = isinstance(raw, str) and _plain(raw).endswith("%")
    value = _value(_plain(raw)[:-1] if marked else raw)
    if value is None:
        return None
    share = value / 100 if marked or percent else value
    return round(share, 6) if share <= 1 else None


def _moment(raw: Any) -> Optional[datetime]:
    """A time as seconds, milliseconds or text; None for anything else."""
    text = _plain(raw) if isinstance(raw, str) else raw
    try:
        if isinstance(text, str) and not text.isdigit():
            try:
                at = datetime.fromisoformat(text)
            except ValueError:
                hit = _DATE.search(text)
                if hit is None:
                    return None
                at = datetime(*(int(part or 0) for part in hit.groups()))
            return at if at.tzinfo else at.replace(tzinfo=_ZONE)
        if isinstance(text, bool) or not isinstance(text, (str, int, float)):
            return None
        seconds = float(text)
        if seconds > 1e11:
            seconds /= 1000
        return datetime.fromtimestamp(seconds, _ZONE) if 1e9 <= seconds < 1e10 else None
    except (ValueError, OverflowError, OSError):
        return None


def day_of(published_at: Any, now: Optional[datetime] = None) -> Optional[int]:
    """Whole days since publishing, the first is 1; None when the time is not known."""
    at = _moment(published_at)
    if at is None:
        return None
    return max(0, math.floor(((now or datetime.now(timezone.utc)) - at) / timedelta(days=1))) + 1


# ── finding objects ────────────────────────────────────────────────────────

def _name(key: Any) -> str:
    return str(key).replace("_", "").lower()


def _flat(item: dict, depth: int = 3) -> dict[str, Any]:
    """*item*'s fields and those of the objects inside it; the outer one wins."""
    out: dict[str, Any] = {}
    level = [item]
    for _ in range(depth):
        for one in level:
            for key, value in one.items():
                if not isinstance(value, dict):
                    out.setdefault(_name(key), value)
        level = [value for one in level for value in one.values() if isinstance(value, dict)]
    return out


def _get(flat: dict[str, Any], field: str) -> Any:
    for name in _FIELDS[field]:
        value = flat.get(_name(name))
        if value not in (None, ""):
            return value
    return None


def _text(flat: dict[str, Any], field: str) -> Optional[str]:
    value = _get(flat, field)
    if isinstance(value, bool) or not isinstance(value, (str, int)):
        return None
    return str(value).strip() or None


def _lists(value: Any, path: tuple = (), above: tuple = ()) -> Iterator[tuple[list[dict], tuple, tuple]]:
    """Every list of objects in *value*, with the keys to it and the objects around it."""
    if len(path) > MAX_DEPTH:
        return
    if isinstance(value, dict):
        for key, inner in value.items():
            yield from _lists(inner, (*path, str(key)), (value, *above))
    elif isinstance(value, list):
        items = [one for one in value if isinstance(one, dict)]
        if items:
            yield items, path, above
        for one in value:
            yield from _lists(one, (*path, ""), above)


def _bodies(payloads: list[dict]) -> Iterator[tuple[str, Any]]:
    for one in payloads:
        if isinstance(one, dict):
            yield str(one.get("url") or ""), one.get("body")


# ── notes ──────────────────────────────────────────────────────────────────

def _id_of(item: dict, flat: dict[str, Any]) -> Optional[str]:
    """The note's id: named as one at any depth, else the bare ``id`` beside the title, else the
    row's own. One further inside is somebody else's, the author's as a rule."""
    named = _text(flat, "platform_id")
    level = [item]
    while level and named is None:
        for one in level:
            if _get(_flat(one, 1), "title"):
                named = _text(_flat(one, 1), "bare_id")
                level = []
                break
        level = [value for one in level for value in one.values() if isinstance(value, dict)]
    return named or _text(_flat(item, 1), "bare_id")


def _is_note(flat: dict[str, Any]) -> bool:
    known = sum(any(_name(name) in flat for name in _FIELDS[count]) for count in COUNTS)
    return known >= 2 and isinstance(_get(flat, "title"), str) and _text(flat, "title") is not None


def notes_from_payloads(platform: Any, payloads: list[dict]) -> list[dict]:
    """``[{title, published_at, platform_id, shown, cover_rate, views, …}]``, each note once."""
    found: dict[tuple, dict] = {}
    for _url, body in _bodies(payloads):
        for items, _path, _above in _lists(body):
            rows = [{**flat, "id": _id_of(item, flat)} for item in items if _is_note(flat := _flat(item))]
            # a bare rate is a share or a percentage: one above 1 in the list says which
            percent = any((_value(_get(row, "cover_rate")) or 0) > 1 for row in rows)
            nth: Counter = Counter()        # two rows of one list are two notes, also without an id
            for row in rows:
                at = _moment(_get(row, "published_at"))
                note = {"title": _text(row, "title"), "platform_id": row["id"],
                        "published_at": at.isoformat() if at else None,
                        "cover_rate": rate(_get(row, "cover_rate"), percent),
                        **{count: number(_get(row, count)) for count in COUNTS}}
                key = _key(note)
                nth[key] += 0 if note["platform_id"] else 1
                _merge(found.setdefault((*key, nth[key]), note), note)
    return list(found.values())


def lists_nothing(payloads: list[dict]) -> bool:
    """The page's own list of notes is there and empty: a first post it does not list yet."""
    return any(one.get("body") == _NONE_YET for one in payloads)


def only_known(platform: Any, payload: dict) -> dict:
    """What may be kept of one answer: its address, the names of its ``fields``, and as ``body``
    the notes and comments found in it, written new from what was read. Nothing else is taken
    over: the page also loads what is about the account and the readers themselves (a phone
    number, a real name, who wrote a comment), which nothing here needs and nothing may keep."""
    url, body = payload.get("url"), payload.get("body")
    names, level = set(), [body]
    for _ in range(MAX_DEPTH):
        names.update(key for one in level if isinstance(one, dict) for key in one if _FIELD_NAME.fullmatch(str(key)))
        level = [v for one in level if isinstance(one, (dict, list))
                 for v in (one.values() if isinstance(one, dict) else one)]
    out = {"url": url, "fields": sorted(names)[:200]}
    notes = [{_FIELDS[field][0]: value for field, value in one.items()} for one in notes_from_payloads(platform, [payload])]
    said = [{"note_id": one["platform_id"], "note_title": one["title"], "content": one["text"], "time": one["at"]}
            for one in comments_from_payloads(platform, [payload])]
    if notes or said:
        return {**out, "body": {"note_infos": notes, "comments": said}}
    empty = any(isinstance(v, dict) and v.get("note_infos") == [] for v in (body, *(body.values() if isinstance(body, dict) else ())))
    return {**out, "body": _NONE_YET} if empty else out


def _key(note: dict) -> tuple:
    if note["platform_id"]:
        return (note["platform_id"],)
    return note["title"], (note["published_at"] or "")[:10]


def _merge(into: dict, more: dict) -> None:
    """The same note from another answer: what was missing, and of two counts the newer."""
    for field, value in more.items():
        if value is not None and (into[field] is None or field in COUNTS and value > into[field]):
            into[field] = value


def match(notes: list[dict], found: list[dict], now: Optional[datetime] = None) -> list[tuple[str, dict]]:
    """Which published note each found one is: by the platform's id once it is known, else by
    title and day. Of two notes with one title the nearest in time; without a time neither.
    Each found note comes back with its ``day``."""
    pairs = []
    mine = [n for n in notes if n.get("state") == "published"]
    titles = [_title(n["title"]) for n in mine]
    others = [_title(one["title"]) for one in found]
    for i, note in enumerate(mine):
        for j, one in enumerate(found):
            if note.get("platform_id") and one["platform_id"]:
                if note["platform_id"] == one["platform_id"]:
                    pairs.append((timedelta(-1), i, j))
                continue
            if titles[i] != others[j]:
                continue
            a, b = _moment(note.get("published_at")), _moment(one["published_at"])
            if a and b:
                if abs(a - b) < timedelta(days=1):
                    pairs.append((abs(a - b), i, j))
            elif titles.count(titles[i]) == 1 and others.count(others[j]) == 1:
                pairs.append((timedelta(days=1), i, j))
    out, taken_i, taken_j = [], set(), set()
    for _apart, i, j in sorted(pairs):
        if i not in taken_i and j not in taken_j:
            taken_i.add(i)
            taken_j.add(j)
            day = day_of(found[j]["published_at"] or mine[i].get("published_at"), now)
            out.append((mine[i]["id"], {**found[j], "day": day}))
    return out


def _title(text: Any) -> str:
    return "".join(_plain(str(text or "")).split()).casefold()


# ── comments ───────────────────────────────────────────────────────────────

def _note_of(item: dict) -> dict[str, Optional[str]]:
    """The note an object names: ``platform_id`` and ``title``, either may be None."""
    own = {_name(key): value for key, value in item.items() if not isinstance(value, dict)}
    out = {"platform_id": _text(own, "comment_note"), "title": _text(own, "comment_note_title")}
    for key, value in item.items():
        if isinstance(value, dict) and _name(key) in map(_name, _NOTE_OF_COMMENT):
            inner = _flat(value, 1)
            out = {"platform_id": out["platform_id"] or _id_of(value, inner),
                   "title": out["title"] or _text(inner, "title")}
    return out


def comments_from_payloads(platform: Any, payloads: list[dict]) -> list[dict]:
    """``[{platform_id, title, text, at}]`` of lists that are called comments and say which note
    they belong to (either may be None, not both); [] when there are none."""
    out: dict[tuple, dict] = {}
    for url, body in _bodies(payloads):
        for items, path, above in _lists(body):
            if "comment" not in f"{url} {' '.join(path)}".lower():
                continue
            for item in items:
                flat = _flat(item)
                text = _get(flat, "comment_text")
                note = next((ref for ref in map(_note_of, (item, *above)) if any(ref.values())), None)
                if note is None or not isinstance(text, str) or not text.strip():
                    continue
                at = _moment(_get(flat, "published_at"))
                key = (note["platform_id"] or note["title"], text)
                out.setdefault(key, {**note, "text": text.strip()[:MAX_TEXT],
                                     "at": at.isoformat() if at else None})
                if len(out) >= MAX_COMMENTS:
                    return list(out.values())
    return list(out.values())
