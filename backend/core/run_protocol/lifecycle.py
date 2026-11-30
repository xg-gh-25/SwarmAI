"""Event-sourced Pipeline v1 lifecycle projection (v13 §A1, §A3.1).

Public symbols:
- ``fold`` — derive the run projection only from a complete validated event chain.
- ``quality_result`` — deterministic not-landed reason to Quality result.
- ``PROFILE_STAGES`` — exact profile sequences (there is no skipped stage).
- ``PROFILE_CAPS`` / ``caps`` / ``profiles_where`` / ``document_variant`` /
  ``gate0_required`` — what each profile does; the only place profile names are
  compared (design 2026-10-26-pipeline-two-ends §4). ``REMOVED_PROFILES``.
- ``LifecycleError`` — the stream violates the transition table.

A state-changing trigger MUST be followed by its matching ``transition`` event. Callers
cannot pass ``authorized``, ``stage_checks_passed``, attempt counts or RF exemptions.
"""
from __future__ import annotations

import copy
from dataclasses import dataclass
from typing import Any, Mapping, Sequence

from core.run_protocol import events as ev

STATUSES = frozenset({"active", "awaiting_human", "paused", "reflecting",
                      "completed", "abandoned", "failed"})
TERMINAL = frozenset({"completed", "abandoned", "failed"})
LANDINGS = frozenset({"landed", "not_landed", "human_override", "no_code"})
NOT_LANDED_REASONS = frozenset({
    "final_stale", "report_mismatch", "checks_exhausted", "framing_rejected",
    "already_satisfied", "land_conflict", "partial_land",
    # main kept moving past the run's base: BASE_MOVED_CAP landing attempts each failed
    # only because the sync moved the tree (design 2026-10-26-pipeline-review-closure
    # §5.2 point 2)
    "base_kept_moving",
})
QUALITY_BLOCK_REASONS = frozenset({
    "final_stale", "report_mismatch",
    # half a multi-repo change is on main: what landed no longer is the reviewed change
    "partial_land",
    "base_kept_moving",
})
# count caps a run can hit (conformance F18); DISPATCH_CAPS bound model sessions
CAPS = frozenset({"stage_attempt", "land_attempt", "gate0_round", "dispatch",
                  "review_reopen", "base_moved"})
# landing attempts that failed only because main moved (an LG-1 detail starting with
# BASE_MOVED_PREFIX) count apart from the run's own 3, up to this many
BASE_MOVED_CAP = 10
BASE_MOVED_PREFIX = "base_moved:"
# a failed check's cause, as its producer records it (check payload ``cause``): the
# landing guards' outcome is classified by it. A long detail is stored as a blob the
# fold cannot read, so the detail text is never where a cause comes from; an older
# event without ``cause`` is classified by its detail's prefix, which works only when
# the detail stayed inline (``_cause_of``).
CHECK_CAUSES = frozenset({"not_evaluated", "base_moved", "merge_conflict",
                          "conflict_unresolved", "review_reopened", "interrupted"})
# how often TEST may send the run back to REVIEW (S6-2)
REVIEW_REOPEN_CAP = 2
# how often a landing may send the run back to REVIEW because the change at landing is
# not the reviewed one (a conflict resolution, an edit in DELIVER: design 2026-10-31
# §3 change 3). After that, a later conflict resolution lands without another review
# and the REPORT says no review saw it (design 2026-11-01-pipeline-delivery-friction N1).
DELIVER_REOPEN_CAP = 1
DISPATCH_CAPS = frozenset({"dispatch", "gate0_round"})
# stages whose third failed attempt does not end the run: the stage is degraded and the
# run goes on to the next stage, so REVIEW and TEST still judge the change and the
# normal landing guards decide (a PLAN document the schema keeps refusing; any other
# stage still ends the run not_landed with checks_exhausted). Its producer (documents.complete_stage) records the rule on
# each attempt as ``on_exhausted: "continue"``: a log written before the rule has no
# such field and folds as it did.
CONTINUE_ON_EXHAUSTED = frozenset({"plan"})
# the not-landed reasons that ARE a count cap being hit
REASON_CAPS = {"checks_exhausted": "stage_attempt", "land_conflict": "land_attempt",
               "final_stale": "land_attempt", "framing_rejected": "gate0_round",
               "base_kept_moving": "base_moved"}


def cap_already_recorded(chain: Sequence[Mapping[str, Any]], cap: str, stage: str,
                         attempt: int) -> str | None:
    """A ``refuse`` for ``append_new``: this cap is already recorded for this stage
    attempt (one metric per hit cap, however often the refused call repeats)."""
    for event in chain:
        payload = event.get("payload") or {}
        if event.get("kind") == "metric" and payload.get("cap") == cap \
                and event.get("stage") == stage and event.get("attempt") == attempt:
            return "cap already recorded"
    return None


ALREADY_ENDED = "the run already ended or is ending"


def infrastructure_refusal(chain: Sequence[Mapping[str, Any]], authority) -> str | None:
    """Why ``infrastructure_failed`` must not be appended to *chain*: the run is
    terminal, a failure is already recorded, or a transition is still due. Evaluated
    under the run lock by every producer (conformance F11)."""
    state = fold(list(chain), authority, allow_pending_transition=True)
    if state["status"] in TERMINAL or state.get("expected_transition") \
            or any(event.get("kind") == "infrastructure_failed" for event in chain):
        return ALREADY_ENDED
    return None


RF_CHECKS = frozenset({"RF-1", "RF-2", "RF-3", "RF-4"})
LG_CHECKS = frozenset({"LG-1", "LG-3", "LG-4"})
NORMAL_LAND_CHECKS = LG_CHECKS | {"DV-1"}   # RF-1~4 are DELIVER stage checks, not guards
REPORT_ONLY = frozenset({"DV-1"})            # the not-landed path's DELIVER attempt
SKIP_LAND_CHECKS = frozenset({"LG-3", "LG-4"})
LAND_CHECKS = NORMAL_LAND_CHECKS  # public compatibility name for cycle-1 tests
PROFILE_STAGES = {
    "full": ("evaluate", "think", "plan", "build", "review", "test", "deliver", "reflect"),
    "bugfix": ("evaluate", "think", "plan", "build", "review", "test", "deliver", "reflect"),
    "trivial": ("evaluate", "plan", "build", "review", "test", "deliver", "reflect"),
    "direct": ("build", "review", "test", "deliver", "reflect"),   # no PLAN (exec plan v2 N1)
    "research": ("evaluate", "think", "deliver", "reflect"),
}
# profiles that can no longer be chosen, with what to do instead (an old run of one
# reads as this message instead of a crash: its log stays as it is)
REMOVED_PROFILES = {
    "goal": ("the goal profile was removed (2026-10-26): its goal_cycle was BUILD under "
             "another name; a large requirement is one full run whose PLAN lists every part as a task, "
             "and parts that share no files and are useful on their own are separate runs"),
    "docs": ("the docs profile was removed (2026-10-20). Documents outside a code repo "
             "(a workspace knowledge folder) need no run: edit them directly. *.md / *.rst "
             "files in a code repo need no run either (core/doc_paths.py); any "
             "other file: `\"$SWARM_BACKEND_BIN\" pipeline-v1 create --profile direct "
             "--requirement \"<the request>\"`."),
}


@dataclass(frozen=True)
class ProfileCaps:
    """What a profile does, the one place it is defined (design
    docs/design/2026-10-26-pipeline-two-ends.md §4.2). A profile decides how deep the
    front-end documents go and what the run produces; never how code is written."""
    lands_code: bool        # False: a report, no worktree, no landing (research)
    requirements: str       # "full": a REQUIREMENTS document; "words": the user's words only
    design: "str | None"    # DESIGN_SPEC variant: "full" / "lite" / None (no DESIGN_SPEC)
    gate0: str              # "always" / "readings" (two or more readings) / "never"
    triad: bool             # REQUIREMENTS carries current / expected / unchanged (bugfix)
    decisions: bool         # may ask a person (DC-1); direct re-runs as trivial instead
    # the audit says whether a reported test fails on the run's base and passes on the
    # change (validation_report base_result); missing is one line, never a block (bugfix)
    fail_to_pass: bool = False


PROFILE_CAPS: dict[str, ProfileCaps] = {
    "full": ProfileCaps(True, "full", "full", "readings", False, True),
    "bugfix": ProfileCaps(True, "full", "full", "always", True, True, fail_to_pass=True),
    "trivial": ProfileCaps(True, "full", "lite", "never", False, True),
    "direct": ProfileCaps(True, "words", None, "never", False, False),
    "research": ProfileCaps(False, "full", None, "never", False, True),
}
if set(PROFILE_CAPS) != set(PROFILE_STAGES):
    raise RuntimeError("PROFILE_CAPS and PROFILE_STAGES must name the same profiles")


def caps(profile: str) -> ProfileCaps:
    """The capabilities of *profile*; LifecycleError for a removed or unknown one."""
    try:
        return PROFILE_CAPS[profile]
    except KeyError:
        raise LifecycleError(REMOVED_PROFILES.get(profile, f"unknown profile {profile!r}")) from None


def profiles_where(predicate) -> str:
    """The names of the profiles whose caps satisfy *predicate*, space-separated (the
    checks registry's ``profiles`` column)."""
    return " ".join(name for name, value in PROFILE_CAPS.items() if predicate(value))


def document_variant(profile: str, stage: str) -> "str | None":
    """The schema variant a stage's artifact is validated with: EVALUATE / PLAN only."""
    if stage == "plan":
        return caps(profile).design
    if stage == "evaluate":
        return "full"
    return None


def gate0_required(profile: str, readings: Any) -> bool:
    """Gate-0 is dispatched for this EVALUATE artifact's ``understanding.readings``."""
    rule = caps(profile).gate0
    return rule == "always" or (rule == "readings" and isinstance(readings, list)
                                and len(readings) >= 2)


def deliver_route(run: Mapping[str, Any]) -> str:
    """How DELIVER ends, the one rule the commands and ``next`` both read (design
    2026-10-26-pipeline-two-ends §5): ``"finish"`` (stage-complete: the not-landed path,
    or a profile that lands no code) or ``"land"``."""
    if run.get("pending_landing") is not None or not caps(run["profile"]).lands_code:
        return "finish"
    return "land"
IGNORED = frozenset({
    "handout", "spawn", "spawn_rejected", "answer", "answer_rejected",
    "finding_occ", "finding_status",
    "reclassify", "address", "proof", "validation_report", "metric", "turn",
    "integrity",
    "owner_transfer", "render_failed",
    "child_dispatched", "frozen_spec",   # a Swarm Run's record of its children (swarm-run §9)
    "knowledge_recalled",       # what THINK / PLAN were given (run-knowledge §3.6.3)
    "reflect_report",           # the report reflect-prepare recorded (read_reflect_report)
    "feature_checks",           # a repo's Feature Map facts; checks.py (FM-1) reads them
})


class LifecycleError(ValueError):
    """The typed event stream violates the frozen lifecycle table."""


def _commit_sha(value: Any) -> bool:
    return isinstance(value, str) and len(value) == 40 \
        and all(char in "0123456789abcdef" for char in value)


def quality_result(reason: str) -> str:
    if reason not in NOT_LANDED_REASONS:
        raise LifecycleError(f"unknown not_landed reason {reason!r}")
    return "BLOCK" if reason in QUALITY_BLOCK_REASONS else "N/A"


def _initial(event: Mapping[str, Any]) -> dict[str, Any]:
    payload = event["payload"]
    if payload["run_id"] != event["run_id"]:
        raise LifecycleError("run_create payload/envelope run_id mismatch")
    profile = payload["profile"]
    caps(profile)                       # a removed or unknown profile is refused
    cap = payload["decision_cap"]
    if isinstance(cap, bool) or cap < 0:
        raise LifecycleError("decision_cap must be non-negative")
    sequence = PROFILE_STAGES[profile]
    stages = {stage: "pending" for stage in sequence}
    stages[sequence[0]] = "open"
    return {
        "run_id": payload["run_id"], "profile": profile, "status": "active",
        "stage": sequence[0], "stages": stages, "landing": None, "reason": None,
        "reflect": None, "decision_cap": cap, "human_decisions": 0, "host_decisions": 0,
        "pending_decision": None, "pending_landing": None, "agent_after_cap": False,
        "stage_attempts": {}, "attempt_base": {}, "open_attempt": None,
        "last_land_intent": None, "last_report_render": None,
        "land_requests": {}, "auth_grants": {},
        "auth_consumed": {}, "expected_transition": None, "review_reopens": 0,
        "base_moved_failures": 0, "deliver_reopens": 0, "review_reopened_failures": 0,
    }


def _schedule(run: dict[str, Any], trigger: Mapping[str, Any], status: str) -> None:
    if run["expected_transition"] is not None:
        raise LifecycleError("previous state change has no transition event")
    old = run["status"]
    run["status"] = status
    run["expected_transition"] = {
        "from": old, "to": status, "trigger_event_id": trigger["event_id"],
    }


def _transition(run: dict[str, Any], event: Mapping[str, Any]) -> None:
    expected = run.get("expected_transition")
    if expected is None:
        raise LifecycleError("unexpected transition event")
    if event["payload"] != expected:
        raise LifecycleError(f"transition does not match expected {expected}")
    run["expected_transition"] = None


def _open_next(run: dict[str, Any]) -> None:
    sequence = PROFILE_STAGES[run["profile"]]
    index = sequence.index(run["stage"])
    if index + 1 >= len(sequence):
        raise LifecycleError("current stage has no next stage")
    run["stages"][run["stage"]] = "completed"
    run["stage"] = sequence[index + 1]
    run["stages"][run["stage"]] = "open"


def _attempt(run: dict[str, Any], event: Mapping[str, Any]) -> None:
    stage = event["stage"]
    if stage not in (run["stage"], "land"):
        raise LifecycleError("stage_attempt is not for the current stage or land")
    previous = run["open_attempt"]
    if previous is not None:
        complete = set(previous["results"]) == set(previous["check_ids"]) \
            and all(value is True for value in previous["results"].values())
        # A passing land / RF attempt waits for its land event or the next step; a
        # new attempt supersedes it. A passing attempt of another stage whose
        # stage_complete never came (its process stopped in between) is superseded by
        # the next attempt of the same stage and not counted as one of its attempts.
        # Anything else is unfinished (documents.close_interrupted_attempt closes a
        # half-recorded one first).
        if not complete:
            raise LifecycleError("previous stage_attempt is incomplete")
        if previous["stage"] not in ("land", "deliver"):
            if previous["stage"] != stage:
                raise LifecycleError("previous stage_attempt is incomplete")
            run.setdefault("interrupted_attempts", {})[stage] = \
                run.get("interrupted_attempts", {}).get(stage, 0) + 1
    expected = run["stage_attempts"].get(stage, 0) + 1
    if event["attempt"] != expected:
        raise LifecycleError(f"stage_attempt must be sequential ({expected})")
    check_ids = event["payload"]["check_ids"]
    if not isinstance(check_ids, list) or any(
        not isinstance(check, str) or not check for check in check_ids
    ) or len(set(check_ids)) != len(check_ids):
        raise LifecycleError("stage_attempt check_ids must be unique text")
    on_exhausted = event["payload"].get("on_exhausted")
    if on_exhausted is not None and (on_exhausted != "continue"
                                     or stage not in CONTINUE_ON_EXHAUSTED):
        raise LifecycleError("on_exhausted is \"continue\", only for "
                             f"{sorted(CONTINUE_ON_EXHAUSTED)}")
    if "roster_version" in event["payload"] and stage in ("land", "deliver"):
        # land and DELIVER attempts are judged by the fixed sets below, never by a
        # registry roster version
        raise LifecycleError("roster_version is only for stages with a registry roster")
    if stage == "land":
        valid_land_sets = {NORMAL_LAND_CHECKS, LG_CHECKS, SKIP_LAND_CHECKS}
        if frozenset(check_ids) not in valid_land_sets:
            raise LifecycleError("land attempt check_ids are not a valid action guard set")
    elif stage == "deliver":
        ids = frozenset(check_ids)
        report_only = deliver_route(run) == "finish"
        if ids != RF_CHECKS and not (ids == REPORT_ONLY and report_only):
            raise LifecycleError("DELIVER attempts are RF-1~4, or DV-1 on the not-landed path")
    else:
        # judged by the roster of the registry version that recorded the attempt, never
        # today's: a roster change must not strand runs recorded before it (an
        # unstamped attempt predates the stamp: checks.UNSTAMPED_ROSTER_VERSIONS)
        from core.run_protocol import checks as check_registry
        version = event["payload"].get("roster_version")
        try:
            accepted = check_registry.recorded_rosters(run["profile"], stage, version)
        except check_registry.CheckError as exc:
            raise LifecycleError(f"stage_attempt {exc}") from exc
        if frozenset(check_ids) not in accepted:
            shown = " or ".join(str(sorted(ids)) for ids in accepted)
            raise LifecycleError(
                f"stage_attempt check_ids must equal registry roster {shown}"
                + (f" (roster_version {version})" if version is not None else "")
            )
    run["stage_attempts"][stage] = expected
    run["open_attempt"] = {
        "event_id": event["event_id"], "stage": stage, "attempt": expected,
        "check_ids": tuple(check_ids), "results": {}, "details": {}, "causes": {},
        "on_exhausted": on_exhausted,
    }


def _set_pending(run: dict[str, Any], reason: str) -> None:
    """The not-landed outcome is written once: the first cause is the reason."""
    if run.get("pending_landing") is None:
        run["pending_landing"] = {"landing": "not_landed", "reason": reason}
    if run.get("reason") is None:
        run["reason"] = run["pending_landing"]["reason"]


def _failed_stage(run: dict[str, Any], event: Mapping[str, Any], failed: set[str]) -> None:
    attempt = run["open_attempt"]
    stage, number = attempt["stage"], attempt["attempt"]
    run["open_attempt"] = None
    cause = {cid: _cause_of(attempt, cid) for cid in failed}
    # a guard recorded "not evaluated" did not fail on its own: classify by the rest
    evaluated = {cid for cid in failed if cause[cid] not in ("not_evaluated", "interrupted")}
    if not evaluated and any(cause[cid] == "interrupted" for cid in failed):
        # the process that ran this attempt died before it finished; the next operation
        # closed it (engine._close_interrupted_attempt). Nothing failed on its own: it
        # is not one of the stage's attempts and moves nothing
        run.setdefault("interrupted_attempts", {})[stage] = \
            run.get("interrupted_attempts", {}).get(stage, 0) + 1
        if stage == "land":
            run["last_land_intent"], run["last_report_render"] = None, None
        return
    failed = evaluated or failed
    lost = run.get("interrupted_attempts", {}).get(stage, 0)
    if stage == "deliver":
        if failed <= RF_CHECKS and number - lost >= 3 and run.get("reflect") is None:
            run["reflect"] = "degraded"    # lessons drop to zero; DELIVER continues
        return                             # a DV-1 attempt is simply retried
    if stage == "land":
        # the attempt is closed: its intent and render belong to it
        run["last_land_intent"], run["last_report_render"] = None, None
        if failed & {"LG-3", "DV-1"}:
            _set_pending(run, "report_mismatch")
        elif (failed == {"LG-1"} and cause["LG-1"] == "base_moved") or (
                "LG-4" in failed and failed <= {"LG-1", "LG-4"}
                and cause["LG-4"] == "merge_conflict"):
            # failed only because the sync moved the tree (§5.2 point 2), or main moved
            # into a new conflict with the run (N1; one left unresolved is the run's
            # own): counts apart from the run's 3, up to BASE_MOVED_CAP
            run["base_moved_failures"] = run.get("base_moved_failures", 0) + 1
            if not (failed == {"LG-1"} and cause["LG-1"] == "base_moved"):
                run["conflicts_apart"] = run.get("conflicts_apart", 0) + 1
                _pre_n1_exhausted(run, number, lost, cause)
            if run["base_moved_failures"] >= BASE_MOVED_CAP:
                _set_pending(run, "base_kept_moving")
        elif failed <= {"LG-1", "LG-4"} \
                and all(cause[cid] == "review_reopened" for cid in failed) \
                and run.get("deliver_reopens", 0) < DELIVER_REOPEN_CAP:
            # the change differs from the reviewed one and the run goes back to REVIEW
            # (its review_reopen follows): not one of the run's 3 landing failures
            run["review_reopened_failures"] = run.get("review_reopened_failures", 0) + 1
        elif failed & {"LG-1", "LG-4"}:
            if number - run.get("base_moved_failures", 0) \
                    - run.get("review_reopened_failures", 0) - lost >= 3:
                conflict = cause.get("LG-4") in ("merge_conflict", "conflict_unresolved")
                _set_pending(run, "land_conflict" if conflict else "final_stale")
            else:
                _pre_n1_exhausted(run, number, lost, cause)
        return
    if number - run["attempt_base"].get(stage, 0) - lost >= 3:
        if attempt.get("on_exhausted") == "continue":
            # the run goes on (CONTINUE_ON_EXHAUSTED): the stage degraded, the next one
            # open, no not-landed outcome; the audit says the stage was refused
            _open_next(run)
            run["stages"][stage] = "degraded"
            _schedule(run, event, "active")
            return
        run["stages"][run["stage"]] = "degraded"
        _set_pending(run, "checks_exhausted")
        run["stage"] = "deliver"
        run["stages"]["deliver"] = "open"
        _schedule(run, event, "active")


def _pre_n1_exhausted(run: dict[str, Any], number: int, lost: int,
                      cause: Mapping[str, Any]) -> None:
    """How a log written before N1 (b005ee2d5, design 2026-11-01-pipeline-delivery-
    friction) read this landing failure. Its writer counted a new merge conflict as one
    of the run's own three, so at the third it took the not-landed path (land_conflict /
    final_stale) and rendered that REPORT; today's fold counts those conflicts apart and
    has no not-landed outcome there. The first such outcome is kept here, never applied:
    only that REPORT render, which no current writer appends without a not-landed
    outcome (engine.finish_not_landed), adopts it (run_3fe60e51, 2026-11-01)."""
    if run.get("pending_landing") is not None or run.get("pre_n1_pending") is not None:
        return
    apart = run.get("base_moved_failures", 0) - run.get("conflicts_apart", 0) \
        + run.get("review_reopened_failures", 0)
    if number - apart - lost >= 3:
        conflict = cause.get("LG-4") in ("merge_conflict", "conflict_unresolved")
        run["pre_n1_pending"] = "land_conflict" if conflict else "final_stale"


def _cause_of(attempt: Mapping[str, Any], check_id: str) -> str | None:
    """A failed check's cause: the one its event recorded, else (an event written before
    ``cause`` existed) its detail's prefix; a detail moved into a blob has none."""
    recorded = (attempt.get("causes") or {}).get(check_id)
    if recorded:
        return recorded
    detail = (attempt.get("details") or {}).get(check_id, "")
    for prefix, name in (("interrupted", "interrupted"), ("not evaluated", "not_evaluated"),
                         (BASE_MOVED_PREFIX, "base_moved"),
                         ("merge_conflict", "merge_conflict")):
        if detail.startswith(prefix):
            return name
    return None


def _check(run: dict[str, Any], event: Mapping[str, Any]) -> None:
    attempt = run.get("open_attempt")
    if attempt is None or event["payload"]["stage_attempt_event_id"] != attempt["event_id"]:
        raise LifecycleError("check does not belong to the open stage_attempt")
    check_id = event["payload"]["check_id"]
    if check_id not in attempt["check_ids"] or check_id in attempt["results"]:
        raise LifecycleError("check is undeclared or duplicated")
    attempt["results"][check_id] = event["payload"]["passed"]
    attempt["details"][check_id] = str(event["payload"].get("detail") or "")
    if event["payload"].get("cause") in CHECK_CAUSES:
        attempt.setdefault("causes", {})[check_id] = event["payload"]["cause"]
    if len(attempt["results"]) == len(attempt["check_ids"]):
        failed = {cid for cid, passed in attempt["results"].items() if passed is not True}
        if failed:
            _failed_stage(run, event, failed)


def _complete(run: dict[str, Any], event: Mapping[str, Any]) -> None:
    attempt = run.get("open_attempt")
    if attempt is None or event["payload"]["stage_attempt_event_id"] != attempt["event_id"]:
        raise LifecycleError("stage_complete does not reference the open attempt")
    if attempt["stage"] != run["stage"]:
        raise LifecycleError("stage_complete is not for the current stage")
    if set(attempt["results"]) != set(attempt["check_ids"]) or not all(
        value is True for value in attempt["results"].values()
    ):
        raise LifecycleError("stage_complete requires all declared checks to pass")
    stage = run["stage"]
    run["open_attempt"] = None
    if stage == "deliver":
        if frozenset(attempt["check_ids"]) != REPORT_ONLY:
            raise LifecycleError("DELIVER stage_complete is the not-landed path's DV-1 attempt")
        outcome = run.get("pending_landing")
        if not caps(run["profile"]).lands_code and outcome is None:
            outcome = {"landing": "no_code", "reason": None}
        if not outcome or outcome["landing"] not in ("not_landed", "no_code"):
            raise LifecycleError("DELIVER stage_complete is only for not_landed/no_code")
        run["stages"]["deliver"] = "completed"
        run["landing"], run["reason"] = outcome["landing"], outcome.get("reason")
        run["stage"] = "reflect"
        run["stages"]["reflect"] = "open"
        _schedule(run, event, "reflecting")
        return
    _open_next(run)
    _schedule(run, event, "active")


def _review_reopen(run: dict[str, Any], event: Mapping[str, Any]) -> None:
    """TEST changed the code (S6-2), or the change at landing is not the reviewed one
    (DELIVER, design 2026-10-31 §3 change 3): back to REVIEW, which then reviews the
    change since its last reviewed tree. Each visit gets its own stage attempts."""
    if run["status"] != "active" or run["stage"] not in ("test", "deliver") \
            or "review" not in PROFILE_STAGES[run["profile"]] \
            or run.get("open_attempt") is not None \
            or (run["stage"] == "deliver" and run.get("pending_landing") is not None):
        raise LifecycleError("review_reopen is only for an active TEST or a DELIVER that "
                             "can still land, between attempts")
    if run["stage"] == "deliver":
        if run.get("deliver_reopens", 0) >= DELIVER_REOPEN_CAP:
            raise LifecycleError("review_reopen cap reached for DELIVER")
        run["deliver_reopens"] = run.get("deliver_reopens", 0) + 1
        run["stages"]["deliver"] = "pending"
        run["last_land_intent"], run["last_report_render"] = None, None
    else:
        # a doc-only reopen (the engine completes that REVIEW itself, review-closure
        # §5.2 point 1) is not one of the agent's REVIEW_REOPEN_CAP incremental reviews
        doc_only = bool((event.get("payload") or {}).get("doc_paths"))
        if not doc_only and run.get("review_reopens", 0) >= REVIEW_REOPEN_CAP:
            raise LifecycleError("review_reopen cap reached")
        if not doc_only:
            run["review_reopens"] = run.get("review_reopens", 0) + 1
    run["stages"]["test"] = "pending"
    run["stages"]["review"] = "open"
    run["stage"] = "review"
    for stage in ("review", "test"):
        run["attempt_base"][stage] = run["stage_attempts"].get(stage, 0)
        run.setdefault("interrupted_attempts", {})[stage] = 0   # counted from the base
    _schedule(run, event, "active")


def answered(run: Mapping[str, Any]) -> int:
    """How many times the run's wait for a decision was answered from outside: by the
    person or, on a Hive, by the agent that dispatched the run. One budget for both, the
    run's ``decision_cap``: past it the run's own agent decides, with evidence (DC-2)."""
    return int(run.get("human_decisions") or 0) + int(run.get("host_decisions") or 0)


def _decision(run: dict[str, Any], event: Mapping[str, Any]) -> None:
    if run["status"] != "active" or run["stage"] not in ("evaluate", "think", "plan"):
        raise LifecycleError("decision is legal only in active EVALUATE/THINK/PLAN")
    payload = event["payload"]
    if "decided_by" in payload:
        # the agent's choice after the cap (DC-2): legal only at the cap, asks nobody
        if payload["decided_by"] != "agent_after_cap" \
                or answered(run) < run["decision_cap"] \
                or not isinstance(payload.get("option_id"), str) \
                or not isinstance(payload.get("evidence_refs"), list) \
                or not payload["evidence_refs"]:
            raise LifecycleError("an agent-after-cap decision needs the cap reached, an "
                                 "option and evidence refs")
        run["agent_after_cap"] = True
        return
    if answered(run) >= run["decision_cap"]:
        raise LifecycleError("decision cap reached")
    run["pending_decision"] = event["payload"]["request_id"]
    _schedule(run, event, "awaiting_human")


def _human_answer(run: dict[str, Any], event: Mapping[str, Any]) -> None:
    """``human_answer`` (the person) or ``host_answer`` (on a Hive, the agent that
    dispatched the run, design 2026-10-31-hive-approvals §2.4): either ends the wait;
    each is counted on its own, and both count against the one ``decision_cap`` the
    decision was asked under (``answered``; SOUL P5, every model loop has a counted
    budget), so an answer to an asked decision is never refused for the cap."""
    kind = event["kind"]
    if run["status"] != "awaiting_human" \
            or event["payload"]["request_id"] != run["pending_decision"]:
        raise LifecycleError(f"{kind} is not for the current decision")
    if kind == "host_answer":
        run["host_decisions"] = run.get("host_decisions", 0) + 1
    else:
        run["human_decisions"] += 1
    run["pending_decision"] = None
    # attempt numbers only grow (they are part of event identity); the stage cap
    # counts the attempts made since the person answered
    run["attempt_base"][run["stage"]] = run["stage_attempts"].get(run["stage"], 0)
    run.setdefault("interrupted_attempts", {})[run["stage"]] = 0
    _schedule(run, event, "active")


def _pause(run: dict[str, Any], event: Mapping[str, Any]) -> None:
    if run["status"] == "awaiting_human" and event["kind"] in ("session_lost", "user_stop"):
        return  # still waiting for the same human answer; any later session re-asks it
    if run["status"] not in ("active", "awaiting_human"):
        raise LifecycleError(f"{event['kind']} cannot pause {run['status']}")
    run["reason"] = event["kind"]
    _schedule(run, event, "paused")


def _resume(run: dict[str, Any], event: Mapping[str, Any]) -> None:
    if run["status"] != "paused":
        raise LifecycleError("resume requires paused")
    if run["reason"] == "worktree_unavailable" and event["payload"]["worktree_ready"] is not True:
        return
    run["reason"] = None
    _schedule(run, event, "active")


def _land(run: dict[str, Any], event: Mapping[str, Any]) -> None:
    payload, landing = event["payload"], event["payload"]["landing"]
    if landing not in LANDINGS:
        raise LifecycleError("land event has invalid landing")
    if "commits" in payload:
        commits = payload["commits"]
        if not isinstance(commits, dict) or not commits \
                or not all(isinstance(k, str) and k and _commit_sha(v) for k, v in commits.items()) \
                or payload.get("commit") not in commits.values():
            raise LifecycleError("land event's commit map is malformed")
    if "unsettled" in payload:
        names = payload["unsettled"]
        if not isinstance(names, list) or not names \
                or not set(names) <= set(payload.get("commits") or {}) \
                or not all(isinstance(name, str) for name in names):
            raise LifecycleError("land event's unsettled repos are malformed")
    if landing == "landed":
        if run["status"] != "active" or run["stage"] != "deliver":
            raise LifecycleError("normal land requires active DELIVER")
        if run.get("pending_landing") is not None:
            raise LifecycleError("a run on the not-landed path cannot land "
                                 f"({run['pending_landing']['reason']})")
        attempt = run.get("open_attempt")
        if attempt is None or attempt["stage"] != "land" \
                or set(attempt["check_ids"]) != LAND_CHECKS \
                or payload.get("stage_attempt_event_id") != attempt["event_id"] \
                or set(attempt["results"]) != set(attempt["check_ids"]) \
                or not all(value is True for value in attempt["results"].values()):
            raise LifecycleError("normal land requires a complete passing land attempt")
        intent, render = run.get("last_land_intent"), run.get("last_report_render")
        if intent is None or render is None \
                or intent["stage_attempt_event_id"] != attempt["event_id"] \
                or render["stage_attempt_event_id"] != attempt["event_id"] \
                or not _commit_sha(payload.get("commit")):
            raise LifecycleError("normal land requires current land_intent, REPORT render and commit")
        run["open_attempt"] = None
        run["stages"]["deliver"] = "completed"
        run["landing"], run["reason"] = "landed", None
        run["stage"] = "reflect"
        run["stages"]["reflect"] = "open"
        _schedule(run, event, "reflecting")
        return
    if landing == "human_override":
        if not _commit_sha(payload.get("commit")):
            raise LifecycleError("human override requires a landed commit SHA")
        auth_id = payload.get("auth_consumed_event_id")
        grant = run["auth_consumed"].get(auth_id)
        if grant is None or grant.get("action") not in ("land", "land_skip_tests"):
            raise LifecycleError("human override requires a consumed land authorization")
        request = run["land_requests"].get(grant["request_id"])
        expected_guards = LG_CHECKS if grant["action"] == "land" else SKIP_LAND_CHECKS
        if request is None or set(request.get("guard_check_ids") or []) != expected_guards:
            raise LifecycleError("human override authorization lacks action-specific guards")
        allowed = run["status"] in ("active", "paused", "awaiting_human", "abandoned") \
            or (run["status"] == "reflecting" and run.get("landing") == "not_landed") \
            or (run["status"] == "completed" and run.get("landing") == "not_landed")
        if not allowed:
            raise LifecycleError("human override is illegal from this status/landing")
        if run.get("landed_as"):
            raise LifecycleError("the run's change already landed (landed_as): it is not "
                                 "landed again")
        old = run["status"]
        run["landing"], run["reason"] = "human_override", None
        # who authorized the landing: the host's (a Hive run's dispatching agent) is not
        # the person's decision
        auth = run["auth_grants"].get(grant.get("auth_event_id")) or {}
        # who landed it, kept for the readers that see run.json (it has no auth_grants):
        # a person's landing is a rescue (core.run_interventions)
        run["landed_by"] = "host" if auth.get("authorized_by") == "host" else "person"
        if run["landed_by"] == "host":
            run["host_decisions"] = run.get("host_decisions", 0) + 1
        else:
            run["human_decisions"] += 1
        if old == "completed":
            _schedule(run, event, "completed")
        elif old == "reflecting":
            _schedule(run, event, "reflecting")
        else:
            run["stage"] = "reflect"
            run["stages"]["reflect"] = "open"
            _schedule(run, event, "reflecting")
        return
    if landing == "not_landed":
        if run["status"] != "active" or run["stage"] != "deliver" \
                or payload.get("reason") not in NOT_LANDED_REASONS \
                or payload.get("commit") is not None:
            raise LifecycleError("not_landed requires active DELIVER, reason, and no commit")
        run["pending_landing"] = {"landing": "not_landed", "reason": payload["reason"]}
        return
    raise LifecycleError("no_code is derived only by research DELIVER")


def _restore(run: dict[str, Any], event: Mapping[str, Any]) -> None:
    was_completed_not_landed = (
        run["status"] == "completed" and run.get("landing") == "not_landed"
    )
    allowed = run["status"] == "abandoned" or was_completed_not_landed
    if not allowed or event["payload"]["snapshot_exists"] is not True:
        raise LifecycleError("restore requires abandoned/completed(not_landed) and a snapshot")
    if was_completed_not_landed:
        run["stage"] = "deliver"
        run["stages"]["deliver"] = "open"
        run["stages"]["reflect"] = "pending"
        run["landing"] = None
        run["pending_landing"] = None
        run["reflect"] = None
    run["reason"] = None
    _schedule(run, event, "paused")


def _partial_land(run: dict[str, Any], event: Mapping[str, Any]) -> None:
    """Some repos of a landing moved and one could not (§A3.7, conformance K2). The
    event must name what moved and the landing it belongs to: the normal land attempt
    whose guards all passed and whose intent and REPORT render are its own (the run
    then takes the not-landed path), or a person's consumed authorization (record
    only: what happens next is the person's)."""
    payload = event["payload"]
    landed = payload.get("landed")
    if not isinstance(landed, dict) or not landed \
            or not all(isinstance(k, str) and k and _commit_sha(v) for k, v in landed.items()) \
            or not isinstance(payload.get("failed"), str) or payload["failed"] in landed:
        raise LifecycleError("partial_land must name the landed repo commits and the failed repo")
    if "unsettled" in payload and (
            not isinstance(payload["unsettled"], list) or not payload["unsettled"]
            or not set(payload["unsettled"]) <= set(landed)):
        raise LifecycleError("partial_land's unsettled repos must be landed repos")
    attempt_id, auth_id = payload.get("stage_attempt_event_id"), payload.get("auth_consumed_event_id")
    if (attempt_id is None) == (auth_id is None):
        raise LifecycleError("partial_land belongs to exactly one landing")
    if auth_id is not None:
        consumed = run["auth_consumed"].get(auth_id)
        request = (run["land_requests"].get((consumed or {}).get("request_id")) or {}).get("request") \
            if consumed else None
        repos = set(((request or {}).get("bindings") or {}).get("repos") or {})
        if consumed is None or consumed.get("action") not in ("land", "land_skip_tests") \
                or not repos or not set(landed) | {payload["failed"]} <= repos:
            raise LifecycleError("partial_land is not bound to a consumed landing "
                                 "authorization of these repos")
        return
    attempt = run.get("open_attempt")
    intent, render = run.get("last_land_intent"), run.get("last_report_render")
    if run["status"] != "active" or run["stage"] != "deliver" or attempt is None \
            or attempt["stage"] != "land" or attempt["event_id"] != attempt_id \
            or set(attempt["check_ids"]) != LAND_CHECKS \
            or set(attempt["results"]) != LAND_CHECKS \
            or not all(value is True for value in attempt["results"].values()) \
            or intent is None or render is None \
            or intent["stage_attempt_event_id"] != attempt_id \
            or render["stage_attempt_event_id"] != attempt_id:
        raise LifecycleError("partial_land is not bound to a passing land attempt")
    run["open_attempt"] = None
    run["last_land_intent"], run["last_report_render"] = None, None
    _set_pending(run, "partial_land")


def _authorization(run: dict[str, Any], event: Mapping[str, Any]) -> None:
    payload, kind = event["payload"], event["kind"]
    if kind == "land_request":
        request_id = payload["request_id"]
        if request_id in run["land_requests"]:
            raise LifecycleError("land_request id already exists")
        from core.run_protocol import auth as _auth
        request = payload["request"]
        try:
            rebuilt = _auth.make_request(
                request_id=request.get("request_id"), session_id=request.get("session_id"),
                run_id=request.get("run_id"), action=request.get("action"),
                bindings=(request.get("bindings") or {}).get("repos")
                if request.get("action") in ("land", "land_skip_tests")
                else request.get("bindings"), note=request.get("note"))
        except (_auth.AuthorizationError, AttributeError, TypeError) as exc:
            raise LifecycleError(f"land_request carries an invalid request: {exc}") from exc
        if rebuilt != request or request["request_id"] != request_id \
                or request["run_id"] != run["run_id"] or request["action"] != payload["action"] \
                or request["binding_digest"] != payload["binding_digest"]:
            raise LifecycleError("land_request's request does not match its own bindings")
        if payload["action"] in ("land", "land_skip_tests"):
            expected = LG_CHECKS if payload["action"] == "land" else SKIP_LAND_CHECKS
            attempt = run.get("open_attempt")
            if attempt is None or attempt["stage"] != "land" \
                    or set(attempt["check_ids"]) != expected \
                    or set(attempt["results"]) != expected \
                    or not all(value is True for value in attempt["results"].values()) \
                    or payload.get("guard_attempt_event_id") != attempt["event_id"] \
                    or set(payload.get("guard_check_ids") or []) != expected:
                raise LifecycleError("land_request is not bound to its passing action guards")
        run["land_requests"][request_id] = copy.deepcopy(payload)
        return
    if kind == "auth":
        request = run["land_requests"].get(payload["request_id"])
        if request is None or payload["run_id"] != run["run_id"] \
                or payload["action"] != request["action"] \
                or payload["binding_digest"] != request["binding_digest"]:
            raise LifecycleError("auth does not match its land_request")
        run["auth_grants"][event["event_id"]] = copy.deepcopy(payload)
        return
    grant = run["auth_grants"].get(payload["auth_event_id"])
    if grant is None or any(payload[key] != grant[key] for key in (
        "request_id", "session_id", "run_id", "action", "binding_digest"
    )):
        raise LifecycleError("auth_consumed does not match its auth grant")
    if any(row.get("auth_event_id") == payload["auth_event_id"]
           for row in run["auth_consumed"].values()):
        raise LifecycleError("auth grant was already consumed")
    run["auth_consumed"][event["event_id"]] = copy.deepcopy(payload)


def _apply(run: dict[str, Any], event: Mapping[str, Any]) -> None:
    kind = event["kind"]
    if run.get("expected_transition") is not None:
        if kind != "transition":
            raise LifecycleError("state-changing trigger must be followed by transition")
        _transition(run, event)
        return
    if kind == "transition":
        _transition(run, event)
    elif kind in IGNORED:
        return
    elif kind == "stage_attempt":
        stage = event.get("stage")
        human_prepare = stage == "land" and (
            run["status"] in ("paused", "awaiting_human", "abandoned")
            or (run["status"] in ("reflecting", "completed")
                and run.get("landing") == "not_landed")
        )
        if run["status"] != "active" and not human_prepare:
            raise LifecycleError("stage_attempt requires active or run-land eligible state")
        _attempt(run, event)
    elif kind == "check":
        _check(run, event)
    elif kind == "stage_complete":
        if run["status"] != "active":
            raise LifecycleError("stage_complete requires active")
        _complete(run, event)
    elif kind == "decision":
        _decision(run, event)
    elif kind in ("human_answer", "host_answer"):
        _human_answer(run, event)
    elif kind in ("session_lost", "user_stop", "worktree_unavailable"):
        _pause(run, event)
    elif kind == "resume":
        _resume(run, event)
    elif kind == "review_reopen":
        _review_reopen(run, event)
    elif kind == "gate0_exhausted":
        if run["status"] != "active" or run["stage"] != "evaluate" \
                or caps(run["profile"]).gate0 == "never" \
                or event["payload"]["reason"] not in ("framing_rejected", "already_satisfied"):
            raise LifecycleError("gate0_exhausted is illegal here")
        run["stages"]["evaluate"] = "degraded"
        run["stage"] = "deliver"
        run["stages"]["deliver"] = "open"
        _set_pending(run, event["payload"]["reason"])
        _schedule(run, event, "active")
    elif kind == "land_intent":
        attempt = run.get("open_attempt")
        human = bool(event["payload"].get("request_id"))
        eligible = run["status"] in ("active", "paused", "awaiting_human", "abandoned") \
            or (run["status"] in ("reflecting", "completed")
                and run.get("landing") == "not_landed")
        normal_ready = (not human and run["status"] == "active" and run["stage"] == "deliver"
                        and attempt is not None and attempt["stage"] == "land"
                        and run.get("pending_landing") is None
                        and set(attempt["results"]) == {"LG-1"}
                        and all(value is True for value in attempt["results"].values())
                        and event["payload"].get("stage_attempt_event_id") == attempt["event_id"])
        human_ready = (human and eligible and attempt is not None and attempt["stage"] == "land"
                       and (not attempt["results"] or all(
                           value is True for value in attempt["results"].values())))
        if not (normal_ready or human_ready):
            raise LifecycleError("land_intent is not bound to current land attempt or passing LG-1")
        run["last_land_intent"] = {"event_id": event["event_id"],
                                   "stage_attempt_event_id": attempt["event_id"],
                                   "request_id": event["payload"].get("request_id")}
        run["last_report_render"] = None
    elif kind in ("land_request", "auth", "auth_consumed"):
        _authorization(run, event)
    elif kind == "land":
        _land(run, event)
    elif kind == "partial_land":
        _partial_land(run, event)
    elif kind == "abandon":
        if run["status"] in TERMINAL:
            raise LifecycleError("cannot abandon a terminal run")
        run["reason"] = event["payload"]["reason"]
        _schedule(run, event, "abandoned")
    elif kind == "landed_as":
        commits = event["payload"]["commits"]
        if run["status"] != "abandoned" or run.get("landed_as"):
            raise LifecycleError("landed_as is recorded once, on an abandoned run")
        if not commits or not all(_commit_sha(sha) for sha in commits.values()):
            raise LifecycleError("landed_as requires full commit SHAs")
        request_id = event["payload"].get("request_id")
        if request_id is not None:
            # a person's confirmation: its request bound exactly these commits and its
            # one-use authorization was consumed
            request = run["land_requests"].get(request_id) or {}
            bound = ((request.get("request") or {}).get("bindings") or {}).get("commits")
            consumed = any(row.get("request_id") == request_id
                           and row.get("action") == "confirm_landed"
                           for row in run["auth_consumed"].values())
            if request.get("action") != "confirm_landed" or bound != commits or not consumed:
                raise LifecycleError("landed_as by a person needs its consumed confirm_landed "
                                     "authorization for the same commits")
            run["landed_as_request"] = request_id     # confirmed by a person: a rescue
        run["landed_as"] = dict(commits)
    elif kind == "restore":
        if run.get("landed_as"):
            raise LifecycleError("the run's change already landed (landed_as): nothing to "
                                 "restore")
        _restore(run, event)
    elif kind == "render":
        attempt = run.get("open_attempt")
        intent = run.get("last_land_intent")
        if event["payload"]["document"] == "REPORT":
            passed_rf = (attempt is not None and attempt["stage"] == "deliver"
                         and set(attempt["results"]) == set(attempt["check_ids"])
                         and all(value is True for value in attempt["results"].values()))
            terminal_report = (run["status"] == "active" and run["stage"] == "deliver"
                               and (run.get("pending_landing") is not None
                                    or not caps(run["profile"]).lands_code)
                               and (attempt is None or passed_rf) and intent is None)
            if not terminal_report and run.get("pre_n1_pending") is not None \
                    and run["status"] == "active" and run["stage"] == "deliver" \
                    and run.get("pending_landing") is None \
                    and attempt is None and intent is None:
                # a log written before N1: its writer's not-landed REPORT (_pre_n1_exhausted)
                _set_pending(run, run["pre_n1_pending"])
                terminal_report = True
            human = bool(intent and intent.get("request_id"))
            eligible = run["status"] in ("active", "paused", "awaiting_human", "abandoned") \
                or (run["status"] in ("reflecting", "completed")
                    and run.get("landing") == "not_landed")
            if not terminal_report and (attempt is None or attempt["stage"] != "land" or intent is None \
                    or intent["stage_attempt_event_id"] != attempt["event_id"] \
                    or (not human and (run["status"] != "active" or run["stage"] != "deliver")) \
                    or (human and not eligible) \
                    or event.get("stage") != "deliver" \
                    or event.get("attempt") != attempt["attempt"]):
                raise LifecycleError("REPORT render is not bound to current land_intent")
            run["last_report_render"] = {
                "event_id": event["event_id"],
                "stage_attempt_event_id": attempt["event_id"] if attempt else None,
            }
    elif kind == "infrastructure_failed":
        if run["status"] in TERMINAL:
            raise LifecycleError("terminal run cannot fail")
        run["reason"] = event["payload"]["reason"]
        _schedule(run, event, "failed")
    elif kind in ("reflect_complete", "reflect_exhausted"):
        if run["status"] != "reflecting":
            raise LifecycleError("reflect completion requires reflecting")
        degraded = kind == "reflect_exhausted" or run.get("reflect") == "degraded"
        run["stages"]["reflect"] = "degraded" if degraded else "completed"
        run["reflect"] = "degraded" if degraded else "ok"   # degraded is never undone
        _schedule(run, event, "completed")
    elif kind == "run_create":
        raise LifecycleError("run_create must be the first event")
    else:
        raise LifecycleError(f"unhandled lifecycle event {kind}")


def fold(events: list[Mapping[str, Any]], authority: ev.EventAuthority, *,
         allow_pending_transition: bool = False) -> dict[str, Any]:
    """Derive a run projection from a complete validated hash chain."""
    errors = ev.verify_chain(list(events), authority)
    if errors:
        raise LifecycleError(f"invalid event chain: {errors[0]}")
    if not events or events[0]["kind"] != "run_create":
        raise LifecycleError("the first event must be run_create")
    run = _initial(events[0])
    for event in events[1:]:
        if event["run_id"] != run["run_id"]:
            raise LifecycleError("event belongs to another run")
        _apply(run, event)
    if run.get("expected_transition") is not None and not allow_pending_transition:
        raise LifecycleError("stream ends before required transition event")
    return run
