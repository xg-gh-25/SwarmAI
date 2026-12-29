"""Who gave a command on a dispatched run, and what an agent may not do with it.

Design docs/design/2026-10-31-swarm-out-agent-owns-its-runs.md §2.1. Every run is
dispatched by an agent (the App has no dispatch), and the agent that dispatched it
answers for it: it may accept, re-send, stop, land and discard it, like the person, and
it answers its Hive's waits of the classes it answers for (``swarm_out answer``; design
2026-10-31-hive-approvals). Nothing on the path waits for the person (design
2026-11-01-brain-to-hive-zero-touch): a dispatched Hive session denies at once what
would be the person's to approve. A
command says who gave it (``by``: ``agent`` from the CLI, ``person`` from the App; a
request that says nothing is an agent's, so a bare call gets the agent's limits). For an
agent the routes refuse what is the person's to decide:

- any command from a session other than the one that answers for the run, or without a
  reason (``why``), except ``adopt``: a session of the same person takes over a run whose
  owner session no longer exists, or takes back one SwarmAI moved away from it
  (``adopt_blocker``; never a Swarm Run's child, never another person's run). The person's
  New session in the Swarm Out tab moves that tab's open runs to the new session
  (``hand_over``), and SwarmAI moves a run whose owner did not move through every wake to
  the Swarm Out session (``take_over_stalled``, called by core/swarm_out_wake);
- ``settle_without_files`` on a run held back by anything but returned files that are not
  here (``files_blocker``): the files it skips count as never coming;
- any command on a run no agent session is recorded as having dispatched (an older run);
- a command the panel does not offer the person on the run now (its ``/runs`` row's
  ``actions``): accept only while the run awaits it, on the final result the row shows
  (``ended_at``); stop only while it runs (``row_blocker``);
- "landed by hand" (``manual_landed``, the person's "Landed by hand" confirmation on the run card) at all: it settles the run
  and releases its workspace with any commits not landed yet, on the person's word. An
  agent lands commits with ``return_land``; when that answers a conflict it lands them
  itself and records it with ``landed_by_hand``, which git here checks first (the named
  commits on the prepared branch, after the base, carrying the run's change to the
  returned files, every person-only one among them named reviewed:
  core/swarm_out_settle.set_landed_by_hand), only where the run offers landing and never
  over a check that errored (``land_blocker``), as for ``return_land``; or on a stopped
  run whose current result brought no commits back (``nothing_back``), checked against
  the newest bundle its rounds left on this host, or against the patch files it returned
  in its Outputs when the agent applied those (``patches``), and still never over an errored check of
  the run's current result (a re-run starts from those commits and brings them back with
  checks of their own); or on a stopped run whose commits came back (``code_to_take``),
  checked against the take-back ``return_prepare`` made of them (a stopped run offers no
  accept, and discard refuses a run whose code is on main);
- re-sending with a correction more than ``MAX_AGENT_RERUNS`` times (``reserve_rerun``
  counts it under the run's lock before it is sent): after that the agent takes the
  task over or discards it;
- landing a run's commits when a check the Brain declared for it errored on its last
  run (``land_blocker``): it re-runs the task with the failure to fix or takes it over.
  A check that failed on the run's base too (``pre_existing``) does not stop it;
- discarding while something would be lost: commits not landed that are not on this
  host either (``return-prepare`` takes them into ``refs/hive/...``: once every tip the
  result names now is there, discarding loses nothing; when it refused after it fetched the tip, the
  verified bundle it kept and that tip hold them here, ``commits_here``), a file not
  placed in the Brain, lessons not in, the run running, waiting or its Hive not answering, or its result not final
  (``discard_blocker``). A run whose Hive never started its session (``not_started``,
  or ``start_failed``: the start was refused), or whose Elastic Workers round ended with no
  session ever named (nothing of it is ever read here), has nothing to lose, and neither has one whose result can no longer come (its settle's
  ``result_lost``: an Elastic Workers round read whole after its machine could write
  nothing more, core/swarm_out_settle): what came back is here, nothing else can. A run whose
  machine fell silent with no final result (its settle's ``machine_silent``) may be discarded
  too: nothing proves the machine is gone, so its note asks for ``diagnose`` first.

The agent lands commits that change the repository's own protected paths once it has
reviewed them (design 2026-11-02-hive-run-decision-record §2: the funnel lands on this
host or re-runs, never hands unlanded work to the person); the land entry keeps the
paths and its reason. The person-only paths (core/hive_return ``PERSON_ONLY``: git hooks,
filters and submodules, which make this machine run code on their own, and CI pipelines and
coding-agent configuration such as ``.github/workflows/``, ``.claude/``, ``.mcp.json`` and
AGENTS.md / CLAUDE.md at any depth) the dispatching session lands too, by ``return_land``
or by hand, but only naming each one as reviewed (``--reviewed <path>``, exactly the
person-only files of the landing, checked from git: core/hive_return ``reviewed_refusal``);
the land entry lists them. Whoever dispatched a run decides whether it lands; the person is
asked only for what the dispatcher cannot handle (``ask-person``), never to land. Only that
session may: another is refused here (``row_blocker``), and a sub-agent's ``--reviewed`` is
refused by run_owner_gate. A repository's ``[hive_return]`` adds protected paths, it never removes these.

Every command, the agent's and the person's, is one entry of the run's decision record
(core/swarm_out_record: by, session, time, decision, reason, and the facts this host saw),
which the run card's Decisions tab shows. Like every "person only" in Swarm Out this is a
speed bump against the agent's own mistakes, not a boundary (ops-registry design §2.4):
the agent and the daemon share an OS user.

Public: ``Actor``, ``actor``, ``MAX_AGENT_RERUNS``, ``check``, ``row_blocker``,
``record``, ``record_wait_answer``, ``reserve_rerun``, ``release_rerun``,
``discard_blocker``, ``land_blocker``, ``files_blocker``, ``adopt_blocker``, ``adopt``,
``hand_over`` (a session's open plans move with its runs; an adopted run's plan moves
only when its owner session is gone or lost it to SwarmAI's own move:
core/swarm_out_plans ``adopt_plan``), ``take_over_stalled``.
"""
from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass
from typing import Any, Optional

MAX_AGENT_RERUNS = 2
#: commands no one gives on a Swarm Run's child (design 2026-10-31-swarm-run §5.3)
CHILD_REFUSED = frozenset({"return_land", "manual_landed", "landed_by_hand"})
#: commands on a child that are its lead run's only (§5.9: the person stops or discards)
CHILD_LEAD_ONLY = frozenset({"accept", "rerun"})
#: what the lead run no longer does on a child once it has ended
CHILD_AFTER_END = frozenset({"accept", "rerun", "return_prepare"})
MAX_WHY_CHARS = 400
COMMANDS = ("accept", "manual_landed", "return_prepare", "return_land", "landed_by_hand", "rerun", "stop",
            "discard", "settle_without_files", "adopt")


class ActorError(ValueError):
    """The command is refused for this actor; the message is safe to show."""


@dataclass(frozen=True)
class Actor:
    by: str                      # "agent" | "person"
    session: Optional[str]       # the agent's app session id, when it gave one
    why: str

    @property
    def agent(self) -> bool:
        return self.by != "person"


def actor(by: Optional[str], session: Optional[str], why: Optional[str]) -> Actor:
    """The actor a request names. ``by`` other than ``person`` is an agent; a session
    id that is not one is dropped."""
    from core.app_session_id import valid_app_session_id
    sid = session if isinstance(session, str) and valid_app_session_id(session) else None
    clean = " ".join(str(why or "").split())[:MAX_WHY_CHARS]
    return Actor("person" if by == "person" else "agent", sid, clean)


def check(a: Actor, command: str) -> None:
    """Raise ActorError when an agent may not give *command* now (module docstring);
    the discard check needs the run's row and is ``discard_blocker``."""
    if not a.agent:
        return
    if command not in COMMANDS:
        raise ActorError(f"unknown command {command!r}")
    if not a.why:
        raise ActorError("say why (--why): the person sees the reason for each command an agent gives")



#: which offered action of the run's row each command needs (core/swarm_out_settle
#: _actions): accept's variant says how accept works on the run now
_NEEDS = {"accept": ("accept", "verdict"), "return_prepare": ("accept", "land"),
          "return_land": ("accept", "land"), "landed_by_hand": ("accept", "land"),
          "rerun": ("rerun", None), "stop": ("stop", None), "discard": ("discard", None)}


def row_blocker(a: Actor, command: str, row: Optional[dict[str, Any]],
                ended_at: Optional[str] = None) -> Optional[str]:
    """Why an agent may not give *command* on the run whose ``/runs`` row is *row*, else
    None: another session answers for it, or the panel does not offer the person that
    command on it now (module docstring)."""
    from core import swarm_run
    if command in CHILD_REFUSED and swarm_run.is_child(row):
        # a Swarm Run's child is material for its lead run, never landed here on its own
        # (design 2026-10-31-swarm-run §6 point 2): the lead run lands its own change
        return ("this run is a child of Swarm Run " + str(row.get("parent_run"))
                + ": its commits are material for that run, not landed on their own")
    if command in CHILD_LEAD_ONLY and swarm_run.is_child(row) and not a.agent:
        return ("this run is a child of Swarm Run " + str(row.get("parent_run"))
                + ": its lead run takes or corrects it; stop or discard it here, and the lead run is woken")
    if not a.agent:
        return None
    if not isinstance(row, dict):
        return "the run is not in the list of runs now; try again in a moment"
    if command == "adopt":
        return adopt_blocker(a, row)         # given by a session that does not answer for it yet
    owner = swarm_run.owner_of(row)
    if not owner and swarm_run.is_child(row):
        return ("the Swarm Run this run belongs to cannot be read: nobody gives commands on it now "
                "(the Conductor closes it if the run stays unreadable)")
    if not owner:
        # a run from before the dispatching session was recorded: no agent owns it
        return "no agent session is recorded as having dispatched this run: the person gives commands on it"
    if a.session != owner:
        return "another session answers for this run: only that session (or the person) gives commands on it"
    if command in CHILD_AFTER_END and swarm_run.is_child(row):
        found = swarm_run.lead(row.get("parent_run"))
        if found is not None and found.ended:
            # the run has its delivery: what its children did no longer goes into it, and
            # the Conductor closes them (core/swarm_run_conductor)
            return (f"its Swarm Run {found.run_id} has ended ({found.status}): its children are "
                    "closed with it; stop or discard this one")
    if command == "manual_landed":
        # manual_landed settles the run and releases its workspace with whatever commits
        # are not landed yet, unchecked, so it is refused to an agent: an agent records its
        # own hand landing with landed_by_hand, which git checks first
        return ("an agent lands commits with return-land, and records a landing it made by hand with "
                "`swarm_out landed-by-hand` (git checks the commits); manual-landed is not an agent command")
    if command == "settle_without_files":
        return files_blocker(row)
    if command == "return_prepare" and code_to_take(row):
        # a stopped run whose commits came back and are not here: discarding it needs them
        # taken first (``discard_blocker``), and a stopped run offers no accept, so taking
        # them into refs/hive (nothing lands) must not wait on an offer it never gets
        return None
    if command == "landed_by_hand" and (nothing_back(row) or code_to_take(row)):
        # nothing came back to land this round: what an earlier round left here is checked
        # by git instead (core/swarm_out_settle.set_landed_by_hand). A stopped run whose
        # commits came back offers no accept either, and discard refuses a run whose code is
        # on main: its hand landing is recorded on the take-back return-prepare makes, which
        # set_landed_by_hand requires and checks with git
        return None
    key, variant = _NEEDS[command]
    listed = row.get("actions")
    if swarm_run.is_child(row):
        # the lead run's commands on its child: taking it is ``accept`` variant ``child``
        # (core/swarm_out_settle.set_handled)
        if command == "return_prepare":
            return None                  # only into refs/hive here: the take needs them first
        listed = row.get("lead_actions")
        variant = "child" if command == "accept" else variant
    offered = {x.get("key"): x.get("variant") for x in listed or [] if isinstance(x, dict)}
    if key not in offered or (variant is not None and offered[key] != variant):
        stage = row.get("stage") or "?"
        return f"the run does not offer `{command}` now (stage {stage}); see its actions in `runs`"
    if command == "accept":
        from core.swarm_out_settle import _final
        res = row.get("result") if isinstance(row.get("result"), dict) else None
        if not _final(res) or not ended_at or res.get("ended_at") != ended_at:
            return "accept the run's final result as `runs` shows it now (its result's ended_at)"
    return None


def code_to_take(row: Optional[dict[str, Any]]) -> bool:
    """The run is stopped and its settle still waits on commits that came back and are not
    taken here (``settle.why_not`` names ``code``): what ``discard_blocker`` asks to be
    taken first, so ``return_prepare`` is open on it whatever the row's actions say."""
    if not isinstance(row, dict) or row.get("stage") != "stopped":
        return False
    settle = row.get("settle") if isinstance(row.get("settle"), dict) else {}
    return not settle.get("settled") and "code" in (settle.get("why_not") or [])


def nothing_back(row: Optional[dict[str, Any]]) -> bool:
    """The run delivers commits and its current result brought none back (``/runs``:
    stage ``stopped``, its settle's code ``none``, not settled; core/swarm_out_settle
    ``nothing_to_land`` or another stop): ``landed_by_hand`` is offered on it, checked
    against the bundles its earlier rounds left here, or the patch files it returned
    (``land_blocker`` still applies)."""
    if not isinstance(row, dict) or (row.get("project_agent") or {}).get("returns") != "commits":
        return False
    settle = row.get("settle") if isinstance(row.get("settle"), dict) else {}
    return row.get("stage") == "stopped" and settle.get("code") == "none" and not settle.get("settled")


def files_blocker(row: Optional[dict[str, Any]]) -> Optional[str]:
    """Why the run may not be settled without its files now, else None: only a run whose
    one remaining blocker is returned files that are not here (its ``/runs`` row's
    ``settle.why_not`` is exactly ``files``), the person's command or the agent's alike."""
    if not isinstance(row, dict):
        return "the run is not in the list of runs now; try again in a moment"
    settle = row.get("settle") if isinstance(row.get("settle"), dict) else {}
    if settle.get("settled"):
        return "the run is settled"
    why_not = list(settle.get("why_not") or [])
    if why_not != ["files"]:
        return ("settling without files is for a run held back only by returned files that are "
                "not here; this one waits on: " + (", ".join(why_not) or "nothing (it settles by itself)"))
    return None


def adopt_blocker(a: Actor, row: Optional[dict[str, Any]]) -> Optional[str]:
    """Why session *a* may not take this run over now, else None. Only an agent session,
    of the person the run is (its ``dispatched_person``; none recorded: the install's
    owner), on a run that is not a Swarm Run's child (its lead run's owner answers for
    it) and not settled, whose current owner session no longer exists (core/swarm_run
    ``owner_of``; ``attention_authority.session_confirmed``), or that SwarmAI moved to its
    current owner away from this very session (core/swarm_run ``handed_over``: it did not
    move then, and is back)."""
    from core import attention_authority, swarm_run
    if not a.agent:
        return "the person hands a session's runs to a new one with New session in the Swarm Out tab"
    if not a.session:
        return "this command has no session id: run it as one plain command in your Bash tool"
    if not isinstance(row, dict):
        return "the run is not in the list of runs now; try again in a moment"
    if swarm_run.is_child(row):
        return ("this run is a child of Swarm Run " + str(row.get("parent_run"))
                + ": whoever drives that run answers for it; take the lead run over instead")
    if ((row.get("settle") or {}) if isinstance(row.get("settle"), dict) else {}).get("settled"):
        return "the run is settled: there is nothing left to answer for"
    owner = swarm_run.owner_of(row)
    if owner == a.session:
        return "this session already answers for the run"
    back = (swarm_run.handed_over(row.get("dispatch_id")) or {}).get("from") == a.session
    if owner and not back and attention_authority.session_confirmed(owner):
        return ("the session that answers for this run still exists: it gives the commands on it "
                "(the person can open it from history)")
    exists, person = attention_authority.session_person(a.session)
    if not exists:
        return "this session is not in the session table yet; try again after its first turn"
    if run_person(row) != person:
        return "this run is another person's (or whose it is was not known when it was sent): only their own sessions take it over"
    return None


#: the ``dispatched_person`` of a run whose dispatching session could not be read when it
#: was sent: no session matches it, so nobody adopts it (core/swarm_out ``_person_of``)
UNKNOWN_PERSON = "?unknown"


def run_person(row: dict[str, Any]) -> str:
    """The person a run is: its ``dispatched_person``; none recorded is the install's
    owner ("": no session had a user id before the field existed, and the owner's still
    have none)."""
    return str(row.get("dispatched_person") or "")


def adopt(dispatch_id: str, session: str, previous: Optional[str], by: str, why: str) -> None:
    """*session* answers for the run from now on (``swarm_run.set_owner``), kept as one
    ``adopt`` entry of its decision record (who, why, the session it came from), and has
    the files it brought back in its Canvas. The caller checked who may (``adopt_blocker``, ``hand_over``)."""
    from core import swarm_out_record, swarm_run
    if not session or session == "None":
        raise ActorError("no session to hand the run to")
    swarm_run.set_owner(dispatch_id, session, previous, by, swarm_out_record._now())
    swarm_out_record.append_quietly(dispatch_id, by, "adopt", why, session if by == "agent" else None,
                                    "adopt", facts={**swarm_out_record.observed(dispatch_id),
                                                    "from_session": previous})
    from core import hive_files
    hive_files.list_outputs({"dispatch_id": dispatch_id})


#: the reason a hand-over records on each run it moves: the person started a new session
#: in the Swarm Out tab, or closed the tab of the session that answered for the runs
HAND_OVER_WHY = "the person started a new session in the Swarm Out tab"
TAB_CLOSED_WHY = "the person closed the tab of the session that answered for it"
SESSION_DELETED_WHY = "the person deleted the session that answered for it"
#: the reason on a run SwarmAI moved to the Swarm Out session by itself (core/swarm_out_wake)
STALLED_WHY = ("the session that answered for it did nothing through every wake: SwarmAI moved it to "
               "the Swarm Out session")
HAND_OVER_REASONS = {"new_session": HAND_OVER_WHY, "tab_closed": TAB_CLOSED_WHY,
                     "session_deleted": SESSION_DELETED_WHY}


def open_runs_of(session: Optional[str], rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The dispatched runs *session* answers for now (``swarm_run.owner_of``: a Swarm
    Run's child answers to its lead run's owner) that have not settled: what deleting the
    session would leave with no session to land them. A run the person discarded is not
    counted (``abandoned_at``: nothing is left to land; it settles at the next look, which
    a run whose Hive is gone may never get). A run whose settle record cannot be read is
    not counted, as ``hand_over`` cannot move it either (counting it would leave the
    session undeletable for good)."""
    from core import swarm_out_settle, swarm_run
    if not session:
        return []
    out = []
    for r in rows:
        did = r.get("dispatch_id") if isinstance(r, dict) else None
        if not isinstance(did, str) or swarm_run.owner_of(r) != session:
            continue
        try:
            rec = swarm_out_settle.load(did)
        except swarm_out_settle.SettleError:
            continue
        if rec.get("settled") or rec.get("abandoned_at"):
            continue
        out.append(r)
    return out


def hand_over(from_session: Optional[str], to_session: Optional[str],
              rows: list[dict[str, Any]], plans: Optional[list[str]] = None,
              why: str = HAND_OVER_WHY) -> list[str]:
    """The person started a new session in the Swarm Out tab, or closed the tab of a
    session that still answered for runs (*why*, one of ``HAND_OVER_REASONS``): every
    open run the old session answers for (not settled, not a Swarm Run's child) answers
    to the new one, of the same person, and so does every open session plan it answers
    for, whether or not any of its dispatches is still open (a plan whose sent packages
    are all settled may still have packages to send: core/swarm_out_plans.hand_over).
    Returns the dispatch ids moved; the plan ids moved are added to *plans*. Raises
    ActorError on a bad pair."""
    from core import attention_authority, swarm_out_settle, swarm_run
    from core.app_session_id import valid_app_session_id
    if not (valid_app_session_id(from_session) and valid_app_session_id(to_session)) \
            or from_session == to_session:
        raise ActorError("name the old session and the new one")
    exists, person = attention_authority.session_person(str(to_session))
    if not exists:
        raise ActorError("the new session is not in the session table yet")
    _old, old_person = attention_authority.session_person(str(from_session))
    if _old and old_person != person:
        raise ActorError("the two sessions are different people's")
    moved = []
    for r in rows:
        did = r.get("dispatch_id") if isinstance(r, dict) else None
        if not isinstance(did, str) or swarm_run.is_child(r) or swarm_run.owner_of(r) != from_session:
            continue
        if run_person(r) != person:
            continue                         # never across people
        try:
            if swarm_out_settle.load(did).get("settled"):
                continue
        except swarm_out_settle.SettleError:
            continue
        try:
            adopt(did, str(to_session), str(from_session), "person", why)
        except swarm_run.OwnerChanged:
            continue                         # another session took it over meanwhile
        moved.append(did)
    from core import swarm_out_plans
    try:
        got = swarm_out_plans.hand_over(str(from_session), str(to_session), person, by="person")
    except Exception:  # noqa: BLE001 — the runs moved; the plans stay with the old session (logged)
        logging.getLogger(__name__).warning("swarm_out_actor: the old session's plans were not handed over",
                                            exc_info=True)
        got = []
    if plans is not None:
        plans.extend(got)
    return moved


def take_over_stalled(row: dict[str, Any], hub: str, previous: str, rows: list[dict[str, Any]]) -> list[str]:
    """SwarmAI moves *row*'s run from *previous*, which did not move through every wake
    (core/swarm_out_wake decides that), to the Swarm Out session *hub*; the dispatch ids
    moved. When the run is a package of a plan *previous* answers for too, the plan moves
    first (its next packages would otherwise be nobody's to send), then every other
    unsettled run of it that *previous* answers for (among *rows*, the dispatch log), then
    the run itself: a pass cut off in between finds the run where it was and finishes. A
    run another session took over meanwhile stays with that session."""
    from core import swarm_out_plans, swarm_run
    did, pid = str(row["dispatch_id"]), row.get("plan")
    if swarm_run.owner_of(row) != previous:
        return []
    moving = [did]
    if swarm_out_plans.valid_id(pid):
        swarm_out_plans.hand_over(previous, hub, run_person(row), by="product", only=pid)
        if swarm_out_plans.owner(swarm_out_plans.load(pid) or {}) == hub:
            moving[:0] = [str(r["dispatch_id"]) for r in open_runs_of(previous, rows)
                          if r.get("plan") == pid and r["dispatch_id"] != did and not swarm_run.is_child(r)
                          and run_person(r) == run_person(row)]
    moved = []
    for d in moving:
        try:
            adopt(d, hub, previous, "product", STALLED_WHY)
        except swarm_run.OwnerChanged:
            continue
        moved.append(d)
    return moved


def record(dispatch_id: str, a: Actor, command: str, extra: Optional[dict[str, Any]] = None) -> None:
    """Keep one entry for a command, the agent's or the person's, in the run's decision
    record (core/swarm_out_record), with the facts this host sees now; *extra* is what the
    command itself established (a landing's reviewed person-only files)."""
    from core import swarm_out_record
    swarm_out_record.append(dispatch_id, a.by, swarm_out_record.decision_of({"command": command}) or command,
                            a.why, a.session if a.agent else None, command, extra)


#: how much of what was asked a kept answer line holds (the card's text, Hive-written)
MAX_ASKED_CHARS = 400


def record_wait_answer(dispatch_id: str, session: Optional[str], request_id: str,
                       cls: Optional[str], pick: Any, why: str, asked: str = "") -> None:
    """Keep one line for a wait the dispatching agent answered itself (design
    2026-10-31-hive-approvals §2.3 H8): which wait, its class, what was asked, what it
    picked and why. ``host_answers`` reads them back for the run's autonomy tab, so the
    person can see afterwards what the agent decided for them; the run's summary counts
    them as handled by the host, never as the person stepping in."""
    from core import swarm_out_record, swarm_out_settle
    shown = pick if isinstance(pick, str) else json.dumps(pick, ensure_ascii=False)[:400]
    try:
        swarm_out_record.append(dispatch_id, "agent", "answer_wait", why, session, "answer_wait",
                                {"request_id": request_id, "class": cls, "pick": shown,
                                 "asked": str(asked or "")[:MAX_ASKED_CHARS]})
    except swarm_out_settle.SettleError:
        logging.getLogger(__name__).warning("swarm_out_actor: the answer on %s was not kept", dispatch_id)


def host_answers(dispatch_id: str) -> list[dict[str, Any]]:
    """The waits the dispatching agent answered on this run, oldest first: when, the
    wait's class, what was asked, what it picked and why (``record_wait_answer``)."""
    from core import swarm_out_settle
    try:
        rec = swarm_out_settle.load(dispatch_id)
    except swarm_out_settle.SettleError:
        return []
    cmds = rec.get("commands") if isinstance(rec.get("commands"), list) else []
    return [{k: c.get(k) for k in ("at", "request_id", "class", "asked", "pick", "why")}
            for c in cmds if isinstance(c, dict) and c.get("command") == "answer_wait"
            and c.get("by", "agent") == "agent"]


def _counted(cmds: list) -> int:
    return sum(1 for c in cmds if isinstance(c, dict) and c.get("command") == "rerun"
               and c.get("failed") is not True)


def reruns_left(rec: dict[str, Any]) -> int:
    """How many more corrections an agent may send on the run (*rec*: its settle record)."""
    cmds = rec.get("commands") if isinstance(rec.get("commands"), list) else []
    return MAX_AGENT_RERUNS - _counted([c for c in cmds if isinstance(c, dict) and c.get("by", "agent") == "agent"])


def reserve_rerun(dispatch_id: str, a: Actor) -> Optional[str]:
    """Count an agent's re-send before it is sent, under the run's lock, so two at once
    cannot both pass the limit. Returns the entry's time (``release_rerun`` marks it
    failed when the send fails), None for a person. Raises ActorError at the limit."""
    if not a.agent:
        return None
    from core import swarm_out_record, swarm_out_settle
    at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()) + f"#{time.monotonic_ns()}"
    e = swarm_out_record.entry("agent", "rerun", a.why, a.session, "rerun",
                               facts=swarm_out_record.observed(dispatch_id))
    e["at"] = at

    def change(rec: dict[str, Any]):
        cmds = rec.get("commands") if isinstance(rec.get("commands"), list) else []
        if reruns_left(rec) <= 0:
            raise ActorError(f"an agent has re-sent this run {MAX_AGENT_RERUNS} times already: take "
                             "the task over yourself, or discard the run saying why")
        cmds.append(e)
        rec["commands"] = cmds
    try:
        swarm_out_settle._update(dispatch_id, change)
    except swarm_out_settle.SettleError as e:
        raise ActorError(str(e)) from None
    return at


def release_rerun(dispatch_id: str, at: Optional[str]) -> None:
    """The reserved re-send was not sent: it no longer counts."""
    if not at:
        return
    from core import swarm_out_settle

    def change(rec: dict[str, Any]):
        for c in rec.get("commands") or []:
            if isinstance(c, dict) and c.get("at") == at and c.get("command") == "rerun":
                c["failed"] = True
    swarm_out_settle._update(dispatch_id, change)


#: what each ``settle.why_not`` item means for a discard
_LOST = {"code": "commits that came back are not landed or taken back here (return-prepare them first)",
         "files": "files that came back are not placed in the Brain yet",
         "lessons": "the run's lessons are not in yet"}


def _lessons_due() -> str:
    """When a refused discard can be tried again for lessons: a Hive sends a session's
    lessons with its ``closed`` record once it has reviewed the session
    (core/hive_records.seal_end), and that review waits for the session to be quiet
    (core/ingestion/s2_jobs). Without this, a refusal minutes after the run ended reads
    as a run that can never be discarded."""
    from core.ingestion import s2_jobs
    quiet = int(s2_jobs.REVIEW_DELAY.total_seconds() // 60) + 2     # + the idle hook's 120 s
    most = int(s2_jobs.MAX_WAIT.total_seconds() // 3600)
    return (f" (its Hive sends them when it reviews the session, about {quiet} minutes after "
            f"the session's last turn and at most {most} hours later; `watch` reports when "
            "they arrive, then discard again; when an Elastic Workers round ended without "
            "sending them, they stop counting once its machine is past its lifetime)")


def land_blocker(dispatch_id: str) -> Optional[str]:
    """Why an agent may not land this run's commits now, else None: a check the Brain
    declared for the run whose latest run on the result errored (core/swarm_out_results
    ``checks``: the Hive's own exit code). A change whose own check last failed is not
    landed by an agent: it re-runs the task with the failure to fix, or takes it over
    (the person is asked only what the agent cannot handle, never to land). ``pre_existing`` does not refuse: the check failed on the
    commit the run started from too (the Hive ran it there, scripts/task_checks; for a
    correction round, where round 1 started or its equivalent on a rewritten branch,
    core/hive_workspace ``base_clone``), so the
    failure is not the change's; the card still shows it. A check that failed on the
    change and passed on the base, or has no base result, is ``errored`` and refuses.
    ``not_seen`` and ``unknown`` do not refuse: the Host found no
    call that runs the check, which is not "it did not run" (a check run through a script
    is not seen). ``not_affected`` does not refuse: task_checks did not run the check
    because the change touches nothing under the directory it is declared in nor any
    path its repository declares that directory's checks read, decided from git on the Hive (scripts/task_checks ``_not_affected``). A result this host cannot read refuses: the agent does not land what
    it cannot see the checks of; it waits for the next refresh."""
    from core import swarm_out_results
    unknown = ("the run's check results cannot be read on this host now: an agent does not land "
               "without them; try again after the next refresh")
    try:
        kept = swarm_out_results.load(dispatch_id)
    except Exception as exc:  # noqa: BLE001 -- not knowing the checks is not "no check failed"
        logging.getLogger(__name__).warning("swarm_out_actor: result of %s unreadable: %s", dispatch_id, exc)
        return unknown
    res = kept.get("result") if isinstance(kept, dict) else None
    if not isinstance(res, dict):
        return unknown
    checks = res.get("checks")
    failed = [str(c.get("id")) for c in checks or [] if isinstance(c, dict)
              and swarm_out_results.check_status(c.get("status")) == "errored"]
    if not failed:
        return None
    return ("the run's own check errored on its last run (" + ", ".join(failed[:5])
            + "): an agent does not land a change whose check failed; re-run it with the failure "
            "to fix (`swarm_out rerun`) or take it over")


#: the run state reasons of a round that ended on its own machine (core/carriers/agentcore
#: ``state``), as opposed to a Hive that stopped or is gone
ROUND_ENDS = ("idle", "closed", "crashed", "carrier_expired", "carrier_replaced", "released")


def discard_blocker(row: Optional[dict[str, Any]]) -> Optional[str]:
    """Why an agent may not discard this run now, from its ``/runs`` row, else None.
    Discarding removes the run's Hive workspace (``Hive/work/<id>``, ``Outputs/<id>``):
    nothing that exists only there may be lost, and a run still working or waiting is
    not the agent's to end that way."""
    from core.swarm_out_settle import _final
    if not isinstance(row, dict):
        return "the run is not in the list of runs now; try again in a moment"
    from core.carriers.base import rounds_of
    only_round = len(rounds_of(row)) == 1
    if row.get("state_reason") in ("not_started", "start_failed") and only_round:
        return None                    # its Hive never started the session: nothing came back
    if row.get("state") == "stopped" and not row.get("session_id") and only_round \
            and row.get("state_reason") in ROUND_ENDS:
        # an Elastic Workers run whose only round ended (or most likely is gone) with no
        # session ever named: a session that starts binds the order at its first event, and
        # the refresh asks the round about the order while it answers (core/swarm_out
        # ``_find_sessions``) and names it, so none ran there, and nothing that could still
        # come is lost
        return None
    if row.get("state") != "stopped":
        # running, waiting, or unknown: its Hive did not answer the probe, so a turn may be
        # running there (read it with `swarm_out diagnose`)
        return ("the run is still running or waiting, or its Hive is not answering: stop it first, "
                "or wait (`swarm_out diagnose` says why its Hive does not answer)")
    res = row.get("result")
    settle = row.get("settle") if isinstance(row.get("settle"), dict) else {}
    if not _final(res if isinstance(res, dict) else None) \
            and not (settle.get("result_lost") or settle.get("machine_silent")):
        return "its final result is not here yet"
    funnel = row.get("funnel") if isinstance(row.get("funnel"), dict) else {}
    if isinstance(funnel.get("ask"), dict) and funnel["ask"].get("state") == "revert":
        return ("the person asked for a revert: undo what landed and report it with "
                "`swarm_out reverted`; when it cannot match exactly, say so in the session "
                "(the run stays open until its records expire)")
    why_not = [w for w in settle.get("why_not") or []
               if not (w == "lessons" and settle.get("machine_silent"))]     # they went with its machine
    if "code" in why_not and commits_here(str(row.get("dispatch_id") or ""), res):
        why_not.remove("code")       # every returned tip is in refs/hive here: nothing is lost
    taken = [_LOST[w] for w in why_not if w in _LOST and w != "lessons"]   # the agent takes these
    lost = ["; ".join(taken) + ": take them first"] if taken else []
    if "files" in why_not:
        # files that can no longer come: decide the run, then settle it without them
        lost.append("files that cannot come any more: once the run is decided, `settle-without-files` "
                    "pulls once more and settles it without the rest")
    if "lessons" in why_not:
        lost.append(_LOST["lessons"] + _lessons_due())                      # these come by themselves
    return "; ".join(lost) or None


def commits_here(dispatch_id: str, res: Any) -> bool:
    """Every repository that brought commits back has them on this host: the commits the
    run's result names now were taken back (core/hive_return.prepare, ``_taken_back``) and
    its ``refs/hive/<dispatch>/<key>`` ref still names the tip, or taking them back was
    refused after their tip was fetched and the bundle the result names is kept here,
    verifies in the checkout and has its tip there (core/hive_return.kept_here). A
    repository whose commits were never sealed into a bundle, whose bundle never reached
    this host, or whose take-back is of an earlier turn than the result's, has them only
    on the Hive."""
    from core import hive_return
    repos = [r for r in (((res or {}).get("work") or {}).get("repos") or []) if isinstance(r, dict)]
    checked = 0
    for r in repos:
        b = r.get("bundle")
        has_bundle = isinstance(b, dict) and (b.get("available") or b.get("sha256")) and isinstance(r.get("dir"), str)
        if not has_bundle:
            if (r.get("commits_total") or 0) > 0:
                return False
            continue
        if not (_taken_back(dispatch_id, r["dir"]) or hive_return.kept_here(dispatch_id, r["dir"])):
            return False
        checked += 1
    return checked > 0          # nothing to check is not proof the commits are here


def _taken_back(dispatch_id: str, rdir: str) -> bool:
    """The repository's take-back is ``prepared``, ``taken_back`` (a base rewritten here:
    the commits are at its ref all the same, core/hive_return.prepare) or ``landed``, it
    is of the commits the run's kept result names now (core/hive_return ``of_result``: a re-run whose later turn
    sealed new commits that nobody took back is not "here" from the earlier turn's
    take-back), and its ref still names the tip it recorded. The result is the one
    ``prepare`` takes the bundle from (core/swarm_out_results), not the caller's copy, so
    states written before this check count the same way."""
    from core import hive_bundle, hive_return, swarm_out_results
    import subprocess
    try:
        key = hive_bundle.key(rdir)
        st = hive_return.load(dispatch_id, key) or {}
    except hive_return.ReturnError:
        return False
    if st.get("status") not in ("prepared", "taken_back", "landed") or not st.get("repo") or not st.get("ref"):
        return False
    if not hive_return.of_result(st, hive_return.result_head(swarm_out_results.load(dispatch_id), key)):
        return False                 # an earlier turn's commits, or the result names none
    try:
        out = subprocess.run(["git", "-C", str(st["repo"]), "rev-parse", "--verify", "--quiet",  # lifetime: a short local git command; starts no long-lived children
                              f"{st['ref']}^{{commit}}"], capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.SubprocessError):
        return False
    return out.returncode == 0 and out.stdout.strip() == st.get("tip")

