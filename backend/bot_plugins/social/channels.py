"""The channels the Social Bot writes for, each a handbook in ``handbooks/<channel>/``
(docs/design/2026-12-31-social-bot.md, "A channel is a handbook"), read once.

``handbook.json`` says what code needs: names, forms (``kinds``), ways out, limits and rules, each with
its source and the day it was checked. ``guide.md`` and ``templates.md`` are for the sessions that
write (``handbook``). A new channel is a folder; only a new form or way out is code. What is code and
not text: a Chrome window (``publishing.platforms.PLATFORMS``), how a platform counts (``length``),
and every address that is opened (``address``, the one place, which a walk's server replaces).

**Limits.** These names mean something to code: ``title_min/max``, ``body_min/max``, ``tags_min/max``
and ``page_max``; with ``stops`` false one is advice and stops nothing. Any other name is for the
writer, the page and the checks of a form (``text_max``: one text of a thread).

**Templates.** Each is a second-level heading of ``templates.md`` that begins with its id:
``## failure-first: What went wrong``, or with the id in backticks.

Public: ``Channel``, ``CHANNELS``, ``KINDS``, ``WAYS``, ``COUNTS``, ``HandbookError``, ``get``,
``read``, ``handbook``, ``length``, ``address``, ``status_id``, ``status_url``, ``web_address``.
"""
from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import dataclass, field, replace
from datetime import date
from pathlib import Path
from types import MappingProxyType
from typing import Any, Mapping, Optional, Union
from urllib.parse import quote, urlsplit

from bot_plugins.publishing.platforms import PLATFORMS, Platform
from bot_plugins.publishing.store import METRICS
from utils.backend_bin import bundled_path

KINDS = ("pages", "posts", "film")
WAYS = ("window", "intent", "by_hand")
COUNTS = ("each", "x")
LINKS = ("none", "own")
HANDBOOKS = bundled_path("bot_plugins", "social", "handbooks")

#: words that stand where a channel's id does, in a folder's name or in a route
_TAKEN = frozenset({"shared", "setup", "settings", "topics", "make", "move"})
_ID = re.compile(r"[a-z][a-z0-9-]{0,39}")
#: a limit code knows by name, with what it is when a handbook has none or only advises
_BOUNDS = {"title_min": 0, "title_max": 200, "body_min": 0, "body_max": 10_000, "tags_min": 0, "tags_max": 30,
           "page_max": 40}


class HandbookError(ValueError):
    """A handbook lacks something, or says what nobody has built."""


@dataclass(frozen=True)
class Channel:
    id: str
    #: what it is called, by language
    names: Mapping[str, str]
    #: the forms of a post here, of ``KINDS``
    kinds: "tuple[str, ...]"
    #: the ways out, of ``WAYS``, and the one that is used unless the person turned the window on
    ways: "tuple[str, ...]"
    way: str
    #: what is written here unless the person says another one
    language: str
    limits: Mapping[str, Mapping[str, Any]]
    #: how it counts characters, of ``COUNTS``
    count: str
    #: which links may stand in a post: ``none``, or the person's ``own``
    links: str
    ai_label: Mapping[str, Any]
    red_lines: "tuple[Mapping[str, Any], ...]"
    #: the numbers it gives, of ``publishing.store.METRICS``
    numbers: "tuple[str, ...]"
    #: the oldest day something of its handbook was checked
    checked: str
    #: what the drawing, the checks and the window ask
    platform: Platform
    #: the pages the person's own browser opens: ``publish`` and ``home``
    opens: Mapping[str, str] = field(default_factory=dict)


# ── reading a handbook ───────────────────────────────────────────────────────

def _said(doc: Any, key: str, kind: type, where: str = "") -> Any:
    value = doc.get(key) if isinstance(doc, dict) else None
    if not isinstance(value, kind) or (kind is not bool and not value):
        raise HandbookError(f"{where}{key} is missing or no {kind.__name__}")
    return value


def _both(value: Any, where: str) -> dict:
    """A text in English and in Chinese."""
    if not (isinstance(value, dict) and all(isinstance(value.get(k), str) and value[k].strip() for k in ("en", "zh"))):
        raise HandbookError(f"{where} is said in English and in Chinese")
    return value


def web_address(value: Any, where: str) -> str:
    """*value* when it is an https address, else ``HandbookError``."""
    try:
        good = isinstance(value, str) and re.fullmatch(r"https://[!-~]+", value) and urlsplit(value).hostname
    except ValueError:
        good = False
    if not good:
        raise HandbookError(f"{where} is no https address")
    return value


def _checked(rule: Any, where: str) -> str:
    """The day a rule was checked; it names its source."""
    web_address(rule.get("source") if isinstance(rule, dict) else None, f"{where}.source")
    try:
        return date.fromisoformat(rule["checked"]).isoformat()
    except (KeyError, TypeError, ValueError):
        raise HandbookError(f"{where}.checked is no day") from None


def _some(doc: dict, key: str, known: "tuple[str, ...]") -> "tuple[str, ...]":
    values = _said(doc, key, list)
    if not all(v in known for v in values) or len(set(values)) != len(values):
        raise HandbookError(f"{key} are of {', '.join(known)}, each once")
    return tuple(values)


def _platform(cid: str, doc: dict, ai_label: dict) -> Platform:
    """The declaration of publishing/platforms.py, its limits as the handbook says them."""
    declared, bounds = PLATFORMS.get(cid), {}
    for name, free in _BOUNDS.items():
        limit = doc["limits"].get(name)
        if limit is None:
            bounds[name] = getattr(declared, name, free)
        else:
            if type(limit["value"]) is not int or limit["value"] < 0:
                raise HandbookError(f"limits.{name}.value is no whole number")
            bounds[name] = limit["value"] if limit["stops"] else free
    if declared is not None:
        return replace(declared, names=doc["names"], **bounds)
    return Platform(id=cid, names=doc["names"], **bounds, page_px=(1080, 1440), profile="", hosts=(),
                    publish_url=doc["publish_url"], data_url="", home_url=doc["home_url"],
                    ai_label=ai_label["say"]["en"], driver="")


def _channel(folder: Path) -> Channel:
    cid = folder.name
    if not _ID.fullmatch(cid) or cid in _TAKEN:
        raise HandbookError("the folder's name is no id of a channel")
    doc = json.loads((folder / "handbook.json").read_text(encoding="utf-8"))
    names = _both(_said(doc, "names", dict), "names")
    kinds, ways = _some(doc, "kinds", KINDS), _some(doc, "ways", WAYS)
    if cid in PLATFORMS and "window" not in ways:       # a window is declared in code, whatever the text says
        ways = (*ways, "window")
    by_itself = tuple(w for w in ways if w != "window")
    if not by_itself or "window" in ways and cid not in PLATFORMS:
        raise HandbookError("ways: one without a window, and a window only where publishing/platforms.py has one")
    days = []
    for name, limit in _said(doc, "limits", dict).items():
        if not isinstance(limit, dict) or limit.get("value") is None or not isinstance(limit.get("stops"), bool):
            raise HandbookError(f"limits.{name} has a value, and whether it stops a post")
        days.append(_checked(limit, f"limits.{name}"))
    ai_label = _said(doc, "ai_label", dict)
    _said(ai_label, "must", bool, "ai_label.")
    _both(ai_label.get("say"), "ai_label.say")
    days.append(_checked(ai_label, "ai_label"))
    red_lines = _said(doc, "red_lines", list)
    for i, line in enumerate(red_lines):
        _both(line.get("text") if isinstance(line, dict) else None, f"red_lines[{i}].text")
        days.append(_checked(line, f"red_lines[{i}]"))
    if doc.get("count") not in COUNTS or doc.get("links") not in LINKS:
        raise HandbookError(f"count is one of {', '.join(COUNTS)}, links one of {', '.join(LINKS)}")
    for key in ("publish_url", "home_url"):
        web_address(doc.get(key), key)
    return Channel(
        id=cid, names=names, kinds=kinds, ways=ways, way=by_itself[0], language=_said(doc, "language", str),
        limits=doc["limits"], count=doc["count"], links=doc["links"], ai_label=ai_label, red_lines=tuple(red_lines),
        numbers=_some(doc, "numbers", METRICS), checked=min(days), platform=_platform(cid, doc, ai_label),
        opens={"publish": doc["publish_url"], "home": doc["home_url"]})


def read(folder: Path) -> Channel:
    """The channel of one handbook. Raises ``HandbookError``, which names what is wrong."""
    try:
        return _channel(folder)
    except (OSError, ValueError) as exc:
        raise HandbookError(f"the handbook of {folder.name}: {exc}") from None


CHANNELS: Mapping[str, Channel] = MappingProxyType({
    folder.name: read(folder) for folder in (sorted(HANDBOOKS.iterdir()) if HANDBOOKS.is_dir() else ())
    if (folder / "handbook.json").is_file()})


def get(channel_id: str) -> Channel:
    """The channel of this id; KeyError for any other."""
    return CHANNELS[channel_id]


def _of(channel: Union[Channel, str]) -> Channel:
    return channel if isinstance(channel, Channel) else get(channel)


_TEMPLATE = re.compile(r"^##[ \t]+(?:[^`\n]*`([a-z0-9][a-z0-9-]*)`|([a-z0-9][a-z0-9-]*)(?=[ \t]*(?:$|[:：·—–(（|]|- )))", re.M)


def handbook(channel_id: str) -> dict:
    """What the sessions that write for it read: ``{"guide", "templates", "template_ids"}``."""
    folder = HANDBOOKS / get(channel_id).id
    guide, templates = ((folder / name).read_text(encoding="utf-8") for name in ("guide.md", "templates.md"))
    return {"guide": guide, "templates": templates,
            "template_ids": list(dict.fromkeys(a or b for a, b in _TEMPLATE.findall(templates)))}


# ── counting ─────────────────────────────────────────────────────────────────

_LINK_LENGTH = 23
_BARE = "com|cn|org|net|io|dev|ai|app|co|me|ly|cc|gg|tv|to|xyz|top|info|edu|gov|link|site|page"
_LINK = re.compile(rf"https?://[!-~]*[a-z0-9/=&#_-]|(?<![a-z0-9@._-])(?:[a-z0-9-]{{1,63}}\.){{1,4}}(?:{_BARE})(?![a-z0-9_-])"
                   r"(?:/(?:[!-~]*[a-z0-9/=&#_-])?)?", re.I)
_PICTURE = "[\u00a9\u00ae](?=\ufe0f)|[\u203c\u2049\u2122\u2139\u2194-\u21aa\u231a-\u23ff\u24c2\u25aa-\u27bf" \
           "\u2934\u2935\u2b05-\u2b55\u3030\u303d\u3297\u3299]|[\U0001f000-\U0001faff]"
_PAINTED = f"(?:{_PICTURE})(?:\ufe0f|[\U0001f3fb-\U0001f3ff])?[\U000e0020-\U000e007f]*"
#: one emoji, of however many code points: a flag, a key, or pictures joined into one
_EMOJI = re.compile(f"[\U0001f1e6-\U0001f1ff]{{2}}|[0-9#*]\ufe0f?\u20e3|{_PAINTED}(?:\u200d{_PAINTED})*")


def _light(char: str) -> bool:
    """A character X counts as one: Latin, Greek, Cyrillic, Arabic and the like, and their punctuation."""
    n = ord(char)
    return n <= 4351 or 8192 <= n <= 8205 or 8208 <= n <= 8223 or 8242 <= n <= 8247


def length(channel: Union[Channel, str], text: str) -> int:
    """How long *text* is, as the platform counts it. X: a link 23, an emoji 2, a character of a wide
    script 2, any other 1 (its own published weights)."""
    if _of(channel).count != "x":
        return len(text)
    rest, links = _LINK.subn("", unicodedata.normalize("NFC", text))
    rest, emoji = _EMOJI.subn("", rest)
    return links * _LINK_LENGTH + 2 * emoji + sum(1 if _light(c) else 2 for c in rest)


# ── addresses ────────────────────────────────────────────────────────────────

_INTENT = "https://x.com/intent/tweet"
_STATUS = re.compile(r"https?://(?:www\.|mobile\.)?(?:x|twitter)\.com/(?:i/web|i|([A-Za-z0-9_]{1,15}))/status/(\d{1,20})"
                     r"(?:/[!-~]*)?(?:[?#][!-~]*)?", re.I)


def _status(url: Any) -> "Optional[re.Match]":
    return _STATUS.fullmatch(url.strip()) if isinstance(url, str) else None


def status_id(url: Any) -> Optional[str]:
    """The digits of a link to a post on X, None for any other link."""
    found = _status(url)
    return found[2] if found else None


def status_url(url: Any) -> Optional[str]:
    """That link without what was added to it on the way."""
    found = _status(url)
    return found and f"https://x.com/{found[1] or 'i'}/status/{found[2]}"


def address(channel: Union[Channel, str], what: str, *, text: str = "", reply_to: Optional[str] = None) -> str:
    """An address the person's browser opens: the page they publish on (``publish``), their own page
    (``home``), or X's post window with *text* in it (``intent``), answering the post *reply_to* (its
    link or its digits)."""
    ch = _of(channel)
    if what in ("publish", "home"):
        return ch.opens.get(what) or getattr(ch.platform, f"{what}_url")
    if what != "intent" or "intent" not in ch.ways:
        raise ValueError(f"{ch.id} has no address {what!r}")
    out = f"{_INTENT}?text={quote(text, safe='')}"
    if reply_to is not None:
        post = reply_to if re.fullmatch(r"[0-9]{1,20}", str(reply_to)) else status_id(reply_to)
        if post is None:
            raise ValueError("not the link of a post on X")
        out += f"&in_reply_to={post}"
    return out
