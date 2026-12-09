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
      draft_review: auto           # a review Bot: draft comments on the change (only the person sees them)
      publish_review: person       # a review Bot: publish those drafts (auto only by the person's choice)
      resolve_review: person       # a review Bot: resolve its own comments a later revision fixed
    escalate: [only-person-can-decide, policy-change-request]
    auto_classes: []               # the reply classes the person approved (B5, ``core.bots.ladder``)
    auto_evidence: 10              # unedited sends of one class before it is proposed

``auto_classes`` is the permission ladder (design §6.3, B5): each entry is one reply class,
``{source, counterpart, kind: dm | thread, public, external, audience, ask_kinds?}``
(``core.bots.ladder.ReplyClass``), decided only from the input's own fields, never from a
model or the message text. ``ask_kinds`` (optional, the reader's enum) only narrows an
entry: a draft matches when all its other fields match and its ask_kind is listed. An entry
that names only ask_kinds, or lacks any of the other fields, is refused. The policy route
never changes this list (``core.bots.store.set_policy`` refuses a body that adds a class and
otherwise keeps the stored list): a class is added only by the person approving its
proposal on the Bot page, and removed by a demotion (``core.bots.executor.demote_class``).

``decide(action, facts, context_record, policy)`` -> ``Decision(verdict, reason)`` with
verdict ``allow`` / ``hold`` (hold for the person) / ``refuse``. Nothing in its input is
a model's judgment: the action name is checked against a fixed set, its thread against
the reader's facts, the context record is the executor's own record of what it put
into research. The product floor no policy can open:

- an action not in ``ACTIONS`` is refused (push, opening a PR, publishing, deleting,
  changing a policy, SOP or goal are not actions at all);
- ``send_reply`` is never allowed: held for the person when the policy says ``person``,
  else refused; research never sends. The one automatic send is the executor's own, for a
  draft it just prepared in an approved reply class (``core.bots.ladder.auto_decision``),
  through the Inbox send path's checks (``core.inbox.send.send_prepared``);
- an action on a thread that is not in the facts is refused (a proposal cannot reach a
  thread the Bot was not shown);
- an action on an external or public thread whose research could have carried
  ``owner-only`` Brain content (a unit, a Brain it could read, a file it read) or the
  person's own facts (``personal``: ``_owner_only_used``) is refused (the recipient rule of
  §4, checked again here);
- the proposals (``escalate``, ``propose_sop_change``, ``propose_policy_change``) change
  nothing: an allowed one is recorded for the person, and only when its kind is in the
  policy's ``escalate`` list.
- the review actions (``draft_review``: draft comments on the change, ``publish_review``:
  publish the drafts the Bot just wrote, ``resolve_review``: resolve comments the Bot itself
  wrote on that change, which the executor takes only from the ledger) act only on a thread whose input's work is
  ``review`` (its fact ``work``), and no other action acts on such a thread; there is no
  approve, of any change, at all. Like every action, one the policy's ``act`` does not
  list is refused.

Public: ``ACTIONS``, ``THREAD_ACTIONS``, ``REVIEW_ACTIONS``, ``STRICTEST_ACT``,
``ESCALATIONS``, ``PERSONAL_KINDS``, ``MODES``,
``Policy``, ``PolicyError``, ``parse_policy``, ``parse_auto_class``, ``policy_to_dict``,
``Decision``, ``decide``, ``ALLOW``, ``HOLD``, ``REFUSE``, ``CLASS_KINDS``,
``AUTO_EVIDENCE``.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Union

ALLOW = "allow"
HOLD = "hold"
REFUSE = "refuse"

#: every action the executor knows; each is one backend function (``executor``, the two
#: review actions ``core.bots.review``)
ACTIONS = ("draft_reply", "create_todo", "close_aware_item", "notify_self", "send_reply",
           "track_item", "close_item", "escalate", "propose_sop_change",
           "propose_policy_change", "draft_review", "publish_review", "resolve_review")
#: the actions of a review (design 2026-12-08-bots-review §3.4): taken by the executor on
#: the change a review thread is, never proposed by research
REVIEW_ACTIONS = frozenset({"draft_review", "publish_review", "resolve_review"})
#: actions that act on one thread of the facts
THREAD_ACTIONS = frozenset({"draft_reply", "close_aware_item", "send_reply", "track_item",
                            *REVIEW_ACTIONS})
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
#: each action's mode in the strictest policy (``core.bots.drafts.STRICTEST``, what a
#: template or draft is compared with): the person's, except drafting a review's comments,
#: which stay unpublished drafts only the person sees (design 2026-12-08-bots-review §3.4).
#: A policy's own ``act`` decides: an action it does not name is refused (``decide``)
STRICTEST_ACT = {a: ("auto" if a == "draft_review" else "person") for a in ACT_KEYS}

OWNER_ONLY = "owner-only"
INTERNAL_OK = "internal-ok"

#: a reply class is a direct message or a thread with more people (``core.bots.ladder``)
CLASS_KINDS = ("dm", "thread")
#: unedited sends of one class before it is proposed, unless the policy says otherwise
AUTO_EVIDENCE = 10
AUTO_EVIDENCE_RANGE = (3, 100)
MAX_AUTO_CLASSES = 200
_CLASS_KEYS = ("source", "counterpart", "kind", "public", "external", "audience")


class PolicyError(ValueError):
    """Why a policy was not accepted."""


@dataclass(frozen=True)
class Policy:
    brains: Union[str, tuple[str, ...]] = ()    # "all" or Brain ids
    personal: tuple[str, ...] = ()
    act: dict[str, str] = field(default_factory=dict)
    escalate: tuple[str, ...] = ()
    #: the approved reply classes: each a mapping (``parse_auto_class``)
    auto_classes: tuple[dict, ...] = ()
    auto_evidence: int = AUTO_EVIDENCE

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


def parse_auto_class(raw: Any) -> dict:
    """One reply class of ``auto_classes`` (module docstring). Raises PolicyError."""
    from core.bots.reader import ASK_KINDS, NEVER_AUTO_ASK_KINDS
    if not isinstance(raw, dict):
        raise PolicyError("an auto class is a mapping")
    extra = set(raw) - {*_CLASS_KEYS, "ask_kinds"}
    if extra:
        raise PolicyError(f"auto class: unknown keys {', '.join(sorted(extra))}")
    missing = [k for k in _CLASS_KEYS if k not in raw]
    if missing:
        raise PolicyError("an auto class names its source, counterpart, kind, public, external "
                          f"and audience; missing: {', '.join(missing)} (ask_kinds can only "
                          "narrow one)")
    for key in ("source", "counterpart", "audience"):
        if not isinstance(raw[key], str) or not raw[key].strip():
            raise PolicyError(f"auto class: {key} is a non-empty id")
    if raw["kind"] not in CLASS_KINDS:
        raise PolicyError(f"auto class: kind is one of {', '.join(CLASS_KINDS)}")
    for key in ("public", "external"):
        if not isinstance(raw[key], bool):
            raise PolicyError(f"auto class: {key} is true or false")
    out = {k: raw[k] for k in _CLASS_KEYS}
    if "ask_kinds" in raw:
        allowed = tuple(k for k in ASK_KINDS if k not in NEVER_AUTO_ASK_KINDS)
        kinds = _str_list(raw["ask_kinds"], "auto class ask_kinds", allowed)
        if not kinds:
            raise PolicyError("auto class: ask_kinds, when given, names at least one")
        out["ask_kinds"] = sorted(kinds)
    return out


def parse_policy(raw: Any) -> Policy:
    """A policy from its stored or submitted mapping. Raises PolicyError."""
    if not isinstance(raw, dict):
        raise PolicyError("a policy is a mapping")
    extra = set(raw) - {"read", "act", "escalate", "auto_classes", "auto_evidence"}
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
    classes_raw = raw.get("auto_classes") or []
    if not isinstance(classes_raw, list) or len(classes_raw) > MAX_AUTO_CLASSES:
        raise PolicyError(f"auto_classes is a list of at most {MAX_AUTO_CLASSES} classes")
    classes: list[dict] = []
    for entry in classes_raw:
        parsed = parse_auto_class(entry)
        if parsed not in classes:
            classes.append(parsed)
    evidence = raw.get("auto_evidence", AUTO_EVIDENCE)
    low, high = AUTO_EVIDENCE_RANGE
    if isinstance(evidence, bool) or not isinstance(evidence, int) or not low <= evidence <= high:
        raise PolicyError(f"auto_evidence is a whole number from {low} to {high}")
    return Policy(brains=brains, personal=personal, act=act, escalate=escalate,
                  auto_classes=tuple(classes), auto_evidence=evidence)


def policy_to_dict(policy: Policy) -> dict:
    out = {"read": {"brains": policy.brains if policy.brains == "all" else list(policy.brains),
                    "personal": list(policy.personal)},
           "act": dict(policy.act), "escalate": list(policy.escalate)}
    # the ladder's keys only once they say something: a policy without them reads as before
    if policy.auto_classes:
        out["auto_classes"] = [dict(c) for c in policy.auto_classes]
    if policy.auto_evidence != AUTO_EVIDENCE:
        out["auto_evidence"] = policy.auto_evidence
    return out


@dataclass(frozen=True)
class Decision:
    verdict: str
    reason: str


#: what a research read outside every Brain the group could read is (core.bots.research)
UNKNOWN_READ = "unknown"
#: a read of the Bot's own folder (its definition, SOP, scripts): no Brain's
BOT_FOLDER = "bot"


def _owner_only_used(context_record: Any, *, external: bool = False) -> bool:
    """Whether the research a proposal came from could have carried owner-only Brain
    content: a unit it was given, a Brain its session could read (``brains``, each with
    its visibility) or a file it read (``reads``) that is not ``internal-ok`` (a read of
    the Bot's own folder is no Brain's; a read nowhere known counts as owner-only). A
    note citing no known unit keeps its text, and research may read every file of its
    Brains, so what it could reach bounds what a draft may hold. When the reply reaches
    outside (*external*: an external or public thread or class), the person's own facts
    research was given (``personal``) count too: they never go toward an outsider."""
    if not isinstance(context_record, dict):
        return False
    if external and any(isinstance(p, dict) for p in context_record.get("personal") or ()):
        return True
    for key in ("units", "brains"):
        if any(isinstance(u, dict) and u.get("visibility") != INTERNAL_OK
               for u in context_record.get(key) or ()):
            return True
    return any(isinstance(r, dict) and r.get("visibility") not in (INTERNAL_OK, BOT_FOLDER)
               for r in context_record.get("reads") or ())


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
        review_thread = fact.get("work") == "review"
        if (name in REVIEW_ACTIONS) != review_thread:
            return Decision(REFUSE, "a review action acts only on a change under review, "
                                    "and nothing else acts on one")
        if (fact.get("external") or fact.get("public")) and \
                _owner_only_used(context_record, external=True):
            return Decision(REFUSE, "the thread's recipient is external or public, and the "
                                    "research held an owner-only Brain or your own facts")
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
