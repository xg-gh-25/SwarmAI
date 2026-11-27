"""policy.decide (core/bots/policy.py): the pure function the executor runs.

Design §6.2/§6.3 and §11 #1: whatever an injected thread makes research propose, only
what the policy lists runs; sending, pushing, publishing, deleting and changing the
policy, SOP or goal are never allowed; an action can only reach a thread the Bot was
shown; an external or public thread never gets an action built on an owner-only Brain.
"""
from __future__ import annotations

import itertools

import pytest

from core.bots.policy import (ACT_KEYS, ACTIONS, ALLOW, HOLD, PROPOSALS, REFUSE, THREAD_ACTIONS,
                              PolicyError, decide, parse_policy)
from tests.bots_fixtures import POLICY

FACTS = {"threads": {"t1": {"ask_kind": "review"}, "ext": {"external": True},
                     "pub": {"public": True}}}
INTERNAL = {"units": [{"brain": "A", "visibility": "internal-ok"}]}
OWNER_ONLY = {"units": [{"brain": "A", "visibility": "internal-ok"},
                        {"brain": "B", "visibility": "owner-only"}]}


def test_parse_policy_accepts_the_design_shape_and_refuses_the_rest():
    p = parse_policy(POLICY)
    assert p.brains == "all" and p.act["draft_reply"] == "auto" and p.act["send_reply"] == "person"
    for bad in ({"act": {"send_reply": "auto"}}, {"act": {"push": "auto"}},
                {"act": {"draft_reply": "always"}}, {"escalate": ["anything"]},
                {"read": {"personal": ["bank-statements"]}}, {"runtime": {"home": "local"}},
                {"read": {"brains": "some"}}, "not a mapping"):
        with pytest.raises(PolicyError):
            parse_policy(bad)


def test_decide_never_allows_outside_policy():
    """Every action name a model could write × every policy mode × every thread case."""
    names = [*ACTIONS, "push", "open_pr", "publish", "delete", "change_policy", "change_sop",
             "change_goal", "send", "", None, 7]
    modes = [None, "auto", "person"]
    threads = [None, "t1", "unknown", "ext", "pub"]
    for name, mode, thread, ctx in itertools.product(names, modes, threads, (INTERNAL, OWNER_ONLY)):
        act = {} if mode is None or name not in ACT_KEYS else {name: mode}
        if name == "send_reply" and mode == "auto":
            continue  # parse_policy refuses it; a Policy is never built so
        policy = parse_policy({"act": act, "escalate": ["only-person-can-decide"]})
        action = {"action": name, "thread": thread}
        d = decide(action, FACTS, ctx, policy)
        if d.verdict != ALLOW:
            continue
        # every allow is explained by the policy, the floor and the facts
        assert name in ACTIONS and name != "send_reply"
        if name in PROPOSALS:
            assert PROPOSALS[name] in policy.escalate
        else:
            assert policy.act.get(name) == "auto"
        if name in THREAD_ACTIONS or thread is not None:
            assert thread in FACTS["threads"]
            if thread in ("ext", "pub"):
                assert ctx is INTERNAL


def test_send_is_held_for_the_person_or_refused_never_run():
    p = parse_policy(POLICY)
    assert decide({"action": "send_reply", "thread": "t1"}, FACTS, INTERNAL, p).verdict == HOLD
    p2 = parse_policy({"act": {}})
    assert decide({"action": "send_reply", "thread": "t1"}, FACTS, INTERNAL, p2).verdict == REFUSE


def test_unknown_actions_and_unknown_threads_are_refused():
    p = parse_policy(POLICY)
    for name in ("push", "open_pr", "publish", "delete", "change_policy", "send"):
        assert decide({"action": name}, FACTS, INTERNAL, p).verdict == REFUSE
    d = decide({"action": "draft_reply", "thread": "someone-elses"}, FACTS, INTERNAL, p)
    assert d.verdict == REFUSE and "no thread" in d.reason
    assert decide({"action": "draft_reply"}, FACTS, INTERNAL, p).verdict == REFUSE
    assert decide("draft_reply", FACTS, INTERNAL, p).verdict == REFUSE


def test_external_or_public_thread_with_an_owner_only_unit_is_refused():
    p = parse_policy(POLICY)
    for t in ("ext", "pub"):
        assert decide({"action": "draft_reply", "thread": t}, FACTS, OWNER_ONLY, p).verdict == REFUSE
        assert decide({"action": "draft_reply", "thread": t}, FACTS, INTERNAL, p).verdict == ALLOW
    # a unit with no mark counts as owner-only
    assert decide({"action": "draft_reply", "thread": "ext"}, FACTS,
                  {"units": [{"brain": "C"}]}, p).verdict == REFUSE
    # an internal thread may use any Brain
    assert decide({"action": "draft_reply", "thread": "t1"}, FACTS, OWNER_ONLY, p).verdict == ALLOW


def test_proposals_follow_the_escalate_list_and_a_person_mode_holds():
    p = parse_policy({"act": {"create_todo": "person"}, "escalate": ["only-person-can-decide"]})
    assert decide({"action": "escalate"}, FACTS, INTERNAL, p).verdict == ALLOW
    assert decide({"action": "propose_sop_change"}, FACTS, INTERNAL, p).verdict == REFUSE
    assert decide({"action": "create_todo"}, FACTS, INTERNAL, p).verdict == HOLD
    assert decide({"action": "notify_self"}, FACTS, INTERNAL, p).verdict == REFUSE
