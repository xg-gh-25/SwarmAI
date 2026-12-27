"""Which Inbox source serves which Bot input, and which Bots use it (design
docs/design/2026-12-01-bots-entry.md §3): the Bots page's Inputs view.

Two layers kept apart: an **input kind** is what a Bot reads (``inputs.INPUT_KINDS``:
``inbox``, ``calendar``, ``code_review``); a **source** is what the person connected (an ``inbox_sources``
row: Slack, mail, GitHub, a feed). The Inbox Bot's sources (``core.inbox.owners``) feed the ``inbox`` input; the person's
Outlook mail source (``calendar.outlook_mail_row``, the one the calendar is read through)
also feeds ``calendar``. A Bot uses a kind exactly when a wake reads it: its definition
names it AND its acceptance lists it (``inputs.accepted_inputs``, the protected record);
never because ``bot.yaml`` alone names it (a session can write that file), and not when
a session took it out of ``bot.yaml`` (then no wake reads it). A Bot with no acceptance
record uses nothing. Nothing is stored: the view is computed from the sources and the records
each time it is read; a source's own state (health, last pull) stays in the Inbox's
answer (``/api/inbox/sources``), not repeated here.

Public: ``input_map``.
"""
from __future__ import annotations

from typing import Iterable

#: the input kinds in the order the page lists them
_ORDER = ("inbox", "calendar")


def input_map(rows: Iterable[dict], in_use: dict[str, Iterable[str]]) -> dict:
    """``{"kinds": {kind: [bot ids]}, "sources": [{id, serves, bots}]}`` for the source
    *rows* and, per Bot, the inputs a wake reads (*in_use*: bot id -> kinds; the router
    gives the definition's inputs that the acceptance lists, as ``runner.wake`` reads)."""
    from core.bots.inputs import INPUT_KINDS, adapter_for
    from core.inbox.owners import INBOX, owner_of
    from core.inbox.sources.calendar import outlook_mail_row
    rows = list(rows)
    used = {bot: set(kinds) for bot, kinds in in_use.items()}
    # an input served by no Inbox source (``code_review``: its review sources) is listed
    # once this machine has its adapter or a Bot uses it
    more = sorted(k for k in INPUT_KINDS - set(_ORDER)
                  if adapter_for(k) is not None or any(k in ks for ks in used.values()))
    kinds = {k: sorted(b for b, ks in used.items() if k in ks) for k in [*_ORDER, *more]}
    outlook = outlook_mail_row(rows)
    sources = []
    for row in rows:
        serves = (["inbox"] if owner_of(row.get("kind") or "") == INBOX else []) + (["calendar"] if outlook is not None and row.get("id") == outlook.get("id") else [])
        sources.append({"id": str(row.get("id")), "serves": serves,
                        "bots": sorted({b for k in serves for b in kinds[k]})})
    return {"kinds": kinds, "sources": sources}
