"""The Inbox Bot, made for everybody who connects a work channel (docs/design/2026-11-27-bots.md §8, B3;
``core.bots.templates.seed``).

When the person has an Outlook mail source (``bot_plugins.inbox.outlook_calendar``), its definition lists
``calendar`` as its second input; otherwise it is the shipped file as it is. An existing Bot is
never rewritten: it gets the calendar from the Bot page (``store.add_input``).

Public: ``INBOX_BOT``, ``seed_inbox_bot``, ``connected``, ``seed_if_connected``.
"""
from __future__ import annotations

import logging
from pathlib import Path
from typing import Optional

from core.bots import templates

logger = logging.getLogger(__name__)

INBOX_BOT = "inbox"

#: the template's inputs line, and the one written when the person has an Outlook mail source
_INPUTS_LINE = b"inputs: [inbox]\n"
_INPUTS_WITH_CALENDAR = b"inputs: [inbox, calendar]\n"


def _with_calendar(data: bytes) -> bytes:
    """The template's ``bot.yaml`` with ``calendar`` as the second input. Raises ValueError when the
    shipped file no longer has the line this replaces."""
    if data.count(_INPUTS_LINE) != 1:
        raise ValueError("the Inbox Bot template's inputs line is not the one expected")
    return data.replace(_INPUTS_LINE, _INPUTS_WITH_CALENDAR)


def seed_inbox_bot(workspace: Path, calendar: Optional[bool] = None) -> Optional[str]:
    """Create the Inbox Bot from its template. *calendar*: whether the person has an Outlook mail
    source (None: look). Returns ``created`` or None when nothing was done. Blocking."""
    if calendar is None:
        from bot_plugins.inbox.outlook_calendar import has_outlook_source
        calendar = has_outlook_source()
    return templates.seed(workspace, INBOX_BOT, _with_calendar if calendar else None)


async def connected(_kind: str = "") -> None:
    """A work channel is connected: the person gets the Inbox Bot (it works to its default goal until
    they write one). Never fails the connect."""
    from config import get_swarmws
    from core.messages import store
    try:
        await store.run_blocking(seed_inbox_bot, Path(get_swarmws()))
    except Exception as exc:  # noqa: BLE001 — the source is connected all the same
        logger.warning("inbox: the Inbox Bot could not be created (%s)", type(exc).__name__)


async def seed_if_connected() -> None:
    """At startup: when a work channel is connected, the Inbox Bot exists (a person who
    connected before Bots shipped gets it too)."""
    from core.messages import standing
    from core.messages.models import SourceCategory
    try:
        rows = await standing.sources_of(INBOX_BOT)
    except Exception as exc:  # noqa: BLE001 — tried again at the next start
        logger.warning("inbox: sources unreadable for the Inbox Bot (%s)", type(exc).__name__)
        return
    if any(r["category"] == SourceCategory.CONVERSATION.value for r in rows):
        await connected()
