"""Which Bot a message source belongs to: exactly one (docs/design/2026-12-27-bots-redesign.md).

The person's work messages, a community and the outside signals are kinds of attention of their own, so
they are Bots of their own and never share a list, a count or a wake. A Bot plugin's manifest names the
kinds of source that are its (``core.bots.manifest``, ``SOURCES``); every other kind belongs to the one
that says so (``OTHER_SOURCES``, ``INBOX``: the person's own work channels, and any conversation source
with no owner of its own). A manifest is read whatever the plugin's code does, so a message never
changes its Bot because one failed.

The owner is computed from the source's kind, never stored: an item kept before this
existed has an owner all the same, and nothing can be left between two Bots. An item's kind
is its source's or, from a feed, ``<kind>:<type>``.

``where(owner)`` is the same rule as SQL for a column that holds a kind, so a query and
``owner_of`` can never disagree (tests/test_inbox_owners.py compares them).

Public: ``INBOX``, ``OWNERS``, ``base_kind``, ``owner_of``, ``where``.
"""
from __future__ import annotations

from core.bots import plugins

_KINDS = plugins.owners()
INBOX = plugins.rest_owner()
OWNERS = tuple(_KINDS)
_OWNER_BY_KIND = {kind: owner for owner, kinds in _KINDS.items() for kind in kinds}


def base_kind(kind: str) -> str:
    """The kind of source an item of *kind* is from."""
    return str(kind or "").split(":", 1)[0]


def owner_of(kind: str) -> str:
    """The Bot a source or item of *kind* belongs to."""
    return _OWNER_BY_KIND.get(base_kind(kind), INBOX)


def where(owner: str, column: str = "source_kind") -> tuple[str, list[str]]:
    """``(condition, parameters)`` selecting the rows of *owner* by the kind in *column*
    (a column name from code, never from a request)."""
    if owner not in OWNERS:
        raise ValueError(f"not an owner: {owner!r}")
    mine = [k for k, o in _OWNER_BY_KIND.items() if owner in (o, INBOX)]
    parts = " OR ".join(f"{column} = ? OR substr({column}, 1, ?) = ?" for _ in mine)
    params: list = []
    for k in mine:
        params += [k, len(k) + 1, f"{k}:"]
    return (f"NOT ({parts})" if owner == INBOX else f"({parts})"), params
