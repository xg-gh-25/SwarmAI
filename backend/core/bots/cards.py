"""What a Bot's row in the Bots list says beside its status (design
docs/design/2026-12-01-bots-entry-closeout.md §5.3, §6.2): how many things wait for the
person.

``card_facts(bot_id, *, open_escalations, inbox_reply_keys, proposals, draft, changed)`` is
computed from facts the caller read once (``routers.bots``: one ledger read per Bot, the
Inbox's reply threads once per list); it opens no file and no database. A fact passed as
None could not be read.

**attention_count** is the number of things the person has to do now, counted as a set of
keys, one namespace per kind of action:

- ``reply:<thread>`` and ``due:<batch>`` (the Inbox Bot only): a thread that waits on the
  person's reply, and something they must do within the week (``core.inbox.agenda``);
- ``approve:<change>`` (a review Bot only): a change that waits for the person's review and
  approval (``review_table.waiting``). Any other Bot gets an empty set, which is "not
  applicable", not "unread";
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

Public: ``waiting_keys``, ``by_kind``, ``card_facts``.
"""
from __future__ import annotations

from typing import Iterable, Optional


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


def by_kind(keys: Optional[Iterable[str]]) -> dict[str, int]:
    out: dict[str, int] = {}
    for key in keys or ():
        kind = key.partition(":")[0]
        out[kind] = out.get(kind, 0) + 1
    return out


def card_facts(bot_id: str, *, open_escalations: Optional[Iterable[dict]], inbox_reply_keys: Optional[Iterable[str]],
               proposals: Optional[Iterable[str]], draft: bool, changed: Optional[bool]) -> dict:
    """``{"attention_count", "waits"}`` of one Bot (module docstring; ``waits``: the count by
    the keys' namespace, ``{"reply": 2, "due": 1}``)."""
    keys = waiting_keys(bot_id, draft=draft, open_escalations=open_escalations,
                        inbox_reply_keys=inbox_reply_keys, proposals=proposals, changed=changed)
    return {"attention_count": None if keys is None else len(keys), "waits": by_kind(keys)}
