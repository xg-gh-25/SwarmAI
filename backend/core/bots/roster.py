"""The rows of the Bots page that are no Bot folder's card (docs/design/2026-12-27-bots-redesign.md):
the plugins' own Bots, as each says it stands (``core.bots.plugins.standings``).

Such a row has a card's keys and ``kind: channel``: ``status`` with its ``status_code`` and
``status_params``, ``waiting`` (what a person has to decide there, by kind in ``waits``), ``fresh`` (what is only to
know) and the ``sources`` it stands for. Whether what waits is the person's work is its manifest's to say
(``COUNTED``): only then it stands among the work Bots and moves the number on the nav card
(``attention_count``).

One whose plugin failed is there too, at its own place, ``not_started`` with the code ``failed_to_load``,
``status_params`` ``{step: load | start | list, error: <kind>}`` and a plain ``status_reason``; a person who
never used it sees nothing of it.

``group`` puts each Bot where the page lists it: ``work``, then ``external``.

Public: ``WORK``, ``EXTERNAL``, ``card``, ``rows``.
"""
from __future__ import annotations

from typing import Iterable

from core.bots import plugins

WORK = "work"
EXTERNAL = "external"


def card(card_: dict) -> dict:
    """A Bot folder's card as a row of the page."""
    return {**card_, "kind": "bot", "group": WORK, "waiting": card_.get("attention_count"), "fresh": 0}


def _row(listed: plugins.Listed) -> dict:
    row = listed.row
    if isinstance(row, plugins.Failed):
        said: dict = {"status": "not_started", "status_code": plugins.FAILED, "status_reason": row.reason,
                      "status_params": {"step": row.step, "error": row.error},
                      "waiting": 0, "waits": {}, "fresh": 0, "last_wake_at": None, "sources": []}
    else:
        said = {"status": row.status, "status_code": row.status, "status_reason": "", "status_params": dict(row.params),
                "waiting": row.waiting, "waits": dict(row.waits), "fresh": row.fresh,
                "last_wake_at": row.last_wake_at, "sources": list(row.sources)}
    return {"id": row.id, "kind": "channel", "plugin": listed.plugin, "group": WORK if listed.counted else EXTERNAL,
            "attention_count": said["waiting"] if listed.counted else 0, **said}


async def rows(mine: Iterable[str], *, counted: bool = False) -> tuple[list[dict], bool]:
    """The plugins' own rows in the page's order (*counted*: only those whose waiting is the person's work),
    *mine* the ids of the Bots with a folder; False when some are missing because the message sources could
    not be read."""
    listed, readable = await plugins.standings(mine, counted=counted)
    return [_row(x) for x in listed], readable
