"""hive_diagnostics — why a Hive run's session stopped, read from its Hive (over SSM, SSH or
CloudWatch Logs, by the machine it ran on).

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
each section within its own byte budget (the whole under 22 KB): a section keeps its
newest WHOLE lines and says how many it left out. Sections, in order: ``state`` (the
service's memory settings and restarts, ``free``, ``uptime``), ``systemd`` (systemd's own
lines for the unit: failures, stops, starts), ``kernel`` (OOM killer lines), ``service``
(the daemon's memory samples and warnings, ``disconnect_all``, startup), ``memory`` (apart, so
that later samples do not push them out: the samples that show a jump, the last one before
each start, commands ended for memory, stops and starts), ``ends`` (the
lines in which SwarmAI ended this session, ``ENDS_RE``, apart so that a session that went on
working does not push its own end out of the budget) and ``session``
(the daemon's lines naming this run's session, without uvicorn access lines, which name
it on every records poll). ``findings`` is a deterministic list built from them, no
model: ``oom_kill``, ``service_stopped`` (one per stop), ``ended_by_swarmai`` (one per time
SwarmAI itself ended the session's process or turn, with its ``cause``: ``_ended``),
``memory_surge`` (the backend's memory shot up and its log then broke off: the machine stood
still or died before anything could say why, ``_memory_surge``), ``session_error``, or
``none_seen``. A command SwarmAI ended because the machine ran out of memory
(core/command_memory) is an ``oom_kill`` with ``by`` ``swarmai``. A repeat within ``CACHE_S`` returns the kept answer
without SSM. Every line is cleaned before it is returned or judged (``_clean``):
credential-shaped values replaced, terminal colours and control characters dropped. A section
is read by the count its header gives, so no text in a log line can pass for a header.

An SSH machine (a Cloud Desktop) is read over SSH, the connection its installs, updates and
health looks use (core/carriers/ssh ``run_script``), so it works while the Hive's backend is
down. ``MACHINE_SCRIPT`` is fixed text too; the session id and the window are its quoted
arguments. It reads the Hive's own log files (``backend.log`` and its rotated ones), writes
nothing (the machine's disk may be full), and gives the same shape: ``state`` (the container,
its cgroup's ``oom_kill`` count, memory), ``starts`` (the backend's stops and starts),
``service`` (memory pressure, commands ended for it, and the samples that show a jump), ``ends`` and ``session`` (this session's errors, warnings and
state changes). The cgroup
count is the container's since it started: its ``oom_kill`` finding has ``count`` and
``since``, no victim. A log whose oldest line is newer than the window's start says
``truncated``; one that does not reach the window at all, or no log, is ``reachable`` False.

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

Public: ``read``, ``script``, ``MACHINE_SCRIPT``, ``findings``, ``parse``, ``round_state_view``, ``SESSION_ID_RE``,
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
#: section headers the whole stays under 22 KB, below SSM's 24,000-character output limit
BUDGETS = (("state", 2000), ("systemd", 3000), ("kernel", 3000), ("service", 2200), ("memory", 1800), ("ends", 2500),
           ("session", 7000))
MAX_OUTPUT = 22_000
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


#: the lines in which SwarmAI ends a session's process or turn (``_ENDED``), a Stop asked, and
#: the process going down (which says an announced end happened): one expression for both
#: scripts' ``grep -E`` / awk (no quote, slash or brace in it)
ENDS_RE = (r"lifecycle\.(streaming_pressure_kill|streaming_rss_kill) "
           r"|lifecycle\.memory_pressure_tier1: .* evicting IDLE session "
           r"|lifecycle\.proactive_rss_restart session=[^ ]* rss="
           r"|session_unit\.(force_unstick|force_unstick_circuit_breaker|force_unstick_waiting_input"
           r"|tool_hang_escalate|output_liveness_timeout|init_timeout|streaming_timeout|steer_never_read"
           r"|retry_stopped|stop_background|interrupt_recycle|interrupt timed out|interrupt failed) "
           r"|session_unit\.transition .* to=(dead|cold) "
           r"|lifecycle_manager\.(ttl_kill|orphan_reap) |session_router\.evict |Received stop request for session ")

#: a jump in the backend's memory (all its sessions' processes, sampled once a minute): to at
#: least this much, and at least this many times what it was within SURGE_WITHIN_S
SURGE_MB = 2500
SURGE_TIMES = 2
SURGE_WITHIN_S = 300

#: awk, for both scripts: ``sample(line)`` keeps, through the script's own ``keep(line)``, the
#: memory samples that show a jump (``_memory_surge``'s rule against the lowest of the five
#: before it, about SURGE_WITHIN_S) with the one it jumped from. Every sample would push what
#: matters out of the section's budget within minutes
_SAMPLES_AWK = r"""function once(line) { if (!(line in kept)) { kept[line] = 1; keep(line) } }
function sample(line,   mb, i, low) {
  mb = line; sub(/.*memory_sample total=/, "", mb); mb += 0
  for (i = 0; i < 5; i++) if ((i in was) && (low == "" || val[i] < val[low])) low = i
  if (mb >= @MB@ && low != "" && mb >= @TIMES@ * val[low]) { once(was[low]); once(line) }
  val[nsample % 5] = mb; was[nsample % 5] = line; nsample++; lastline = line
}""".replace("@MB@", str(SURGE_MB)).replace("@TIMES@", str(SURGE_TIMES))

# The script, as pinned text. ``{since}`` / ``{until}`` / ``{sid}`` are the only holes;
# ``script`` fills them after checking each. A section prints ``@@ <name> <total> <kept>``
# then its kept lines, newest last. The lifecycle loop names a session by its id's first 8
# characters (``session=1a2b3c4d ``), and its lines are the ones that say SwarmAI ended it.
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
awk '
{samples}
function keep(line) {{ print line }}
/command_memory\.ended|disconnect_all: killing/ {{ keep($0) }}
/Started server process/ {{ if (lastline != "") once(lastline); keep($0) }}
/lifecycle_manager\.memory_sample total=/ {{ sample($0) }}
' "$T/all" > "$T/memory"
SHORT=$(printf '%.8s' "$SID")
grep -F -e "$SID" -e "session=$SHORT " "$T/all" | grep -vE 'HTTP/1\.[01]" [0-9]{{3}}|uvicorn\.access' > "$T/session"
grep -E '{ends}' "$T/session" > "$T/ends"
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
    return _TEMPLATE.format(since=_ts(since), until=_ts(until), sid=session_id, budgets=budgets, ends=ENDS_RE,
                            samples=_SAMPLES_AWK)


#: an SSH machine's sections: no SSM output limit there, and several kills with their retries
#: must fit in ``session``
MACHINE_BUDGETS = {"starts": 3000, "service": 4000, "ends": 8000, "session": 16_000}
#: hang guard of one read of an SSH machine (its log files are at most about 40 MB)
MACHINE_TIMEOUT_S = 45

# Arguments: the session id, the window's start and end (UTC, ``YYYY-MM-DD HH:MM:SS``; the
# container sets no time zone, so its log is in UTC). One pass over the log files, oldest first,
# keeping lines in memory: nothing is written on the machine. Only plain files are read, each up
# to LOG_FILE_BYTES (the Hive's tasks can write there). A line is cut at 2,000 bytes, at its last
# space (a value cut in half would no longer look like the credential it is), so one huge line
# cannot take a section's whole budget.
LOG_FILE_BYTES = 12_000_000
MACHINE_SCRIPT = r'''
set +u
export LC_ALL=C
command -v timeout >/dev/null 2>&1 || timeout() { shift; "$@"; }
sid="$1"; since="$2"; until="$3"
dir="$HOME/.swarmai-hive/data/logs"; log="$dir/backend.log"
[ -L "$dir" ] && log="$dir/linked/backend.log"    # a folder a task pointed elsewhere is not read
state="$(
  if [ -r "$log" ]; then echo "log=ok"; elif [ -e "$log" ]; then echo "log=unreadable"; else echo "log=missing"; fi
  c="$(timeout 10 docker inspect -f '{{.State.Status}} exit={{.State.ExitCode}} oom_killed={{.State.OOMKilled}} restarts={{.RestartCount}} started={{.State.StartedAt}}' swarmai-hive 2>/dev/null)"
  echo "container=${c:-unknown}"
  k="$(timeout 10 docker exec swarmai-hive sh -c 'cat /sys/fs/cgroup/memory.events 2>/dev/null || cat /sys/fs/cgroup/memory/memory.oom_control' 2>/dev/null | awk '$1 == "oom_kill" {print $2; exit}')"
  echo "oom_kills=${k:-unknown}"
  free -m 2>/dev/null; uptime 2>/dev/null
)"
n="$(printf '%s\n' "$state" | awk 'END {print NR}')"
echo "@@ state $n $n"; printf '%s\n' "$state"
for f in "$log.3" "$log.2" "$log.1" "$log"; do
  [ -f "$f" ] && [ ! -L "$f" ] && [ -r "$f" ] && timeout 30 tail -c "$4" "$f"
done | awk \
  -v s="$since" -v u="$until" -v sid="$sid" -v short="session=$(printf '%.8s' "$sid")" \
  -v bstarts="$5" -v bservice="$6" -v bends="$7" -v bsession="$8" '
function mine(line,   p) {
  if (index(line, sid)) return 1
  p = index(line, short)
  return p && substr(line, p + length(short), 1) !~ /[0-9A-Za-z_-]/
}
function cut(line) {
  if (length(line) <= 2000) return line
  line = substr(line, 1, 2000)
  sub(/[^ ]*$/, "", line)
  return line "[cut]"
}
''' + _SAMPLES_AWK + r'''
function keep(line) { service[++nservice] = cut(line) }
function first_kept(a, n, b,   i, c, from) {
  from = n + 1
  for (i = n; i > 0; i--) { c += length(a[i]) + 1; if (c > b) break; from = i }
  return from
}
function out(name, a, n, b,   i, from) {
  from = first_kept(a, n, b)
  print "@@ " name " " n " " (n - from + 1)
  for (i = from; i <= n; i++) print a[i]
}
{ t = substr($0, 1, 19) }
t !~ /^[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9] [0-9][0-9]:/ { next }
first == "" { first = t }
t > u { next }
# up: whether the backend is known to run. Unknown until its first stop or start in the log,
# unless an earlier line shows it at work: any before the window, or one of this session
/session_router\.disconnect_all: killing|LifecycleManager started \(TTL/ {
  if (t >= s) { starts[++nstarts] = cut($0); before[nstarts] = up + 0 }
  # a start with no stop before it: what the memory was when the log broke off
  if (/LifecycleManager started/ && (up == "" || up == 1) && lastline != "") once(lastline)
  up = /LifecycleManager started/ ? 1 : 0
  next
}
up == "" && (t < s || mine($0)) { up = 1 }
t < s { next }
/lifecycle\.memory_|lifecycle\.streaming_pressure_kill|command_memory\.ended/ { service[++nservice] = cut($0) }
/lifecycle_manager\.memory_sample total=/ { sample($0) }
!mine($0) { next }
/''' + ENDS_RE + r'''/ { ends[++nends] = cut($0) }
/ - (WARNING|ERROR|CRITICAL) - |session_unit\.(transition|interrupt|retry_stopped|stop_background|force_kill)|stream_error|core\.retry_manager|Received stop request|lifecycle_manager\.(ttl_kill|orphan_reap)|session_router\.(evict|release)/ {
  session[++nsession] = cut($0)
}
END {
  print "@@ log 2 2"
  print "log_first=" first
  print "backend_up=" (before[first_kept(starts, nstarts + 0, bstarts)] + 0)
  out("starts", starts, nstarts + 0, bstarts)
  out("service", service, nservice + 0, bservice)
  out("ends", ends, nends + 0, bends)
  out("session", session, nsession + 0, bsession)
}'
'''


_HEAD_RE = re.compile(r"@@ (\w+)\s+(\d+)\s+(\d+)")


def parse(output: str) -> dict[str, dict]:
    """The sections of a script's output: ``{name: {"lines", "total", "omitted"}}``. A header
    is read only where one is due (after the lines the header before it counted), each name
    once, and lines end at a newline only: a log line cannot open a section of its own."""
    sections: dict[str, dict] = {}
    lines = (output or "").split("\n")
    names = {*dict(BUDGETS), *MACHINE_BUDGETS, "log"}
    i = 0
    while i < len(lines):
        m = _HEAD_RE.fullmatch(lines[i].strip())
        i += 1
        if m is None or m.group(1) not in names or m.group(1) in sections:
            continue
        total, kept = int(m.group(2)), int(m.group(3))
        sections[m.group(1)] = {"lines": lines[i:i + kept], "total": total, "omitted": max(0, total - kept)}
        i += kept
    return sections


_TIME_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})[T ](\d{2}:\d{2}:\d{2})")
_KILLED_RE = re.compile(r"Killed process (\d+) \(([^)]*)\).*?anon-rss:(\d+)kB")
_MEMCG_RE = re.compile(r"oom_memcg=([^,\s]+)")
_FAILED_RE = re.compile(r"Failed with result '([^']+)'")
_STOPPED_RE = re.compile(r"\bStopped\b")
_ERROR_RE = re.compile(r"\b(?:ERROR|CRITICAL)\b|stream_error|exit code -?\d+")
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
    return f"{m.group(1)}T{m.group(2)}" if m else None


def _seconds(at: Optional[str]) -> Optional[float]:
    try:
        return datetime.strptime(at or "", "%Y-%m-%dT%H:%M:%S").timestamp()
    except ValueError:
        return None


#: the lines SwarmAI writes when it ends a session's process or turn itself (each also in
#: ``ENDS_RE``), with the cause and whether a turn was open (running, or waiting for an answer):
#: an idle session that is closed loses no turn, and the next message resumes it.
#: ``session_memory_limit`` is only written by a Hive older than the removal of that limit.
_ENDED = tuple((re.compile(rx), cause, turn_open) for rx, cause, turn_open in (
    (r"lifecycle\.streaming_pressure_kill ", "memory_pressure", True),
    (r"lifecycle\.memory_pressure_tier1: .* evicting IDLE session ", "memory_pressure", False),
    (r"lifecycle\.streaming_rss_kill ", "session_memory_limit", True),
    (r"lifecycle\.proactive_rss_restart session=\S+ rss=", "idle_memory_restart", False),
    (r"session_unit\.(?:force_unstick|force_unstick_circuit_breaker|force_unstick_waiting_input"
     r"|tool_hang_escalate|output_liveness_timeout|init_timeout|streaming_timeout|steer_never_read) ",
     "timeout", True),
    (r"lifecycle_manager\.(?:ttl_kill|orphan_reap) ", "idle_too_long", False),
    (r"session_router\.evict ", "slot_needed", False),
    (r"session_unit\.retry_stopped ", "stopped", True),
    (r"session_unit\.stop_background ", "stopped", False),
))
#: ends the lifecycle loop announces before a last check that may call them off (the session
#: took a turn, or its turn just ended): told only when the process then went down, before any
#: other line that would explain it
_ANNOUNCED_RE = re.compile(r"\blifecycle\.|lifecycle_manager\.(?:ttl_kill|orphan_reap) ")
_WENT_DOWN_RE = re.compile(r"session_unit\.transition .* to=(?:dead|cold) ")
_FROM_IDLE = " from=idle "
#: from the announcement to the kill: a compact (30 s at most) and a checkpoint lie between
DOWN_WITHIN_S = 120
#: a turn that was interrupted: by a Stop when one was asked just before (the person's, or
#: ``swarm_out stop``), else by SwarmAI itself (a repeating loop, a closed tab)
_INTERRUPTED_RE = re.compile(r"session_unit\.interrupt(?:_recycle | timed out | failed )")
_STOP_ASKED_RE = re.compile(r"Received stop request for session ")
STOP_WITHIN_S = 60


def _names(line: str, sids: tuple[str, ...]) -> bool:
    """Whether a log line names one of the sessions, by its id or by the lifecycle loop's
    short form (``session=`` and the id's first 8 characters)."""
    return any(sid in line or re.search(rf"session={re.escape(sid[:8])}(?![0-9A-Za-z_-])", line)
               for sid in sids)


def _ended(lines: list[str], sids: tuple[str, ...]) -> list[dict]:
    """One ``ended_by_swarmai`` per line in which SwarmAI ended one of the sessions."""
    own = [(x, _seconds(_time(x))) for x in lines if _names(x, sids)]
    out: list[dict] = []
    asked: Optional[float] = None

    def went_down(i: int, t: Optional[float], turn_open: bool) -> bool:
        for x, at in own[i + 1:]:
            if _WENT_DOWN_RE.search(x):
                # an idle process that goes down is not the open turn this line was about to end
                return (t is None or at is None or at - t <= DOWN_WITHIN_S) and not (turn_open and _FROM_IDLE in x)
            if _STOP_ASKED_RE.search(x) or _INTERRUPTED_RE.search(x) or any(rx.search(x) for rx, _c, _o in _ENDED):
                return False
        return False
    for i, (line, t) in enumerate(own):
        if _STOP_ASKED_RE.search(line):
            asked = t
            continue
        if _INTERRUPTED_RE.search(line):
            stopped = asked is not None and t is not None and 0 <= t - asked <= STOP_WITHIN_S
            hit = ("stopped" if stopped else "interrupted", True)
        else:
            hit = next(((cause, turn_open) for rx, cause, turn_open in _ENDED if rx.search(line)), None)
        if hit and not (_ANNOUNCED_RE.search(line) and not went_down(i, t, hit[1])):
            out.append({"kind": "ended_by_swarmai", "at": _time(line), "cause": hit[0], "turn_open": hit[1],
                        "line": line})
    return out


def findings(sections: dict[str, dict], *sids: str) -> list[dict]:
    """What the sections show, deterministically (the design's §2 list); *sids*: the run's
    session ids, which the lines of ``ended_by_swarmai`` must name."""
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
    session = sections.get("session", {}).get("lines", [])
    memory = [x for name in ("service", "memory", "starts") for x in sections.get(name, {}).get("lines", [])]
    out += _commands_ended(memory, sids)
    out += _memory_surge(memory + session)
    out += _ended(sections.get("ends", {}).get("lines", []), sids)
    errors = [line for line in session if _ERROR_RE.search(line)]
    if errors:
        out.append({"kind": "session_error", "count": len(errors), "last": errors[-5:]})
    return out or [{"kind": "none_seen"}]


_SAMPLE_RE = re.compile(r"lifecycle_manager\.memory_(?:sample total=|warning session=\S+ tree_rss=)(\d+)MB")
_START_RE = re.compile(r"Started server process|LifecycleManager started")
_STOP_RE = re.compile(r"session_router\.disconnect_all: killing|LifecycleManager stopped")
_COMMAND_ENDED_RE = re.compile(r"command_memory\.ended pid=(\d+) name=(.*?) rss=(\d+)MB.* session=(\S+)")
#: the backend writes at least a sample a minute while a session is open: a silence this long is
#: a break, and a sample this recent before it is the last the machine said of its memory
LOG_BREAK_S = 300
LAST_SAMPLE_S = 180


def _commands_ended(lines: list[str], sids: tuple[str, ...]) -> list[dict]:
    """The commands SwarmAI ended because the machine ran out of memory; ``own``: whether it was
    this run's (None: the log does not say whose)."""
    return [{"kind": "oom_kill", "at": _time(x), "pid": int(m.group(1)), "victim": m.group(2),
             "rss_mb": int(m.group(3)), "by": "swarmai", "own": None if m.group(4) == "-" else m.group(4) in sids}
            for x in dict.fromkeys(lines) if (m := _COMMAND_ENDED_RE.search(x))]


def _memory_surge(lines: list[str], until: Optional[datetime] = None) -> list[dict]:
    """One ``memory_surge`` per break in the backend's log that came right after its memory shot
    up: ``at`` and ``peak_mb``, from what (``from_mb``, ``from_at``), the last line before the
    break and the first after it (None: none came). *until*: *lines* are all the backend wrote
    up to then, so any silence in them is a break; without it they are a selection (its memory
    samples, stops and starts among them), and only a start shows one. Never a silence after a
    stop the backend logged."""
    timed = sorted(((t, x) for x in dict.fromkeys(lines) if (t := _seconds(_time(x))) is not None), key=lambda p: p[0])
    samples = [(t, int(m.group(1)), x) for t, x in timed if (m := _SAMPLE_RE.search(x))]
    end = _seconds(until.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")) if until else None
    out = []
    stopped = False                                 # it goes on logging while it shuts down
    for i, (t, line) in enumerate(timed):
        stopped = bool(_STOP_RE.search(line)) or (stopped and not _START_RE.search(line))
        after, following = timed[i + 1] if i + 1 < len(timed) else (end, None)
        if after is None or after - t < LOG_BREAK_S or stopped \
                or (end is None and not _START_RE.search(following or "")):
            continue
        near = [s for s in samples if t - SURGE_WITHIN_S <= s[0] <= t]
        if not near or t - near[-1][0] > LAST_SAMPLE_S:
            continue
        peak = max(near, key=lambda s: s[1])
        # a warning names one session's size: a peak it may be, never what all of them had
        low = min((s for s in near if s[0] <= peak[0] and "memory_sample" in s[2]), key=lambda s: s[1], default=None)
        if low and peak[1] >= SURGE_MB and peak[1] >= SURGE_TIMES * low[1]:
            out.append({"kind": "memory_surge", "at": _time(peak[2]), "peak_mb": peak[1], "from_mb": low[1],
                        "from_at": _time(low[2]), "last_line_at": _time(line),
                        "next_line_at": _time(following) if following else None})
    return out


async def _window(dispatch_id: str, row: dict) -> tuple[datetime, datetime]:
    """The time around the run its machine's logs are read for."""
    from core import swarm_out_results
    from core.swarm_out_settle import _final, _iso
    kept = await asyncio.to_thread(swarm_out_results.load, dispatch_id) or {}
    res = kept.get("result") if isinstance(kept.get("result"), dict) else {}
    recs = kept.get("records") if isinstance(kept.get("records"), dict) else {}
    times = [t for t in (_iso(row.get("sent_at")), _iso(res.get("ended_at")), _iso(recs.get("last_at"))) if t]
    now = datetime.now(timezone.utc)
    since = (_iso(row.get("sent_at")) or now - timedelta(hours=1)) - PAD
    # a run whose result is not final (still running, cut off, its Hive silent) may have
    # died after its last record: read up to now. A final result's run: up to its last
    # activity, so later runs on the same Hive do not crowd its lines out of the budgets
    until = now if not _final(res or None) else min(now, max(times or [now]) + PAD)
    if until <= since:
        until = now
    return since, until


async def _target(dispatch_id: str) -> dict[str, Any]:
    """Where and what to read for a run, from the Host's own records; NotReachable when
    its Hive cannot be read now."""
    from core import swarm_out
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
    since, until = await _window(dispatch_id, row)
    return {"hive": row.get("hive") or inst.get("name"), "region": inst["region"],
            "ec2_id": inst["ec2_instance_id"], "session": session, "session_id": sid,
            "since": since, "until": until}


async def _carrier_reader(dispatch_id: str) -> Optional[tuple[dict, Any, Any]]:
    """(row, current round, carrier) when the run's current round is on a carrier that
    reads its own machine logs (the diagnostics duty and ``log_events``: Elastic Workers, or
    ``run_script``: an SSH machine), else None (the SSM read, ``_target``, decides)."""
    from core import swarm_out
    from core.carriers import registry
    from core.carriers.base import DIAGNOSTICS, current_handle
    row = await asyncio.to_thread(swarm_out._log_row_of, dispatch_id)
    handle = current_handle(row)
    try:
        car = registry.carrier(handle.carrier)
    except KeyError:
        return None
    if DIAGNOSTICS in getattr(car, "duties", ()) and (getattr(car, "log_events", None) is not None
                                                       or getattr(car, "run_script", None) is not None):
        return row, handle, car
    return None


#: the session section's byte budget for a carrier's log lines (as the SSM script's)
CARRIER_BUDGET = dict(BUDGETS)["session"]
#: the backend's own log lines, as the AgentCore supervisor copies them to its output
#: (hive/agentcore/supervisor.py ``BACKEND_PREFIX``): their own section, with the EC2
#: daemon section's budget, so neither kind of line crowds the other out
BACKEND_PREFIX = "backend: "
BACKEND_BUDGET = dict(BUDGETS)["service"]
#: the words a round's state.json ends with when it ended in order
ROUND_OVER = ("ended", "replaced", "expired")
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


#: a terminal's colour and cursor codes (a tool's coloured output, logged)
_ANSI_RE = re.compile(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\)?|[@-Z\\-_])")
#: the control characters that separate words (each a line or field break somewhere)
_BREAK_RE = re.compile(r"[\t-\r\x1c-\x1f\x85\u2028\u2029]")
#: where something unseen was taken out, while the text is searched for credentials
_GAP = " \ue000 "
#: a private key whose end is not on the line (cut, or logged line by line)
_OPEN_KEY_RE = re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY.*", re.DOTALL)


def _clean(v: Any, cap: int) -> str:
    """Hive-written text as it is returned (``_one_line``), credential-shaped values replaced
    (core/credential_patterns, the command-output shapes). A colour code or another character
    that is not seen hides a token both when it stands next to it (no word boundary) and when
    it is inside it (``grep --color``), so the text is searched twice: with a gap in its place,
    then with nothing in its place, which is also how it is shown."""
    from core.credential_patterns import redact_credentials
    text = _BREAK_RE.sub(" ", _ANSI_RE.sub(_GAP, str(v).replace("\ue000", "")))
    text = redact_credentials(_CONTROL_RE.sub(_GAP, text), command_output=True)
    text = redact_credentials(text.replace(_GAP, ""), command_output=True)
    return _one_line(_OPEN_KEY_RE.sub("[REDACTED]", text), cap)


def _shown(sections: dict[str, dict]) -> dict[str, dict]:
    """The sections with every line cleaned (``_clean``)."""
    return {name: {**sec, "lines": [_clean(x, LOG_LINE_BYTES) for x in sec["lines"]]}
            for name, sec in sections.items()}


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
            out[k] = _clean(v, 80)
    if "rescue" in st:
        try:
            import json
            out["rescue"] = _clean(json.dumps(st["rescue"], ensure_ascii=False, sort_keys=True),
                                      STATE_RESCUE_MAX)
        except (TypeError, ValueError):
            out["rescue"] = None
    tail = st.get("log_tail")
    lines = [_clean(x, STATE_TAIL_LINE_BYTES) for x in tail.splitlines()[-4 * STATE_TAIL_LINES:]] if isinstance(tail, str) else []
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
    from core.swarm_out_settle import _iso
    now = time.time()
    opened = handle.opened_at if isinstance(handle.opened_at, (int, float)) else None
    since = (opened if opened is not None else (_iso(row.get("sent_at")) or datetime.now(timezone.utc)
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
                "reason": f"logs_failed: {_clean(e, 200) or type(e).__name__} (the SwarmAI account's identity "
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
    # off the event loop: up to LOG_EVENTS_MAX lines, about 0.2 ms each
    cleaned = await asyncio.to_thread(lambda: [_clean(e.get("message") or "", LOG_LINE_BYTES) for e in events])
    for e, msg in zip(events, cleaned):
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
    said_by_backend = [x for x in lines if BACKEND_PREFIX in x]
    found = _commands_ended(said_by_backend, tuple(terms))
    if (view or {}).get("state") not in ROUND_OVER:
        # the round never said it ended: a silence of its backend is one nobody explained
        found += _memory_surge(said_by_backend, datetime.fromtimestamp(until, timezone.utc))
    found += _ended(lines, tuple(terms))
    if errors:
        found.append({"kind": "session_error", "count": len(errors), "last": errors[-5:]})
    found = found or [{"kind": "none_seen"}]
    return {"dispatch_id": dispatch_id, "reachable": True, "hive": row.get("hive"), "carrier": handle.carrier,
            "session_id": sid, "window": win, "state": [], **said, "sections": sections, "findings": found,
            "log_groups": list(got.get("groups") or []), "older_lines_not_kept": older,
            # the read stopped at its budget before the window's start: older lines were not read
            "truncated": bool(got.get("truncated")), "hive_written": True, "cached": False}


def _backend_stops(lines: list[str], up: bool) -> list[dict]:
    """The backend's stops in the Hive's own log: each shutdown it logged, and each start with
    no shutdown before it (it was killed, or crashed). *up*: it is known to have been running
    before the first line, so a first line that is a start counts."""
    out: list[dict] = []
    down = not up
    for line in lines:
        if "session_router.disconnect_all: killing" in line:
            out.append({"kind": "service_stopped", "at": _time(line), "result": "stopped"})
            down = True
        elif "LifecycleManager started" in line:
            if not down:
                out.append({"kind": "service_stopped", "at": _time(line), "result": "no_shutdown_logged"})
            down = False
    return out


_CONTAINER_RE = re.compile(r"oom_killed=(true|false) restarts=\d+ started=(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})")


def _container_oom(facts: dict[str, str], until: datetime) -> list[dict]:
    """The out-of-memory kills in the Hive's container since it started (its cgroup's count);
    none when it started after the window: that count says nothing about this run."""
    m = _CONTAINER_RE.search(facts.get("container") or "")
    if m is None or m.group(2) > until.strftime("%Y-%m-%dT%H:%M:%S"):
        return []
    n = facts.get("oom_kills") or ""
    count = int(n) if re.fullmatch(r"[0-9]{1,12}", n) else int(m.group(1) == "true")
    return [{"kind": "oom_kill", "at": None, "count": count, "since": m.group(2)}] if count else []


async def _read_machine(dispatch_id: str, row: dict, handle: Any, car: Any) -> dict[str, Any]:
    """Why a round on an SSH machine stopped, from the machine's own files over SSH."""
    from core.swarm_out import SwarmOutError
    from hive.ssh_provisioner import SshInstallError
    sid = handle.session or row.get("session_id")
    if not sid:
        raise NotReachable("no_session: the Hive never named this run's session")
    if not SESSION_ID_RE.fullmatch(str(sid)):
        raise ValueError("not a session id this read can use")
    since, until = await _window(dispatch_id, row)
    try:
        output = await car.run_script(handle, MACHINE_SCRIPT, [
            sid, _ts(since), _ts(until), str(LOG_FILE_BYTES), *(str(b) for b in MACHINE_BUDGETS.values())],
            MACHINE_TIMEOUT_S)
    except SwarmOutError as e:
        raise NotReachable(f"hive_gone: {_clean(e, 200)}") from None
    except SshInstallError as e:
        raise NotReachable(f"ssh_failed: {_clean(e, 300)}") from None
    sections = _shown(parse(output))
    state = sections.pop("state", {"lines": []})["lines"]
    facts = dict(x.split("=", 1) for x in state + sections.pop("log", {"lines": []})["lines"] if "=" in x)
    said = {"dispatch_id": dispatch_id, "hive": row.get("hive"), "carrier": handle.carrier, "session_id": sid,
            "window": {"since": since.strftime("%Y-%m-%dT%H:%M:%SZ"), "until": until.strftime("%Y-%m-%dT%H:%M:%SZ")},
            "state": state, "hive_written": True, "cached": False}
    first = facts.get("log_first")
    if not first:
        log = {"missing": "missing", "unreadable": "not readable"}.get(facts.get("log") or "", "empty")
        return {**said, "reachable": False,
                "reason": f"no_log: ~/.swarmai-hive/data/logs/backend.log on the machine is {log}"}
    if first > _ts(until):
        return {**said, "reachable": False,
                "reason": f"log_rotated: the Hive's log starts at {first} UTC, after this run"}
    found = [x for x in findings(sections, str(sid)) if x["kind"] != "none_seen"]
    stops = _backend_stops(sections.get("starts", {}).get("lines", []), facts.get("backend_up") == "1")
    found = _container_oom(facts, until) + stops + found
    return {**said, "reachable": True, "sections": sections, "findings": found or [{"kind": "none_seen"}],
            # the log's oldest line is newer than the window's start: older lines are gone
            "truncated": first > _ts(since)}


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
            reads_log = getattr(own[2], "log_events", None) is not None
            out = await (_read_carrier if reads_log else _read_machine)(dispatch_id, *own)
            if out.get("reachable"):
                _cache[dispatch_id] = (time.monotonic(), out)
            return out
        t = await _target(dispatch_id)
        text = script(t["session_id"], t["since"], t["until"])
        output = await asyncio.to_thread(_ssm_run, t["session"], t["region"], t["ec2_id"], text)
    except NotReachable as e:
        return {"dispatch_id": dispatch_id, "reachable": False, "reason": str(e)}
    sections = _shown(parse(output[:MAX_OUTPUT + 4000]))
    state = sections.pop("state", {"lines": [], "omitted": 0})
    out = {"dispatch_id": dispatch_id, "reachable": True, "hive": t["hive"], "session_id": t["session_id"],
           "window": {"since": t["since"].strftime("%Y-%m-%dT%H:%M:%SZ"),
                      "until": t["until"].strftime("%Y-%m-%dT%H:%M:%SZ")},
           "state": state["lines"], "sections": sections,
           "findings": findings(sections, t["session_id"]), "hive_written": True, "cached": False}
    _cache[dispatch_id] = (time.monotonic(), out)
    return out
