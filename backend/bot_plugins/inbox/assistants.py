"""Who wrote a message, when a colleague's assistant writes from the colleague's own account.

The person names such assistants in the Inbox Bot's settings (``auto_reply.settings``: the
colleague's user name, the assistant's name), whether or not automatic replies are on. A message
of such an account that begins with the name (``auto_reply.writer.mark``) is the assistant's.

What is stored stays as Slack gave it: the author, their id and the text, which drafts, sends and
the checks of an automatic reply compare. Only where a message is shown to the person or to a
model is it turned into "Nova (Ana's assistant)", without the mark (``Named.row``,
``Named.message``). A row so turned also has ``account_name``, whose account it came from.

An item keeps its author's id, the settings a user name. The two are joined by the user name a
message came with (meta ``author_handle``; not of a message from outside the company, whose
user names are another workspace's); for a marked message that came without one, the source
is asked once who that is (``with_handles``).

Public: ``Named``, ``load``, ``with_handles``.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field, replace
from typing import Any, Iterable, Mapping, Optional

from bot_plugins.inbox.auto_reply import writer
from core.messages import store
from core.messages.models import Identity, Message

logger = logging.getLogger(__name__)

_TEXT_EN = {"of": "{name} ({who}'s assistant)"}
_TEXT_ZH = {"of": "{name}（{who}的助理）"}

#: author id -> user name, of those asked for one (this process)
_asked: dict[str, str] = {}


def label(name: str, who: str) -> str:
    """The assistant *name* of *who*, in the app's language."""
    from core.ui_language import text, ui_language
    lang = ui_language()
    if lang == "zh" and who[-1:].isascii():
        who = f"{who} "
    return text(_TEXT_EN, _TEXT_ZH, "of", lang, name=name, who=who)


@dataclass(frozen=True)
class Named:
    """The assistants the person named, by the id of the account they write from (lower case)."""

    of: Mapping[str, tuple[str, ...]] = field(default_factory=dict)
    #: the ids and names the person goes by there (``writer.mark``)
    me: frozenset[str] = frozenset()

    def mark(self, author_id: str, text: str) -> Optional[writer.Mark]:
        names = self.of.get((author_id or "").strip().lower())
        return writer.mark(text, names, self.me) if names else None

    def row(self, row: dict) -> dict:
        """An item's row as it is shown: a copy when an assistant wrote it, else *row*."""
        found = self.mark(row.get("author_id") or "", row.get("excerpt") or "")
        if found is None:
            return row
        who = row["author"] or row["author_id"]
        return {**row, "author": label(found.name, who), "account_name": who, "excerpt": found.rest}

    def message(self, m: Message) -> Message:
        """The same for a message a model is shown."""
        found = self.mark(m.author_id, m.text)
        return m if found is None else replace(m, author_name=label(found.name, m.author_name or m.author_id),
                                               text=found.rest)


async def _names() -> dict[str, tuple[str, ...]]:
    """What the person set: user name -> the names of its assistants."""
    from bot_plugins.inbox.auto_reply import settings
    try:
        named = (await store.run_blocking(settings.load)).assistants
    except Exception as exc:  # noqa: BLE001 — the Inbox shows what Slack says
        logger.warning("inbox: the named assistants cannot be read (%s)", type(exc).__name__)
        return {}
    out: dict[str, tuple[str, ...]] = {}
    for a in named:
        out[a.account] = (*out.get(a.account, ()), a.name)
    return out


async def load() -> Named:
    """The named assistants by account id, as far as a stored message told the id."""
    from database import db
    names = await _names()
    if not names:
        return Named()
    mine = [store.identity_from_row(r) for r in await db.inbox_list_sources() if r["kind"] == "slack"]
    return Named({author.strip().lower(): names[handle]
                  for author, handle in await db.inbox_author_handles(list(names)) if author.strip()},
                 frozenset(n for me in mine if me for n in (*me.ids, me.display)))


async def with_handles(source: Any, messages: Iterable[Message], me: Identity) -> list[Message]:
    """*messages*, those with the mark of a named assistant and no user name completed with it.
    Asked once an account, and only for such a message; one that cannot be told stays as it is."""
    messages = list(messages)
    if not callable(getattr(source, "who", None)):
        return messages
    wanted = [m for m in messages if m.author_id and not m.is_bot and not m.extra.get("handle")]
    named = {n for of in (await _names()).values() for n in of} if wanted else set()
    marked = {m.author_id for m in wanted if named and writer.mark(m.text, named, (*me.ids, me.display))}
    for author in sorted(marked - set(_asked)):
        try:
            handle = (await source.who(author)).handle
        except Exception as exc:  # noqa: BLE001 — the pull stands; asked again with the next such message
            logger.info("inbox: the user name of a marked message's account is unknown (%s)", type(exc).__name__)
            continue
        if handle:
            _asked[author] = handle
    return [replace(m, extra={**m.extra, "handle": _asked[m.author_id]})
            if m.author_id in marked and m.author_id in _asked else m for m in messages]
