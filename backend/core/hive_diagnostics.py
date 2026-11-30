"""hive_diagnostics — why a Hive run's session stopped, read from its Hive over SSM.

Design: docs/design/2026-11-02-swarm-out-hive-deaths-diagnostics-states.md §2.

When a run's Hive session dies, the Host sees only effects (an exit code, a probe that
does not answer). The cause is on the Hive: the kernel's OOM killer, systemd stopping
the service, memory. ``read(dispatch_id)`` reads it with ONE fixed, read-only script sent
by SSM Run Command, the channel the Host already uses for updates and health
(hive/provisioner). SSM, not an HTTP route on the Hive: the case that matters is the
daemon being down or restarting, when no route answers.

Safety. The script runs as root on the Hive, so it is fixed text: the only values put
into it are two timestamps this module formats from datetimes it parsed, and the run's
session id, which must match ``SESSION_ID_RE`` (no leading ``-``, so it can never read
as an option, and no shell character). Nothing a caller sends reaches it: a caller gives
a dispatch id, and everything else comes from the Host's own records. Only the SwarmAI
account's ``manage`` session is used (hive.accounts.session_for); a Hive in another
account answers ``not_reachable`` without SSM. The text that comes back is Hive-written
and untrusted (the CLI frames it as data).

Output. SSM returns at most 24,000 characters of standard output, so the script keeps
each section within its own byte budget (the whole under 20 KB): a section keeps its
newest WHOLE lines and says how many it left out. Sections, in order: ``state`` (the
service's memory settings and restarts, ``free``, ``uptime``), ``systemd`` (systemd's own
lines for the unit: failures, stops, starts), ``kernel`` (OOM killer lines), ``service``
(the daemon's memory samples and warnings, ``disconnect_all``, startup) and ``session``
(the daemon's lines naming this run's session, without uvicorn access lines, which name
it on every records poll). ``findings`` is a deterministic list built from them, no
model: ``oom_kill``, ``service_stopped`` (one per stop), ``session_error``, or
``none_seen``. A repeat within ``CACHE_S`` returns the kept answer without SSM.

An Elastic Workers (AgentCore) round has no machine to send a command to: its runtime
writes to CloudWatch Logs, so ``read`` asks the round's carrier for that session's log events
(core/carriers/agentcore ``log_events``, through the location's account session) in the
round's window (its start to the end of its lifetime, or now), and gives them as a
``session`` section in the same shape (without HTTP access lines answered 1xx-3xx: the supervisor's
health pings share the session's stream; the carrier drops and counts them as it reads, so
they never fill its event cap), plus a ``backend`` section of the backend's own lines (the
supervisor copies backend.log to its output with ``BACKEND_PREFIX``), its ``findings`` from
the same rules (``session_error`` with the last lines, or ``none_seen``). The round's
``bridge/<sid>/state.json`` comes too (``round_state``: state, exit, restarting, at, rescue
and the backend log's tail, ``round_state_view``; one summary line in ``state``), also when
no log line can be read. A runtime with no log group, or CloudWatch refusing the read,
answers ``not_reachable`` with the reason.

Public: ``read``, ``script``, ``findings``, ``parse``, ``round_state_view``, ``SESSION_ID_RE``,
``ACCESS_RE``.
"""
from __future__ import annotations

import asyncio
import logging
import re
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

logger = logging.getLogger(__name__)

#: a session id as the Hive writes it, safe to put in a root shell script: starts with a
#: letter or digit (never an option), then only letters, digits, ``_`` and ``-``
SESSION_ID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{7,79}")
CACHE_S = 60
#: each section's byte budget on the Hive (newest whole lines within it); with the
#: section headers the whole stays under 20 KB, below SSM's 24,000-character output limit
BUDGETS = (("state", 2000), ("systemd", 3000), ("kernel", 3000), ("service", 4000), ("session", 7000))
MAX_OUTPUT = 20_000
#: the window around the run the journals are read for
PAD = timedelta(minutes=5)
SSM_TIMEOUT_S = 60
POLL_S = 2

#: reads running at once (each is a root command on a Hive and a worker thread here for
#: up to about 90 s); above it a read answers ``busy``
MAX_READS = 2

_cache: dict[str, tuple[float, dict]] = {}
#: the read running for a dispatch id: a second caller waits for it instead of sending
#: its own command (one event loop: the daemon's)
_inflight: dict[str, "asyncio.Future"] = {}


class NotReachable(Exception):
    """The Hive cannot be read now; the message says why."""


def _ts(t: datetime) -> str:
    return t.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


# The script, as pinned text. ``{since}`` / ``{until}`` / ``{sid}`` are the only holes;
# ``script`` fills them after checking each. A section prints ``@@ <name> <total> <kept>``
# then its kept lines, newest last.
_TEMPLATE = r"""set +u
export LC_ALL=C
S='{since} UTC'
U='{until} UTC'
SID='{sid}'
T=$(mktemp -d) || exit 1
trap 'rm -rf "$T"' EXIT
{{ systemctl show swarmai-hive -p MemoryMax,MemoryCurrent,OOMPolicy,NRestarts,ActiveEnterTimestamp,Result; free -m; uptime; }} > "$T/state" 2>&1
journalctl -u swarmai-hive _PID=1 --since "$S" --until "$U" --no-pager -o short-iso > "$T/systemd" 2>/dev/null
journalctl -k --since "$S" --until "$U" --no-pager -o short-iso 2>/dev/null | grep -iE 'oom-kill|killed process|out of memory' > "$T/kernel"
journalctl -u swarmai-hive --since "$S" --until "$U" --no-pager -o short-iso 2>/dev/null > "$T/all"
grep -E 'lifecycle_manager\.memory_(sample|warning)|disconnect_all|Application startup complete|Started server process' "$T/all" > "$T/service"
grep -F -- "$SID" "$T/all" | grep -vE 'HTTP/1\.[01]" [0-9]{{3}}|uvicorn\.access' > "$T/session"
for pair in {budgets}; do
  n=${{pair%%:*}}; b=${{pair##*:}}
  total=$(( $(wc -l < "$T/$n") ))
  tac "$T/$n" | awk -v b="$b" '{{ c += length($0) + 1; if (c > b) exit; print }}' | tac > "$T/$n.kept"
  echo "@@ $n $total $(( $(wc -l < "$T/$n.kept") ))"
  cat "$T/$n.kept"
done
"""


def script(session_id: str, since: datetime, until: datetime) -> str:
    """The script for one run, or ValueError before anything is sent."""
    if not isinstance(session_id, str) or not SESSION_ID_RE.fullmatch(session_id):
        raise ValueError("not a session id this read can use")
    if not (isinstance(since, datetime) and isinstance(until, datetime)) or since >= until:
        raise ValueError("the window must be two datetimes, the first earlier")
    budgets = " ".join(f"{n}:{b}" for n, b in BUDGETS)
    return _TEMPLATE.format(since=_ts(since), until=_ts(until), sid=session_id, budgets=budgets)


_HEAD_RE = re.compile(r"@@ (\w+)\s+(\d+)\s+(\d+)")


def parse(output: str) -> dict[str, dict]:
    """The sections of the script's output: ``{name: {"lines", "total", "omitted"}}``."""
    sections: dict[str, dict] = {}
    cur: Optional[dict] = None
    for line in (output or "").splitlines():
        m = _HEAD_RE.fullmatch(line.strip())
        if m and m.group(1) in dict(BUDGETS):
            total, kept = int(m.group(2)), int(m.group(3))
            cur = sections[m.group(1)] = {"lines": [], "total": total, "omitted": max(0, total - kept)}
        elif cur is not None:
            cur["lines"].append(line)
    return sections


_TIME_RE = re.compile(r"^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})")
_KILLED_RE = re.compile(r"Killed process (\d+) \(([^)]*)\).*?anon-rss:(\d+)kB")
_MEMCG_RE = re.compile(r"oom_memcg=([^,\s]+)")
_FAILED_RE = re.compile(r"Failed with result '([^']+)'")
_STOPPED_RE = re.compile(r"\bStopped\b")
_ERROR_RE = re.compile(r"\b(?:ERROR|CRITICAL)\b|stream_error|exit code \d+")
#: an HTTP access-log line answered 1xx-3xx ('"GET /ping HTTP/1.1" 200 -'): the AgentCore
#: supervisor answered the runtime's health ping every few seconds on the session's own
#: stream (and the backend's uvicorn logs the supervisor's busy check), so these lines
#: would fill the budget (EC2's script leaves uvicorn's access lines out the same way). A
#: 4xx or 5xx answer is kept: a refused or failed request is a finding. The AgentCore
#: carrier drops them as it reads each CloudWatch page (core/carriers/agentcore
#: ``_read_logs``), before its event cap.
ACCESS_RE = re.compile(r'"(?:GET|POST|PUT|PATCH|DELETE|HEAD|OPTIONS) \S+ HTTP/[\d.]+" ([1-3]\d\d)\b')


def _time(line: str) -> Optional[str]:
    m = _TIME_RE.match(line)
    return m.group(1) if m else None


def _seconds(at: Optional[str]) -> Optional[float]:
    try:
        return datetime.strptime(at or "", "%Y-%m-%dT%H:%M:%S").timestamp()
    except ValueError:
        return None


def findings(sections: dict[str, dict]) -> list[dict]:
    """What the sections show, deterministically (the design's §2 list)."""
    out: list[dict] = []
    memcg = None
    for line in sections.get("kernel", {}).get("lines", []):
        m = _MEMCG_RE.search(line)
        if m:
            memcg = m.group(1)
        k = _KILLED_RE.search(line)
        if k:
            out.append({"kind": "oom_kill", "at": _time(line), "pid": int(k.group(1)), "victim": k.group(2),
                        "rss_mb": round(int(k.group(3)) / 1024), "memcg": memcg})
    failed_at: list[float] = []
    for line in sections.get("systemd", {}).get("lines", []):
        f = _FAILED_RE.search(line)
        at = _time(line)
        if f:
            out.append({"kind": "service_stopped", "at": at, "result": f.group(1)})
            s = _seconds(at)
            if s is not None:
                failed_at.append(s)
        elif _STOPPED_RE.search(line):
            s = _seconds(at)
            # the "Stopped" systemd writes after a failure belongs to that failure
            if s is None or not any(0 <= s - t <= 60 for t in failed_at):
                out.append({"kind": "service_stopped", "at": at, "result": "stopped"})
    errors = [line for line in sections.get("session", {}).get("lines", []) if _ERROR_RE.search(line)]
    if errors:
        out.append({"kind": "session_error", "count": len(errors), "last": errors[-5:]})
    return out or [{"kind": "none_seen"}]


async def _target(dispatch_id: str) -> dict[str, Any]:
    """Where and what to read for a run, from the Host's own records; NotReachable when
    its Hive cannot be read now."""
    from core import swarm_out, swarm_out_results
    from database import db
    from hive import accounts
    from hive.provisioner import HiveProvisioner
    row = await asyncio.to_thread(swarm_out._log_row_of, dispatch_id)
    sid = row.get("session_id")
    if not sid:
        raise NotReachable("no_session: the Hive never named this run's session")
    if not SESSION_ID_RE.fullmatch(str(sid)):
        raise ValueError("not a session id this read can use")
    # the machine of the run's current round, on a carrier whose machine logs can be read
    # (the EC2 carrier: SSM and the journal; design 2026-11-20-swarm-out-multi-carrier §4.5)
    from core.carriers import registry
    from core.carriers.base import DIAGNOSTICS, current_handle
    handle = current_handle(row)
    try:
        car = registry.carrier(handle.carrier)
    except KeyError:
        car = None
    if car is None or DIAGNOSTICS not in getattr(car, "duties", ()):
        raise NotReachable(f"no_diagnostics: a {handle.carrier} run's machine logs are not read here")
    if not handle.location_id:
        raise NotReachable("hive_gone: the run's record names no Hive")
    p = HiveProvisioner(db.db_path)
    try:
        inst = await p._get_instance(handle.location_id)
    except ValueError:
        raise NotReachable("hive_gone: the Hive is no longer in this Host's store") from None
    if inst.get("status") != "running":
        raise NotReachable(f"hive_not_running: the Hive is {inst.get('status')}")
    if not inst.get("ec2_instance_id") or not inst.get("region"):
        raise NotReachable("hive_incomplete: the Hive's record has no machine to read")
    try:
        acct = await p._get_account(inst["account_ref"])
    except ValueError:
        raise NotReachable("no_account: the Hive's account is not in this Host's store") from None
    try:
        session = await asyncio.to_thread(accounts.session_for, acct, inst["region"], "manage")
    except accounts.ACCOUNT_ERRORS as e:
        raise NotReachable(f"other_account: {str(e)[:200]}") from None
    from core.swarm_out_settle import _final
    kept = await asyncio.to_thread(swarm_out_results.load, dispatch_id) or {}
    res = kept.get("result") if isinstance(kept.get("result"), dict) else {}
    recs = kept.get("records") if isinstance(kept.get("records"), dict) else {}
    times = [t for t in (_parse(row.get("sent_at")), _parse(res.get("ended_at")), _parse(recs.get("last_at"))) if t]
    now = datetime.now(timezone.utc)
    since = (_parse(row.get("sent_at")) or now - timedelta(hours=1)) - PAD
    # a run whose result is not final (still running, cut off, its Hive silent) may have
    # died after its last record: read up to now. A final result's run: up to its last
    # activity, so later runs on the same Hive do not crowd its lines out of the budgets
    until = now if not _final(res or None) else min(now, max(times or [now]) + PAD)
    if until <= since:
        until = now
    return {"hive": row.get("hive") or inst.get("name"), "region": inst["region"],
            "ec2_id": inst["ec2_instance_id"], "session": session, "session_id": sid,
            "since": since, "until": until}


async def _carrier_reader(dispatch_id: str) -> Optional[tuple[dict, Any, Any]]:
    """(row, current round, carrier) when the run's current round is on a carrier that
    reads its own machine logs (the diagnostics duty and ``log_events``: Elastic Workers),
    else None (the SSM read, ``_target``, decides)."""
    from core import swarm_out
    from core.carriers import registry
    from core.carriers.base import DIAGNOSTICS, current_handle
    row = await asyncio.to_thread(swarm_out._log_row_of, dispatch_id)
    handle = current_handle(row)
    try:
        car = registry.carrier(handle.carrier)
    except KeyError:
        return None
    if DIAGNOSTICS in getattr(car, "duties", ()) and getattr(car, "log_events", None) is not None:
        return row, handle, car
    return None


#: the session section's byte budget for a carrier's log lines (as the SSM script's)
CARRIER_BUDGET = dict(BUDGETS)["session"]
#: the backend's own log lines, as the AgentCore supervisor copies them to its output
#: (hive/agentcore/supervisor.py ``BACKEND_PREFIX``): their own section, with the EC2
#: daemon section's budget, so neither kind of line crowds the other out
BACKEND_PREFIX = "backend: "
BACKEND_BUDGET = dict(BUDGETS)["service"]
#: the round's state.json as diagnose shows it: its log tail's newest lines, within bytes
STATE_TAIL_LINES = 40
STATE_TAIL_BYTES = 4000
STATE_RESCUE_MAX = 600
#: control, format and bidi characters dropped from worker text before it is shown
_CONTROL_RE = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f\u061c\u200b-\u200f\u202a-\u202e"
                         r"\u2060-\u2064\u2066-\u2069\ufeff]")
#: one tail line of state.json at most, in bytes (a long traceback line is cut, never lost)
STATE_TAIL_LINE_BYTES = STATE_TAIL_BYTES // 4
#: one log line at most, in bytes (the session budget: a line longer is cut to it)
LOG_LINE_BYTES = CARRIER_BUDGET // 2


def _newest(lines: list[str], budget: int) -> list[str]:
    """The newest whole lines within *budget* bytes, oldest first."""
    kept: list[str] = []
    used = 0
    for line in reversed(lines):
        used += len(line.encode("utf-8")) + 1
        if used > budget:
            break
        kept.append(line)
    kept.reverse()
    return kept


def _one_line(v: Any, cap: int) -> str:
    """Worker text on one line: control and bidi characters dropped, whitespace collapsed,
    at most *cap* bytes (cut on a character boundary)."""
    text = " ".join(_CONTROL_RE.sub(" ", str(v)).split())
    raw = text.encode("utf-8")
    return text if len(raw) <= cap else raw[:cap].decode("utf-8", errors="ignore")


def round_state_view(st: Any) -> Optional[dict]:
    """What diagnose shows of a round's state.json (worker text, shown as data): its
    ``state``, ``exit``, ``restarting``, ``at`` and ``rescue`` (compact, cut), and its
    ``log_tail`` as at most its newest STATE_TAIL_LINES lines within STATE_TAIL_BYTES,
    each on one line. None for anything that is not an object."""
    if not isinstance(st, dict):
        return None
    out: dict[str, Any] = {}
    for k in ("state", "exit", "restarting", "at"):
        v = st.get(k)
        if isinstance(v, bool) or v is None or isinstance(v, (int, float)):
            out[k] = v
        else:
            out[k] = _one_line(v, 80)
    if "rescue" in st:
        try:
            import json
            out["rescue"] = _one_line(json.dumps(st["rescue"], ensure_ascii=False, sort_keys=True),
                                      STATE_RESCUE_MAX)
        except (TypeError, ValueError):
            out["rescue"] = None
    tail = st.get("log_tail")
    lines = [_one_line(x, STATE_TAIL_LINE_BYTES) for x in tail.splitlines()] if isinstance(tail, str) else []
    out["log_tail"] = _newest([x for x in lines if x][-STATE_TAIL_LINES:], STATE_TAIL_BYTES)
    return out


def _state_lines(view: Optional[dict], error: Optional[str]) -> list[str]:
    if error:
        return [f"state.json not read: {error}"]
    if view is None:
        return ["state.json: none"]
    words = " ".join(f"{k}={view.get(k)}" for k in ("state", "exit", "restarting", "at") if k in view)
    return [f"state.json: {words}"] + ([f"rescue: {view['rescue']}"] if view.get("rescue") else [])


async def _read_carrier(dispatch_id: str, row: dict, handle: Any, car: Any) -> dict[str, Any]:
    """Why an Elastic Workers round stopped, from its state.json and its CloudWatch log
    lines: those naming the round's runtime session or its chat session, in the round's
    window (the supervisor's and, in their own section, the backend's)."""
    sid = handle.run_ref
    if not isinstance(sid, str) or not SESSION_ID_RE.fullmatch(sid):
        raise ValueError("not a session id this read can use")
    terms = [sid] + [x for x in (handle.session,) if isinstance(x, str) and SESSION_ID_RE.fullmatch(x)
                     and x != sid]
    now = time.time()
    opened = handle.opened_at if isinstance(handle.opened_at, (int, float)) else None
    since = (opened if opened is not None else (_parse(row.get("sent_at")) or datetime.now(timezone.utc)
                                                 - timedelta(hours=1)).timestamp()) - PAD.total_seconds()
    end_at = getattr(car, "writes_end_at", None)
    last = end_at(handle) if end_at is not None else None
    until = min(now, last) if last is not None else now
    if until <= since:
        until = now
    # the round's state.json first: what its supervisor said last (a crash, its exit, the
    # rescue, the backend log's tail), shown even when no log line can be read
    view, state_error = None, None
    reader = getattr(car, "round_state", None)
    if reader is not None:
        try:
            view = round_state_view(await reader(handle))
        except Exception as e:  # noqa: BLE001 — the log lines are still read
            state_error = str(e)[:200] or type(e).__name__
    said = {"state": _state_lines(view, state_error), "round_state": view} if reader is not None else {}
    try:
        got = await car.log_events(handle, since, until, terms)
    except ValueError:
        raise                                    # a session id the read cannot use: nothing sent
    except Exception as e:  # noqa: BLE001 — the carrier's message says why (safe to show)
        return {"dispatch_id": dispatch_id, "reachable": False, **said,
                "reason": f"logs_failed: {str(e)[:200] or type(e).__name__} (the SwarmAI account's identity "
                          "reads them with logs:DescribeLogGroups, logs:DescribeLogStreams and "
                          "logs:FilterLogEvents)"}
    if not got.get("groups"):
        return {"dispatch_id": dispatch_id, "reachable": False, **said,
                "reason": "no_log_group: the Elastic Workers runtime has no CloudWatch log group "
                          "(/aws/bedrock-agentcore/runtimes/...) to read"}
    events = got.get("events") or []
    read = len(events)
    lines: list[str] = []                        # oldest first, both kinds
    session: list[str] = []
    backend: list[str] = []
    for e in events:
        msg = _one_line(e.get("message") or "", LOG_LINE_BYTES)
        if ACCESS_RE.search(msg):
            continue                             # a carrier that did not drop them as it read
        line = f"{datetime.fromtimestamp(e['at'] / 1000, timezone.utc).strftime('%Y-%m-%dT%H:%M:%S')} {msg}"
        lines.append(line)
        (backend if msg.startswith(BACKEND_PREFIX) else session).append(line)
    access = read - len(lines) + int(got.get("access_dropped") or 0)
    # events read but not kept (past LOG_EVENTS_MAX) are older than every kept one, of
    # either kind: counted on their own, in neither section
    older = max(0, int(got.get("total") or 0) - read)
    kept = _newest(session, CARRIER_BUDGET)
    kept_backend = _newest(backend, BACKEND_BUDGET)
    sections = {"session": {"lines": kept, "total": len(session),
                            "omitted": len(session) - len(kept), "access_lines_dropped": access},
                "backend": {"lines": kept_backend, "total": len(backend),
                            "omitted": len(backend) - len(kept_backend)}}
    win = {"since": datetime.fromtimestamp(since, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
           "until": datetime.fromtimestamp(until, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}
    # every line read is the round's own: errors are counted over all of them, not only
    # the kept ones (the EC2 script's session section is cut on the Hive the same way)
    errors = [x for x in lines if _ERROR_RE.search(x)]
    found = [{"kind": "session_error", "count": len(errors), "last": errors[-5:]}] if errors else [{"kind": "none_seen"}]
    return {"dispatch_id": dispatch_id, "reachable": True, "hive": row.get("hive"), "carrier": handle.carrier,
            "session_id": sid, "window": win, "state": [], **said, "sections": sections, "findings": found,
            "log_groups": list(got.get("groups") or []), "older_lines_not_kept": older,
            # the read stopped at its budget before the window's start: older lines were not read
            "truncated": bool(got.get("truncated")), "hive_written": True, "cached": False}


def _parse(v: Any) -> Optional[datetime]:
    if not isinstance(v, str) or not v:
        return None
    try:
        t = datetime.fromisoformat(v.replace("Z", "+00:00"))
    except ValueError:
        return None
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)


def _ssm_run(session: Any, region: str, ec2_id: str, text: str) -> str:
    """Send the script and wait for its output. Bounded twice: the script stops on the
    Hive after ``SSM_TIMEOUT_S`` (``executionTimeout``; ``TimeoutSeconds`` is only how
    long SSM tries to deliver it), and this stops polling a little after that. Raises
    NotReachable when SSM refuses, fails or times out."""
    ssm = session.client("ssm", region_name=region)
    try:
        cid = ssm.send_command(InstanceIds=[ec2_id], DocumentName="AWS-RunShellScript",
                               Parameters={"commands": [text], "executionTimeout": [str(SSM_TIMEOUT_S)]},
                               TimeoutSeconds=SSM_TIMEOUT_S,
                               Comment="SwarmAI read-only diagnostics")["Command"]["CommandId"]
    except Exception as e:  # noqa: BLE001 — boto raises many kinds; the reason is told
        raise NotReachable(f"ssm_failed: {type(e).__name__}") from None
    deadline = time.monotonic() + SSM_TIMEOUT_S + 30
    while time.monotonic() < deadline:
        time.sleep(POLL_S)
        try:
            r = ssm.get_command_invocation(CommandId=cid, InstanceId=ec2_id)
        except Exception as e:  # noqa: BLE001 — the invocation may not exist for a moment
            if type(e).__name__ == "InvocationDoesNotExist":
                continue
            raise NotReachable(f"ssm_failed: {type(e).__name__}") from None
        if r.get("Status") == "Success":
            return r.get("StandardOutputContent") or ""
        if r.get("Status") in ("Failed", "Cancelled", "TimedOut"):
            raise NotReachable(f"ssm_failed: the command {r.get('Status')}")
    raise NotReachable("ssm_failed: no answer within the time")


async def read(dispatch_id: str) -> dict[str, Any]:
    """Why a run's Hive session stopped, from its Hive. ``reachable`` False with a
    ``reason`` when it cannot be read now (``busy`` when MAX_READS already run);
    ValueError for a session id this read cannot use (nothing is sent). Callers of the
    same run while its read runs share that read."""
    hit = _cache.get(dispatch_id)
    if hit and time.monotonic() - hit[0] < CACHE_S:
        return {**hit[1], "cached": True}
    running = _inflight.get(dispatch_id)
    if running is not None:
        return {**(await asyncio.shield(running)), "cached": True}
    if len(_inflight) >= MAX_READS:
        return {"dispatch_id": dispatch_id, "reachable": False,
                "reason": f"busy: {MAX_READS} reads already run; try again in a minute"}
    fut = asyncio.get_running_loop().create_future()
    _inflight[dispatch_id] = fut
    try:
        out = await _read(dispatch_id)
    except BaseException as e:
        fut.set_exception(e)
        fut.exception()                     # retrieved: no "never retrieved" warning
        raise
    else:
        fut.set_result(out)
        return out
    finally:
        _inflight.pop(dispatch_id, None)


async def _read(dispatch_id: str) -> dict[str, Any]:
    try:
        own = await _carrier_reader(dispatch_id)
        if own is not None:
            out = await _read_carrier(dispatch_id, *own)
            if out.get("reachable"):
                _cache[dispatch_id] = (time.monotonic(), out)
            return out
        t = await _target(dispatch_id)
        text = script(t["session_id"], t["since"], t["until"])
        output = await asyncio.to_thread(_ssm_run, t["session"], t["region"], t["ec2_id"], text)
    except NotReachable as e:
        return {"dispatch_id": dispatch_id, "reachable": False, "reason": str(e)}
    sections = parse(output[:MAX_OUTPUT + 4000])
    state = sections.pop("state", {"lines": [], "omitted": 0})
    out = {"dispatch_id": dispatch_id, "reachable": True, "hive": t["hive"], "session_id": t["session_id"],
           "window": {"since": t["since"].strftime("%Y-%m-%dT%H:%M:%SZ"),
                      "until": t["until"].strftime("%Y-%m-%dT%H:%M:%SZ")},
           "state": state["lines"], "sections": sections,
           "findings": findings(sections), "hive_written": True, "cached": False}
    _cache[dispatch_id] = (time.monotonic(), out)
    return out
