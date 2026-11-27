"""A Bot's policy and ``decide``, the pure function the executor runs (design §6).

The policy is what the person set on the Bot page (stored by ``core.bots.store``):

    read:
      brains: all                  # or a list of Brain ids; narrowed again per recipient
      personal: [org-chart, counterpart-history]
    act:                           # what the executor may do with a proposed action
      draft_reply: auto            # auto: do it · person: prepare it for the person
      create_todo: auto
      close_aware_item: auto
      notify_self: auto
      send_reply: person           # never auto in v1: the person clicks in the app
    escalate: [only-person-can-decide, policy-change-request]

``decide(action, facts, context_record, policy)`` -> ``Decision(verdict, reason)`` with
verdict ``allow`` / ``hold`` (hold for the person) / ``refuse``. Nothing in its input is
a model's judgment: the action name is checked against a fixed set, its thread against
the reader's facts, the context record is the executor's own record of what it put
into research. The product floor no policy can open:

- an action not in ``ACTIONS`` is refused (push, opening a PR, publishing, deleting,
  changing a policy, SOP or goal are not actions at all);
- ``send_reply`` is never allowed: held for the person when the policy says ``person``,
  else refused; sending stays the Inbox's own route, clicked by the person;
- an action on a thread that is not in the facts is refused (a proposal cannot reach a
  thread the Bot was not shown);
- an action on an external or public thread whose research context held a unit of an
  ``owner-only`` Brain is refused (the recipient rule of §4, checked again here);
- the proposals (``escalate``, ``propose_sop_change``, ``propose_policy_change``) change
  nothing: an allowed one is recorded for the person, and only when its kind is in the
  policy's ``escalate`` list.

Public: ``ACTIONS``, ``THREAD_ACTIONS``, ``ESCALATIONS``, ``PERSONAL_KINDS``, ``MODES``,
``Policy``, ``PolicyError``, ``parse_policy``, ``policy_to_dict``, ``Decision``,
``decide``, ``ALLOW``, ``HOLD``, ``REFUSE``.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Union

ALLOW = "allow"
HOLD = "hold"
REFUSE = "refuse"

#: every action the executor knows; each is one backend function (``executor``)
ACTIONS = ("draft_reply", "create_todo", "close_aware_item", "notify_self", "send_reply",
           "track_item", "close_item", "escalate", "propose_sop_change",
           "propose_policy_change")
#: actions that act on one thread of the facts
THREAD_ACTIONS = frozenset({"draft_reply", "close_aware_item", "send_reply", "track_item"})
#: never run by the executor, whatever the policy says (v1)
NEVER_RUN = frozenset({"send_reply"})
#: the proposals and the escalation kind each one is
PROPOSALS = {"escalate": "only-person-can-decide",
             "propose_sop_change": "policy-change-request",
             "propose_policy_change": "policy-change-request"}
ESCALATIONS = ("only-person-can-decide", "policy-change-request")
PERSONAL_KINDS = ("org-chart", "counterpart-history")
MODES = ("auto", "person")
#: actions a policy's ``act`` may name (the proposals are governed by ``escalate``)
ACT_KEYS = tuple(a for a in ACTIONS if a not in PROPOSALS)

OWNER_ONLY = "owner-only"
INTERNAL_OK = "internal-ok"


class PolicyError(ValueError):
    """Why a policy was not accepted."""


@dataclass(frozen=True)
class Policy:
    brains: Union[str, tuple[str, ...]] = ()    # "all" or Brain ids
    personal: tuple[str, ...] = ()
    act: dict[str, str] = field(default_factory=dict)
    escalate: tuple[str, ...] = ()

    def allows_brain(self, brain: str) -> bool:
        return self.brains == "all" or brain in self.brains


def _str_list(value: Any, what: str, allowed: tuple[str, ...] = ()) -> tuple[str, ...]:
    if value is None:
        return ()
    if not isinstance(value, list) or not all(isinstance(v, str) and v for v in value):
        raise PolicyError(f"{what} is a list of names")
    if allowed:
        bad = [v for v in value if v not in allowed]
        if bad:
            raise PolicyError(f"{what}: unknown {', '.join(bad)} (known: {', '.join(allowed)})")
    return tuple(dict.fromkeys(value))


def parse_policy(raw: Any) -> Policy:
    """A policy from its stored or submitted mapping. Raises PolicyError."""
    if not isinstance(raw, dict):
        raise PolicyError("a policy is a mapping")
    extra = set(raw) - {"read", "act", "escalate"}
    if extra:
        raise PolicyError(f"unknown policy keys: {', '.join(sorted(extra))}")
    read = raw.get("read") or {}
    if not isinstance(read, dict) or set(read) - {"brains", "personal"}:
        raise PolicyError("read holds brains and personal")
    brains_raw = read.get("brains", [])
    brains: Union[str, tuple[str, ...]] = "all" if brains_raw == "all" else \
        _str_list(brains_raw, "read.brains")
    personal = _str_list(read.get("personal"), "read.personal", PERSONAL_KINDS)
    act_raw = raw.get("act") or {}
    if not isinstance(act_raw, dict):
        raise PolicyError("act maps an action to auto or person")
    act: dict[str, str] = {}
    for name, mode in act_raw.items():
        if name not in ACT_KEYS:
            raise PolicyError(f"act: unknown action {name!r} (known: {', '.join(ACT_KEYS)})")
        if mode not in MODES:
            raise PolicyError(f"act.{name} is auto or person")
        if name in NEVER_RUN and mode == "auto":
            raise PolicyError(f"act.{name} cannot be auto: in v1 the person sends, in the app")
        act[name] = mode
    escalate = _str_list(raw.get("escalate"), "escalate", ESCALATIONS)
    return Policy(brains=brains, personal=personal, act=act, escalate=escalate)


def policy_to_dict(policy: Policy) -> dict:
    return {"read": {"brains": policy.brains if policy.brains == "all" else list(policy.brains),
                     "personal": list(policy.personal)},
            "act": dict(policy.act), "escalate": list(policy.escalate)}


@dataclass(frozen=True)
class Decision:
    verdict: str
    reason: str


def _owner_only_used(context_record: Any) -> bool:
    units = (context_record or {}).get("units") if isinstance(context_record, dict) else None
    return any(isinstance(u, dict) and u.get("visibility") != INTERNAL_OK for u in units or ())


def decide(action: Any, facts: Any, context_record: Any, policy: Policy) -> Decision:
    """What the executor does with one proposed *action* (module docstring). Pure."""
    if not isinstance(action, dict) or not isinstance(policy, Policy):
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
        if (fact.get("external") or fact.get("public")) and _owner_only_used(context_record):
            return Decision(REFUSE, "the thread's recipient is external or public, and the "
                                    "research held an owner-only Brain")
    if name in PROPOSALS:
        kind = PROPOSALS[name]
        if kind not in policy.escalate:
            return Decision(REFUSE, f"the policy does not escalate {kind}")
        return Decision(ALLOW, f"recorded for the person ({kind})")
    mode = policy.act.get(name)
    if name in NEVER_RUN:
        if mode == "person":
            return Decision(HOLD, "sending is the person's, in the app")
        return Decision(REFUSE, "sending is never the Bot's")
    if mode == "auto":
        return Decision(ALLOW, "the policy allows it")
    if mode == "person":
        return Decision(HOLD, "the policy keeps it for the person")
    return Decision(REFUSE, "the policy does not list this action")
