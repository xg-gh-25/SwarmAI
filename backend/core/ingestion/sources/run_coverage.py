"""Which rows of a session a pipeline run it created already covers (S7).

A pipeline run's REFLECT report (S3, ``s3_run.enqueue_report``) is written by the agent
that drove the run, with the run's whole context, and enqueued when the run lands. The
session's after-session review (S7, ``s7_review``) reads the same work from the session's
rows, so the same lesson came twice (measured 2026-11-30: one Hive dispatch returned 19
units, 5 pairs of them the same lesson). The door that holds the whole context of the
work owns its lessons, as S4 leaves a session's commits to S7 (``commit_coverage``): S7
leaves a run's turns to its report. Everything here is read from the run's records and
the transcript's own times and roles, never from a model and never by comparing text:

- **which runs** -- every run under the protected audit area
  (``<data>/state/pipeline_agent_audit/runs``) whose contract names the session as its
  creator (``session_id``, the host-verified calling session). ``run.json`` is not read:
  any agent can write one. The audit area's integrity rests on the hook that denies
  agents writes there (its event checksums carry no key), as for every reader of a run's
  state.
- **covered** -- a run whose verified event log folds to a REFLECT that took its report
  (``reflect`` is ``ok``: ``reflect_job`` appends ``reflect_complete`` only after
  ``enqueue_report`` returned).
- **open** -- a run whose log folds to a status that is not terminal and that logged an
  event within ``HOLD_LIMIT_S``: what it will report is not known yet, so the review
  stops before the run's first turn and those rows wait for a later review of the
  session. A run with no event for longer is set aside and covers nothing.
- anything else covers nothing, and its rows are reviewed as before: a run abandoned or
  failed, a degraded REFLECT (its lessons dropped to zero, or the enqueue failed), a
  contract or log that cannot be read or does not verify, another session's run.

Rows (``split``): a turn is a user row and the rows after it up to the next user row
(rows before the first user row after the watermark continue the turn the last user row
before them began). A turn is a run's when the run logged an event of ``AGENT_KINDS``
inside it, kinds only the agent's own pipeline commands log (``command_times``). Nothing
else marks a turn: not the ``transition`` written with any trigger, not what the backend
logs for a person's action (a resume or a stop from the dashboard, its confirm-landed, a
usage metric), not what the run's hooks log (``reflect_complete`` after a restart, the
answer to a decision), and not a kind added later until it is listed here. For those, the
turn is reviewed (at worst a lesson comes twice, none is lost): the
agent's rows of a covered run's turns are
left out, its closing reply of that turn included; the user row is always reviewed (the
person's words during a run are what only S7 knows), and so is every turn in which the
run logged nothing. A turn of a run that is open stops the review at its first row. A
turn whose bounds cannot be read belongs to no run. Transcript rows carry naive local
times (the messages table writes ``datetime.now().isoformat()``); the run's events carry
UTC with an offset: both are read as epoch seconds.

Public: ``RunSpan``, ``Split``, ``spans``, ``split``, ``command_times``, ``row_time``,
``epoch``.
"""
from __future__ import annotations

import json
import logging
import os
import time
from bisect import bisect_left
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

logger = logging.getLogger(__name__)

MAX_CONTRACT_BYTES = 1 << 20
# event kinds only the agent's own ``pipeline-v1`` commands log (create, stage-complete,
# review-start / review-address, the landing, decision-request, reflect-prepare, the child
# commands): one of them in a turn means the agent drove the run in that turn. Not listed:
# land_request and landed_as, which the dashboard's confirm-landed writes for a person as
# well. A turn in which the agent ran only a command that logs nothing else (landed-as,
# accept-finding, discard-snapshot) is therefore reviewed, the safe side; its landing turn
# logs land_intent, check and land all the same
AGENT_KINDS = frozenset({
    "run_create", "stage_attempt", "check", "stage_complete", "validation_report",
    "feature_checks", "handout", "address", "proof", "reclassify", "render", "render_failed",
    "land_intent", "land", "partial_land", "decision",
    "reflect_report", "knowledge_recalled", "frozen_spec", "child_dispatched", "review_reopen"})
# an open run with no event for this long is set aside: its rows no longer wait for it
HOLD_LIMIT_S = 24 * 3600.0
# a run with an event in a turn the review reads wrote its log at or after that turn's
# start; older logs are not opened. The slack only absorbs file-time granularity.
MTIME_SLACK_S = 60.0


@dataclass(frozen=True)
class RunSpan:
    run_id: str
    events: tuple[float, ...]   # epoch seconds of the events the agent's commands logged, sorted
    open: bool                  # True: not ended yet (holds the review); False: covered

    def logged_in(self, start: float, end: float) -> bool:
        """Whether the agent's pipeline commands logged an event of the run in [start, end)."""
        i = bisect_left(self.events, start)
        return i < len(self.events) and self.events[i] < end


@dataclass
class Split:
    rows: list[dict[str, Any]]              # the rows the review reads
    reviewed_to: str | None                 # the last row it decided (read or left out)
    left_out: list[str] = field(default_factory=list)   # covered runs whose rows were left out
    held_by: str | None = None              # the open run the review stops before
    omitted: list[dict[str, Any]] = field(default_factory=list)  # the rows left out
    # the turn the rows continue (begun before the watermark) is a covered run's: the
    # agent's rows of it before the watermark are not shown as context either
    lead_covered: bool = False


def epoch(value: Any) -> float | None:
    """Epoch seconds of an ISO time; a naive one is this machine's local time."""
    if not isinstance(value, str) or not value:
        return None
    try:
        return datetime.fromisoformat(value).timestamp()
    except (ValueError, OverflowError, OSError):
        return None


def row_time(row: dict[str, Any]) -> float | None:
    return epoch(row.get("created_at"))


def _audit_root() -> Path:
    from config import get_app_data_dir
    return Path(get_app_data_dir()) / "state" / "pipeline_agent_audit"


def _creator(path: Path) -> str | None:
    """The ``session_id`` of a contract file, or None when it cannot be read safely."""
    try:
        if path.is_symlink() or not path.is_file() or path.stat().st_size > MAX_CONTRACT_BYTES:
            return None
        contract = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    sid = contract.get("session_id") if isinstance(contract, dict) else None
    return sid if isinstance(sid, str) else None


def command_times(events: list[dict[str, Any]]) -> tuple[float, ...]:
    """The sorted epoch times of the events of *events* whose kind is in AGENT_KINDS (every
    one of them is logged by the CLI's writer alone, its event spec)."""
    return tuple(sorted(t for e in events if e.get("kind") in AGENT_KINDS
                        and (t := epoch(e.get("at"))) is not None))


def _span(root: Path, run_id: str, now: float) -> RunSpan | None:
    """The run when it is covered or open, from its verified event log; None when it
    covers nothing (ended without its report, set aside, unreadable, does not verify)."""
    from core.run_protocol import lifecycle
    from core.run_protocol.events import EventAuthority
    from core.run_protocol.store import AuditStore
    authority = EventAuthority()
    try:
        events = AuditStore(root, run_id, authority).read_events()
        state = lifecycle.fold(events, authority, allow_pending_transition=True) if events else None
    except Exception as exc:  # noqa: BLE001 - a log that cannot be read covers nothing
        logger.info("run_coverage: %s unreadable, covers nothing (%s)", run_id, type(exc).__name__)
        return None
    times = [t for e in events if (t := epoch(e.get("at"))) is not None]
    commands = command_times(events)
    if state is None or not commands:
        return None
    if state.get("reflect") == "ok":
        return RunSpan(run_id, commands, open=False)
    if state.get("status") in lifecycle.TERMINAL:
        return None
    idle = now - max(times)
    if idle > HOLD_LIMIT_S:
        logger.info("run_coverage: %s open with no event for %.0f h, covers nothing",
                    run_id, idle / 3600)
        return None
    return RunSpan(run_id, commands, open=True)


def spans(session_id: str, since: float | None = None, now: float | None = None) -> list[RunSpan]:
    """The covered and open runs *session_id* created; *since*: the start of the first
    turn the review reads (logs last written before it are not opened). Empty when the
    audit area cannot be read."""
    root = _audit_root()
    now = time.time() if now is None else now
    out: list[RunSpan] = []
    try:
        entries = list(os.scandir(root / "runs"))
    except OSError:
        return []
    from core.run_protocol.identifiers import _RUN_ID
    for entry in entries:
        if not _RUN_ID.fullmatch(entry.name) or entry.is_symlink() or not entry.is_dir():
            continue
        run = Path(entry.path)
        try:
            written = (run / "events.jsonl").stat().st_mtime
        except OSError:
            continue
        if since is not None and written < since - MTIME_SLACK_S:
            continue
        if _creator(run / "contract.json") != session_id:
            continue
        span = _span(root, entry.name, now)
        if span is not None:
            out.append(span)
    return sorted(out, key=lambda s: (s.events[0], s.run_id))


def split(rows: list[dict[str, Any]], runs: list[RunSpan], key: Callable[[dict], str],
          turn_start: float | None) -> Split:
    """The rows (after the watermark, in send order) the review reads, given *runs*;
    *key*: a row's watermark key; *turn_start*: the time of the last user row before
    *rows* (None: there is none, the rows before the first user row start the session)."""
    starts = [i for i, row in enumerate(rows) if row.get("role") == "user"]
    if not starts or starts[0] != 0:
        starts = [0] + starts           # the rows continuing the turn begun before them
    kept: list[dict[str, Any]] = []
    omitted: list[dict[str, Any]] = []
    left_out: list[str] = []
    decided: str | None = None
    first_user = next((row for row in rows if row.get("role") == "user"), None)
    lead_end = row_time(first_user) if first_user is not None else float("inf")
    lead_covered = turn_start is not None and lead_end is not None and any(
        not s.open and s.logged_in(turn_start, lead_end) for s in runs)
    for n, first in enumerate(starts):
        last = starts[n + 1] if n + 1 < len(starts) else len(rows)
        if rows[first].get("role") == "user":
            begin = row_time(rows[first])
        else:
            begin = turn_start if turn_start is not None else float("-inf")
        end = row_time(rows[last]) if last < len(rows) else float("inf")
        # a turn whose bounds cannot be read belongs to no run
        mine = [s for s in runs if begin is not None and end is not None
                and s.logged_in(begin, end)]
        held = next((s for s in mine if s.open), None)
        if held is not None:
            return Split(kept, decided, left_out, held.run_id, omitted, lead_covered)
        for row in rows[first:last]:
            decided = key(row)
            if row.get("role") == "user" or not mine:
                kept.append(row)
                continue
            omitted.append(row)
            left_out += [s.run_id for s in mine if s.run_id not in left_out]
    return Split(kept, decided, left_out, None, omitted, lead_covered)
