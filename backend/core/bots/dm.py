"""The direct message a Bot sends the person (design §8.3): fields and a link only, never
a draft (a delivery may add a Send button under a line, §18).

``build_owner_dm`` is the one place a Bot's message to the person is made:

- the recipient is the person's own id, from the owner resolver (``set_owner_resolver``;
  ``core.inbox.bot_input`` registers the Slack user id of the person's own Inbox Slack
  source). It takes no recipient argument: nothing a model proposed can choose who gets it;
- the text is built from structured fields only (``DMItem``: who, what, due, the
  suggested action, a link that opens the Bot in SwarmAI; an empty field is left
  out, so an event's line is its time and title), each cut to
  ``FIELD_CHARS`` on one line, then any web or mail address in it replaced by ``[link]``
  and Slack's markup characters escaped: a name or reason a sender wrote never becomes a
  link or a mention, and the one link is the message's own (the replacing can make a
  field a little longer than ``FIELD_CHARS``; a second cut could make an address again);
  a draft has no field to go in;
- the whole text goes through the outbound redactor
  (``channels.egress_redactor.redact_text``) before it is returned.

The message is also kept line by line (``OwnerDM.lines``: each item's two lines of text, its
link, and ``reply_item``, the input's item a prepared reply would answer, which never goes
into the text), with its ``title`` and the ``bot`` it is from, so a delivery can lay it out
on its own: ``core.inbox.slack_button`` puts a Send button under a line whose item has a
prepared draft (design 2026-11-27-bots §18); the draft itself is never in the message.

Delivering the message is the input's (``set_delivery``;
``core.inbox.bot_input.deliver_to_owner`` posts it to the person's own Slack DM, only on the
backend that runs the Inbox); with no delivery registered, ``deliver`` reports that nothing
was sent. The executor sends at most one message per wake (``executor.send_wake_message``).

Public: ``DMItem``, ``DMLine``, ``OwnerDM``, ``DMUnavailable``, ``build_owner_dm``,
``set_owner_resolver``, ``set_delivery``, ``deliver``, ``open_link``.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Awaitable, Callable, Optional, Sequence

FIELD_CHARS = 80
MAX_ITEMS = 10
#: the links a message carries (design docs/design/2026-12-01-bots-entry-closeout.md §5.2):
#: the desktop app registers ``swarmai`` and opens the Bot's page, and on the Inbox Bot the
#: Inbox item a line is about (``item``); ``thread`` is kept for a line with no item. The
#: app still reads the old ``?thread=`` and ``?tab=report`` forms; nothing writes them.
LINK = "swarmai://bots/{bot}?page=work&thread={thread}"
ITEM_LINK = "swarmai://bots/{bot}?page=work&item={item}&thread={thread}"
REPORT_LINK = "swarmai://bots/{bot}?page=report"


class DMUnavailable(Exception):
    """No owner id is known, so no message can be built."""


@dataclass(frozen=True)
class DMItem:
    who: str
    what: str
    due: str
    action: str
    link: str
    #: the input's item a prepared reply would answer ('' for none); never shown
    reply_item: str = ""


@dataclass(frozen=True)
class DMLine:
    """One item of the message: its text (already escaped and redacted, as in ``text``),
    its link and its ``reply_item``. The ``+N more`` line has neither."""
    text: str
    link: str = ""
    reply_item: str = ""


@dataclass(frozen=True)
class OwnerDM:
    recipient: str
    text: str
    title: str = ""
    lines: tuple[DMLine, ...] = ()
    bot: str = ""


_owner_resolver: Optional[Callable[[], Optional[str]]] = None
_delivery: Optional[Callable[[OwnerDM], Awaitable[str]]] = None


def set_owner_resolver(resolver: Optional[Callable[[], Optional[str]]]) -> None:
    global _owner_resolver
    _owner_resolver = resolver


def set_delivery(delivery: Optional[Callable[[OwnerDM], Awaitable[str]]]) -> None:
    global _delivery
    _delivery = delivery


def open_link(bot_id: str, thread_id: str, item_id: str = "") -> str:
    """The link of a line about *thread_id*: the Bot's work page, with the Inbox item
    *item_id* when the line is about one (every value percent-encoded)."""
    from urllib.parse import quote
    bot, thread = quote(bot_id, safe=""), quote(thread_id, safe="")
    if item_id:
        return ITEM_LINK.format(bot=bot, item=quote(item_id, safe=""), thread=thread)
    return LINK.format(bot=bot, thread=thread)


def report_link(bot_id: str) -> str:
    """The link a weekly-report line carries: the Bot's report page."""
    from urllib.parse import quote
    return REPORT_LINK.format(bot=quote(bot_id, safe=""))


def _slack_text(value: str) -> str:
    """*value* as plain text in a Slack message: ``&``, ``<`` and ``>`` escaped, so a
    field never becomes a link, a mention or a channel ping (Slack's own escaping)."""
    return value.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


#: a web or mail address in a field a sender may have written: Slack links a bare domain
#: and a mail address too. A host is dotted words ending in a letter TLD ("4.5/5" is none)
_URL_RE = re.compile(r"(?i)\b(?:https?://|www\.)\S+"
                     r"|[^\s@]+@[\w-]+(?:\.[\w-]+)+"
                     r"|\b[\w-]+(?:\.[\w-]+)*\.[a-z]{2,}\b\S*")
def _field(value: object) -> str:
    # cut first, then take addresses out: a cut can make one ("evil.co1" -> "evil.co")
    text = " ".join(str(value or "").split())[:FIELD_CHARS]
    return _slack_text(_URL_RE.sub("[link]", text))


def build_owner_dm(items: Sequence[DMItem], *, title: str = "", bot: str = "") -> OwnerDM:
    """The message to the person for *items* (module docstring). Raises DMUnavailable."""
    from channels.egress_redactor import redact_text
    owner = _owner_resolver() if _owner_resolver is not None else None
    if not owner:
        raise DMUnavailable("no owner id is known for the direct message")
    lines = [_field(title)] if title else []
    kept: list[DMLine] = []
    for it in list(items)[:MAX_ITEMS]:
        parts = [_field(it.who), _field(it.what)]
        if it.due:
            parts.append(f"due {_field(it.due)}")
        if it.action:
            parts.append(f"→ {_field(it.action)}")
        link = _slack_text(" ".join(str(it.link or "").split())[:200])
        pair = ["• " + " · ".join(p for p in parts if p), "  " + link]
        lines.extend(pair)
        kept.append(DMLine(text=redact_text("\n".join(pair)), link=redact_text(link),
                           reply_item=str(it.reply_item or "")))
    more = len(items) - MAX_ITEMS
    if more > 0:
        lines.append(f"+{more} more in SwarmAI")
        kept.append(DMLine(text=f"+{more} more in SwarmAI"))
    return OwnerDM(recipient=str(owner), text=redact_text("\n".join(lines)),
                   title=redact_text(_field(title)) if title else "", lines=tuple(kept),
                   bot=str(bot or ""))


async def deliver(dm: OwnerDM) -> str:
    """Hand *dm* to the registered delivery; a short result line."""
    if _delivery is None:
        return "built; no delivery is set up yet, so nothing was sent"
    return await _delivery(dm)
