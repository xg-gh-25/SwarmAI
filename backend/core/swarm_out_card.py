"""The dispatch card: what a Swarm Out dispatch did, shown in the chat (design
docs/design/2026-10-30-swarm-out-dispatch-card.md §3).

Which call sent which task is decided by **this machine's dispatch log row**, the
producer's record (its ``dispatch_id`` and ``dispatched_from``), never by the text of the
command: after every Bash result the streaming orchestrator draws a card for each row
its session sent while that call ran and no card claimed yet (core/
swarm_out_dispatch_index; ``cards_of_claimed``), so a wrapper script, a loop or an alias
that dispatches shows its cards like ``scripts.swarm_out dispatch`` does. A Swarm Run's
child row draws its run's card once (core/swarm_run_card), never a card per child; a
session plan's rows draw one plan card per call (core/swarm_out_plan_card), never a
card per package.

A literal ``scripts.swarm_out dispatch`` call (``dispatch_watched``; ``dispatch-many``
and ``plan dispatch`` are not one: they are the plan card's, core/swarm_out_plan_card) is
also read from what it printed, through ``cards``, because a refusal writes no row: a dispatch that went out is
shown from its log row with the ``dispatch_id`` the call printed (``from_row``), never
from the printed text: what the card says is what was sent. A call that printed nothing
(its output went to a file) is shown from the one row this session dispatched after the
call started (``_row_of_session``), so a task that went out is never called "not sure".
When its ``--title`` is a shell expression (``$n`` in a loop), the call may have sent
several and their titles are not in the command: ``cards`` shows every row this session
dispatched after the call started. A refused dispatch (``{"ok": false, "detail": ...}``)
is a failure card with the detail and the Brain / title the command named; it says
nothing was sent. A dispatch the Hive may have taken without naming a session
(``"maybe_sent": true``, the router's 504 or the CLI's own timeout) says it may be
running there instead; the row it may have written by the time the call returned is
claimed by that card (``literal_title``), so it is not drawn a second time as sent. A row
the daemon writes only after the call returned (the CLI gave up waiting before the
dispatch finished) is drawn as sent by a later call of the session whose window holds
it (written while that call ran, or at most the skew before it started): the answer to
that "not sure". One written in a gap between the session's calls draws no card.

The block carries ``text``, the same card as plain lines with no channel markup, for a
channel reply (the gateway appends ``channel_text``: the whole card in a DM, its first and
last line in a group; a channel cannot render the card or open the Hive tab). It is not
conversation (core/context_injector) and is persisted as its own row.

- ``watched(command)`` — the call is a literal Swarm Out dispatch, Swarm Run child dispatch
  or plan call (not text inside a heredoc body): the streaming orchestrator keeps its command
- ``dispatch_watched(command)`` — the call is a literal dispatch whose result ``cards`` reads
- ``card(command, output, since)`` — the block for a literal call's result, or None
- ``cards(command, output, since)`` — every block for a literal call's result
- ``cards_of_claimed(dispatch_ids, runs, plans)`` — the cards of rows the index claimed
- ``literal_title(command)`` — the ``--title`` a literal call sent, as the log keeps it
- ``channel_text(block, direct)`` — what a channel reply carries
- ``from_row(row)`` / ``failure(...)`` / ``text_of(block)`` / ``hive_reason_text(code)`` /
  ``hive_load_text(open, capacity)``
"""
from __future__ import annotations

import json
import re
import shlex
from datetime import datetime
from typing import Any, Optional

BLOCK_TYPE = "swarm_out_dispatch"
_DISPATCH_RE = re.compile(r"scripts[./]swarm_out(?:\.py)?\s+dispatch(?![\w-])")
_ID_RE = re.compile(r"so_[0-9a-f]{12}")
_DETAIL_MAX = 600
_FIELD_MAX = 300


#: a heredoc's start (``<<WORD``, ``<<-'WORD'``), not a here-string (``<<<``)
_HEREDOC_RE = re.compile(r"(?<!<)<<(?!<)-?\s*(['\"]?)([A-Za-z_][A-Za-z0-9_]*)\1")


def _without_heredoc_bodies(command: str) -> str:
    """The command with every heredoc's body removed: text written into a file (a
    script, a note that quotes a dispatch command) runs nothing."""
    out: list[str] = []
    ends: list[str] = []
    for line in command.split("\n"):
        if ends:
            if line.strip() == ends[0]:
                ends.pop(0)
            continue
        out.append(line)
        ends.extend(m.group(2) for m in _HEREDOC_RE.finditer(line))
    return "\n".join(out)


def watched(command: Any) -> bool:
    """A literal call whose result draws a card from what it printed: a dispatch
    (``dispatch_watched``) or a plan call (core/swarm_out_plan_card). A call that
    dispatches some other way (a wrapper script) is not watched; its rows draw their
    cards all the same (``cards_of_claimed``)."""
    if not isinstance(command, str):
        return False
    from core import swarm_out_plan_card, swarm_run_card
    text = _without_heredoc_bodies(command)
    return (bool(_DISPATCH_RE.search(text)) or swarm_out_plan_card.matches(text)
            or swarm_run_card.watched(command))


def dispatch_watched(command: Any) -> bool:
    """A literal dispatch call: Swarm Out's, or a Swarm Run's child dispatch (its card
    is core/swarm_run_card's, made through ``cards``). A ``dispatch`` that names
    ``--plan`` / ``--new`` sends a plan's package: its card is the plan card's
    (core/swarm_out_plan_card), never a dispatch card of its own; each dispatch of the
    command is judged on its own words, so a loose one next to it keeps its card (``card``
    reads that one's answer and arguments, in either order)."""
    if not isinstance(command, str):
        return False
    text = _without_heredoc_bodies(command)
    if _DISPATCH_RE.search(text):
        return _loose_dispatch(text) is not None
    from core import swarm_run_card
    return swarm_run_card.watched(command)


def _loose_dispatch(command: str) -> "Optional[re.Match[str]]":
    """The first ``dispatch`` of *command* that is a loose one (not naming ``--plan`` /
    ``--new``, whose card is the plan card's: core/swarm_out_plan_card)."""
    from core import swarm_out_plan_card
    return next((m for m in _DISPATCH_RE.finditer(command)
                 if not swarm_out_plan_card.names_plan(command[m.end():])), None)


def _args(command: str) -> dict[str, str]:
    """``--brain`` / ``--title`` / ``--hive`` of the loose dispatch call (for a failure
    card)."""
    m = _loose_dispatch(command)
    tail = command[m.end():] if m else ""
    try:
        words = shlex.split(tail, posix=True)
    except ValueError:
        words = tail.split()
    out: dict[str, str] = {}
    for i, w in enumerate(words):
        if w in ("&&", "||", ";", "|"):
            break
        key = w[2:] if w.startswith("--") else None
        if key in ("brain", "title", "hive") and i + 1 < len(words):
            out[key] = words[i + 1][:_FIELD_MAX]
        elif key in ("task", "task-file") and i + 1 < len(words):
            out[key] = words[i + 1]
    return out


#: the task a refusal card carries, for doing it on this machine instead (a refused task
#: is at most what a dispatch takes)
_TASK_MAX = 20000


def _task_of(a: dict[str, str], cwd: Optional[str]) -> Optional[str]:
    """The task the refused call named: ``--task``, or the ``--task-file`` it read
    (opened without following a link, a regular file, at most ``_TASK_MAX`` bytes)."""
    if a.get("task"):
        # a value the shell would have expanded is not the task the call sent
        return None if any(c in a["task"] for c in "$`") else a["task"][:_TASK_MAX]
    f = a.get("task-file")
    if not f or any(c in f for c in "$`") or f.startswith("~"):
        return None
    import os
    import stat
    if not os.path.isabs(f) and not cwd:
        from core.project_registry import get_swarmws      # where a session's Bash runs
        cwd = str(get_swarmws())
    path = f if os.path.isabs(f) else os.path.join(cwd, f)
    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0))
    except OSError:
        return None
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return None
        data = os.read(fd, _TASK_MAX + 1)
    except OSError:
        return None
    finally:
        os.close(fd)
    return data[:_TASK_MAX].decode("utf-8", "replace").strip() or None


def _json_head(output: str, skip_plan_calls: bool = False) -> Optional[dict]:
    """The first JSON object that starts a line of the call's output: what the CLI
    printed (one object, ``indent=2`` for a reply). Anything the command prints after
    it (an ``echo``, a stderr line) neither breaks the parse nor replaces it.
    *skip_plan_calls*: pass over what a plan call printed (its ``dispatched`` or
    ``results`` list: the plan card's), for the loose dispatch of the same command."""
    text = output or ""
    dec = json.JSONDecoder()
    for m in re.finditer(r"(?m)^\{", text):
        try:
            v, _ = dec.raw_decode(text, m.start())
        except ValueError:
            continue
        if isinstance(v, dict):
            if skip_plan_calls and (isinstance(v.get("dispatched"), list) or isinstance(v.get("results"), list)):
                continue
            return v
    return None


#: what argparse prints when the command line was wrong: nothing ran
_USAGE_RE = re.compile(r"^usage: swarm_out\b", re.M)
#: the dispatch log's clock vs the moment the call was seen (the same machine)
from core.swarm_out_dispatch_index import SKEW_S as _SKEW_S  # noqa: E402


def _sent_at(row: dict) -> Optional[float]:
    try:
        return datetime.fromisoformat(str(row.get("sent_at")).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def _expanded(value: Optional[str]) -> bool:
    """A command-line value the shell would have expanded (``$n``, a backtick)."""
    return value is not None and any(c in value for c in "$`")


def _rows_of_session(command: str, since: Optional[float], session_id: Optional[str]) -> list[dict]:
    """The rows this session dispatched (``dispatched_from``) after the call started, in
    the order they were sent, with the call's ``--title`` when it names a literal one."""
    if not session_id or since is None:
        return []
    from core import swarm_out
    title = _args(command).get("title")
    if _expanded(title):
        title = None
    rows = [r for r in swarm_out._read_log()
            if r.get("dispatched_from") == session_id and not r.get("parent_run")
            and (at := _sent_at(r)) is not None and at >= since - _SKEW_S
            and (title is None or r.get("title") == title)]
    return sorted(rows, key=lambda r: _sent_at(r) or 0.0)


def _row_of_session(command: str, since: Optional[float], session_id: Optional[str]) -> Optional[dict]:
    """The dispatch log row of this call when it printed nothing: the one row of
    ``_rows_of_session``. None when not exactly one fits: which row is this call's is
    then not known."""
    rows = _rows_of_session(command, since, session_id)
    return rows[0] if len(rows) == 1 else None


def cards(command: str, output: str, since: Optional[float] = None, cwd: Optional[str] = None,
          session_id: Optional[str] = None) -> list[dict]:
    """Every card of a dispatch call's result. One, as ``card`` gives, except for a call
    that printed no JSON and whose ``--title`` the shell expanded: such a call (a loop)
    may have sent several tasks, so each row this session dispatched after it started is
    a card. None of them fits: the "not sure" card, as ``card``. A Swarm Run's child
    dispatch gets its run's card instead (core/swarm_run_card)."""
    from core import swarm_run_card
    if not _DISPATCH_RE.search(_without_heredoc_bodies(command)) and swarm_run_card.watched(command):
        return swarm_run_card.cards(command, output, since)
    if (_json_head(output) is None and not _USAGE_RE.search(output or "")
            and _expanded(_args(command).get("title"))):
        rows = _rows_of_session(command, since, session_id)
        if rows:
            return [from_row(r) for r in rows]
    block = card(command, output, since, cwd, session_id)
    return [block] if block else []


def literal_title(command: str) -> Optional[str]:
    """The ``--title`` a literal dispatch call named, as the dispatch log keeps it
    (whitespace collapsed, cut at core/swarm_out.MAX_TITLE_CHARS); None when it names
    none or the shell expands it (``$n``): its rows' titles are then not known."""
    title = _args(command).get("title")
    if title is None or _expanded(title):
        return None
    from core import swarm_out
    return " ".join(title.split())[:swarm_out.MAX_TITLE_CHARS]


def cards_of_claimed(dispatch_ids: list[str], runs: list[tuple[str, float]],
                     plans: Optional[list[tuple[str, float, list[tuple[str, str]]]]] = None) -> list[dict]:
    """The cards of the rows core/swarm_out_dispatch_index claimed for a Bash call, from
    one read of the dispatch log: each dispatch id's row (``from_row``), in the order
    given, then each Swarm Run's card (``runs``: ``(run_id, since)``) when the call seen
    at ``since`` sent its first children (core/swarm_run_card ``card_of_run``), then each
    plan's card (``plans``: ``(plan_id, since, [(wp, dispatch_id), …])``,
    core/swarm_out_plan_card ``card_of_plan``: a dispatch card per row when the plan
    cannot be read). An id the log does not hold draws nothing."""
    if not dispatch_ids and not runs and not plans:
        return []
    from core import swarm_out, swarm_out_plan_card, swarm_run_card
    log = swarm_out._read_log()
    by_id = {r.get("dispatch_id"): r for r in log}
    out = [from_row(by_id[d]) for d in dispatch_ids if d in by_id]
    for run_id, since in runs:
        out += swarm_run_card.card_of_run(run_id, since, log)
    for plan_id, since, sent in plans or []:
        out += swarm_out_plan_card.card_of_plan(plan_id, since, sent, log)
    return out


def card(command: str, output: str, since: Optional[float] = None, cwd: Optional[str] = None,
         session_id: Optional[str] = None) -> Optional[dict]:
    """The card for a dispatch call's result, or None when nothing is to be shown.

    A row is shown only when this machine's log holds its ``dispatch_id`` and, with
    ``since`` (when the call was seen, epoch seconds), it was sent after the call
    started: an older dispatch's id in the output (printed again, echoed) is no card of
    this call. A call that printed no JSON is shown from the row this session
    (``session_id``) dispatched after it started, when exactly one fits (its output went
    to a file); otherwise (the Bash tool stopped it at its timeout, or it was sent to the
    background) it may still have gone out: a "not sure" card. A wrong command line
    (argparse usage) ran nothing: no card. In a command that also holds a plan call (a
    ``dispatch --plan``, ``dispatch-many``), what that call printed is the plan card's:
    this card reads the loose dispatch's own answer and arguments."""
    from core import swarm_out_plan_card
    got = _json_head(output, skip_plan_calls=swarm_out_plan_card.matches(_without_heredoc_bodies(command)))
    if got is None:
        if _USAGE_RE.search(output or ""):
            return None
        row = _row_of_session(command, since, session_id)
        if row is not None:
            return from_row(row)
        a = _args(command)
        return failure("the dispatch command gave no answer (it was stopped or is still running)",
                       a.get("title"), a.get("brain"), a.get("hive"), maybe_sent=True)
    did = got.get("dispatch_id")
    if isinstance(did, str) and _ID_RE.fullmatch(did):
        from core import swarm_out
        row = next((r for r in swarm_out._read_log() if r.get("dispatch_id") == did), None)
        if not row:
            return None
        at = _sent_at(row)
        if since is not None and (at is None or at < since - _SKEW_S):
            return None
        return from_row(row)
    if got.get("ok") is False:
        a = _args(command)
        refused = got.get("refused") is True
        block = failure(str(got.get("detail") or "the dispatch was refused"), a.get("title"),
                        a.get("brain"), a.get("hive"), maybe_sent=got.get("maybe_sent") is True,
                        refused=refused, private=got.get("private") is True)
        if block.get("refused"):
            block["task"] = _task_of(a, cwd)          # "do it here instead" (desktop card)
        return block
    return None


def _s(v: Any, n: int = _FIELD_MAX) -> Optional[str]:
    return " ".join(v.split())[:n] if isinstance(v, str) and v.strip() else None


def from_row(row: dict) -> dict:
    """The card of a dispatch that went out, from its dispatch log row."""
    pa = row.get("project_agent") if isinstance(row.get("project_agent"), dict) else {}
    notes = {n.get("url"): n for n in row.get("repo_notes") or [] if isinstance(n, dict)}
    repos = []
    for r in row.get("repos") or []:
        if not isinstance(r, dict):
            continue
        n = notes.get(r.get("url")) or {}
        name = _s(n.get("name")) or (str(r.get("url") or "").rstrip("/").rsplit("/", 1)[-1].removesuffix(".git"))
        repos.append({"name": name, "ref": _s(r.get("ref"), 100), "sha": _s(r.get("sha"), 64),
                      "dirty": n.get("dirty") if isinstance(n.get("dirty"), int) else 0,
                      # how the Hive prepared it (core/hive_workspace); None on an older row
                      "access": r.get("access") if r.get("access") in ("read", "write") else None})
    block = {
        "type": BLOCK_TYPE, "ok": True, "maybeSent": False, "refused": False, "needsPrivate": False,
        "dispatchId": row.get("dispatch_id"), "sessionId": row.get("session_id"),
        "title": _s(row.get("title")) or "", "brief": _s(row.get("brief"), 400),
        "hive": _s(row.get("hive")), "hiveReason": _s(row.get("hive_reason"), 80),
        **_load_of(row.get("placement")),
        "brain": _s(pa.get("brain"), 80), "mode": _s(pa.get("mode"), 80),
        "profile": _s(pa.get("profile"), 20), "revision": _s(pa.get("revision"), 64),
        "execution": pa.get("execution") if pa.get("execution") in ("native", "pipeline") else None,
        "executionWhy": _s(pa.get("execution_why"), 300),
        "brainSync": _s(row.get("brain_sync"), 120), "repos": repos,
        "acceptance": _s(pa.get("acceptance"), 600), "delivery": _s(pa.get("delivery"), 40),
        "error": None, "at": row.get("sent_at") or datetime.now().astimezone().isoformat(),
    }
    block["text"] = text_of(block)
    return block


def failure(detail: str, title: Optional[str], brain: Optional[str], hive: Optional[str],
            maybe_sent: bool = False, refused: bool = False, private: bool = False) -> dict:
    """A dispatch that did not go out, or (``maybe_sent``: no answer in time) may have.
    ``refused``: refused at intake (its spec did not pass, nothing was asked of a Hive;
    ``private``: because it needs a private network, design dispatch-center §2.3)."""
    refused = refused and not maybe_sent
    block = {"type": BLOCK_TYPE, "ok": False, "maybeSent": maybe_sent, "refused": refused,
             "needsPrivate": refused and private, "dispatchId": None, "sessionId": None,
             "title": _s(title) or "", "brief": None, "hive": _s(hive), "hiveReason": None,
             "hiveOpen": None, "hiveCapacity": None,
             "brain": _s(brain, 80), "mode": None, "profile": None, "revision": None,
             "execution": None, "executionWhy": None,
             "brainSync": None, "repos": [], "acceptance": None, "delivery": None,
             "error": " ".join(detail.split())[:_DETAIL_MAX],
             "at": datetime.now().astimezone().isoformat()}
    block["text"] = text_of(block)
    return block


def _count(v: Any) -> Optional[int]:
    return v if isinstance(v, int) and not isinstance(v, bool) and 0 <= v < 10_000 else None


def _load_of(placement: Any) -> dict:
    """``hiveOpen`` / ``hiveCapacity``: the runs open on the chosen machine with this one,
    and the runs it carries at once (core/carriers/base Placement.record); both None for
    a machine without a capacity (Elastic Workers) or a row from before capacities."""
    p = placement if isinstance(placement, dict) else {}
    n, cap = _count(p.get("open_runs")), _count(p.get("capacity"))
    if n is None or not cap:
        return {"hiveOpen": None, "hiveCapacity": None}
    return {"hiveOpen": n, "hiveCapacity": cap}


def hive_load_text(open_runs: Optional[int], capacity: Optional[int]) -> Optional[str]:
    """``2/2 runs open``, with ``over its capacity`` when a named machine went past it;
    None without a capacity."""
    if open_runs is None or not capacity:
        return None
    over = ", over its capacity" if open_runs > capacity else ""
    return f"{open_runs}/{capacity} runs open{over}"


def hive_reason_text(code: Optional[str]) -> Optional[str]:
    """Why this Hive, in words (the placement reason, core/carriers/placement); None for a
    named one."""
    if not code or code == "named":
        return None
    if code == "only_free":
        return "the only one free"
    if code == "idle":
        return "idle"
    if code == "started":
        return "started for this task (every Hive was stopped)"
    m = re.fullmatch(r"own_machine:(\d+)", code)
    if m:
        return f"your own machine, with room ({m.group(1)} running)"
    m = re.fullmatch(r"least_busy:(\d+)", code)
    return f"the least busy ({m.group(1)} running)" if m else code


_DELIVERY = {"bundle": "commits come back as a bundle; you decide whether they land",
             "branch-pr": "a branch and a pull request"}


def channel_text(b: dict, direct: bool) -> str:
    """What a channel reply carries: the whole card in a direct message; in a group,
    channel or thread only its first and last line (what and the dispatch id), so the
    brief, acceptance and repositories are not posted to everyone there."""
    text = b.get("text") if isinstance(b.get("text"), str) else ""
    if direct or not text:
        return text
    lines = text.split("\n")
    return "\n".join([lines[0], lines[-1]] if len(lines) > 1 and b.get("ok") else lines[:2])


def _plain(s: str) -> str:
    """No channel markup: Slack reads ``<!channel>`` / ``<url|label>`` in a reply, and
    an error can carry a Hive's text."""
    return s.replace("<", "‹").replace(">", "›")


def text_of(b: dict) -> str:
    """The card as plain lines (a channel reply), with no channel markup."""
    return _plain(_text_of(b))


def _text_of(b: dict) -> str:
    title = f": {b['title']}" if b.get("title") else ""
    if not b.get("ok") and b.get("maybeSent"):
        lines = [f"? Not sure it was dispatched{title}", b.get("error") or "",
                 "It may be running on the Hive: look in Swarm Out before sending it again."]
        return "\n".join(x for x in lines if x)
    if not b.get("ok") and b.get("refused"):
        lines = [f"✕ Refused{title}", b.get("error") or "",
                 "Nothing was sent: no Hive was contacted and the Brain was not synced.",
                 "Do it on this machine instead, in a chat tab." if b.get("needsPrivate") else ""]
        return "\n".join(x for x in lines if x)
    if not b.get("ok"):
        lines = [f"✕ Not dispatched{title}", b.get("error") or "", "Nothing was sent to a Hive."]
        return "\n".join(x for x in lines if x)
    lines = [f"✓ Dispatched to a Hive: {b.get('title')}"]
    if b.get("brief"):
        lines.append(b["brief"])
    hive = b.get("hive") or "?"
    why = hive_reason_text(b.get("hiveReason"))
    load = hive_load_text(b.get("hiveOpen"), b.get("hiveCapacity"))
    lines.append(f"• Hive: {hive}" + (f" · {load}" if load else "") + (f" ({why})" if why else ""))
    lines.append(f"• Brain: {b.get('brain') or '?'}" + (f" · Project Agent: {b['mode']}" if b.get("mode") else ""))
    how = (f"pipeline {b['profile']}" if b.get("execution") == "pipeline" and b.get("profile")
           else "native" if b.get("execution") == "native" else None)
    if how:
        lines.append(f"• Runs: {how}" + (f" ({b['executionWhy']})" if b.get("executionWhy") else ""))
    for r in b.get("repos") or []:
        sha = (r.get("sha") or "")[:8]
        line = f"• Repository: {r.get('name')} @ {r.get('ref') or '?'}" + (f" {sha}" if sha else "")
        if r.get("access") == "read":
            line += ", read-only"
        if r.get("dirty"):
            line += f" ({r['dirty']} uncommitted files not sent)"
        lines.append(line)
    if b.get("acceptance"):
        lines.append(f"• Done when: {b['acceptance']}")
    if b.get("delivery"):
        lines.append(f"• Delivery: {_DELIVERY.get(b['delivery'], b['delivery'])}")
    lines.append(f"Progress and results: Swarm Out in SwarmAI (dispatch {b.get('dispatchId')})")
    return "\n".join(lines)
