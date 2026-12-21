"""ship_sets — SHIP's delivery of a set: the landings that must reach one code review
together, across repositories (design docs/design/2026-12-21-ship-delivery-sets.md).

A code host that takes several repositories in one review says so in its toolkit code host
profile (core/code_host_profiles ``delivery.multi_repo``; core/ship_policy
``toolkit_delivery`` then carries ``multi_repo``). Every delivery of a repository it
delivers goes through here instead of core/ship_engine ``_command_delivery``, and the
commands get one manifest for the whole set (``<deliver> --set <manifest>``,
``<readback> --set <ref> <manifest>``, the contract in the design's §4). Every other
delivery (a person's own commands, a profile without ``multi_repo``, a push) is unchanged.

**Which repositories form a set** (``deliver``, run by the pass that reached the delivery
step of one of them, the *leader*; core/ship_engine ``_pass_locked``):

- **Members** (``_members``): the other bound repositories (ship_ledger ``bound_repos``)
  whose binding names the leader's ``delivery_contract.delivery_group`` (core/ddd_bindings),
  whose delivery is the leader's own (the same profile and commands), and whose grant is
  ``auto``. A repository whose binding names no group is a set of one: it is delivered
  through the same manifest, alone.
- Each member with an undelivered landing above origin is locked (ship_ledger
  ``repo_lock``: the passes run on one ship thread and the locks are re-entrant, so the
  leader's pass holds every member's) and its own floors run in a decide-only pass
  (``_pass_locked(..., plan=True)``): ancestry, the prefix with its holds and settle
  window, the line, the harness identity and the scans, each member's own, exactly as its
  own pass would decide them. Nothing is sent by a decide-only pass.
- **Linking**: a landing's owner (ship_ledger: a dispatch, a run or a session; an outside
  landing has none and links nothing) links the repositories it landed in. The set is the
  leader with every member that a chain of shared owners of deliverable landings reaches
  (a review carries a repository's whole range, so owners and repositories form one
  component, not one owner alone).

**When a set waits** (outcome ``waiting``, nothing sent; the next pass decides again):

- a member (the leader included) holds an undelivered landing of one of the set's owners
  that its own floors do not let through (held, settling, a red line, a scan, an ancestry
  or fetch failure, below a landing delivered by hand): the set waits for it, named;
- an owner is a dispatch whose returned code still waits to be landed in some repository
  (core/swarm_out_settle ``code_waiting``): more of the set is still to land. Bounded:
  once the set's oldest undelivered landing is ``SET_WAIT_S`` old the set stops at the
  step ``incomplete`` (``delivery_failed``, one Needs You item), still sending nothing. A
  ``ship now`` by the person or by an owner session of the set delivers what has landed.
  Any other owner lands within the settle window (a run lands all its repositories at
  once; a session that lands one by one holds its first landing, ``ship hold``).
- a member's landings cannot be read (its ledger locked, its pass failed): it may hold part
  of the set. Bounded as for a dispatch (``incomplete`` after ``SET_WAIT_S``); an owner's
  ``ship now`` goes without it;
- a member's grant, delivery or URL changed during the pass.

**Sending** (``_send``): every member's step runs before anything is sent, and a step
that fails sends nothing for any member: the checkout's config (``settings``), the rebase
onto that member's origin in its own throwaway worktree (``behind`` / ``rebase``), the
fetch after it (``behind``) and the description (``description``), each as
core/ship_engine ``_deliver`` runs it for one repository. Then one deliver call and one
readback call, the checkouts' configs checked and stamped before and after each
(core/ship_git ``checkout_refusal``, ``config_stamp``), with git pinned for every
member's branch (``command_env`` *also*). The person's own config is read in every
member's checkout (their ``includeIf`` sections): members whose pins differ (another ssh
command, credential helper or CA for one of them) are refused at ``settings``, since one
command cannot use each one's. The readback must show the review published,
its description the text written and every member's commits. Accepted: each member
records the one review (ship_ledger ``record_delivery``, ``set`` the members' names).
Stopped: each member records the same failure (``pending_delivery``, its ``set_key`` the
members' repositories, origins and tips, one fingerprint for the set, so one Needs You
item: core/attention_authority ``_collect_ship_deliveries``); the automatic pass does not
run the commands again on the same set (but ``incomplete``, which runs none and is decided
again each pass), ``ship now`` does.

**What the commands get**: the manifest names each member's checkout, branch, the URL SHIP
decided for it, origin, tip, range, commits, its binding's name and its binding's
``delivery_contract`` as written (as the build workspace provider gets it), and the
description file. Nothing read from a ship ledger (landing ids, owners, a review
reference), which a session can write, reaches a command (decision of
core/ship_engine ``_deliver``). Which open review to update, and where to run (a build
workspace for the members' version of the code), is the command's own knowledge.

Known limits: on the person's SSH machine Hive the work orders' clones have no binding
with a group, so each repository is a set of one there; a dispatch's returned code is read
for the whole dispatch, so a repository of it outside the set (another host) keeps the set
waiting until it lands too, at most ``SET_WAIT_S``.

Public: ``deliver``, ``SET_WAIT_S``, ``MANIFEST_VERSION``, ``SET_FLAG``.
"""
from __future__ import annotations

import contextlib
import hashlib
import json
import logging
import os
import shlex
import shutil
import tempfile
from pathlib import Path
from typing import Optional

from core import ship_git, ship_ledger, ship_policy

logger = logging.getLogger(__name__)

#: how long a set waits for a dispatch's returned code to land before it stops
SET_WAIT_S = 4 * 3600
#: the manifest's own version: a command refuses one it does not know
MANIFEST_VERSION = 1
#: the word both commands get before the manifest
SET_FLAG = "--set"


# ── who is in the set ──────────────────────────────────────────────────────────

def _owner_word(lg: dict) -> Optional[str]:
    """The landing's owner as one word (``kind:id``), None for an outside landing."""
    o = lg.get("owner") or {}
    if o.get("kind") in (None, "outside") or not o.get("id"):
        return None
    return f"{o['kind']}:{o['id']}"


def _bindings() -> "dict[Path, object]":
    """``{checkout: binding}`` over every Brain (the first, by name, that binds a checkout;
    one whose bindings.yaml cannot be read is passed over), as core/ship_engine
    ``_reviewers`` reads them."""
    from config import get_swarmws
    from core.ddd_bindings import load_bindings
    projects = Path(os.path.realpath(str(get_swarmws()))) / "Projects"
    out: "dict[Path, object]" = {}
    if not projects.is_dir():
        return out
    for project in sorted(projects.iterdir()):
        f = project / "bindings.yaml"
        if not f.is_file():
            continue
        try:
            doc = load_bindings(f)
        except Exception as e:  # noqa: BLE001 — one bad Brain never stops the others
            logger.debug("ship_sets: %s unreadable (%s)", f, type(e).__name__)
            continue
        for b in doc.bindings:
            if b.worktree:
                out.setdefault(Path(os.path.realpath(os.path.expanduser(b.worktree))), b)
    return out


def _group(binding) -> Optional[str]:
    return getattr(getattr(binding, "delivery_contract", None), "delivery_group", None)


def _members(leader: Path, deliv: dict, bindings: dict) -> "list[tuple[Path, str]]":
    """The other bound repositories of the leader's set group (module doc), sorted."""
    from core import ship_engine
    group = _group(bindings.get(leader))
    if not group:
        return []
    out = []
    for p, b in ship_ledger.bound_repos():
        if p == leader or _group(bindings.get(p)) != group:
            continue
        try:
            if ship_policy.delivery(p) != deliv or not ship_engine.granted(p, b):
                continue
        except Exception as e:  # noqa: BLE001 — a repository SHIP cannot read is no member
            logger.info("ship_sets: %s not read as a member (%s)", p.name, type(e).__name__)
            continue
        out.append((p, b))
    return sorted(out, key=lambda x: str(x[0]))


def _undelivered_here(real: Path, branch: str) -> "Optional[list[dict]]":
    """The member's undelivered landings above origin as last fetched (local refs only,
    the ledger refreshed first); None when that cannot be told (then it is decided by its
    own floors)."""
    from core import ship_engine
    try:
        led = ship_ledger.refresh(real, branch)
        local = ship_engine._local_tip(real, branch)
        seen = ship_ledger._remote_tip(real, branch)
        if local is None or seen is None:
            return None
        return [lg for lg in ship_engine._above(real, led, branch, seen, local)
                if not lg.get("delivered")]
    except ship_ledger.LedgerError:
        return None


def _pending(node: dict) -> "list[dict]":
    plan = node.get("plan")
    return [lg for lg in (plan or {}).get("prefix") or () if not lg.get("delivered")]


def _name(node: dict) -> str:
    b = node.get("binding")
    return str(getattr(b, "repo", None) or node["real"].name)


def _still_landing(owner: str) -> bool:
    """Whether *owner* (``kind:id``) still has code to land here: a dispatch whose returned
    code is not landed in every repository yet (core/swarm_out_settle ``code_waiting``)."""
    kind, _, oid = owner.partition(":")
    if kind != "dispatch" or not oid:
        return False
    from core import swarm_out_settle
    return swarm_out_settle.code_waiting(oid)


def _set_key(comp: "list[dict]") -> str:
    rows = sorted([str(n["real"]), n["branch"], n["plan"]["origin"], n["plan"]["sha"]]
                  for n in comp)
    return hashlib.sha256(json.dumps(rows).encode("utf-8")).hexdigest()[:24]


# ── deliver ──────────────────────────────────────────────────────────────────

def deliver(leader_plan: dict, *, caller_session: Optional[str], now: float,
            explicit: bool) -> dict:
    """Deliver the set of the repository whose pass reached its delivery step with
    *leader_plan* (module doc), or record why it waits or stopped. Runs under the
    leader's lock; takes each member's. Returns the leader's pass facts."""
    from core import ship_engine
    real = leader_plan["real"]
    bindings = _bindings()
    leader = {"real": real, "branch": leader_plan["branch"], "plan": leader_plan,
              "binding": bindings.get(real),
              "undelivered": [lg for lg in leader_plan["cands"] if not lg.get("delivered")]}
    with contextlib.ExitStack() as locks:
        nodes = [leader]
        for p, b in _members(real, leader_plan["deliv"], bindings):
            node = {"real": p, "branch": b, "plan": None, "facts": None,
                    "binding": bindings.get(p)}
            try:
                locks.enter_context(ship_ledger.repo_lock(p))
            except ship_ledger.LedgerError as e:
                node.update(undelivered=None, why=f"its ledger is locked ({e})")
                nodes.append(node)
                continue
            quick = _undelivered_here(p, b)
            if quick == []:
                continue                       # nothing of it waits to be delivered
            try:
                got = ship_engine._pass_locked(p, b, caller_session, now, explicit, plan=True)
            except ship_ledger.LedgerError as e:
                node.update(undelivered=quick, why=f"its pass failed ({e})")
                nodes.append(node)
                continue
            if got.get("plan"):
                node.update(plan=got, undelivered=[lg for lg in got["cands"]
                                                   if not lg.get("delivered")])
            else:
                # read again: its pass may have fetched an origin that holds them now
                node.update(facts=got, undelivered=_undelivered_here(p, b),
                            why=f"{got.get('outcome')}: {got.get('why') or 'nothing to deliver'}")
            nodes.append(node)
        return _decide(leader, nodes, caller_session, now, explicit)


def _component(leader: dict, nodes: "list[dict]") -> "tuple[list[dict], set[str]]":
    """The leader and the members a chain of shared owners of deliverable landings
    reaches, and those owners."""
    owners = {w for lg in _pending(leader) if (w := _owner_word(lg))}
    comp = [leader]
    grew = True
    while grew:
        grew = False
        for n in nodes:
            if any(n is c for c in comp) or not n.get("plan"):
                continue
            ws = {w for lg in _pending(n) if (w := _owner_word(lg))}
            if ws & owners:
                comp.append(n)
                owners |= ws
                grew = True
    return comp, owners


def _blocker(nodes: "list[dict]", owners: "set[str]") -> "Optional[tuple[dict, str, bool]]":
    """The first repository holding an undelivered landing of the set's owners that its own
    floors do not let through, with why and False; or one whose landings cannot be read at
    all (it may hold some), with why and True; None when every one goes. A known blocker
    is reported before an unknown one."""
    unknown = None
    for n in nodes:
        und = n.get("undelivered")
        if und is None:
            if owners and n.get("why") and unknown is None:
                unknown = (n, f"its landings cannot be read: {n['why']}", True)
            continue
        ids = {lg["id"] for lg in _pending(n)}
        stuck = [lg for lg in und if _owner_word(lg) in owners and lg["id"] not in ids]
        if stuck:
            plan = n.get("plan") or {}
            why = (plan.get("stop") or {}).get("why") or n.get("why") \
                or f"landing {stuck[0]['id']} cannot be delivered yet"
            return n, why, False
    return unknown


def _decide(leader: dict, nodes: "list[dict]", caller_session: Optional[str], now: float,
            explicit: bool) -> dict:
    from core import ship_engine
    comp, owners = _component(leader, nodes)
    comp.sort(key=lambda n: str(n["real"]))
    names = [_name(n) for n in comp]
    own = {ship_engine._owner_key(lg) for n in comp for lg in _pending(n)} - {None}
    by_owner = explicit and (caller_session == "*" or caller_session in own)
    oldest = min((float(lg.get("at") or now) for n in comp for lg in _pending(n)), default=now)
    blocked = _blocker(nodes, owners)
    if blocked is not None:
        n, why, unknown = blocked
        if not unknown:
            return _wait(comp, leader, names, f"the set waits for {_name(n)}: {why}", _name(n))
        # a member whose landings cannot be read may hold part of the set: wait, bounded as
        # for a dispatch; an owner's `ship now` goes without it
        if not by_owner:
            if now - oldest < SET_WAIT_S:
                return _wait(comp, leader, names, f"the set waits for {_name(n)}: {why}",
                             _name(n))
            return _fail(comp, leader, names, "incomplete",
                         f"the set waited {SET_WAIT_S // 3600}h for {_name(n)}: {why}",
                         None, False)
    still = sorted(w for w in owners if _still_landing(w))
    if still and not by_owner:
        why = (f"{', '.join(still)} still has returned code to land; the set is delivered once "
               "it is landed (`ship now` by an owner session or the person delivers what has "
               "landed)")
        if now - oldest < SET_WAIT_S:
            return _wait(comp, leader, names, f"the set waits: {why}", None)
        return _fail(comp, leader, names, "incomplete",
                     f"the set waited {SET_WAIT_S // 3600}h and is still incomplete: {why}",
                     None, False)
    key = _set_key(comp)
    if not explicit:
        kept = [(ship_ledger.load(n["real"]).get("pending_delivery") or {}).get(n["branch"])
                for n in comp]
        if all(isinstance(k, dict) and k.get("set_key") == key and k.get("step") != "incomplete"
               for k in kept):
            # the same failure on the same set (whatever passes ran in between): the commands
            # are not run again on their own, and the record stays
            for n, k in zip(comp, kept):
                failure = {x: v for x, v in k.items() if x != "at"}
                n["plan"]["facts"].update(why=failure.get("why"), delivery=failure)
                out = n["plan"]["finish"]("delivery_failed")
                if n is leader:
                    result = out
            return result
    changed = _changed(comp)
    if changed is not None:
        n, outcome, why = changed
        for m in comp:
            m["plan"]["facts"].update(attempted=None)
            if m is n:
                m["plan"]["facts"]["why"] = why
                out = m["plan"]["finish"](outcome)
            else:
                out = _finish_wait(m, names, f"the set waits for {_name(n)}: {why}", _name(n))
            if m is leader:
                result = out
        return result
    r = _send(comp, names)
    if not r["ok"]:
        return _fail(comp, leader, names, r["step"], r["why"], r.get("review"),
                     r.get("deliver_ran", False), key)
    result = None
    for n, part in zip(comp, r["parts"]):
        pending = _pending(n)
        ship_ledger.record_delivery(n["real"], n["branch"], [lg["id"] for lg in pending], {
            "review": r["review"], "origin": part["origin"], "tip": part["tip"],
            "local": n["plan"]["sha"], "commits": part["commits"],
            "rebased_past_build": part["rebased_past_build"], "set": names})
        n["plan"]["facts"]["delivery"] = {
            "review": r["review"], "range": f"{part['origin']}..{part['tip']}",
            "tip": part["tip"], "commits": len(part["commits"]),
            "landings": [lg["id"] for lg in pending],
            "rebased_past_build": part["rebased_past_build"], "set": names}
        out = n["plan"]["finish"]("delivered")
        if n is leader:
            result = out
    return result


def _finish_wait(n: dict, names: "list[str]", why: str, waits_for: Optional[str]) -> dict:
    facts = n["plan"]["facts"]
    facts.update(attempted=None, why=why, set={"repos": names, "waits_for": waits_for})
    return n["plan"]["finish"]("waiting")


def _wait(comp: "list[dict]", leader: dict, names: "list[str]", why: str,
          waits_for: Optional[str]) -> dict:
    result = None
    for n in comp:
        out = _finish_wait(n, names, why, waits_for)
        if n is leader:
            result = out
    return result


def _fail(comp: "list[dict]", leader: dict, names: "list[str]", step: str, why: str,
          review: Optional[str], ran: bool, key: Optional[str] = None) -> dict:
    """Record one failure of the set on every member (one fingerprint: one Needs You item)."""
    from core import ship_engine
    key = key or _set_key(comp)
    fingerprint = hashlib.sha256(f"{key}|{step}".encode("utf-8")).hexdigest()[:24]
    result = None
    for n in comp:
        facts = n["plan"]["facts"]
        failure = ship_engine._failure(step, why, facts, _pending(n), review, ran)
        failure.update(fingerprint=fingerprint, set_key=key, set=names)
        ship_ledger.record_delivery_failure(n["real"], n["branch"], failure)
        facts.update(why=failure["why"], delivery=failure)
        out = n["plan"]["finish"]("delivery_failed")
        if n is leader:
            result = out
    return result


def _changed(comp: "list[dict]") -> "Optional[tuple[dict, str, str]]":
    """The grant, the delivery setting and the URL of every member, again right before
    anything is sent: (the member, its outcome, why) for the first that changed."""
    from core import ship_engine
    for n in comp:
        plan = n["plan"]
        if not ship_engine.granted(n["real"], n["branch"]):
            return n, "off", ship_engine._OFF_WHY
        if ship_policy.delivery(n["real"]) != plan["deliv"]:
            return n, "delivery_changed", ship_engine._CHANGED_WHY
        if ship_policy.ship_url(n["real"]) != (plan["url"], None):
            return n, "settings_invalid", ship_engine._URL_CHANGED_WHY
    return None


# ── one deliver call, one readback ──────────────────────────────────────────────

def _description_of(parts: "list[dict]") -> str:
    """The review's description: a set of one reads as one repository's delivery does
    (its commit messages, oldest first); a larger set gives each repository's under its
    name."""
    if len(parts) == 1:
        return parts[0]["text"]
    return "\n".join(f"## {p['name']}\n\n{p['text']}" for p in parts)


def _contract(binding) -> Optional[dict]:
    if binding is None:
        return None
    return binding.delivery_contract.model_dump(mode="json", exclude_unset=True)


def _set_readback_problem(out: bytes, written: str, desc: Path,
                          parts: "list[dict]") -> Optional[str]:
    """Why the readback does not show the set's review as SHIP accepts it, or None: one
    JSON object, ``state`` ``published``, ``description`` the text written, and
    ``repos`` naming every member's checkout with every one of its commits."""
    from core import ship_engine as se
    data = se._answer(out)
    if data is None:
        return "the readback did not print one JSON object"
    if data.get("state") != "published":
        return ("the review is not published: the readback says its state is "
                + (se._state_word(data.get("state")) if data.get("state") is not None else "missing"))
    text = data.get("description")
    if not isinstance(text, str) or not text.strip():
        return "the review has no description"
    if " ".join(text.split()) != " ".join(written.split()):
        if se._looks_like_path(text, desc):
            return "the review's description is a file path, not the text"
        return "the review's description is not the text SHIP wrote"
    repos = data.get("repos")
    if not isinstance(repos, list):
        return "the readback names no repositories"
    got: "dict[str, list]" = {}
    for r in repos:
        if isinstance(r, dict) and isinstance(r.get("checkout"), str) \
                and isinstance(r.get("commits"), list):
            got[os.path.realpath(r["checkout"])] = r["commits"]
    for p in parts:
        commits = got.get(p["checkout"])
        if commits is None:
            return f"the review does not hold {p['name']}"
        missing = se._missing(commits, p["commits"])
        if missing:
            return (f"the review does not contain {len(missing)} of the {len(p['commits'])} "
                    f"commits delivered for {p['name']} (first missing: {missing[0][:12]})")
    return None


def _send(comp: "list[dict]", names: "list[str]") -> dict:
    """Every member's steps, then one deliver and one readback call (module doc):
    ``{"ok": True, review, parts: [{origin, tip, commits, rebased_past_build}]}`` in
    *comp*'s order, or ``{"ok": False, step, why, review, deliver_ran}``. Nothing of the
    person's branches or working trees is written; the throwaway worktrees, the manifest,
    the description and the commands' output are removed before it returns."""
    from core import ship_engine as se
    base = Path(tempfile.mkdtemp(prefix="swarm-ship-set-"))
    made: "list[tuple[Path, Path]]" = []

    def fail(step: str, why: str, n: Optional[dict] = None, review: Optional[str] = None,
             ran: bool = False) -> dict:
        return {"ok": False, "step": step, "why": f"{_name(n)}: {why}" if n else why,
                "review": review, "deliver_ran": ran}

    try:
        parts = []
        targets = []
        for i, n in enumerate(comp):
            plan = n["plan"]
            real, branch, url = n["real"], n["branch"], plan["url"]
            refusal = se._checkout_refusal(real, url)
            if refusal:
                return fail("settings", refusal, n)
            target, target_why = se._targets(real, url)
            if target is None:
                return fail("settings", target_why or "the URL SHIP fetches from cannot be used", n)
            targets.append(target)
            wt = base / f"rebase-{i}"
            made.append((real, wt))
            tip, step, why = se._rebased(real, branch, plan["origin"], plan["sha"], base, wt)
            if tip is None:
                return fail(step, why or "the landed work could not be rebased", n)
            rc, _ = ship_git.fetch(real, branch, se.fetch_argv(branch, target["fetch"], target["local"]),
                                   se.FETCH_TIMEOUT_S, allow_file=target["local"])
            now_origin = ship_ledger._remote_tip(real, branch) if rc == 0 else None
            if now_origin is None:
                return fail("behind", f"origin/{branch} could not be fetched again after the "
                                      "rebase, so the rebased work is not known to be up to "
                                      "date with it", n)
            if not se._ancestor(real, now_origin, tip):
                return fail("behind", f"origin/{branch} moved to {now_origin[:12]} while the "
                                      f"landed work was rebased; the rebased tip {tip[:12]} "
                                      "does not contain it: still behind", n)
            rng = f"{now_origin}..{tip}"
            rc, out = ship_ledger._git(real, "rev-list", "--reverse", rng, "--", ok=(0, 128))
            commits = out.split() if rc == 0 else []
            if not commits:
                return fail("behind", f"after the rebase nothing is left to deliver: "
                                      f"origin/{branch} already holds these changes", n)
            text = se._description(real, rng)
            if not text.strip():
                return fail("description", "the landed commits have no message", n)
            parts.append({"name": _name(n), "checkout": str(real), "branch": branch,
                          "url": url, "origin": now_origin, "tip": tip, "range": rng,
                          "commits": commits, "text": text,
                          "contract": _contract(n.get("binding")),
                          "rebased_past_build": not se._ancestor(real, now_origin, plan["sha"])})
        desc = base / "description.md"
        se._write_description(desc, _description_of(parts))
        problem = se._description_problem(desc)
        if problem:
            return fail("description", problem)
        written = desc.read_text(encoding="utf-8")
        manifest = base / "manifest.json"
        manifest.write_text(json.dumps({
            "version": MANIFEST_VERSION, "description": str(desc),
            "repos": [{k: p[k] for k in ("name", "checkout", "branch", "url", "origin", "tip",
                                         "range", "commits", "contract")} for p in parts]},
            indent=1), encoding="utf-8")
        deliv = comp[0]["plan"]["deliv"]
        try:
            deliver_argv = [*shlex.split(deliv["deliver_command"]), SET_FLAG, str(manifest)]
            readback = shlex.split(deliv["readback_command"])
        except ValueError:
            return fail("deliver", "the delivery commands are not command lines")
        unverified = se._unverified_toolkit(deliv, deliver_argv[0])
        if unverified:
            return fail("deliver", unverified)
        reviewers: "list[str]" = []
        for n in comp:
            reviewers += [r for r in se._reviewers(n["real"]) if r not in reviewers]

        def pins(env: dict) -> tuple:
            """What the commands' git is pinned to, but the per-branch pushRemote pins."""
            pairs = [(env.get(f"GIT_CONFIG_KEY_{i}"), env.get(f"GIT_CONFIG_VALUE_{i}"))
                     for i in range(int(env.get("GIT_CONFIG_COUNT") or 0))]
            return (tuple(sorted((k or "", v or "") for k, v in pairs
                                 if not str(k).startswith("branch."))),
                    tuple(env.get(k) for k in ("GIT_SSH_COMMAND", "GIT_SSL_CAINFO",
                                               "GIT_SSL_CAPATH")))
        local = all(t["local"] for t in targets)
        also = tuple((n["real"], n["branch"]) for n in comp[1:])

        def run(argv: "list[str]", step: str, timeout: float, with_reviewers: bool,
                ref: Optional[str], ran: bool) -> "tuple[Optional[bytes], Optional[dict]]":
            env = se._command_env()
            env.pop(se.REVIEWERS_ENV, None)
            if with_reviewers and reviewers:
                env[se.REVIEWERS_ENV] = ",".join(reviewers)
            for n in comp:
                refusal = se._checkout_refusal(n["real"], n["plan"]["url"])
                if refusal:
                    return None, fail(step, refusal, n, ref, ran)
            # the person's own config as their git applies it in each checkout (includeIf):
            # one environment serves every member only when they all pin the same
            each = [ship_git.command_env(env, n["real"], local, n["branch"]) for n in comp]
            if any(e is None for e in each):
                return None, fail(step, se._NO_PERSON_CONFIG, None, ref, ran)
            if len({pins(e) for e in each}) > 1:
                return None, fail("settings", "the person's own git config differs between the "
                                              "set's checkouts (an includeIf section gives one "
                                              "of them another ssh command, credential helper "
                                              "or CA), so one command cannot use each one's: "
                                              "nothing was sent", None, ref, ran)
            cmd_env = ship_git.command_env(env, comp[0]["real"], local, comp[0]["branch"], also)
            if cmd_env is None:
                return None, fail(step, se._NO_PERSON_CONFIG, None, ref, ran)
            stamps = [ship_git.config_stamp(n["real"]) for n in comp]
            if any(s is None for s in stamps):
                return None, fail(step, se._NO_STAMP, None, ref, ran)
            out_b, why = se._run_command(argv, base, timeout, cmd_env, base / f"{step}.out")
            for n, stamp in zip(comp, stamps):
                refusal = (se._checkout_refusal(n["real"], n["plan"]["url"])
                           or se._rewritten_while(n["real"], stamp))
                if refusal:
                    return None, fail(step, f"the checkout's git config changed while the {step} "
                                            f"command ran; {se._ROTATE} "
                                            f"({se._clean(refusal, 300)})", n, ref, True)
            if why:
                return None, fail(step, f"the {step} command {why}", None, ref, True)
            return out_b, None

        out_b, failed = run(deliver_argv, "deliver", se.DELIVER_TIMEOUT_S, True, None, False)
        if failed:
            return failed
        lines = [ln.strip() for ln in out_b.decode("utf-8", "replace").splitlines() if ln.strip()]
        ref = se._ref(lines[-1] if lines else "")
        if ref is None:
            return fail("deliver", "the deliver command did not print the review's reference "
                                   "(one word) as its last line", None, None, True)
        unverified = se._unverified_toolkit(deliv, readback[0])
        if unverified:
            return fail("readback", unverified, None, ref, True)
        out_b, failed = run([*readback, SET_FLAG, ref, str(manifest)], "readback",
                            se.READBACK_TIMEOUT_S, False, ref, True)
        if failed:
            return failed
        problem = _set_readback_problem(out_b, written, desc, parts)
        if problem:
            return fail("readback", problem, None, ref, True)
        return {"ok": True, "review": ref,
                "parts": [{k: p[k] for k in ("origin", "tip", "commits", "rebased_past_build")}
                          for p in parts]}
    finally:
        for real, wt in made:
            se._drop_worktree(real, wt)
        shutil.rmtree(base, ignore_errors=True)
