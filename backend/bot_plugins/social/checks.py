"""What stops a note: code only, no model. Run after the review and after each edit.

``problems`` returns codes with their params (``bot_plugins/social/codes.py``); the page writes the
sentences. A person's own edit is held to the platform's limits and the banned words only: the
text is theirs. Everything else is held to all of it, first of all to its sources: every number
of two digits or more must stand in one of them. A film with no sources was finished elsewhere,
so there is nothing to hold its numbers against; one from before there were blocks is held to its documents.

A note (docs/design/2026-12-31-social-bot.md) says which blocks of its topic it
was written from. Those are its only sources, by the text kept with the note, and one of them has
to be the person's own. ``posts``, the texts of a note of that kind, are counted the way their
channel counts (``store.length``) against its ``text_max``; its ``title`` is only a name in lists.

It reads files: call it on a worker thread.

Public: ``problems``, ``unsourced``, ``taken_by``, ``invites``.
"""
from __future__ import annotations

import re
import unicodedata
from typing import Any, Iterable, Optional

from bot_plugins.social import cards, sources
from bot_plugins.social.topics import claim_key

# A run of letters is only tried from its start and is bounded: a long text must not take long.
_ENDINGS = "com|cn|org|net|io|dev|ai|app|co|me|ly|cc|gg|tv|to|xyz|top|info|edu|gov|link|site|page"
_LINK = re.compile(r"https?://|www\.|(?<![a-z0-9.-])(?!asp\.net)(?:[a-z0-9-]{1,63}\.){1,4}"
                   rf"(?:(?:com|cn|org)(?![a-z0-9])|(?:{_ENDINGS})/[a-z0-9?])", re.I)
#: an address, a phone number, or a messenger with a number or an account that can be no word (a
#: digit or an underscore in it). Words that invite a reader to write, and accounts that read like
#: words, are the reviewer's to find: in code they would refuse ordinary sentences.
_CONTACT = re.compile(r"(?<![a-z0-9._+-])[a-z0-9._+-]{1,64}@[a-z0-9-]{1,63}\.[a-z]{2,}"
                      r"|(?<!\d)1[3-9]\d[ -]?\d{4}[ -]?\d{4}(?!\d)|\+\d{1,3}[ -]?\d{8,}"
                      r"|(?:(?:微信|weixin|wechat|(?<![a-z])vx|v信|qq|telegram|whatsapp)(?:号|群|\s?id)?\s?:|(?:微信|qq)[号群])"
                      r"\s?(?=[a-z]{0,40}[\d_])[a-z0-9_]{6,40}(?![a-z0-9_-])", re.I)
#: what a point for a reply may not have beside those: a messenger and a word in Latin letters right
#: after it, whatever it reads like, a name after an at sign, seven digits in a row that are no date
_ACCOUNT = re.compile(r"(?:微信|薇信|威信|[加+]薇|v信|(?<![a-z])(?:weixin|wechat|wx|vx|qq|telegram|whatsapp))"
                      r"[^a-z0-9。！？!?\n]{0,6}[a-z0-9][a-z0-9_-]{4,}"
                      r"|(?<![a-z0-9])@[a-z0-9_]{3,}|(?:\d[ -]?){7,}", re.I)
POSTS_MAX = 6
_PAUSE = re.compile("([\uff0c\uff01\uff1f\uff1a\uff1b\uff08\uff09\u3002])")        # the full-width ， ！ ？ ： ； （ ） 。
_YEARS = re.compile(r"(?<!\d)(?:19|20)\d\d ?- ?(?:(?:19|20)\d\d|\d\d?(?:-\d\d?)?)(?!\d)")
_NUMBER = re.compile(r"\d[\d.,]*\d")
_GROUPED = re.compile(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?")
_DATE = re.compile(r"(?:19|20)\d\d\.\d{1,2}(?:\.\d{1,2})?")


def invites(text: str) -> bool:
    """A link, contact details or a messenger's account: a point made from a stranger's comment
    is not offered with one, since the comment could have asked for it. Stricter than ``_CONTACT``
    is with a post: a point too many left out costs the person little."""
    shown = _shown(text)
    return bool(_LINK.search(shown) or _CONTACT.search(shown) or _ACCOUNT.search(_YEARS.sub(" ", shown)))


def _shown(text: str) -> str:
    """*text* as a reader sees it, one form for one character."""
    return unicodedata.normalize("NFKC", re.sub("[\u200d\ufe00-\ufe0f]", "", cards.plain(text)))


def _numbers(text: str) -> "list[str]":
    """The numbers of two digits or more. ``12,300`` is one number and never vouches for its
    parts; other commas, and a Chinese one always, stand between numbers."""
    found = _NUMBER.findall(_shown(text.replace("\uff0c", " ")))
    split = [part for n in found for part in ([n.replace(",", "")] if _GROUPED.fullmatch(n) else n.split(","))]
    return [n for n in dict.fromkeys(split) if len(n) > 1]


def _date_parts(number: str) -> "list[str]":
    """The numbers of a date written with points, which a source may write another way."""
    return [p for p in number.split(".") if len(p) > 1] if _DATE.fullmatch(number) else []


def unsourced(text: str, sources_said: "Iterable[str]") -> "list[str]":
    """The numbers of two digits or more in *text* that stand in none of the texts *sources_said*."""
    known = {form for said in sources_said for number in _numbers(said) for form in (number, *_date_parts(number))}
    return [number for number in _numbers(text)
            if number not in known and not ((parts := _date_parts(number)) and known.issuperset(parts))]


def _without_own(text: str, links: "list[str]") -> str:
    """*text* as a reader sees it, without the addresses *links*, each only where it stands whole."""
    if not links:
        return _shown(text)
    text = _shown(_PAUSE.sub(r"\1 ", text))        # a Chinese comma ends an address; what it is shown as may not
    for link in sorted(filter(None, (_shown(x).strip().rstrip("/") for x in links)), key=len, reverse=True):
        text = re.sub(rf"(?<![a-z0-9._~%/@-]){re.escape(link)}/?(?![!-~]*[a-z0-9/])", " ", text, flags=re.I)
    return text


def _lines_joined(card: dict) -> str:
    """The texts of *card* that are broken over lines, as they read across the break."""
    broken = [card["lines"]] if isinstance(card.get("lines"), list) else []
    broken += [t.split("\n") for t in cards.texts(card) if "\n" in t]
    return "\n".join(sep.join(map(str, parts)) for parts in broken for sep in ("", " "))


def taken_by(note: dict, notes: "Iterable[dict]", topics: "Iterable[dict]") -> Optional[dict]:
    """The other note that already made this one's claim. A note of the same topic that was
    rejected or put away does not count: this is that topic written again."""
    claim_of = {t["id"]: t["claim"] for t in topics}

    def said(n: dict) -> "set[str]":
        return {claim_key(n["title"]), claim_key(claim_of.get(n["topic_id"]))} - {""}

    for other in notes:
        if other["id"] == note.get("id"):
            continue
        again = note["topic_id"] is not None and other["topic_id"] == note["topic_id"]
        if again and other["state"] in ("rejected", "dropped"):
            continue
        if again or said(note) & said(other):
            return other
    return None


def _posts(store: Any, posts: "list[str]", add: Any) -> None:
    """The limits of the texts of a note of the kind ``posts``."""
    if not 1 <= len(posts) <= POSTS_MAX:
        add("posts_count", n=len(posts), max=POSTS_MAX)
    limit = store.channel.limits["text_max"]
    for n, text in enumerate(posts, 1):
        length = store.length(text)
        if not text.strip() or (length > limit["value"] and limit["stops"]):
            add("post_length", post=n, n=length, max=limit["value"])


def problems(store: Any, note: dict, *, by_person: bool) -> "list[dict]":
    """What stops *note*: ``[{"code", "params"}]``, empty when nothing does."""
    found: "list[dict]" = []

    def add(code: str, **params: Any) -> None:
        found.append({"code": code, "params": params})

    limits, pages, posts = store.platform, note["cards"] or [], note.get("posts") or []
    of_posts, blocks = note["kind"] == "posts", note.get("blocks") or []
    from_core = bool(blocks) or note.get("core_version") is not None
    if of_posts:
        _posts(store, posts, add)
        texts = [({"where": "post", "post": n}, text) for n, text in enumerate(posts, 1)]
    else:
        for part in ("title", "body"):
            lowest, most, n = getattr(limits, f"{part}_min"), getattr(limits, f"{part}_max"), len(note[part])
            if not lowest <= n <= most:
                add(f"{part}_length", n=n, min=lowest, max=most)
        if len(note["tags"]) > limits.tags_max:
            add("tags_count", n=len(note["tags"]), max=limits.tags_max)
        if note["kind"] == "pages" and not pages:
            add("no_pages")
        if len(pages) > limits.page_max:
            add("too_many_pages", n=len(pages), max=limits.page_max)
        for n, card in enumerate(pages, 1):
            try:
                cards.clean(card, n)
            except cards.CardProblem as exc:
                add(exc.code, **exc.params)
        texts = [({"where": "title"}, note["title"]), ({"where": "body"}, note["body"]),
                 ({"where": "tags"}, "\n".join(note["tags"])),
                 *(({"where": "card", "card": n}, "\n".join((*cards.texts(c), _lines_joined(c)))) for n, c in enumerate(pages, 1))]
    settings = store.settings()
    for word in settings["banned"]:
        wanted = _shown(word).casefold().strip()
        for where, text in texts if wanted else ():
            if wanted in _shown(text).casefold():
                add("banned", word=word, **where)
    if by_person:
        return found

    own_links = settings.get("links") or [] if (of_posts or from_core) and store.channel.links == "own" else []
    whole = "\n".join(text for _, text in texts)
    if _LINK.search(_without_own(whole, own_links)):
        add("link")
    if _CONTACT.search(_shown(whole)):
        add("contact")

    said = "\n".join(posts) if of_posts else \
        "\n".join((note["title"], note["body"], *note["tags"], *(t for c in pages for t in cards.texts(c))))
    if from_core or of_posts:
        if not any(block.get("own") for block in blocks):
            add("no_source")
        for number in unsourced(_without_own(said.replace("\uff0c", " "), own_links), [f"{b['text']}\n{b.get('holds_when') or ''}" for b in blocks]):
            add("number_unsourced", number=number)
    else:
        _from_sources(store, note, said, add)
    other = taken_by(note, store.notes(), store.topics())
    if other:
        add("claim_used", title=other["title"])
    return found


def _from_sources(store: Any, note: dict, said: str, add: Any) -> None:
    """What is wrong with the sources of a note that names documents and feed items."""
    known = []
    for source in note["sources"]:
        # what a feed said is kept with the note: the feed itself moves on
        text = source.get("text") if source["ref"].startswith(sources.SIGNAL) else sources.read(store, source["ref"])
        if text:
            known.append(text)
        else:
            add("bad_source", ref=source["ref"])
    if note["sources"] or note["kind"] == "pages":
        # a feed is evidence for a thought of the person's, never the ground of a note
        if all(source["ref"].startswith(sources.SIGNAL) for source in note["sources"]):
            add("no_source")
        for number in unsourced(said, known):
            add("number_unsourced", number=number)
