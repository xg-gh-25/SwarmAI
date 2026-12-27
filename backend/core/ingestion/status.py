"""How CDF is doing right now, and whether what it writes is ever used.

- ``status`` is one read-only snapshot of ``ingestion.db``: the owner, the session-job
  queue and how long a due job has waited, extraction attempts, unit states, units and
  candidates that stopped moving, poisoned units by error class, unresolved events,
  today's writes, budgets and model calls (2026-10-29-cdf-post-launch.md §1).
- ``stalls`` is the part of it that needs attention: it feeds the Need-You overlay
  (``stall_causes`` with each line's known cause). ``review_blocked`` is the session
  review's outage only the person can end (no credentials, the region block): it raises
  their sign-in item, and the queue stall it causes is not handed to Swarm.
- ``north_star`` answers the question the rest cannot: of the entries CDF wrote, how
  many were later read or cited. An entry nobody reads changes no judgment, however
  well it was judged (2026-10-29: the read side bounds CDF's value).

Read-only; every function takes a connection or opens a read-only one.
"""
from __future__ import annotations

import logging
import os
import sqlite3
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any

logger = logging.getLogger(__name__)

STUCK_AFTER = timedelta(hours=1)          # a unit or candidate that has not moved this long
JOB_OVERDUE_AFTER = timedelta(hours=2)     # a due session job that has not been taken
# a session-review outage only the person can end (no credentials, the region block)
# reaches their sign-in item once it has lasted this long: a short one passes by itself
REVIEW_BLOCKED_AFTER = timedelta(hours=1)
NORTH_STAR_WINDOW = timedelta(days=14)     # how long after its write an entry counts as used
_PER_TURN = (".context/MEMORY.md", ".context/EVOLUTION.md", ".context/STEERING.md",
             ".context/USER.md", ".context/TOOLS.md")
_USED_KINDS = ("read_by_agent", "cited_as_evidence")


def _now(now: datetime | None) -> datetime:
    return now or datetime.now(timezone.utc)


def _parse(value: Any) -> datetime | None:
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None


def _rows(conn: sqlite3.Connection, sql: str, args: tuple = ()) -> list[tuple]:
    try:
        return conn.execute(sql, args).fetchall()
    except sqlite3.OperationalError:       # a table an older store does not have yet
        return []


def _owner(conn: sqlite3.Connection) -> dict[str, Any]:
    rows = _rows(conn, "SELECT epoch,pid,started_at FROM ingestion_owner WHERE id=1")
    if not rows:
        return {"pid": None, "alive": False, "started_at": None}
    epoch, pid, started = rows[0]
    return {"pid": int(pid), "epoch": int(epoch), "alive": _owner_alive(int(pid), started),
            "started_at": started}


def _windows() -> bool:
    return os.name == "nt"


def _same(a: str, b: str) -> bool:
    return os.path.normcase(os.path.realpath(a)) == os.path.normcase(os.path.realpath(b))


def _began_before(proc: Any, started_at: object) -> bool | None:
    """Whether *proc* started no later than the owner row's ``started_at`` (the owner took
    the lock after its process started; a process that took the pid later began after it)."""
    try:
        when = datetime.fromisoformat(str(started_at))
        if when.tzinfo is None:
            when = when.replace(tzinfo=timezone.utc)
        return proc.create_time() <= when.timestamp() + 2.0
    except Exception as exc:  # noqa: BLE001 - no usable time: unknown
        logger.debug("owner start time not comparable: %s", exc)
        return None


def _owner_alive(pid: int, started_at: object = None) -> bool | None:
    """Whether process *pid* is the live CDF owner, so a pid another process took after the
    owner died is not taken for it. On POSIX: it holds the owner lock file open
    (``state/ingestion_owner.lock``, flocked for its whole life: core/ingestion/owner). On
    Windows psutil does not list every open handle (it skips one it cannot name in time), so a
    missing match is no answer there: the process must have started before the owner row was
    written. None when unknown; a process whose open files cannot be read is judged the same
    way."""
    try:
        import psutil
        proc = psutil.Process(pid)
        if proc.status() == psutil.STATUS_ZOMBIE:
            return False
    except Exception as exc:  # noqa: BLE001 - gone (NoSuchProcess) or psutil missing
        if type(exc).__name__ in ("NoSuchProcess", "ZombieProcess"):
            return False
        logger.debug("owner liveness unknown: %s", exc)
        return None
    try:
        from config import get_app_data_dir
        lock = str(get_app_data_dir() / "state" / "ingestion_owner.lock")
        if any(_same(f.path, lock) for f in proc.open_files()):
            return True
        if not _windows():
            return False
    except Exception as exc:  # noqa: BLE001 - open files unreadable: its start time decides
        logger.debug("owner open files unreadable: %s", exc)
    return _began_before(proc, started_at)


def review_blocked(conn: sqlite3.Connection, *, now: datetime | None = None) -> str:
    """Why the session review has not reached the model for about an hour for a cause
    only the person can end, empty otherwise. A review job must wait, and then either:

    - its attempts since the newest S7 attempt that reached the model (a reply, ``ok``
      or ``no_unit``, or a failure of the review itself: only the review's own attempts
      count, other sources record attempts without calling the model) all failed to
      reach it, the first of them with no credentials or the region block
      (``unreachable.account_blocked``) at least ``REVIEW_BLOCKED_AFTER`` ago: its
      newest such error. A network blip inside that run keeps it; a network failure
      alone (ENOTFOUND) never starts it. A credentials failure from before the account
      answered again is over (``aws_account.failure_outdated``);
    - or an expired sign-in has kept the review from starting its CLI that long
      (``worker.credentials_hold``: no attempt is recorded then; the hold follows the
      readiness snapshot at each read, so a sign-in that works again ends it even while
      memory keeps the review from running)."""
    from core.aws_account import failure_outdated

    from .unreachable import account_blocked, model_unreachable
    from .worker import credentials_hold
    # a job claimed by the review (running) waits too: the preflight notes its hold then
    oldest = _rows(conn, "SELECT MIN(requested_at) FROM ingestion_s2_jobs "
                         "WHERE state IN ('queued','running')")
    waiting_since = _parse(oldest[0][0]) if oldest and oldest[0][0] else None
    # read on every pass, a review waiting or not: the hold follows the sign-in only as
    # often as it is read (it starts only while a review waits)
    held = credentials_hold(waiting=waiting_since is not None)
    if waiting_since is None:
        return ""
    current = _now(now)
    replied = _rows(conn, "SELECT MAX(COALESCE(finished_at, started_at)) FROM extraction_attempts "
                          "WHERE source='S7' AND status IN ('ok','no_unit')")
    since = (replied[0][0] if replied else None) or ""
    failures = _rows(conn, "SELECT COALESCE(finished_at, started_at), error FROM extraction_attempts "
                           "WHERE source='S7' AND status='failed' AND COALESCE(finished_at, started_at)>? "
                           "ORDER BY COALESCE(finished_at, started_at), rowid", (since,))
    unreached: list[tuple[str, str]] = []      # the newest run of failures that never reached it
    for at, error in reversed(failures):
        if not model_unreachable(str(error or "")):
            break                               # this one reached the model
        unreached.append((at, str(error)))
    blocked = [(at, error) for at, error in reversed(unreached)
               if (kind := account_blocked(error))
               and not (kind == "credentials" and failure_outdated(at))]
    first = _parse(blocked[0][0]) if blocked else None
    if first is not None and current - first >= REVIEW_BLOCKED_AFTER:
        return blocked[-1][1]
    # a hold older than the reviews waiting now has kept them from starting only since
    # they were requested (a re-requested job's request time is reset): each waits its hour
    if held is not None and current - max(held, waiting_since) >= REVIEW_BLOCKED_AFTER:
        # what ``held`` measures: when the sign-in was first read expired while a review waited
        return ("the session review cannot start: the model's credentials are unavailable "
                f"(the sign-in has read as expired since {held.strftime('%H:%M')} UTC)")
    return ""

def stalls(conn: sqlite3.Connection, *, now: datetime | None = None) -> list[str]:
    """What has stopped moving, one line each; empty when CDF is healthy."""
    return [line for line, _cause in stall_causes(conn, now=now)]


def stall_causes(conn: sqlite3.Connection, *, now: datetime | None = None) -> list[tuple[str, str]]:
    """``stalls`` with the known cause of each line: ``"account"`` for the session-review
    queue while ``review_blocked`` (the person's sign-in item says so; the line is not
    Swarm's to fix), ``"memory"`` for it while memory pressure holds the session lane or
    the review's CLI (``worker.memory_holds``, named in the line), ``""`` otherwise."""
    current = _now(now)
    before = (current - STUCK_AFTER).isoformat()
    out: list[tuple[str, str]] = []
    owner = _owner(conn)
    if owner["pid"] is None or owner["alive"] is False:
        out.append(("no live CDF owner: nothing is judged or written", ""))
    stuck = _rows(conn, "SELECT state,COUNT(*) FROM ingestion_units WHERE state IN ('judged','writing') "
                        "AND updated_at<? GROUP BY state", (before,))
    for state, count in stuck:
        out.append((f"{count} unit(s) {state} for over an hour", ""))
    candidates = _rows(conn, """SELECT COUNT(*) FROM ingestion_inbox i WHERE i.state='in_progress'
        AND COALESCE((SELECT MAX(u.updated_at) FROM ingestion_units u WHERE u.candidate_id=i.id),
                     i.created_at)<?""", (before,))
    if candidates and candidates[0][0]:
        out.append((f"{candidates[0][0]} candidate(s) in progress for over an hour", ""))
    due = _rows(conn, "SELECT MIN(COALESCE(next_attempt_at, requested_at)) FROM ingestion_s2_jobs "
                      "WHERE state='queued' AND COALESCE(next_attempt_at, requested_at)<?",
                ((current - JOB_OVERDUE_AFTER).isoformat(),))
    if due and due[0][0]:
        waited = current - (_parse(due[0][0]) or current)
        out.append(_review_queue(conn, current,
                                 f"a session job due {int(waited.total_seconds() // 60)} min ago has not started"))
    else:
        # a job postponed again and again (no memory, no credentials, the model not
        # reachable) moves its next attempt each time, so it is never "due" for long:
        # one first requested longer ago than any planned wait has not been reviewed
        from .s2_jobs import MAX_WAIT
        waiting = _rows(conn, "SELECT MIN(requested_at) FROM ingestion_s2_jobs WHERE state='queued' "
                              "AND requested_at<?",
                        ((current - MAX_WAIT - JOB_OVERDUE_AFTER).isoformat(),))
        if waiting and waiting[0][0]:
            waited = current - (_parse(waiting[0][0]) or current)
            out.append(_review_queue(conn, current,
                                     f"a session job requested {int(waited.total_seconds() // 3600)} h ago "
                                     "has not been reviewed"))
    running = _rows(conn, "SELECT COUNT(*) FROM ingestion_s2_jobs WHERE state='running' AND started_at<?",
                    (before,))
    if running and running[0][0]:
        out.append((f"{running[0][0]} session job(s) running for over an hour", ""))
    return out


def _review_queue(conn: sqlite3.Connection, current: datetime, line: str) -> tuple[str, str]:
    """A session-review queue stall *line* with its known cause named (``stall_causes``)."""
    from .unreachable import account_blocked
    from .worker import memory_holds
    holds = memory_holds()
    # the session lane's admission, or the spawn budget the review's CLI needs
    held = min((t for t in (holds.get("session"), holds.get("review_cli")) if t is not None),
               default=None)
    memory = (f"held by memory pressure since {held.strftime('%H:%M')} UTC"
              if held is not None else "")
    error = review_blocked(conn, now=current)
    if error:
        why = ("Bedrock refuses the call for the region it comes from"
               if account_blocked(error) == "region" else "the review cannot load AWS credentials")
        return f"{line} ({why}{'; ' + memory if memory else ''})", "account"
    if memory:
        return f"{line} ({memory})", "memory"
    return line, ""


def north_star(conn: sqlite3.Connection, *, now: datetime | None = None,
               window: timedelta = NORTH_STAR_WINDOW,
               project: str | None = None) -> dict[str, Any]:
    """Of the entries CDF wrote, how many were read or cited within *window* of the write.

    An entry is mature once *window* has passed since its write; only mature entries
    give the rate (a young one has not had its chance yet). Per store group: the files
    injected every turn, the project DDDs, and Knowledge. "Recalled" (shown by recall
    or ``knowledge find``) is reported apart from "used" (read with Read/Grep or
    ``knowledge get``, or cited as evidence). For the per-turn files, ``injected_now``
    counts the entries the current injection selection holds. *project* keeps only the
    entries written into that project's DDD (``Projects/<project>/``): a Brain's own
    written-then-used rate (Brain Eval)."""
    current = _now(now)
    from .writer import TODO_TARGET
    # a CDF todo's plan made a ToDo, not an entry
    writes = _rows(conn, "SELECT unit_id,target_path,created_at FROM ingestion_writes "
                         "WHERE op_kind='ingestion_unit' AND step='done' AND unit_id IS NOT NULL "
                         "AND target_path<>?", (TODO_TARGET,))
    uses: dict[tuple[str, str], list[tuple[str, datetime]]] = defaultdict(list)
    for anchor, kind, at in _rows(conn, "SELECT anchor,kind,at FROM unit_usage WHERE anchor LIKE '%#cand:%'"):
        path, _, identity = str(anchor).partition("#")
        unit_id = identity.rsplit("#cand:", 1)[-1] if "#cand:" in identity else ""
        when = _parse(at)
        if unit_id and when:
            uses[(path, unit_id)].append((str(kind), when))
    # a file injected every turn reaches judgment by being selected, not by being read
    injected: set[tuple[str, str]] = set()
    for file_path, anchors in _rows(conn, """SELECT s.file_path,s.selected_anchors FROM injection_selection s
            WHERE s.id=(SELECT MAX(id) FROM injection_selection t WHERE t.file_path=s.file_path)"""):
        try:
            import json
            values = json.loads(anchors)
        except (TypeError, ValueError):
            continue
        for anchor in values if isinstance(values, list) else ():
            path, _, identity = str(anchor).partition("#")
            if "#cand:" in identity:
                injected.add((path, identity.rsplit("#cand:", 1)[-1]))
    groups: dict[str, Counter] = defaultdict(Counter)
    prefix = f"Projects/{project}/" if project else None
    for unit_id, path, created in writes:
        if prefix is not None and not str(path or "").startswith(prefix):
            continue
        written = _parse(created)
        if written is None:
            continue
        group = ("per_turn" if path in _PER_TURN else "timeline" if path.endswith("TIMELINE.md")
                 else "ddd" if path.startswith("Projects/") else "knowledge")
        counter = groups[group]
        mature = current - written >= window
        stage = "mature" if mature else "young"
        counter[f"{stage}_written"] += 1
        events = [(kind, when) for kind, when in uses.get((path, unit_id), ())
                  if when >= written and (not mature or when <= written + window)]
        if any(kind in _USED_KINDS for kind, _ in events):
            counter[f"{stage}_used"] += 1
        if any(kind == "recall_injected" for kind, _ in events):
            counter[f"{stage}_recalled"] += 1
        if group == "per_turn" and (path, unit_id) in injected:
            counter["injected_now"] += 1
    result: dict[str, Any] = {"window_days": window.days, "groups": {}}
    total = Counter()
    for group, counter in sorted(groups.items()):
        total.update(counter)
        result["groups"][group] = dict(counter)
    mature = total["mature_written"]
    result["mature_written"] = mature
    result["mature_used"] = total["mature_used"]
    result["used_rate"] = round(total["mature_used"] / mature, 3) if mature else None
    result["young_written"] = total["young_written"]
    result["young_used_so_far"] = total["young_used"]
    return result


def status(conn: sqlite3.Connection, *, now: datetime | None = None) -> dict[str, Any]:
    """One snapshot of CDF (see the module docstring)."""
    current = _now(now)
    day = current.date().isoformat()
    since = (current - timedelta(hours=24)).isoformat()
    jobs = dict(_rows(conn, "SELECT state,COUNT(*) FROM ingestion_s2_jobs GROUP BY state"))
    due = _rows(conn, "SELECT MIN(COALESCE(next_attempt_at, requested_at)) FROM ingestion_s2_jobs "
                      "WHERE state='queued' AND COALESCE(next_attempt_at, requested_at)<=?",
                (current.isoformat(),))
    oldest_due = _parse(due[0][0]) if due and due[0][0] else None
    return {
        "at": current.isoformat(),
        "owner": _owner(conn),
        "stalls": stalls(conn, now=current),
        "session_jobs": {"by_state": jobs,
                         "oldest_due_wait_minutes": (int((current - oldest_due).total_seconds() // 60)
                                                     if oldest_due else None)},
        "extraction_24h": dict(_rows(conn, "SELECT status,COUNT(*) FROM extraction_attempts "
                                           "WHERE started_at>=? GROUP BY status", (since,))),
        "units": dict(_rows(conn, "SELECT state,COUNT(*) FROM ingestion_units GROUP BY state")),
        "poison_by_error": dict(_rows(conn, "SELECT COALESCE(error_class,reason,'-'),COUNT(*) "
                                            "FROM ingestion_units WHERE state='failed_poison' "
                                            "GROUP BY 1 ORDER BY 2 DESC")),
        "events_unresolved": dict(_rows(conn, "SELECT kind,COUNT(*) FROM ingestion_events "
                                              "WHERE resolved=0 GROUP BY kind")),
        "writes_today": dict(_rows(conn, "SELECT target_path,COUNT(*) FROM ingestion_writes "
                                         "WHERE op_kind='ingestion_unit' AND step='done' "
                                         "AND created_at>=? GROUP BY target_path ORDER BY 2 DESC",
                                   (day,))),
        "model_today": {source: {"calls": calls, "input_tokens": tin, "output_tokens": tout}
                        for source, calls, tin, tout in _rows(
                            conn, "SELECT source,calls,input_tokens,output_tokens FROM "
                                  "ingestion_llm_usage WHERE utc_day=?", (day,))},
        "north_star": north_star(conn, now=current),
    }


def render(snapshot: dict[str, Any]) -> str:
    """The snapshot as a few lines a person reads at a glance."""
    owner = snapshot["owner"]
    jobs = snapshot["session_jobs"]
    star = snapshot["north_star"]
    lines = [
        "CDF " + ("needs attention:" if snapshot["stalls"] else "is moving."),
        *[f"  ! {line}" for line in snapshot["stalls"]],
        f"owner: pid {owner['pid']} ({'alive' if owner['alive'] else 'not running' if owner['alive'] is False else 'unknown'})",
        f"session jobs: {jobs['by_state'] or 'none'}"
        + (f"; oldest due waited {jobs['oldest_due_wait_minutes']} min" if jobs["oldest_due_wait_minutes"] is not None else ""),
        f"extraction (24h): {snapshot['extraction_24h'] or 'none'}",
        f"units: {snapshot['units'] or 'none'}",
    ]
    if snapshot["poison_by_error"]:
        lines.append(f"poisoned by error: {snapshot['poison_by_error']}")
    if snapshot["events_unresolved"]:
        lines.append(f"unresolved events: {snapshot['events_unresolved']}")
    lines.append(f"written today: {snapshot['writes_today'] or 'nothing'}")
    lines.append(f"model calls today: {snapshot['model_today'] or 'none'}")
    rate = star["used_rate"]
    lines.append(
        f"north star: of {star['mature_written']} entries written over {star['window_days']} days ago, "
        f"{star['mature_used']} were read or cited within {star['window_days']} days"
        + (f" ({rate:.0%})" if rate is not None else "")
        + f"; {star['young_written']} younger, {star['young_used_so_far']} used so far")
    for group, counts in star["groups"].items():
        lines.append(f"  {group}: {counts}")
    return "\n".join(lines)
