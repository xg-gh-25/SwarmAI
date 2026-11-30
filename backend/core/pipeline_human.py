"""Pipeline v1 human loop, daemon side (docs/design/pipeline-v1-human-loop.md).

Everything a PERSON does to a v1 run lands here, in the daemon process, never in
the agent's CLI: answering a decision, stopping, closing the owner's tab, taking a
run over in another tab.

Public symbols:
- ``load_engine`` — a v1 RunEngine by run id, or None for a missing / pre-v1 run.
- ``owned_runs`` — non-terminal v1 runs a session currently owns.
- ``owner_live`` — whether a session is streaming / waiting for input right now.
- ``record_card_answer`` — record a person's AskUserQuestion pick as ``human_answer``.
- ``answer_from_dashboard`` — record a dashboard decision click (or, with
  ``source="swarm_out"``, a pick a person made on the Host for a Hive's run).
- ``pending_decisions`` — every v1 run waiting on a person's decision (Swarm Out's
  Hive bridge mirrors them to the Host).
- ``continue_prompt`` — the message that hands a run back to its owner session.
- ``on_user_stop`` / ``on_session_lost`` — pause the session's active runs.
- ``end_session_runs`` — abandon every unfinished run a session owns (a Hive releasing
  a Swarm Out task's workspace, core/hive_workspace.release).
- ``record_owner`` — sign a takeover as an ``owner_transfer`` event.

Every function called on the chat path is fail-safe: an error is logged and reported
as "nothing recorded", never raised into a streaming turn. ``pending_decisions`` and
``end_session_runs`` are not on that path and raise instead: their callers must not act
on a run they could not read or end.
"""
from __future__ import annotations

import logging
from pathlib import Path
from typing import TYPE_CHECKING, Any, Optional

if TYPE_CHECKING:
    from core.caller_identity import Caller

logger = logging.getLogger(__name__)

_TERMINAL = frozenset({"completed", "abandoned", "failed"})


def _workspace() -> Path:
    from jobs.paths import SWARMWS
    return Path(SWARMWS)


def load_engine(run_id: str, workspace: Optional[Path] = None):
    """The run's engine from its protected contract, or None (missing / pre-v1).
    *workspace* defaults to SwarmWS (the dashboard router passes its own)."""
    from config import get_app_data_dir
    from core.run_protocol.engine import RunEngine, find_run_dir
    from core.run_protocol.contract import is_v1_run

    data_dir = get_app_data_dir()
    if not is_v1_run(data_dir, run_id):
        return None
    workspace = Path(workspace) if workspace is not None else _workspace()
    run_dir = find_run_dir(workspace, run_id)
    engine = RunEngine.load(data_dir=data_dir, workspace=workspace,
                            project=run_dir.parents[2].name, run_id=run_id)
    if engine.run_dir.resolve() != run_dir.resolve():
        raise ValueError("v1 run workspace identity mismatch")
    return engine


def owned_runs(session_id: str, status: Optional[str] = None) -> list[str]:
    """Run ids of non-terminal v1 runs whose projected owner is *session_id* (and,
    with *status*, whose projected status is that one).

    run.json is only the projection; callers re-check the owner on the engine.
    Reads through core.run_index (a file is parsed again only when it changed);
    blocking: call it off the event loop."""
    if not session_id:
        return []
    from core import run_index
    out = []
    for rf in run_index.runs(_workspace()):
        data = rf.data
        if rf.path.parent.name.startswith("run_") and data.get("session_id") == session_id \
                and data.get("status") not in _TERMINAL and "decision_cap" in data \
                and (status is None or data.get("status") == status):
            out.append(rf.path.parent.name)
    return sorted(out)


def owner_live(session_id: str) -> Optional[bool]:
    """True while the session streams or waits for input; None when unknown."""
    try:
        from core import session_registry
        from core.session_unit import SessionState
        router = session_registry.session_router
        if router is None:
            return None
        unit = router.get_unit(session_id)
        return unit is not None and unit.state in (SessionState.STREAMING,
                                                   SessionState.WAITING_INPUT)
    except Exception:  # noqa: BLE001 — liveness is advisory
        logger.debug("pipeline_human: owner liveness unknown", exc_info=True)
        return None


def _owned_engines(session_id: str):
    for run_id in owned_runs(session_id):
        try:
            engine = load_engine(run_id)
        except Exception:  # noqa: BLE001
            logger.warning("pipeline_human: cannot load run %s", run_id, exc_info=True)
            continue
        if engine is not None and engine.owner_session() == session_id:
            yield engine


def record_required_approval(session_id: str) -> list[str]:
    """A person approved a dangerous command or an external send in this session: each
    v1 run it owns counts one required approval (design §E9.3, D4). A system boundary,
    not an autonomy failure. Never raises: the approval itself already happened."""
    counted = []
    for engine in _owned_engines(session_id):
        try:
            state = engine.projection()
            events = engine.store.read_events()
            attempt = 1 + sum(e.get("kind") == "metric"
                              and e.get("payload", {}).get("name") == "required_approval"
                              for e in events)
            engine.store.append_new(
                writer=engine.authority.writer("hook"), kind="metric",
                at=__import__("core.run_protocol.engine", fromlist=["_now"])._now(),
                stage=str(state.get("stage") or "deliver"), attempt=attempt,
                payload={"name": "required_approval", "value": 1})
            counted.append(engine.run_id)
        except Exception:  # noqa: BLE001 — telemetry never undoes an approval
            logger.warning("pipeline_human: approval of %s not counted", engine.run_id,
                           exc_info=True)
    return counted


def record_card_answer(session_id: str, answers: Any, by: str) -> list[dict[str, str]]:
    """An AskUserQuestion card in *session_id* was answered: record the pick for each
    run this session owns whose pending decision that card asked. *by* is the decision
    record the ask gate read (``ask_question_manager.pop_answered_by``, written by a
    caller-checked function): ``person``, or ``host`` (on a Hive, the agent that
    dispatched the run, recorded as ``host_answer``). Anything else (an unattended
    channel pick, no record) records nothing."""
    from core.run_protocol import decision as decision_protocol
    recorded = []
    if by not in ("person", "host"):
        return recorded
    try:
        for engine in _owned_engines(session_id):
            pending = engine.pending_decision()
            if pending is None:
                continue
            value = engine.decision_value(pending["request_id"])
            option_id = decision_protocol.option_from_answer(value or {}, answers)
            if option_id is None:
                continue
            engine.answer_decision(request_id=pending["request_id"], option_id=option_id, by=by)
            recorded.append({"run_id": engine.run_id, "request_id": pending["request_id"],
                             "option_id": option_id})
            logger.info("pipeline_human: decision %s of %s answered on the chat card: %s",
                        pending["request_id"], engine.run_id, option_id)
    except Exception:  # noqa: BLE001 — never break the answer path
        logger.warning("pipeline_human: recording a card answer failed", exc_info=True)
    return recorded


def answer_from_dashboard(run_id: str, request_id: str, option_id: str,
                          workspace: Optional[Path] = None, *, caller: "Caller") -> dict[str, Any]:
    """The person picks an option for a run's pending decision on the dashboard
    (``POST /api/pipelines/{id}/decision``): *caller* must be the person
    (``caller_identity.require_person`` raises NotThePerson for anyone else, before the
    run is read). Raises on a stale or unknown request."""
    from core import caller_identity
    caller_identity.require_person(caller, "answering a pipeline decision")
    return _answer_off_card(run_id, request_id, option_id, workspace, "dashboard", "person")


def answer_from_host(run_id: str, request_id: str, option_id: str, *, by: str) -> dict[str, Any]:
    """A pick made on the Host for this Hive's run (core/swarm_out_decisions, which reads
    it from the bridge file the Host wrote; no HTTP request): the person's (``by="person"``)
    or the dispatching agent's (``by="host"``)."""
    if by not in ("person", "host"):
        raise ValueError(f"a decision is the person's or the host's, not {by!r}")
    return _answer_off_card(run_id, request_id, option_id, None, "swarm_out", by)


def _answer_off_card(run_id: str, request_id: str, option_id: str,
                     workspace: Optional[Path], source: str, by: str) -> dict[str, Any]:
    engine = load_engine(run_id, workspace)
    if engine is None:
        raise LookupError(run_id)
    result = engine.answer_decision(request_id=request_id, option_id=option_id, by=by)
    logger.info("pipeline_human: decision %s of %s answered on the %s: %s",
                request_id, run_id, source, option_id)
    return {"state": result["state"], "answer": result["answer"],
            "owner_session_id": engine.owner_session()}


def pending_decisions() -> list[dict[str, Any]]:
    """Every non-terminal v1 run waiting on a person's decision, as
    ``{run_id, project, session_id, owner_generation, asked_at, decision}``:
    ``decision`` is ``RunEngine.pending_decision()`` (its question card included),
    ``session_id`` the run's owner now, ``owner_generation`` how many takeovers led to
    that owner, and ``asked_at`` when the decision was recorded. Read from each run's own
    event log, so it holds across a restart and has no expiry.

    All or nothing: a run that cannot be read raises (logged), so a caller never takes a
    run it could not read for one that stopped waiting. Blocking: call it off the event
    loop."""
    from core import run_index
    out = []
    for rf in run_index.runs(_workspace()):
        data = rf.data
        run_id = rf.path.parent.name
        if not run_id.startswith("run_") or data.get("status") != "awaiting_human" \
                or "decision_cap" not in data:
            continue
        try:
            engine = load_engine(run_id)
            if engine is None:
                raise LookupError(f"run {run_id} has no v1 engine")
            pending = engine.pending_decision()
            if pending is None:
                continue
            events = engine.store.read_events()
            asked_at = next((e.get("at") for e in reversed(events)
                             if e.get("kind") == "decision"
                             and (e.get("payload") or {}).get("request_id") == pending["request_id"]),
                            None)
            out.append({"run_id": run_id, "project": engine.project,
                        "session_id": engine.owner_session(),
                        "owner_generation": sum(e.get("kind") == "owner_transfer" for e in events),
                        "asked_at": asked_at, "decision": pending})
        except Exception:
            logger.warning("pipeline_human: cannot read the decision of %s", run_id,
                           exc_info=True)
            raise
    return out


def continue_prompt(run_id: str, project: str) -> str:
    """The prompt put in the owner session to continue a run: it names the real status
    command (core.pipeline_command via worktree_write_gate.v1_command)."""
    from core.worktree_write_gate import v1_command
    status = v1_command(f"status --project {project} --run-id {run_id}")
    return (f"Continue pipeline run {run_id} (project {project}): run `{status}` first, "
            "then carry on from its current stage.")


def _stop(session_id: str, kind: str, reason: str) -> list[str]:
    paused = []
    try:
        for engine in _owned_engines(session_id):
            if engine.record_stop(kind, reason=reason):
                paused.append(engine.run_id)
                logger.info("pipeline_human: %s paused %s", kind, engine.run_id)
    except Exception:  # noqa: BLE001
        logger.warning("pipeline_human: recording %s failed", kind, exc_info=True)
    return paused


def on_user_stop(session_id: str) -> list[str]:
    """The user pressed Stop in *session_id*: pause its active runs."""
    return _stop(session_id, "user_stop", "user pressed Stop")


def on_session_lost(session_id: str) -> list[str]:
    """The owner's tab was closed: pause its active runs."""
    return _stop(session_id, "session_lost", "owner session closed")


def end_session_runs(session_id: str) -> list[str]:
    """Abandon every unfinished v1 run *session_id* owns, with the reason a person's
    Cancel records (``pipeline_metrics.USER_CANCEL_REASON``: whoever answers for the run
    chose to drop it, so it is not a "dropped before it landed" item); the run ids ended.

    For a Hive releasing a Swarm Out task (core/hive_workspace.release): the stop the
    Host sends first pauses only an ACTIVE run, a run waiting on a decision keeps
    waiting, and nothing else would ever end it. It must run while the task's clones
    still exist: abandon saves each run worktree to the ledger and removes it through
    the worktree's main checkout, which is one of those clones.

    Which runs: those whose run.json names *session_id* as its owner, or names none
    (it may be this session's); a run whose run.json names another session is that
    session's and is not read, so a broken run of another session or project never blocks
    this release. For each run read, the engine's owner (``owner_session``) decides. All
    or nothing for those: a run that cannot be read, or cannot be abandoned (its worktree
    could not be saved), raises, so the caller keeps everything it would have removed.
    Blocking: call it off the event loop."""
    from core import pipeline_metrics, run_index
    from core.run_protocol import lifecycle
    if not session_id:
        return []
    ended = []
    for rf in run_index.runs(_workspace()):
        data = rf.data
        run_id = rf.path.parent.name
        if not run_id.startswith("run_") or data.get("status") in _TERMINAL \
                or "decision_cap" not in data:
            continue
        named = data.get("session_id")
        if isinstance(named, str) and named and named != session_id:
            continue                        # another session's run (its projection says so)
        try:
            engine = load_engine(run_id)
            if engine is None:
                raise LookupError(f"run {run_id} has no v1 engine")
            if engine.owner_session() != session_id \
                    or engine.projection()["status"] in lifecycle.TERMINAL:
                continue
            engine.abandon(reason=pipeline_metrics.USER_CANCEL_REASON)
        except Exception:
            logger.warning("pipeline_human: cannot end run %s of session %s", run_id,
                           session_id, exc_info=True)
            raise
        ended.append(run_id)
        logger.info("pipeline_human: ended %s of session %s", run_id, session_id)
    return ended


def record_owner(run_id: str, session_id: str) -> bool:
    """Sign *session_id* as the run's owner (``owner_transfer``) after run_owner_gate
    decided the takeover (the old owner is not streaming). Without this event the
    engine would project the old owner again and keep every human authorization
    bound to it. False when nothing changed or the run has no v1 contract."""
    try:
        engine = load_engine(run_id)
        if engine is None:
            return False
        moved = engine.transfer_owner(session_id, reason="takeover")
        if moved:
            logger.info("pipeline_human: %s now owned by %s", run_id, session_id)
        return moved
    except Exception:  # noqa: BLE001 — the gate re-checks the owner afterwards
        logger.warning("pipeline_human: owner transfer of %s failed", run_id, exc_info=True)
        return False
