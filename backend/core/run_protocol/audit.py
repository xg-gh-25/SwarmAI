"""Five-dimension Pipeline v1 run audit and shared renderers.

Public symbols:
- ``build`` — derive run_audit.json from events, findings, contract and the TEST reports.
- ``render`` — render the same summary as REPORT or completed chat card.
- ``card_rows`` — the card's five rows as data, for the chat's run details.
- ``write`` — atomically persist the machine-readable audit.
"""
from __future__ import annotations

import json
import os
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Mapping, Sequence

from core.run_protocol import trace as trace_protocol
from core.run_protocol.findings import cluster_counts, is_closed, push_effect
from core.run_protocol.unreviewed import UNREVIEWED_METRIC, shown as _shown_change


class AuditError(ValueError):
    """Audit inputs are malformed or internally inconsistent."""




# metric(delivery_untracked): written by the landing (landing.record_untracked); a count
# of files, never a token measurement
UNTRACKED_METRIC = "delivery_untracked"


def _token_metrics(event_rows):
    """(cli measurements, summed expert records, usage_not_available reason, expert
    record count) from the metric events. The main agent's transcript measurement
    (producer cli) already includes every sub-agent, so its LATEST set is the total;
    without one only the experts' own SubagentStop records are known."""
    measured: dict[str, float] = {}
    experts: dict[str, float] = {}
    unavailable: str | None = None
    expert_records = 0
    for event in event_rows:
        if event.get("kind") != "metric" or not isinstance(event.get("payload"), Mapping):
            continue
        name, value = event["payload"].get("name"), event["payload"].get("value")
        if name == "usage_not_available":
            unavailable = event["payload"].get("reason") or "not measured"
            continue
        if not isinstance(name, str) or not isinstance(value, (int, float)) \
                or name in ("required_approval", UNTRACKED_METRIC, UNREVIEWED_METRIC) \
                or name.startswith("cap_exceeded."):
            continue
        if event.get("producer") == "cli":
            measured[name] = value                     # a later measurement replaces
        else:
            experts[name] = experts.get(name, 0) + value
            expert_records += name == "input_tokens"
    return measured, experts, unavailable, expert_records


def token_totals(event_rows) -> "tuple[float | None, float | None]":
    """(input, output) tokens of a run: the latest transcript measurement, else the sum
    of the experts' records, else (None, None). One rule for the audit and the
    dashboard read model."""
    measured, experts, _unavailable, _records = _token_metrics(event_rows)
    source = measured or experts
    return source.get("input_tokens"), source.get("output_tokens")


def _time(value: Any) -> float | None:
    if not isinstance(value, str):
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def _verdict(value: bool, warn: bool = False) -> str:
    return "PASS" if value and not warn else "WARN" if value else "BLOCK"


def _reason(projection: Mapping[str, Any], events: Sequence[Mapping[str, Any]]) -> Any:
    """The run's not-landed reason; a person's run-land that raced (a logged
    partial_land later than every finished landing) is the outcome too, although the
    lifecycle leaves the run's state to the person (conformance K2, review r3)."""
    last_partial = last_finished = -1
    for index, event in enumerate(events):
        if event.get("kind") == "partial_land":
            last_partial = index
        elif event.get("kind") == "land" and (event.get("payload") or {}).get("landing") in (
                "landed", "human_override"):
            last_finished = index
    return "partial_land" if last_partial > last_finished else projection.get("reason")


def _unsettled(events: Sequence[Mapping[str, Any]]) -> list[str]:
    """Shared checkouts the latest landing outcome (a finished land, or a later
    partial_land) left unfinished (K5 review r2/r3)."""
    for event in reversed(list(events)):
        payload = event.get("payload") or {}
        if event.get("kind") == "partial_land" or (
                event.get("kind") == "land"
                and payload.get("landing") in ("landed", "human_override")):
            return [str(name) for name in payload.get("unsettled") or []]
    return []


def _union_seconds(spans: Sequence[tuple[float, float]]) -> float:
    """Length of the union of [start, end] intervals: parallel work counts once."""
    total, last = 0.0, None
    for start, end in sorted(spans):
        if last is None or start > last:
            total += end - start
            last = end
        elif end > last:
            total += end - last
            last = end
    return total


def _critical_path(events: Sequence[Mapping[str, Any]],
                   waits: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Each stage's span, from the event that opened it (run_create, or the previous
    stage_complete) to its own stage_complete (or the landing for the last one).

    - ``seconds``: the wall span; ``active_seconds``: the span minus the human waits
      (decision, auth) inside it;
    - ``dispatch_seconds``: the union of its handout→answer intervals (parallel
      experts count once).
    An end that is not timed makes the span null, not zero."""
    answers = {(row.get("payload") or {}).get("handout_event_id"): _time(row.get("at"))
               for row in events if row.get("kind") == "answer"}
    closed = [(_time(w.get("opened_at")), _time(w.get("closed_at"))) for w in waits]
    closed = [(a, b) for a, b in closed if a is not None and b is not None]
    spans: list[dict[str, Any]] = []
    start = next((row.get("at") for row in events if row.get("kind") == "run_create"), None)
    current: dict[str, Any] = {"attempts": 0, "dispatches": 0}
    dispatch: list[tuple[float, float]] = []

    def close(stage: Any, ended_at: Any) -> None:
        begin, end = _time(start), _time(ended_at)
        seconds = end - begin if begin is not None and end is not None else None
        waited = (_union_seconds([(max(a, begin), min(b, end)) for a, b in closed
                                  if b > begin and a < end])
                  if seconds is not None else None)
        spans.append({"stage": stage, "started_at": start, "ended_at": ended_at,
                      "seconds": round(seconds, 3) if seconds is not None else None,
                      "active_seconds": (round(max(0.0, seconds - waited), 3)
                                         if seconds is not None else None),
                      "dispatch_seconds": round(_union_seconds(dispatch), 3),
                      **current})

    for event in events:
        kind = event.get("kind")
        if kind == "stage_attempt":
            current["attempts"] += 1
        elif kind == "handout":
            current["dispatches"] += 1
            begin, end = _time(event.get("at")), answers.get(event.get("event_id"))
            if begin is not None and end is not None:
                dispatch.append((begin, end))
        if kind in {"stage_complete", "land"}:
            close(event.get("stage") or "deliver", event.get("at"))
            start = event.get("at")
            current = {"attempts": 0, "dispatches": 0}
            dispatch = []
    if any(current.values()):
        spans.append({"stage": "open", "started_at": start, "ended_at": None,
                      "seconds": None, "active_seconds": None,
                      "dispatch_seconds": round(_union_seconds(dispatch), 3),
                      **current})
    return spans


def _experts(events: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """One row per expert dispatch: handout to answer, and the answer's parse state."""
    answers = {(row.get("payload") or {}).get("handout_event_id"): row
               for row in events if row.get("kind") == "answer"}
    answers.pop(None, None)
    rows = []
    for handout in (row for row in events if row.get("kind") == "handout"):
        answer = answers.get(handout.get("event_id"))
        begin = _time(handout.get("at"))
        end = _time(answer.get("at")) if answer else None
        reason = (handout.get("payload") or {}).get("reason")
        rows.append({"expert": (handout.get("payload") or {}).get("expert_id"),
                     "stage": handout.get("stage"), "round": handout.get("round"),
                     # why the roster dispatched it: only when the handout says (an R2,
                     # an incremental review and an older handout do not)
                     **({"reason": reason} if reason else {}),
                     "handout_event_id": handout.get("event_id"),
                     "answer_event_id": answer.get("event_id") if answer else None,
                     "state": (answer.get("payload") or {}).get("state") if answer else None,
                     "seconds": round(end - begin, 3) if begin is not None
                     and end is not None else None})
    return rows


def _commands(test_reports: Mapping[str, Mapping[str, Any]] | None) -> dict[str, list]:
    """repo -> the commands of its TEST report: command, result, reason when given."""
    out: dict[str, list] = {}
    for repo, report in sorted((test_reports or {}).items()):
        if (report or {}).get("unreadable"):
            out[repo] = [{"command": None, "result": "unreadable",
                          "reason": str(report["unreadable"])}]
            continue
        rows = []
        for cmd in (report or {}).get("commands") or []:
            if isinstance(cmd, Mapping):
                rows.append({key: cmd[key] for key in ("command", "result", "reason")
                             if cmd.get(key) is not None})
        out[repo] = rows
    return out


def _answer_sources(event_rows) -> dict[str, int]:
    """Expert answers per ``source``; an answer from before T6 has none and is a host's."""
    out: dict[str, int] = {}
    for event in event_rows:
        if event.get("kind") == "answer":
            source = str((event.get("payload") or {}).get("source") or "host")
            out[source] = out.get(source, 0) + 1
    return out


def _last_passed_lg1(event_rows) -> "str | None":
    """The detail of the LAST passed LG-1: the check of the landing that went through
    (an earlier pass whose commit failed is superseded by it)."""
    found = None
    for event in event_rows:
        payload = event.get("payload") or {}
        if event.get("kind") == "check" and payload.get("check_id") == "LG-1" \
                and payload.get("passed"):
            found = payload.get("detail") if isinstance(payload.get("detail"), str) else ""
    return found


def _marked(event_rows, mark: str) -> "str | None":
    detail = _last_passed_lg1(event_rows) or ""
    return detail[detail.index(mark):] if mark in detail else None


def _tests_carried(event_rows) -> "str | None":
    """The landing's LG-1 carried a TEST report over a main move (E2): its note."""
    from core.run_protocol.checks import CARRIED_MARK
    return _marked(event_rows, CARRIED_MARK)


def _merged_into_carry(open_checks: Mapping[str, Any], carried: "str | None") -> dict[str, Any]:
    """The open checks the Quality cell names. A TEST report carried over a main move is,
    by construction, not on the final code tree, so TS-1's "not on the final code" and the
    carry line say the same thing: the carry line (which says why) is shown, and it keeps
    the WARN (main's commits can still break the run's code without touching its files).
    TS-1 is merged only when that is all it says (every problem a stale tree, none a failed
    command or a missing report) and LG-1 is not open; otherwise it stays."""
    detail = str(open_checks.get("TS-1") or "")
    # TS-1's problems (checks._report_check) are joined with "; ", which also occurs
    # inside a stale-tree problem: tell the kinds apart by their own words
    stale_only = ("report is for tree" in detail and "failed command" not in detail
                  and "validation report" not in detail)
    if carried and stale_only and "LG-1" not in open_checks:
        return {cid: v for cid, v in open_checks.items() if cid != "TS-1"}
    return dict(open_checks)


def _landed_unreviewed(event_rows) -> "str | None":
    """The landing's LG-1 let a change no review saw land: its note. The files with their
    lines are the landing's own record (``select_unreviewed``); a log written before that
    record has only this note."""
    from core.run_protocol.checks import UNREVIEWED_MARK
    return _marked(event_rows, UNREVIEWED_MARK)


def _review_coverage(event_rows) -> list[dict[str, Any]]:
    from core.run_protocol.review import coverage_rows
    return coverage_rows(list(event_rows))


def _doc_paths_not_reviewed(event_rows, unreviewed=None) -> dict[str, list[str]]:
    """repo -> the documents changed after REVIEW: the landing's own list
    (*unreviewed*), and in a log written before 2026-12-28 the paths of every
    review_reopen the engine closed itself (cli only)."""
    out: dict[str, set[str]] = {}
    for row in (unreviewed or {}).get("rows") or ():
        if row.get("doc"):
            out.setdefault(str(row.get("repo")), set()).add(str(row.get("path")))
    for event in event_rows:
        payload = event.get("payload") or {}
        if event.get("kind") == "review_reopen" and event.get("producer", "cli") == "cli" \
                and isinstance(payload.get("doc_paths"), Mapping):
            for repo, paths in payload["doc_paths"].items():
                out.setdefault(str(repo), set()).update(str(p) for p in paths or ())
    return {repo: sorted(paths) for repo, paths in sorted(out.items())}


def _finding_line(row: Mapping[str, Any]) -> dict[str, Any]:
    """A finding as the REPORT's lists and a dispatching agent's result carry it."""
    return {"id": row.get("canonical_id"), **{key: row.get(key) for key in (
        "severity", "kind", "file", "line", "claim", "status", "r2_status", "expert")}}


def _feature_check_lines(feature_checks: Sequence[Mapping[str, Any]]) -> list[str]:
    from core.feature_map.pipeline import report_lines
    return report_lines(feature_checks) if feature_checks else []


def _validation_lines(event_rows, contract: Mapping[str, Any] | None = None) -> list[str]:
    """The REPORT's Tests lines; with the Brain's checks the run recorded, for a profile
    that has TEST (design 2026-11-09-project-agent-contract §3.2)."""
    from core.run_protocol.lifecycle import PROFILE_STAGES
    from core.run_protocol.validation_report import report_lines
    agent = (contract or {}).get("project_agent")
    if not isinstance(agent, Mapping) or "test" not in PROFILE_STAGES.get((contract or {}).get("profile"), ()):
        return report_lines(event_rows)
    return report_lines(event_rows, mode=agent.get("mode"),
                        checks=[c for c in agent.get("checks") or [] if isinstance(c, Mapping)])


def _decisions(design: Mapping[str, Any] | None, requirements: Mapping[str, Any] | None,
               event_rows, answered: Sequence[Mapping[str, Any]] = ()) -> list[dict[str, Any]]:
    """Every judgment the run recorded, one entry each, in the order a reader meets them:
    ``{id, question, choice, reason, source, by}``.

    ``by`` is never taken from a field the agent writes. A REQUIREMENTS clarification or a
    DESIGN_SPEC ``chosen.decisions`` row is credited to ``user`` / ``host`` only when the
    log holds that answer (*answered*, by document and request id); the agent's own choice after the
    decision cap is ``agent_after_cap``; a clarification with no recorded answer is the
    agent's own account (``agent``). The agent's other decisions come from DESIGN_SPEC
    ``decisions`` and the latest validation report per stage and repo (a resubmitted
    report replaces its earlier one). What each says is the author's account: listed,
    not judged."""
    out: list[dict[str, Any]] = []
    recorded = {(row.get("document"), row.get("request_id")): row for row in answered or ()
                if isinstance(row, Mapping) and row.get("request_id")}

    def text(value: Any) -> str | None:
        return value.strip() if isinstance(value, str) and value.strip() else None

    def who(document: str, request_id: Any) -> str:
        row = recorded.get((document, request_id))
        if row is None:
            return "agent"
        if row.get("decided_by") == "agent_after_cap":
            return "agent_after_cap"
        return text(row.get("answered_by")) or "agent"

    def agent(rows: Any, source: str) -> None:
        for row in rows or []:
            if isinstance(row, Mapping):
                out.append({"id": text(row.get("id")), "question": text(row.get("question")),
                            "choice": text(row.get("choice")), "reason": text(row.get("reason")),
                            "source": source, "by": "agent"})
    if isinstance(requirements, Mapping):
        for row in requirements.get("clarifications") or []:
            if isinstance(row, Mapping):
                out.append({"id": text(row.get("qid")), "question": text(row.get("question")),
                            "choice": text(row.get("answer")), "reason": None,
                            "source": "REQUIREMENTS", "by": who("REQUIREMENTS", row.get("qid"))})
    if isinstance(design, Mapping):
        chosen = design.get("chosen")
        for row in (chosen.get("decisions") or []) if isinstance(chosen, Mapping) else []:
            if isinstance(row, Mapping):
                asked = recorded.get(("DESIGN_SPEC", row.get("request_id"))) or {}
                out.append({"id": text(row.get("request_id")),
                            "question": text(asked.get("question")),
                            "choice": text(row.get("choice")), "reason": None,
                            "source": "DESIGN_SPEC", "by": who("DESIGN_SPEC", row.get("request_id"))})
        agent(design.get("decisions"), "DESIGN_SPEC")
    latest: dict[tuple[str, str], Any] = {}
    for event in event_rows:
        if event.get("kind") == "validation_report":
            payload = event.get("payload") or {}
            latest[(str(payload.get("stage")), str(payload.get("repo")))] = payload.get("decisions")
    for (stage, repo), rows in latest.items():
        agent(rows, f"{stage.upper()} report · {repo}")
    return out


def _landing_record(event_rows, metric: str) -> dict[str, Any] | None:
    """The payload of the landing's *metric* event, or None when no landing recorded one.
    Only the landing's own (cli) records count, and once a land event exists, only the
    record of the landing it names (its request_id through auth_consumed, or its
    stage_attempt_event_id): a later prepare or a failed attempt records a list of its
    own. Before landing, the latest record."""
    rows = [event for event in event_rows if event.get("kind") == "metric"
            and event.get("producer") == "cli"
            and (event.get("payload") or {}).get("name") == metric]
    if not rows:
        return None
    chosen = rows[-1]
    lands = [event.get("payload") or {} for event in event_rows if event.get("kind") == "land"]
    if lands:
        key = lands[-1].get("stage_attempt_event_id")
        consumed_id = lands[-1].get("auth_consumed_event_id")
        if consumed_id:
            key = next(((event.get("payload") or {}).get("request_id")
                        for event in event_rows if event.get("kind") == "auth_consumed"
                        and event.get("event_id") == consumed_id), None)
        chosen = next((row for row in reversed(rows)
                       if (row.get("payload") or {}).get("landing") == key), chosen)
    return chosen.get("payload") or {}


def select_unreviewed(event_rows, read_blob) -> dict[str, Any] | None:
    """``{rows, reason}``: every file changed after the last reviewed tree, as the landing
    recorded it (``core.run_protocol.unreviewed``), or None when no landing did."""
    payload = _landing_record(event_rows, UNREVIEWED_METRIC)
    if payload is None:
        return None
    reason, raw = payload.get("reason"), None
    try:
        raw = json.loads(read_blob(payload["files_blob"]).decode("utf-8")).get("rows")
    except (OSError, ValueError, AttributeError, KeyError) as exc:
        reason = reason or f"the recorded list could not be read: {type(exc).__name__}"
    return {"rows": [dict(row) for row in raw or () if isinstance(row, Mapping)],
            "reason": reason}


def select_untracked(event_rows, read_blob) -> dict[str, Any] | None:
    """``{files: repo -> paths, reason}`` of the landing's metric(delivery_untracked)
    (``_landing_record``), or None when no landing recorded one. The list is read from its
    blob (*read_blob*: digest -> bytes), never from the worktree, which is gone by the
    COMPLETED rebuild."""
    payload = _landing_record(event_rows, UNTRACKED_METRIC)
    if payload is None:
        return None
    reason = payload.get("reason")
    raw: Any = {}
    if payload.get("files_blob"):
        try:
            raw = json.loads(read_blob(payload["files_blob"]).decode("utf-8")).get("files") or {}
        except (OSError, ValueError, AttributeError) as exc:
            raw, reason = {}, f"the recorded list could not be read: {type(exc).__name__}"
    files = {str(repo): sorted(str(p) for p in paths)
             for repo, paths in sorted((raw if isinstance(raw, Mapping) else {}).items())
             if isinstance(paths, list) and paths}
    return {"files": files, "reason": reason}


UNTRACKED_SHOWN = 20     # per repo in REPORT; run_audit.json keeps every path


def _reports_reviewed(event_rows) -> bool:
    from core.run_protocol.validation_report import reports_reviewed
    return reports_reviewed(event_rows)


def active_seconds(event_rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """The run's time from its events: ``wall`` (first to last timed event, None with
    fewer than two), ``waiting`` (open decisions and approvals), ``waits`` and
    ``active`` (wall minus waiting). One rule for the audit and the per-install
    baselines (design 2026-10-26-pipeline-review-closure §6.2)."""
    event_rows = list(event_rows)
    event_times = [value for value in (_time(row.get("at")) for row in event_rows)
                   if value is not None]
    # too few timed events: the time is unknown (null), not zero (§E9.2)
    wall = max(event_times) - min(event_times) if len(event_times) >= 2 else None
    waiting = 0.0
    waits: list[dict[str, Any]] = []
    opens: dict[tuple[str, str], tuple[float, Any]] = {}
    for event in event_rows:
        when = _time(event.get("at"))
        if when is None:
            continue
        if event.get("kind") in {"decision", "land_request"}:
            opens[("decision" if event["kind"] == "decision" else "auth",
                   event["payload"]["request_id"])] = (when, event.get("at"))
        elif event.get("kind") in {"human_answer", "host_answer", "auth"}:
            key = ("decision" if event["kind"] in ("human_answer", "host_answer") else "auth",
                   event["payload"]["request_id"])
            if key in opens:
                opened, opened_at = opens.pop(key)
                waiting += max(0.0, when - opened)
                waits.append({"kind": key[0], "request_id": key[1], "opened_at": opened_at,
                              "closed_at": event.get("at"),
                              "seconds": round(max(0.0, when - opened), 3)})
    waits += [{"kind": kind, "request_id": request_id, "opened_at": opened_at,
               "closed_at": None, "seconds": None}
              for (kind, request_id), (_, opened_at) in opens.items()]
    active = max(0.0, wall - waiting) if wall is not None else None
    return {"wall": wall, "waiting": waiting, "waits": waits, "active": active}


def build(*, run_id: str, projection: Mapping[str, Any], events: Sequence[Mapping[str, Any]],
          findings: Sequence[Mapping[str, Any]],
          contract: Mapping[str, Any], open_checks: Mapping[str, Any], audit_through: str,
          commits: Mapping[str, str] | None = None,
          repos_isolated: int | None = None,
          retained: Sequence[Mapping[str, Any]] = (),
          manual: Mapping[str, Any] | None = None,
          title: str | None = None,
          design: Mapping[str, Any] | None = None,
          test_reports: Mapping[str, Mapping[str, Any]] | None = None,
          lessons: Sequence[Mapping[str, Any]] = (),
          knowledge: Mapping[str, Any] | None = None,
          untracked: Mapping[str, Any] | None = None,
          unreviewed: Mapping[str, Any] | None = None,
          children: Sequence[Mapping[str, Any]] = (),
          requirements: Mapping[str, Any] | None = None,
          answered: Sequence[Mapping[str, Any]] = (),
          feature_checks: Sequence[Mapping[str, Any]] = (),
          observed_checks: Mapping[str, str] | None = None) -> dict[str, Any]:
    """*test_reports*: repo -> the latest TEST validation report (its commands are
    listed, never re-judged); *lessons*: the processed REFLECT lessons (those kept in
    the run because their project has no DDD are listed in the REPORT); *open_checks*:
    check id -> detail of each audit-effect check that does not pass (one line in the
    Quality cell; no push verdict, XG 2026-10-26); *knowledge*: ``{status, entries,
    cited}`` of the run's knowledge.md (run-knowledge §3.5), None for a run created
    before it -- REPORT gets one line, never the recalled text; *untracked*: the
    landing's untracked files from ``select_untracked`` (REPORT lists them; no verdict
    reads them); *unreviewed*: what changed after the last reviewed tree, from
    ``select_unreviewed`` (REPORT lists every file with its lines; a WARN, never a block); *children*: a Swarm Run's children and what the lead run did with each
    (core/swarm_run.child_report; listed, never judged); *requirements*: the REQUIREMENTS
    document (its analysis and answered clarifications), None for a run without one;
    *answered*: the run's recorded answers to its decision requests (the engine's
    ``_answered_decisions``, each with the ``document`` it was asked for), the only
    source that credits a decision to a person.
    ``details.decisions`` / ``considered`` / ``analysis`` are the run's evidence for its
    reviewer (``_decisions``): listed in the REPORT, never judged."""
    if audit_through not in {"DELIVER", "COMPLETED"}:
        raise AuditError("audit_through must be DELIVER or COMPLETED")
    if projection.get("run_id") != run_id or contract.get("run_id") != run_id:
        raise AuditError("audit inputs belong to another run")
    event_rows = list(events)
    timing = active_seconds(event_rows)
    wall, waiting, waits, active = (timing["wall"], timing["waiting"], timing["waits"],
                                    timing["active"])
    budget_seconds = contract.get("budget_seconds")
    speed_complete = isinstance(budget_seconds, (int, float)) and budget_seconds > 0
    # a count cap that was hit is unbounded / non-converging work: BLOCK without any
    # baseline (v13 E4/E5, conformance F18); a dispatch cap is a Token BLOCK too
    caps_hit = sorted({str(event["payload"].get("cap")) for event in event_rows
                       if event.get("kind") == "metric"
                       and str(event.get("payload", {}).get("name", "")).startswith("cap_exceeded.")})
    # cap hit → BLOCK; the time incomplete → WARN; no reference line yet → N/A (not a
    # WARN on every run of a new install); else against the line (review-closure §6.2)
    speed = {"verdict": ("BLOCK" if caps_hit else "WARN" if active is None
                         else "N/A" if not speed_complete
                         else "PASS" if active <= budget_seconds else "WARN"),
             "baseline_runs": contract.get("baseline_runs"),
             "caps_exceeded": caps_hit,
             "wall_seconds": round(wall, 3) if wall is not None else None,
             "active_seconds": round(active, 3) if active is not None else None,
             "budget_seconds": budget_seconds if speed_complete else None,
             "waiting_seconds": round(waiting, 3)}

    expected = list(contract.get("expected_repos") or [])
    contamination = sum(1 for event in event_rows if event.get("kind") == "integrity"
                        and str(event.get("payload", {}).get("conflict_type", "")).startswith("cross_run"))
    # measured by the engine (repos really worked in a run worktree), else unknown;
    # fewer (or unknown) worktrees than repos: not proven
    isolated_count = repos_isolated
    isolated = repos_isolated == len(expected)
    isolation = {"verdict": "BLOCK" if contamination else "PASS" if isolated else "WARN",
                 "mode": contract.get("mode"), "repos_isolated": isolated_count,
                 "repos_total": len(expected), "contamination_count": contamination}

    # S6-1: one TEST report per repo, counted as verified when it reports passing
    # commands and no failed one (the agent's own report; review judges its content)
    from core.run_protocol.validation_report import latest as _latest_reports
    test_events = _latest_reports(event_rows, "test")
    required = len(expected)
    passed = sum(1 for name in expected
                 if (test_events.get(name) or {}).get("payload", {}).get("n_pass", 0) > 0
                 and not test_events[name]["payload"].get("n_fail"))
    # commands the agent says it did not run (its reason, not checked): never a PASS
    # (design 2026-10-26-pipeline-review-closure §4.3); a fail still blocks TEST / LG-1
    not_run = sum(int((test_events.get(name) or {}).get("payload", {}).get("n_not_run") or 0)
                  for name in expected)
    # red at the run's base too, by the agent's report (D6): not a pass, not the run's
    red_at_base = sum(int((test_events.get(name) or {}).get("payload", {})
                          .get("n_pre_existing") or 0) for name in expected)
    # the landing kept a TEST report across a main move, or let an unreviewed
    # difference land (E2 / N1): said in the Quality cell, never a PASS
    carried = _tests_carried(event_rows)
    changed_after = [row for row in (unreviewed or {}).get("rows") or () if not row.get("doc")]
    # a HIGH its test alone closed, once no review round was left: said, never a PASS
    late = sum(bool(row.get("after_rounds")) for row in findings)
    not_reviewed = bool(_landed_unreviewed(event_rows) or changed_after
                        or (unreviewed or {}).get("reason"))
    shown = _merged_into_carry(open_checks, carried)
    # findings are counted by cluster (findings.cluster_counts: one file, within 10 lines,
    # across experts), so two experts reporting one problem count once; a cluster is
    # closed when every finding in it is (findings.is_closed, the closure table: a finding
    # closed by a reported test counts only once R2 judged the test ADEQUATE, a
    # reviewed-only HIGH never); confirmed: the closed clusters a test R2 judged ADEQUATE
    # closed, in the same unit
    counted = cluster_counts(findings)
    closed, total, confirmed = counted["closed"], counted["total"], counted["confirmed"]
    # a behavior / contract fix proven without a mutation check: the agent's reason,
    # one line each (the proof was recorded; nothing is refused for it)
    no_mutation = [f"{row['canonical_id']}: no mutation check ({_text(row['no_mutation'], 160)})"
                   for row in findings if row.get("no_mutation")]
    # a bugfix run says whether a test fails on the base and passes on the change
    # (validation_report base_result); missing is one line, never a block
    from core.run_protocol.validation_report import fail_to_pass as _fail_to_pass
    from core.run_protocol.lifecycle import LifecycleError, caps as _profile_caps
    try:
        bugfix = _profile_caps(str(projection.get("profile") or contract.get("profile")
                                   or "")).fail_to_pass
    except LifecycleError:
        bugfix = False                  # an unknown or removed profile: nothing to say
    fail_to_pass = _fail_to_pass(event_rows) if bugfix else None
    no_fail_to_pass = bugfix and not fail_to_pass
    # whether a test fails without the checks a code change adds: said by its reports, a
    # line when not, never a block
    from core.run_protocol.validation_report import mutation_lines as _mutation_lines
    new_checks = _mutation_lines(event_rows)
    # a PLAN the schema refused until its attempts ran out: the run had no DESIGN_SPEC;
    # one line in the Quality cell, never a block
    refused = ([PLAN_REFUSED] if (projection.get("stages") or {}).get("plan") == "degraded"
               else [])
    landing = projection.get("landing")
    reason = _reason(projection, event_rows)
    from core.run_protocol.lifecycle import QUALITY_BLOCK_REASONS   # one list
    if reason in QUALITY_BLOCK_REASONS:
        quality_verdict = "BLOCK"
    elif landing in {"no_code", "not_landed"}:
        quality_verdict = "N/A"
    elif landing == "human_override" or passed < required or closed < total \
            or open_checks or not_run or red_at_base or carried or not_reviewed or late \
            or no_fail_to_pass or refused or new_checks:
        quality_verdict = "WARN"
    else:
        quality_verdict = "PASS"
    quality = {"verdict": quality_verdict, "verification_passed": passed,
               "verification_required": required, "verification_not_run": not_run,
               "verification_red_at_base": red_at_base,
               "findings_closed": closed,
               "findings_confirmed": confirmed, "findings_total": total,
               "findings_reported": counted["reported"],
               **({"fail_to_pass": fail_to_pass} if bugfix else {}),
               "open": _open_lines(shown, [row["canonical_id"] for row in findings
                                                 if push_effect(row)])
               + (["tests not run again after main moved"] if carried else [])
               + (["landed a difference no review saw"] if not_reviewed else [])
               + ([f"{late} HIGH closed by a test no expert judged"] if late else [])
               + ([NO_FAIL_TO_PASS] if no_fail_to_pass else [])
               + new_checks + refused + no_mutation}

    # Interventions (design 2026-11-01-brain-eval-and-runs §3; core.run_interventions):
    # the person's answers and rescues (a person's landing). Accepting a finding is review,
    # not an intervention; on a Hive the dispatching agent's answers and authorizations are
    # its own (host_decisions, design 2026-10-31-hive-approvals §2.4). The corrections (the
    # person's messages into the run's session) live in the chat store, which the audit
    # does not read: the views add them (core.run_interventions.for_run).
    from core import run_interventions
    interventions = run_interventions.count(projection)
    human_decisions = int(projection.get("human_decisions") or 0)
    host_decisions = int(projection.get("host_decisions") or 0)
    approvals = sum(1 for event in event_rows if event.get("kind") == "metric"
                    and event.get("payload", {}).get("name") == "required_approval")
    stepped_in = interventions["answers"] + interventions["rescues"]
    autonomy = {"verdict": "WARN" if stepped_in else "PASS",
                "human_decisions": human_decisions, "host_decisions": host_decisions,
                "answers": interventions["answers"], "manual_rescues": interventions["rescues"],
                "required_approvals": approvals}

    # Token accounting (D3). A transcript measurement (cli; the daemon takes it when
    # REFLECT ends, r6 §2.3) covers the
    # main agent AND every sub-agent of the run's transcripts: its LATEST set is the
    # token total, and the per-expert SubagentStop records (runner) are already in it,
    # so they are not added. Without one, only the experts' tokens are known.
    measured, experts, unavailable, expert_records = _token_metrics(event_rows)
    answers = sum(event.get("kind") == "answer" for event in event_rows)
    # Completeness (E5, conformance F7), counted in model SESSIONS from events, never
    # from the measurement itself: the main agent is one, and every handout an expert
    # was spawned for is one (answered or not — a crashed expert still cost a call).
    # A session is accounted when
    # a measurement covers it: the main agent by a transcript measurement, an expert
    # by its own SubagentStop usage record.
    spawned = sum(event.get("kind") == "handout" for event in event_rows)
    total_calls: int | None = 1 + spawned
    accounted = (1 if measured else 0) + min(expert_records, spawned)
    input_tokens, output_tokens = token_totals(event_rows)
    total_tokens = ((input_tokens + output_tokens)
                    if isinstance(input_tokens, (int, float)) and isinstance(output_tokens, (int, float))
                    else None)
    budget_tokens = contract.get("budget_tokens")
    from core.run_protocol.lifecycle import DISPATCH_CAPS
    if set(caps_hit) & DISPATCH_CAPS:
        token_verdict = "BLOCK"                        # model dispatches hit their cap
    elif accounted == 0 and unavailable is None:
        token_verdict = "BLOCK"                        # nothing was metered at all
    elif spawned and not expert_records and not measured:
        # the main transcript is not available, and no expert was metered either:
        # sub-agent tokens cannot be counted (v13 §E5 BLOCK)
        token_verdict = "BLOCK"
    elif accounted < total_calls or total_tokens is None:
        token_verdict = "WARN"
    elif not isinstance(budget_tokens, (int, float)):
        token_verdict = "N/A"                          # no reference line on this install yet
    else:
        token_verdict = "PASS" if total_tokens <= budget_tokens else "WARN"
    cache_reads = (measured or experts).get("cache_read_tokens")
    token = {"verdict": token_verdict, "total_tokens": total_tokens,
             "cache_read_tokens": cache_reads,
             # what the run spent: every token billed and its book cost (transcript
             # measurement only; core/usage_accounting's definition)
             "billed_tokens": measured.get("billed_tokens"),
             "book_cost_usd": measured.get("book_cost_usd"),
             "baseline_runs": contract.get("token_baseline_runs",
                                           contract.get("baseline_runs")),
             "input_tokens": input_tokens, "output_tokens": output_tokens,
             "budget_tokens": budget_tokens if isinstance(budget_tokens, (int, float)) else None,
             "accounted_calls": accounted, "total_calls": total_calls,
             "expert_answers": answers, "expert_records": expert_records,
             "not_available": None if measured else unavailable}

    commit_map = dict(commits or {})
    outcome = {"status": projection.get("status"), "landing": landing,
               "reason": _reason(projection, event_rows),
               "commit": next(iter(commit_map.values()), None)}
    details = {"events": [row.get("event_id") for row in event_rows],
               "open_checks": dict(open_checks),
               "findings": [dict(row) for row in findings],
               "commits": commit_map,
               "expected_repos": list(contract.get("expected_repos") or []),
               "unsettled_checkouts": _unsettled(event_rows),
               "unclosed_high": [row["canonical_id"] for row in findings if push_effect(row)],
               # direct: the user's words are the requirement (no REQUIREMENTS doc)
               "requirement": contract.get("requirement"),
               "ddd_stale_since": contract.get("ddd_stale_since"),
               "retained": [dict(row) for row in retained],
               "manual": dict(manual) if manual else None,
               "title": title or run_id,
               # §E9.2 (conformance F22): measured from the events only
               "critical_path": _critical_path(event_rows, waits),
               "experts": _experts(event_rows),
               # standalone T6: how each expert answer arrived (host hook / the agent)
               "answer_sources": _answer_sources(event_rows),
               # what each expert's transcript shows it read (D2; RV-6 reads the same)
               "review_coverage": _review_coverage(event_rows),
               # a TEST report that stood across a main move at landing (E2)
               "tests_carried": _tests_carried(event_rows),
               # a change no review saw that landed: LG-1's note, and the landing's own
               # list of every file changed after the last reviewed tree, with its lines
               "landed_unreviewed": _landed_unreviewed(event_rows),
               "changed_after_review": dict(unreviewed) if unreviewed else None,
               # what the review left open, and a HIGH closed by a test no expert judged
               "open_findings": [_finding_line(row) for row in findings if not is_closed(row)],
               "closed_after_rounds": [_finding_line(row) for row in findings
                                       if row.get("after_rounds")],
               "waits": waits,
               # S6-1: the agent's own validation reports (counts per stage and repo)
               "validation": _validation_lines(event_rows, contract),
               # the Feature Map's reached walks, from the engine's recorded facts
               "feature_checks": _feature_check_lines(feature_checks),
               # whether a review expert answered after reading the agent's reports
               "reports_reviewed": _reports_reviewed(event_rows),
               # how many review answers the run holds (labelled agent-reported)
               "review_answers": sum(1 for e in event_rows if e.get("kind") == "answer"),
               # the declared checks whose Bash calls the run made, by their exit status
               # (core/declared_checks; labelled system-observed)
               "observed_checks": dict(observed_checks or {}),
               "trace_matrix": trace_protocol.matrix(design),
               # S6-4d: what the agent says it ran, per repo (the latest TEST report)
               "test_reports": _commands(test_reports),
               # untracked files the landing's code tree left out (never added to git
               # in the worktree; shown in REPORT; no verdict reads it)
               "untracked_in_delivery": dict(untracked) if untracked else None,
               # doc-class paths changed after REVIEW (they need no review)
               "doc_paths_not_reviewed": _doc_paths_not_reviewed(event_rows, unreviewed),
               "kept_lessons": [{"id": row.get("id"), "statement": row.get("statement")}
                                for row in lessons if isinstance(row, Mapping)
                                and (row.get("outcome") or {}).get("status") == "kept_in_run"],
               # knowledge-delivery-gaps §3.1: lessons no project DDD took, in the Library
               "library_lessons": [{"id": row.get("id"), "statement": row.get("statement"),
                                    "path": str((row.get("outcome") or {}).get("result") or "")
                                    .removeprefix("library:")}
                                   for row in lessons if isinstance(row, Mapping)
                                   and (row.get("outcome") or {}).get("status") == "library"],
               "knowledge": ({"status": str(knowledge.get("status") or "none"),
                              "entries": int(knowledge.get("entries") or 0),
                              "parts": [dict(p) for p in knowledge.get("parts") or ()
                                        if isinstance(p, Mapping)],
                              "cited": sorted({str(i) for i in knowledge.get("cited") or ()}),
                              "cited_on_demand": sorted({str(i) for i in
                                                         knowledge.get("cited_on_demand") or ()}),
                              "searches": (int(knowledge["searches"])
                                           if isinstance(knowledge.get("searches"), int) else None)}
                             if isinstance(knowledge, Mapping) else None)}
    from core.run_protocol.contract import project_agent_fact
    details["project_agent"] = project_agent_fact(dict(contract))
    details["children"] = [dict(c) for c in children if isinstance(c, Mapping)]
    details["decisions"] = _decisions(design, requirements, event_rows, answered)
    from core.run_protocol.schemas import not_taken
    details["considered"] = not_taken(design) if isinstance(design, Mapping) else []
    details["analysis"] = [
        {key: row.get(key) for key in ("kind", "refs", "note", "resolution")}
        for row in ((requirements or {}).get("analysis") or [])
        if isinstance(row, Mapping)] if isinstance(requirements, Mapping) else []
    audit = {"run_id": run_id, "audit_through": audit_through, "card": None,
             "outcome": outcome,
             "summary": {"isolation": isolation, "speed": speed, "quality": quality,
                         "autonomy": autonomy, "token_cost": token},
             "details": details}
    if audit_through == "COMPLETED":
        audit["card"] = render(audit, fmt="card")
        audit["card_rows"] = card_rows(audit)
    return audit


def _n(value: Any, suffix: str = "") -> str:
    return "unknown" if value is None else f"{value:g}{suffix}" if isinstance(value, float) else f"{value}{suffix}"


def _duration(seconds: Any) -> str:
    if not isinstance(seconds, (int, float)):
        return "unknown"
    seconds = int(round(seconds))
    hours, rest = divmod(seconds, 3600)
    minutes, secs = divmod(rest, 60)
    return (f"{hours}h {minutes}m" if hours else f"{minutes}m {secs}s" if minutes
            else f"{secs}s")


def _k(value: Any) -> str:
    if not isinstance(value, (int, float)):
        return "unknown"
    if value >= 1_000_000:
        return f"{value / 1_000_000:.1f}M"
    return f"{value / 1000:.0f}k" if value >= 1000 else f"{value:g}"


def _speed_text(speed: Mapping[str, Any]) -> str:
    """§E9.4: wall, active, and the share of the reference line, or why it is missing."""
    if speed.get("wall_seconds") is None:
        return "time incomplete"
    text = f"{_duration(speed['wall_seconds'])} wall · {_duration(speed.get('active_seconds'))} active"
    budget = speed.get("budget_seconds")
    if isinstance(budget, (int, float)) and budget > 0 and isinstance(speed.get("active_seconds"), (int, float)):
        return text + f" · {100 * speed['active_seconds'] / budget:.1f}% budget"
    return text + _no_baseline(speed)


def _no_baseline(cell: Mapping[str, Any]) -> str:
    from core.run_protocol.baselines import MIN_RUNS
    runs = cell.get("baseline_runs")
    return (f" · no baseline yet ({min(int(runs), MIN_RUNS)}/{MIN_RUNS} runs)"
            if isinstance(runs, int) else " · no baseline yet")


def _token_text(token: Mapping[str, Any]) -> str:
    """§E9.4: observed totals; an incomplete count says so, never a made-up total."""
    total, accounted, calls = token.get("total_tokens"), token.get("accounted_calls"), token.get("total_calls")
    if total is None:
        why = token.get("not_available")
        return f"not measured ({_text(why, 120)})" if why else "not measured"
    if calls is None or accounted != calls:
        shown = f"{accounted}/{calls}" if calls is not None else f"{accounted}/unknown"
        return f"{_k(total)} observed · {shown} calls accounted"
    # the comparable count (input incl. cache writes + output) decides the verdict and the
    # baseline; billed tokens and book cost say what the run spent
    text = f"{_k(total)} comparable · {_k(token.get('input_tokens'))} input · {_k(token.get('output_tokens'))} output"
    budget = token.get("budget_tokens")
    reads = token.get("cache_read_tokens")
    text += (f" · {_k(reads)} cache reads, not counted" if isinstance(reads, (int, float)) else "")
    billed, cost = token.get("billed_tokens"), token.get("book_cost_usd")
    if isinstance(billed, (int, float)):
        text += f" · {_k(billed)} billed" + (f" · ${cost:.2f} book cost" if isinstance(cost, (int, float)) else "")
    text += " · host-session responses in the run window"
    return text + (f" · {100 * total / budget:.1f}% budget"
                   if isinstance(budget, (int, float)) and budget > 0 else _no_baseline(token))


def _quality_text(quality: Mapping[str, Any], reason: Any) -> str:
    if quality.get("verdict") == "N/A":
        return str(reason or "no code")
    confirmed = quality.get("findings_confirmed")
    reported, ftp = quality.get("findings_reported"), quality.get("fail_to_pass")
    opened = [str(line) for line in quality.get("open") or []]
    not_run = int(quality.get("verification_not_run") or 0)
    red_at_base = int(quality.get("verification_red_at_base") or 0)
    return (f"{quality['verification_passed']}/{quality['verification_required']} verification · "
            + (f"{not_run} not run · " if not_run else "")
            + (f"{red_at_base} red at base · " if red_at_base else "")
            + f"{quality['findings_closed']}/{quality['findings_total']} findings closed"
            + (f" ({reported} reported; within 10 lines of one file they count once)"
               if isinstance(reported, int) and reported != quality["findings_total"] else "")
            + (f" ({confirmed} test-closed, confirmed by review)" if confirmed else "")
            + (f" · {ftp} fail-to-pass" if isinstance(ftp, int) and ftp else "")
            + (f" · {opened[0]}" if opened else "")
            + (f" · +{len(opened) - 1} more" if len(opened) > 1 else ""))


# a bugfix run with no reported command red on its base and green on the change
NO_FAIL_TO_PASS = ("no fail-to-pass test: no reported command fails on the run's base "
                   "(base_result fail, pipeline-v1 base-tree) and passes on the change")
# a PLAN the schema refused until its attempts ran out (lifecycle.CONTINUE_ON_EXHAUSTED,
# or an older run that ended there): the run has no DESIGN_SPEC
PLAN_REFUSED = "PLAN refused: the run has no DESIGN_SPEC"

# one short sentence per open audit check, for the Quality cell (XG 2026-10-26)
OPEN_TEXT = {"RV-1a": "correctness review not answered",
             "TS-1": "test report not on the final code",
             "DS-1": "a requirement not covered by the design",
             "DC-2": "agent chose after the decision cap"}


def _open_lines(open_checks: Mapping[str, Any], unclosed_high: Sequence[str]) -> list[str]:
    lines = []
    for check_id in sorted(open_checks, key=lambda cid: (cid != "RV-2", cid)):
        if check_id == "RV-2":
            n = len(unclosed_high) or 1
            lines.append(f"{n} HIGH finding{'s' if n != 1 else ''} open")
        elif check_id == "RV-6":     # its detail names who read how much
            lines.append(str(open_checks[check_id])[:300])
        else:
            lines.append(OPEN_TEXT.get(check_id, f"{check_id} open"))
    return lines


def _isolation_text(row: Mapping[str, Any]) -> str:
    done = row.get("repos_isolated")
    shown = f"{done}/{row['repos_total']}" if done is not None else f"?/{row['repos_total']}"
    return f"{row['mode']} · {shown} repos · {row['contamination_count']} contamination"


# mid-line Markdown that can change meaning: emphasis, code, links/images, tables
_MD_SPECIAL = str.maketrans({c: "\\" + c for c in "\\`*_[]!|~"})


def _text(value: Any, limit: int | None = 300) -> str:
    """Untrusted words (the user's requirement, a person's note, a check's detail) as
    plain Markdown text (K4 r1): one line, HTML-escaped, Markdown syntax escaped, so a
    REPORT (on the run's card, in the dashboard, brought back from a Hive) carries no
    link, image, HTML or heading it did not write itself. ``limit=None`` keeps all of it: a unit the reader acts on (a decision,
    an alternative not taken) is shown whole, its size bounded when it was submitted."""
    flat = " ".join(str(value).split())
    if limit is not None:
        flat = flat[:limit]
    flat = flat.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    return flat.translate(_MD_SPECIAL)


SYSTEM_OBSERVED = "system-observed"
AGENT_REPORTED = "agent-reported"


def _claim_labels(details: Mapping[str, Any]) -> str:
    """The conclusion's claims about tests and review, each labelled with who produced
    it: ``system-observed`` (a record the system made itself: the run's git trees and
    event log, the exit status of a declared check's Bash call) or ``agent-reported``
    (what the agent or a review expert says: ``report-tests`` / BUILD and TEST reports,
    review answers). A label only: nothing here decides or blocks."""
    parts: list[str] = []
    observed = details.get("observed_checks") or {}
    if observed:
        shown = ", ".join(f"{_text(cid, 60)} {status}" for cid, status in sorted(observed.items()))
        parts.append(f"Declared checks ({SYSTEM_OBSERVED}: the exit status of the run's own "
                     f"Bash calls): {shown}.")
    if details.get("validation"):
        parts.append(f"Test results ({AGENT_REPORTED}): "
                     + ("not checked by a review expert." if not details.get("reports_reviewed")
                        else "read by a review expert, not rerun."))
    if details.get("review_answers"):
        parts.append(f"Review answers ({AGENT_REPORTED}): the experts' own words.")
    return (" " + " ".join(parts)) if parts else ""


def _conclusion(audit: Mapping[str, Any]) -> str:
    """§B8 item 1: what was delivered and whether landing passed; else the reason. Each
    claim says whether the system observed it or the agent reported it."""
    outcome, details = audit["outcome"], audit.get("details") or {}
    # the sentence adds its own full stop: a requirement ending in one would read ".."
    what = _text(details.get("requirement") or f"run {audit['run_id']}", 200).rstrip(" .\u3002")
    landing = outcome.get("landing")
    labels = _claim_labels(details)
    checks = f"landing checks passed ({SYSTEM_OBSERVED}: the run's git trees and event log)"
    if audit.get("audit_through") == "DELIVER" and landing is None:
        return f"Delivered: {what}. {checks[0].upper()}{checks[1:]}.{labels}"
    if landing in ("landed", "human_override"):
        return (f"Delivered: {what}. Landed ({'by a person' if landing == 'human_override' else checks})."
                + labels)
    return f"Not landed: {what}. Reason: {outcome.get('reason') or landing or 'unknown'}."


def card_rows(audit: Mapping[str, Any]) -> list[dict[str, str]]:
    """The five dimension rows REPORT and the card print: ``{dim, verdict, detail}``.
    The chat shows them as rows (design 2026-10-26-turn-cards-unified.md §5.1)."""
    outcome, summary = audit["outcome"], audit["summary"]
    approvals = summary["autonomy"]["required_approvals"]
    rows = [
        ("Run Isolation", summary["isolation"], _isolation_text(summary["isolation"])),
        ("Speed", summary["speed"], _speed_text(summary["speed"])),
        ("Quality", summary["quality"], _quality_text(summary["quality"], outcome.get("reason"))),
        ("Autonomy", summary["autonomy"],
         f"{summary['autonomy'].get('answers', summary['autonomy']['human_decisions'])} answers"
         f" · {summary['autonomy'].get('manual_rescues') or 0} rescues"
         + (f" (+{summary['autonomy']['host_decisions']} by the dispatching agent)"
            if summary['autonomy'].get('host_decisions') else "")
         + f" · {approvals} required approval" + ("s" if approvals != 1 else "")
         + " (approvals are oversight, not interventions)"),
        ("Token Cost", summary["token_cost"], _token_text(summary["token_cost"])),
    ]
    return [{"dim": name, "verdict": str(row["verdict"]), "detail": detail}
            for name, row, detail in rows]


def _evidence_lines(details: Mapping[str, Any]) -> list[str]:
    """REPORT's Decisions and Findings sections (the reviewer's evidence): every entry
    whole, on one line; a section with nothing in it is left out."""
    lines: list[str] = []
    def clause(value: Any) -> str:
        """A field that a fixed '. Why:' / '. Not taken:' follows: its own closing full
        stop is dropped, so the line never reads '..'."""
        return _text(str(value).rstrip(" ."), None)
    decided = [row for row in details.get("decisions") or () if isinstance(row, Mapping)]
    if decided:
        lines += ["", "## Decisions", ""]
        for row in decided:
            entry = f"- {_text(row.get('id') or '-', None)} · "
            if row.get("question"):
                entry += f"{_text(row['question'], None)} → "
            entry += clause(row.get("choice") or "no choice recorded")
            if row.get("reason"):
                entry += f". Why: {clause(row['reason'])}"
            entry += f" ({_text(row.get('source') or '?', 80)}, {_text(row.get('by') or '?', 40)})"
            lines.append(entry)
    considered = [row for row in details.get("considered") or () if isinstance(row, Mapping)]
    analysis = [row for row in details.get("analysis") or () if isinstance(row, Mapping)]
    if considered or analysis:
        lines += ["", "## Findings", ""]
    if considered:
        lines += ["Considered and not taken:", ""]
        lines += [f"- {_text(row.get('id') or '-', 20)} · {clause(row.get('what') or '')}. "
                  f"Not taken: {_text(row.get('why_not') or 'no reason recorded', None)}"
                  for row in considered]
        lines.append("")
    if analysis:
        lines += ["Requirements analysis:", ""]
        lines += [f"- {_text(row.get('kind') or '?', 40)} ("
                  f"{_text(', '.join(str(r) for r in row.get('refs') or ()), 200)}): "
                  f"{_text(row.get('note') or '', None)} → {_text(row.get('resolution') or '?', 40)}"
                  for row in analysis]
    while lines and lines[-1] == "":
        lines.pop()
    return lines


# entries a REPORT section below lists; run_audit.json keeps every one
AFTER_REVIEW_SHOWN = 100
_SEVERITY_FIRST = {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2, "LOW": 3}


def _after_review_lines(details: Mapping[str, Any]) -> list[str]:
    """What no reviewer saw or closed, named: the files changed after the last reviewed
    tree, the findings left open with their severity, and a HIGH closed by its test alone."""
    lines: list[str] = []

    def section(head: str, entries: Sequence[str]) -> None:
        lines.extend(["", head, "", *[f"- {entry}" for entry in entries[:AFTER_REVIEW_SHOWN]]])
        if len(entries) > AFTER_REVIEW_SHOWN:
            lines.append(f"- {len(entries) - AFTER_REVIEW_SHOWN} more in run_audit.json")
    after = details.get("changed_after_review") or {}
    code = [row for row in after.get("rows") or () if not row.get("doc")]
    if code:
        section("## Changed after the last review round: no review saw it",
                [_text(_shown_change(row), None) for row in code])
    elif details.get("landed_unreviewed"):
        lines += ["", "Landed with a difference no review saw: "
                  + _text(details["landed_unreviewed"], 600)]
    if after.get("reason"):
        lines += ["", f"Not reviewed: {_text(after['reason'], 300)}"]

    def finding(row: Mapping[str, Any]) -> str:
        judged = f", R2: {_text(row['r2_status'], 20)}" if row.get("r2_status") else ""
        return (f"{_text(row.get('severity'), 10)} · {_text(row.get('kind'), 20)} · "
                f"{_text(row.get('file'), 300)}:{row.get('line')} · {_text(row.get('id'), 20)} "
                f"({_text(row.get('status'), 20)}{judged}): {_text(row.get('claim'), None)}")
    opened = sorted((row for row in details.get("open_findings") or () if isinstance(row, Mapping)),
                    key=lambda row: (_SEVERITY_FIRST.get(str(row.get("severity")), 9),
                                     str(row.get("file")), str(row.get("id"))))
    if opened:
        section("## Findings left open", [finding(row) for row in opened])
    late = [row for row in details.get("closed_after_rounds") or () if isinstance(row, Mapping)]
    if late:
        section("## Closed by a test after the last review round (no expert judged the test)",
                [finding(row) for row in late])
    return lines


def render(audit: Mapping[str, Any], *, fmt: str) -> str:
    """One renderer for REPORT and the chat card (§B8, §E9.5): the same five numbers."""
    if fmt not in {"report", "card"}:
        raise AuditError("format must be report or card")
    outcome = audit["outcome"]
    details = audit.get("details") or {}
    rows = [(r["dim"], {"verdict": r["verdict"]}, r["detail"]) for r in card_rows(audit)]
    state = f"{str(outcome.get('status') or '').upper()} · {str(outcome.get('landing') or '').upper()}"
    if outcome.get("commit"):
        state += " · " + str(outcome["commit"])[:8]
    if fmt == "card":
        return "\n".join([f"Run Audit · {audit['run_id']}", state, ""] + [
            f"{name:<14} {row['verdict']} · {detail}" for name, row, detail in rows]
            + ["", "Final audit through COMPLETED"])
    cutoff = "Final audit through COMPLETED" if audit["audit_through"] == "COMPLETED" \
        else "Audit through DELIVER"
    run_title = _text(details.get("title") or audit["run_id"], 120)
    lines = [f"# {run_title} · {cutoff}", "", _conclusion(audit), "",
             "## Run Audit", "", "| Dimension | Result | This run |", "|---|---|---|"]
    lines += [f"| {name} | {row['verdict']} | {detail} |" for name, row, detail in rows]
    agent = details.get("project_agent")
    if isinstance(agent, Mapping):
        lines += ["", "Project Agent: " + " · ".join(
            [_text(agent.get("brain"), 80)] + ([_text(agent["mode"], 40)] if agent.get("mode") else [])
            + [f"{int(agent.get('checks') or 0)} checks",
               f"{int(agent.get('policies') or agent.get('rules') or 0)} policies"])]
    elif "project_agent" in details:
        lines += ["", "Project Agent: none recorded when the run was created"]
    known = details.get("knowledge")
    if isinstance(known, Mapping):
        parts = [p for p in known.get("parts") or () if isinstance(p, Mapping)] or \
            [{"purpose": "requirement", "status": known.get("status"),
              "entries": known.get("entries")}]
        lines += ["", "Knowledge: " + " · ".join(
            f"{_text(p.get('purpose'), 12)} {_text(p.get('status'), 20)} · "
            f"{int(p.get('entries') or 0)}" for p in parts)
            + f" · cited {len(known.get('cited') or ())}"
            + (f" (+{len(known['cited_on_demand'])} found on demand)" if known.get("cited_on_demand") else "")
            + (f" · searched the DDD {known['searches']}×" if isinstance(known.get("searches"), int)
               else "")]
    lines += _evidence_lines(details)
    sources = details.get("answer_sources") or {}
    relayed = int(sources.get("relayed") or 0) if isinstance(sources, Mapping) else 0
    if relayed:
        total = sum(int(v or 0) for v in sources.values())
        lines += ["", f"Review answers: {relayed} of {total} relayed by the agent "
                  "(no host hook recorded them)"]
    coverage = [row for row in details.get("review_coverage") or () if isinstance(row, Mapping)]
    if coverage:
        lines += ["", "## Review coverage (from each expert's transcript)", ""]
        lines += [f"- {_text(row.get('expert'), 40)} · {_text(row.get('stage'), 12)} "
                  f"r{_text(row.get('round'), 4)}: read {int(row.get('read_pct') or 0)}% of its "
                  f"prompt · {int(row.get('tool_calls') or 0)} tool calls"
                  for row in coverage[:30]]
    lines += ["", "Full machine-readable audit is stored with this run."]
    if details.get("ddd_stale_since"):
        lines += ["", "DDD status: this run started with the prior DDD because S3 for "
                  f"{_text(details['ddd_stale_since'], 100)} was still processing; the run did not wait."]
    if details.get("validation"):
        lines += [""] + [str(line) for line in details["validation"]]
    if details.get("feature_checks"):
        lines += [""] + [str(line) for line in details["feature_checks"]]
    for repo, commands in (details.get("test_reports") or {}).items():
        if commands and commands[0].get("result") == "unreadable":
            lines += ["", f"TEST · {_text(repo, 80)}: the report could not be read ("
                      f"{_text(commands[0].get('reason'), 200)}); no commands listed"]
        elif commands:
            lines += ["", f"TEST · {_text(repo, 80)}:"]
            lines += [f"- {_text(cmd.get('command'), 200)} → {_text(cmd.get('result'), 20)}"
                      + (f" ({_text(cmd['reason'], 200)})" if cmd.get("reason") else "")
                      for cmd in commands[:10]]
            if len(commands) > 10:
                lines.append(f"- {len(commands) - 10} more in run_audit.json")
    lines += _after_review_lines(details)
    if details.get("tests_carried"):
        lines += ["", "Tests were not run again after main moved: "
                  + _text(details["tests_carried"], 600)]
    skipped = [(repo, cmd) for repo, commands in (details.get("test_reports") or {}).items()
               for cmd in commands or () if cmd.get("result") == "not_run"]
    red = [(repo, cmd) for repo, commands in (details.get("test_reports") or {}).items()
           for cmd in commands or () if cmd.get("result") == "pre_existing"]
    if red:
        lines += ["", "## Red at the run's base too (the agent's report, not checked)", ""]
        lines += [f"- {_text(repo, 80)} · {_text(cmd.get('command'), 200)}: "
                  f"{_text(cmd.get('reason') or 'no reason given', 300)}"
                  for repo, cmd in red[:50]]
        if len(red) > 50:
            lines.append(f"- {len(red) - 50} more in run_audit.json")
    if skipped:
        # every one, with its reason: "red at base" is a reason like any other, and the
        # person decides whether main needs fixing first (§4.3)
        lines += ["", "## Not run (the agent's reason, not checked)", ""]
        lines += [f"- {_text(repo, 80)} · {_text(cmd.get('command'), 200)}: "
                  f"{_text(cmd.get('reason') or 'no reason given', 300)}"
                  for repo, cmd in skipped[:50]]
        if len(skipped) > 50:
            lines.append(f"- {len(skipped) - 50} more in run_audit.json")
    kids = details.get("children") or []
    if kids:
        # a Swarm Run: each child and what the lead run did with it (swarm-run §5.8)
        lines += ["", "## Hive children (Swarm Run)", ""]
        for c in kids[:50]:
            did = "; ".join(f"{_text(x.get('decision'), 20)}: {_text(x.get('why'), 200)}"
                            for x in c.get("lead_run") or [] if isinstance(x, Mapping))
            lines.append(f"- {_text(c.get('wp'), 32)} · {_text(c.get('dispatch_id'), 20)}"
                         + (f" · {_text(c.get('hive'), 60)}" if c.get("hive") else "")
                         + (f" · again of {_text(c.get('again_of'), 20)}" if c.get("again_of") else "")
                         + f" · {_text(c.get('outcome'), 20)}" + (f" · {did}" if did else ""))
        if len(kids) > 50:
            lines.append(f"- {len(kids) - 50} more in run_audit.json")
    doc_only = details.get("doc_paths_not_reviewed") or {}
    if doc_only:
        lines += ["", "## Doc-class files changed after REVIEW, not sent to a review", ""]
        lines += [f"- {_text(repo, 80)}: " + ", ".join(_text(p, 200) for p in paths[:20])
                  + (f" (+{len(paths) - 20} more)" if len(paths) > 20 else "")
                  for repo, paths in doc_only.items()]
    untracked = details.get("untracked_in_delivery") or {}
    if untracked.get("files"):
        lines += ["", "## Files left out of the delivery (never added to git)", "",
                  "These files were untracked in the run's worktree (not ignored, never "
                  "added to git), so they are NOT in this delivery: a run's change is what "
                  "git was told. If one belongs to the change, `git add` it in the run's "
                  "worktree, test again and land again.", ""]
        for repo, paths in untracked["files"].items():
            lines += [f"- {_text(repo, 80)}: {_text(path, 300)}"
                      for path in paths[:UNTRACKED_SHOWN]]
            if len(paths) > UNTRACKED_SHOWN:
                lines.append(f"- {_text(repo, 80)}: {len(paths) - UNTRACKED_SHOWN} more "
                             "in run_audit.json")
    elif untracked.get("reason"):
        lines += ["", f"Untracked files left out of this delivery: not listed "
                  f"({_text(untracked['reason'], 300)})"]
    library = details.get("library_lessons") or []
    if library:
        lines += ["", "## Lessons written to the shared Library", "",
                  "This project has no DDD doc, so these lessons went to the shared Library "
                  "(later sessions recall them; they are a starting point for a DDD for this "
                  "repo):", ""]
        lines += [f"- {_text(row.get('id'), 20)}: {_text(row.get('statement'), 400)}"
                  f" (`{_text(row.get('path'), 200)}`)" for row in library]
    kept = details.get("kept_lessons") or []
    if kept:
        lines += ["", "## Lessons kept in this run", "",
                  "This project has no DDD doc and no repo to file them under, so these "
                  "lessons are kept in this run's record only:", ""]
        lines += [f"- {_text(row.get('id'), 20)}: {_text(row.get('statement'), 400)}"
                  for row in kept]
    if outcome.get("reason") == "partial_land":
        landed = dict(details.get("commits") or {})
        expected = [str(name) for name in details.get("expected_repos") or []]
        missing = [name for name in expected if name not in landed]
        lines += ["", "## Only part of the change landed", ""]
        lines += [f"- landed: {name} @ {str(sha)[:12]}" for name, sha in sorted(landed.items())]
        lines += [f"- not landed: {name}" for name in missing]
        lines.append("- main now holds only part of this change: the repos above marked "
                     "not landed are not in it.")
    for name in details.get("unsettled_checkouts") or []:
        lines.append(f"- {name}: landed on the branch, but the checkout's index was not "
                     "settled; `git status` may show differences from HEAD. No file was lost.")
    manual = details.get("manual")
    if manual:
        lines += ["", f"Landed by a person: request {manual.get('request_id')}"
                  + (f" — {_text(manual['note'])}" if manual.get("note") else "")]
    retained = details.get("retained") or []
    if retained and outcome.get("landing") not in ("landed", "human_override"):
        where = ", ".join(str(row.get("ledger") or row.get("repo_name")) for row in retained)
        lines += ["", f"The unintegrated work is saved in {where}; restore it with "
                  "`\"$SWARM_BACKEND_BIN\" pipeline-v1 restore`, or hand it to a person with "
                  "`\"$SWARM_BACKEND_BIN\" pipeline-v1 run-land --prepare`."]
    return "\n".join(lines).rstrip() + "\n"


def write(path: str | Path, audit: Mapping[str, Any]) -> None:
    target = Path(path); target.parent.mkdir(parents=True, exist_ok=True)
    temp = target.with_name(f".{target.name}.{os.getpid()}.{uuid.uuid4().hex}.tmp")
    try:
        with open(temp, "x", encoding="utf-8") as handle:
            json.dump(audit, handle, ensure_ascii=False, sort_keys=True, indent=2)
            handle.flush(); os.fsync(handle.fileno())
        os.replace(temp, target)
    finally:
        try: temp.unlink()
        except FileNotFoundError: pass
