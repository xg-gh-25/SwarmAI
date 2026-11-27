"""The direct message a Bot sends the person (design §8.3): fields and a link only.

``build_owner_dm`` is the one place a Bot's message to the person is made:

- the recipient is the person's own id, from the owner resolver (``set_owner_resolver``;
  B3 registers the Slack identity of the person's own Inbox source). It takes no
  recipient argument: nothing a model proposed can choose who gets it;
- the text is built from structured fields only (``DMItem``: who, what, due, the
  suggested action, a link that opens the thread in SwarmAI), each cut to
  ``FIELD_CHARS`` on one line; a draft has no field to go in;
- the whole text goes through the outbound redactor
  (``channels.egress_redactor.redact_text``) before it is returned.

There is no send button (§8.3: a click arrives in the backend process and would need a
second send path). Delivering the message is B3's (``set_delivery``); with no delivery
registered, ``deliver`` reports that nothing was sent.

Public: ``DMItem``, ``OwnerDM``, ``DMUnavailable``, ``build_owner_dm``,
``set_owner_resolver``, ``set_delivery``, ``deliver``, ``open_link``.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Awaitable, Callable, Optional, Sequence

FIELD_CHARS = 80
MAX_ITEMS = 10
LINK = "swarmai://bots/{bot}?thread={thread}"


class DMUnavailable(Exception):
    """No owner id is known, so no message can be built."""


@dataclass(frozen=True)
class DMItem:
    who: str
    what: str
    due: str
    action: str
    link: str


@dataclass(frozen=True)
class OwnerDM:
    recipient: str
    text: str


_owner_resolver: Optional[Callable[[], Optional[str]]] = None
_delivery: Optional[Callable[[OwnerDM], Awaitable[str]]] = None


def set_owner_resolver(resolver: Optional[Callable[[], Optional[str]]]) -> None:
    global _owner_resolver
    _owner_resolver = resolver


def set_delivery(delivery: Optional[Callable[[OwnerDM], Awaitable[str]]]) -> None:
    global _delivery
    _delivery = delivery


def open_link(bot_id: str, thread_id: str) -> str:
    from urllib.parse import quote
    return LINK.format(bot=quote(bot_id, safe=""), thread=quote(thread_id, safe=""))


def _field(value: object) -> str:
    return " ".join(str(value or "").split())[:FIELD_CHARS]


def build_owner_dm(items: Sequence[DMItem], *, title: str = "") -> OwnerDM:
    """The message to the person for *items* (module docstring). Raises DMUnavailable."""
    from channels.egress_redactor import redact_text
    owner = _owner_resolver() if _owner_resolver is not None else None
    if not owner:
        raise DMUnavailable("no owner id is known for the direct message")
    lines = [_field(title)] if title else []
    for it in list(items)[:MAX_ITEMS]:
        parts = [_field(it.who), _field(it.what)]
        if it.due:
            parts.append(f"due {_field(it.due)}")
        parts.append(f"→ {_field(it.action)}")
        lines.append("• " + " · ".join(p for p in parts if p))
        lines.append("  " + " ".join(str(it.link or "").split())[:200])
    more = len(items) - MAX_ITEMS
    if more > 0:
        lines.append(f"+{more} more in SwarmAI")
    return OwnerDM(recipient=str(owner), text=redact_text("\n".join(lines)))


async def deliver(dm: OwnerDM) -> str:
    """Hand *dm* to the registered delivery; a short result line."""
    if _delivery is None:
        return "built; no delivery is set up yet, so nothing was sent"
    return await _delivery(dm)
