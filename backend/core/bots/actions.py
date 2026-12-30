"""What a Bot's executor does with one proposed action: ``decide``, a pure function.

A Bot is a SwarmAI session that acts for the person, and it follows SwarmAI's own system
rules, never a set of its own (design docs/design/2026-12-16-approval-model-redesign.md
§3.1, "Bot 不另设权限"). The one fact that sets it apart is that nobody watches its
session: an action on the system's fixed list of what only the person may approve cannot be
approved there, so it is left for the person, as in any unattended session. For a Bot that
is the actions that reach outside as the person (§3.1 item 5, ``OUTWARD``): sending a reply
(``send_reply``: the draft waits for the person to send it in the app; an automatic reply is
sent by a program of a plugin after its own checks, ``manifest.SENDS``, never by a Bot's session) and what
the plugins declare as going out in the person's name (``manifest.Action``, ``as_you``). Such an action
runs only when the person made the choice its manifest names, for this Bot (``facts[<choice>]``, read by
the executor from the protected store, ``core.bots.store.chosen``): that one yes/no is the person's approval
given beforehand. An action nobody declares is refused. Every other
action runs: drafting what only the person sees,
closing an aware item, the person's own message, tracking an item, and the proposals
(``escalate``, ``propose_sop_change``: recorded for the person, nothing changes until they
act). A Bot never creates or works a ToDo: a ToDo is made only when the person asks for one
(the person's rule, 2026-12-24), so there is no ToDo action.

``decide(action, facts)`` -> ``Decision(verdict, reason)``, verdict ``allow`` / ``hold``
(left for the person) / ``refuse``. It also refuses what is not an action at all: a name
the executor has no function for, an action naming a thread the Bot was not shown
(``facts["threads"]``), and an action of some work (``manifest.Action.work``) on a thread that is not
of that work, or any other action on one that is. Nothing in its input is a model's judgment: the action name is
checked against a fixed set and its thread against the reader's facts.

Public: ``ACTIONS``, ``EVERY_BOTS``, ``said``, ``THREAD_ACTIONS``, ``WORK_ACTIONS``, ``OUTWARD``, ``PROPOSALS``,
``Decision``, ``decide``, ``ALLOW``, ``HOLD``, ``REFUSE``.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping

from core.bots import plugins

ALLOW = "allow"
HOLD = "hold"
REFUSE = "refuse"

#: the actions of a plugin's work, taken by it on its own threads, never proposed by research
WORK_ACTIONS = plugins.actions()
#: what every Bot that answers messages may do, each one backend function (``executor``), and what it does
EVERY_BOTS = {
    "draft_reply": "Prepares a reply in a thread, for the person to send in the app.",
    "close_aware_item": "Closes a message that was only to know about.",
    "notify_self": "Sends the person a direct message.",
    "send_reply": "Sends a reply in a thread.",
    "track_item": "Keeps something in view until it is done.",
    "close_item": "Closes something it kept in view.",
    "escalate": "Asks the person what only they can decide.",
    "propose_sop_change": "Proposes a new SOP for the person to accept.",
}
#: every action there is
ACTIONS = (*EVERY_BOTS, *WORK_ACTIONS)
#: actions that act on one thread of the facts
THREAD_ACTIONS = frozenset({"draft_reply", "close_aware_item", "send_reply", "track_item", *WORK_ACTIONS})
#: the actions that reach outside as the person: left for the person (module docstring)
OUTWARD = frozenset({"send_reply", *(a.name for a in WORK_ACTIONS.values() if a.as_you)})
#: the escalation kind each proposal records (``ledger`` ``escalation.asks``); an SOP
#: proposal of an older ledger says ``policy-change-request``
PROPOSALS = {"escalate": "only-person-can-decide",
             "propose_sop_change": "sop-change-request"}

_HELD = {"send_reply": "sending is yours: the reply is prepared for you to send",
         **{a.name: a.held for a in WORK_ACTIONS.values() if a.as_you}}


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
        of = WORK_ACTIONS[name].work if name in WORK_ACTIONS else ""
        if of != (fact.get("work") or ""):
            return Decision(REFUSE, f"{name} is no action on what this thread is about")
    if name in WORK_ACTIONS and WORK_ACTIONS[name].choice and facts.get(WORK_ACTIONS[name].choice) is True:
        return Decision(ALLOW, "you chose that this Bot does this")
    if name in OUTWARD:
        return Decision(HOLD, _HELD[name])
    if name in PROPOSALS:
        return Decision(ALLOW, f"recorded for you ({PROPOSALS[name]})")
    return Decision(ALLOW, "a Bot does this itself")


def said(does: "Mapping[str, str]") -> "list[dict]":
    """The actions *does* names with what each does, and for one that goes out in the person's name how it is
    ``held`` ("" for one that is not)."""
    def held(name: str) -> str:
        choice = WORK_ACTIONS[name].choice if name in WORK_ACTIONS else ""
        return "" if name not in OUTWARD else _HELD[name] + (
            f", unless the person turned it on in the Bot's settings ({plugins.choices()[choice].words})" if choice else "")
    return [{"name": name, "does": what, "held": held(name)} for name, what in does.items()]
