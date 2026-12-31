"""What the agent does next (r6 §2.3, NE-2 pulled forward): one answer in every CLI
response, so a run never needs a separate ``status`` between stages.

- ``next_step(engine, *, previous_stage=None)`` — a dict ``{stage, status, action,
  command, why, blocking, card, card_text?}``. It reads only the logged events (the
  lifecycle fold), the code facts and checks the engine computes, the run's own files
  and the stage cards: nothing the agent reported about itself.

``action`` is one of ``run`` (call ``command``), ``write_artifact`` (write the stage
artifact, then ``command`` with ``--artifact -``), ``fix`` (``blocking`` names the
failed checks; fix, then ``command``), ``dispatch`` (spawn the review handouts),
``wait`` (an expert, the daemon or a person acts next), ``ask_user`` (ask the pending
decision in the response) or ``none`` (the run has ended). ``card_text`` is included
only when the stage changed in this call (the card replaces ``stage-start``).
"""
from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Mapping

from core.run_protocol import checks, findings as fd, lifecycle

logger = logging.getLogger(__name__)

_CARDS = Path(__file__).resolve().parents[2] / "skills" / "s_autonomous-pipeline" / "stages"
_ARTIFACT_STAGES = {"evaluate", "plan"}
# a plan this wide gets the split hint (design 2026-11-01-pipeline-delivery-friction D3)
SPLIT_HINT_FILES = 40
SPLIT_HINT_TOP_DIRS = 3
# a person stopped the run, or its session went away: only a person resumes it
_HUMAN_PAUSES = {"user_stop", "session_lost"}


def _cmd(engine, rest: str) -> str:
    """The command the agent runs next, with this backend's script by ABSOLUTE path:
    the same command packaged and in dev, wherever the agent's cwd is."""
    from core.worktree_write_gate import v1_command
    args = f"{rest} --project {engine.project} --run-id {engine.run_id}".strip()
    command = v1_command(args).replace("  ", " ")
    if (getattr(engine, "contract", None) or {}).get("owner_source") == "run":
        # a run-level owner (standalone T6): the command carries it, nothing else does
        command = f"SWARM_APP_SESSION_ID={engine.owner_session()} {command}"
    return command


def blocking_checks(engine, state: dict[str, Any]) -> list[dict[str, str]]:
    """The checks of the current stage that would fail now, evaluated without
    recording anything (``checks.evaluate`` is pure)."""
    stage, profile = state["stage"], state["profile"]
    variant = lifecycle.document_variant(profile, stage)
    context = engine.check_context()
    out = []
    for spec in checks.stage_checks(profile, stage, variant):
        passed, detail = checks.evaluate(spec.check_id, context)
        if not passed:
            out.append({"check": spec.check_id, "detail": str(detail)[:300]})
    return out


def _reflect_prepared(events: list[dict[str, Any]], state: dict[str, Any]) -> bool:
    """From logged events only: a DELIVER attempt of exactly the RF checks all passed,
    or REFLECT is degraded (the lessons dropped to zero)."""
    if state.get("reflect") == "degraded":
        return True
    rf = sorted(lifecycle.RF_CHECKS)
    for attempt in events:
        if attempt.get("kind") == "stage_attempt" and attempt.get("stage") == "deliver" \
                and sorted(attempt["payload"].get("check_ids") or []) == rf:
            rows = [e for e in events if e.get("kind") == "check" and e["payload"].get(
                "stage_attempt_event_id") == attempt["event_id"]]
            if len(rows) == len(rf) and all(e["payload"].get("passed") for e in rows):
                return True
    return False


def waiting_summary(events: list[dict[str, Any]], waiting: list[dict[str, Any]]) -> str:
    """One line per unanswered handout: its expert, state and reason, and what to do
    (handout-by-file design §3.5). The spawn prompt itself is in ``handouts``."""
    from core.run_protocol import review
    parts = []
    for handout in waiting:
        s = review.handout_status(events, handout)
        part = f"{s['expert_id']}: {s['state']}" + (f" ({s['reason']})" if s["reason"] else "")
        if s["state"] in ("not_spawned", "spawn_rejected", "answer_rejected"):
            part += " - dispatch its spawn_prompt (in handouts) unchanged"
        parts.append(part)
    return "; ".join(parts)


def waiting_handouts(events: list[dict[str, Any]], stage: str) -> list[dict[str, Any]]:
    """handout_status of each latest unanswered handout of *stage* (per expert and round)."""
    from core.run_protocol import review
    latest: dict[tuple[Any, Any], dict[str, Any]] = {}
    for event in events:
        if event.get("kind") == "handout" and event.get("stage") == stage:
            latest[(event["payload"].get("expert_id"), event.get("round"))] = event
    answered = {e["payload"].get("handout_event_id") for e in events if e.get("kind") == "answer"}
    return [review.handout_status(events, h) for h in latest.values()
            if h["event_id"] not in answered]


def _review_action(engine, events: list[dict[str, Any]], state: dict[str, Any],
                   blocking: list[dict[str, str]], dispatched: int | None) -> tuple[str, str, str]:
    # per expert and round, the latest handout (a re-dispatch replaces an earlier one):
    # handout attempts number dispatches, not stage attempts
    latest: dict[tuple[Any, Any], dict[str, Any]] = {}
    for event in events:
        if event.get("kind") == "handout" and event.get("stage") == "review":
            latest[(event["payload"].get("expert_id"), event.get("round"))] = event
    answered = {e["payload"].get("handout_event_id") for e in events if e.get("kind") == "answer"}
    waiting = [h for h in latest.values() if h["event_id"] not in answered]
    if waiting:
        if dispatched:
            return "dispatch", "", \
                f"spawn the {dispatched} handout(s) in this response in one parallel message"
        return "wait", "", (f"{len(waiting)} dispatched expert(s) have not answered yet: "
                            + waiting_summary(events, waiting))
    # an address no R2 will answer, then an R2 line that used a word its finding does
    # not take (design §2.3 points 3 and 7). RV-5 holds the stage for the first; the
    # second is advice (a HIGH it leaves unconfirmed still blocks landing through RV-2)
    from core.run_protocol import review as review_protocol
    uncovered = review_protocol.uncovered_addresses(events)
    if uncovered:
        return "run", _cmd(engine, "review-address --artifact -"), \
            ("addressed without an R2 handout: " + ", ".join(uncovered) + "; review-address "
             "with {\"pass\": <this pass>, \"items\": []} (or your next pass) dispatches "
             "their R2, then spawn it")
    redo = review_protocol.r2_redispatch_targets(events)
    if redo:
        named = "; ".join(f"{expert}: " + ", ".join(f"{cid} said {word}" for cid, word
                                                    in sorted(wrong.items()))
                          for expert, (_answer, wrong) in sorted(redo.items()))
        return "run", _cmd(engine, "review-address --artifact -"), \
            ("re-dispatch R2 once for the lines that used a word not allowed (" + named
             + "): review-address with {\"pass\": <this pass>, \"items\": []} writes the "
             "new R2 handout, then spawn it")
    # an expert whose latest first-round answer could not be read produced no findings:
    # ask it once more, before anything else decides the stage (design 2026-10-31 §3
    # change 2: a passing check set used to end REVIEW over a lost review)
    if review_protocol.unusable_reasks(events):
        return "run", _cmd(engine, "review-start"), \
            "an expert answer could not be read: review-start asks it once more, with " \
            "the parser's reasons"
    if any(row.get("check") == "RV-4" for row in blocking):
        # an edit while a round is still to come (once the review is over RV-4 passes)
        return "fix", _cmd(engine, "review-address --artifact -"), engine._edit_after_review()
    if any(len(hs) >= 2 and (review_protocol.answer_of(events, hs[-1]["event_id"]) or {})
           .get("payload", {}).get("state") not in review_protocol.USABLE_ANSWER
           for hs in review_protocol.first_round_series(
               events, review_protocol.visit_start(events)).values()):
        return "run", _cmd(engine, "stage-complete"), \
            "an expert gave no usable answer twice: the review checks decide the stage"
    if not blocking and (latest or dispatched == 0):
        # every answer is in (or this change needs no expert) and the checks pass. What
        # `findings` says of an open finding and this step read one phase, so they agree
        rows = review_protocol.ReviewOrchestrator(engine.store, engine.run_dir).findings(events)
        still = [row for row in rows if not fd.is_closed(row)
                 and row.get("expert") != fd.GATE0_EXPERT]
        if not still:
            return "run", _cmd(engine, "stage-complete"), "every review check passes"
        if review_protocol.review_phase(events, rows) == "fix":
            return "fix", _cmd(engine, "review-address --artifact -"), \
                ("answer the open findings in this run's one fixing pass (cluster by file "
                 "±10 lines; findings lists how each closes): its R2 is the last review round")
        settled = [row["id"] for row in review_protocol.closure_view(still, events)
                   if row["close_with"].startswith("review-proof")]
        return "run", _cmd(engine, "stage-complete"), \
            (f"{review_protocol.ROUNDS_DONE}: "
             + (f"R2 settled {', '.join(settled)}: close them with review-proof first (their "
                "close_with names the proof; no code changes), then " if settled else "")
             + "complete the stage. The findings still open are "
             "listed in the REPORT; fix the ones that affect use in one pass before TEST's final "
             "checks run, each with its test (its close_with says how)")
    if not latest:
        return "run", _cmd(engine, "review-start"), \
            "start the review: deterministic checks, then the expert handouts (if it " \
            "dispatches none, complete the stage)"
    return "fix", _cmd(engine, "review-address --artifact -"), \
        ("the review checks in blocking do not pass: address the open findings once "
         "(cluster by file ±10 lines); the pass's R2 is the last review round")


_CODE_STAGES = frozenset({"build", "review", "test", "deliver"})
_LEFT_OUT_SHOWN = 20


def next_step(engine, *, previous_stage: str | None = None,
              dispatched: int | None = None) -> dict[str, Any]:
    """*dispatched*: how many handouts the engine just created in this call (review-start
    / review-address), the only fact a review step cannot read back from the events
    (an empty roster records nothing). In a code stage of an active run, the untracked
    files the landing would leave out are named (``left_out``): a run's change is what
    git was told (git_tree.write_tree), so a file a command created (a shell ``mv``'s
    target, a generated file) lands only once it is added. A warning, never a block."""
    out = _next_step(engine, previous_stage=previous_stage, dispatched=dispatched)
    if out.get("status") == "active" and out.get("stage") in _CODE_STAGES:
        _note_left_out(engine, out)
        _note_build_dirs(engine, out)
    return out


def _build_dirs(engine) -> dict[str, dict]:
    """{repo: {"build_dir"} | {"reason"}} the run's build workspace provider recorded
    (core/build_workspace ``run_build_dirs``); {} when none is recorded or it cannot be read."""
    if not hasattr(engine, "run_dir") or not hasattr(engine, "contract"):
        return {}
    try:
        from core import build_workspace
        return build_workspace.run_build_dirs(engine)
    except Exception as exc:  # noqa: BLE001 — information, never the step's failure
        logger.warning("next_step: build dirs of %s not read (%s)", getattr(engine, "run_id", "?"),
                       type(exc).__name__)
        return {}


def _note_build_dirs(engine, out: dict[str, Any]) -> None:
    """Each repository's build dir (design 2026-12-14-build-workspace-provider §4.3), or why
    it has none. A repository without one blocks nothing: a check that needs it is
    reported not run, with that reason; the next command tries ``ensure`` again."""
    dirs = _build_dirs(engine)
    if not dirs:
        return
    out["build_dirs"] = {name: row.get("build_dir") for name, row in sorted(dirs.items())}
    for name, row in sorted(dirs.items()):
        if row.get("build_dir"):
            out["why"] = (out.get("why") or "") + (
                f" {name}'s build directory is {row['build_dir']}: run its builds and checks "
                "there (the build system finds its workspace only from that path).")
        else:
            out["why"] = (out.get("why") or "") + (
                f" {name} has no build directory: {row.get('reason')}. A check that needs one "
                "is reported not run with that reason. A pipeline command tries again (twice "
                "per stage at most); to try now: "
                f'`"$SWARM_BACKEND_BIN" py -m scripts.build_workspace ensure --run '
                f"{engine.run_id} --project {engine.project}`.")


def _placed_checks(engine, checks: list[dict[str, str]]) -> list[dict[str, str]]:
    """*checks* with the repository each runs in (its declared ``repo``, else the run's only
    repository) and, when that repository has a build dir, ``build_dir``: the check then
    runs there and its ``cwd`` is taken from it (design 2026-12-14-build-workspace-provider
    §4.4)."""
    repos = list((getattr(engine, "contract", None) or {}).get("expected_repos") or [])
    dirs = _build_dirs(engine)
    out = []
    for c in checks:
        c = dict(c)
        repo = c.get("repo") or (repos[0] if len(repos) == 1 else None)
        if repo:
            c["repo"] = repo
            bd = (dirs.get(repo) or {}).get("build_dir")
            if bd:
                c["build_dir"] = bd
        out.append(c)
    return out


def _check_text(c: dict[str, str]) -> str:
    where = []
    if c.get("repo"):
        where.append(f"repo {c['repo']}")
    if c.get("build_dir"):
        where.append(f"run in {c['build_dir']}"
                     + (f", cwd {c['cwd']} from there" if c.get("cwd") else ""))
    elif c.get("cwd"):
        where.append(f"cwd {c['cwd']}")
    return f"{c['id']}: `{c['command']}`" + (f" ({'; '.join(where)})" if where else "")


def _note_left_out(engine, out: dict[str, Any]) -> None:
    from core.run_protocol import git_tree
    from core.run_protocol.tree import reserved_dir
    reserved = (reserved_dir(engine.run_id),)
    left: dict[str, list[str]] = {}
    try:
        for name, root in sorted(engine.effective_repos().items()):
            paths = git_tree.untracked_files(root, reserved)
            if paths:
                left[name] = paths
    except Exception as exc:  # noqa: BLE001 -- a hint only; the REPORT lists them at landing
        logger.debug("left-out files not listed: %s", exc)
        return
    if not left:
        return
    out["left_out"] = {name: paths[:_LEFT_OUT_SHOWN] for name, paths in left.items()}
    shown = "; ".join(f"{name}: " + ", ".join(paths[:5]) + (" ..." if len(paths) > 5 else "")
                      for name, paths in left.items())
    out["why"] = (out.get("why") or "") + (
        f" Note: these untracked files are not part of the change and will not land ({shown}); "
        "`git add` the ones that belong to it (a shell `mv` needs `git mv` or `git add` of "
        "the new name).")


def _next_step(engine, *, previous_stage: str | None = None,
               dispatched: int | None = None) -> dict[str, Any]:
    state = engine.projection()
    status, stage = state["status"], state["stage"]
    out: dict[str, Any] = {"stage": stage, "status": status, "action": "none",
                           "command": "", "why": "", "blocking": []}
    # a profile's own card for a stage (``think.research.md``) when it has one
    own = _CARDS / f"{stage}.{engine.contract.get('profile')}.md"
    card = own if own.is_file() else _CARDS / f"{stage}.md"
    if card.is_file():
        out["card"] = str(card)
        if previous_stage is not None and previous_stage != stage and status == "active":
            out["card_text"] = card.read_text(encoding="utf-8")
    if status in lifecycle.TERMINAL:
        out["why"] = f"the run is {status}"
        if status == "completed" and state.get("landing") == "not_landed":
            # the run is over: say so, and the ways back, so nobody edits its worktree
            # (the worktree gate refuses that; a script's writes it cannot see)
            out["why"] = (f"the run is completed without landing ({state.get('reason') or 'see status'}). "
                          "Its worktree is closed: do not edit it (its change is kept, and the "
                          "daemon releases the worktree with a snapshot once this session ends). "
                          "To land it anyway: `run-land --prepare`, then `run-land --request` "
                          "(yours, like a native commit; the REPORT says how it landed). To "
                          "change it, create a new run and apply its change there.")
            out["recover"] = _cmd(engine, "run-land --prepare")
        return out
    if status == "awaiting_human":
        out.update(action="ask_user", why="ask the pending decision exactly as given "
                   "(`decision.ask_user_question`); the answer arrives from the person")
        return out
    if status == "reflecting":
        # a landing's own command ends REFLECT; still reflecting means that command
        # stopped before it finished (standalone §4.6)
        out.update(action="run", command=_cmd(engine, "resume"),
                   why="REFLECT did not finish: resume finishes it")
        return out
    if status == "paused":
        reason = state.get("reason") or "see status"
        if reason in _HUMAN_PAUSES:
            out.update(action="wait", why=f"the run is paused ({reason}): resume it only "
                       "when the person asks you to continue")
        else:
            out.update(action="run", command=_cmd(engine, "resume"),
                       why=f"the run is paused ({reason})")
        return out
    if stage in _ARTIFACT_STAGES:
        if stage == "evaluate":
            gate = engine.gate0_status()
            disposition = gate["disposition"] if gate["required"] else None
            if disposition in {"needs_handout", "needs_round_2"}:
                out.update(action="write_artifact",
                           command=_cmd(engine, "gate0-start --artifact -"),
                           why=("Gate-0 is required for this requirement: pass the same "
                                "requirements artifact on stdin and dispatch the returned "
                                "handout `prompt` unchanged" if disposition == "needs_handout"
                                else "Gate-0's first answer did not clear the frame: start "
                                "its second and last round the same way"))
                return out
        kind = "requirements" if stage == "evaluate" else (
            "design_spec-lite" if lifecycle.caps(state["profile"]).design == "lite"
            else "design_spec")
        out.update(action="write_artifact",
                   command=_cmd(engine, "stage-complete --artifact -"),
                   why=f"write the {stage} artifact the card describes and pass it on stdin "
                       f"(a valid example: `pipeline-v1 template {kind}`)")
        if stage == "plan":
            _note_split_at_evaluate(engine, out)
        return out
    if stage == "deliver":
        if not _reflect_prepared(engine.store.read_events(), state):
            out.update(action="write_artifact",
                       command=_cmd(engine, "reflect-prepare --artifact -"),
                       why=("record the five-part CDF report before landing: delivered "
                            "(Event plus optional architecture Cognition), decisions "
                            "(decision), corrections (correction or pitfall), practices "
                            "(guideline or process), and open_work (todo: work this run "
                            "leaves for later, at most two, each with priority, "
                            "priority_reason and acceptance); every row is a contracts_v2 "
                            "unit with run evidence, and any section may be empty"))
        elif lifecycle.deliver_route(state) == "finish":
            # nothing lands: research (no code) or the not-landed path (two-ends §5)
            out.update(action="run", command=_cmd(engine, "stage-complete"),
                       why=("a research run lands nothing: finish DELIVER (it ends no_code)"
                            if not lifecycle.caps(state["profile"]).lands_code else
                            "the run does not land (" + str(state.get("reason") or "not landed")
                            + "): finish DELIVER; the REPORT says why"))
        else:
            # LG-1 (S6-1): after main moved and the worktree was synced, the TEST report
            # is for the old tree; test the new one before landing again
            context = engine.check_context()
            passed, detail = checks.evaluate("LG-1", context)
            if not passed:
                out.update(action="write_artifact",
                           command=_cmd(engine, "report-tests --artifact -"),
                           why="the code changed since the TEST report (" + str(detail)[:200]
                           + "): run the tests on the current tree and send the report, "
                           "then land")
            else:
                out.update(action="run", command=_cmd(engine,
                                                      'land --message "<commit message>"'),
                           why="land the run")
        if lifecycle.deliver_route(state) != "finish":
            _note_landing_onto(engine, out)
        return out
    blocking = blocking_checks(engine, state)
    out["blocking"] = blocking
    if stage == "review":
        events = engine.store.read_events()
        action, command, why = _review_action(engine, events, state, blocking, dispatched)
        out.update(action=action, command=command, why=why)
        # the findings still open and what closes each: the lines `findings` gives
        from core.run_protocol import review as review_protocol
        rows = review_protocol.ReviewOrchestrator(engine.store, engine.run_dir).findings(events)
        still = [row for row in review_protocol.closure_view(rows, events) if not row["closed"]]
        if still:
            out["findings"] = still
        if action == "wait":
            out["handouts"] = waiting_handouts(events, "review")
        _note_main_overlap(engine, out)
        return out
    if stage in ("build", "test"):
        # S6-1: the agent tests natively and ends the stage with its validation report
        out.update(action="write_artifact",
                   command=_cmd(engine, "stage-complete --artifact -"),
                   why=("write and test the change your own way (run only the tests of what "
                        "you change and of its direct callers; the wider checks run once, in "
                        "TEST), then pass your report on stdin: "
                        '{"reports": [{"repo", "commands": [{"command", "cwd", "result": '
                        '"pass|fail|not_run|pre_existing", "reason"}], "tests_changed", '
                        '"rationale", "mutation"}]}. mutation: take each check the change adds '
                        "(a refusal, a validation, a permission, a lock, a limit) out once with "
                        "scripts/mutation_check and give what it printed; no such check: "
                        'no_mutation with the reason'
                        if stage == "build" else
                        "first fix, in one pass, the findings still open that affect use, each "
                        "with its test (findings lists them). Then run the final verification on "
                        "this tree yourself, and pass the "
                        "report on stdin in the same shape. The run's review is over: from then on "
                        "change code only for a check that fails or a HIGH still open, and prove it "
                        "with a test; the REPORT names every file changed since the review"))
        if stage == "test":
            _note_open_findings(engine, out)
            _note_test_checks(engine, out)
            _note_feature_map(engine, out)
        _note_main_overlap(engine, out)
        if stage == "build" and previous_stage == "plan":
            _note_split(engine, out)
        if stage == "build":
            _note_children(engine, out)
        return out
    if not blocking:
        out.update(action="run", command=_cmd(engine, "stage-complete"),
                   why=f"every {stage} check passes")
    else:
        out.update(action="fix", command=_cmd(engine, "stage-complete"),
                   why=f"{len(blocking)} {stage} check(s) do not pass yet")
    if stage == "think":
        _note_split_at_evaluate(engine, out)
    _note_children(engine, out)        # a research run's THINK fans out too
    return out


def _note_open_findings(engine, out: dict[str, Any]) -> None:
    """At TEST, the findings the review left open, each with how it still closes: the ones
    that affect use are fixed before the final checks run."""
    from core.run_protocol import review as review_protocol
    events = engine.store.read_events()
    rows = [row for row in review_protocol.ReviewOrchestrator(
        engine.store, engine.run_dir).findings(events)
        if fd.push_effect(row) or not (fd.is_closed(row) or row.get("expert") == fd.GATE0_EXPERT)]
    if rows:
        out["findings"] = review_protocol.closure_view(rows, events)


def _note_feature_map(engine, out: dict[str, Any]) -> None:
    """At TEST, name the Feature Map replay for each run repo that has a feature folder
    (design 2026-11-18-feature-map §8). FM-1 reads what this command records, never the
    report row the agent writes for it. Nothing for a run without one."""
    fm_repos = engine.feature_map_repos() if hasattr(engine, "feature_map_repos") else {}
    if not fm_repos:
        return
    command = f'"$SWARM_BACKEND_BIN" py -m scripts.feature_map replay --affected --run {engine.run_id}'
    out["feature_map"] = [{"repo": name, "cwd": root, "command": command}
                          for name, root in sorted(fm_repos.items())]
    out["why"] = (out.get("why") or "") + (
        "; the run's repo has a Feature Map: in its worktree replay the features this change "
        f"reaches with `{command}` before you report (a failed reached walk, and a reached "
        "feature not replayed on this tree, keep TEST red; a walk not run for an environment reason is listed)")


def split_groups(tasks: Any) -> list[list[str]]:
    """The plan's task ids grouped so that no two groups share a file (a task and the
    tasks it depends on stay together): each group could land on its own."""
    rows = [t for t in tasks or () if isinstance(t, Mapping) and isinstance(t.get("id"), str)]
    parent = {t["id"]: t["id"] for t in rows}

    def find(x: str) -> str:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x
    owner: dict[str, str] = {}
    for t in rows:
        files = [t.get("file"), *(t.get("creates_test_files") or ())]
        for f in files:
            if isinstance(f, str) and f:
                if f in owner:
                    parent[find(t["id"])] = find(owner[f])
                else:
                    owner[f] = t["id"]
        for dep in t.get("depends_on") or ():
            if dep in parent:
                parent[find(t["id"])] = find(dep)
    groups: dict[str, list[str]] = {}
    for t in rows:
        groups.setdefault(find(t["id"]), []).append(t["id"])
    return sorted(groups.values(), key=lambda g: (-len(g), g))


def _note_split(engine, out: dict[str, Any]) -> None:
    """PLAN just ended with a wide plan (more than SPLIT_HINT_FILES files across at least
    SPLIT_HINT_TOP_DIRS top-level directories) whose tasks fall into groups sharing no
    file: say so once (D3). A hint, not a check: the run goes on as planned."""
    design = getattr(engine.check_context(), "design", None) or {}
    tasks = design.get("tasks") if isinstance(design, Mapping) else None
    files = {f for t in tasks or () if isinstance(t, Mapping)
             for f in (t.get("file"), *(t.get("creates_test_files") or ()))
             if isinstance(f, str) and f}
    tops = {f.split("/", 1)[0] for f in files}
    if len(files) <= SPLIT_HINT_FILES or len(tops) < SPLIT_HINT_TOP_DIRS:
        return
    groups = split_groups(tasks)
    if len(groups) < 2:
        return
    out["split_hint"] = groups
    out["why"] = (out.get("why") or "") + (
        f" This plan changes {len(files)} files in {len(tops)} top-level directories, and "
        f"its tasks fall into {len(groups)} groups that share no file ({', '.join('+'.join(g[:4]) + ('…' if len(g) > 4 else '') for g in groups[:6])}). "
        "A group that is useful and revertible on its own reviews and lands faster as its "
        "own run: abandon this one and create one run per group; or keep one run and hand "
        "the large groups to the person's Hives as children of this run (the BUILD card's "
        "Swarm Run), so the change still reviews and lands once; or go on as planned.")


def _note_split_at_evaluate(engine, out: dict[str, Any]) -> None:
    """EVALUATE ended with ``split.decision`` separate (``schemas._split``): say it on every
    response of THINK and PLAN until PLAN's design is written, so a missed or compacted
    reply does not lose it. A hint, not a check: the orchestrator decides, and the run
    goes on until it acts."""
    try:
        context = engine.check_context()
    except Exception:  # an unreadable document is EVALUATE's to report, not this hint's
        logger.warning("split advice: requirements unreadable", exc_info=True)
        return
    if getattr(context, "design", None):
        return                            # the design is spent: split_hint's turn
    requirements = getattr(context, "requirements", None) or {}
    split = requirements.get("split") if isinstance(requirements, Mapping) else None
    if not isinstance(split, Mapping) or split.get("decision") != "separate":
        return
    parts = [part for part in split.get("parts") or ()
             if isinstance(part, list) and part and all(isinstance(r, str) for r in part)]
    if len(parts) < 2:
        return
    out["split_advice"] = parts
    out["why"] = (out.get("why") or "") + (
        f". EVALUATE decided this requirement is {len(parts)} separate runs "
        f"({'; '.join('+'.join(p) for p in parts)}): {split.get('reason') or ''}. "
        "Abandon this run now and create one run per part, before any design is spent; "
        "parts that stand on their own are candidates to run on the person's Hives at the "
        "same time (AGENT R1: propose it). Or go on as one run if that decision changed.")


def _note_children(engine, out: dict[str, Any]) -> None:
    """This run's Swarm Run children still open on Hives (design 2026-10-31-swarm-run §5.2,
    §5.5): say how many and how to follow them. Information; it blocks nothing."""
    try:
        from core import swarm_run
        open_ = swarm_run.open_children(engine.run_id)
    except Exception as exc:  # noqa: BLE001 — a note, never the step's failure
        logger.warning("next_step: %s's open children not read (%s)", engine.run_id, type(exc).__name__)
        return
    if not open_:
        return
    wps = [str(r.get("wp")) for r in open_]
    out["children"] = {"open": len(open_), "work_packages": wps}
    out["why"] = (out.get("why") or "") + (
        f" {len(open_)} of this run's children are still open on Hives ({', '.join(wps[:10])}): "
        f"`{_cmd(engine, 'child status')}`. End your turn to wait for them; the run is woken "
        "when one changes.")


def _note_test_checks(engine, out: dict[str, Any]) -> None:
    """TEST's checks: a dispatched task's work order's, run through task_checks on this
    run's worktree (``_work_order``); else the Brain's checks for the run's kind of work
    (design 2026-11-09-project-agent-contract §3.2), listed, never required."""
    brain_checks = engine.brain_checks() if hasattr(engine, "brain_checks") else []
    brain_checks = _placed_checks(engine, brain_checks) if brain_checks else []
    order = _work_order(engine)
    if order is not None:
        # the order's checks are the verification of record, run once on this tree (the
        # task's closing call after the landing reuses each pass while the landed tree
        # is this one, scripts/task_checks)
        work_id, ids = order
        if brain_checks:
            out["brain_checks"] = brain_checks
        out["why"] += (f". This run is work order {work_id}'s: run all its checks in one call, "
                       f'`"$SWARM_BACKEND_BIN" py -m scripts.task_checks run {work_id} {" ".join(ids)} --run '
                       f"{engine.run_id} --detach --wait <seconds>` (--wait a little "
                       "under your Bash call's time limit), on this run's worktree, once, now that the "
                       "work is done, not the suites by hand: they run at the same time, outside your Bash "
                       "call, and while one still runs the call says so (exit 3) and prints the "
                       "`task_checks wait` that waits for them again, until all ended. Give each report "
                       'row its "validation": "<its id>". Call every check: task_checks decides which ones '
                       "the change can affect and records one it cannot as not affected without "
                       "running it (it ran nothing: give it no report row); never pick checks "
                       "yourself")
    elif brain_checks:
        out["brain_checks"] = brain_checks
        out["why"] += (f". The Brain's checks for {engine.brain_mode()}, run the ones this "
                       "change touches: " + "; ".join(_check_text(c) for c in brain_checks)
                       + '. Give a command that runs one "validation": "<its id>"; the REPORT '
                       "lists each check as its result or not run")


def _work_order(engine: Any) -> "tuple[str, list[str]] | None":
    """``(work_id, check ids)`` when a repo of the run is a dispatched work order's clone
    whose checks run by id (core/hive_workspace ``order_for_repo``, scripts/task_checks),
    else None (a local run). Read from the run's contract and the order file only."""
    roots = (getattr(engine, "contract", None) or {}).get("repo_roots")
    workspace = getattr(engine, "workspace", None)
    if not isinstance(roots, Mapping) or workspace is None:
        return None
    from core import hive_workspace
    for root in roots.values():
        # an order that does not read is no order (load: None), so a local run is never refused
        work_id = hive_workspace.order_for_repo(Path(workspace), root)
        if work_id is None:
            continue
        order = hive_workspace.load(Path(workspace), work_id) or {}
        ids = [str(c.get("id")) for c in (order.get("checks") or {}).get("validations") or []
               if isinstance(c, Mapping) and c.get("id")]
        if ids:
            return work_id, ids
    return None


def _note_landing_onto(engine, out: dict[str, Any]) -> None:
    """What the landing rebases each repository onto (design 2026-12-15-build-workspace-
    reclaim-and-land-on-latest §2.2): the latest upstream, fetched once at the run's first
    landing, or the main checkout's HEAD and why (``Engine.landing_onto_notes``).
    Information; it blocks nothing."""
    try:
        notes = engine.landing_onto_notes()
    except Exception as exc:  # noqa: BLE001 — information, never the step's failure
        logger.debug("next_step: landing onto of %s not read (%s)", getattr(engine, "run_id", "?"),
                     type(exc).__name__)
        return
    if not notes:
        return
    out["landing_onto"] = notes
    out["why"] = (out.get("why") or "") + " The landing rebases " + "; ".join(
        f"{name} {text}" for name, text in sorted(notes.items())) + "."


def _note_main_overlap(engine, out: dict[str, Any]) -> None:
    """Main's new commits change files of the run (design 2026-11-01-pipeline-delivery-
    friction N2): say so now, not first at landing. Information; it blocks nothing."""
    overlap = engine.main_overlap()
    if not overlap:
        return
    out["main_overlap"] = overlap
    shown = "; ".join(f"{repo}: {', '.join(paths[:8])}" + (" …" if len(paths) > 8 else "")
                      for repo, paths in sorted(overlap.items()))
    out["why"] = (out.get("why") or "") + (
        f" Main moved since the run's base and its new commits also change the run's "
        f"files ({shown}): the landing rebases onto them, and a conflict resolved to another "
        "change means testing again. Look at those commits now if the run's change "
        "depends on what they changed.")


__all__ = ["blocking_checks", "next_step"]
