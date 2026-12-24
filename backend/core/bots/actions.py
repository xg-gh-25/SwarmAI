"""What a Bot's executor does with one proposed action: ``decide``, a pure function.

A Bot is a SwarmAI session that acts for the person, and it follows SwarmAI's own system
rules, never a set of its own (design docs/design/2026-12-16-approval-model-redesign.md
§3.1, "Bot 不另设权限"). The one fact that sets it apart is that nobody watches its
session: an action on the system's fixed list of what only the person may approve cannot be
approved there, so it is left for the person, as in any unattended session. For a Bot that
is the actions that reach outside as the person (§3.1 item 5, ``OUTWARD``): sending a reply
(``send_reply``: the draft waits for the person to send it in the app), publishing a
review's drafted comments (``publish_review``: the drafts stay unpublished for the person)
and resolving comments on the change (``resolve_review``: kept for the person). Every other
action runs: drafting a reply or a review's comments (drafts only the person sees), a ToDo,
closing an aware item, the person's own message, tracking an item, the AutoToDo Bot's work
on a ToDo (``close_todo``: a claim for the close judge; ``hand_off_todo``: into the Swarm
Out hub; ``update_todo``: its priority, owner or start, with the reason; each only on a
ToDo thread, ``TODO_ACTIONS``), and the proposals
(``escalate``, ``propose_sop_change``: recorded for the person, nothing changes until they
act).

``decide(action, facts)`` -> ``Decision(verdict, reason)``, verdict ``allow`` / ``hold``
(left for the person) / ``refuse``. It also refuses what is not an action at all: a name
the executor has no function for, an action naming a thread the Bot was not shown
(``facts["threads"]``), and a review action on a thread that is not a change under review
or any other action on one. Nothing in its input is a model's judgment: the action name is
checked against a fixed set and its thread against the reader's facts.

Public: ``ACTIONS``, ``THREAD_ACTIONS``, ``REVIEW_ACTIONS``, ``TODO_ACTIONS``, ``OUTWARD``, ``PROPOSALS``,
``ESCALATIONS``, ``Decision``, ``decide``, ``ALLOW``, ``HOLD``, ``REFUSE``.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

ALLOW = "allow"
HOLD = "hold"
REFUSE = "refuse"

#: every action the executor knows; each is one backend function (``executor``, the review
#: actions ``core.bots.review``)
ACTIONS = ("draft_reply", "create_todo", "close_aware_item", "notify_self", "send_reply",
           "track_item", "close_item", "escalate", "propose_sop_change",
           "draft_review", "publish_review", "resolve_review",
           "close_todo", "hand_off_todo", "update_todo")
#: the actions on one ToDo of the ``todos`` input (core/todo_bot_input): only on a thread
#: that is a ToDo (``todo:<id>``), and no other thread action acts on one
TODO_ACTIONS = frozenset({"close_todo", "hand_off_todo", "update_todo"})
TODO_THREAD_PREFIX = "todo:"
#: the actions of a review (design 2026-12-08-bots-review §3.4): taken by the executor on
#: the change a review thread is, never proposed by research
REVIEW_ACTIONS = frozenset({"draft_review", "publish_review", "resolve_review"})
#: actions that act on one thread of the facts
THREAD_ACTIONS = frozenset({"draft_reply", "close_aware_item", "send_reply", "track_item",
                            *REVIEW_ACTIONS, *TODO_ACTIONS})
#: the actions that reach outside as the person: left for the person (module docstring)
OUTWARD = frozenset({"send_reply", "publish_review", "resolve_review"})
#: the escalation kind each proposal records (``ledger`` ``escalation.asks``); an SOP
#: proposal of an older ledger says ``policy-change-request``
PROPOSALS = {"escalate": "only-person-can-decide",
             "propose_sop_change": "sop-change-request"}
ESCALATIONS = tuple(PROPOSALS.values())

_HELD = {"send_reply": "sending is yours: the reply is prepared for you to send",
         "publish_review": "publishing is yours: the comments stay drafts for you",
         "resolve_review": "resolving is yours: the comments are kept for you"}


@dataclass(frozen=True)
class Decision:
    verdict: str
    reason: str


def decide(action: Any, facts: Any) -> Decision:
    """What the executor does with one proposed *action* (module docstring). Pure."""
    if not isinstance(action, dict):
        return Decision(REFUSE, "not an action")
    name = action.get("action")
    if not isinstance(name, str) or name not in ACTIONS:
        return Decision(REFUSE, f"{name!r} is not an action a Bot can take")
    threads = (facts or {}).get("threads") if isinstance(facts, dict) else None
    threads = threads if isinstance(threads, dict) else {}
    thread_id = action.get("thread")
    if name in THREAD_ACTIONS or thread_id is not None:
        if not isinstance(thread_id, str) or thread_id not in threads:
            return Decision(REFUSE, "the action names no thread the Bot was shown")
        fact = threads[thread_id] if isinstance(threads[thread_id], dict) else {}
        if (name in REVIEW_ACTIONS) != (fact.get("work") == "review"):
            return Decision(REFUSE, "a review action acts only on a change under review, "
                                    "and nothing else acts on one")
        if (name in TODO_ACTIONS) != thread_id.startswith(TODO_THREAD_PREFIX) \
                and name in THREAD_ACTIONS:
            return Decision(REFUSE, "a ToDo action acts only on a ToDo, and no other thread "
                                    "action acts on one")
    if name in OUTWARD:
        return Decision(HOLD, _HELD[name])
    if name in PROPOSALS:
        return Decision(ALLOW, f"recorded for you ({PROPOSALS[name]})")
    return Decision(ALLOW, "a Bot does this itself")
