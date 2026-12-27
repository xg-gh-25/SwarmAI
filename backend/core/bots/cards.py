"""What a Bot's row in the Bots list says beside its status (design
docs/design/2026-12-01-bots-entry-closeout.md §5.3, §6.2): how many things wait for the
person, and its headline measure against the baseline or last week.

``card_facts(bot_id, definition, rows, *, open_escalations, inbox_reply_keys, proposals,
draft, changed)`` is computed from facts the caller read once (``routers.bots``: one ledger
read per Bot, its weekly table ``rows`` computed once per ledger state by
``ledger.view``, the Inbox's reply threads once per list); it opens no file and no
database. A fact passed as None could not be read.

**attention_count** is the number of things the person has to do now, counted as a set of
keys, one namespace per kind of action:

- ``reply:<thread>`` and ``due:<batch>`` (the Inbox Bot only): a thread that waits on the
  person's reply, and something they must do within the week (``core.inbox.agenda``);
- ``approve:<change>`` and ``unfixed:<comment>`` (a review Bot only): what waits on its page
  (``review_table.waiting``). Any other Bot gets an empty set, which is "not applicable",
  not "unread";
- ``escalation:<subject>``: an open escalation, keyed on what it is about
  (``ledger.escalation_subject``: several open ones that ask the person to decide about one
  thread, as an older version recorded once per rewording, are one thing to do), except one
  that asks for an SOP proposal still waiting: that proposal and its escalation are one
  decision (one row on the Bot page);
- ``proposal:<id>``: an SOP proposal still waiting;
- ``records:<bot>``: its protected records were changed outside the Bots page.

The same key counts once; different keys add up (a thread waiting on a reply that also
has an escalation is two things to do). A draft is one thing (enable it): 1, whatever else
is recorded. Open loops, failed wakes and things only to know are the Bot's work, not the
person's, and are not counted. When a fact the count needs could not be read, the count is
None, never a partial sum.

**headline** is one measure, chosen by the definition only, never by the order a ledger
lists its measures in: ``headline``, else the first of ``measures``, else the product's
default for its first input (``DEFAULT_HEADLINE_BY_INPUT``), else none. Its values are that
measure's weekly-report row (``report.rows``: baseline, current reading, what it is
compared with, the change and its ``trend``); a share's change is in points. No reading of
it: no headline (an unknown is never a 0).

Public: ``DEFAULT_HEADLINE_BY_INPUT``, ``headline_measure``, ``headline``, ``attention``,
``waiting_keys``, ``card_facts``.
"""
from __future__ import annotations

import logging
from typing import Iterable, Optional

logger = logging.getLogger(__name__)

#: the measure an input computes that a Bot's row shows when its definition names none
DEFAULT_HEADLINE_BY_INPUT = {"inbox": "handled_by_hand_share"}


def headline_measure(definition) -> Optional[str]:
    """The measure a Bot's row shows (module docstring), or None."""
    if definition.headline:
        return definition.headline
    if definition.measures:
        return definition.measures[0]
    for kind in definition.inputs[:1]:
        return DEFAULT_HEADLINE_BY_INPUT.get(kind)
    return None


def headline(definition, rows: list[dict]) -> Optional[dict]:
    """The headline from the weekly table *rows* (``report.rows``), or None."""
    name = headline_measure(definition)
    row = next((r for r in rows if r.get("measure") == name), None) if name else None
    if row is None or row.get("this_week") is None:
        return None
    return {"measure": name, "unit": row.get("unit"), "baseline": row.get("baseline"),
            "current": row["this_week"], "compare": row.get("compare"),
            "delta": row.get("delta"), "trend": row.get("trend")}


def waiting_keys(bot_id: str, *, draft: bool, open_escalations: Optional[Iterable[dict]],
                 inbox_reply_keys: Optional[Iterable[str]], proposals: Optional[Iterable[str]],
                 changed: Optional[bool]) -> Optional[set[str]]:
    """The things that wait for the person, one key each (module docstring)."""
    if draft:
        return {f"draft:{bot_id}"}
    if open_escalations is None or inbox_reply_keys is None or proposals is None or changed is None:
        return None
    from core.bots.ledger import escalation_subject
    waiting = {str(p) for p in proposals}
    keys = {str(k) for k in inbox_reply_keys}
    keys |= {f"escalation:{escalation_subject(e)}" for e in open_escalations
             if not (e.get("proposal") and str(e.get("proposal")) in waiting)}
    keys |= {f"proposal:{p}" for p in waiting}
    if changed:
        keys.add(f"records:{bot_id}")
    return keys


def attention(bot_id: str, **facts) -> Optional[int]:
    """How many things wait for the person (module docstring)."""
    keys = waiting_keys(bot_id, **facts)
    return None if keys is None else len(keys)


def by_kind(keys: Optional[Iterable[str]]) -> dict[str, int]:
    out: dict[str, int] = {}
    for key in keys or ():
        kind = key.partition(":")[0]
        out[kind] = out.get(kind, 0) + 1
    return out


def card_facts(bot_id: str, definition, rows: Optional[list[dict]], *,
               open_escalations: Optional[Iterable[dict]], inbox_reply_keys: Optional[Iterable[str]],
               proposals: Optional[Iterable[str]], draft: bool, changed: Optional[bool]) -> dict:
    """``{"attention_count", "waits", "headline"}`` of one Bot (module docstring; ``waits``:
    the count by the keys' namespace, ``{"reply": 2, "due": 1}``); *rows*: its
    weekly table (``report.rows``), None when it could not be computed. Never raises: a
    headline that cannot be computed is None (logged), the count and status still show."""
    keys = waiting_keys(bot_id, draft=draft, open_escalations=open_escalations,
                        inbox_reply_keys=inbox_reply_keys, proposals=proposals, changed=changed)
    try:
        line = None if draft or rows is None else headline(definition, rows)
    except Exception as exc:  # noqa: BLE001 — the row shows its status and count without it
        logger.warning("bots: the headline of %s could not be computed (%s)", bot_id, type(exc).__name__)
        line = None
    return {"attention_count": None if keys is None else len(keys), "waits": by_kind(keys), "headline": line}
