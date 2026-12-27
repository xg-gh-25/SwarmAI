"""Which Bot a message source belongs to: exactly one (docs/design/2026-12-27-bots-redesign.md).

The person's work messages, the GitHub community and the outside signals are three kinds of
attention, so they are three Bots and never share a list, a count or a wake:

- ``inbox``: the person's own work channels (Slack, mail, and any conversation source with
  no owner of its own below). The Inbox Bot (``core.bots.templates``) wakes on these only.
- ``github``: the person's GitHub notifications, the comments proposed for them and what
  their jobs posted there.
- ``signals``: the feeds. Nobody waits on the person there.

The owner is computed from the source's kind, never stored: an item kept before this
existed has an owner all the same, and nothing can be left between two Bots. An item's kind
is its source's (``slack``, ``mail``, ``github``) or, from a feed, ``feed:<type>``.

``where(owner)`` is the same rule as SQL for a column that holds a kind, so a query and
``owner_of`` can never disagree (tests/test_inbox_owners.py compares them).

Public: ``INBOX``, ``GITHUB``, ``SIGNALS``, ``OWNERS``, ``owner_of``, ``where``.
"""
from __future__ import annotations

INBOX = "inbox"
GITHUB = "github"
SIGNALS = "signals"
OWNERS = (INBOX, GITHUB, SIGNALS)

#: the kinds (before any ``:``) with an owner of their own; every other kind is ``INBOX``'s
_OWNER_BY_KIND = {"github": GITHUB, "feed": SIGNALS}


def owner_of(kind: str) -> str:
    """The Bot a source or item of *kind* belongs to."""
    return _OWNER_BY_KIND.get(str(kind or "").split(":", 1)[0], INBOX)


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
